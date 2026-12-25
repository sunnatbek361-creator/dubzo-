"""v6.0: vaqt kodi / A-V sinxron regressiya testlari (00:00 muammosi). Haqiqiy ffmpeg bilan; ffmpeg bo'lmasa o'tkazib yuboriladi.
Telegramga yuborilgan videoning davomiyligi bu yerda TEKSHIRILMAYDI (haqiqiy Telegram kerak)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
import webvideo  # noqa: E402

HAVE = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def ff(*a):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)


class PureTests(unittest.TestCase):
    def test_problems_detected(self):
        ok = {"has_video": True, "duration": 10, "v_start": 0, "a_start": 0, "start_diff": 0, "end_diff": 0.02}
        self.assertEqual(webvideo.sync_problems(ok), [])
        self.assertTrue(webvideo.sync_problems({**ok, "start_diff": 1.5}))
        self.assertTrue(webvideo.sync_problems({**ok, "end_diff": 2.0}))
        self.assertTrue(webvideo.sync_problems({**ok, "duration": 0}))
        self.assertTrue(webvideo.sync_problems({**ok, "a_start": -0.5}))

    def test_frac(self):
        self.assertAlmostEqual(webvideo._frac("30000/1001"), 29.97, 2)
        self.assertEqual(webvideo._frac("0/0"), 0.0)
        self.assertEqual(webvideo._frac(""), 0.0)


@unittest.skipUnless(HAVE, "ffmpeg yo'q")
class TimecodeRegression(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def p(self, n):
        return os.path.join(self.d, n)

    def _base(self, name="a.mp4", dur=5, extra=()):
        out = self.p(name)
        ff("-f", "lavfi", "-i", f"testsrc=size=160x120:rate=25:duration={dur}", "-f", "lavfi",
           "-i", f"sine=frequency=440:duration={dur}", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", *extra, out)
        return out

    def test_moov_at_end_duration_not_zero(self):
        src = self._base()                                   # (ffmpeg versiyasiga qarab moov oxirida bo'lishi mumkin)
        r = webvideo.ensure_web_ready(src)
        d = webvideo.diagnose(src)
        self.assertTrue(webvideo.moov_first(src))
        self.assertGreater(r["duration"], 4.5)
        self.assertEqual(webvideo.sync_problems(d), [], d)
        self.assertLess(abs(d["v_start"]), 0.1)
        self.assertLess(abs(d["a_start"]), 0.1)

    def test_delayed_audio_is_fixed(self):
        out = self.p("delay.mp4")
        ff("-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=5", "-itsoffset", "1.5", "-f", "lavfi",
           "-i", "sine=frequency=440:duration=5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out)
        before = webvideo.diagnose(out)
        self.assertTrue(webvideo.sync_problems(before), before)      # siljish topiladi
        r = webvideo.ensure_web_ready(out)
        after = webvideo.diagnose(out)
        self.assertEqual(r["action"], "syncfix")
        self.assertEqual(webvideo.sync_problems(after), [], after)
        self.assertLess(after["av_diff"], 0.25)
        self.assertGreater(after["duration"], 3.0)

    def test_cut_and_concat_keep_timeline(self):
        src = self._base(dur=6)
        s1, s2, out, lst = self.p("s1.mp4"), self.p("s2.mp4"), self.p("cat.mp4"), self.p("l.txt")
        for s, ss in ((s1, "0"), (s2, "3")):
            ff("-ss", ss, "-i", src, "-t", "2", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", s)
            self.assertLess(webvideo.diagnose(s)["av_diff"], 0.25)           # kesilgan segment: A/V mos
        with open(lst, "w") as fh:
            fh.write(f"file '{s1}'\nfile '{s2}'\n")
        ff("-f", "concat", "-safe", "0", "-i", lst, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out)
        webvideo.ensure_web_ready(out)
        d = webvideo.diagnose(out)
        self.assertAlmostEqual(d["duration"], 4.0, delta=0.4)               # nolga qaytmagan, yig'indi davomiylik
        self.assertEqual(webvideo.sync_problems(d), [], d)

    def test_log_contains_required_fields(self):
        src = self._base()
        with self.assertLogs(level="INFO") as cm:
            webvideo.log_diagnosis(src, "t1", original=5.0)
        line = cm.output[0]
        for key in ("original=", "final=", "v_start=", "a_start=", "fps=", "tb=", "sr=", "av_diff="):
            self.assertIn(key, line)

    def test_dubbed_audio_longer_than_video_is_equalised(self):
        out = self.p("long_audio.mp4")
        ff("-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=3", "-f", "lavfi", "-i", "sine=frequency=300:duration=6",
           "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out)    # dublyaj audiosi videodan uzun
        self.assertTrue(webvideo.sync_problems(webvideo.diagnose(out)))
        webvideo.ensure_web_ready(out)
        d = webvideo.diagnose(out)
        self.assertEqual(webvideo.sync_problems(d), [], d)


if __name__ == "__main__":
    unittest.main()
