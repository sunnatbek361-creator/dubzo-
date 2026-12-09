"""Thread-xavfsiz parallellik va tezlik cheklovi (bot har ish uchun alohida event loop ochadi)."""
from __future__ import annotations

import asyncio
import random
import threading
import time


class Gate:
    def __init__(self, max_concurrency: int = 2, min_interval: float = 0.0, clock=time.monotonic):
        self.max = max(1, int(max_concurrency))
        self.min_interval = max(0.0, float(min_interval))
        self._clock = clock
        self._lock = threading.Lock()
        self._active = 0
        self._next_ok = 0.0

    async def acquire(self):
        while True:
            with self._lock:
                now = self._clock()
                if self._active < self.max and now >= self._next_ok:
                    self._active += 1
                    self._next_ok = now + self.min_interval
                    return
            await asyncio.sleep(0.02 + random.random() * 0.02)

    def release(self):
        with self._lock:
            self._active = max(0, self._active - 1)

    def penalize(self, seconds: float):
        """429 bo'lganda: barcha chaqiruvchilar uchun kutish (provayder so'ragan vaqt)."""
        with self._lock:
            self._next_ok = max(self._next_ok, self._clock() + max(0.0, seconds))

    @property
    def active(self) -> int:
        with self._lock:
            return self._active

    async def __aenter__(self):
        await self.acquire()
        return self

    async def __aexit__(self, *exc):
        self.release()
