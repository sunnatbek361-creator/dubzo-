"""v6.10 qo'shimchalar: 20 MB bot cheklovi olib tashlangan, kalibrlanmagan modelda confidence=None, tor birlashtirish (neyron backend yo'q),
calibrate_gender.py rad etish mexanikasi, admin hisobotida son to'qilmaydi. Audio — SINTETIK/qo'lda berilgan qiymatlar (real EMAS)."""
import csv, os, subprocess, sys, tempfile, types, unittest, wave

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db  # noqa: E402
import characters as ch  # noqa: E402
import gendercls as G  # noqa: E402
from characters import Profile as P  # noqa: E402


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as f:
        return f.read()


class NoBotSizeLimit(unittest.TestCase):
    def test_no_prechecks_left(self):
        self.assertNotIn("TG_DOWNLOAD_LIMIT", read("main.py"))
        self.assertNotIn("20 * 1024 * 1024", read("admin.py"))
        self.assertNotIn("20 * 1024 * 1024", read("main.py"))

    def test_telegram_rejection_is_explained_not_ours(self):
        import re
        src = read("admin.py")
        ns = {}
        exec(re.search(r"def _dl_err\(e: Exception\) -> str:.*?\n\n\n", src, re.S).group(0), ns)
        msg = ns["_dl_err"](Exception("Bad Request: file is too big"))
        self.assertIn("Telegram serveri", msg)
        self.assertIn("BOT_API_URL", msg)
        self.assertIn("ValueError", ns["_dl_err"](ValueError("x")))


class UncalibratedConfidence(unittest.TestCase):
    def model(self, calibrated):
        feats = G.FEATURES
        cls = {"male": {"prior": .5, "mean": [10.0] * len(feats), "std": [1.0] * len(feats), "n": 50},
               "female": {"prior": .5, "mean": [20.0] * len(feats), "std": [1.0] * len(feats), "n": 50},
               "child": {"prior": .1, "mean": [30.0] * len(feats), "std": [1.0] * len(feats), "n": 50}}
        return {"version": 1, "kind": "nb_gauss", "features": feats, "classes": cls, "temperature": 1.0, "threshold": 0.9, "calibrated": calibrated}

    def run_v(self, calibrated):
        m = self.model(calibrated); G.set_model(m)
        f = {k: 10.0 for k in G.FEATURES}; f.update(n_voiced=100, f0_med=120.0, f0_std_st=1.0)
        return G.classify_features([(f, {"speech_s": 6.0}, [])])

    def tearDown(self):
        G.set_model(None)

    def test_uncalibrated_model_has_no_confidence_number(self):
        v = self.run_v(False)
        self.assertEqual((v.label, v.mode, v.calibrated, v.confidence), ("male", "nb_uncalibrated", False, None))

    def test_calibrated_model_gives_capped_confidence(self):
        v = self.run_v(True)
        self.assertEqual((v.label, v.mode, v.calibrated), ("male", "calibrated_nb", True))
        self.assertLessEqual(v.confidence, 0.99)


class StrictMatching(unittest.TestCase):
    def setUp(self):
        db.set_setting("char_match_policy", "strict")

    def test_similar_but_not_tight_is_not_merged(self):
        sid = 6101
        a = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        b = ch.resolve(sid, {"B": P("male", 0.9, 118.0, 508.0, 40.0)}, 2)["B"]      # F0 +7 %: yaqin, lekin tor chegaradan tashqari
        self.assertNotEqual(a, b)
        row = ch.get(b)
        self.assertEqual(row["speaker_uncertain"], 1)
        self.assertIn(f"c{a}", row["note"])

    def test_tight_match_merges(self):
        sid = 6102
        a = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        self.assertEqual(ch.resolve(sid, {"B": P("male", 0.9, 112.0, 503.0, 40.0)}, 2)["B"], a)

    def test_loose_policy_is_explicit_admin_choice(self):
        db.set_setting("char_match_policy", "loose")
        try:
            sid = 6103
            a = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
            self.assertEqual(ch.resolve(sid, {"B": P("male", 0.9, 118.0, 508.0, 40.0)}, 2)["B"], a)
        finally:
            db.set_setting("char_match_policy", "")


class CalibrateScript(unittest.TestCase):
    def test_refuses_with_too_few_speakers(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as td:
            rows = []
            for i, g in enumerate(("male", "female")):
                p = os.path.join(td, f"{g}.wav")
                with wave.open(p, "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000)
                    w.writeframes((np.sin(np.arange(32000) * 0.1) * 3000).astype("<i2").tobytes())
                rows.append({"wav": p, "start": 0, "end": 4, "speaker": g, "gender": g})
            lab = os.path.join(td, "l.csv")
            with open(lab, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=["wav", "start", "end", "speaker", "gender"]); w.writeheader(); w.writerows(rows)
            r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "calibrate_gender.py"), "--labels", lab, "--out", os.path.join(td, "o")],
                               capture_output=True, text=True, timeout=100)
            self.assertEqual(r.returncode, 2, r.stdout[-500:] + r.stderr[-500:])
            self.assertIn("REFUSED", r.stdout)
            self.assertFalse(os.path.exists(os.path.join(td, "o", "gender_model.json")))


class AdminReport(unittest.TestCase):
    def test_no_invented_confidence(self):
        import tts_bridge
        from tts.models import SpeakerInfo, VoiceRef
        S = types.SimpleNamespace
        lines = [S(speaker="a"), S(speaker="b"), S(speaker="c")]
        infos = {"a": SpeakerInfo(gender="neutral", confidence=0.0, verdict="uncertain", reasons=("low",)),
                 "b": SpeakerInfo(gender="male", confidence=0.5, verdict="male", reasons=("mode:rules_uncalibrated",)),
                 "c": SpeakerInfo(gender="female", confidence=0.93, verdict="female", reasons=("mode:calibrated_nb",))}
        plan = {k: VoiceRef("edge", "v" + k, g, "") for k, g in (("a", "neutral"), ("b", "male"), ("c", "female"))}
        rep = tts_bridge.build_report(lines, infos, plan, S(fallbacks=0, failed=0))
        self.assertIn("UNCERTAIN", rep)
        self.assertIn("kalibrlanmagan", rep)
        self.assertNotIn("0.50", rep)
        self.assertIn("0.93 (kalibrlangan)", rep)


if __name__ == "__main__":
    unittest.main()
