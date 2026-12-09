import asyncio
import threading
import time
import unittest

from tests import helpers  # noqa: F401
from tests import stubs

stubs.install()
import jobs
from runner import Job


def mkjob(sid=1, ep=1, mode="dub"):
    return Job(1, 1, "uz", "", "uz", mode, sid, ep)


class TrackerTests(unittest.TestCase):
    def test_lifecycle_and_snapshot(self):
        t = jobs.Tracker()
        k1, k2 = t.start(mkjob(5, 1), 0), t.start(mkjob(5, 2, "raw"), 1)
        t.stage(k1, "stt")
        snap = t.snapshot(queued=7)
        self.assertEqual(snap["queued"], 7)
        self.assertEqual({r["label"] for r in snap["running"]}, {"№5 · 1-qism · uz · dub", "№5 · 2-qism · uz · raw"})
        self.assertIn("stt", [r["stage"] for r in snap["running"]])
        t.finish(k1, True)
        t.finish(k2, False, "boom")
        snap = t.snapshot(0)
        self.assertEqual((snap["done"], snap["failed"], snap["running"]), (1, 1, []))
        self.assertEqual(snap["recent"][0]["error"], "boom")

    def test_thread_safe_under_load(self):
        t = jobs.Tracker()

        def work(i):
            for j in range(200):
                k = t.start(mkjob(i, j), i)
                t.stage(k, "x")
                t.finish(k, j % 5 != 0)
        th = [threading.Thread(target=work, args=(i,)) for i in range(8)]
        [x.start() for x in th]
        [x.join() for x in th]
        s = t.snapshot(0)
        self.assertEqual(s["done"] + s["failed"], 1600)
        self.assertEqual(s["running"], [])

    def test_worker_count_clamped(self):
        self.assertEqual([jobs.worker_count(x) for x in ("3", "0", "99", "x", None, 2)], [3, 1, 8, 3, 3, 2])


class ParallelismTests(unittest.TestCase):
    def test_n_workers_process_queue_concurrently(self):
        """Worker modeli: N ta vazifa bitta navbatdan oladi -> umumiy vaqt ~ ishlar/N."""
        async def go(n, jobs_n=6, dur=0.15):
            q = asyncio.Queue()
            for i in range(jobs_n):
                q.put_nowait(i)
            peak = {"now": 0, "max": 0}

            async def worker():
                while True:
                    try:
                        q.get_nowait()
                    except asyncio.QueueEmpty:
                        return
                    peak["now"] += 1
                    peak["max"] = max(peak["max"], peak["now"])
                    await asyncio.sleep(dur)
                    peak["now"] -= 1
            t0 = time.perf_counter()
            await asyncio.gather(*[worker() for _ in range(n)])
            return time.perf_counter() - t0, peak["max"]
        t1, p1 = asyncio.run(go(1))
        t3, p3 = asyncio.run(go(3))
        self.assertEqual((p1, p3), (1, 3))
        self.assertLess(t3, t1 / 2)


if __name__ == "__main__":
    unittest.main()
