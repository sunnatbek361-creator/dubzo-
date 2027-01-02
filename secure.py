"""v6.21 — xavfsizlik qatlami: rate limit, HTTP sarlavhalari (CSP/clickjacking), Origin (CSRF) tekshiruvi, so'rov hajmi,
audit/xavfsizlik hodisalari, log maskalash, fayl turini haqiqiy bayt bo'yicha tekshirish, xavfsiz fayl nomi.

Halol cheklovlar:
- Rate limit XOTIRADA (bitta jarayon): Railway'da bitta replika uchun yetarli, bir nechta replikada har biri o'z hisobini yuritadi.
- IP manzil proksi sarlavhasidan olinadi (Railway); proksidan tashqari to'g'ridan-to'g'ri so'rovda soxtalashtirish mumkin.
- Content-Length bo'lmagan (chunked) so'rovlar hajm tekshiruvidan o'tmaydi — ular uchun har yo'lning o'z limiti bor.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import os
import re
import time
from collections import deque
from urllib.parse import urlparse

log = logging.getLogger("secure")

# ---------------------------------------------------------------- sozlamalar (config bo'lmaganda testlar uchun ham ishlaydi)
_DEFAULTS = {
    "rl_user_per_min": 150, "rl_ip_per_min": 400, "rl_admin_per_min": 90, "rl_heavy_per_min": 12, "rl_ad_event_per_min": 60,
    "rl_fail_per_10min": 20, "auth_max_age_s": 86400, "admin_auth_max_age_s": 14400, "max_json_kb": 256, "max_admin_kb": 16384,
    "bot_rl_per_min": 25, "max_active_per_user": 3, "sec_alert_cooldown_s": 600,
}


def setting(key: str):
    try:
        import config as cfg
        v = cfg.get(key)
        if v not in (None, ""):
            return type(_DEFAULTS[key])(float(v)) if isinstance(_DEFAULTS.get(key), (int, float)) else v
    except Exception:  # noqa: BLE001
        pass
    return _DEFAULTS.get(key)


# ---------------------------------------------------------------- rate limit
class RateLimiter:
    """Siljuvchi oyna. allow(bucket, key, limit, window) -> (ok, retry_after_s). Xotira chegaralangan."""

    def __init__(self, max_keys: int = 50000):
        self._h: dict[tuple, deque] = {}
        self.max_keys = max_keys

    def allow(self, bucket: str, key, limit: int, window: float = 60.0, now: float | None = None) -> tuple[bool, float]:
        now = time.monotonic() if now is None else now
        k = (bucket, key)
        q = self._h.get(k)
        if q is None:
            if len(self._h) >= self.max_keys:
                self._gc(now)
            q = self._h[k] = deque()
        while q and now - q[0] >= window:
            q.popleft()
        if len(q) >= limit:
            return False, max(0.1, window - (now - q[0]))
        q.append(now)
        return True, 0.0

    def _gc(self, now: float):
        for k in [k for k, q in self._h.items() if not q or now - q[-1] > 600]:
            self._h.pop(k, None)
        if len(self._h) >= self.max_keys:                      # hamon to'la bo'lsa eng eskilarini tashlaymiz
            for k in list(self._h)[: self.max_keys // 10]:
                self._h.pop(k, None)

    def reset(self):
        self._h.clear()


limiter = RateLimiter()


def hit(bucket: str, key, limit: int, window: float = 60.0) -> tuple[bool, float]:
    return limiter.allow(bucket, key, int(limit), window)


# ---------------------------------------------------------------- IP va kontekst
_SALT = hashlib.sha256(("sec:" + (os.environ.get("BOT_TOKEN") or "x")).encode()).digest()


def ip_hash(ip: str) -> str:
    """IP ning qaytarib bo'lmaydigan qisqa izi (loglarda xom IP saqlanmaydi)."""
    return hashlib.sha256(_SALT + (ip or "").encode()).hexdigest()[:12]


def client_ip(scope_or_request) -> str:
    """Proksi (Railway) qo'ygan manzil: x-real-ip, bo'lmasa x-forwarded-for ning OXIRGI (proksi qo'shgan) elementi."""
    try:
        if hasattr(scope_or_request, "headers") and hasattr(scope_or_request, "client"):
            h = {k.lower(): v for k, v in scope_or_request.headers.items()}
            peer = scope_or_request.client.host if scope_or_request.client else ""
        else:
            h = {k.decode().lower(): v.decode("latin-1") for k, v in scope_or_request.get("headers", [])}
            c = scope_or_request.get("client")
            peer = c[0] if c else ""
    except Exception:  # noqa: BLE001
        return ""
    xr = h.get("x-real-ip", "").strip()
    if xr:
        return xr[:45]
    xf = h.get("x-forwarded-for", "")
    if xf:
        return xf.split(",")[-1].strip()[:45]
    return peer[:45]


CTX: contextvars.ContextVar[dict] = contextvars.ContextVar("sec_ctx", default={})


def ctx() -> dict:
    return CTX.get() or {}


# ---------------------------------------------------------------- log maskalash
_REDACT = [
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"), "<bot-token>"),
    (re.compile(r"\b(?:AIza|AQ\.|gsk_|sk_|vlk_|gapi_)[A-Za-z0-9_.-]{16,}"), "<api-key>"),
    (re.compile(r"(?i)\b(bearer|authorization:?)\s+[A-Za-z0-9._~+/=-]{12,}"), r"\1 <hidden>"),
    (re.compile(r"(?i)(x-init-data|init_?data)([=:\s\"']+)[^\s\"'&]{20,}"), r"\1\2<hidden>"),
    (re.compile(r"\bhash=[0-9a-f]{64}\b"), "hash=<hidden>"),
    (re.compile(r"(/tg/)[A-Za-z0-9_-]{8,}"), r"\1<secret>"),
    (re.compile(r"(/(?:media|media_dub|s|r)/)[A-Za-z0-9._-]{20,}"), r"\1<token>"),
    (re.compile(r"(?i)((?:api[_-]?key|token|secret|password|passwd)[\"']?\s*[=:]\s*[\"']?)[^\s\"'&,}]{6,}"), r"\1<hidden>"),
]


def redact(s: str) -> str:
    for rx, rep in _REDACT:
        s = rx.sub(rep, s)
    return s


class RedactFilter(logging.Filter):
    """Barcha log yozuvlaridan kalit/token/initData ni maskalaydi (uvicorn.access dagi /tg/<secret>, /media/<token> ham)."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
            red = redact(msg)
            if red != msg:
                record.msg, record.args = red, ()
        except Exception:  # noqa: BLE001
            pass
        return True


def install_log_redaction():
    f = RedactFilter()
    root = logging.getLogger()
    for h in root.handlers:
        if not any(isinstance(x, RedactFilter) for x in h.filters):
            h.addFilter(f)
    for name in ("uvicorn", "uvicorn.access", "uvicorn.error", "aiogram", "httpx"):
        lg = logging.getLogger(name)
        for h in lg.handlers:
            if not any(isinstance(x, RedactFilter) for x in h.filters):
                h.addFilter(f)
    if not any(isinstance(x, RedactFilter) for x in root.filters):
        root.addFilter(f)


# ---------------------------------------------------------------- audit va hodisalar
_alert_last: dict[str, float] = {}
_notify = None            # async def (text) -> None ; main/api o'rnatadi (adminlarga yuborish)


def set_notifier(fn):
    global _notify
    _notify = fn


def event(kind: str, actor: int = 0, detail: str = "", ip: str = "", alert: bool = False):
    """Xavfsizlik hodisasini DB ga yozadi (xato bo'lsa ham asosiy ish to'xtamaydi); alert=True bo'lsa adminlarga (throttle bilan) xabar."""
    ip = ip or ctx().get("ip", "")
    try:
        import db
        db.sec_add(kind, actor, ip, redact(str(detail)))
    except Exception:  # noqa: BLE001
        log.warning("security event yozilmadi: %s", kind)
    log.warning("SECURITY %s actor=%s ip=%s %s", kind, actor, ip, redact(str(detail))[:120])
    if alert and _notify is not None:
        now = time.monotonic()
        if now - _alert_last.get(kind, -1e9) >= float(setting("sec_alert_cooldown_s")):
            _alert_last[kind] = now
            try:
                import asyncio
                loop = asyncio.get_running_loop()
                loop.create_task(_safe_notify(f"🛡 Xavfsizlik: {kind}\n{redact(str(detail))[:200]}"))
            except RuntimeError:
                pass


async def _safe_notify(text: str):
    try:
        if _notify is not None:
            await _notify(text)
    except Exception:  # noqa: BLE001
        pass


def audit(actor: int, action: str, target: str = "", detail: str = "", ok: bool = True):
    try:
        import db
        db.audit_add(actor, action, target, redact(str(detail)), ctx().get("ip", ""), ok)
    except Exception:  # noqa: BLE001
        log.warning("audit yozilmadi: %s", action)


# ---------------------------------------------------------------- HTTP sarlavhalari
TG_FRAMES = "https://web.telegram.org https://*.telegram.org https://telegram.org"
CSP = ("default-src 'self'; "
       "script-src 'self' 'unsafe-inline' https://telegram.org https://sad.adsgram.ai; "      # miniapp inline skriptlardan foydalanadi (nonce keyingi bosqich)
       "style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data: blob: https:; media-src 'self' blob: https://*.adsgram.ai; "
       "connect-src 'self' https://*.adsgram.ai; "
       "frame-src 'self' about: https://*.adsgram.ai; "
       "object-src 'none'; base-uri 'none'; form-action 'self'; "
       f"frame-ancestors {TG_FRAMES}")

_csp_cache = (0.0, "enforce")


def csp_header() -> tuple[bytes, bytes] | None:
    """csp_mode: enforce (standart) | report (faqat hisobot — uchinchi tomon reklama SDK buzilsa tezkor o'tish uchun) | off."""
    global _csp_cache
    now = time.monotonic()
    if now - _csp_cache[0] > 30:
        try:
            import config as cfg
            _csp_cache = (now, str(cfg.get("csp_mode") or "enforce").lower())
        except Exception:  # noqa: BLE001
            _csp_cache = (now, "enforce")
    m = _csp_cache[1]
    if m == "off":
        return None
    return (b"content-security-policy-report-only" if m == "report" else b"content-security-policy", CSP.encode())


SEC_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"permissions-policy", b"geolocation=(), camera=(), microphone=(), payment=()"),
    (b"cross-origin-opener-policy", b"same-origin"),
]


def _json_response(status: int, body: bytes = b'{"detail":"error"}', extra=None):
    hdr = [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()), *(extra or [])]
    return status, hdr, body


def _csp_list():
    h = csp_header()
    return [h] if h else []


class SecurityMiddleware:
    """Sof ASGI: IP rate limit, so'rov hajmi, Origin (CSRF), sarlavhalar, kontekst (ip/method/path). Streaming (video) ga xalaqit bermaydi."""

    EXEMPT_RL = ("/health",)
    HEAVY = ("/api/play", "/api/play_dub", "/api/invoice")

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path, method = scope.get("path", ""), scope.get("method", "GET")
        ip = client_ip(scope)
        tok = CTX.set({"ip": ip_hash(ip), "ip_raw": ip, "method": method, "path": path})
        try:
            blocked = self._precheck(scope, path, method, ip)
            if blocked:
                status, hdr, body = blocked
                await send({"type": "http.response.start", "status": status, "headers": hdr + SEC_HEADERS + _csp_list()})
                await send({"type": "http.response.body", "body": body})
                return

            async def send2(msg):
                if msg["type"] == "http.response.start":
                    hdrs = list(msg.get("headers", []))
                    have = {k.lower() for k, _ in hdrs}
                    for k, v in SEC_HEADERS + _csp_list():
                        if k not in have:
                            hdrs.append((k, v))
                    if path.startswith("/api/") and b"cache-control" not in have:
                        hdrs.append((b"cache-control", b"no-store"))
                    msg = {**msg, "headers": hdrs}
                await send(msg)
            await self.app(scope, receive, send2)
        finally:
            CTX.reset(tok)

    def _precheck(self, scope, path: str, method: str, ip: str):
        if path.startswith("/tg/") or path in self.EXEMPT_RL:
            return None                                   # Telegram webhook: o'z maxfiy kaliti bilan himoyalangan
        hdr = {k.decode().lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        # 1) IP bo'yicha umumiy limit (statik fayl/video ham, lekin yuqori chegara bilan)
        ok, ra = hit("ip", ip or "?", setting("rl_ip_per_min") * (3 if path.startswith(("/media", "/s/")) else 1))
        if not ok:
            event("rate_limit_ip", detail=f"{method} {path[:40]}")
            return _json_response(429, extra=[(b"retry-after", str(int(ra) + 1).encode())])
        if path.startswith("/api/") and path in self.HEAVY:
            ok, ra = hit("heavy_ip", ip or "?", setting("rl_heavy_per_min") * 3)
            if not ok:
                event("rate_limit_heavy", detail=path)
                return _json_response(429, extra=[(b"retry-after", str(int(ra) + 1).encode())])
        # 2) CSRF: brauzer Origin yuborsa u o'z domenimiz bo'lishi kerak (Mini App kimlik sarlavhasi cookie emas, shuning uchun qo'shimcha qatlam)
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            org = hdr.get("origin")
            if org and org != "null":
                host = hdr.get("host", "")
                if urlparse(org).netloc.lower() != host.lower():
                    event("csrf_origin", detail=f"{method} {path[:40]} origin={urlparse(org).netloc[:40]}")
                    return _json_response(403)
            elif org == "null":
                return _json_response(403)
            # 3) hajm (Content-Length bo'yicha)
            try:
                cl = int(hdr.get("content-length", "0") or 0)
            except ValueError:
                return _json_response(400)
            big_ok = path.startswith(("/api/admin/upload/chunk", "/api/admin/poster/", "/api/admin/ads/upload"))
            lim = (setting("max_admin_kb") if path.startswith("/api/admin/") and big_ok else setting("max_json_kb")) * 1024
            if path.startswith("/api/") and cl > lim and not path.startswith("/api/admin/upload/chunk"):
                event("body_too_big", detail=f"{path[:40]} {cl}")
                return _json_response(413)
        return None


def install(app):
    """FastAPI ilovasiga o'rnatish + umumiy xato ishlovchilar (stack trace/ichki ma'lumot chiqmaydi)."""
    from fastapi.exceptions import RequestValidationError
    from fastapi.responses import JSONResponse
    app.add_middleware(SecurityMiddleware)

    async def _unhandled(request, exc):
        log.error("API xato: %s %s -> %s", request.method, request.url.path, type(exc).__name__)
        return JSONResponse({"detail": "server"}, status_code=500)

    async def _invalid(request, exc):
        return JSONResponse({"detail": "invalid"}, status_code=422)

    app.add_exception_handler(Exception, _unhandled)
    app.add_exception_handler(RequestValidationError, _invalid)


# ---------------------------------------------------------------- fayl xavfsizligi
def safe_filename(name: str, default: str = "file", max_len: int = 80) -> str:
    """Foydalanuvchi nomidan xavfsiz fayl nomi: yo'l ajratgichlar, nnol bayt, boshqaruv belgilari, bo'sh/nuqta nomlar yo'q."""
    name = os.path.basename(str(name or "").replace("\\", "/"))
    name = re.sub(r"[\x00-\x1f\x7f]", "", name)
    name = re.sub(r"[^\w .()\-]", "_", name, flags=re.UNICODE).strip(" .")
    name = re.sub(r"\.{2,}", ".", name)
    name = name.lstrip("-. ")                 # v6.23: '-i'/'--exec=...' kabi nom buyruq opsiyasi sifatida talqin qilinmasin
    return (name[:max_len] or default)


_MAGIC = [
    ("mp4/mov", lambda b: len(b) >= 12 and b[4:8] == b"ftyp"),
    ("mp4/mov", lambda b: len(b) >= 12 and b[4:8] in (b"moov", b"mdat", b"free", b"wide", b"skip")),
    ("mkv/webm", lambda b: b[:4] == b"\x1a\x45\xdf\xa3"),
    ("avi", lambda b: b[:4] == b"RIFF" and b[8:12] == b"AVI "),
    ("wav", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WAVE"),
    ("flv", lambda b: b[:3] == b"FLV"),
    ("mpegts", lambda b: len(b) > 188 * 3 and b[0] == 0x47 and b[188] == 0x47 and b[376] == 0x47),
    ("mpeg", lambda b: b[:4] in (b"\x00\x00\x01\xba", b"\x00\x00\x01\xb3")),
    ("ogg", lambda b: b[:4] == b"OggS"),
    ("mp3", lambda b: b[:3] == b"ID3" or (len(b) > 2 and b[0] == 0xFF and (b[1] & 0xE0) == 0xE0)),
    ("m4a/3gp", lambda b: len(b) >= 12 and b[4:8] == b"ftyp"),
    ("flac", lambda b: b[:4] == b"fLaC"),
    ("asf/wmv", lambda b: b[:4] == b"\x30\x26\xb2\x75"),
]
_BAD_HEAD = (b"MZ", b"\x7fELF", b"#!", b"<?php", b"<html", b"<!DOC", b"<script", b"PK\x03\x04", b"%PDF", b"Rar!", b"\xca\xfe\xba\xbe")


def sniff_media(path: str) -> str:
    """Faylning HAQIQIY (bayt imzosi) formatini qaytaradi; media bo'lmasa ValueError. Kengaytma/MIME ga ishonilmaydi."""
    with open(path, "rb") as f:
        head = f.read(1024)
    if len(head) < 12:
        raise ValueError("fayl juda kichik yoki bo'sh")
    low = head.lstrip()[:8].lower()
    for bad in _BAD_HEAD:
        if head.startswith(bad) or low.startswith(bad.lower()):
            raise ValueError("bu media fayl emas (bajariladigan/hujjat/arxiv/matn)")
    for name, fn in _MAGIC:
        try:
            if fn(head):
                return name
        except Exception:  # noqa: BLE001
            continue
    raise ValueError("fayl formati tanilmadi (video/audio imzosi yo'q)")


_MIME_FAMILY = {
    "video/mp4": {"mp4/mov", "m4a/3gp"}, "video/quicktime": {"mp4/mov"}, "video/3gpp": {"mp4/mov", "m4a/3gp"}, "video/x-m4v": {"mp4/mov"},
    "video/x-matroska": {"mkv/webm"}, "video/webm": {"mkv/webm"}, "video/x-msvideo": {"avi"}, "video/avi": {"avi"},
    "video/mpeg": {"mpeg", "mpegts"}, "video/mp2t": {"mpegts"}, "video/x-flv": {"flv"}, "video/ogg": {"ogg"},
    "video/x-ms-wmv": {"asf/wmv"}, "audio/mpeg": {"mp3"}, "audio/mp4": {"mp4/mov", "m4a/3gp"}, "audio/x-m4a": {"mp4/mov", "m4a/3gp"},
    "audio/wav": {"wav"}, "audio/x-wav": {"wav"}, "audio/ogg": {"ogg"}, "audio/flac": {"flac"}, "audio/webm": {"mkv/webm"},
}


def mime_matches(declared: str, sniffed: str) -> bool:
    """E'lon qilingan MIME haqiqiy (bayt imzosi) formatga mosmi. Noma'lum/umumiy MIME (octet-stream) — mos deb olinadi,
    chunki Telegram ko'pincha shunday beradi; ma'lum MIME bo'lib imzosi boshqa bo'lsa (masalan video/mp4, ichida AVI) — mos EMAS."""
    d = (declared or "").lower().split(";")[0].strip()
    if not d or d in ("application/octet-stream", "binary/octet-stream"):
        return True
    fam = _MIME_FAMILY.get(d)
    if fam is not None:
        return sniffed in fam
    if d.startswith(("video/", "audio/")):
        return True                       # ro'yxatda yo'q, lekin media imzosi allaqachon tasdiqlangan
    return False                          # application/pdf, text/html, image/... va h.k. — dublyaj uchun media emas


def check_premium_payment(uid: int, payload: str, currency: str, amount: int, plans: dict) -> int:
    """v6.21: premium faqat serverimiz bergan hisob-faktura bilan: payload premium:<kun>:<uid>, uid to'lovchiga teng, valyuta XTR,
    summa tarifga teng. Qaytaradi: kunlar soni; mos kelmasa ValueError."""
    parts = (payload or "").split(":")
    if len(parts) != 3 or parts[0] != "premium" or not parts[1].isdigit() or not parts[2].isdigit():
        raise ValueError("payload")
    days, puid = int(parts[1]), int(parts[2])
    if puid != uid or currency != "XTR":
        raise ValueError("owner/currency")
    price = next((st for d, st in plans.values() if d == days), None)
    if price is None or int(price) != int(amount):
        raise ValueError("amount")
    return days
