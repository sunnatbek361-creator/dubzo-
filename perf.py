"""v6.19: bosqichma-bosqich ishlash o'lchovi (har job uchun): boshlanish/tugash, davomiylik, qayta urinishlar, API kutish, CPU va RAM.

Hech qanday tashqi bog'liqlik yo'q; thread-xavfsiz. `perf.begin_job()` -> `perf.mark("stt")` ... -> `perf.finish_job()` (log + dict).
API chaqiruvlari (Gemini va h.k.) `perf.api(...)` bilan yoziladi: model, urinish raqami, holat, davomiylik, kutish (backoff/limit)."""
from __future__ import annotations

import logging
import os
import threading
import time
from contextlib import contextmanager

_lock = threading.Lock()
_tls = threading.local()


def _rss_mb() -> float:
    try:
        with open("/proc/self/statm") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    except Exception:  # noqa: BLE001
        return 0.0


class Job:
    def __init__(self, name: str = ""):
        self.name = name
        self.t0 = time.perf_counter()
        self.wall0 = time.time()
        self.cpu0 = time.process_time()
        self.stages: list[dict] = []
        self.api: list[dict] = []
        self._cur: dict | None = None
        self.peak_rss = _rss_mb()

    def mark(self, stage: str):
        now = time.perf_counter()
        self._close(now)
        self._cur = {"stage": stage, "start": round(now - self.t0, 3), "t": now, "cpu": time.process_time(), "api0": len(self.api)}

    def _close(self, now: float):
        c = self._cur
        if not c:
            return
        apis = self.api[c["api0"]:]
        self.peak_rss = max(self.peak_rss, _rss_mb())
        self.stages.append({
            "stage": c["stage"], "start": c["start"], "end": round(now - self.t0, 3), "sec": round(now - c["t"], 3),
            "cpu_s": round(time.process_time() - c["cpu"], 3),
            "api_calls": len(apis), "retries": sum(1 for a in apis if a.get("attempt", 1) > 1),
            "api_sec": round(sum(a.get("sec", 0.0) for a in apis), 2), "api_wait_sec": round(sum(a.get("wait", 0.0) for a in apis), 2),
            "rss_mb": round(_rss_mb(), 0)})
        self._cur = None

    def finish(self) -> dict:
        self._close(time.perf_counter())
        total = round(time.perf_counter() - self.t0, 3)
        slow = max(self.stages, key=lambda s: s["sec"])["stage"] if self.stages else ""
        return {"total_sec": total, "cpu_sec": round(time.process_time() - self.cpu0, 2), "peak_rss_mb": round(self.peak_rss, 0),
                "slowest": slow, "stages": self.stages, "api": self.api[-200:]}


def begin_job(name: str = "") -> Job:
    j = Job(name)
    _tls.job = j
    return j


def current() -> Job | None:
    return getattr(_tls, "job", None)


def adopt(job: Job | None):
    """Boshqa thread (masalan parallel Gemini jins tekshiruvi) shu job ga yozishi uchun."""
    _tls.job = job


def mark(stage: str):
    j = current()
    if j:
        j.mark(stage)


def api(kind: str, model: str, sec: float, status: str, attempt: int = 1, wait: float = 0.0, job: Job | None = None):
    rec = {"kind": kind, "model": model, "sec": round(sec, 2), "status": status, "attempt": attempt, "wait": round(wait, 2)}
    logging.info("PERF api %s model=%s try=%d status=%s sec=%.1f wait=%.1f", kind, model, attempt, status, sec, wait)
    j = job or current()
    if j:
        with _lock:
            j.api.append(rec)


def log_summary(s: dict):
    parts = " | ".join(f"{x['stage']}={x['sec']:.1f}s(api {x['api_calls']}/retry {x['retries']}/wait {x['api_wait_sec']:.0f}s)" for x in s["stages"])
    logging.info("PERF jami=%.1fs cpu=%.1fs rss=%.0fMB eng_sekin=%s :: %s", s["total_sec"], s["cpu_sec"], s["peak_rss_mb"], s["slowest"], parts)


@contextmanager
def timed(label: str):
    t = time.perf_counter()
    try:
        yield
    finally:
        logging.info("PERF %s %.2fs", label, time.perf_counter() - t)
