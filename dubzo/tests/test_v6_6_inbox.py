"""v6.6 variant D: admin bergan fayllarni avtomatik kataloglash (inbox://). REAL fayl, REAL ffprobe/ffmpeg; dublyaj navbati soxta."""
import os
import re
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BODY = r'''
import os, sys, asyncio, tempfile, subprocess, types, shutil, hashlib
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
import db, importer, sources, webvideo, netsafe
inbox = os.path.join(d, "inbox", "wasteland"); os.makedirs(inbox)
def mk(name, color, secs):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=160x284:d={secs}:r=10",
                    "-f", "lavfi", "-i", f"sine=frequency={300+len(name)*10}:d={secs}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", os.path.join(inbox, name)], check=True)
mk("Episode 1.mp4", "red", 2); mk("EP 2.mp4", "green", 2); mk("3-qism.mp4", "blue", 2)
shutil.copy(os.path.join(inbox, "EP 2.mp4"), os.path.join(inbox, "E04.mp4"))        # 4-qism = 2-qism nusxasi (takroriy)
open(os.path.join(inbox, "5 Episode.mp4"), "wb").write(b"")                          # bo'sh fayl
open(os.path.join(inbox, "6.mp4"), "wb").write(b"<html>not a video</html>" * 5)     # video emas
open(os.path.join(inbox, "cover.webp"), "wb").write(b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\0" * 40)   # rasm — kataloglanmaydi
open(os.path.join(inbox, "notes.txt"), "w").write("x")

async def go():
    a, info = await importer.resolve("inbox://wasteland")
    assert [e.number for e in info.episodes] == [1, 2, 3, 4, 5, 6], [e.number for e in info.episodes]
    assert any("cover.webp" in n or "notes" in n for n in info.notes) is False        # rasm/txt umuman ro'yxatga kirmaydi
    sid = db.create_series("Wasteland", "Wasteland", "", 6)
    class Q:
        def __init__(s): s.jobs = []
        async def put(s, job):
            s.jobs.append(job)
            p = os.path.join(d, f"dub{job.ep}.mp4"); open(p, "wb").write(b"dubbed")
            db.upsert_episode(job.series_id, job.ep, "uz", p, 0, "", 2.0)
    q = Q()
    class Bot:
        async def send_message(s, *a, **k): pass
    jc = lambda *x, **k: types.SimpleNamespace(chat_id=x[0], user_id=x[1], lang=x[2], file_id=x[3], target=x[4], mode=x[5], series_id=x[6], ep=x[7], **k)
    importer.DUB_WAIT_S = 5
    res = await importer.run_import(Bot(), 1, 1, info, a, sid, [1, 2, 3, 4, 5, 6], queue=q, job_cls=jc)
    return sid, info, res, q
sid, info, res, q = asyncio.run(go())
ssid = db.source_series_get(info.source_id)["id"]
rows = {r["episode_number"]: r for r in db.source_items(ssid)}
st = {n: r["status"] for n, r in rows.items()}
assert st[1] == st[2] == st[3] == "done", st                      # haqiqiy ffprobe, haqiqiy mp4
assert all(abs(rows[n]["duration"] - 2.0) < 0.6 for n in (1, 2, 3)), [rows[n]["duration"] for n in (1, 2, 3)]
assert len(rows[1]["sha1"]) == 64                                  # SHA-256
assert st[4] == "done" and rows[4]["dup_of"] == 2 and "takroriy" in rows[4]["error"], (st[4], rows[4]["dup_of"], rows[4]["error"])
assert st[5] == "failed" and "bo'sh" in rows[5]["error"], rows[5]["error"]
assert st[6] == "failed" and "video emas" in rows[6]["error"], rows[6]["error"]
assert res["done"] == 3 and res["cached"] == 1 and res["failed"] == 2, res
assert sorted(j.ep for j in q.jobs) == [1, 2, 3]                   # takroriy 4-qism qayta dublyaj qilinmadi; xato qismlar navbatni to'xtatmadi
t = importer.status_text()
assert "⏱" in t and "1: 0:02" in t and "takroriy fayllar" in t and "4=2" in t, t
# path traversal
try:
    importer._take_inbox("inbox://../../etc/passwd", __import__("pathlib").Path(d) / "x"); raise SystemExit("traversal ruxsat berildi")
except ValueError: pass
# qayta import: mavjud qismlar qayta ishlanmaydi
plan = importer.make_plan([1, 2, 3, 4, 5, 6], importer.usable_episodes(sid), "auto")
assert plan.numbers == [4, 5, 6] or set(plan.numbers) >= {5, 6}, plan
print("OK")
'''


@unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg yo'q")
class InboxTests(unittest.TestCase):
    def test_real_files_validate_sha256_duplicate_and_continue_after_errors(self):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", BODY], capture_output=True, text=True, env=env, timeout=100, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn("OK", r.stdout)

    def test_telegram_upload_caption_is_not_treated_as_dubbing(self):
        src = open(os.path.join(ROOT, "filters.py"), encoding="utf-8").read()
        self.assertIsNotNone(re.search(r'startswith\("inbox "\)', src))
        adm = open(os.path.join(ROOT, "admin.py"), encoding="utf-8").read()
        self.assertIn("async def inbox_upload", adm)
        self.assertNotIn("20 * 1024 * 1024", adm)   # v6.10: botning o'z 20 MB cheklovi olib tashlangan


if __name__ == "__main__":
    unittest.main()
