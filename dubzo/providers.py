"""Ko'p-provayderli registry + API router — v6.7.

Registry (bazada): provayder (tur, endpoint, priority, kvota, rate limit, concurrency, yoqilgan/o'chiq) va uning kalitlari
(SHIFRLANGAN: Fernet; master kalit DUBZO_MASTER_KEY yoki BOT_TOKEN'dan olinadi). Kalit soniga sun'iy limit YO'Q.
Router: priority bo'yicha; kalit bo'yicha concurrency/rate-limit/kunlik kvota; 429 -> kutish va qayta urinish, keyin keyingi kalit/provayder;
5xx/timeout -> fallback; ketma-ket xatolarda circuit breaker; 401/403 -> kalit o'chiriladi. Kalit qiymati hech qachon log/javobga chiqmaydi.
DIQQAT: bu registry+router yangi provayderlar uchun tayyor qatlam. Mavjud Gemini/Groq/TTS chaqiruvlari o'zlarining kalit-halqasi va
fallback mantig'ida ishlashda davom etadi (ular hali bu routerga ko'chirilmagan).
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import time
from dataclasses import dataclass, field

import db

KINDS = ("transcription", "translation", "tts", "speaker", "metadata")
BREAKER_FAILS = 3
BREAKER_BASE = 30.0         # soniya; har keyingi ochilishda ikki baravar (maks 15 daqiqa)
_ready = False


class ProviderError(Exception):
    def __init__(self, status: int = 0, msg: str = "", retry_after: float = 0.0):
        super().__init__(msg or f"HTTP {status}")
        self.status, self.retry_after = status, retry_after


class NoProvider(Exception):
    pass


def _fernet():
    from cryptography.fernet import Fernet
    seed = os.environ.get("DUBZO_MASTER_KEY") or os.environ.get("BOT_TOKEN") or ""
    if not seed:
        raise RuntimeError("DUBZO_MASTER_KEY yoki BOT_TOKEN kerak (kalitlarni shifrlash uchun)")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(("dubzo-keys:" + seed).encode()).digest()))


def encrypt(s: str) -> str:
    return _fernet().encrypt(s.encode()).decode()


def decrypt(s: str) -> str:
    return _fernet().decrypt(s.encode()).decode()


def mask(s: str) -> str:
    return (s[:3] + "…" + s[-2:]) if len(s) > 10 else "…"


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS api_providers(
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, name TEXT UNIQUE, endpoint TEXT DEFAULT '', priority INTEGER DEFAULT 100,
        enabled INTEGER DEFAULT 1, daily_quota INTEGER DEFAULT 0, rate_per_min INTEGER DEFAULT 0, concurrency INTEGER DEFAULT 2,
        created INTEGER)""")
    db._x("""CREATE TABLE IF NOT EXISTS api_keys(
        id INTEGER PRIMARY KEY AUTOINCREMENT, provider_id INTEGER, label TEXT DEFAULT '', secret_enc TEXT, enabled INTEGER DEFAULT 1,
        used_day TEXT DEFAULT '', used_today INTEGER DEFAULT 0, errors INTEGER DEFAULT 0, last_ok INTEGER DEFAULT 0,
        last_error TEXT DEFAULT '', disabled_reason TEXT DEFAULT '', created INTEGER)""")
    _ready = True


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


# ---------- registry ----------
def add_provider(kind: str, name: str, endpoint: str = "", priority: int = 100, daily_quota: int = 0, rate_per_min: int = 0,
                 concurrency: int = 2) -> int:
    _init()
    if kind not in KINDS:
        raise ValueError("tur: " + " | ".join(KINDS))
    name = name.strip().lower()
    if not name or not name.replace("_", "").replace("-", "").isalnum() or len(name) > 40:
        raise ValueError("nom: lotin harf/raqam/_/-")
    if endpoint and not endpoint.startswith("https://"):
        raise ValueError("endpoint https:// bilan boshlanishi kerak")
    if db._x("SELECT id FROM api_providers WHERE name=?", (name,), "one"):
        raise ValueError("bunday provayder bor")
    return db._x("INSERT INTO api_providers(kind,name,endpoint,priority,daily_quota,rate_per_min,concurrency,created) VALUES(?,?,?,?,?,?,?,?)",
                 (kind, name, endpoint, int(priority), max(0, int(daily_quota)), max(0, int(rate_per_min)), max(1, int(concurrency)), int(time.time())))


def _prov(name: str):
    _init()
    r = db._x("SELECT * FROM api_providers WHERE name=?", (name.strip().lower(),), "one")
    if not r:
        raise ValueError("provayder topilmadi")
    return r


def add_key(provider: str, secret: str, label: str = "") -> int:
    p = _prov(provider)
    if not 8 <= len(secret) <= 400 or any(c.isspace() for c in secret):
        raise ValueError("kalit shakli noto'g'ri")
    from tts.redact import register
    register(secret)                                    # loglarda niqoblanadi
    return db._x("INSERT INTO api_keys(provider_id,label,secret_enc,created) VALUES(?,?,?,?)",
                 (p["id"], label[:40], encrypt(secret), int(time.time())))


def set_enabled(provider: str, on: bool) -> None:
    p = _prov(provider)
    db._x("UPDATE api_providers SET enabled=? WHERE id=?", (int(on), p["id"]))


def set_priority(provider: str, prio: int) -> None:
    p = _prov(provider)
    db._x("UPDATE api_providers SET priority=? WHERE id=?", (int(prio), p["id"]))


def key_enabled(key_id: int, on: bool) -> bool:
    _init()
    return bool(db._x("UPDATE api_keys SET enabled=?, disabled_reason=CASE WHEN ? THEN '' ELSE 'admin' END, errors=0 WHERE id=?",
                      (int(on), int(on), key_id), "rowcount"))


def delete_provider(provider: str) -> None:
    p = _prov(provider)
    db._x("DELETE FROM api_keys WHERE provider_id=?", (p["id"],))
    db._x("DELETE FROM api_providers WHERE id=?", (p["id"],))


def listing() -> list[dict]:
    """Qiymatsiz holat: kalit faqat niqoblangan ko'rinishda emas — umuman ko'rsatilmaydi (id, label, holat)."""
    _init()
    out = []
    for p in db._x("SELECT * FROM api_providers ORDER BY kind, priority, id", (), "all"):
        keys = db._x("SELECT id,label,enabled,used_day,used_today,errors,last_ok,last_error,disabled_reason FROM api_keys WHERE provider_id=? ORDER BY id",
                     (p["id"],), "all")
        out.append({**dict(p), "keys": [dict(k) for k in keys]})
    return out


def report() -> str:
    rows = listing()
    if not rows:
        return "Provayder yo'q. /provadd <tur> <nom> [https-endpoint] [priority]"
    out = []
    for p in rows:
        ok = [k for k in p["keys"] if k["enabled"]]
        out.append(f"{'🟢' if p['enabled'] and ok else '⚪'} {p['name']} [{p['kind']}] prio={p['priority']} kalit={len(ok)}/{len(p['keys'])} "
                   f"kvota={p['daily_quota'] or '∞'}/kun rate={p['rate_per_min'] or '∞'}/min parallel={p['concurrency']}")
        for k in p["keys"][:50]:
            st = "✅" if k["enabled"] else f"⛔{k['disabled_reason']}"
            out.append(f"   #{k['id']} {k['label'] or '-'} {st} bugun={k['used_today'] if k['used_day'] == _day() else 0} xato={k['errors']}"
                       + (f" · {k['last_error'][:40]}" if k["last_error"] else ""))
    return "\n".join(out)


# ---------- router ----------
@dataclass
class _KeyState:
    sem: asyncio.Semaphore
    window: list = field(default_factory=list)       # oxirgi daqiqadagi so'rov vaqtlari
    cooldown_until: float = 0.0                       # 429 dan keyin


@dataclass
class _Breaker:
    fails: int = 0
    opened: int = 0
    until: float = 0.0


class Router:
    """Soat/uyqu injektsiya qilinadi (testlar uchun). Holat xotirada; kalit statistikasi bazada."""

    def __init__(self, clock=time.monotonic, sleep=asyncio.sleep, max_retries_429: int = 2, retry_base: float = 1.0):
        self.clock, self.sleep, self.max429, self.retry_base = clock, sleep, max_retries_429, retry_base
        self.ks: dict[int, _KeyState] = {}
        self.br: dict[int, _Breaker] = {}
        self.log: list[str] = []                      # qiymatsiz hodisalar (test/diagnostika)

    def _state(self, kid: int, conc: int) -> _KeyState:
        if kid not in self.ks:
            self.ks[kid] = _KeyState(asyncio.Semaphore(max(1, conc)))
        return self.ks[kid]

    def _candidates(self, kind: str, exclude: set[int]):
        _init()
        now = self.clock()
        out = []
        for p in db._x("SELECT * FROM api_providers WHERE kind=? AND enabled=1 ORDER BY priority, id", (kind,), "all"):
            b = self.br.get(p["id"])
            if b and b.until > now:
                continue                              # circuit breaker ochiq
            keys = []
            for k in db._x("SELECT * FROM api_keys WHERE provider_id=? AND enabled=1 ORDER BY id", (p["id"],), "all"):
                if k["id"] in exclude:
                    continue
                st = self._state(k["id"], p["concurrency"])
                used = k["used_today"] if k["used_day"] == _day() else 0
                if p["daily_quota"] and used >= p["daily_quota"]:
                    continue                          # kvota tugagan -> keyingi kalit/provayder
                if st.cooldown_until > now:
                    continue
                if p["rate_per_min"]:
                    st.window = [t for t in st.window if now - t < 60]
                    if len(st.window) >= p["rate_per_min"]:
                        continue
                keys.append((st.sem._value, -k["id"], k))     # eng bo'sh kalit birinchi
            keys.sort(key=lambda t: (-t[0], -t[1]))
            if keys:
                out.append((p, [t[2] for t in keys]))
        return out

    async def call(self, kind: str, fn, *, tried_limit: int = 50):
        """fn(provider_row, api_key_str) -> natija; xato bo'lsa ProviderError(status) / asyncio.TimeoutError. Qaytaradi: (natija, provayder_nomi)."""
        exclude: set[int] = set()
        last: Exception | None = None
        for _ in range(tried_limit):
            cands = self._candidates(kind, exclude)
            if not cands:
                break
            p, keys = cands[0]
            k = keys[0]
            st = self._state(k["id"], p["concurrency"])
            for attempt in range(self.max429 + 1):
                async with st.sem:                    # bir kalitga ortiqcha parallel so'rov yo'q
                    st.window.append(self.clock())
                    try:
                        res = await fn(p, decrypt(k["secret_enc"]))
                    except ProviderError as e:
                        last = e
                        if e.status == 429:
                            wait = e.retry_after or self.retry_base * (2 ** attempt)
                            self.log.append(f"429 {p['name']}#{k['id']} kutish={wait:g}")
                            if attempt < self.max429:
                                pass                  # sleep semafordan tashqarida
                            else:
                                st.cooldown_until = self.clock() + max(wait, 30.0)
                                exclude.add(k["id"])
                                break
                        elif e.status in (401, 403):
                            db._x("UPDATE api_keys SET enabled=0, disabled_reason='auth', last_error=? WHERE id=?", (f"HTTP {e.status}", k["id"]))
                            self.log.append(f"auth {p['name']}#{k['id']}")
                            exclude.add(k["id"])
                            break
                        else:                         # 5xx, 4xx boshqa
                            self._fail(p, k, f"HTTP {e.status}")
                            exclude.add(k["id"])
                            break
                    except (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError) as e:
                        last = e
                        self._fail(p, k, type(e).__name__)
                        exclude.add(k["id"])
                        break
                    else:
                        self._ok(p, k)
                        return res, p["name"]
                await self.sleep(wait)                # 429: semafordan chiqib kutamiz
        raise NoProvider(f"{kind}: ishlaydigan provayder/kalit yo'q" + (f" (oxirgi xato: {type(last).__name__})" if last else ""))

    def _ok(self, p, k):
        today = _day()
        used = (k["used_today"] if k["used_day"] == today else 0) + 1
        db._x("UPDATE api_keys SET used_day=?, used_today=?, errors=0, last_ok=?, last_error='' WHERE id=?", (today, used, int(time.time()), k["id"]))
        self.br.pop(p["id"], None)

    def _fail(self, p, k, why: str):
        db._x("UPDATE api_keys SET errors=errors+1, last_error=? WHERE id=?", (why, k["id"]))
        b = self.br.setdefault(p["id"], _Breaker())
        b.fails += 1
        self.log.append(f"fail {p['name']}#{k['id']} {why}")
        if b.fails >= BREAKER_FAILS:
            b.opened += 1
            b.fails = 0
            b.until = self.clock() + min(BREAKER_BASE * 2 ** (b.opened - 1), 900.0)
            self.log.append(f"breaker {p['name']} {b.until - self.clock():g}s")


ROUTER = Router()
