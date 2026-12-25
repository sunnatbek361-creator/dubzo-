"""v6.15: xato logini o'qish (/dubqa asosi) va past ovoz uchun ixtiyoriy STT normallashtirish. Sintetik ma'lumot; STT aniqligi O'LCHANMAGAN."""
import json, os, subprocess, tempfile, unittest
from pathlib import Path
import numpy as np

os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import stubs  # noqa: E402
stubs.install()
import config, dubflow, dialogue, cloud_dub, mixer


def _tone_video(path, amp_db):
    sr = 16000
    t = np.arange(sr * 6) / sr
    env = (np.sin(2 * np.pi * 0.7 * t) > -0.2).astype(float)
    x = (np.sin(2 * np.pi * 180 * t) * env * 10 ** (amp_db / 20)).astype(np.float32)
    wav = Path(path).with_suffix(".wav")
    mixer.write_wav(wav, x, sr, channels=2)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=64x64:d=6:r=10", "-i", str(wav), "-c:v", "libx264", "-c:a", "aac", "-shortest", str(path)], check=True)


def _mean_db(mp3):
    r = subprocess.run(["ffmpeg", "-nostats", "-i", str(mp3), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True)
    return float([l for l in r.stderr.splitlines() if "mean_volume" in l][0].split(":")[1].split()[0])


class Ledgers(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        os.environ["STORAGE_DIR"] = self.d

    def _ledger(self, fail=True):
        segs = [(0.0, 2.0, "hello there"), (2.5, 4.0, "how are you")]
        L = dialogue.Ledger(segs)
        L.apply_translations(["salom", ""], "uz") if fail else L.apply_translations(["salom", "yaxshimisiz"], "uz")
        for s in L.segs:
            s.tts_status = "ok" if s.tr_status == "ok" else "pending"
        qa = dialogue.final_qa(L, gate="strict")
        dubflow.save_ledger(L, Path(self.d) / "wd", "vid_test1", qa)
        return L

    def test_report_lists_failed_segment_with_stage_and_no_secrets(self):
        self._ledger(True)
        txt = dubflow.ledger_report("vid_test1")
        self.assertIn("TAYYOR EMAS", txt)
        self.assertIn("#1", txt)               # muvaffaqiyatsiz segment ko'rsatilgan
        self.assertIn("how are you", txt)
        self.assertNotIn("#0 ", txt)           # muvaffaqiyatli segment ro'yxatda yo'q
        rows = dubflow.list_ledgers(5)
        self.assertEqual(rows[0][0], "vid_test1")
        self.assertFalse(rows[0][2])

    def test_unknown_or_malicious_id(self):
        self.assertIn("topilmadi", dubflow.ledger_report("../../etc/passwd"))
        self.assertIn("topilmadi", dubflow.ledger_report("nope"))


class SttNorm(unittest.TestCase):
    def test_default_off_and_on_raises_quiet_level_without_clipping(self):
        wd = Path(tempfile.mkdtemp())
        v = str(wd / "q.mp4")
        _tone_video(v, -34)
        out = {}
        _orig = cloud_dub.cfg.get
        self.addCleanup(lambda: setattr(cloud_dub.cfg, "get", _orig))
        for mode in ("0", "1"):
            cloud_dub.cfg.get = (lambda k, _m=mode, _g=_orig: _m if k == "stt_norm" else _g(k))
            mp3 = wd / f"o{mode}.mp3"
            cloud_dub.extract_audio(v, str(mp3), wd / f"p{mode}.raw", v_start=0.0, a_start=0.0, channels=2)
            out[mode] = _mean_db(mp3)
        self.assertGreater(out["1"], out["0"] + 3.0)   # yumshoq ko'tarilish
        self.assertLess(out["1"], -6.0)                # clipping yo'q


if __name__ == "__main__":
    unittest.main()


class TtsBenchTool(unittest.TestCase):
    """scripts/tts_bench_real.py mantiqi SOXTA provayder bilan (real TTS EMAS)."""
    def test_analyze_and_run_with_fake_manager(self):
        import asyncio, importlib.util
        spec = importlib.util.spec_from_file_location("tb", str(Path(__file__).resolve().parent.parent / "scripts" / "tts_bench_real.py"))
        tb = importlib.util.module_from_spec(spec); spec.loader.exec_module(tb)
        d = Path(tempfile.mkdtemp())

        class V: voice_id = "v1"
        class M:
            n = 0
            async def synthesize_text(self, text, lang, gender, out, provider=None):
                M.n += 1
                if M.n == 3:
                    raise RuntimeError("provider down key=sk_" + "a" * 32)
                sr = 16000; t = np.arange(sr * 2) / sr
                x = (0.4 * np.sin(2 * np.pi * 150 * t) * (t > 0.2)).astype(np.float32)
                p = Path(out) / f"c{M.n}.wav"; mixer.write_wav(p, x, sr); return p, V()
        res = asyncio.run(tb.run(M(), ["fake"], ["male"], 1, d, texts=["bir", "ikki", "uch", "to'rt", "besh"]))
        s = res["summary"]["fake/male"]
        self.assertEqual((s["requests"], s["ok"], s["failed"]), (5, 4, 1))
        self.assertNotIn("sk_" + "a" * 32, json.dumps(res))          # kalit logga/natijaga tushmaydi
        ok = [r for r in res["rows"] if r.get("ok")][0]
        self.assertAlmostEqual(ok["f0_median_hz"], 150, delta=8)
        self.assertGreater(ok["lead_s"], 0.1)
        self.assertEqual(s["voice_consistency"]["v1"]["n"], 4)
