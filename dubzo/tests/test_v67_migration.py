"""SQLite migratsiyasi: v6.6 sxemali (eski) bazaga v6.7 ustun/jadvallari mavjud ma'lumotni saqlagan holda qo'shiladi (HAQIQIY fayl bazada)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = r'''
import os, sys, sqlite3
sys.path.insert(0, os.environ["DUBZO_ROOT"])
path = os.environ["DB_PATH"]
c = sqlite3.connect(path)
c.executescript("""
CREATE TABLE characters(character_id INTEGER PRIMARY KEY AUTOINCREMENT, series_id INTEGER NOT NULL, character_name TEXT DEFAULT '',
 voice_id TEXT DEFAULT '', voice_provider TEXT DEFAULT '', voice_gender TEXT DEFAULT 'neutral', confidence REAL DEFAULT 0,
 approved_by_admin INTEGER DEFAULT 0, needs_review INTEGER DEFAULT 0, f0 REAL DEFAULT 0, df REAL DEFAULT 0, seconds REAL DEFAULT 0,
 note TEXT DEFAULT '', created INTEGER);
INSERT INTO characters(series_id,character_name,voice_id,voice_provider,f0,df,seconds,approved_by_admin) VALUES(5,'Ali','zebo','gapi',120,520,40,1);
CREATE TABLE series(id INTEGER PRIMARY KEY AUTOINCREMENT, title_uz TEXT, title_ru TEXT, genre TEXT, total_eps INTEGER DEFAULT 0, created INTEGER);
INSERT INTO series(title_uz,title_ru) VALUES('Eski serial','Old');
""")
c.commit(); c.close()
os.environ["BOT_TOKEN"] = "1:x"
import db, characters, intake, providers
characters._init(); intake._init(); providers._init()
r = characters.get(1)
assert r["character_name"] == "Ali" and r["voice_id"] == "zebo" and r["approved_by_admin"] == 1, r        # eski ma'lumot saqlandi
assert r["admin_locked"] == 0 and r["speaker_uncertain"] == 0 and r["speaker_embedding"] == ""
for t in ("character_appearances", "character_voice_history", "intake_videos", "api_providers", "api_keys"):
    db._x(f"SELECT 1 FROM {t} LIMIT 1", (), "all")
s = db._x("SELECT title_uz, meta_status FROM series WHERE id=1", (), "one")
assert s["title_uz"] == "Eski serial" and (s["meta_status"] or "") == "", dict(s)
characters._ready = False; characters._init()                                                              # qayta chaqirish xato bermaydi (idempotent)
print("OK")
'''


class T(unittest.TestCase):
    def test_old_db_upgrades(self):
        d = tempfile.mkdtemp()
        env = {**os.environ, "DUBZO_ROOT": ROOT, "DB_PATH": os.path.join(d, "old.db")}
        r = subprocess.run([sys.executable, "-c", BODY], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip().splitlines()[-1:] or [""], ["OK"], r.stderr[-1500:] + r.stdout[-300:])


if __name__ == "__main__":
    unittest.main()
