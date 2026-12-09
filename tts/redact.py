"""API kalitlarini loglar, xato matnlari va Telegram xabarlaridan yashirish."""
from __future__ import annotations

import logging
import re
import threading

_lock = threading.Lock()
_secrets: set[str] = set()
_PATTERNS = [
    re.compile(r"(?i)(xi-api-key|x-api-key|authorization|api[_-]?key|token)(\s*[:=]\s*)(?:bearer\s+)?[^\s,;'\"&]+"),
    re.compile(r"\bsk_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\bvlk_[A-Za-z0-9]{8,}\b"),
    re.compile(r"\bgsk_[A-Za-z0-9]{12,}\b"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{25,}\b"),       # Telegram bot token
]


def register(secret: str | None):
    if secret and len(secret) >= 6:
        with _lock:
            _secrets.add(secret)


def scrub(text) -> str:
    s = str(text)
    with _lock:
        known = sorted(_secrets, key=len, reverse=True)
    for sec in known:
        if sec in s:
            s = s.replace(sec, "***")
    s = _PATTERNS[0].sub(lambda m: f"{m.group(1)}{m.group(2)}***", s)
    for p in _PATTERNS[1:]:
        s = p.sub("***", s)
    return s


def _reset_for_tests():
    with _lock:
        _secrets.clear()


class Secret:
    """Kalit o'rami: repr/str hech qachon qiymatni ko'rsatmaydi."""
    __slots__ = ("_v",)

    def __init__(self, value: str):
        self._v = (value or "").strip().strip("'\"")
        register(self._v)

    def reveal(self) -> str:
        return self._v

    def __bool__(self):
        return bool(self._v)

    def __repr__(self):
        return "Secret(***)" if self._v else "Secret(empty)"

    __str__ = __repr__


_installed = False


def install_log_redaction():
    """Barcha log yozuvlariga scrub() qo'llaydi (bir marta)."""
    global _installed
    if _installed:
        return
    _installed = True
    old = logging.getLogRecordFactory()

    def factory(*args, **kwargs):
        rec = old(*args, **kwargs)
        try:
            msg = rec.getMessage()
            clean = scrub(msg)
            if clean != msg:
                rec.msg, rec.args = clean, ()
        except Exception:
            pass
        return rec

    logging.setLogRecordFactory(factory)
