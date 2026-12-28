"""v6.13 — job holatlari (WAITING_ADMIN_REVIEW), restartdan tiklash, unikal ID, dublikat. SINTETIK: haqiqiy jobqueue + SQLite, ffmpeg/Telegram yo'q."""
import os, sys, subprocess, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, asyncio, tempfile, dataclasses, json
sys.path.insert(0, os.environ["DUBZO_ROOT"])
D = tempfile.mkdtemp()
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = os.path.join(D, "t.db")
import db, jobqueue
@dataclasses.dataclass
class Job:
    chat_id: int; user_id: int; lang: str; file_id: str; target: str; mode: str
    series_id: int = 0; ep: int = 0; title: str = ""; local_path: str = ""
def J(ep, fid="F", **k): return Job(1, 1, "uz", fid, "uz", "bg", 7, ep, **k)
def st(jid): return db._x("SELECT status, attempts FROM dub_jobs WHERE id=?", (jid,), "one")
'''


class R(unittest.TestCase):
    def _run(self, body):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-1800:])
        self.assertIn("OK", r.stdout)

    def test_waiting_admin_review_is_not_failure_not_retry_and_released_later(self):
        self._run(r'''
async def main():
    q = jobqueue.JobQueue(Job)
    a = await q.put(J(1)); b = await q.put(J(2))
    ja = await q.get(); jb = await q.get()
    await q.finish(ja, False, "WaitingAdminReview: 1 ta admin tekshiruvi kutilmoqda")     # a: admin kutadi
    await q.finish(jb, True)                                                              # b: boshqa job to'xtatilmaydi
    assert st(a)["status"] == "waiting_admin_review" and st(a)["attempts"] == 0, dict(st(a))
    assert st(b)["status"] == "done"
    assert await q.put(J(1)) == a, "waiting job dublikat sifatida qayta qo'shilmaydi"
    assert (await q.release(a)) == "navbatga qaytarildi"
    assert st(a)["status"] == "queued"
    assert (await q.release(a)) == "job admin tekshiruvini kutmayapti"                    # idempotent: ikki marta bo'shatilmaydi
    assert (await q.release(b)) == "job admin tekshiruvini kutmayapti"
    assert len({a, b}) == 2
asyncio.run(main()); print("OK")
''')

    def test_waiting_job_survives_restart_and_can_be_released(self):
        self._run(r'''
keep = os.path.join(D, "keep.mp4"); open(keep, "wb").write(b"x")
async def p1():
    q = jobqueue.JobQueue(Job)
    a = await q.put(J(1, fid="", local_path=keep)); j = await q.get()
    await q.finish(j, False, "WaitingAdminReview: kutadi")
    return a
a = asyncio.run(p1())
async def p2():
    q = jobqueue.JobQueue(Job)                                        # restart: xotira bo'sh
    r = await q.restore(); assert r == {"restored": 0, "failed": 0}, r   # waiting job avtomatik ishga tushmaydi
    assert st(a)["status"] == "waiting_admin_review"
    assert (await q.release(a)) == "navbatga qaytarildi"
    j = await asyncio.wait_for(q.get(), 5); assert j.ep == 1
asyncio.run(p2()); print("OK")
''')

    def test_waiting_job_with_lost_source_fails_clearly_not_silently(self):
        self._run(r'''
async def main():
    q = jobqueue.JobQueue(Job)
    a = await q.put(J(1, fid="", local_path=os.path.join(D, "yoq.mp4"))); j = await q.get()
    await q.finish(j, False, "WaitingAdminReview: x")
    q2 = jobqueue.JobQueue(Job)
    msg = await q2.release(a)
    assert "manba fayli yo'q" in msg, msg
    assert st(a)["status"] == "failed"
asyncio.run(main()); print("OK")
''')

    def test_real_failure_still_retries_and_quality_failure_goes_to_review(self):
        self._run(r'''
async def main():
    q = jobqueue.JobQueue(Job)
    a = await q.put(J(1)); j = await q.get()
    await q.finish(j, False, "QualityFailure: Dublyaj QA: TTS xato 3")          # 1-urinish: dub_retries doirasida qayta navbatga (mavjud xulq)
    assert st(a)["status"] == "queued", dict(st(a))
    db.set_setting("dub_retries", "0")
    j = await q.get(); await q.finish(j, False, "QualityFailure: Dublyaj QA: TTS xato 3")
    assert st(a)["status"] == "quality_review", dict(st(a))
asyncio.run(main()); print("OK")
''')


if __name__ == "__main__":
    unittest.main()
