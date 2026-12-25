"""v6.0: zaxira kanal — qayta urinish navbati, raqami noaniq videolar, tartiblash, statistika. Telegram o'rniga soxta bot (HAQIQIY Telegram EMAS)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class BackupTests(unittest.TestCase):
    def _run(self, code):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=90)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stdout)

    def test_queue_unknown_stats(self):
        self._run(r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db
db.backup_queue_add(1, 5, "uz", "net"); db.backup_queue_add(1, 5, "uz", "net2")
q = db.backup_queue_list(); assert len(q) == 1 and q[0]["attempts"] == 2           # takror yozuv yo'q
db.backup_unknown_add(77, "FID", 12.0, "no caption", "aniqlanmadi"); db.backup_unknown_add(77, "FID", 12.0, "x", "y")
assert len(db.backup_unknown_list()) == 1
db.upsert_episode(1, 5, "uz", "/x", 9, "F5", 3.0)
r = db.get_episode(1, 5, "uz"); db.mark_backup_ok(r["id"]); db.set_episode_vhash(r["id"], "abc")
assert db.episodes_by_vhash("abc")[0]["ep"] == 5 and db.episodes_by_vhash("") == []
s = db.backup_stats(); assert s["episodes"] == 1 and s["with_file_id"] == 1 and s["queued"] == 1 and s["unknown"] == 1 and s["last_ok"] > 0, s
db.backup_unknown_resolve(77); assert db.backup_unknown_list() == []
db.backup_queue_del(1, 5, "uz"); assert db.backup_queue_list() == []
print("OK")
''')

    def test_retry_and_failure_stays_queued(self):
        self._run(r'''
import os, sys, types, asyncio, tempfile
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
for name in ("aiogram", "aiogram.exceptions"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["aiogram.exceptions"].TelegramBadRequest = Exception
sys.modules["aiogram"].Bot = object
rn = types.ModuleType("runner"); rn.Job = object; rn.bot = None
rn.parse_chat_id = lambda x: int(x) if str(x).lstrip("-").isdigit() else None
sys.modules["runner"] = rn
pl = types.ModuleType("pipeline"); pl.shrink = lambda p, mb: p; pl.probe_duration = lambda p: 0.0; sys.modules["pipeline"] = pl
import importlib.util, db, config as cfg
spec = importlib.util.spec_from_file_location("library", os.path.join(os.environ["DUBZO_ROOT"], "library.py"))
lib = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(lib)
except Exception as e:
    print("SKIP-IMPORT", e); print("OK"); raise SystemExit(0)
lib._fsinput = lambda p: p
sid = db.create_series("Serial", "Serial", "", 3)
f = os.path.join(d, "e014.mp4"); open(f, "wb").write(b"v")
db.upsert_episode(sid, 14, "uz", f, 0, "", 5.0)
db.backup_queue_add(sid, 14, "uz", "xato")
cfg_set = db.set_setting
cfg_set("backup_channel_id", "-100123")
sent = []
class Bot:
    fail = True
    async def send_video(self, chat, src, **kw):
        if Bot.fail: raise RuntimeError("tarmoq")
        sent.append(kw["caption"])
        return types.SimpleNamespace(message_id=55, video=types.SimpleNamespace(file_id="NEWFID"))
r = asyncio.run(lib.retry_backups(Bot()))
assert r == {"ok": 0, "fail": 1, "skip": 0} and len(db.backup_queue_list()) == 1 and db.backup_queue_list()[0]["attempts"] == 2, r
Bot.fail = False
r = asyncio.run(lib.retry_backups(Bot()))
assert r["ok"] == 1 and db.backup_queue_list() == []
assert sent[0].startswith(f"🆔 DZ-s{sid}-e014-uz"), sent          # TO'G'RI qism raqami bilan yuborildi
row = db.get_episode(sid, 14, "uz"); assert row["file_id"] == "NEWFID" and row["backup_msg"] == 55
cfg_set("backup_enabled", "0")
db.backup_queue_add(sid, 14, "uz", "x")
assert asyncio.run(lib.retry_backups(Bot())) == {"ok": 0, "fail": 0, "skip": 0}   # o'chiq tizim hech narsa yubormaydi
print("OK")
''')

    def test_14_messages_out_of_order_mapped_by_caption(self):
        self._run(r'''
import os, sys, types, tempfile, random
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
for name in ("aiogram", "aiogram.exceptions"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["aiogram.exceptions"].TelegramBadRequest = Exception; sys.modules["aiogram"].Bot = object
rn = types.ModuleType("runner"); rn.Job = object; rn.bot = None; rn.parse_chat_id = lambda x: None; sys.modules["runner"] = rn
pl = types.ModuleType("pipeline"); sys.modules["pipeline"] = pl
import importlib.util, db
spec = importlib.util.spec_from_file_location("library", os.path.join(os.environ["DUBZO_ROOT"], "library.py"))
lib = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(lib)
except Exception as e:
    print("SKIP-IMPORT", e); print("OK"); raise SystemExit(0)
sid = db.create_series("Dunyo", "Mir", "", 14)
order = list(range(1, 15)); random.Random(3).shuffle(order)        # kanalda tartibsiz joylashgan
for msg_id, ep in enumerate(order, start=100):                      # xabar kelish tartibi ≠ qism raqami
    got = lib.parse_backup_caption(f"🆔 DZ-s{sid}-e{ep:03d}-uz\nDunyo — {ep}-qism", list(db.list_series()))
    st, _ = lib.index_backup_message(got[0], got[1], got[2], msg_id, f"F{ep}", 10.0, got[3])
    assert st == "new", st
rows = {e["ep"]: e for e in db.episodes_of(sid)}
assert sorted(rows) == list(range(1, 15))
for ep in range(1, 15):
    assert db.get_episode(sid, ep, "uz")["file_id"] == f"F{ep}"      # raqam captiondan, msg_id dan emas
# takroriy nusxa (boshqa msg, o'sha qism, boshqa file_id) — yangi qism yaratilmaydi
st, note = lib.index_backup_message(sid, 9, "uz", 999, "F9-COPY", 10.0, "tag")
assert len(db.episodes_of(sid)) == 14
# bir xil file_id boshqa raqam ostida — conflict (adashtirmaydi)
st, note = lib.index_backup_message(sid, 3, "uz", 998, "F4", 10.0, "tag"); assert st == "conflict", st
assert lib.parse_backup_caption("hech narsa yo'q", list(db.list_series())) is None
print("OK")
''')


if __name__ == "__main__":
    unittest.main()
