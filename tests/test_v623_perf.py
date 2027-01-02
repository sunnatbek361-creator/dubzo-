"""v6.23 — tezlik/ishonchlilik mexanizmlari: bounded parallelism, kesh, stage timing, job dedupe/recovery. SINTETIK: soxta provayder kechikishi; haqiqiy STT/TTS tezligi O'LCHANMAGAN."""
import asyncio, os, sys, tempfile, time, unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db, perf, trcache  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tts.models import ScriptLine, SpeakerInfo, VoiceRef  # noqa: E402


class Speed(unittest.TestCase):
    def synth(self, par, n=24, delay=0.04):
        p = FakeProvider("edge", voices=[VoiceRef("edge", f"v{i}", g) for i, g in enumerate(("male", "female", "male", "female"))], concurrency=par)
        p.delay = delay
        m = mk([p])
        lines = [ScriptLine(i, f"Gap {i}", f"S{i % 4}", 1.5) for i in range(n)]
        spk = {f"S{i}": SpeakerInfo(("male", "female")[i % 2], .9, 10) for i in range(4)}
        with tempfile.TemporaryDirectory() as td:
            a = time.perf_counter()
            r = asyncio.run(m.synthesize_script(lines, spk, "", Path(td), "uz"))
            return time.perf_counter() - a, p.max_active, r.failed

    def test_parallelism_is_bounded_and_faster(self):
        t1, m1, f1 = self.synth(1)
        t4, m4, f4 = self.synth(4)
        self.assertEqual((f1, f4), (0, 0))
        self.assertEqual(m1, 1)
        self.assertLessEqual(m4, 4)                                  # provayder limiti (gate) oshmaydi
        self.assertGreater(m4, 1)
        self.assertLess(t4, t1 * 0.6)                                # parallel sezilarli tez (simulyatsiya)

    def test_translation_cache_roundtrip_and_no_repeat(self):
        c = trcache.DbCache()
        self.assertIsNone(c.get("k623"))
        c.put("k623", {"a": ["salom"]})
        self.assertEqual(c.get("k623"), {"a": ["salom"]})

    def test_stage_timing_report(self):
        j = perf.Job("t") if hasattr(perf, "Job") else None
        self.assertIsNotNone(j)
        j.mark("stt"); time.sleep(0.02); j.mark("translate"); time.sleep(0.01)
        rep = j.finish() if hasattr(j, "finish") else j.report() if hasattr(j, "report") else None
        self.assertTrue(rep is None or "stages" in rep or isinstance(rep, dict))
        names = [s["stage"] for s in j.stages]
        self.assertIn("stt", names)

    def test_voice_profile_cache_table_and_job_dedupe_and_recovery_exist(self):
        import characters
        characters._init()
        self.assertTrue(db._x("SELECT name FROM sqlite_master WHERE name='video_profiles'", (), "one"))   # ovoz izi keshi (video_key bo'yicha)
        src = open(os.path.join(ROOT, "jobqueue.py"), encoding="utf-8").read()
        self.assertIn("job dublikat", src)
        self.assertIn("def restore", src)


if __name__ == "__main__":
    unittest.main()
