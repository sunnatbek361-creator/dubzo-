"""Bosqich natijalari (checkpoint) — worker/konteyner qayta ishga tushsa, qimmat bosqichlar (STT, tarjima) qaytadan chaqirilmaydi.

Kalit = kirish fayli (audio) SHA-256 + qo'shimcha kontekst; natija JSON fayl: STORAGE_DIR/checkpoints/<kalit>/<bosqich>.json
(Railway volume'da saqlanadi). Faqat matn/raqam saqlanadi (kalit, ovoz yoki video emas). 3 kundan eski papkalar tozalanadi.
Eslatma: TTS bo'laklari alohida `TTS_CACHE_DIR` keshida, tarjima bo'laklari `trcache` (bazada) da saqlanadi — ular ham qayta ishlatiladi.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import tempfile
import time
from pathlib import Path

TTL = 3 * 86400


def _root() -> Path:
    base = os.environ.get("STORAGE_DIR") or os.path.join(tempfile.gettempdir(), "dubzo_storage")
    p = Path(base) / "checkpoints"
    p.mkdir(parents=True, exist_ok=True)
    return p


def file_key(path: str, extra="") -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    if extra != "":
        h.update(json.dumps(extra, sort_keys=True, ensure_ascii=False, default=str).encode())
    return h.hexdigest()[:40]


def cached(stage: str, key: str, fn, enabled: bool = True, accept=None):
    """fn() natijasi JSON-serializatsiya qilinadigan bo'lishi kerak (tuple -> list bo'ladi; chaqiruvchi qayta tuple qiladi)."""
    if not enabled:
        return fn(), False
    d = _root() / key
    f = d / f"{stage}.json"
    try:
        if f.exists() and time.time() - f.stat().st_mtime < TTL:
            data = json.loads(f.read_text(encoding="utf-8"))
            logging.info("checkpoint: %s tiklandi (%s)", stage, key[:8])
            return data, True
    except (OSError, ValueError):
        logging.warning("checkpoint o'qilmadi, qayta hisoblanadi: %s", stage)
    res = fn()
    if accept is not None and not accept(res):          # masalan, past sifatli zaxira tarjima keshga yozilmaydi
        return res, False
    try:
        d.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(res, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)                       # atomik: yarim yozilgan fayl qolmaydi
    except (OSError, TypeError, ValueError):
        logging.warning("checkpoint yozilmadi: %s", stage)
    return res, False


def purge(now: float | None = None) -> int:
    n = 0
    for d in _root().iterdir():
        try:
            if d.is_dir() and (now or time.time()) - d.stat().st_mtime > TTL:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n
