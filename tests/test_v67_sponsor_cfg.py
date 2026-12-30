"""Sponsor skip vaqti (admin sozlamasi) va config tekshiruvlari — bazaviy mantiq (brauzerdagi tekshiruv: test_v67_player_browser)."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = r'''
import os, sys, json
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["AD_RAW_HTML"] = "1"   # v6.21: xom HTML reklama endi sukut bo`yicha o`chiq
import db, config as cfg, ads, sponsor
assert cfg.clean_setting("sponsor_skip_after", "7") == "7"
for bad in ("-1", "121", "x", "5.5"):
    try: cfg.clean_setting("sponsor_skip_after", bad); raise SystemExit("qabul qilindi: " + bad)
    except ValueError: pass
assert cfg.clean_setting("qc_enabled", "0") == "0"
slots = [ads.validate_slot({"id": "s1", "position": "pre", "network": "video", "file": "s1", "skip_after": 5, "required": True}),
         ads.validate_slot({"id": "s2", "position": "pre", "network": "video", "file": "s2", "skip_after": 5}),
         ads.validate_slot({"id": "h1", "position": "post", "network": "html", "html": "<b>x</b>", "skip_after": 5})]
db.set_setting("ad_slots", json.dumps(slots))
assert sponsor.set_skip(12, "s1") == 1
assert sponsor.set_skip(0) == 2                      # hamma video sponsorlar; html slotga tegmaydi
got = {x["id"]: x["skip_after"] for x in ads.parse_slots(cfg.get("ad_slots"))[0]}
assert got == {"s1": 0, "s2": 0, "h1": 5}, got
assert sponsor.set_skip(30, "nope") == 0
try: sponsor.set_skip(999); raise SystemExit("999 qabul qilindi")
except ValueError: pass
print("OK")
'''


class T(unittest.TestCase):
    def test_sponsor_skip(self):
        r = subprocess.run([sys.executable, "-c", BODY], env={**os.environ, "DUBZO_ROOT": ROOT}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip(), "OK", r.stderr[-800:] + r.stdout)


if __name__ == "__main__":
    unittest.main()
