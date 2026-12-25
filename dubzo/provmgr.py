"""Provider Manager (v6.8) — jonli yo'ldagi AI provayderlar uchun YAGONA tizim (Gemini, Groq, Cloudflare Workers AI, ...).

Har bir provayder = Adapter (kichik klass). Yangi provayder qo'shish uchun mavjud kodni o'zgartirish SHART EMAS:
    # myprov.py
    import provmgr
    class Mine(provmgr.Adapter):
        name = "mine"; kinds = ("translate",); key_names = ("MINE_API_KEY",); model_setting = "mine_model"; default_model = "x"
        def translate(self, texts, target, slots, hints, budgets): ...
    provmgr.register(Mine())
va Railway'da PROVIDER_PLUGINS=myprov (vergul bilan bir nechta modul) — ishga tushganda yuklanadi.

Manager beradi: model sozlamasi, kalit manbai (cfg.secret: baza/Railway Variables), health (tarmoqsiz), test (tarmoq), tezlik limiti (mijoz tomonida),
kunlik hisob (so'rov/xato/kvota urilishi; bazada), qayta urinish/fallback (tartib bo'yicha), circuit breaker, yoqish/o'chirish, prioritet.
Tartib (priority): vazifa turi bo'yicha sozlama — translate: `translator_order`, stt: `stt_order` (vergul bilan nomlar; ro'yxatda
yo'q provayder ishlatilmaydi). Sozlama berilmagan bo'lsa standart tartib; yangi plagin (`auto=True`) standart tartib oxiriga qo'shiladi.

QOIDA: bir provayderning bir nechta akkauntiga FAQAT xizmat qoidasi ruxsat bergan hollarda murojaat qilinadi; manager kalit aylantirib
limitni aylanib o'tmaydi (Gemini 1/2-kalit — tarjimon/muharrir rollari, zaxira emas). Kvota tugasa — navbatdagi PROVAYDERga o'tiladi.
"""
from __future__ import annotations

import importlib
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from collections import deque

import config as cfg
import db
from tts import redact

BREAKER_FAILS = 3
BREAKER_BASE = 30.0
BREAKER_MAX = 900.0
KIND_ORDER_SETTING = {"translate": "translator_order", "stt": "stt_order"}
KIND_ORDER_DEFAULT = {"translate": "gemini,groq,cloudflare", "stt": "groq,cloudflare"}

_now = time.time
_sleep = time.sleep


class ProviderError(Exception):
    """kind: auth | quota | rate | server | other. retry_at: quota/rate uchun UNIX vaqt (0 = noma'lum)."""

    def __init__(self, kind: str, msg: str = "", retry_at: float = 0.0):
        super().__init__(redact.scrub(msg))
        self.kind, self.retry_at = kind, retry_at


class ChainError(RuntimeError):
    def __init__(self, kind: str, errors: list[str], all_skipped: bool):
        self.errors, self.all_skipped = errors, all_skipped
        super().__init__("; ".join(errors) or f"{kind}: provayder sozlanmagan")


class Adapter:
    """Provayder adapteri. Faqat kerakli metodlarni yozing; kinds ichidagi har bir tur uchun metod bo'lishi shart."""
    name = ""
    label = ""
    kinds: tuple = ()
    key_names: tuple = ()           # cfg.secret(...) nomlari (Railway Variables / /importkeys)
    model_setting = ""              # cfg.get(...) kaliti
    default_model = ""
    rate_per_min = 0                # 0 = noma'lum/cheklanmagan (xizmat limiti tarifga bog'liq bo'lsa to'qib chiqarmaymiz)
    auto = True                     # tartibda ko'rsatilmasa ham oxirgi zaxira sifatida qo'shilsinmi

    # --- konfiguratsiya ---
    def model(self) -> str:
        return ((cfg.get(self.model_setting) if self.model_setting else "") or self.default_model or "").strip()

    def configured(self) -> str:
        """'' = tayyor; aks holda sabab (qiymat hech qachon emas)."""
        for k in self.key_names:
            if not (cfg.secret(k) or "").strip():
                return f"{k} kiritilmagan"
        return ""

    # --- vazifalar (kerak bo'lganini yozing) ---
    def translate(self, texts, target, slots, hints, budgets):       # -> [(matn, 'male'|'female'|None, spk|None)]
        raise NotImplementedError

    def transcribe(self, path: str, language=None):                    # -> [(start, end, text)]; language: ixtiyoriy ISO kod
        raise NotImplementedError

    # --- tekshiruv ---
    def test(self) -> dict:
        """Tarmoq orqali haqiqiy tekshiruv: {'ok': bool, 'detail': str, 'ms': int}. Standart: faqat konfiguratsiya."""
        why = self.configured()
        return {"ok": not why, "detail": why or "faqat konfiguratsiya tekshirildi (adapter test() yozmagan)", "ms": 0, "real": False}

    def extra_status(self) -> dict:
        return {}


# ---------------- registry ----------------
_lock = threading.RLock()
_adapters: dict[str, Adapter] = {}
_rt: dict[str, dict] = {}                  # runtime: breaker, cooldown, last
_win: dict[str, deque] = {}
_ready = False


def register(adapter: Adapter) -> Adapter:
    if not adapter.name or not adapter.name.replace("_", "").isalnum():
        raise ValueError("adapter.name: harf/raqam/_ bo'lishi kerak")
    for k in adapter.kinds:
        meth = {"translate": "translate", "stt": "transcribe"}.get(k, k)
        if getattr(type(adapter), meth, None) is None or getattr(type(adapter), meth) is getattr(Adapter, meth, object()):
            raise ValueError(f"{adapter.name}: '{k}' turi uchun '{meth}' metodi yozilmagan")
    with _lock:
        for k in adapter.kinds:        # yangi (plagin) provayder standart tartibning oxiriga qo'shiladi (admin tartibni /prov prio bilan o'zgartiradi)
            d = KIND_ORDER_DEFAULT.get(k)
            if d is not None and adapter.auto and adapter.name not in d.split(","):
                KIND_ORDER_DEFAULT[k] = d + "," + adapter.name
        _adapters[adapter.name] = adapter
        _rt.setdefault(adapter.name, {"fails": 0, "open_until": 0.0, "cool_until": 0.0, "opens": 0, "last_err": "", "last_ok": 0.0})
        _win.setdefault(adapter.name, deque())
    return adapter


def get(name: str) -> Adapter | None:
    return _adapters.get(name)


def names() -> list[str]:
    return list(_adapters)


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("CREATE TABLE IF NOT EXISTS prov_usage(day TEXT, provider TEXT, calls INTEGER DEFAULT 0, ok INTEGER DEFAULT 0, "
          "errors INTEGER DEFAULT 0, quota_hits INTEGER DEFAULT 0, ms INTEGER DEFAULT 0, PRIMARY KEY(day, provider))", (), "rowcount")
    _ready = True


def _utc_day(ts: float | None = None) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(ts if ts is not None else _now()))


def _usage_add(name: str, *, calls=0, ok=0, errors=0, quota=0, ms=0):
    _init()
    day = _utc_day()
    db._x("INSERT OR IGNORE INTO prov_usage(day,provider) VALUES(?,?)", (day, name), "rowcount")
    db._x("UPDATE prov_usage SET calls=calls+?, ok=ok+?, errors=errors+?, quota_hits=quota_hits+?, ms=ms+? WHERE day=? AND provider=?",
          (calls, ok, errors, quota, int(ms), day, name), "rowcount")


def usage_today(name: str) -> dict:
    _init()
    r = db._x("SELECT * FROM prov_usage WHERE day=? AND provider=?", (_utc_day(), name), "one")
    return {"calls": r["calls"], "ok": r["ok"], "errors": r["errors"], "quota_hits": r["quota_hits"],
            "avg_ms": round(r["ms"] / r["ok"]) if r["ok"] else 0} if r else {"calls": 0, "ok": 0, "errors": 0, "quota_hits": 0, "avg_ms": 0}


def load_plugins() -> list[str]:
    """PROVIDER_PLUGINS=modul1,modul2 — har bir modul import paytida provmgr.register(...) chaqirishi kerak."""
    loaded = []
    for mod in [m.strip() for m in (os.environ.get("PROVIDER_PLUGINS") or "").split(",") if m.strip()]:
        try:
            importlib.import_module(mod)
            loaded.append(mod)
        except Exception as e:  # noqa: BLE001
            logging.error("provayder plagini yuklanmadi %s: %s", mod, redact.scrub(str(e))[:150])
    return loaded


# ---------------- boshqaruv ----------------
def is_on(name: str) -> bool:
    return str(cfg.get(f"prov_{name}_on") or "1").lower() not in ("0", "off", "false")


def set_on(name: str, on: bool):
    if name not in _adapters:
        raise ValueError("noma'lum provayder")
    db.set_setting(f"prov_{name}_on", "1" if on else "0")


def order(kind: str) -> list[str]:
    key = KIND_ORDER_SETTING.get(kind, f"{kind}_order")
    raw = db.get_setting(key) or os.environ.get(key.upper()) or KIND_ORDER_DEFAULT.get(kind, "")
    out: list[str] = []
    for x in [x.strip().lower() for x in raw.split(",") if x.strip()]:
        x = {"cf": "cloudflare"}.get(x, x)
        if x in _adapters and kind in _adapters[x].kinds and x not in out:
            out.append(x)
    return out


def set_order(kind: str, names_: list[str]):
    if kind not in KIND_ORDER_SETTING:
        raise ValueError("tur: translate | stt")
    bad = [n for n in names_ if n not in _adapters or kind not in _adapters[n].kinds]
    if bad:
        raise ValueError(f"bu turni qo'llamaydigan/noma'lum: {', '.join(bad)}")
    db.set_setting(KIND_ORDER_SETTING[kind], ",".join(names_))


def _skip_reason(name: str) -> str:
    a = _adapters[name]
    if not is_on(name):
        return "o'chirilgan"
    why = a.configured()
    if why:
        return why
    rt = _rt[name]
    t = _now()
    if rt["cool_until"] > t:
        return f"kvota/limit cooldown ({int(rt['cool_until'] - t)} s)"
    if rt["open_until"] > t:
        return f"circuit breaker ochiq ({int(rt['open_until'] - t)} s)"
    return ""


def _throttle(name: str, a: Adapter) -> bool:
    """Mijoz tomonidagi tezlik limiti. False = juda uzoq kutish kerak (keyingi provayderga o'tamiz)."""
    if not a.rate_per_min:
        return True
    with _lock:
        d, t = _win[name], _now()
        while d and t - d[0] > 60:
            d.popleft()
        wait = 60 - (t - d[0]) if len(d) >= a.rate_per_min else 0.0
    if wait > 5:
        return False
    if wait > 0:
        _sleep(wait)
    with _lock:
        _win[name].append(_now())
    return True


def _on_fail(name: str, e: Exception):
    rt = _rt[name]
    msg = redact.scrub(f"{type(e).__name__}: {e}")[:160]
    kind = getattr(e, "kind", "other")
    _usage_add(name, errors=1, quota=1 if kind == "quota" else 0)
    with _lock:
        rt["last_err"] = msg
        if kind == "quota":
            rt["cool_until"] = getattr(e, "retry_at", 0) or (_now() + 3600)
        elif kind == "auth":
            rt["open_until"] = _now() + BREAKER_MAX          # kalit almashtirilguncha uzoq to'xtaydi (reset_provider bilan tiklanadi)
        else:
            rt["fails"] += 1
            if rt["fails"] >= BREAKER_FAILS:
                rt["opens"] += 1
                rt["open_until"] = _now() + min(BREAKER_BASE * 2 ** (rt["opens"] - 1), BREAKER_MAX)
                rt["fails"] = 0
                logging.warning("provayder %s: circuit breaker ochildi (%s)", name, msg)


def _on_ok(name: str, ms: float):
    _usage_add(name, ok=1, ms=ms)
    with _lock:
        rt = _rt[name]
        rt.update(fails=0, opens=0, open_until=0.0, last_ok=_now())


def reset_provider(name: str):
    with _lock:
        _rt[name].update(fails=0, opens=0, open_until=0.0, cool_until=0.0, last_err="")


def reset_all_for_tests():
    with _lock:
        for n in _rt:
            _rt[n].update(fails=0, opens=0, open_until=0.0, cool_until=0.0, last_err="", last_ok=0.0)
        for d in _win.values():
            d.clear()


def call(kind: str, method: str, *args, **kw):
    """Tartib bo'yicha provayderlarni sinaydi; birinchi muvaffaqiyatli natija qaytadi. Xatolar yig'iladi.
    Qaytaradi (natija, provayder_nomi) emas — faqat natija; qaysi provayder ishlagani `last_used(kind)` da."""
    errors, tried = [], 0
    names_ = order(kind)
    for name in names_:
        a = _adapters[name]
        why = _skip_reason(name)
        if why:
            errors.append(f"{name}: {why}")
            continue
        if not _throttle(name, a):
            errors.append(f"{name}: tezlik limiti (kutish uzoq)")
            continue
        tried += 1
        t0 = time.perf_counter()
        _usage_add(name, calls=1)
        try:
            res = getattr(a, method)(*args, **kw)
        except ProviderError as e:
            _on_fail(name, e)
            errors.append(f"{name}: {e.kind}: {str(e)[:100]}")
            logging.warning("%s provayderi ishlamadi (%s): %s", name, e.kind, str(e)[:150])
            continue
        except Exception as e:  # noqa: BLE001
            ce = _wrap(e)
            _on_fail(name, ce)
            errors.append(f"{name}: {type(e).__name__}: {redact.scrub(str(e))[:100]}")
            logging.warning("%s provayderi ishlamadi: %s", name, redact.scrub(str(e))[:200])
            continue
        _on_ok(name, (time.perf_counter() - t0) * 1000)
        _last[kind] = name
        return res
    raise ChainError(kind, errors, all_skipped=tried == 0)


_last: dict[str, str] = {}


def last_used(kind: str) -> str:
    return _last.get(kind, "")


def _wrap(e: Exception) -> ProviderError:
    """Adapter boshqa tipdagi xato ko'targan bo'lsa — kind xususiyati bo'yicha tasniflaymiz (masalan cfai.CFError)."""
    k = getattr(e, "kind", "")
    if k in ("auth", "quota", "rate", "capacity"):
        return ProviderError({"capacity": "rate"}.get(k, k), str(e), getattr(e, "retry_at", 0.0))
    if k in ("server", "timeout", "network"):
        return ProviderError("server", str(e))
    return ProviderError("other", str(e))


# ---------------- hisobot ----------------
def health(name: str) -> dict:
    """Tarmoqsiz holat: yoqilgan/sozlangan/breaker/cooldown + bugungi hisob."""
    a = _adapters[name]
    why = _skip_reason(name)
    rt = _rt[name]
    state = "ENABLED" if not why else ("DISABLED" if why in ("o'chirilgan",) or "kiritilmagan" in why else "COOLDOWN")
    return {"name": name, "label": a.label or name, "kinds": list(a.kinds), "state": state, "reason": why, "model": a.model(),
            "keys": {k: bool((cfg.secret(k) or "").strip()) for k in a.key_names}, "rate_per_min": a.rate_per_min,
            "usage_today": usage_today(name), "last_error": rt["last_err"], "last_ok": rt["last_ok"], **a.extra_status()}


def report() -> str:
    lines = []
    for n in _adapters:
        h = health(n)
        icon = {"ENABLED": "🟢", "COOLDOWN": "🟡", "DISABLED": "⚪"}[h["state"]]
        u = h["usage_today"]
        lines.append(f"{icon} {n} [{','.join(h['kinds'])}] {h['state']}" + (f" — {h['reason']}" if h["reason"] else "")
                     + f"\n   model: {h['model'] or '—'} · bugun: {u['calls']} so'rov, {u['ok']} OK, {u['errors']} xato, kvota urilishi {u['quota_hits']}")
    for kind in KIND_ORDER_SETTING:
        lines.append(f"Tartib {kind}: " + " → ".join(order(kind) or ["—"]))
    return "\n".join(lines)


def test(name: str) -> dict:
    a = _adapters.get(name)
    if not a:
        return {"ok": False, "detail": "noma'lum provayder"}
    t0 = time.perf_counter()
    try:
        r = a.test()
    except Exception as e:  # noqa: BLE001
        r = {"ok": False, "detail": redact.scrub(f"{type(e).__name__}: {e}")[:160], "real": False}
    r.setdefault("ms", round((time.perf_counter() - t0) * 1000))
    return r


def http_get_json(url: str, headers: dict, timeout: float = 15.0) -> tuple[int, str]:
    """Adapter test() lari uchun yengil GET (kalit sarlavhada; URL ga kalit qo'yilmaydi)."""
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:     # noqa: S310
            return r.status, r.read(2000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read(500).decode("utf-8", "replace")
    except Exception as e:  # noqa: BLE001
        return 0, f"{type(e).__name__}"


# ---------------- ichki adapterlar ----------------
class GeminiAdapter(Adapter):
    name, label, kinds = "gemini", "Google Gemini", ("translate",)
    key_names = ("GEMINI_API_KEY_1",)
    model_setting, default_model = "gemini_models", "gemini-pro-latest,gemini-2.5-pro,..."

    def translate(self, texts, target, slots, hints, budgets):
        import cloud_dub
        return cloud_dub._gemini_translate(texts, target, slots, hints, budgets)        # noqa: SLF001

    def test(self):
        why = self.configured()
        if why:
            return {"ok": False, "detail": why, "ms": 0, "real": False}
        code, body = http_get_json("https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
                                   {"x-goog-api-key": cfg.secret("GEMINI_API_KEY_1")})
        return {"ok": code == 200, "detail": "" if code == 200 else f"HTTP {code}", "real": True}


class GroqAdapter(Adapter):
    name, label, kinds = "groq", "Groq", ("translate", "stt")
    key_names = ("GROQ_API_KEY",)
    model_setting, default_model = "groq_llm_model", "openai/gpt-oss-120b"

    def configured(self):
        if (cfg.get("groq_llm_model") or "").strip().lower() in ("off", "none", "false", "0"):
            return "o'chirilgan (groq_llm_model=off)"
        return "" if (cfg.get("groq_api_key") or cfg.secret("GROQ_API_KEY")) else "GROQ_API_KEY kiritilmagan"

    def translate(self, texts, target, slots, hints, budgets):
        import cloud_dub
        return cloud_dub._groq_translate(texts, target, slots, hints=hints, budgets=budgets)     # noqa: SLF001

    def transcribe(self, path, language=None):
        import cloud_dub
        key = cfg.get("groq_api_key") or cfg.secret("GROQ_API_KEY")
        if language:                                  # eski imzo (path, key) saqlanadi: language faqat berilganda uzatiladi
            return cloud_dub._groq_transcribe(path, key, language)  # noqa: SLF001
        return cloud_dub._groq_transcribe(path, key)  # noqa: SLF001

    def test(self):
        why = self.configured()
        if why:
            return {"ok": False, "detail": why, "ms": 0, "real": False}
        code, _ = http_get_json("https://api.groq.com/openai/v1/models", {"Authorization": "Bearer " + (cfg.get("groq_api_key") or cfg.secret("GROQ_API_KEY"))})
        return {"ok": code == 200, "detail": "" if code == 200 else f"HTTP {code}", "real": True}


class CloudflareAdapter(Adapter):
    name, label, kinds = "cloudflare", "Cloudflare Workers AI", ("translate", "stt")
    key_names = ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")
    model_setting, default_model = "cloudflare_ai_model", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    rate_per_min = 270          # hujjat: matn generatsiyasi 300/min (10% zaxira); Workers Paid modellari 20/min — 429 bilan boshqariladi

    def configured(self):
        import cfai
        return cfai.disabled_reason()

    def translate(self, texts, target, slots, hints, budgets):
        import cfai
        import cloud_dub
        res = cfai.translate_lines(texts, target, slots, hints, budgets, system_prompt=cloud_dub.dub_system_prompt(target),
                                   char_budget=cloud_dub.char_budget, cache=cloud_dub._tr_cache())   # noqa: SLF001
        cloud_dub._note_translator(f"Cloudflare Workers AI · {cfai.models()['llm']} (zaxira)")      # noqa: SLF001
        return res

    def transcribe(self, path, language=None):
        import cfai
        import cloud_dub
        total = cloud_dub.probe_duration(path)
        segs = cfai.transcribe(path, total, language) if language else cfai.transcribe(path, total)
        if not segs:
            raise ProviderError("other", "Cloudflare STT bo'sh natija qaytardi")
        return segs

    def test(self):
        import cfai
        r = cfai.self_test()
        return {"ok": r["ok"], "detail": (r.get("hint") or r.get("detail") or r.get("sample", "")), "ms": r.get("ms", 0), "real": r.get("real", False)}

    def extra_status(self):
        import cfai
        s = cfai.status()
        return {"cf_state": s["state"], "cf_models": s["models"]}


class CloudflareMTAdapter(CloudflareAdapter):
    name, label, kinds = "cloudflare_mt", "Cloudflare m2m100 (oxirgi chora)", ("translate",)
    model_setting, default_model = "cloudflare_mt_model", "@cf/meta/m2m100-1.2b"
    auto = False
    rate_per_min = 640

    def translate(self, texts, target, slots, hints, budgets):
        import cfai
        import cloud_dub
        res = cfai.m2m_translate(texts, target, cfg.get("cloudflare_mt_source") or "en")
        cloud_dub._note_translator("Cloudflare m2m100 (oxirgi zaxira — sifat past, kontekstsiz)")   # noqa: SLF001
        return [(r, None, None) for r in res]


def _register_builtins():
    for a in (GeminiAdapter(), GroqAdapter(), CloudflareAdapter(), CloudflareMTAdapter()):
        register(a)


_register_builtins()
