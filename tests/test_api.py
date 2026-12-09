import asyncio
import os
import re
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["ADMIN_IDS"] = "111"
from tests import helpers  # noqa: E402
from tests import stubs  # noqa: E402

stubs.install()
import db  # noqa: E402
import ads  # noqa: E402
import api  # noqa: E402
import library  # noqa: E402
import runner  # noqa: E402
import webvideo  # noqa: E402
from tests.stubs import FakeRequest, HTTPException  # noqa: E402

UP = Path("/mnt/user-data/uploads")
VID = {"a": UP / "2.mp4", "b": UP / "3.mp4"}
ADMIN, USER = 111, 222


def run(c):
    return asyncio.run(c)


def have_videos():
    return all(p.exists() for p in VID.values())


class ApiBase(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.mkdtemp()
        db.set_setting("storage_dir", self.td)
        db.set_setting("ad_slots", "[]")
        db.set_setting("adsgram_block_id", "")
        self.uid = ADMIN
        self._auth = api.auth
        api.auth = lambda init: {"id": self.uid}
        api._media_hits.clear()
        while not runner.queue.empty():
            runner.queue.get_nowait()
        self.sid = db.create_series("Test", "Тест", "drama", 10)

    def tearDown(self):
        api.auth = self._auth
        shutil.rmtree(self.td, ignore_errors=True)

    def upload(self, src: Path, ep: int, kind="raw", lang="uz", chunk=4 * 1024 * 1024):
        data = src.read_bytes()
        up = f"up{ep}abcdefgh"
        off = 0
        while off < len(data):
            part = data[off:off + chunk]
            r = run(api.admin_upload_chunk(FakeRequest(part), up, off, len(data), "x"))
            off = r["size"]
        return run(api.admin_upload_finish({"up": up, "series": self.sid, "ep": ep, "lang": lang, "kind": kind,
                                            "total": len(data)}, "x"))

    def process_queue(self):
        """Ishchi (worker) xulqi: raw rejimda faylni saqlaydi (store_episode)."""
        job = runner.queue.get_nowait()
        self.assertTrue(Path(job.local_path).exists())
        run(library.store_episode(None, job.local_path, job))
        return job


@unittest.skipUnless(have_videos(), "namuna videolar yo'q")
class SeriesUploadTests(ApiBase):
    def test_upload_two_episodes_durations_and_faststart(self):
        """Foydalanuvchi muammosi: serialga qo'shib bo'lmaydi + keyingi qismda vaqt kodi 00:00."""
        for src, ep in ((VID["a"], 1), (VID["b"], 2)):
            self.assertFalse(webvideo.moov_first(str(src)), "namuna videoda moov oxirida bo'lishi kerak")
            r = self.upload(src, ep)
            self.assertTrue(r["ok"])
            self.process_queue()
        e1, e2 = db.get_episode(self.sid, 1, "uz"), db.get_episode(self.sid, 2, "uz")
        self.assertAlmostEqual(e1["duration"], 77.2, delta=0.5)
        self.assertAlmostEqual(e2["duration"], 133.6, delta=0.5)
        self.assertTrue(webvideo.moov_first(e1["path"]) and webvideo.moov_first(e2["path"]))
        cat = run(api.series_one(self.sid, "x"))
        self.assertEqual([e["ep"] for e in cat["episodes"]], [1, 2])
        for ep, dur in ((1, 77.2), (2, 133.6)):
            r = run(api.play({"series": self.sid, "ep": ep, "lang": "uz"}, "x"))
            self.assertAlmostEqual(r["duration"], dur, delta=0.5)      # davomiylik serverdan keladi: 0:00 bo'lib qolmaydi
            tok = r["url"].rsplit("/", 1)[1]
            resp = run(api.media(tok, FakeRequest()))
            self.assertTrue(resp.path.endswith(f"e{ep:03d}_uz.mp4"))

    def test_upload_can_resume_after_interruption(self):
        data = VID["a"].read_bytes()
        up = "resumeabcdef12"
        run(api.admin_upload_chunk(FakeRequest(data[:3_000_000]), up, 0, len(data), "x"))
        st = run(api.admin_upload_status(up, "x"))
        self.assertEqual(st["size"], 3_000_000)
        with self.assertRaises(HTTPException) as cm:              # noto'g'ri offset: server haqiqiy hajmni aytadi
            run(api.admin_upload_chunk(FakeRequest(data[:100]), up, 5, len(data), "x"))
        self.assertEqual(cm.exception.status_code, 409)
        self.assertEqual(cm.exception.detail, "3000000")
        run(api.admin_upload_chunk(FakeRequest(data[3_000_000:]), up, 3_000_000, len(data), "x"))
        r = run(api.admin_upload_finish({"up": up, "series": self.sid, "ep": 1, "lang": "uz", "kind": "raw", "total": len(data)}, "x"))
        self.assertTrue(r["ok"])

    def test_incomplete_file_and_unknown_series_rejected(self):
        data = VID["a"].read_bytes()
        run(api.admin_upload_chunk(FakeRequest(data[:1000]), "partabcdefgh", 0, len(data), "x"))
        with self.assertRaises(HTTPException) as cm:
            run(api.admin_upload_finish({"up": "partabcdefgh", "series": self.sid, "ep": 1, "lang": "uz", "kind": "raw", "total": len(data)}, "x"))
        self.assertEqual(cm.exception.status_code, 409)
        with self.assertRaises(HTTPException) as cm:
            run(api.admin_upload_finish({"up": "partabcdefgh", "series": 99999, "ep": 1, "lang": "uz", "kind": "raw", "total": 1}, "x"))
        self.assertEqual(cm.exception.status_code, 404)

    def test_non_admin_cannot_upload(self):
        self.uid = USER
        with self.assertRaises(HTTPException):
            run(api.admin_upload_chunk(FakeRequest(b"x"), "nonadminupl1", 0, 1, "x"))

    def test_reupload_same_episode_replaces_it(self):
        self.upload(VID["a"], 1); self.process_queue()
        self.upload(VID["b"], 1); self.process_queue()
        self.assertAlmostEqual(db.get_episode(self.sid, 1, "uz")["duration"], 133.6, delta=0.5)
        self.assertEqual(len(db.episodes_of(self.sid)), 1)

    def test_old_episode_without_duration_is_probed_on_play_and_saved(self):
        self.upload(VID["a"], 1); self.process_queue()
        e = db.get_episode(self.sid, 1, "uz")
        db.set_episode_duration(e["id"], 0)                       # eski bazadagi qism (davomiylik yo'q)
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertAlmostEqual(r["duration"], 77.2, delta=0.5)
        self.assertAlmostEqual(db.get_episode(self.sid, 1, "uz")["duration"], 77.2, delta=0.5)

    def test_fix_library_repairs_old_files_and_fills_durations(self):
        dst = Path(self.td) / "old.mp4"
        shutil.copy(VID["a"], dst)
        db.upsert_episode(self.sid, 7, "uz", str(dst), 0, "")
        st = webvideo.fix_library(db)
        self.assertGreaterEqual(st["remux"], 1)
        self.assertTrue(webvideo.moov_first(str(dst)))
        self.assertAlmostEqual(db.get_episode(self.sid, 7, "uz")["duration"], 77.2, delta=0.5)


@unittest.skipUnless(have_videos(), "namuna videolar yo'q")
class AdGateAndGuardTests(ApiBase):
    def setUp(self):
        super().setUp()
        self.upload(VID["a"], 1); self.process_queue()
        # sponsor fayl
        (Path(self.td) / "ads").mkdir(exist_ok=True)
        shutil.copy(VID["b"], Path(self.td) / "ads" / "sponsor01.mp4")
        webvideo.ensure_web_ready(str(Path(self.td) / "ads" / "sponsor01.mp4"))
        api._ad_dur_cache.clear()
        slots = [{"id": "pre1", "position": "pre", "network": "video", "file": "sponsor01", "required": True, "skip_after": 5},
                 {"id": "mid1", "position": "mid", "network": "adsgram", "block_id": "77", "every_sec": 30},
                 {"id": "post1", "position": "post", "network": "html", "html": "<b>x</b>"}]
        r = run(api.admin_ads_set({"raw": __import__("json").dumps(slots)}, "x"))
        self.assertTrue(r["ok"], r)
        self.uid = USER

    def test_server_withholds_video_url_until_sponsor_watched(self):
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertTrue(r["locked"])
        self.assertNotIn("url", r)
        self.assertTrue(r["sponsor"]["url"].startswith("/s/"))
        self.assertNotIn("ad", r["sponsor"]["url"])                # neytral manzil
        with self.assertRaises(HTTPException) as cm:               # darrov "ko'rdim" deyish ishlamaydi
            run(api.ad_done({"ad_token": r["ad_token"]}, "x"))
        self.assertEqual(cm.exception.status_code, 425)
        with mock.patch("ads.time.time", return_value=time.time() + 6):
            d = run(api.ad_done({"ad_token": r["ad_token"]}, "x"))
        r2 = run(api.play({"series": self.sid, "ep": 1, "lang": "uz", "pass": d["pass"]}, "x"))
        self.assertTrue(r2["url"].startswith("/media/"))
        ids = [s["id"] for s in r2["plan"]["slots"]]
        self.assertNotIn("pre1", ids)                              # ko'rilgan pre-roll qayta ko'rsatilmaydi
        self.assertEqual(ids, ["mid1", "post1"])
        self.assertEqual(r2["plan"]["slots"][0]["marks"], [30])    # 77 s: oxirgi 20 soniyada o'rta reklama yo'q

    def test_pass_is_bound_to_user_and_episode(self):
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        with mock.patch("ads.time.time", return_value=time.time() + 6):
            d = run(api.ad_done({"ad_token": r["ad_token"]}, "x"))
        self.uid = 333                                             # boshqa foydalanuvchi tokenni ishlata olmaydi
        again = run(api.play({"series": self.sid, "ep": 1, "lang": "uz", "pass": d["pass"]}, "x"))
        self.assertTrue(again["locked"])
        with self.assertRaises(HTTPException):
            run(api.ad_done({"ad_token": r["ad_token"]}, "x"))

    def test_admin_and_premium_get_no_ads_and_no_gate(self):
        self.uid = ADMIN
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertEqual(r["plan"]["slots"], [])
        self.assertIn("url", r)
        self.uid = USER
        with mock.patch.object(db, "is_premium", return_value=True):
            r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertEqual(r["plan"]["slots"], [])

    def test_sponsor_media_token_required_and_expires(self):
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        tok = r["sponsor"]["url"].rsplit("/", 1)[1]
        self.assertTrue(run(api.sponsor_media(tok, FakeRequest())).path.endswith("sponsor01.mp4"))
        with self.assertRaises(HTTPException):
            run(api.sponsor_media(tok[:-2] + "00", FakeRequest()))
        with mock.patch("ads.time.time", return_value=time.time() + 4000):
            with self.assertRaises(HTTPException):
                run(api.sponsor_media(tok, FakeRequest()))

    def _token(self):
        self.uid = ADMIN
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.uid = USER
        return api.sign(USER, db.get_episode(self.sid, 1, "uz")["id"], int(time.time()) + 600)

    def test_media_guard_blocks_direct_open_for_users_but_not_admin(self):
        tok = self._token()
        with self.assertRaises(HTTPException) as cm:
            run(api.media(tok, FakeRequest(headers={"Sec-Fetch-Dest": "document"})))
        self.assertEqual(cm.exception.status_code, 403)
        self.assertTrue(run(api.media(tok, FakeRequest(headers={"Sec-Fetch-Dest": "video"}))).path.endswith(".mp4"))
        self.assertTrue(run(api.media(tok, FakeRequest())).path.endswith(".mp4"))     # sarlavha yo'q: ruxsat (eski WebView)
        admin_tok = api.sign(ADMIN, db.get_episode(self.sid, 1, "uz")["id"], int(time.time()) + 600)
        self.assertTrue(run(api.media(admin_tok, FakeRequest(headers={"Sec-Fetch-Dest": "document"}))).path.endswith(".mp4"))

    def test_media_rate_limit_for_full_downloads(self):
        tok = self._token()
        for _ in range(api.MEDIA_FULL_PER_HOUR):
            run(api.media(tok, FakeRequest(headers={"Range": "bytes=0-"})))
        with self.assertRaises(HTTPException) as cm:
            run(api.media(tok, FakeRequest(headers={"Range": "bytes=0-"})))
        self.assertEqual(cm.exception.status_code, 429)
        run(api.media(tok, FakeRequest(headers={"Range": "bytes=500000-"})))   # siljitish/oraliq so'rovlar cheklanmaydi

    def test_media_headers_discourage_saving(self):
        h = run(api.media(self._token(), FakeRequest())).headers
        self.assertEqual(h["Cache-Control"], "private, no-store")
        self.assertEqual(h["Content-Disposition"], "inline")
        self.assertEqual(h["Cross-Origin-Resource-Policy"], "same-origin")

    def test_legacy_adsgram_setting_still_gives_preroll(self):
        db.set_setting("ad_slots", "[]")
        db.set_setting("adsgram_block_id", "555")
        r = run(api.play({"series": self.sid, "ep": 1, "lang": "uz"}, "x"))
        self.assertNotIn("locked", r)
        self.assertEqual([(s["id"], s["network"], s["block_id"]) for s in r["plan"]["slots"]], [("default_pre", "adsgram", "555")])

    def test_ad_video_upload_and_admin_ads_validation(self):
        self.uid = ADMIN
        data = VID["a"].read_bytes()
        run(api.admin_upload_chunk(FakeRequest(data), "adupload0001", 0, len(data), "x"))
        r = run(api.admin_upload_finish({"up": "adupload0001", "kind": "ad", "file": "newad01", "total": len(data)}, "x"))
        self.assertTrue(r["ok"])
        self.assertAlmostEqual(r["duration"], 77.2, delta=0.5)
        self.assertTrue(webvideo.moov_first(str(Path(self.td) / "ads" / "newad01.mp4")))
        listing = run(api.admin_ads_get("x"))
        self.assertIn("newad01", [f["file"] for f in listing["files"]])
        bad = run(api.admin_ads_set({"raw": '[{"id":"z","position":"pre","network":"video","file":"yo_q"}]'}, "x"))
        self.assertFalse(bad["ok"])
        self.assertIn("yuklanmagan", " ".join(bad["errors"]))
        self.uid = USER
        with self.assertRaises(HTTPException):
            run(api.admin_ads_set({"raw": "[]"}, "x"))


class RouteRegressionTests(unittest.TestCase):
    """api.py ni tahrirlashda endpointlar yo'qolib qolmasin (bir marta shunday xato bo'lgan)."""
    ORIGINAL = [
        ("post", "/tg/{secret}"), ("get", "/api/config"), ("get", "/api/me"), ("get", "/api/ref"),
        ("get", "/api/categories"), ("get", "/api/series"), ("get", "/api/series/{sid}"), ("get", "/poster/{sid}"),
        ("post", "/api/play"), ("get", "/media/{token}"), ("get", "/api/dubs"), ("post", "/api/play_dub"),
        ("get", "/media_dub/{token}"), ("post", "/api/dubs/{did}/rename"), ("delete", "/api/dubs/{did}"),
        ("post", "/api/invoice"), ("get", "/api/admin/overview"), ("post", "/api/admin/setting"),
        ("post", "/api/admin/request_done"), ("post", "/api/admin/grant"), ("post", "/api/admin/series"),
        ("post", "/api/admin/series/{sid}/update"), ("delete", "/api/admin/series/{sid}"),
        ("post", "/api/admin/poster/{sid}"), ("delete", "/api/admin/poster/{sid}"),
        ("delete", "/api/admin/episode/{eid}"), ("post", "/api/admin/mode"), ("post", "/api/admin/upload/chunk"),
        ("get", "/api/admin/upload/status"), ("post", "/api/admin/upload/finish"), ("post", "/api/admin/category"),
        ("delete", "/api/admin/category/{cid}"), ("post", "/api/admin/backup"),
    ]

    def test_every_original_route_still_exists(self):
        src = (Path(__file__).resolve().parent.parent / "api.py").read_text(encoding="utf-8")
        found = set(re.findall(r'@app\.(get|post|delete|put)\("([^"]+)"', src))
        missing = [r for r in self.ORIGINAL if r not in found]
        self.assertEqual(missing, [])


class WebVideoTests(unittest.TestCase):
    def test_incompatible_codec_is_transcoded_to_h264(self):
        import subprocess
        td = tempfile.mkdtemp()
        src = Path(td) / "old.mp4"
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "mpeg4", "-c:a", "aac", str(src)], check=True)
        self.assertEqual(webvideo.probe(str(src))["vcodec"], "mpeg4")
        r = webvideo.ensure_web_ready(str(src))
        self.assertEqual(r["action"], "transcode")
        info = webvideo.probe(str(src))
        self.assertEqual((info["vcodec"], info["pix_fmt"]), ("h264", "yuv420p"))
        self.assertTrue(webvideo.moov_first(str(src)))
        self.assertEqual(webvideo.ensure_web_ready(str(src))["action"], "ok")
        shutil.rmtree(td)

    def test_corrupt_file_does_not_replace_original(self):
        td = tempfile.mkdtemp()
        bad = Path(td) / "bad.mp4"
        bad.write_bytes(b"not a video" * 100)
        with self.assertRaises(Exception):
            webvideo.ensure_web_ready(str(bad))
        self.assertEqual(bad.read_bytes(), b"not a video" * 100)
        self.assertEqual([p.name for p in Path(td).iterdir()], ["bad.mp4"])     # vaqtinchalik fayl qolmaydi
        shutil.rmtree(td)


if __name__ == "__main__":
    unittest.main()
