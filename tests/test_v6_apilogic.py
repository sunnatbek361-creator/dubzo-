"""api.py mantiqi (soxta fastapi bilan): initData imzosi, admin himoyasi, Premium boshqaruvi, play eshigi.
BLOCKED (bu yerda tekshirilmaydi): haqiqiy HTTP, HTTP Range (starlette FileResponse), Telegram WebView."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, tempfile, asyncio, json, time, hmac, hashlib, urllib.parse, subprocess, shutil
sys.path.insert(0, os.environ["DUBZO_ROOT"])
D = tempfile.mkdtemp()
TOK = "123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
os.environ.update(DB_PATH=":memory:", BOT_TOKEN=TOK, STORAGE_DIR=D, ADMIN_IDS="1")
from tests import apistub; apistub.install()
import api, db, config as cfg
def init(uid, tamper=False, age=0):
    user = json.dumps({"id": uid, "first_name": "T"}, separators=(",", ":"))
    p = {"auth_date": str(int(time.time()) - age), "user": user}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(p.items()))
    key = hmac.new(b"WebAppData", TOK.encode(), hashlib.sha256).digest()
    h = hmac.new(key, chk.encode(), hashlib.sha256).hexdigest()
    if tamper: h = "0" * 64
    return urllib.parse.urlencode({**p, "hash": h})
def run(c): return asyncio.run(c)
def status(fn, *a, **k):
    try: fn(*a, **k); return 200
    except Exception as e: return getattr(e, "status_code", "ERR " + repr(e))
async def astatus(co):
    try: await co; return 200
    except Exception as e: return getattr(e, "status_code", "ERR " + repr(e))
'''


class ApiLogic(unittest.TestCase):
    def _run(self, body):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-1500:])
        self.assertIn("OK", r.stdout)

    def test_init_data_verification(self):
        self._run(r'''
assert api.auth(init(5))["id"] == 5
assert status(api.auth, init(5, tamper=True)) == 401          # soxta imzo
assert status(api.auth, init(5, age=90000)) == 401            # eskirgan
assert status(api.auth, "") == 401 and status(api.auth, "user=%7B%22id%22%3A1%7D") == 401
assert status(api.admin_auth, init(5)) == 403                 # oddiy foydalanuvchi admin emas
assert status(api.admin_auth, init(1)) == 200
print("OK")
''')

    def test_premium_endpoint_admin_only_and_modes(self):
        self._run(r'''
sid = db.create_series("S", "S", "", 6)
for n in range(1, 7):
    db.upsert_episode(sid, n, "uz", f"/x/{n}.mp4", 0, "", 5.0)
call = lambda uid, body: run(api.admin_premium(body, init(uid)))
assert run(astatus(api.admin_premium({"series": sid, "mode": "all"}, init(7)))) == 403    # foydalanuvchi Premium huquqini o'zgartira olmaydi
assert not any(e["premium_only"] for e in db.episodes_of(sid))
r = call(1, {"series": sid, "mode": "from", "first_free": 5}); assert (r["vip"], r["total"]) == (1, 6), r      # 1-5 bepul, 6 Premium
db.upsert_episode(sid, 7, "uz", "/x/7.mp4", 0, "", 5.0)                                                       # keyin yuklangan qism qoidaga tushadi
assert {e["ep"]: e["premium_only"] for e in db.episodes_of(sid)}[7] == 1
r = call(1, {"series": sid, "mode": "free"}); assert r["vip"] == 0
r = call(1, {"series": sid, "mode": "all"}); assert r["vip"] == r["total"] == 7
call(1, {"series": sid, "mode": "eps", "eps": [2, 3], "flag": False}); v = {e["ep"]: e["premium_only"] for e in db.episodes_of(sid)}
assert v[2] == v[3] == 0 and v[1] == 1, v
call(1, {"series": sid, "mode": "eps", "eps": [2], "flag": True}); assert db.get_episode(sid, 2, "uz")["premium_only"] == 1
for bad in ({"series": sid, "mode": "zzz"}, {"series": "x", "mode": "all"}, {"series": 999, "mode": "all"},
            {"series": sid, "mode": "from"}, {"series": sid, "mode": "from", "first_free": -1},
            {"series": sid, "mode": "eps", "eps": []}, {"series": sid, "mode": "eps", "eps": ["a"]}):
    assert run(astatus(api.admin_premium(bad, init(1)))) in (400, 404), bad
print("OK")
''')

    def test_clog_endpoint_rate_limited(self):
        self._run(r'''
assert run(api.clog({"k": "sp_error", "d": "code=4 x\\nINJECT"}, init(7)))["ok"] is True
assert run(astatus(api.clog({"k": "x"}, init(7, tamper=True)))) == 401
res = [run(api.clog({"k": "x"}, init(9)))["ok"] for _ in range(25)]
assert res.count(True) == 20 and res.count(False) == 5, res
print("OK")
''')

    def test_play_gate_server_side(self):
        self._run(r'''
if not shutil.which("ffmpeg"): print("OK"); raise SystemExit(0)
sid = db.create_series("S", "S", "", 2)
vid = os.path.join(D, "e1.mp4")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=2", "-f", "lavfi", "-i", "sine=duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", vid], check=True)
db.upsert_episode(sid, 1, "uz", vid, 0, "", 2.0); db.upsert_episode(sid, 2, "uz", vid, 0, "", 2.0)
db.set_premium_only(sid, 2, True)
play = lambda uid, ep: run(api.play({"series": sid, "ep": ep, "lang": "uz"}, init(uid)))
r = play(7, 2)                                                      # Premium bo'lmagan: video manzili BERILMAYDI
assert r.get("locked") and "url" not in r and r["gate"]["methods"] == ["pay"], r
free = play(7, 1)                                                   # bepul qism: reklama/eshik sozlanmagan -> video beriladi
assert "url" in free and not free.get("locked"), free
gate_on = db.set_setting("gate_on", "1")
db.set_setting("gate_methods", "pay")
g = play(7, 1)                                                      # eshik yoqilgan: to'lamagan foydalanuvchiga manzil berilmaydi
assert g.get("locked") and "url" not in g, g
db.set_setting("gate_on", "0")
db.add_premium(8, 7)
assert "url" in play(8, 2)                                          # Premium foydalanuvchi ochadi
assert "url" in play(1, 2)                                          # admin ochadi
db.set_premium_only(sid, 2, False)
assert "url" in play(7, 2)                                          # Premium belgisi olib tashlansa — hamma ko'radi
# media tokeni soxta/begona bo'lsa — rad
assert run(astatus(api.media("garbage", type("R", (), {"headers": {}})()))) in (401, 403, 404, 400), "media token tekshiruvi"
print("OK")
''')

    def test_sponsor_chain_upload_to_playback(self):
        self._run(r'''
if not shutil.which("ffmpeg"): print("OK"); raise SystemExit(0)
import sponsor
src = os.path.join(D, "sp.mp4")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=8", "-f", "lavfi", "-i", "sine=duration=8",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", src], check=True)       # moov oxirida bo'lishi mumkin
r = sponsor.register(src, "https://example.com")
assert r["duration"] > 6, r
try: sponsor.register(src); raise SystemExit("takror qabul qilindi")
except ValueError as e: assert "allaqachon" in str(e)
assert [x["id"] for x in sponsor.list_sponsors()] == [r["id"]]
sid = db.create_series("S", "S", "", 1)
ep = os.path.join(D, "e1.mp4")
subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=2", "-f", "lavfi", "-i", "sine=duration=2",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", ep], check=True)
db.upsert_episode(sid, 1, "uz", ep, 0, "", 2.0)
play = lambda uid, **kw: run(api.play({"series": sid, "ep": 1, "lang": "uz", **kw}, init(uid)))
a = play(7)                                                         # pre-roll majburiy: video manzili hali berilmaydi
assert a["locked"] and "url" not in a and a["sponsor"]["url"].startswith("/s/") and a["ad_token"], a
tok = a["sponsor"]["url"][3:]
class Rq: headers = {}
resp = run(api.sponsor_media(tok, Rq()))                            # sponsor fayli haqiqatan topiladi, MP4
assert resp.media_type == "video/mp4" and os.path.exists(resp.path), resp.path
d = webvideo_d = __import__("webvideo").diagnose(resp.path); assert d["duration"] > 6 and not __import__("webvideo").sync_problems(d), d
assert run(astatus(api.ad_done({"ad_token": a["ad_token"]}, init(7)))) == 425      # darrov o'tkazib yuborib bo'lmaydi
_real = time.time; time.time = lambda: _real() + 30                 # sponsor ko'rildi (vaqt o'tdi)
done = run(api.ad_done({"ad_token": a["ad_token"]}, init(7)))
time.time = _real
b = play(7, **{"pass": done["pass"]})                               # sponsor tugagach asosiy video beriladi
assert "url" in b and b["url"].startswith("/media/"), b
assert run(astatus(api.sponsor_media("garbage", Rq()))) == 404      # soxta token
assert sponsor.delete(r["id"]) and sponsor.list_sponsors() == []
assert "url" in play(7)                                             # sponsor o'chirilgach video kutmaydi
print("OK")
''')

    def test_health_endpoint_has_no_secrets(self):
        self._run(r'''
h = run(api.health())
assert h["ok"] is True and h["db"] == "ok", h
assert "queue" in h and "disk_free_mb" in h and "mem_mb" in h and h["uptime_s"] >= 0, h
assert TOK not in json.dumps(h) and "BOT_TOKEN" not in json.dumps(h)
print("OK")
''')


if __name__ == "__main__":
    unittest.main()
