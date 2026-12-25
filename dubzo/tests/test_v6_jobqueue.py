"""Doimiy dublyaj navbati: ID, ustuvorlik, dublikat, pauza, bekor, retry, restartdan tiklash, bosqich statistikasi."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, asyncio, tempfile, dataclasses, json
sys.path.insert(0, os.environ["DUBZO_ROOT"])
D = tempfile.mkdtemp()
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = os.path.join(D, "t.db")
import db, jobqueue, jobs
@dataclasses.dataclass
class Job:
    chat_id: int; user_id: int; lang: str; file_id: str; target: str; mode: str
    series_id: int = 0; ep: int = 0; title: str = ""; local_path: str = ""
def J(ep, fid="F", **k): return Job(1, 1, "uz", fid, "uz", "bg", 7, ep, **k)
def run(c): return asyncio.run(c)
async def take(q, n=1):
    return [await asyncio.wait_for(q.get(), 5) for _ in range(n)]
'''


class JobQueueTests(unittest.TestCase):
    def _run(self, body):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-1800:])
        self.assertIn("OK", r.stdout)

    def test_ids_priority_fifo_and_dedupe(self):
        self._run(r'''
async def main():
    q = jobqueue.JobQueue(Job)
    a = await q.put(J(1)); b = await q.put(J(2)); c = await q.put(J(3), priority=1)
    assert len({a, b, c}) == 3
    assert await q.put(J(2)) == b                                   # faol dublikat qayta qo'shilmaydi
    assert q.qsize() == 3
    got = [j.ep for j in await take(q, 3)]
    assert got == [3, 1, 2], got                                    # ustuvorlik, so'ng kelish tartibi
    assert db._x("SELECT COUNT(*) n FROM dub_jobs WHERE status='running'", (), "one")["n"] == 3
asyncio.run(main()); print("OK")
''')

    def test_pause_resume_cancel_hold(self):
        self._run(r'''
async def main():
    q = jobqueue.JobQueue(Job)
    await q.pause()
    a = await q.put(J(1)); b = await q.put(J(2)); c = await q.put(J(3))
    try:
        await asyncio.wait_for(q.get(), 1.5); raise SystemExit("pauzada job berildi")
    except asyncio.TimeoutError:
        pass
    assert "bekor" in await q.cancel(a)
    assert await q.hold(b, True) == "ok"
    await q.resume()
    j = await asyncio.wait_for(q.get(), 5); assert j.ep == 3, j.ep   # bekor va ushlab turilganlar o'tkazib yuboriladi
    assert await q.hold(b, False) == "ok"
    j = await asyncio.wait_for(q.get(), 5); assert j.ep == 2
    assert await q.cancel(99999) == "topilmadi"
asyncio.run(main()); print("OK")
''')

    def test_retry_then_fail_and_done_stats(self):
        self._run(r'''
import config as cfg
db.set_setting("dub_retries", "1")
async def main():
    q = jobqueue.JobQueue(Job)
    real = asyncio.get_running_loop().call_later
    asyncio.get_running_loop().call_later = lambda d, f: real(0.05, f)       # kutish qisqartirildi
    jid = await q.put(J(1))
    j = await q.get(); await q.finish(j, False, "RuntimeError: tarmoq")      # 1-urinish yiqildi -> avtomatik qayta navbatga
    assert db._x("SELECT status FROM dub_jobs WHERE id=?", (jid,), "one")["status"] == "queued"
    j = await asyncio.wait_for(q.get(), 5); assert j.jid == jid
    await q.finish(j, False, "RuntimeError: yana")                           # 2-urinish: limit tugadi -> failed
    r = db._x("SELECT * FROM dub_jobs WHERE id=?", (jid,), "one"); assert r["status"] == "failed" and r["attempts"] == 2, dict(r)
    assert "faqat failed" not in await q.retry(jid)                          # failed -> qayta urinish mumkin (file_id bor)
    j = await asyncio.wait_for(q.get(), 5); await q.finish(j, True, "", {"download": 2.0, "tts": 30.0, "total": 40.0})
    j2 = await q.put(J(2)); x = await q.get(); await q.finish(x, True, "", {"download": 4.0, "tts": 10.0, "total": 20.0})
    p = q.perf(); assert p["done"] == 2 and p["failed"] == 0 and p["slowest"] == "tts", p
    assert p["stages"]["download"]["avg"] == 3.0
    y = await q.put(J(3)); z = await q.get(); await q.finish(z, False, "")    # xatosiz matn (masalan fayl katta) — retry yo'q
    assert db._x("SELECT status FROM dub_jobs WHERE id=?", (y,), "one")["status"] == "failed"
asyncio.run(main()); print("OK")
''')

    def test_restore_after_restart(self):
        self._run(r'''
async def phase1():
    q = jobqueue.JobQueue(Job)
    keep = os.path.join(D, "keep.mp4"); open(keep, "wb").write(b"x")
    a = await q.put(J(1))                                            # ishlayotgan paytda "restart"
    b = await q.put(J(2, fid="", local_path=keep))
    c = await q.put(J(3, fid="", local_path=os.path.join(D, "yoq.mp4")))   # fayli yo'qolgan
    d = await q.put(J(4), priority=1)
    j = await q.get(); assert j.ep == 4                              # running holatda qoldi
    return a, b, c, d
a, b, c, d = run(phase1())
async def phase2():
    q = jobqueue.JobQueue(Job)                                       # yangi jarayon — xotira bo'sh, DB qolgan
    r = await q.restore(); assert r == {"restored": 3, "failed": 1}, r
    order = [j.ep for j in await take(q, 3)]
    assert order == [4, 1, 2], order                                 # ustuvorlik saqlangan; yarim qolgan (4) tiklandi
    st = {x["id"]: x["status"] for x in db._x("SELECT id,status FROM dub_jobs", (), "all")}
    assert st[c] == "failed"
run(phase2()); print("OK")
''')

    def test_tracker_stage_timings(self):
        self._run(r'''
t = [0.0]
tr = jobs.Tracker(clock=lambda: t[0])
k = tr.start(J(1)); t[0] = 2; tr.stage(k, "transkripsiya"); t[0] = 12; tr.stage(k, "tts"); t[0] = 42
tm = tr.finish(k, True)
assert tm["boshlandi"] == 2 and tm["transkripsiya"] == 10 and tm["tts"] == 30 and tm["total"] == 42, tm
assert tr.recent[0]["stages"]["tts"] == 30
print("OK")
''')


if __name__ == "__main__":
    unittest.main()
