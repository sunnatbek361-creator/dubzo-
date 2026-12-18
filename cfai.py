"""Cloudflare Workers AI — alohida provider adapteri (matn/tarjima zaxirasi, audio transkripsiya, fallback).

MUHIM:
  * Bu AI API provayderi. CPU/GPU "worker server" EMAS (Dubzo video worker'lari alohida: dub_workers / jobqueue).
  * Token faqat serverda: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID (Railway Variables yoki /importkeys). Mini App'ga,
    loglarga, xato matnlariga chiqmaydi (tts.redact). Token yo'q bo'lsa provider DISABLED — tizim oldingidek ishlaydi.
  * Model nomi sozlanadi: CLOUDFLARE_AI_MODEL (matn), cloudflare_stt_model (STT), cloudflare_mt_model (m2m100).
  * Transport almashtiriladigan (testlar uchun): transport(url, headers, body_bytes|None, timeout) -> (http_status, json_dict).
"""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import OrderedDict, deque

import config as cfg
from tts import redact

API_BASE = "https://api.cloudflare.com/client/v4"
DEFAULT_LLM = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
DEFAULT_STT = "@cf/openai/whisper-large-v3-turbo"
DEFAULT_MT = "@cf/meta/m2m100-1.2b"
TOKEN_ENV = "CLOUDFLARE_API_TOKEN"
ACCOUNT_ENV = "CLOUDFLARE_ACCOUNT_ID"

# Cloudflare hujjatidagi limitlar (matn modellari ~300/min, ASR 720/min); 10% zaxira bilan.
LIMITS = {"llm": 270, "asr": 640}
MAX_RETRIES = 2
_MODEL_RE = re.compile(r"^@(?:cf|hf)/(?!.*\.\.)[A-Za-z0-9._\-]+/[A-Za-z0-9._\-]+$")
_ACCOUNT_RE = re.compile(r"^[0-9a-fA-F]{32}$")

_now = time.time          # testlarda almashtiriladi
_sleep = time.sleep       # testlarda almashtiriladi


class CFError(Exception):
    """kind: config | auth | quota | rate | capacity | plan | model | input | server | timeout | network | response | unsupported"""

    def __init__(self, kind: str, msg: str, status: int = 0, code: int = 0, retry_after: float = 0.0):
        super().__init__(redact.scrub(msg))
        self.kind, self.status, self.code, self.retry_after = kind, status, code, retry_after
        self.retry_at = 0.0          # quota: keyingi 00:00 UTC (provmgr cooldown uchun)

    @property
    def retryable(self) -> bool:
        return self.kind in ("rate", "capacity", "server", "timeout", "network")


HINTS = {
    "config": "Token yoki Account ID kiritilmagan (Railway Variables: CLOUDFLARE_API_TOKEN, CLOUDFLARE_ACCOUNT_ID).",
    "auth": "Token noto'g'ri, muddati o'tgan yoki 'Workers AI' ruxsati yo'q. Cloudflare > My Profile > API Tokens: "
            "'Workers AI' shablonidan yangi token yarating va Account ID ni tekshiring.",
    "quota": "Kunlik bepul limit (10 000 neuron) tugadi; 00:00 UTC da tiklanadi. Boshqa provider ishlatiladi.",
    "rate": "So'rovlar juda tez (429). Biroz kutib qayta uriniladi.",
    "capacity": "Cloudflare tomonida sig'im yetishmayapti (3040). Qayta uriniladi.",
    "plan": "Bu model Workers Paid rejasini talab qiladi (5035). Boshqa model tanlang (/cf model ...).",
    "model": "Bunday model topilmadi (5007). Model nomini tekshiring.",
    "input": "So'rov formati rad etildi (400).",
    "server": "Cloudflare serverida xato (5xx).",
    "timeout": "Cloudflare javob bermadi (timeout).",
    "network": "Cloudflare'ga ulanib bo'lmadi (tarmoq).",
    "response": "Cloudflare javobi kutilgan formatda emas.",
    "unsupported": "Tanlangan model bu vazifani qo'llab-quvvatlamaydi.",
}


# ---------- transport (stdlib; testlarda almashtiriladi) ----------
def _http_transport(url: str, headers: dict, body: bytes | None, timeout: float):
    req = urllib.request.Request(url, data=body, headers=headers, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # noqa: S310 (url API_BASE dan quriladi)
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        raw, status = e.read(), e.code
    except TimeoutError as e:
        raise CFError("timeout", "timeout") from e
    except urllib.error.URLError as e:
        if isinstance(getattr(e, "reason", None), TimeoutError):
            raise CFError("timeout", "timeout") from e
        raise CFError("network", f"network: {type(e.reason).__name__ if hasattr(e, 'reason') else 'error'}") from e
    try:
        return status, json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        return status, {"_raw": raw[:200].decode("utf-8", "replace")}


transport = _http_transport

# ---------- holat ----------
_lock = threading.RLock()
_state = {"auth_bad_fp": "", "quota_until": 0.0, "backoff_until": 0.0, "last_error": "", "last_kind": "", "last_ok": 0.0}
_stats = {"calls": 0, "ok": 0, "cache_hits": 0, "retries": 0, "errors": {}, "latency_ms": 0.0}
_win: dict[str, deque] = {"llm": deque(), "asr": deque()}
_cache: "OrderedDict[str, tuple[float, object]]" = OrderedDict()
CACHE_MAX, CACHE_TTL = 256, 3600


def reset_for_tests():
    with _lock:
        _state.update(auth_bad_fp="", quota_until=0.0, backoff_until=0.0, last_error="", last_kind="", last_ok=0.0)
        _stats.update(calls=0, ok=0, cache_hits=0, retries=0, errors={}, latency_ms=0.0)
        for d in _win.values():
            d.clear()
        _cache.clear()


def _token() -> str:
    return (cfg.secret(TOKEN_ENV) or "").strip().strip("'\"")


def _account() -> str:
    return (cfg.secret(ACCOUNT_ENV) or "").strip().strip("'\"")


def _fp(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()[:16]


def models() -> dict[str, str]:
    return {"llm": (cfg.get("cloudflare_ai_model") or DEFAULT_LLM).strip(),
            "stt": (cfg.get("cloudflare_stt_model") or DEFAULT_STT).strip(),
            "mt": (cfg.get("cloudflare_mt_model") or DEFAULT_MT).strip()}


def disabled_reason() -> str:
    """'' = yoqilgan. Aks holda DISABLED sababi (token qiymati hech qachon chiqmaydi)."""
    if str(cfg.get("cloudflare_enabled") or "1").lower() in ("0", "off", "false"):
        return "o'chirilgan (cloudflare_enabled=0)"
    tok = _token()
    if not tok:
        return f"{TOKEN_ENV} kiritilmagan"
    if not _account():
        return f"{ACCOUNT_ENV} kiritilmagan"
    if not _ACCOUNT_RE.match(_account()):
        return f"{ACCOUNT_ENV} formati noto'g'ri (32 ta hex belgi bo'lishi kerak)"
    with _lock:
        if _state["auth_bad_fp"] and _state["auth_bad_fp"] == _fp(tok):
            return "token rad etilgan (401/403) — yangi token kiriting"
    return ""


def enabled() -> bool:
    return not disabled_reason()


def status() -> dict:
    """Admin uchun holat. Token/account qiymatlari YO'Q."""
    why = disabled_reason()
    with _lock:
        cool = max(0.0, _state["quota_until"] - _now())
        st = "DISABLED" if why else ("COOLDOWN" if cool > 0 else "ENABLED")
        return {"state": st, "reason": why or (f"kunlik limit tugagan, {int(cool // 60)} daqiqadan keyin tiklanadi" if cool > 0 else ""),
                "models": models(), "token_set": bool(_token()), "account_set": bool(_account()),
                "calls": _stats["calls"], "ok": _stats["ok"], "cache_hits": _stats["cache_hits"], "retries": _stats["retries"],
                "errors": dict(_stats["errors"]), "avg_ms": round(_stats["latency_ms"] / _stats["ok"]) if _stats["ok"] else 0,
                "last_error": _state["last_error"], "last_kind": _state["last_kind"]}


def _next_utc_midnight(ts: float) -> float:
    return (int(ts // 86400) + 1) * 86400.0


def _classify(status_code: int, js: dict) -> CFError:
    errs = js.get("errors") if isinstance(js, dict) else None
    code, msg = 0, ""
    if isinstance(errs, list) and errs and isinstance(errs[0], dict):
        try:
            code = int(errs[0].get("code") or 0)
        except (TypeError, ValueError):
            code = 0
        msg = str(errs[0].get("message") or "")[:200]
    msg = msg or str(js.get("_raw", ""))[:120]
    if code == 3036 or (status_code == 429 and "daily free allocation" in msg.lower()):
        kind = "quota"
    elif code == 3040:
        kind = "capacity"
    elif status_code == 429:
        kind = "rate"
    elif code == 5035:
        kind = "plan"
    elif code == 5007 or status_code == 404:
        kind = "model"
    elif status_code in (401, 403):
        kind = "auth"
    elif code in (5004,) or status_code in (400, 413, 422):
        kind = "input"
    elif status_code >= 500:
        kind = "server"
    else:
        kind = "response"
    return CFError(kind, f"HTTP {status_code} [{code}] {msg}".strip(), status_code, code)


def _throttle(group: str):
    """Mijoz tomonidagi limit (Cloudflare 429 dan oldin). Uzoq kutish kerak bo'lsa 'rate' xatosi."""
    lim = LIMITS[group]
    with _lock:
        d = _win[group]
        t = _now()
        while d and t - d[0] > 60:
            d.popleft()
        wait = (60 - (t - d[0])) if len(d) >= lim else 0.0
    if wait > 0:
        if wait > 5:
            raise CFError("rate", "mijoz limiti: daqiqada so'rovlar soni oshdi", retry_after=wait)
        _sleep(wait)
    with _lock:
        _win[group].append(_now())


def _count_error(e: CFError):
    with _lock:
        _stats["errors"][e.kind] = _stats["errors"].get(e.kind, 0) + 1
        _state["last_error"], _state["last_kind"] = redact.scrub(str(e))[:200], e.kind


def run(model: str, body: dict, group: str = "llm", timeout: float = 60.0, retries: int | None = None):
    """Bitta model chaqiruvi: validatsiya, limit, qayta urinish, xato tasnifi. Natija: js['result']."""
    why = disabled_reason()
    if why:
        raise CFError("config", why)
    if not _MODEL_RE.match(model or ""):
        raise CFError("model", f"model nomi noto'g'ri: {model!r}")
    tok, acc = _token(), _account()
    redact.register(tok)
    with _lock:
        if _state["quota_until"] > _now():
            raise CFError("quota", "kunlik limit tugagan (cooldown)")
        if _state["backoff_until"] > _now() + 30:
            raise CFError("rate", "backoff davom etmoqda")
    url = f"{API_BASE}/accounts/{acc}/ai/run/{model}"
    headers = {"Authorization": f"Bearer {tok}", "Content-Type": "application/json", "User-Agent": "dubzo/6.8"}
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    tries = MAX_RETRIES if retries is None else retries
    attempt = 0
    while True:
        _throttle(group)
        t0 = time.perf_counter()
        with _lock:
            _stats["calls"] += 1
        try:
            code, js = transport(url, headers, data, timeout)
            if not isinstance(js, dict):
                js = {"_raw": str(js)[:120]}
            if code == 200 and js.get("success", True) and "result" in js:
                with _lock:
                    _stats["ok"] += 1
                    _stats["latency_ms"] += (time.perf_counter() - t0) * 1000
                    _state["last_ok"] = _now()
                    _state["backoff_until"] = 0.0
                return js["result"]
            if code == 200 and js.get("success") is False:
                err = _classify(js_code_status(js), js)
            else:
                err = _classify(code if code != 200 else 502, js)
            raise err
        except CFError as e:
            _count_error(e)
            if e.kind == "auth":
                with _lock:
                    _state["auth_bad_fp"] = _fp(tok)        # token almashtirilguncha qayta urinmaymiz
            elif e.kind == "quota":
                with _lock:
                    _state["quota_until"] = e.retry_at = _next_utc_midnight(_now())
            if e.retryable and attempt < tries:
                delay = e.retry_after or min(2 ** attempt, 8)
                with _lock:
                    _stats["retries"] += 1
                    _state["backoff_until"] = _now() + delay
                _sleep(delay)
                attempt += 1
                continue
            raise
        except Exception as e:  # noqa: BLE001
            ce = CFError("network", f"{type(e).__name__}")
            _count_error(ce)
            if attempt < tries:
                attempt += 1
                _sleep(min(2 ** attempt, 8))
                continue
            raise ce from e


def js_code_status(js: dict) -> int:
    """200 + success:false holatida xato kodidan HTTP ekvivalentini topadi."""
    try:
        c = int(js["errors"][0]["code"])
    except (KeyError, IndexError, TypeError, ValueError):
        return 400
    return {3036: 429, 3040: 429, 5035: 403, 5007: 400, 5004: 400}.get(c, 400)


# ---------- kesh ----------
def _ckey(model: str, payload) -> str:
    return hashlib.sha256((model + "\0" + json.dumps(payload, sort_keys=True, ensure_ascii=False)).encode()).hexdigest()


def _cget(key: str):
    with _lock:
        v = _cache.get(key)
        if v and _now() - v[0] <= CACHE_TTL:
            _cache.move_to_end(key)
            _stats["cache_hits"] += 1
            return v[1]
        _cache.pop(key, None)
    return None


def _cput(key: str, val):
    with _lock:
        _cache[key] = (_now(), val)
        while len(_cache) > CACHE_MAX:
            _cache.popitem(last=False)


# ---------- vazifalar ----------
def chat(messages: list[dict], *, model: str | None = None, temperature: float = 0.25, max_tokens: int = 2048,
         timeout: float = 90.0, use_cache: bool = True) -> str:
    """Matnni qayta ishlash. Qaytaradi: result.response (matn)."""
    model = model or models()["llm"]
    body = {"messages": messages, "temperature": temperature, "max_tokens": max_tokens}
    key = _ckey(model, body)
    if use_cache:
        hit = _cget(key)
        if hit is not None:
            return hit
    res = run(model, body, "llm", timeout)
    out = extract_text(res)
    if not isinstance(out, str) or not out.strip():
        e = CFError("response", "bo'sh/noto'g'ri 'response' maydoni")
        _count_error(e)
        raise e
    if use_cache:
        _cput(key, out)
    return out


def extract_text(res) -> str | None:
    """Model javob shakllari farq qiladi (rasmiy hujjat: 'Model-specific output'):
    {response: str|obj} (llama...), {choices:[{message:{content}}]} (OpenAI-mos), {output:[{content:[{text}]}]} (Responses API: gpt-oss)."""
    if not isinstance(res, dict):
        return None
    r = res.get("response")
    if isinstance(r, str) and r.strip():
        return r
    if isinstance(r, (dict, list)):
        return json.dumps(r, ensure_ascii=False)
    try:
        ch = res["choices"][0]
        txt = (ch.get("message") or {}).get("content") or ch.get("text")
        if isinstance(txt, str) and txt.strip():
            return txt
    except (KeyError, IndexError, TypeError, AttributeError):
        pass
    parts = []
    for item in res.get("output") or []:
        if isinstance(item, dict) and item.get("type") in (None, "message"):
            for cpart in item.get("content") or []:
                if isinstance(cpart, dict) and cpart.get("type") in (None, "output_text", "text") and isinstance(cpart.get("text"), str):
                    parts.append(cpart["text"])
    joined = "".join(parts).strip()
    return joined or None


def _parse_json(text: str):
    t = (text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    m = re.search(r"\{.*\}|\[.*\]", t, flags=re.S)
    if m:
        return json.loads(m.group(0))
    raise ValueError("JSON topilmadi")


def translate_lines(texts: list[str], target: str, slots=None, hints=None, budgets=None, *,
                    system_prompt: str, char_budget, cache=None, chunk: int = 25):
    """LLM tarjima: cloud_dub/Groq bilan bir xil format: [(matn, 'male'|'female'|None, spk|None)].
    Format JSON: {"translations":[{"i","t","g","spk"}]}. Bo'laklar kontekst (oldingi tarjimalar) bilan ketma-ket."""
    out: list[tuple[str, str | None, str | None]] = []
    mdl = models()["llm"]
    for start in range(0, len(texts), chunk):
        end = min(start + chunk, len(texts))
        lines = []
        for j in range(end - start):
            idx = start + j
            it = {"i": j, "sec": round(slots[idx], 1) if slots else 3.0,
                  "max_chars": char_budget(budgets[idx] if budgets else (slots[idx] if slots else 3.0)), "text": texts[idx]}
            if hints:
                ag, hz, _, _ = hints[idx]
                it["ag"] = "m" if ag == "male" else ("f" if ag == "female" else "?")
                if hz:
                    it["hz"] = round(hz)
            lines.append(it)
        user = {"lines": lines}
        ctx = [o[0] for o in out[-4:]]
        if ctx:
            user["prev"] = ctx
        ckey = "cf:" + _ckey(mdl, [system_prompt, user, target])
        got = cache.get(ckey) if cache else None
        if got is None:
            raw = chat([{"role": "system", "content": system_prompt},
                        {"role": "user", "content": json.dumps(user, ensure_ascii=False)}], model=mdl, use_cache=False)
            try:
                parsed = _parse_json(raw)
            except ValueError as e:
                ce = CFError("response", "LLM JSON formati noto'g'ri")
                _count_error(ce)
                raise ce from e
            items = parsed.get("translations") if isinstance(parsed, dict) else parsed
            if not isinstance(items, list):
                ce = CFError("response", "LLM JSON formati noto'g'ri")
                _count_error(ce)
                raise ce
            got = []
            by = {}
            for x in items:
                if isinstance(x, dict) and "i" in x and "t" in x:
                    g_raw = str(x.get("g") or "").strip().lower()
                    g = "male" if g_raw.startswith("m") else ("female" if g_raw.startswith("f") else None)
                    spk = str(x.get("spk") or "").strip().upper() or None
                    try:
                        by[int(x["i"])] = [str(x["t"]).strip(), g, spk]
                    except (TypeError, ValueError):
                        continue
            got = [by.get(ln["i"], ["", None, None]) for ln in lines]
            if any(not v[0] for v in got):
                ce = CFError("response", "to'liq bo'lmagan tarjima bo'lagi")
                _count_error(ce)
                raise ce
            if cache:
                cache.put(ckey, got)
        out.extend((v[0], v[1], v[2]) for v in got)
    return out


def m2m_translate(texts: list[str], target: str, source: str = "en") -> list[str]:
    """Oxirgi chora: @cf/meta/m2m100 (qatorma-qator, kontekstsiz, jins/personaj yo'q). Sifati LLM'dan past."""
    mdl = models()["mt"]
    if "m2m100" not in mdl:
        raise CFError("unsupported", f"{mdl}: m2m100 formati kutilgan")
    outs = []
    for t in texts:
        body = {"text": t, "source_lang": source, "target_lang": target}
        key = _ckey(mdl, body)
        hit = _cget(key)
        if hit is None:
            res = run(mdl, body, "llm", 30.0)
            hit = (res or {}).get("translated_text") if isinstance(res, dict) else None
            if not isinstance(hit, str) or not hit.strip():
                raise CFError("response", "translated_text yo'q")
            _cput(key, hit)
        outs.append(hit.strip())
    return outs


def _chunk_audio(path: str, start: float, dur: float) -> bytes:
    p = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", path, "-vn", "-ac", "1",
                        "-ar", "16000", "-b:a", "48k", "-f", "mp3", "pipe:1"], capture_output=True, timeout=120)
    if p.returncode != 0 or not p.stdout:
        raise CFError("input", "audio bo'lagini ajratib bo'lmadi")
    return p.stdout


_VTT_T = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{3})")


def _parse_vtt(vtt: str) -> list[tuple[float, float, str]]:
    out, cur = [], None
    for line in (vtt or "").splitlines():
        m = _VTT_T.search(line)
        if m:
            g = m.groups()
            a = int(g[0] or 0) * 3600 + int(g[1]) * 60 + int(g[2]) + int(g[3]) / 1000
            b = int(g[4] or 0) * 3600 + int(g[5]) * 60 + int(g[6]) + int(g[7]) / 1000
            cur = [a, b, []]
            out.append(cur)
        elif cur is not None and line.strip():
            cur[2].append(line.strip())
        elif not line.strip():
            cur = None
    return [(a, b, " ".join(t)) for a, b, t in out if t]


def transcribe(path: str, total: float, language: str | None = None) -> list[tuple[float, float, str]]:
    """Audio -> [(start, end, text)]. Faqat base64 audio qabul qiladigan whisper-large-v3-turbo qo'llanadi;
    boshqa model tanlangan bo'lsa aniq xato (uni jimgina taxmin qilmaymiz)."""
    mdl = models()["stt"]
    if "whisper-large-v3-turbo" not in mdl:
        raise CFError("unsupported", f"{mdl}: bu adapter faqat @cf/openai/whisper-large-v3-turbo (base64 audio) ni qo'llaydi")
    step = max(15.0, min(float(cfg.get("cloudflare_stt_chunk") or 60), 300.0))
    segs: list[tuple[float, float, str]] = []
    pos = 0.0
    while pos < max(total, 0.1):
        dur = min(step, max(total - pos, 0.5))
        b64 = base64.b64encode(_chunk_audio(path, pos, dur)).decode()
        body = {"audio": b64}
        if language:
            body["language"] = language
        res = run(mdl, body, "asr", 180.0)
        if not isinstance(res, dict):
            raise CFError("response", "STT javobi noto'g'ri")
        got = []
        for sg in (res.get("segments") or []):
            try:
                got.append((pos + float(sg["start"]), pos + float(sg["end"]), str(sg.get("text") or "").strip()))
            except (KeyError, TypeError, ValueError):
                continue
        got = [g for g in got if g[2]]
        if not got and isinstance(res.get("vtt"), str):     # hujjatda segment maydonlari yozilmagan, lekin 'vtt' kafolatlangan
            got = [(pos + a, pos + b, tx) for a, b, tx in _parse_vtt(res["vtt"])]
        if not got and str(res.get("text") or "").strip():
            got = [(pos, pos + dur, str(res["text"]).strip())]
        segs.extend(got)
        pos += step
    return segs


def _get(path: str, timeout: float = 15.0):
    why = disabled_reason()
    if why:
        raise CFError("config", why)
    tok = _token()
    redact.register(tok)
    headers = {"Authorization": f"Bearer {tok}", "User-Agent": "dubzo/6.8"}
    code, js = transport(f"{API_BASE}{path}", headers, None, timeout)
    if code == 200 and isinstance(js, dict) and js.get("success", True) and isinstance(js.get("result"), dict):
        return js["result"]
    raise _classify(code, js if isinstance(js, dict) else {})


def verify_token() -> dict:
    """Rasmiy token tekshiruvi: GET /accounts/{id}/tokens/verify (Account-owned token) yoki GET /user/tokens/verify (User token).
    Qaytaradi {'ok': bool, 'status': 'active|disabled|expired|unknown', 'via': 'account|user|', 'detail': str}.
    Faqat diagnostika: Workers AI ruxsatini tekshirmaydi (buni /cf test haqiqiy model so'rovi bilan qiladi)."""
    last = ""
    for via, path in (("account", f"/accounts/{_account()}/tokens/verify"), ("user", "/user/tokens/verify")):
        try:
            res = _get(path)
            st = str(res.get("status") or "unknown")
            return {"ok": st == "active", "status": st, "via": via, "detail": ""}
        except CFError as e:
            last = f"{via}: {e.kind} {e.status}"
            if e.kind in ("config", "network", "timeout"):
                break
    return {"ok": False, "status": "unknown", "via": "", "detail": last[:120]}


def verify_token() -> dict:
    """Tokenni Cloudflare'ning o'zida tekshiradi (rasmiy hujjat: ikki endpoint):
    1) GET /accounts/{id}/tokens/verify  (account-owned token), 2) GET /user/tokens/verify  (user token).
    Eslatma: bu tekshiruv tokenning FAOL ekanini ko'rsatadi, 'Workers AI' ruxsati borligini emas — buni modelga so'rov ko'rsatadi."""
    why = disabled_reason()
    if why:
        return {"ok": False, "kind": "config", "detail": why}
    tok, acc = _token(), _account()
    redact.register(tok)
    headers = {"Authorization": f"Bearer {tok}", "User-Agent": "dubzo/6.8"}
    last: dict = {}
    for scope, path in (("account", f"/accounts/{acc}/tokens/verify"), ("user", "/user/tokens/verify")):
        try:
            code, js = transport(API_BASE + path, headers, None, 15.0)
        except CFError as e:
            return {"ok": False, "kind": e.kind, "detail": str(e)[:160]}
        res = js.get("result") if isinstance(js, dict) else None
        if code == 200 and isinstance(res, dict) and js.get("success", True):
            st = str(res.get("status") or "")
            return {"ok": st == "active", "kind": "" if st == "active" else "auth", "scope": scope, "status": st,
                    "expires_on": res.get("expires_on") or "", "detail": "" if st == "active" else f"token holati: {st}"}
        last = {"ok": False, "kind": _classify(code, js if isinstance(js, dict) else {}).kind, "http": code}
    last["detail"] = "token ikkala tekshiruv endpointida ham rad etildi (account va user)"
    return last


def self_test() -> dict:
    """/cf test: 1) tokenni Cloudflare'da tekshiradi, 2) kichik HAQIQIY model so'rovi yuboradi.
    'real' faqat standart HTTP transport ishlatilganda True (testlarda soxta transport bo'lsa False)."""
    t0 = time.perf_counter()
    real = transport is _http_transport
    out: dict = {"real": real, "verify": None}
    why = disabled_reason()
    if why:
        return {**out, "ok": False, "kind": "config", "hint": HINTS["config"], "detail": why, "ms": 0}
    v = verify_token()
    out["verify"] = v
    if not v["ok"] and v.get("kind") in ("auth",):
        with _lock:
            _state["auth_bad_fp"] = _fp(_token())
        return {**out, "ok": False, "kind": "auth", "hint": HINTS["auth"], "detail": v.get("detail", ""), "ms": round((time.perf_counter() - t0) * 1000)}
    try:
        res = run(models()["llm"], {"messages": [{"role": "user", "content": "Reply with the single word: pong"}], "max_tokens": 8},
                  "llm", 30.0)
        text = (res.get("response") if isinstance(res, dict) else "") or ""
        usage = res.get("usage") if isinstance(res, dict) and isinstance(res.get("usage"), dict) else {}
        return {**out, "ok": bool(str(text).strip()), "kind": "" if str(text).strip() else "response", "hint": "", "ms": round((time.perf_counter() - t0) * 1000),
                "sample": str(text).strip()[:40], "tokens": usage.get("total_tokens") or 0}
    except CFError as e:
        return {**out, "ok": False, "kind": e.kind, "hint": HINTS.get(e.kind, ""), "detail": str(e)[:200], "ms": round((time.perf_counter() - t0) * 1000)}
