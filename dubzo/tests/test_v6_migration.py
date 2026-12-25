"""DB migratsiyasi: ESKI sxemadagi bazani yo'qotmasdan yangilash (v6.x jadval/ustunlari)."""
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class MigrationTests(unittest.TestCase):
    def test_old_db_upgrades_without_data_loss(self):
        d = tempfile.mkdtemp()
        path = os.path.join(d, "old.db")
        c = sqlite3.connect(path)
        c.executescript("""
CREATE TABLE users(id INTEGER PRIMARY KEY, lang TEXT);
CREATE TABLE series(id INTEGER PRIMARY KEY AUTOINCREMENT, title_uz TEXT, title_ru TEXT, genre TEXT, total_eps INTEGER, created INTEGER);
CREATE TABLE episodes(id INTEGER PRIMARY KEY AUTOINCREMENT, series_id INTEGER, ep INTEGER, lang TEXT, path TEXT, backup_msg INTEGER, file_id TEXT, created INTEGER, UNIQUE(series_id, ep, lang));
INSERT INTO users(id, lang) VALUES(42, 'uz');
INSERT INTO series(title_uz, title_ru, genre, total_eps, created) VALUES('Eski serial', 'Старый', 'x', 14, 1);
INSERT INTO episodes(series_id, ep, lang, path, backup_msg, file_id, created) VALUES(1, 14, 'uz', '/old/14.mp4', 7, 'FID14', 1);
""")
        c.commit()
        c.close()
        code = r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"
import db
for _ in range(2):
    db.init() if hasattr(db, "init") else None
e = db.get_episode(1, 14, "uz")
assert e["path"] == "/old/14.mp4" and e["file_id"] == "FID14" and e["premium_only"] == 0, dict(e)
assert db.get_series(1)["title_uz"] == "Eski serial"
for t in ("payments", "source_series", "source_items", "backup_queue", "backup_unknown", "tts_voice_map"):
    db._x(f"SELECT COUNT(*) FROM {t}", (), "one")
assert "vhash" in e.keys() and "backup_ts" in e.keys()
db.upsert_episode(1, 15, "uz", "/n/15.mp4", 0, "", 1.0)
assert [x["ep"] for x in db.episodes_of(1)] == [14, 15]
print("OK")
'''
        env = dict(os.environ, DUBZO_ROOT=ROOT, DB_PATH=path)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-1500:])
        self.assertIn("OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
