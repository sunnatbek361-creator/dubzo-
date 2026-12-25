"""Provayder salomatligi: circuit breaker, xatolar jurnali, sarf statistikasi."""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field

from .redact import scrub

log = logging.getLogger("tts.health")


class CircuitBreaker:
    """closed -> (N ketma-ket xato) -> open (cooldown) -> half-open (1 ta sinov) -> closed."""

    def __init__(self, name: str, threshold: int = 3, base_cooldown: float = 30.0,
                 max_cooldown: float = 900.0, clock=time.time):
        self.name = name
        self.threshold = threshold
        self.base = base_cooldown
        self.max = max_cooldown
        self._clock = clock
        self._lock = threading.Lock()
        self._fails = 0
        self._opens = 0
        self._open_until = 0.0
        self._probing = False
        self.reason = ""
        self._exhausted_until = 0.0

    def allow(self) -> bool:
        with self._lock:
            now = self._clock()
            if now < self._exhausted_until or now < self._open_until:
                return False
            if self._open_until:             # cooldown tugadi -> half-open: bitta sinov
                if self._probing:
                    return False
                self._probing = True
            return True

    def success(self):
        with self._lock:
            self._fails = 0
            self._opens = 0
            self._open_until = 0.0
            self._probing = False
            self.reason = ""

    def release(self):
        """Provayder javob berdi (xato bo'lsa ham u ish tashlamagan): sinov holatini bo'shatadi."""
        with self._lock:
            self._probing = False

    def failure(self, reason: str = ""):
        with self._lock:
            self._probing = False
            self._fails += 1
            self.reason = scrub(reason)[:200]
            if self._fails >= self.threshold or self._open_until:
                self._opens += 1
                cd = min(self.base * (2 ** (self._opens - 1)), self.max)
                self._open_until = self._clock() + cd
                log.warning("breaker OCHILDI provider=%s cooldown=%ds sabab=%s", self.name, cd, self.reason)

    def trip(self, seconds: float, reason: str):
        """Auth xatosi kabi holatlarda uzoq o'chirish."""
        with self._lock:
            self._probing = False
            self._open_until = self._clock() + seconds
            self.reason = scrub(reason)[:200]
        log.warning("provider=%s %ds ga o'chirildi: %s", self.name, seconds, self.reason)

    def exhaust(self, seconds: float, reason: str = "limit tugadi"):
        with self._lock:
            self._probing = False
            self._exhausted_until = self._clock() + seconds
            self.reason = scrub(reason)[:200]
        log.warning("provider=%s limit tugadi (%ds): %s", self.name, seconds, self.reason)

    def reset(self):
        with self._lock:
            self._fails = self._opens = 0
            self._open_until = self._exhausted_until = 0.0
            self._probing = False
            self.reason = ""

    def snapshot(self) -> dict:
        with self._lock:
            now = self._clock()
            if now < self._exhausted_until:
                state, until = "exhausted", self._exhausted_until
            elif now < self._open_until:
                state, until = "open", self._open_until
            else:
                state, until = "closed", 0.0
            return {"state": state, "retry_in": max(0, int(until - now)), "fails": self._fails, "reason": self.reason}


@dataclass
class ProviderStats:
    ok: int = 0
    fail: int = 0
    cached: int = 0
    chars: int = 0
    total_ms: float = 0.0
    last_error: str = ""
    last_error_ts: float = 0.0
    last_ok_ts: float = 0.0
    errors: deque = field(default_factory=lambda: deque(maxlen=30))

    @property
    def avg_ms(self) -> int:
        return int(self.total_ms / self.ok) if self.ok else 0


class Stats:
    """Xotiradagi hisoblagich + ixtiyoriy doimiy saqlash (usage_store.add)."""

    def __init__(self, usage_store=None, clock=time.time):
        self._lock = threading.Lock()
        self._by: dict[str, ProviderStats] = {}
        self.usage = usage_store
        self._clock = clock

    def _get(self, name: str) -> ProviderStats:
        return self._by.setdefault(name, ProviderStats())

    def record_ok(self, name: str, chars: int, ms: float, cached: bool = False):
        with self._lock:
            s = self._get(name)
            if cached:
                s.cached += 1
            else:
                s.ok += 1
                s.chars += chars
                s.total_ms += ms
                s.last_ok_ts = self._clock()
        if not cached:
            log.info("tts ok provider=%s chars=%d ms=%d", name, chars, ms)
            if self.usage:
                self.usage.add(name, ok=1, fail=0, chars=chars)

    def record_fail(self, name: str, kind: str, msg: str):
        msg = scrub(msg)[:200]
        with self._lock:
            s = self._get(name)
            s.fail += 1
            s.last_error = f"{kind}: {msg}"
            s.last_error_ts = self._clock()
            s.errors.append((self._clock(), kind, msg))
        log.warning("tts xato provider=%s tur=%s %s", name, kind, msg)
        if self.usage:
            self.usage.add(name, ok=0, fail=1, chars=0)

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            return {n: {"ok": s.ok, "fail": s.fail, "cached": s.cached, "chars": s.chars,
                        "avg_ms": s.avg_ms, "last_error": s.last_error,
                        "errors": list(s.errors)[-5:]} for n, s in self._by.items()}


class MemoryUsage:
    def __init__(self):
        self._lock = threading.Lock()
        self.rows: dict[tuple[str, str], list[int]] = {}

    @staticmethod
    def _day() -> str:
        return time.strftime("%Y-%m-%d", time.gmtime())

    def add(self, provider: str, ok: int, fail: int, chars: int):
        with self._lock:
            r = self.rows.setdefault((self._day(), provider), [0, 0, 0])
            r[0] += ok
            r[1] += fail
            r[2] += chars

    def chars_today(self, provider: str) -> int:
        with self._lock:
            return self.rows.get((self._day(), provider), [0, 0, 0])[2]

    def summary(self, days: int = 7) -> list[tuple]:
        with self._lock:
            return sorted(((d, p, *v) for (d, p), v in self.rows.items()), reverse=True)[: days * 8]


class DbUsage:
    """Doimiy saqlash: db.py dagi tts_usage jadvali (qayta ishga tushganda yo'qolmaydi)."""

    def __init__(self, db_module):
        self.db = db_module

    def add(self, provider: str, ok: int, fail: int, chars: int):
        try:
            self.db.tts_usage_add(provider, ok, fail, chars)
        except Exception:
            log.exception("usage saqlanmadi")

    def chars_today(self, provider: str) -> int:
        try:
            return self.db.tts_usage_chars_today(provider)
        except Exception:
            return 0

    def summary(self, days: int = 7) -> list[tuple]:
        try:
            return self.db.tts_usage_summary(days)
        except Exception:
            return []
