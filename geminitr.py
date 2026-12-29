"""Gemini bilan professional tarjima: 1-kalit = TARJIMON (qoralama + personaj jinsi), 2-kalit = MUHARRIR (ikkinchi o'tish).

Manba (rasmiy hujjat): POST https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent,
sarlavha `x-goog-api-key`, tana: systemInstruction, contents[].parts[].text, generationConfig.responseMimeType=application/json.
Model nomlari tez o'zgaradi: GEMINI_MODELS (vergul bilan) sozlanadi; model topilmasa (404) keyingisiga o'tadi.

Kalit siyosati: 1-kalit limiti tugasa 2-kalitga O'TILMAYDI (limitni aylanib o'tish bo'lardi) — tarjima keyingi dvigatelga
(Groq...) o'tadi. Muharrir xato qilsa qoralama ishlatiladi (tarjima to'xtamaydi).
"""
from __future__ import annotations

import asyncio
import hashlib
import time
import json
import logging
import random
import re
from typing import Callable

import perf
from tts.errors import AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError, TTSError
from tts.http import AiohttpTransport
from tts.redact import Secret, scrub

log = logging.getLogger("geminitr")
BASE = "https://generativelanguage.googleapis.com/v1beta/models"
DEFAULT_MODELS = ("gemini-flash-latest", "gemini-2.5-flash", "gemini-3.5-flash", "gemini-pro-latest", "gemini-2.5-pro")   # v6.19: tez Flash birinchi (Pro "thinking" modellar 60-150 s/chaqiruv)
SAFETY = [{"category": c, "threshold": "BLOCK_ONLY_HIGH"} for c in (
    "HARM_CATEGORY_HARASSMENT", "HARM_CATEGORY_HATE_SPEECH", "HARM_CATEGORY_SEXUALLY_EXPLICIT",
    "HARM_CATEGORY_DANGEROUS_CONTENT")]
CHUNK = 40
Result = list  # [(matn, 'male'|'female'|None, 'M1'|None)]


class ModelMissing(TTSError):
    """404: model nomi yo'q/o'chirilgan."""


class Blocked(TTSError):
    """Xavfsizlik filtri javobni to'sdi."""


def extract_text(data: dict) -> str:
    """Javobdan matn (fikrlash qismlarisiz). Bloklangan/bo'sh bo'lsa xato."""
    fb = (data.get("promptFeedback") or {}).get("blockReason")
    if fb:
        raise Blocked(f"so'rov bloklandi: {fb}")
    cands = data.get("candidates") or []
    if not cands:
        raise TransientError("Gemini: javobda candidates yo'q")
    c = cands[0]
    parts = (c.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
    fin = c.get("finishReason", "")
    if not text.strip():
        if fin in ("SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII"):
            raise Blocked(f"javob bloklandi: {fin}")
        raise TransientError(f"Gemini: bo'sh javob ({fin or '?'})")
    if fin == "MAX_TOKENS":
        raise TransientError("Gemini: javob uzilib qoldi (MAX_TOKENS)")
    return text


def parse_json(text: str):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    return json.loads(t)


_MODEL_CACHE: dict[str, list[str]] = {}
_GOOD: dict[str, str] = {}                    # v6.19: kalit -> oxirgi muvaffaqiyatli model (keyingi chaqiruvlar shundan boshlaydi)
_BAD: dict[tuple, float] = {}                 # (kalit, model) -> qachongacha o'tkazib yuboriladi (404/kunlik kvota)
BAD_TTL = 600.0


def reset_state():
    """Testlar uchun: model xotirasini tozalash."""
    global _GENDER_DOWN_UNTIL
    _GOOD.clear()
    _BAD.clear()
    _GENDER_DOWN_UNTIL = 0.0


class Budget:
    """Umumiy vaqt byudjeti (soniya): shu muddatdan keyin yangi urinish/kutish BOSHLANMAYDI -> keyingi tarjimon (Groq/Cloudflare) zaxirasi."""
    def __init__(self, seconds: float):
        self.until = time.monotonic() + seconds if seconds and seconds > 0 else None

    def remaining(self) -> float:
        return float("inf") if self.until is None else self.until - time.monotonic()



def _kid(key) -> str:
    import hashlib
    return hashlib.sha1(key.reveal().encode()).hexdigest()


def rank_models(names: list[str]) -> list[str]:
    """Matnli gemini modellari: 'flash' (tez/arzon) avval, so'ng 'pro'; tts/image/embedding/live/preview-audio chiqarib tashlanadi."""
    bad = ("tts", "image", "embed", "live", "audio", "robotics", "computer-use", "aqa", "veo", "imagen", "learnlm", "gemma", "customtools")
    ok = [n for n in names if n.startswith("gemini") and not any(b in n for b in bad)]

    def ver(n: str) -> float:
        m = re.search(r"gemini-(\d+(?:\.\d+)?)", n)
        return float(m.group(1)) if m else 0.0
    return sorted(ok, key=lambda n: (0 if "flash" in n and "lite" not in n else 1 if "pro" in n else 2, -ver(n), n))


async def diagnose(key: Secret, transport=None) -> str:
    """Kalitni tekshiradi (kalit chiqarilmaydi): holat + mavjud modellar + sinov so'rovi."""
    tr = transport or AiohttpTransport()
    try:
        c = GeminiClient(key, [], tr, retries=0, timeout=40.0, use_cache=False)
        try:
            models = await c.list_models()
        except TTSError as e:
            return f"❌ {e}"
        if not models:
            return "⚠️ Kalit ishlaydi, lekin generateContent qo'llaydigan model ko'rinmadi (loyihada Generative Language API yoqilmagan bo'lishi mumkin)."
        async def one(m: str) -> tuple[str, str]:
            c2 = GeminiClient(key, [m], tr, retries=0, timeout=45.0, use_cache=False)
            c2._discovered = True                      # sinovda qayta kashf qilmaymiz
            t0 = asyncio.get_event_loop().time()
            try:
                await c2.generate_json("Reply with JSON {\"ok\": true}", "ping")
                return m, f"✅ {asyncio.get_event_loop().time() - t0:.1f}s"
            except TTSError as e:
                return m, f"❌ {str(e)[:70]}"
        res = await asyncio.gather(*(one(m) for m in models[:5]))
        good = [m for m, r in res if r.startswith("✅")]
        head = "✅ Ishlayapti" if good else "⚠️ Modellar ro'yxati bor, lekin sinov so'rovlari xato"
        return head + ":\n" + "\n".join(f"  {m}: {r}" for m, r in res) + (
            f"\nTavsiya: /set gemini_models {','.join(good[:3])}" if good else "")
    finally:
        if transport is None:
            await tr.aclose()


class GeminiClient:
    def __init__(self, key: Secret, models: list[str], transport, sleep=asyncio.sleep, retries: int = 2,
                 timeout: float = 90.0, gate=None, use_cache: bool = True, budget: "Budget | None" = None, kind: str = "gemini"):
        self.key, self.models, self.transport = key, models or list(DEFAULT_MODELS), transport
        self.gate = gate           # parallel ishlar orasida UMUMIY cheklov (thread-xavfsiz)
        self._sleep, self.retries, self.timeout = sleep, retries, timeout
        self.budget, self.kind = budget, kind
        self.used_model = ""
        self._discovered = False   # model ro'yxati bir marta avtomatik topiladi
        # Avval topilgan ishlaydigan modellar xotirada: har yangi ish 404 modellarda vaqt yo'qotmaydi
        cached = _MODEL_CACHE.get(_kid(key)) if (key and use_cache) else None
        if cached:
            self.models = list(cached)
            self._discovered = True

    def _classify(self, r) -> TTSError:
        low = r.text(400).lower()
        st = r.status
        if st == 404 or ("not found" in low and "model" in low):
            return ModelMissing(f"model topilmadi (HTTP {st}): {low[:140]}")
        if st == 429:
            if "quota" in low and ("per day" in low or "daily" in low or "billing" in low):
                return QuotaExceededError("Gemini: kunlik/hisob limiti tugadi")
            return RateLimitError("Gemini 429", r.retry_after() or 8.0)
        if st in (401, 403) or (st == 400 and ("api key" in low or "api_key" in low)):
            return AuthError(f"Gemini kalit/ruxsat xatosi (HTTP {st})")
        if st == 400:
            return InvalidRequestError(f"Gemini 400: {low[:160]}")
        if st >= 500:
            return TransientError(f"Gemini HTTP {st}")
        return InvalidRequestError(f"Gemini HTTP {st}")

    async def list_models(self) -> list[str]:
        """Kalit ko'ra oladigan va generateContent qo'llaydigan modellar (yangilari oldinda)."""
        r = await self.transport.request("GET", BASE + "?pageSize=200",
                                         headers={"x-goog-api-key": self.key.reveal()}, timeout=30.0)
        if r.status != 200:
            raise self._classify(r)
        names = [m["name"].split("/", 1)[-1] for m in r.json().get("models", [])
                 if "generateContent" in (m.get("supportedGenerationMethods") or [])]
        return rank_models(names)

    async def generate_json(self, system: str, user: str, temperature: float = 0.25, parts: list | None = None):
        """parts: tayyor 'parts' ro'yxati (matn + inline_data audio). Berilmasa — faqat `user` matni."""
        body = {"systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": parts if parts is not None else [{"text": user}]}],
                "generationConfig": {"temperature": temperature, "responseMimeType": "application/json",
                                     "maxOutputTokens": 16384},
                "safetySettings": SAFETY}
        last: Exception | None = None
        kid = _kid(self.key)
        now = time.monotonic()
        order = list(self.models)
        good = _GOOD.get(kid)
        if good in order:
            order.remove(good)
            order.insert(0, good)
        live = [m for m in order if _BAD.get((kid, m), 0) <= now]
        for model in (live or order):
            for n in range(self.retries + 1):
                rem = self.budget.remaining() if self.budget else float("inf")
                if rem <= 0:
                    perf.api(self.kind, model, 0.0, "budget_exhausted", n + 1)
                    raise TransientError("Gemini: vaqt byudjeti tugadi (keyingi tarjimonga o'tiladi)")
                t0 = time.monotonic()
                try:
                    if self.gate:
                        await self.gate.acquire()
                    try:
                        r = await self.transport.request(
                            "POST", f"{BASE}/{model}:generateContent",
                            headers={"x-goog-api-key": self.key.reveal(), "Content-Type": "application/json"},
                            json=body, timeout=min(self.timeout, max(rem, 5.0)))
                    finally:
                        if self.gate:
                            self.gate.release()
                    if r.status != 200:
                        raise self._classify(r)
                    out = parse_json(extract_text(r.json()))
                    self.used_model = model
                    _GOOD[kid] = model
                    perf.api(self.kind, model, time.monotonic() - t0, "200", n + 1)
                    return out
                except ModelMissing as e:
                    last = e
                    _BAD[(kid, model)] = time.monotonic() + BAD_TTL
                    perf.api(self.kind, model, time.monotonic() - t0, "model_missing", n + 1)
                    break                                   # keyingi model
                except (RateLimitError, TransientError) as e:
                    last = e
                    took = time.monotonic() - t0
                    if isinstance(e, RateLimitError) and self.gate:
                        self.gate.penalize(e.retry_after or 8.0)      # barcha parallel ishlar sekinlashadi
                    wait = 0.0
                    if n < self.retries:
                        wait = e.retry_after if isinstance(e, RateLimitError) and e.retry_after else min(8.0, 0.8 * 2 ** n)
                        wait = min(wait, 30.0) * (0.9 + random.random() * 0.2)
                        if wait >= (self.budget.remaining() if self.budget else float("inf")):
                            perf.api(self.kind, model, took, type(e).__name__, n + 1, 0.0)
                            break                           # kutishga byudjet yetmaydi: keyingi model/zaxira
                    perf.api(self.kind, model, took, type(e).__name__, n + 1, wait)
                    if n < self.retries:
                        await self._sleep(wait)
                        continue
                    break                                   # shu modelda tugadi: keyingi model
                except ValueError as e:                    # JSON buzuq: bir marta qayta urinadi
                    last = TransientError(f"Gemini JSON: {e}")
                    perf.api(self.kind, model, time.monotonic() - t0, "bad_json", n + 1)
                    if n < self.retries:
                        continue
                    break
                except QuotaExceededError as e:
                    last = e                                # kvota HAR BIR MODEL uchun alohida: keyingi model (masalan Pro -> Flash)
                    _BAD[(kid, model)] = time.monotonic() + BAD_TTL
                    perf.api(self.kind, model, time.monotonic() - t0, "quota", n + 1)
                    break
                except (AuthError, Blocked, InvalidRequestError):
                    raise
        if isinstance(last, ModelMissing) and not self._discovered:
            # Sozlangan modellarning hammasi 404: kalit uchun haqiqiy ro'yxatni so'rab, bir marta qayta urinamiz
            self._discovered = True
            try:
                found = await self.list_models()
            except Exception as e:  # noqa: BLE001
                logging.warning("Gemini model ro'yxati olinmadi: %s", e)
                found = []
            found = [m for m in found if m not in self.models]
            if found:
                logging.warning("Gemini: sozlangan modellar yo'q, topilgan modellar ishlatiladi: %s", found[:4])
                self.models = found[:4]
                _MODEL_CACHE[_kid(self.key)] = list(self.models)
                return await self.generate_json(system, user, temperature, parts)
        raise last or TransientError("Gemini: model ishlamadi")


def _norm_gender(x) -> str | None:
    s = str(x or "").strip().lower()
    return "male" if s.startswith("m") else ("female" if s.startswith("f") else None)


def parse_translations(parsed, lines: list[dict]) -> Result:
    items = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        raise TransientError("Gemini JSON formati mos emas")
    by = {}
    for x in items:
        if isinstance(x, dict) and "i" in x and "t" in x:
            spk = str(x.get("spk") or "").strip().upper()
            by[int(x["i"])] = (str(x["t"]).strip(), _norm_gender(x.get("g")), spk or None)
    out = [by.get(l["i"], ("", None, None)) for l in lines]
    if any(not v[0] for v in out):
        raise TransientError("Gemini: to'liq bo'lmagan tarjima")
    return out


def apply_edits(parsed, lines: list[dict], draft: Result) -> tuple[Result, int]:
    """Muharrir tuzatishlarini FAQAT xavfsiz bo'lsa qo'llaydi (bo'sh, raqamli yoki juda uzun matn rad etiladi)."""
    items = parsed.get("edits") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        return draft, 0
    out, n = list(draft), 0
    pos = {l["i"]: k for k, l in enumerate(lines)}
    for x in items:
        try:
            k = pos[int(x["i"])]
            t = str(x["t"]).strip()
        except (KeyError, TypeError, ValueError):
            continue
        limit = int(lines[k].get("max_chars", 60) * 1.2) + 2
        if not t or len(t) > limit or re.search(r"\d", t) or t == out[k][0]:
            continue
        out[k] = (t, out[k][1], out[k][2])
        n += 1
    return out, n


REVIEW_SYSTEM = (
    "You are the senior native-speaker EDITOR of a film dubbing studio. You get the source lines ('src'), a draft "
    "translation ('t'), the character id ('spk') and a character budget ('max_chars'). Improve ONLY lines that sound "
    "unnatural, too literal, bookish, or inconsistent: keep 'sen'/'siz' consistent per pair of characters, keep names and "
    "terms consistent, keep the emotion and punctuation, spell out every number in words, never use digits, never exceed "
    "'max_chars', no brackets or stage directions. Do NOT touch lines that are already good. "
    'Return strict JSON: {"edits": [{"i": <int>, "t": "<improved line>"}]} with only the lines you changed '
    '(an empty list if nothing needs changes).'
)


BRIEF_SYSTEM = (
    "You are the story editor of a film dubbing studio. Read ALL the lines of one short drama episode (speech-recognition "
    "output, may contain mistakes) and prepare a translation brief. Return strict JSON: "
    '{"synopsis": "<2-3 sentences: who, what, mood>", '
    '"characters": [{"id": "M1|F1|...", "name": "<name if spoken, else role>", "gender": "m|f|?", "role": "<relation/role>"}], '
    '"register": {"<idA>-<idB>": "sen|siz"}, "glossary": [{"src": "<term/name>", "uz": "<fixed Uzbek rendering>"}], '
    '"fixes": ["<obvious recognition mistakes and their intended meaning>"]}. '
    "Names must be written ONE consistent way in Uzbek Latin script. Keep it compact."
)


async def make_brief(translator: "GeminiClient", texts: list[str], limit_chars: int = 14000, brief_min_lines: int = CHUNK + 1) -> dict | None:
    """Butun epizod bo'yicha qisqa 'hikoya xulosasi': personajlar, sen/siz, atamalar. Xato bo'lsa None (tarjima to'xtamaydi)."""
    if len(texts) < 6 or len(texts) <= brief_min_lines - 1:      # v6.19: bitta bo'lakka sig'adigan video — xulosa uchun alohida (sekin) chaqiruv KERAK EMAS
        return None
    joined, n = [], 0
    for i, t in enumerate(texts):
        row = f"{i}: {t}"
        n += len(row) + 1
        if n > limit_chars:
            break
        joined.append(row)
    try:
        b = await translator.generate_json(BRIEF_SYSTEM, "\n".join(joined), 0.2)
        return b if isinstance(b, dict) else None
    except Exception as e:
        log.warning("Gemini xulosa (brief) ishlamadi, davom etamiz: %s", scrub(f"{type(e).__name__}: {e}")[:150])
        return None


def _ckey(kind: str, *parts) -> str:
    raw = json.dumps(parts, ensure_ascii=False, sort_keys=True, default=str)
    return kind + ":" + hashlib.sha256(raw.encode()).hexdigest()


async def translate_all(texts: list[str], target: str, slots, hints, budgets, *, system_prompt: str,
                        char_budget: Callable[[float], int], translator: GeminiClient,
                        reviewer: GeminiClient | None = None, parallel: int = 1, cache=None, glossary=None, budget: "Budget | None" = None,
                        brief_min_lines: int = CHUNK + 1) -> tuple[Result, dict]:
    """Barcha satrlar: tarjimon -> (ixtiyoriy) muharrir. Qaytaradi: (natija, {'model','edits','reviewed'})."""
    info = {"model": "", "edits": 0, "reviewed": False, "brief": False, "chunks": 0, "parallel": 1, "sec": 0.0, "cache_hits": 0, "api_chunks": 0}
    t0 = time.monotonic()
    bkey = _ckey("brief", target, texts)
    brief = cache.get(bkey) if cache else None             # xulosa keshdan: qayta urinishda bo'laklar kaliti o'zgarmaydi
    if not brief:
        # serial (glossary) bo'lsa xulosa kerak: doimiy lug'at undan olinadi; aks holda bitta bo'lakli videoda o'tkaziladi (v6.19)
        brief = await make_brief(translator, texts, brief_min_lines=6 if glossary is not None else brief_min_lines)
        if brief and cache:
            cache.put(bkey, brief)
    if glossary is not None:                                # serial bo'yicha doimiy lug'at: ism imlosi qismlar orasida bir xil
        try:
            import glossary as _g
            old_terms = glossary.load()
            if brief is not None or old_terms:
                brief = dict(brief or {})
                brief["glossary"] = _g.merge(old_terms, brief.get("glossary") or [])
                if brief["glossary"]:
                    glossary.save(brief["glossary"])
                else:
                    brief.pop("glossary", None)
                brief = brief or None
        except Exception as e:  # noqa: BLE001  (lug'at yordamchi: xato tarjimani to'xtatmaydi)
            log.warning("lug'at ishlamadi: %s", scrub(f"{type(e).__name__}: {e}")[:120])
    info["brief"] = brief is not None
    spans = [(st, min(st + CHUNK, len(texts))) for st in range(0, len(texts), CHUNK)]
    par = max(1, min(int(parallel or 1), len(spans) or 1))
    info["chunks"], info["parallel"] = len(spans), par
    sem = asyncio.Semaphore(par)

    async def one(start: int, end: int):
        lines = []
        for j, idx in enumerate(range(start, end)):
            item = {"i": j, "sec": round(slots[idx], 1) if slots else 3.0,
                    "max_chars": char_budget(budgets[idx] if budgets else (slots[idx] if slots else 3.0)),
                    "text": texts[idx]}
            if hints:
                ag, hz, _, _ = hints[idx]
                item["ag"] = "m" if ag == "male" else ("f" if ag == "female" else "?")
                if hz:
                    item["hz"] = round(hz)
            lines.append(item)
        user: dict = {"lines": lines}
        if brief:
            user["brief"] = brief          # butun epizod konteksti: ismlar, sen/siz, atamalar barcha bo'laklarda bir xil
        if start:
            # Bo'laklar parallel ishlaydi, shuning uchun kontekst ASL matndan olinadi (oldingi bo'lak tarjimasini kutmaymiz)
            user["prev"] = texts[max(0, start - 4):start]
        if end < len(texts):
            user["next"] = texts[end:end + 2]
        ckey = _ckey("chunk", target, system_prompt, user, reviewer is not None)
        hit = cache.get(ckey) if cache else None
        if hit and isinstance(hit, list) and len(hit) == len(lines):    # tugagan bo'lak qayta tarjima qilinmaydi
            info["cache_hits"] += 1
            return [tuple(x) for x in hit]
        async with sem:
            info["api_chunks"] += 1
            reviewed_ok = reviewer is None
            draft = None
            for attempt in range(2):                   # javob to'liq bo'lmasa bir marta qayta so'raymiz
                parsed = await translator.generate_json(system_prompt, json.dumps(user, ensure_ascii=False))
                try:
                    draft = parse_translations(parsed, lines)
                    break
                except TransientError:
                    if attempt:
                        raise
            info["model"] = translator.used_model
            rv = reviewer
            if rv is not None and budget is not None and budget.remaining() < 25.0:
                rv = None                                 # v6.19: vaqt byudjeti yetmaydi — muharrirsiz qoralama (tarjima to'xtamaydi)
                info["review_skipped"] = True
            if rv is not None:
                rev_lines = [{"i": l["i"], "src": l["text"], "t": d[0], "spk": d[2] or "", "max_chars": l["max_chars"]}
                             for l, d in zip(lines, draft)]
                try:
                    rp = await rv.generate_json(REVIEW_SYSTEM, json.dumps({"lines": rev_lines, **({"brief": brief} if brief else {})}, ensure_ascii=False), 0.2)
                    draft, n = apply_edits(rp, lines, draft)
                    info["edits"] += n
                    info["reviewed"] = True
                    reviewed_ok = True
                except Exception as e:                  # muharrir xatosi tarjimani to'xtatmaydi
                    log.warning("Gemini muharrir ishlamadi (qoralama qoldi): %s", scrub(f"{type(e).__name__}: {e}")[:150])
            if cache and reviewed_ok:                       # muharrir yiqilgan bo'lsa keshlanmaydi: keyingi urinishda qayta ko'riladi
                cache.put(ckey, [list(x) for x in draft])
            return draft

    drafts = await asyncio.gather(*(one(a, b) for a, b in spans))   # natija asl vaqt tartibida birlashtiriladi
    out: Result = [row for d in drafts for row in d]
    info["sec"] = round(time.monotonic() - t0, 2)
    return out, info


def _f(v, default: float) -> float:
    try:
        x = float(v)
        return x if x > 0 else default
    except (TypeError, ValueError):
        return default


_GATES: dict[str, "Gate"] = {}


def _gate_for(key: Secret, env_get) -> "Gate":
    from tts.gate import Gate
    import hashlib
    k = hashlib.sha1(key.reveal().encode()).hexdigest()
    try:
        n = max(1, int(float(env_get("gemini_max_concurrency") or 3)))
    except ValueError:
        n = 3
    g = _GATES.get(k)
    if g is None or g.max != n:
        g = _GATES[k] = Gate(n, 0.05)
    return g


def run(texts, target, slots, hints, budgets, *, env_get: Callable[[str], str], system_prompt: str,
        char_budget: Callable[[float], int], transport=None, secret_get: Callable[[str], str] | None = None, cache=None, glossary=None) -> tuple[Result, dict]:
    """Sinxron kirish nuqtasi (cloud_dub oqimi threadda ishlaydi). Kalitlar FAQAT muhitdan."""
    import os
    get = secret_get or (lambda n: os.environ.get(n, ""))
    k1, k2 = Secret(get("GEMINI_API_KEY_1")), Secret(get("GEMINI_API_KEY_2"))
    if not k1:
        raise RuntimeError("Gemini: GEMINI_API_KEY_1 yo'q")
    models = [m.strip() for m in (env_get("gemini_models") or "").replace(";", ",").split(",") if m.strip()] or list(DEFAULT_MODELS)
    try:
        par = max(1, min(8, int(float(env_get("gemini_parallel") or 3))))
    except ValueError:
        par = 3
    review = (env_get("gemini_review") or "1").lower() not in ("0", "off", "false", "no")
    budget = Budget(_f(env_get("gemini_deadline_s"), 150.0))       # v6.19: butun tarjima uchun umumiy vaqt (soniya); undan keyin zaxira tarjimon
    req_timeout = _f(env_get("gemini_timeout_s"), 60.0)
    brief_min = int(_f(env_get("gemini_brief_min_lines"), CHUNK + 1))

    async def go():
        tr = transport or AiohttpTransport()
        try:
            t = GeminiClient(k1, models, tr, gate=_gate_for(k1, env_get), timeout=req_timeout, budget=budget, kind="translate")
            r = (GeminiClient(k2, models, tr, gate=_gate_for(k2, env_get), timeout=req_timeout, budget=budget, kind="review")
                 if (k2 and review and k2.reveal() != k1.reveal()) else None)
            return await translate_all(texts, target, slots, hints, budgets, system_prompt=system_prompt,
                                       char_budget=char_budget, translator=t, reviewer=r, parallel=par, cache=cache, glossary=glossary,
                                       budget=budget, brief_min_lines=brief_min)
        finally:
            await tr.aclose()
    return asyncio.run(go())


# ---------- Ovoz toifasini (erkakcha/ayolcha — TAXMINIY) audio bo'yicha aniqlash ----------
VOICE_SYSTEM = (
    "You listen to short audio clips of different speakers from a drama. For each speaker label decide the PERCEIVED "
    "voice type from the SOUND of the voice only (pitch, timbre) — ignore the words and any background music. "
    "This is an approximate classification of how the voice sounds, not a statement about the person. "
    "Answer male for a typically low/adult-male-sounding voice, female for a typically higher/female-sounding voice "
    "(boys/girls follow how they sound), unknown if you cannot tell. "
    'Return ONLY JSON: {"<label>": {"g": "male"|"female"|"unknown", "c": 0.0-1.0}, ...} with every label given.')


CLIP_SYSTEM = (
    "You listen to many SHORT, INDEPENDENT audio clips from a drama (each clip is a different recording, possibly a different "
    "person). For EACH clip label decide the perceived voice type from the SOUND only (pitch, timbre, resonance) — ignore the "
    "words, music and noise. Approximate classification of how the voice sounds, not a statement about a person. "
    "male = typically low/adult-male-sounding; female = typically higher/female-sounding (boys/girls follow how they sound); "
    "unknown if there is no clear single speaking voice. "
    'Return ONLY JSON: {"<label>": {"g": "male"|"female"|"unknown", "c": 0.0-1.0}, ...} with every label given.')
DEFAULT_VOICE_MODELS = ("gemini-flash-latest", "gemini-2.5-flash", "gemini-pro-latest", "gemini-2.5-pro")


def parse_voice_verdicts(parsed, labels: list[str]) -> dict[str, tuple[str, float]]:
    """{label: (gender, confidence)} — faqat aniq 'male'/'female' qaytadi."""
    out: dict[str, tuple[str, float]] = {}
    if not isinstance(parsed, dict):
        return out
    for lab in labels:
        v = parsed.get(lab)
        if not isinstance(v, dict):
            continue
        g = str(v.get("g", "")).strip().lower()
        try:
            c = float(v.get("c", 0))
        except (TypeError, ValueError):
            continue
        if g in ("male", "female") and 0.0 <= c <= 1.0:
            out[lab] = (g, c)
    return out


async def classify_voices(client: "GeminiClient", clips: dict[str, list[bytes]]) -> dict[str, tuple[str, float]]:
    import base64
    parts: list[dict] = [{"text": "Classify each speaker below."}]
    for lab, blobs in clips.items():
        for i, wav in enumerate(blobs):
            parts.append({"text": f"Speaker {lab}, clip {i + 1}:"})
            parts.append({"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(wav).decode()}})
    parsed = await client.generate_json(VOICE_SYSTEM, "", 0.0, parts=parts)
    return parse_voice_verdicts(parsed, list(clips))


def voice_gender_run(clips: dict[str, list[bytes]], *, env_get: Callable[[str], str], transport=None,
                     secret_get: Callable[[str], str] | None = None) -> dict[str, tuple[str, float]]:
    """Sinxron kirish nuqtasi. Kalit: GEMINI_API_KEY_1 (limit tugasa 2-kalitga O'TILMAYDI)."""
    import os
    get = secret_get or (lambda n: os.environ.get(n, ""))
    k1 = Secret(get("GEMINI_API_KEY_1"))
    if not k1 or not clips:
        return {}
    models = [m.strip() for m in (env_get("gemini_models") or "").replace(";", ",").split(",") if m.strip()] or list(DEFAULT_MODELS)

    async def go():
        tr = transport or AiohttpTransport()
        try:
            return await classify_voices(GeminiClient(k1, models, tr, gate=_gate_for(k1, env_get), timeout=120.0), clips)
        finally:
            await tr.aclose()
    return asyncio.run(go())


async def classify_clips(client: "GeminiClient", clips: dict[str, bytes], batch: int = 8) -> dict[str, tuple[str, float]]:
    """Har bir qisqa bo'lak (alohida yorliq) uchun ovoz toifasi. v6.19: kichik paketlar PARALLEL (ilgari 20 ta audio bitta so'rovda, 45 s timeout);
    bir paket xato bersa, olingan natijalar qoladi."""
    import base64
    labels = list(clips)
    out: dict[str, tuple[str, float]] = {}
    errs: list[Exception] = []

    async def one(part: list[str]):
        parts: list[dict] = [{"text": "Classify each clip below."}]
        for lab in part:
            parts.append({"text": f"Clip {lab}:"})
            parts.append({"inline_data": {"mime_type": "audio/wav", "data": base64.b64encode(clips[lab]).decode()}})
        try:
            out.update(parse_voice_verdicts(await client.generate_json(CLIP_SYSTEM, "", 0.0, parts=parts), part))
        except Exception as e:           # kvota/tarmoq: boshqa paketlar davom etadi
            errs.append(e)
    await asyncio.gather(*(one(labels[i:i + batch]) for i in range(0, len(labels), batch)))
    if not out and errs:
        raise errs[0]
    return out


_GENDER_DOWN_UNTIL = 0.0            # v6.19: "circuit breaker" — Gemini audio tekshiruvi yiqilsa, keyingi ishlar bu vaqtgacha uni KUTMAYDI


def segment_gender_run(clips: dict[str, bytes], *, env_get: Callable[[str], str], transport=None,
                       secret_get: Callable[[str], str] | None = None) -> dict[str, tuple[str, float]]:
    """Sinxron kirish: bo'laklar bo'yicha ovoz tekshiruvi. Kalit: GEMINI_API_KEY_1 (limit tugasa 2-kalitga O'TILMAYDI).
    Audio tasnifi oson vazifa — arzon Flash modellar birinchi (kvotani tarjimaga qoldiramiz)."""
    import os
    get = secret_get or (lambda n: os.environ.get(n, ""))
    k1 = Secret(get("GEMINI_API_KEY_1"))
    global _GENDER_DOWN_UNTIL
    if not k1 or not clips:
        return {}
    if time.monotonic() < _GENDER_DOWN_UNTIL:
        log.info("Gemini jins tekshiruvi o'tkazildi: yaqinda yiqilgan (%.0f s ichida qayta urinmaydi)", _GENDER_DOWN_UNTIL - time.monotonic())
        return {}
    models = [m.strip() for m in (env_get("gemini_voice_models") or "").replace(";", ",").split(",") if m.strip()] \
        or list(DEFAULT_VOICE_MODELS)

    async def go():
        tr = transport or AiohttpTransport()
        try:
            return await classify_clips(GeminiClient(k1, models, tr, gate=_gate_for(k1, env_get), timeout=_f(env_get("gemini_voice_timeout_s"), 25.0),
                                                     budget=Budget(_f(env_get("gemini_voice_deadline_s"), 30.0)), kind="gender"), clips)
        finally:
            await tr.aclose()
    try:
        return asyncio.run(go())
    except Exception:
        _GENDER_DOWN_UNTIL = time.monotonic() + _f(env_get("gemini_gender_cooldown_s"), 600.0)
        raise
