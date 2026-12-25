"""v6.1: sponsor video — yuklash→slot, takror rad, admin ko'rishi, o'chirish, serverdan berish, sponsor tugagach serial.
HTTP Range bu yerda TEKSHIRILMAGAN (FileResponse Starlette'da; sandboxda fastapi/starlette o'rnatilmagan)."""
import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

os.environ["ADMIN_IDS"] = "111"
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
from tests import stubs  # noqa: E402

stubs.install()
import ads  # noqa: E402
import api  # noqa: E402
import db  # noqa: E402
import sponsor  # noqa: E402
from tests.stubs import HTTPException  # noqa: E402

ADMIN, USER = 111, 222
HAVE = bool(shutil.which("ffmpeg"))


def run(c):
    return asyncio.run(c)


def mkvideo(path, freq=440, dur=3):
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc=size=160x120:rate=25:duration={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={dur}", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-movflags", "+faststart", str(path)], check=True)


@unittest.skipUnless(HAVE, "ffmpeg yo'q")
class SponsorFlow(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        db.set_setting("storage_dir", self.td)
        db.set_setting("ad_slots", "[]")
        db.set_setting("sponsor_hashes", "{}")
        db.set_setting("gate_on", "0")
        db.set_setting("store_compress", "0")
        self.uid = ADMIN
        self._auth = api.auth
        api.auth = lambda init: {"id": self.uid}
        api._media_hits.clear()
        api._ad_dur_cache.clear()
        api._web_ready.clear()

    def tearDown(self):
        api.auth = self._auth
        shutil.rmtree(self.td, ignore_errors=True)

    def upload_ad(self, name, freq):
        src = Path(self.td) / f"{name}.src.mp4"
        mkvideo(src, freq)
        part = api._part_path(ADMIN, "upload" + name + "abcdef")
        part.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src, part)
        return run(api.admin_upload_finish({"kind": "ad", "up": "upload" + name + "abcdef", "file": name, "total": part.stat().st_size}, "x"))

    def test_upload_attaches_pre_slot_and_dedupes(self):
        r = self.upload_ad("spa", 440)
        self.assertTrue(r["ok"] and r["duration"] > 2)
        slots, _ = ads.parse_slots(db.get_setting("ad_slots"))
        self.assertEqual([(s["file"], s["position"], s["network"], s["required"]) for s in slots], [("spa", "pre", "video", True)])
        with self.assertRaises(HTTPException) as c:                    # xuddi shu video boshqa nom bilan — takror
            self.upload_ad("spb", 440)
        self.assertEqual(c.exception.status_code, 409)
        self.assertFalse((Path(self.td) / "ads" / "spb.mp4").exists())
        self.assertEqual(len(ads.parse_slots(db.get_setting("ad_slots"))[0]), 1)
        self.upload_ad("spc", 880)                                       # boshqa video — qo'shiladi
        self.assertEqual(len(ads.parse_slots(db.get_setting("ad_slots"))[0]), 2)

    def test_replace_same_id_keeps_one_slot(self):
        self.upload_ad("spa", 440)
        self.upload_ad("spa", 880)                                       # almashtirish
        self.assertEqual(len(ads.parse_slots(db.get_setting("ad_slots"))[0]), 1)
        self.assertEqual(list(json.loads(db.get_setting("sponsor_hashes")).values()), ["spa"])

    def test_admin_preview_and_media_served(self):
        self.upload_ad("spa", 440)
        r = run(api.admin_ads_preview({"file": "spa"}, "x"))
        self.assertGreater(r["duration"], 2)
        url = r["sponsor"]["url"]
        self.assertTrue(url.startswith("/s/"))
        resp = run(api.sponsor_media(url.rsplit("/", 1)[1], stubs.FakeRequest()))
        self.assertTrue(str(resp.path).endswith("spa.mp4"))
        self.assertEqual(resp.media_type, "video/mp4")
        info = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name", "-of", "csv=p=0", str(resp.path)],
                              capture_output=True, text=True).stdout.split()
        self.assertIn("h264", info)                                      # brauzerga mos kodek
        with self.assertRaises(HTTPException):
            run(api.sponsor_media("forged.token.x.1.sig", stubs.FakeRequest()))

    def test_preview_errors_and_non_admin(self):
        with self.assertRaises(HTTPException) as c:
            run(api.admin_ads_preview({"file": "yoq"}, "x"))
        self.assertEqual(c.exception.status_code, 404)
        self.uid = USER
        with self.assertRaises(HTTPException) as c:
            run(api.admin_ads_preview({"file": "yoq"}, "x"))
        self.assertEqual(c.exception.status_code, 403)

    def test_delete_removes_slot_file_hash_and_allows_readd(self):
        self.upload_ad("spa", 440)
        self.assertTrue(run(api.admin_ads_file_delete("spa", "x"))["removed"])
        self.assertEqual(ads.parse_slots(db.get_setting("ad_slots"))[0], [])
        self.assertFalse((Path(self.td) / "ads" / "spa.mp4").exists())
        self.assertEqual(json.loads(db.get_setting("sponsor_hashes")), {})
        self.upload_ad("spa", 440)                                       # o'chirilgach xuddi shu video qayta qo'shiladi

    def test_sponsors_listing_and_orphan_delete(self):
        self.upload_ad("spa", 440)
        self.assertEqual([x["id"] for x in sponsor.list_sponsors()], ["spa"])
        self.assertTrue(sponsor.list_sponsors()[0]["exists"])
        db.set_setting("ad_slots", "[]")                                  # slot yo'qolgan, fayl qolgan (yetim)
        self.assertTrue(sponsor.delete("spa"))
        self.assertFalse(sponsor.delete("spa"))

    def test_user_gets_sponsor_then_series_starts(self):
        self.upload_ad("spa", 440)
        sid = db.create_series("S", "S", "", 1)
        ep = Path(self.td) / "e1.mp4"
        mkvideo(ep, 300)
        db.upsert_episode(sid, 1, "uz", str(ep), 0, "", 3.0)
        self.uid = USER
        r = run(api.play({"series": sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertTrue(r["locked"] and r["sponsor"]["url"].startswith("/s/"))   # avval sponsor (server majburlaydi)
        self.assertNotIn("url", r)                                               # serial manzili berilmaydi
        e = db.get_episode(sid, 1, "uz")
        passed = ads.make_pass(api.SECRET, USER, e["id"])
        r2 = run(api.play({"series": sid, "ep": 1, "lang": "uz", "pass": passed}, "x"))
        self.assertTrue(r2["url"].startswith("/media/"))                         # sponsor tugagach serial ochiladi
        self.uid = ADMIN                                                         # admin sponsorsiz ko'radi (alohida: 👁 Ko'rish)
        self.assertIn("url", run(api.play({"series": sid, "ep": 1, "lang": "uz"}, "x")))


if __name__ == "__main__":
    unittest.main()
