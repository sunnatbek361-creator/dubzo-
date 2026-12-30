"""50 video/kun (Asia/Tashkent), navbat, dublikat, crash recovery, dinamik parallellik, checkpoint (haqiqiy DB + asyncio; bosqichlar SOXTA)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, asyncio, json, time, tempfile, types
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = ":memory:"; os.environ["ADMIN_IDS"] = "999"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(); os.environ["MAX_ACTIVE_PER_USER"] = "0"   # v6.21: bu test umumiy kunlik chegarani tekshiradi (bitta soxta foydalanuvchi)
import db, config as cfg, capacity, jobqueue
sys.path.insert(0, os.path.join(os.environ["DUBZO_ROOT"], "scripts"))
import bench_queue_v68 as bq
SJob = bq.SJob
def new_q(): jobqueue._ready = False; return jobqueue.JobQueue(SJob)
'''


def run_body(body: str) -> str:
    p = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=dict(os.environ, DUBZO_ROOT=ROOT), timeout=200)
    if p.returncode != 0:
        raise AssertionError(p.stdout[-1500:] + "\n" + p.stderr[-2500:])
    return p.stdout


class CapacityTests(unittest.TestCase):
    def test_tashkent_day_boundaries(self):
        out = run_body(r'''
import datetime as dt
utc = lambda *a: dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp()
t1 = utc(2026, 12, 15, 18, 59, 59)             # Toshkent 23:59:59 (15-dek)
t2 = utc(2026, 12, 15, 19, 0, 0)               # Toshkent 00:00:00 (16-dek)
assert capacity.day_label(t1) == "2026-12-15" and capacity.day_label(t2) == "2026-12-16"
assert capacity.day_start(t2) == t2 and capacity.next_reset(t1) == t2 and capacity.day_start(t1) == utc(2026, 12, 14, 19, 0, 0)
assert capacity.next_reset(t2) - t2 == 86400
print("OK")''')
        self.assertIn("OK", out)

    def test_daily_cap_50_rollover_admin_raw_and_duplicates(self):
        out = run_body(r'''
async def go():
    q = new_q()
    assert cfg.get("global_daily_cap") == "50"
    ids = []
    for i in range(50):
        ids.append(await q.put(SJob(1, 1, "uz", f"f{i}", "uz", "bg", uniq=f"u{i}")))
    assert capacity.accepted_today() == 50 and capacity.snapshot()["left"] == 0
    try:
        await q.put(SJob(1, 1, "uz", "f50", "uz", "bg", uniq="u50")); raise SystemExit("51-job qabul qilinmasligi kerak")
    except capacity.DailyCapReached as e:
        assert (e.limit, e.used) == (50, 50) and e.resets_at > time.time()
    # faol dublikat: limit to'lgan bo'lsa ham mavjud ID qaytadi (yangi job yaratilmaydi)
    assert await q.put(SJob(1, 1, "uz", "f7", "uz", "bg", uniq="u7")) == ids[7] and capacity.accepted_today() == 50
    # admin exempt, raw (dublyajsiz) hisobga kirmaydi
    await q.put(SJob(1, 999, "uz", "fa", "uz", "bg", uniq="ua")); await q.put(SJob(1, 1, "uz", "fr", "uz", "raw", uniq="ur"))
    assert capacity.accepted_today() == 51, capacity.accepted_today()          # 50 + admin; raw hisobga kirmaydi
    assert db._x("SELECT COUNT(*) n FROM dub_jobs WHERE counts=1", (), "one")["n"] == 51   # 50 + admin; raw counts=0
    # bekor qilingan job limitni bo'shatadi
    await q.cancel(ids[0])
    capacity_used = capacity.accepted_today(); assert capacity_used == 50, capacity_used
    # admin exempt o'chirilsa admin ham to'xtaydi
    db.set_setting("daily_cap_admin_exempt", "0")
    try: await q.put(SJob(1, 999, "uz", "fb", "uz", "bg", uniq="ub")); raise SystemExit("admin ham cheklanadi")
    except capacity.DailyCapReached: pass
    # 00:00 (Toshkent) dan keyin yangi kun: kechagi joblar hisobga kirmaydi
    db._x("UPDATE dub_jobs SET created=created-86400*2", (), "rowcount")
    assert capacity.accepted_today() == 0
    await q.put(SJob(1, 1, "uz", "fnew", "uz", "bg", uniq="unew"))
    # limit sozlamasi: 0 = cheklovsiz
    db.set_setting("global_daily_cap", "0")
    for i in range(60): await q.put(SJob(1, 1, "uz", f"g{i}", "uz", "bg", uniq=f"g{i}"))
    print("OK")
asyncio.run(go())''')
        self.assertIn("OK", out)

    def test_crash_recovery_keeps_source_and_stage(self):
        out = run_body(r'''
async def go():
    db.set_setting("global_daily_cap", "0")
    src = tempfile.mktemp(suffix=".mp4"); open(src, "wb").write(b"video")
    q = new_q()
    jid = await q.put(SJob(1, 1, "uz", "", "uz", "bg", local_path=src))
    job = await q.get(); assert job.jid == jid
    q.set_stage(jid, "tts")                         # worker 'tts' bosqichida qulaydi
    assert db._x("SELECT status, stage FROM dub_jobs WHERE id=?", (jid,), "one")["stage"] == "tts"
    # --- restart: yangi JobQueue obyekti, xotira bo'sh ---
    q2 = new_q(); r = await q2.restore()
    assert r == {"restored": 1, "failed": 0}, r
    row = db._x("SELECT status, error FROM dub_jobs WHERE id=?", (jid,), "one"); assert row["status"] == "queued" and "davom ettirildi" in row["error"]
    assert os.path.exists(src), "manba fayl restartdan keyin ham bo'lishi kerak"
    job2 = await q2.get(); assert job2.jid == jid and job2.local_path == src
    # qayta urinish (xato): manba o'chirilmaydi; yakuniy muvaffaqiyatdan keyin o'chadi
    db.set_setting("dub_retries", "2")
    await q2.finish(job2, False, "RuntimeError: vaqtincha"); assert os.path.exists(src)
    assert db._x("SELECT status FROM dub_jobs WHERE id=?", (jid,), "one")["status"] == "queued"
    await q2.finish(job2, True, "", {"total": 1.0}); assert not os.path.exists(src)
    assert db._x("SELECT status, stage FROM dub_jobs WHERE id=?", (jid,), "one")["status"] == "done"
    # manba yo'qolgan job aniq 'failed' bo'ladi
    jid3 = await q2.put(SJob(1, 1, "uz", "", "uz", "bg", local_path="/nonexistent/x.mp4", uniq="z")); await q2.get()
    q3 = new_q(); r = await q3.restore(); assert r["failed"] == 1
    print("OK")
asyncio.run(go())''')
        self.assertIn("OK", out)

    def test_old_v67_database_migrates(self):
        out = run_body(r'''
db._x("DROP TABLE IF EXISTS dub_jobs", (), "rowcount")
db._x("""CREATE TABLE dub_jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, jkey TEXT, status TEXT, priority INTEGER DEFAULT 5, attempts INTEGER DEFAULT 0,
  payload TEXT, error TEXT DEFAULT '', stages TEXT DEFAULT '', created INTEGER, started INTEGER DEFAULT 0, finished INTEGER DEFAULT 0)""", (), "rowcount")
db._x("INSERT INTO dub_jobs(jkey,status,payload,created) VALUES('k','done','{}',?)", (int(time.time()),), "rowcount")
jobqueue._ready = False; jobqueue._init()
cols = {r["name"] for r in db._x("PRAGMA table_info(dub_jobs)", (), "all")}
assert {"stage", "counts"} <= cols
r = db._x("SELECT status, counts FROM dub_jobs", (), "one"); assert r["status"] == "done" and r["counts"] == 1
jobqueue._init()           # ikkinchi marta xatosiz
print("OK")''')
        self.assertIn("OK", out)

    def test_dynamic_concurrency_and_resource_reader(self):
        out = run_body(r'''
ok = {"mem_free_mb": 4000, "load_per_core": 0.3}
assert capacity.allowed_workers(4, ok) == 4
assert capacity.allowed_workers(4, {"mem_free_mb": 300, "load_per_core": 0.1}) == 1       # RAM tanqis
assert capacity.allowed_workers(4, {"mem_free_mb": 900, "load_per_core": 0.1}) == 2       # RAM chegarada (< 2x min_free)
assert capacity.allowed_workers(4, {"mem_free_mb": 4000, "load_per_core": 1.6}) == 2      # CPU band
assert capacity.allowed_workers(4, {"mem_free_mb": 4000, "load_per_core": 2.5}) == 1
assert capacity.allowed_workers(1, {"mem_free_mb": 10, "load_per_core": 9}) == 1
db.set_setting("dyn_concurrency", "0"); assert capacity.allowed_workers(4, {"mem_free_mb": 1, "load_per_core": 9}) == 4
db.set_setting("dyn_concurrency", "1"); db.set_setting("min_free_mb", "2000")
assert capacity.allowed_workers(4, {"mem_free_mb": 1500, "load_per_core": 0.1}) == 1
r = capacity.resources()
assert r["mem_total_mb"] > 0 and r["mem_free_mb"] > 0 and 0 <= r["mem_used_pct"] <= 100 and r["cores"] > 0 and r["source"] in ("cgroup", "proc"), r
print("OK")''')
        self.assertIn("OK", out)

    def test_stage_checkpoint(self):
        out = run_body(r'''
import stagecache
f = tempfile.mktemp(); open(f, "wb").write(b"audio-bytes")
n = []
def work(): n.append(1); return [[0.0, 1.5, "salom"]]
k = stagecache.file_key(f)
r1, h1 = stagecache.cached("stt", k, work); r2, h2 = stagecache.cached("stt", k, work)
assert (h1, h2, len(n)) == (False, True, 1) and r2 == [[0.0, 1.5, "salom"]]
assert stagecache.file_key(f, {"a": 1}) != k and stagecache.file_key(f, {"a": 1}) == stagecache.file_key(f, {"a": 1})
# accept=False: past sifatli natija saqlanmaydi
n.clear(); k2 = stagecache.file_key(f, "tr")
stagecache.cached("tr", k2, work, accept=lambda r: False); _, h = stagecache.cached("tr", k2, work, accept=lambda r: False); assert h is False and len(n) == 2
# o'chirilgan: har safar hisoblanadi
n.clear(); stagecache.cached("x", k, work, enabled=False); stagecache.cached("x", k, work, enabled=False); assert len(n) == 2
# buzuq fayl: qayta hisoblanadi
p = stagecache._root() / k / "stt.json"; p.write_text("{broken"); n.clear(); r, h = stagecache.cached("stt", k, work); assert h is False and len(n) == 1
# eskirgan papka tozalanadi
old = time.time() - 4 * 86400; os.utime(stagecache._root() / k, (old, old)); assert stagecache.purge() >= 1
print("OK")''')
        self.assertIn("OK", out)

    def test_queue_scenarios_parallel_is_bounded_not_50(self):
        out = run_body(r'''
async def go():
    for n, simul in ((1, False), (5, False), (10, False), (50, True)):
        r = await bq.run_scenario(n, 3, 0.2, simul)
        assert r["done"] == n and r["failed"] == 0, r
        assert r["peak_parallel"] <= 3, r                       # 50 ta qabul qilish != 50 ta parallel ishlash
        assert r["accept_ms_max"] < 250, r
        assert r["total_s"] >= r["ideal_s"] * 0.95, r            # ishlash vaqti workerlar soniga bog'liq (sehr yo'q)
    low = lambda: {"mem_free_mb": 300, "load_per_core": 0.2, "mem_total_mb": 8000, "mem_used_pct": 96.0, "cpu_pct": 0, "source": "sim"}
    r = await bq.run_scenario(4, 3, 0.2, True, res_fn=low); assert r["peak_parallel"] == 1 and r["done"] == 4, r
    print("OK")
asyncio.run(go())''')
        self.assertIn("OK", out)


if __name__ == "__main__":
    unittest.main()
