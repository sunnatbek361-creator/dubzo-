"""Parallel ishlar holati (navbat monitori). Thread-xavfsiz: ishchilar bir nechta asyncio task + thread.

DUB_WORKERS (standart 3): bir vaqtda nechta video ishlanadi. Provayder limitlari (Gate) ishlar orasida UMUMIY —
ko'p ishchi ham provayder cheklovlarini buzmaydi.
"""
from __future__ import annotations

import threading
import time
from collections import deque

MAX_WORKERS = 8


def worker_count(raw) -> int:
    try:
        n = int(float(raw))
    except (TypeError, ValueError):
        n = 3
    return max(1, min(MAX_WORKERS, n))


class Tracker:
    def __init__(self, clock=time.time):
        self._lock = threading.Lock()
        self._clock = clock
        self._seq = 0
        self.running: dict[int, dict] = {}
        self.recent: deque = deque(maxlen=30)
        self.done = 0
        self.failed = 0

    @staticmethod
    def label(job) -> str:
        if getattr(job, "series_id", 0):
            return f"№{job.series_id} · {job.ep}-qism · {job.target} · {job.mode}"
        return f"dublyaj · {job.target} · {job.mode}"

    def start(self, job, worker: int = 0) -> int:
        with self._lock:
            self._seq += 1
            now = self._clock()
            self.running[self._seq] = {"label": self.label(job), "stage": "boshlandi", "since": now, "worker": worker,
                                       "stage_since": now, "timings": {}}
            return self._seq

    def stage(self, key: int, stage: str):
        with self._lock:
            if key in self.running:
                r = self.running[key]
                now = self._clock()
                r["timings"][r["stage"]] = round(r["timings"].get(r["stage"], 0.0) + now - r["stage_since"], 2)   # oldingi bosqich vaqti
                r["stage"], r["stage_since"] = stage, now

    def finish(self, key: int, ok: bool, error: str = "") -> dict:
        """Tugatadi va bosqichlar bo'yicha vaqtni (soniya) qaytaradi: {bosqich: sekund, ..., 'total': ...}."""
        with self._lock:
            info = self.running.pop(key, None)
            if info is None:
                return {}
            now = self._clock()
            tm = dict(info["timings"])
            tm[info["stage"]] = round(tm.get(info["stage"], 0.0) + now - info["stage_since"], 2)
            tm["total"] = round(now - info["since"], 2)
            if ok:
                self.done += 1
            else:
                self.failed += 1
            self.recent.appendleft({"label": info["label"], "ok": ok, "error": error[:200],
                                    "seconds": round(self._clock() - info["since"], 1), "stages": tm})
            return tm

    def snapshot(self, queued: int) -> dict:
        with self._lock:
            now = self._clock()
            return {"queued": queued, "done": self.done, "failed": self.failed,
                    "running": [{"label": r["label"], "stage": r["stage"], "seconds": round(now - r["since"]), "worker": r["worker"]}
                                for r in sorted(self.running.values(), key=lambda x: x["since"])],
                    "recent": list(self.recent)[:10]}


tracker = Tracker()
