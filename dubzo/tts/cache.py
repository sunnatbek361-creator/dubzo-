"""Disk keshi: bir xil matn+ovoz uchun API'ga qayta so'rov yubormaydi. Hajm va muddat bilan o'z-o'zini tozalaydi."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import threading
import time
from pathlib import Path

log = logging.getLogger("tts.cache")


def make_key(**parts) -> str:
    raw = json.dumps(parts, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


class AudioCache:
    def __init__(self, root: str | Path, ttl_days: float = 14.0, max_mb: float = 300.0, clock=time.time):
        self.root = Path(root)
        self.ttl = ttl_days * 86400
        self.max_bytes = int(max_mb * 1024 * 1024)
        self._clock = clock
        self._lock = threading.Lock()
        self._puts = 0
        self.root.mkdir(parents=True, exist_ok=True)
        self.prune()

    def _find(self, key: str) -> Path | None:
        for ext in ("mp3", "wav"):
            p = self.root / f"{key}.{ext}"
            if p.is_file() and p.stat().st_size > 0:
                return p
        return None

    def get(self, key: str) -> Path | None:
        p = self._find(key)
        if p is None:
            return None
        if self._clock() - p.stat().st_mtime > self.ttl:
            self._unlink(p)
            return None
        try:
            os.utime(p, None)       # LRU uchun
        except OSError:
            pass
        return p

    def put(self, key: str, src: Path, fmt: str) -> Path | None:
        if not src.is_file() or src.stat().st_size == 0:
            return None
        dst = self.root / f"{key}.{fmt}"
        tmp = self.root / f".{key}.{os.getpid()}.{threading.get_ident()}.tmp"
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dst)          # atomik: yarim yozilgan fayl ko'rinmaydi
        except OSError:
            log.exception("keshga yozilmadi")
            self._unlink(tmp)
            return None
        with self._lock:
            self._puts += 1
            do_prune = self._puts % 50 == 0
        if do_prune:
            self.prune()
        return dst

    @staticmethod
    def _unlink(p: Path):
        try:
            p.unlink()
        except OSError:
            pass

    def prune(self):
        """Muddati o'tgan va yarim qolgan fayllarni o'chiradi; hajm oshsa eng eskilarini."""
        now = self._clock()
        files = []
        try:
            entries = list(self.root.iterdir())
        except OSError:
            return
        for p in entries:
            try:
                st = p.stat()
            except OSError:
                continue
            if p.name.endswith(".tmp"):
                if now - st.st_mtime > 3600:
                    self._unlink(p)
                continue
            if now - st.st_mtime > self.ttl:
                self._unlink(p)
                continue
            files.append((st.st_mtime, st.st_size, p))
        total = sum(s for _, s, _ in files)
        for _, size, p in sorted(files):
            if total <= self.max_bytes:
                break
            self._unlink(p)
            total -= size

    def stats(self) -> dict:
        n = size = 0
        for p in self.root.glob("*.*"):
            if not p.name.endswith(".tmp"):
                n += 1
                size += p.stat().st_size
        return {"files": n, "mb": round(size / 1048576, 1)}
