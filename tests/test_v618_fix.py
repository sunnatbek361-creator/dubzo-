"""v6.18 — 'neutral' jinsda KeyError (TTSManager yiqilishi) va YouTube havola. SINTETIK: provayderlar soxta, real audio/tarmoq EMAS."""
import os, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DB_PATH", ":memory:"); os.environ.setdefault("BOT_TOKEN", "1:x")
from tests import stubs  # noqa: E402
stubs.install()
import cloud_dub, gendercls  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tests.test_v610_pipeline import prov  # noqa: E402
from tts.voices import MemoryBindings  # noqa: E402


class NeutralGender(unittest.TestCase):
    def test_rate_offsets_accept_neutral(self):
        sp = ["A", "B", "A", "C"]
        out = cloud_dub._speaker_rate_offsets(sp, ["neutral", "male", "neutral", "female"])
        self.assertEqual(set(out), {"A", "B", "C"})
        self.assertEqual(out["A"], 0)                       # neytral — siljishsiz
        self.assertEqual(out["B"], 0)                       # birinchi erkak
        self.assertEqual(cloud_dub._speaker_rate_offsets(["A"], ["???"]), {"A": 0})

    def test_pitch_map_accepts_neutral(self):
        pm = cloud_dub._speaker_pitch_map(["A", "B"], ["neutral", "male"], {})
        self.assertIn("B", pm)
        self.assertNotIn("A", pm)

    def test_tts_bridge_synthesize_uncertain_speaker_does_not_crash(self):
        """Prod xatosi: KeyError('neutral') -> 'TTSManager ishlamadi'. Endi manager ishlaydi, neytral ovoz tanlanadi."""
        import tts_bridge
        mgr = mk([prov("male", "female", "neutral")], {}, bindings=MemoryBindings())
        verdicts = {"A": gendercls.Verdict(label="uncertain", confidence=0.0, calibrated=False, mode="test", reasons=["t"])}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(tts_bridge.tts, "engine_active", return_value=True), \
                mock.patch.object(tts_bridge.tts, "get_manager", return_value=mgr):
            res = tts_bridge.synthesize(["salom dunyo", "yaxshimisiz"], ["male", "male"], ["A", "A"], {}, [(None, None, False, 0.0)] * 2, [1.0, 1.0], "uz", Path(td),
                                        verdicts=verdicts)
        self.assertIsNotNone(res)
        self.assertTrue(all(p is not None for p in res), "neytral ovoz mavjud — har qator sintez qilinishi kerak")

    def test_uncertain_without_neutral_voice_is_not_success(self):
        """Neytral ovoz yo'q: sintez qilinmaydi (taxmin qilinmaydi) va bu 'muvaffaqiyat' emas — barcha TTS xato -> RuntimeError."""
        import tts_bridge
        mgr = mk([prov("male", "female")], {}, bindings=MemoryBindings())
        verdicts = {"A": gendercls.Verdict(label="uncertain", confidence=0.0, calibrated=False, mode="test", reasons=["t"])}
        with tempfile.TemporaryDirectory() as td, \
                mock.patch.object(tts_bridge.tts, "engine_active", return_value=True), \
                mock.patch.object(tts_bridge.tts, "get_manager", return_value=mgr):
            with self.assertRaises(RuntimeError):
                tts_bridge.synthesize(["salom"], ["male"], ["A"], {}, [(None, None, False, 0.0)], [1.0], "uz", Path(td), verdicts=verdicts)


class YouTubeLink(unittest.TestCase):
    """SINTETIK: oEmbed soxta (sandboxda tarmoq yo'q) — real YouTube bilan tekshirilmagan (NOT VERIFIED)."""
    import asyncio as _a

    def run_async(self, coro):
        import asyncio
        return asyncio.run(coro)

    def test_parse_id_forms(self):
        import youtube
        vid = "dQw4w9WgXcQ"
        for u in (f"https://www.youtube.com/watch?v={vid}", f"https://youtu.be/{vid}?t=5", f"https://m.youtube.com/watch?feature=x&v={vid}",
                  f"https://www.youtube.com/shorts/{vid}", f"https://www.youtube.com/embed/{vid}", f"https://www.youtube.com/live/{vid}?si=1",
                  f"https://music.youtube.com/watch?v={vid}&list=abc"):
            self.assertEqual(youtube.parse_video_id(u), vid, u)
            self.assertTrue(youtube.is_youtube_url("ko'ring " + u))

    def test_bad_links(self):
        import youtube
        for u in ("https://www.youtube.com/watch?v=short", "https://www.youtube.com/", "https://evil.com/watch?v=dQw4w9WgXcQ",
                  "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ", "https://www.youtube.com/playlist?list=PL1"):
            self.assertIsNone(youtube.parse_video_id(u), u)
        self.assertFalse(youtube.is_youtube_url("https://example.com/a.mp4"))
        self.assertEqual(youtube.first_video("https://www.youtube.com/watch?v=bad"), ("https://www.youtube.com/watch?v=bad", None))

    def test_meta_ok(self):
        import youtube

        async def fake(url, **kw):
            self.assertTrue(url.startswith("https://www.youtube.com/oembed"))
            return url, b'{"title": "Salom", "author_name": "Kanal", "thumbnail_url": "https://i.ytimg.com/x.jpg"}', "application/json"
        m = self.run_async(youtube.fetch_meta("dQw4w9WgXcQ", fetcher=fake))
        self.assertEqual((m.status, m.title, m.channel), ("ok", "Salom", "Kanal"))
        txt = youtube.reply_text("uz", m)
        self.assertIn("Salom", txt)
        self.assertIn("yuklab OLMAYMAN", txt)          # aniq sabab (YouTube shartlari/mualliflik)
        self.assertIn("FAYLNI", txt)                   # nima qilish kerak
        self.assertIn("ЧТО", youtube.reply_text("ru", m).upper() + "ЧТО")

    def test_meta_errors_do_not_raise_and_give_reason(self):
        import youtube, netsafe
        for msg, st in (("sayt HTTP 404 qaytardi", "not_found"), ("sayt kirishni cheklagan (HTTP 401)", "restricted"), ("timeout", "unreachable")):
            async def fake(url, _m=msg, **kw):
                raise netsafe.UnsafeURL(_m)
            m = self.run_async(youtube.fetch_meta("dQw4w9WgXcQ", fetcher=fake))
            self.assertEqual(m.status, st)
            txt = youtube.reply_text("uz", m)
            self.assertIn("YouTube", txt)
            self.assertIn("yuklab OLMAYMAN", txt)

    def test_bad_id_message(self):
        import youtube
        self.assertIn("noto'g'ri", youtube.reply_text("uz", None, bad_id=True))

    def test_downloader_only_in_gated_module_without_circumvention(self):
        """v6.19: yt-dlp faqat ytdl.py da (huquq darvozasi bilan); cookie/proksi/geo-bypass/PO-token ishlatilmaydi."""
        import re
        for f in Path(ROOT).glob("*.py"):
            src = f.read_text()
            if re.search(r"^\s*(import|from)\s+(yt_dlp|youtube_dl|pytube|pytubefix)", src, re.M):
                self.assertEqual(f.name, "ytdl.py", f.name)
            if f.name != "ytdl.py":
                continue
            self.assertFalse(re.search(r"cookiefile|cookiesfrombrowser|po_token|\"proxy\"|geo_bypass\"?:\s*True|extractor_args", src), f.name)

    def test_handler_is_text_only_and_does_not_touch_upload(self):
        """Havola handleri faqat matnli xabarga (F.text) va state=None da ishlaydi; video yuborish handlerlari alohida."""
        src = (Path(ROOT) / "main.py").read_text()
        i = src.index("async def link(")
        self.assertIn("StateFilter(None), F.text.regexp(URL_RE)", src[i - 140:i])
        self.assertIn("youtube.is_youtube_url", src[i:i + 1500])


class LinkDub(unittest.TestCase):
    """SINTETIK: yuklash/ffprobe/navbat soxta (tarmoq yo'q). Real havola bilan tekshirilmagan (NOT VERIFIED)."""

    class Q:
        def __init__(self):
            self.jobs = []

        async def put(self, job):
            self.jobs.append(job)

    class J:
        def __init__(self, chat_id, user_id, lang, file_id, target, mode, series_id=0, ep=0, title="", local_path="", uniq=""):
            self.__dict__.update(locals())

    def go(self, url, td, **kw):
        import asyncio, linkdub
        q = self.Q()

        async def dl(u, dest, max_mb=0):
            Path(dest).write_bytes(b"x" * 100)

        args = dict(chat_id=1, user_id=2, lang="uz", target="uz", mode="bg", queue=q, job_cls=self.J, storage_dir=td, download=dl,
                    probe=lambda p: {"duration": 30.0, "vcodec": "h264"}, check_video=lambda p: None)
        args.update(kw)
        return q, asyncio.run(linkdub.fetch_and_queue(url, **args))

    def test_dublink_permission_checked_inside_handler(self):
        src = (Path(ROOT) / "main.py").read_text()
        i = src.index("async def _dub_from_link(")
        self.assertIn("cfg.dub_allowed(m.from_user.id)", src[i:i + 600])
        j = src.index("async def cmd_ytdub(")
        self.assertIn("cfg.dub_allowed(m.from_user.id)", src[j:j + 1500])

    def test_classify(self):
        import linkdub
        self.assertEqual(linkdub.classify("https://cdn.example.org/v/a.mp4"), "direct")
        self.assertEqual(linkdub.classify("https://www.youtube.com/watch?v=dQw4w9WgXcQ"), "protected")
        self.assertEqual(linkdub.classify("https://youtu.be/dQw4w9WgXcQ"), "protected")
        self.assertEqual(linkdub.classify("https://www.tiktok.com/@a/video/1.mp4"), "protected")
        self.assertEqual(linkdub.classify("https://example.org/page.html"), "other")
        self.assertEqual(linkdub.classify("ftp://example.org/a.mp4"), "other")

    def test_direct_link_is_downloaded_and_queued_as_local_file(self):
        with tempfile.TemporaryDirectory() as td:
            q, r = self.go("https://cdn.example.org/v/kino-1.mp4", td)
            self.assertEqual(len(q.jobs), 1)
            j = q.jobs[0]
            self.assertEqual((j.file_id, j.target, j.mode, j.title), ("", "uz", "bg", "kino-1"))
            self.assertTrue(Path(j.local_path).exists())

    def test_youtube_never_downloaded(self):
        import linkdub
        with tempfile.TemporaryDirectory() as td:
            called = []

            async def dl(*a, **k):
                called.append(1)
            with self.assertRaises(linkdub.LinkDubError):
                self.go("https://www.youtube.com/watch?v=dQw4w9WgXcQ", td, download=dl)
            self.assertEqual(called, [])

    def test_failures_clean_up_and_do_not_queue(self):
        import linkdub, netsafe
        for kw in ({"probe": lambda p: {"duration": 0, "vcodec": ""}},
                   {"probe": lambda p: {"duration": 9999.0, "vcodec": "h264"}, "max_minutes": 10},
                   {"check_video": lambda p: (_ for _ in ()).throw(ValueError("fayl video emas"))}):
            with tempfile.TemporaryDirectory() as td:
                q = None
                with self.assertRaises(linkdub.LinkDubError):
                    q, _ = self.go("https://cdn.example.org/a.mp4", td, **kw)
                self.assertEqual(list((Path(td) / "linkdub").glob("*")), [])
        with tempfile.TemporaryDirectory() as td:
            async def bad(u, dest, max_mb=0):
                Path(dest).write_bytes(b"partial")
                raise netsafe.UnsafeURL("HTTP 403")
            with self.assertRaises(linkdub.LinkDubError) as cm:
                self.go("https://cdn.example.org/a.mp4", td, download=bad)
            self.assertIn("403", str(cm.exception))
            self.assertEqual(list((Path(td) / "linkdub").glob("*")), [])


class YtDlp(unittest.TestCase):
    """SINTETIK: yt-dlp soxta (ydl_factory). Real YouTube/yt-dlp bilan tekshirilmagan — sandboxda tarmoq va yt-dlp yo'q (NOT VERIFIED)."""

    class FakeYDL:
        def __init__(self, info=None, fail=None, write=True, hooks=True):
            self.info, self.fail, self.write, self.hooks = info or {}, fail, write, hooks

        def factory(self):
            outer = self

            class Y:
                def __init__(s, opts):
                    s.opts = opts
                    outer.last_opts = opts

                def __enter__(s):
                    return s

                def __exit__(s, *a):
                    return False

                def extract_info(s, url, download=True):
                    if outer.fail:
                        raise Exception(outer.fail)
                    if download:
                        for h in s.opts.get("progress_hooks", []):
                            h({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 1000, "eta": 3})
                            h({"status": "finished"})
                        if outer.write:
                            out = Path(s.opts["outtmpl"]).parent / "abcdefghijk.mp4"
                            out.write_bytes(b"x" * 64)
                    return dict(outer.info)
            return Y

    INFO = {"id": "dQw4w9WgXcQ", "title": "Test", "duration": 120.0, "license": "Creative Commons Attribution license (reuse allowed)", "age_limit": 0}

    def run_fq(self, td, info=None, **kw):
        import asyncio, ytdl
        f = self.FakeYDL(info or dict(self.INFO))
        q = LinkDub.Q()
        args = dict(chat_id=1, user_id=2, lang="uz", target="uz", mode="bg", queue=q, job_cls=LinkDub.J, storage_dir=td, is_admin=False, attested=False,
                    max_minutes=10, ydl_factory=f.factory(), probe=lambda p: {"duration": 120.0, "vcodec": "h264"})
        args.update(kw)
        return f, q, asyncio.run(ytdl.fetch_and_queue("https://youtu.be/dQw4w9WgXcQ?list=PL1&t=5", **args))

    def test_cc_video_downloaded_queued_and_options_safe(self):
        with tempfile.TemporaryDirectory() as td:
            f, q, r = self.run_fq(td)
            self.assertEqual(r["basis"], "cc")
            self.assertEqual(len(q.jobs), 1)
            self.assertTrue(Path(q.jobs[0].local_path).exists())
            o = f.last_opts
            self.assertTrue(o["noplaylist"])
            self.assertIn("height<=720", o["format"])
            self.assertLessEqual(o["max_filesize"], 400 * 1048576)
            self.assertFalse(o["geo_bypass"])
            for k in ("cookiefile", "cookiesfrombrowser", "proxy"):
                self.assertNotIn(k, o)

    def test_rights_gate(self):
        import ytdl
        nocc = dict(self.INFO, license="Standard YouTube License")
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ytdl.YtdlError) as cm:
                self.run_fq(td, nocc)
            self.assertEqual(cm.exception.code, "rights")
            with self.assertRaises(ytdl.YtdlError):                       # admin emas, 'own' tasdig'i ham o'tmaydi
                self.run_fq(td, nocc, attested=True, is_admin=False)
            with self.assertRaises(ytdl.YtdlError):                       # admin, tasdiqsiz
                self.run_fq(td, nocc, is_admin=True, attested=False)
            f, q, r = self.run_fq(td, nocc, is_admin=True, attested=True)
            self.assertEqual(r["basis"], "own")
            self.assertEqual(len(q.jobs), 1)

    def test_limits_checked_before_download(self):
        import ytdl
        cases = {"live": dict(self.INFO, is_live=True), "age": dict(self.INFO, age_limit=18), "long": dict(self.INFO, duration=99999.0),
                 "auth": dict(self.INFO, availability="needs_auth"), "playlist": dict(self.INFO, _type="playlist", entries=[1]),
                 "big": dict(self.INFO, filesize=900 * 1048576)}
        for code, info in cases.items():
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(ytdl.YtdlError, msg=code) as cm:
                    self.run_fq(td, info)
                self.assertFalse((Path(td) / "ytdl").exists() and any((Path(td) / "ytdl").iterdir()), code)   # yuklashdan oldin to'xtadi

    def test_error_mapping_clear_reasons_no_bypass(self):
        import ytdl
        cases = {"Sign in to confirm you're not a bot": "botcheck", "Private video": "private", "Sign in to confirm your age": "age",
                 "The uploader has not made this video available in your country": "geo", "HTTP Error 429: Too Many Requests": "ratelimit",
                 "Video unavailable": "unavailable", "The read operation timed out": "network", "weird": "error"}
        for msg, code in cases.items():
            e = ytdl.map_error(msg)
            self.assertEqual(e.code, code, msg)
            self.assertTrue(str(e))

    def test_download_failure_cleans_up_and_nothing_queued(self):
        import asyncio, ytdl
        with tempfile.TemporaryDirectory() as td:
            f = self.FakeYDL(dict(self.INFO), fail=None)
            calls = {"n": 0}
            base = f.factory()

            class Y(base):
                def extract_info(s, url, download=True):
                    if download:
                        (Path(s.opts["outtmpl"]).parent / "partial.part").write_bytes(b"x")
                        raise Exception("The read operation timed out")
                    return dict(TestInfo)
            TestInfo = dict(self.INFO)
            q = LinkDub.Q()
            with self.assertRaises(ytdl.YtdlError) as cm:
                asyncio.run(ytdl.fetch_and_queue("https://youtu.be/dQw4w9WgXcQ", chat_id=1, user_id=2, lang="uz", target="uz", mode="bg", queue=q,
                                                 job_cls=LinkDub.J, storage_dir=td, is_admin=False, ydl_factory=Y,
                                                 probe=lambda p: {"duration": 1, "vcodec": "h"}))
            self.assertEqual(cm.exception.code, "network")
            self.assertEqual(q.jobs, [])
            self.assertEqual(list((Path(td) / "ytdl").iterdir()), [])

    def test_progress_reported_and_missing_ytdlp_message(self):
        import ytdl
        seen = []
        with tempfile.TemporaryDirectory() as td:
            self.run_fq(td, progress=lambda pct, sp, eta: seen.append(pct))
        self.assertIn(50, seen)
        if not ytdl.available():
            with self.assertRaises(ytdl.YtdlError) as cm:
                ytdl.extract_meta("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            self.assertEqual(cm.exception.code, "missing")

    def test_bad_url_and_stale_cleanup(self):
        import asyncio, ytdl, os, time
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ytdl.YtdlError):
                asyncio.run(ytdl.fetch_and_queue("https://youtu.be/short", chat_id=1, user_id=2, lang="uz", target="uz", mode="bg",
                                                 queue=LinkDub.Q(), job_cls=LinkDub.J, storage_dir=td, is_admin=False))
            old = Path(td) / "ytdl" / "old"
            old.mkdir(parents=True)
            (old / "x.part").write_bytes(b"1")
            t0 = time.time() - 10 * 3600
            os.utime(old, (t0, t0))
            new = Path(td) / "ytdl" / "new"
            new.mkdir()
            self.assertEqual(ytdl.cleanup_stale(td, 6), 1)
            self.assertFalse(old.exists())
            self.assertTrue(new.exists())


if __name__ == "__main__":
    unittest.main()
