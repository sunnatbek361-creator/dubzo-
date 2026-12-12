"""v6.1: Premium boshqaruvi — API (admin), qoida yangi qismlarga tatbiq, server tomonida himoya, 👑 DB ga mos."""
import asyncio
import os
import shutil
import tempfile
import unittest
from pathlib import Path

os.environ["ADMIN_IDS"] = "111"
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
from tests import stubs  # noqa: E402

stubs.install()
import api  # noqa: E402
import db  # noqa: E402
import runner  # noqa: E402
import webvideo  # noqa: E402
from tests.stubs import HTTPException  # noqa: E402

ADMIN, USER, PREM = 111, 222, 333


def run(c):
    return asyncio.run(c)


class PremiumApiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        db.set_setting("storage_dir", self.td)
        db.set_setting("ad_slots", "[]")
        db.set_setting("gate_on", "0")
        self.uid = ADMIN
        self._ewr = webvideo.ensure_web_ready
        webvideo.ensure_web_ready = lambda p: {"duration": 30.0, "action": "ok"}   # soxta fayllar
        self._auth = api.auth
        api.auth = lambda init: {"id": self.uid}
        api._media_hits.clear()
        self.sid = db.create_series("Prem", "Prem", "drama", 10)
        for ep in range(1, 9):
            self.add(ep)
        db.add_premium(PREM, 5)

    def tearDown(self):
        api.auth = self._auth
        webvideo.ensure_web_ready = self._ewr
        shutil.rmtree(self.td, ignore_errors=True)

    def add(self, ep):
        p = Path(self.td) / f"e{ep}.mp4"
        p.write_bytes(b"x")
        db.upsert_episode(self.sid, ep, "uz", str(p), 0, "", 30.0)

    def prem(self, **kw):
        return run(api.admin_premium({"series": self.sid, **kw}, "x"))

    def vips(self):
        return sorted(e["ep"] for e in run(api.series_one(self.sid, "x"))["episodes"] if e["vip"])

    def test_all_free_toggle_and_new_episodes(self):
        r = self.prem(mode="all")
        self.assertEqual((r["vip"], r["total"], r["vipfrom"]), (8, 8, 0))
        self.add(9)                                              # keyin yuklangan qism ham Premium
        self.assertEqual(self.vips(), list(range(1, 10)))
        self.prem(mode="free")
        self.assertEqual(self.vips(), [])
        self.add(10)
        self.assertEqual(self.vips(), [])                        # bepul qoidasi: yangi qism bepul
        self.assertIsNone(db.premium_rule(self.sid))

    def test_first_five_free_rest_premium_and_future(self):
        self.prem(mode="from", first_free=5)
        self.assertEqual(self.vips(), [6, 7, 8])
        self.add(9)
        self.assertEqual(self.vips(), [6, 7, 8, 9])
        self.assertEqual(db.premium_rule(self.sid), 5)

    def test_single_episode_toggle_off_on(self):
        self.prem(mode="eps", eps=[2, 3], flag=True)
        self.assertEqual(self.vips(), [2, 3])
        self.prem(mode="eps", eps=[2], flag=False)
        self.assertEqual(self.vips(), [3])
        self.prem(mode="eps", eps=[2], flag=True)
        self.assertEqual(self.vips(), [2, 3])

    def test_overview_matches_db(self):
        self.prem(mode="from", first_free=6)
        ov = run(api.admin_overview("x"))
        row = next(s for s in ov["series"] if s["id"] == self.sid)
        self.assertEqual(sorted(e["ep"] for e in row["episodes"] if e["vip"]), [7, 8])
        self.assertEqual((row["vip_n"], row["vip_total"], row["vipfrom"]), (2, 8, 6))

    def test_server_side_access(self):
        self.prem(mode="eps", eps=[3], flag=True)
        self.uid = USER
        r = run(api.play({"series": self.sid, "ep": 3, "lang": "uz"}, "x"))
        self.assertTrue(r.get("locked") and r["gate"].get("vip"))
        self.assertNotIn("url", r)                                # video manzili BERILMAYDI
        self.assertIn("url", run(api.play({"series": self.sid, "ep": 2, "lang": "uz"}, "x")))   # bepul qism ochiq
        self.uid = PREM
        self.assertIn("url", run(api.play({"series": self.sid, "ep": 3, "lang": "uz"}, "x")))
        self.uid = ADMIN
        self.assertIn("url", run(api.play({"series": self.sid, "ep": 3, "lang": "uz"}, "x")))

    def test_user_cannot_get_media_without_token(self):
        for tok in ("abc", "1.2.3.sig", ""):
            with self.assertRaises(Exception):
                run(api.media(tok, stubs.FakeRequest()))

    def test_user_cannot_change_premium(self):
        self.uid = USER
        with self.assertRaises(HTTPException) as c:
            self.prem(mode="all")
        self.assertEqual(c.exception.status_code, 403)
        self.assertEqual(self.vips(), [])
        with self.assertRaises(HTTPException):
            run(api.admin_grant({"user_id": USER, "days": 30}, "x"))
        self.assertFalse(db.is_premium(USER))

    def test_bad_input(self):
        for body in ({"mode": "zzz"}, {"mode": "from"}, {"mode": "from", "first_free": -1}, {"mode": "eps", "eps": []},
                     {"mode": "eps", "eps": ["a"]}, {"mode": "all", "series": 99999}):
            with self.assertRaises(HTTPException, msg=str(body)):
                run(api.admin_premium({"series": self.sid, **body}, "x"))

    def test_survives_restart_rule_is_in_db(self):
        self.prem(mode="from", first_free=4)
        # "restart": ma'lumot faqat DB dan o'qiladi (xotirada kesh yo'q)
        self.assertEqual(db.premium_rule(self.sid), 4)
        self.assertEqual(db.premium_summary(self.sid), (8, 4))


if __name__ == "__main__":
    unittest.main()
