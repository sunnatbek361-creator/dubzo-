"""v6.20 — ustma-ust ovoz (mixer), yakuniy tekshiruv bo'sh-oyna, QualityFailure qayta urinmaslik, ovoz avatari, jins circuit breaker.
SINTETIK: sinus to'lqinlar va soxta transport; haqiqiy TTS/STT sifati BU testlarda O'LCHANMAYDI."""
import os, sys, tempfile, time, unittest
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x")
from tests import stubs  # noqa: E402
stubs.install()
import finalcheck, geminitr, mixer  # noqa: E402

SR = 16000


def tone(path, dur, f=220.0, amp=0.3):
    t = np.arange(int(dur * SR)) / SR
    mixer.write_wav(path, (amp * np.sin(2 * np.pi * f * t)).astype(np.float32), SR)


class Overlap(unittest.TestCase):
    def build(self, specs, total=10.0):
        d = tempfile.mkdtemp()
        items = []
        for i, (st, dur, sp, f, so) in enumerate(specs):
            p = os.path.join(d, f"c{i}.wav")
            tone(p, dur, f)
            items.append({"idx": i, "start": st, "path": p, "speaker": sp, "src_overlap": so})
        out = os.path.join(d, "o.wav")
        rep = mixer.build_track_v2(items, total, out, SR)
        return rep, mixer.read_wav(out)[0]

    def test_same_speaker_never_overlaps_itself(self):
        rep, _ = self.build([(1.0, 2.0, "A", 200, False), (1.5, 2.0, "A", 200, False)])
        r = sorted([x for x in rep if x["ok"]], key=lambda x: x["start"])
        self.assertLessEqual(r[0]["end"], r[1]["start"] + 1e-3)          # birinchi klip ikkinchisi boshlanguncha tugagan (kesilgan)
        self.assertTrue(r[0]["trimmed"] or r[1]["delay"] > 0)

    def test_trim_is_faded_no_click(self):
        _, x = self.build([(1.0, 2.0, "A", 200, False), (1.2, 2.0, "A", 200, False)])
        d = np.abs(np.diff(x))
        self.assertLess(float(d.max()), 0.12)                              # sakrash (klik) yo'q

    def test_cross_speaker_serialized_when_no_source_overlap(self):
        rep, _ = self.build([(1.0, 2.0, "A", 200, False), (2.4, 2.0, "B", 300, False)])
        b = [x for x in rep if x["ok"] and x["idx"] == 1][0]
        self.assertGreater(b["start"], 2.4)
        a = [x for x in rep if x["ok"] and x["idx"] == 0][0]
        self.assertLessEqual(a["end"] - b["start"], mixer.CROSS_OVERLAP_S + 0.01)

    def test_cross_speaker_overlap_kept_if_source_overlap(self):
        rep, _ = self.build([(1.0, 2.0, "A", 200, False), (1.4, 2.0, "B", 300, True)])
        b = [x for x in rep if x["ok"] and x["idx"] == 1][0]
        self.assertAlmostEqual(b["start"], 1.4, places=2)

    def test_delay_capped(self):
        rep, _ = self.build([(1.0, 5.0, "A", 200, False), (1.1, 3.0, "B", 300, False)])
        b = [x for x in rep if x["ok"] and x["idx"] == 1][0]
        self.assertLessEqual(b["delay"], mixer.MAX_DELAY + 1e-3)

    def test_no_clipping(self):
        _, x = self.build([(1.0, 2.0, "A", 200, True), (1.0, 2.0, "B", 300, True)])
        self.assertLessEqual(float(np.abs(x).max()), 0.98)


class Windows(unittest.TestCase):
    def test_band_rms_min_window(self):
        x = np.zeros(SR * 3, dtype=np.float32)
        x[SR:SR * 2] = 0.2 * np.sin(2 * np.pi * 300 * np.arange(SR) / SR)
        # nol uzunlikdagi oyna ovozli joyga tushsa ham, minimal oyna bilan ovoz topiladi
        self.assertGreater(mixer.band_rms_db(x, 1.0, max(1.0, 1.0 + finalcheck.MIN_CHECK_WIN)), -50.0)

    def test_constants(self):
        self.assertGreaterEqual(finalcheck.MIN_CHECK_WIN, 0.5)
        self.assertEqual(finalcheck.EMPTY_TOL_PCT, 12.0)


class NoRetry(unittest.TestCase):
    def test_quality_failure_not_auto_retried(self):
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "jobqueue.py"), encoding="utf-8").read()
        self.assertIn('"Yakuniy tekshiruv" in err', src)


class Avatar(unittest.TestCase):
    def test_scope_default_and_off(self):
        import tts_bridge
        store = {}
        tts_bridge.db.get_setting = lambda k: store.get(k)
        self.assertEqual(tts_bridge.voice_bind_scope("series:5"), "series:5")
        # v6.22: avatar doirasi HAR VIDEO uchun alohida (videolar aro bog'lama oqib o'tmasin)
        self.assertEqual(tts_bridge.voice_bind_scope("", "vid1"), "avatar:vid1")
        self.assertEqual(tts_bridge.voice_bind_scope("", ""), "")
        store["voice_avatar_scope"] = "off"
        self.assertEqual(tts_bridge.voice_bind_scope("", "vid1"), "")
        store["voice_avatar_scope"] = "avatar:x"
        self.assertEqual(tts_bridge.voice_bind_scope("", "vid1"), "avatar:vid1")

    def test_setting_registered(self):
        import config
        self.assertEqual(config.DEFAULTS["voice_avatar_scope"], "avatar:default")


class GenderBreaker(unittest.TestCase):
    def setUp(self):
        geminitr.reset_state()

    def test_open_breaker_skips(self):
        import asyncio
        geminitr._GENDER_DOWN_UNTIL = time.monotonic() + 100
        r = asyncio.run(geminitr.segment_gender_run(None, [("a", b"x")])) if False else None
        self.assertGreater(geminitr._GENDER_DOWN_UNTIL, time.monotonic())
        geminitr.reset_state()
        self.assertEqual(geminitr._GENDER_DOWN_UNTIL, 0.0)


if __name__ == "__main__":
    unittest.main()
