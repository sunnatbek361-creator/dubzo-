"""Navbat/parallellik benchmarki (v6.8). DIQQAT: bosqichlar SOXTA (sleep) — bu video pipeline tezligi EMAS, balki
qabul qilish, navbat, parallellik, resurs-gate, restart-tiklash MANTIG'ining haqiqiy (DB + asyncio) o'lchovi.
Ishga tushirish:  DB_PATH=:memory: BOT_TOKEN=1:x python scripts/bench_queue_v68.py [--json out.json]"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("MAX_ACTIVE_PER_USER", "0")   # v6.21: benchmark bitta soxta foydalanuvchi bilan ko'p job yuboradi
import capacity  # noqa: E402
import db  # noqa: E402
import jobqueue  # noqa: E402


@dataclasses.dataclass
class SJob:
    chat_id: int
    user_id: int
    lang: str
    file_id: str
    target: str
    mode: str
    series_id: int = 0
    ep: int = 0
    title: str = ""
    local_path: str = ""
    uniq: str = ""
    jid: int = 0


def _reset():
    db._x("DELETE FROM dub_jobs", (), "rowcount") if jobqueue._ready else None
    jobqueue._ready = False
    jobqueue._init()
    db._x("DELETE FROM dub_jobs", (), "rowcount")


async def run_scenario(n_jobs: int, workers: int, stage_s: float, simultaneous: bool, res_fn=None, cap_off=True) -> dict:
    """n_jobs ta job; `workers` — maksimum parallel; har job 4 bosqich (stage_s/4 dan)."""
    _reset()
    if cap_off:
        db.set_setting("global_daily_cap", "0")
    q = jobqueue.JobQueue(SJob)
    running = {"now": 0, "peak": 0, "ok": 0}
    done_evt = asyncio.Event()
    cpu = []
    allowed_trace = []

    async def worker(n):
        while True:
            while n >= capacity.allowed_workers(workers, res_fn() if res_fn else None):
                await asyncio.sleep(0.02)
            job = await q.get()
            running["now"] += 1
            running["peak"] = max(running["peak"], running["now"])
            for st in ("stt", "tr", "tts", "mux"):
                q.set_stage(job.jid, st)
                await asyncio.sleep(stage_s / 4)
            running["now"] -= 1
            await q.finish(job, True, "", {"total": stage_s})
            running["ok"] += 1
            if running["ok"] >= n_jobs:
                done_evt.set()

    async def sampler():
        while not done_evt.is_set():
            r = capacity.resources()
            cpu.append((r["cpu_pct"], r["mem_used_pct"]))
            allowed_trace.append(capacity.allowed_workers(workers, res_fn() if res_fn else None))
            await asyncio.sleep(0.1)

    t0 = time.perf_counter()
    accept_ms: list[float] = []

    async def submit(i):
        a = time.perf_counter()
        await q.put(SJob(1, 1, "uz", f"f{i}", "uz", "bg", title=str(i), uniq=f"u{i}"))
        accept_ms.append((time.perf_counter() - a) * 1000)

    tasks = [asyncio.create_task(worker(i)) for i in range(workers)]
    smp = asyncio.create_task(sampler())
    if simultaneous:
        await asyncio.gather(*[submit(i) for i in range(n_jobs)])
    else:
        for i in range(n_jobs):
            await submit(i)
    accepted_at = time.perf_counter() - t0
    await asyncio.wait_for(done_evt.wait(), timeout=120)
    total = time.perf_counter() - t0
    for t in tasks + [smp]:
        t.cancel()
    rows = db._x("SELECT created, started, finished, status, stage FROM dub_jobs", (), "all")
    waits = sorted(r["started"] - r["created"] for r in rows)
    ideal = -(-n_jobs // workers) * stage_s
    accept_ms.sort()
    return {"jobs": n_jobs, "workers": workers, "stage_s": stage_s, "simultaneous": simultaneous,
            "accepted_all_in_s": round(accepted_at, 3), "accept_ms_p50": round(accept_ms[len(accept_ms) // 2], 2),
            "accept_ms_max": round(accept_ms[-1], 2), "total_s": round(total, 2), "ideal_s": round(ideal, 2),
            "peak_parallel": running["peak"], "done": sum(r["status"] == "done" for r in rows),
            "failed": sum(r["status"] == "failed" for r in rows), "wait_s_max(1s granularity)": max(waits) if waits else 0,
            "last_stage": sorted({r["stage"] for r in rows}), "cpu_pct_max": max((c for c, _ in cpu), default=0),
            "mem_used_pct_max": max((m for _, m in cpu), default=0), "min_allowed": min(allowed_trace or [workers])}


async def main(out: str | None):
    res = []
    for n, simul in ((1, False), (5, False), (10, False), (50, False), (50, True)):
        res.append(await run_scenario(n, 3, 0.4, simul))
    # resurs tanqisligi: RAM kam -> bitta job
    low = lambda: {"mem_free_mb": 300, "load_per_core": 0.2, "mem_total_mb": 8000, "mem_used_pct": 96.0, "cpu_pct": 10, "source": "sim"}  # noqa: E731
    res.append(await run_scenario(6, 3, 0.4, True, res_fn=low))
    print(json.dumps(res, indent=1))
    if out:
        json.dump(res, open(out, "w"), indent=1)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None))
