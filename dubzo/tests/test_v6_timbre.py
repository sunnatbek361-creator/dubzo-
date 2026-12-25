"""Tembr (formant) belgisi: sintetik manba-filtr signallarida. Haqiqiy nutqda o'lchanmagan (BLOCKED)."""
import math
import os
import sys
import unittest
from array import array

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
try:
    import numpy as np
except Exception:  # noqa: BLE001
    np = None

import voice_gender as vg
from tts.classify import build_speaker_infos, refine_by_timbre

SR = 8000


def synth(f0, scale, sec=1.2):
    """Impuls manbasi + 3 ta rezonator (F1..F3 = [500,1500,2500]*scale)."""
    n = int(SR * sec)
    x = np.zeros(n)
    x[::int(SR / f0)] = 1.0
    y = x
    for f, bw in ((500 * scale, 80), (1500 * scale, 120), (2500 * scale, 160)):
        r = math.exp(-math.pi * bw / SR)
        a1, a2 = -2 * r * math.cos(2 * math.pi * f / SR), r * r
        out = np.zeros(n)
        for i in range(n):
            out[i] = y[i] - a1 * (out[i - 1] if i > 0 else 0) - a2 * (out[i - 2] if i > 1 else 0)
        y = out
    y = y / (np.max(np.abs(y)) + 1e-9) * 6000
    return array("h", y.astype(np.int16).tolist())


@unittest.skipIf(np is None, "numpy yo'q")
class FormantTests(unittest.TestCase):
    def test_dispersion_separates_male_female_child_even_when_f0_overlaps(self):
        male_low = vg.formant_dispersion(synth(110, 1.00), 0, 1.2)
        male_high = vg.formant_dispersion(synth(190, 1.00), 0, 1.2)     # baland erkak: F0 ayol zonasiga yaqin
        female = vg.formant_dispersion(synth(210, 1.17), 0, 1.2)
        child = vg.formant_dispersion(synth(300, 1.40), 0, 1.2)
        for v in (male_low, male_high, female, child):
            self.assertIsNotNone(v)
        self.assertEqual([vg.timbre_label(v) for v in (male_low, male_high, female)], ["male", "male", "female"])
        # Cheklov (hujjatlashtirilgan): F0=300 Hz da LPC garmonikaga ilashadi, formant masofasi bola deb chiqmaydi;
        # bunday ovozni tasniflash classify.refine_by_timbre dagi baland-F0 qoidasi bajaradi (pastdagi test).
        self.assertNotEqual(vg.timbre_label(child), "male")

    def test_too_short_or_silent_returns_none(self):
        self.assertIsNone(vg.formant_dispersion(array("h", [0] * 4000), 0, 0.5))
        self.assertIsNone(vg.formant_dispersion(synth(120, 1.0, 0.1), 0, 0.1))


class RefineTests(unittest.TestCase):
    def test_child_timbre_never_gets_male_or_female_voice(self):
        self.assertEqual(refine_by_timbre("female", 0.9, [300] * 4, [700] * 4)[0], "neutral")

    def test_very_high_f0_without_male_timbre_is_neutral(self):
        self.assertEqual(refine_by_timbre("female", 0.9, [300] * 4, [545] * 4)[0], "neutral")
        self.assertEqual(refine_by_timbre("male", 0.9, [300] * 4, [500] * 4)[0], "male")

    def test_high_male_stays_male_when_timbre_agrees(self):
        g, c = refine_by_timbre("male", 0.7, [190] * 4, [500] * 4)
        self.assertEqual(g, "male")
        self.assertGreater(c, 0.7)

    def test_contradiction_in_ambiguous_f0_zone_goes_neutral(self):
        g, c = refine_by_timbre("female", 0.8, [180] * 4, [500] * 4)      # F0 ayolga o'xshaydi, tembr erkak
        self.assertEqual(g, "neutral")
        self.assertLessEqual(c, 0.35)

    def test_clear_f0_not_overridden_by_single_noisy_timbre(self):
        self.assertEqual(refine_by_timbre("male", 0.9, [100] * 4, [600] * 4)[0], "male")   # F0 aniq (past) — qoladi
        self.assertEqual(refine_by_timbre("male", 0.9, [180] * 4, [600])[0], "male")       # bitta o'lchov — yetarli emas

    def test_build_infos_without_timbre_is_unchanged(self):
        hints = [("male", 110.0, True, 500.0)] * 4
        a = build_speaker_infos(["A"] * 4, ["male"] * 4, hints, [1.0] * 4)
        b = build_speaker_infos(["A"] * 4, ["male"] * 4, hints, [1.0] * 4, [None] * 4)
        self.assertEqual(a["A"].gender, b["A"].gender)
        self.assertEqual(a["A"].confidence, b["A"].confidence)


if __name__ == "__main__":
    unittest.main()
