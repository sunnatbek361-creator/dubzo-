"""v6.10 ZERO-GUESS jins tasnifi: sifat darvozasi, UNCERTAIN majburiyligi, kalibrlangan model mexanikasi, metrikalar.
Barcha audio SINTETIK (synthvoice) — bu REAL yorliqli audio natijasi EMAS."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import numpy as np  # noqa: E402
import audioqual as AQ  # noqa: E402
import gendercls as G  # noqa: E402
import synthvoice as sv  # noqa: E402

RNG = np.random.default_rng(2026)


def spk(kind, f0=None, noise=-35.0, dur=4.0):
    pcm, spans, sp = sv.speaker_signal(kind, RNG, (f0, f0) if f0 else None, noise, dur)
    return pcm, spans


class AudioQualityTests(unittest.TestCase):
    def test_clean_ok(self):
        pcm, _ = spk("male", 110)
        self.assertTrue(AQ.assess(pcm[:32000] / 32768.0)["ok"])

    def test_noise_clipping_silence_short_flagged(self):
        noisy, _ = spk("male", 110, noise=-8.0)
        self.assertIn("low_snr", AQ.assess(noisy[:32000] / 32768.0)["reasons"])
        self.assertIn("clipped", AQ.assess(np.clip(np.random.default_rng(1).standard_normal(32000) * 3, -1, 1))["reasons"])
        self.assertIn("silent", AQ.assess(np.zeros(32000))["reasons"])
        self.assertIn("too_short", AQ.assess(np.zeros(100))["reasons"])


class RulesModeTests(unittest.TestCase):
    def setUp(self):
        G.set_model(None)

    def test_clear_low_male_is_male_without_fake_confidence(self):
        decided = []
        for _ in range(6):
            pcm, spans = spk("male", float(RNG.uniform(90, 120)))
            decided.append(G.classify_pcm(pcm, spans))
        v = next((x for x in decided if x.label == "male"), None)
        self.assertIsNotNone(v, [x.reasons for x in decided])
        self.assertIsNone(v.confidence)                 # kalibrlanmagan: son to'qib chiqarilmaydi
        self.assertFalse(v.calibrated)
        self.assertEqual(v.mode, "rules_uncalibrated")
        self.assertTrue(all(x.label in ("male", "uncertain") for x in decided))      # hech qachon ayol emas

    def test_child_never_adult(self):
        for _ in range(8):
            pcm, spans = spk("child")
            self.assertEqual(G.classify_pcm(pcm, spans).label, "uncertain")

    def test_noisy_audio_is_uncertain(self):
        for kind in ("male", "female"):
            pcm, spans = spk(kind, noise=-8.0)
            v = G.classify_pcm(pcm, spans)
            self.assertEqual(v.label, "uncertain")
            self.assertTrue(any("low_snr" in r for r in v.reasons))

    def test_insufficient_speech_is_uncertain(self):
        pcm, _ = spk("male", 100)
        v = G.classify_pcm(pcm, [(0.0, 1.5)])
        self.assertEqual(v.label, "uncertain")
        self.assertIn("insufficient_clean_speech", v.reasons)

    def test_overlap_or_bad_segments_rejected(self):
        f = {"n_voiced": 100, "f0_med": 110.0, "df": 500.0, "f0_std_st": 1.0}
        q = {"speech_s": 5.0}
        v = G.classify_features([(f, q, ["overlap_suspected"])])
        self.assertEqual((v.label, v.n_used, v.n_rejected), ("uncertain", 0, 1))

    def test_f0_alone_or_missing_formant_is_not_enough(self):
        f = {"n_voiced": 100, "f0_med": 110.0, "df": None, "f0_std_st": 1.0}
        v = G.classify_features([(f, {"speech_s": 5.0}, [])])
        self.assertEqual(v.label, "uncertain")
        self.assertIn("rules_need_f0_and_formant", v.reasons)
        f2 = {"n_voiced": 100, "f0_med": 110.0, "df": 580.0, "f0_std_st": 1.0}          # F0 erkak, tembr ayol -> kelishmaslik
        self.assertEqual(G.classify_features([(f2, {"speech_s": 5.0}, [])]).label, "uncertain")

    def test_garbage_input_is_uncertain_not_exception(self):
        self.assertEqual(G.classify_pcm(None, [(0, 3)]).label, "uncertain")
        self.assertEqual(G.classify_pcm(np.zeros(10, dtype=np.int16), [(0, 3)]).label, "uncertain")
        self.assertEqual(G.classify_features([]).label, "uncertain")


class CalibratedModelTests(unittest.TestCase):
    def tearDown(self):
        G.set_model(None)

    def _samples(self, n=40):
        out = []
        for kind in ("male", "female", "child"):
            for _ in range(n):
                f0 = {"male": RNG.normal(120, 15), "female": RNG.normal(210, 18), "child": RNG.normal(290, 20)}[kind]
                out.append(({"f0_st": 12 * np.log2(f0 / 100), "df": RNG.normal(500, 20), "centroid": RNG.normal(500, 60), "rolloff85": RNG.normal(900, 80),
                             "tilt_db_khz": RNG.normal(-8, 1), "hnr_db": RNG.normal(18, 2), "f0_iqr_st": RNG.normal(2, 0.5)}, kind))
        return out

    def test_fit_temperature_ece_and_decision(self):
        data = self._samples()
        m = G.fit_model(data[::2], data_note="SYNTHETIC")
        m["temperature"] = G.fit_temperature(m, data[1::2])
        self.assertGreater(m["temperature"], 0)
        pairs = []
        for s, y in data[1::2]:
            pr, _ = G.predict_probs(m, s)
            top = max(pr, key=pr.get)
            pairs.append((pr[top], int(top == y)))
        self.assertLess(G.ece(pairs), 0.2)
        self.assertAlmostEqual(G.ece([(1.0, 1)] * 5), 0.0)
        self.assertGreater(G.ece([(0.99, 0)] * 10), 0.9)        # haddan tashqari ishonch jazolanadi

    def test_threshold_class_ood_and_cap(self):
        m = G.fit_model(self._samples(), data_note="SYNTHETIC"); m["calibrated"] = True
        G.set_model(m)
        good = {"n_voiced": 100, "f0_med": 120.0, "f0_std_st": 1, **{k: v for k, v in self._samples(1)[0][0].items()}}
        mal = dict(m["classes"]["male"]); mu = mal["mean"]
        f = dict(zip(m["features"], mu)); f.update(n_voiced=100, f0_med=120.0, f0_std_st=1.0)
        v = G.classify_features([(f, {"speech_s": 6.0}, [])])
        self.assertEqual((v.label, v.mode, v.calibrated), ("male", "calibrated_nb", True))
        self.assertLessEqual(v.confidence, 0.99)                 # hech qachon 100 %
        ch = dict(zip(m["features"], m["classes"]["child"]["mean"])); ch.update(n_voiced=100, f0_med=290.0, f0_std_st=1.0)
        vc = G.classify_features([(ch, {"speech_s": 6.0}, [])])
        self.assertEqual(vc.label, "uncertain")
        self.assertTrue(any(r.startswith("class_child") for r in vc.reasons))
        odd = dict(f); odd["df"] = 5000.0
        self.assertEqual(G.classify_features([(odd, {"speech_s": 6.0}, [])]).label, "uncertain")
        base = dict(zip(m["features"], [(a + b) / 2 for a, b in zip(m["classes"]["male"]["mean"], m["classes"]["female"]["mean"])]))
        best = None
        for i in range(0, 200):                       # male/female ehtimoli teng bo'lgan F0 nuqtasi (model chegarasi)
            f0_st = 3.0 + i * 0.05
            pr, _ = G.predict_probs(m, {**base, "f0_st": f0_st})
            d = abs(pr["male"] - pr["female"])
            if best is None or d < best[0]:
                best = (d, f0_st)
        mid = {**base, "f0_st": best[1], "n_voiced": 100, "f0_med": 160.0, "f0_std_st": 1.0}
        vm = G.classify_features([(mid, {"speech_s": 6.0}, [])])
        self.assertEqual(vm.label, "uncertain")
        self.assertIn("below_threshold", vm.reasons)

    def test_missing_features_uncertain(self):
        m = G.fit_model(self._samples(), data_note="SYNTHETIC"); G.set_model(m)
        v = G.classify_features([({"n_voiced": 100, "f0_med": 120.0, "f0_std_st": 1.0}, {"speech_s": 6.0}, [])])
        self.assertEqual(v.label, "uncertain")


class MetricsTests(unittest.TestCase):
    def test_confusion_precision_recall(self):
        import eval_gender_v610 as E
        mk = lambda l: G.Verdict(label=l)
        pairs = [("male", mk("male")), ("male", mk("male")), ("male", mk("uncertain")), ("female", mk("male")), ("female", mk("female")),
                 ("child", mk("uncertain")), ("child", mk("female"))]
        m = E.metrics(pairs)
        self.assertEqual(m["confusion"]["male"], {"male": 2, "female": 0, "uncertain": 1})
        self.assertEqual(m["male"]["precision"], round(2 / 3, 3))
        self.assertEqual(m["male"]["recall"], round(2 / 3, 3))
        self.assertEqual(m["child_forced_to_adult"], 1)
        self.assertEqual(m["coverage"], round(5 / 7, 3))
        self.assertEqual(m["abstention_rate"], round(2 / 7, 3))


if __name__ == "__main__":
    unittest.main()
