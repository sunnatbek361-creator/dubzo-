"""v6.7: ovoz izi (MFCC, neyron EMAS), qulflash, ajratish, tarix jadvallari. Sintetik signal va (bo'lsa) haqiqiy audio TAJRIBASI (aniqlik talab qilinmaydi)."""
import array
import glob
import math
import os
import random
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["BOT_TOKEN"] = "1:x"
try:
    import numpy as np  # noqa: F401
    HAVE_NP = True
except Exception:  # noqa: BLE001
    HAVE_NP = False
import db  # noqa: E402
import characters as ch  # noqa: E402
import speaker_embed as se  # noqa: E402
from characters import Profile as P  # noqa: E402


def voice(f0, formants, secs=3.0, sr=8000, seed=0):
    """Sintetik unli: f0 impuls qatori + formant rezonatorlari (har xil 'tembr')."""
    import numpy as np
    rnd = np.random.RandomState(seed)
    n = int(secs * sr)
    src = np.zeros(n)
    src[:: int(sr / f0)] = 1.0
    y = src
    from scipy.signal import lfilter
    for fc, bw in formants:
        r = math.exp(-math.pi * bw / sr)
        th = 2 * math.pi * fc / sr
        y = lfilter([1 - r], [1, -2 * r * math.cos(th), r * r], y)
    y = y + rnd.randn(n) * 0.002 * np.abs(y).max()
    y = y / np.abs(y).max() * 12000
    return array.array("h", y.astype(np.int16).tolist())


@unittest.skipUnless(HAVE_NP, "numpy yo'q")
class EmbedTests(unittest.TestCase):
    def test_same_timbre_closer_than_different(self):
        A1 = se.embed(voice(120, [(500, 80), (1500, 100), (2500, 120)], seed=1), 0, 3)
        A2 = se.embed(voice(125, [(500, 80), (1500, 100), (2500, 120)], seed=2), 0, 3)
        B = se.embed(voice(210, [(800, 90), (2000, 110), (3100, 130)], seed=3), 0, 3)
        self.assertEqual(len(A1), se.DIM)
        self.assertLess(se.distance(A1, A2), se.distance(A1, B))

    def test_short_or_silent_returns_none(self):
        self.assertIsNone(se.embed(voice(120, [(500, 80)], secs=0.2), 0, 0.2))
        self.assertIsNone(se.embed(array.array("h", [0] * 16000), 0, 2))
        self.assertIsNone(se.distance(None, [0] * se.DIM))

    def test_json_roundtrip(self):
        v = se.embed(voice(120, [(500, 80), (1500, 100)]), 0, 3)
        self.assertLess(se.distance(v, se.from_json(se.to_json(v))), 0.01)
        self.assertIsNone(se.from_json("[1,2]"))


@unittest.skipUnless(HAVE_NP, "numpy yo'q")
class CharacterTests(unittest.TestCase):
    def setUp(self):
        __import__("db").set_setting("char_match_policy", "strict")   # v6.11: bu testlar v6.6-v6.10 ovoz-asosli moslikni tekshiradi (endi aniq sozlama)
        db.init() if hasattr(db, "init") else None
        self.sid = random.randint(1000, 10 ** 6)

    def vec(self, f0, fm, seed):
        return se.embed(voice(f0, fm, seed=seed), 0, 3)

    def test_embedding_veto_splits_similar_f0_different_timbre(self):
        fa = [(500, 80), (1500, 100), (2500, 120)]
        fb = [(900, 90), (2300, 110), (3300, 130)]
        r1 = ch.resolve(self.sid, {"S1": P("male", .9, 120, 520, 30, self.vec(120, fa, 1))}, 1)
        # F0/df bir xil, lekin tembr farq qiladi -> boshqa personaj (profil o'zi birlashtirgan bo'lardi)
        r2 = ch.resolve(self.sid, {"X": P("male", .9, 121, 521, 30, self.vec(121, fb, 2))}, 2)
        r3 = ch.resolve(self.sid, {"Y": P("male", .9, 122, 520, 30, self.vec(122, fa, 3))}, 3)
        self.assertNotEqual(r1["S1"], r2["X"])
        self.assertEqual(r1["S1"], r3["Y"])
        apps = ch.history(r1["S1"])["appearances"]
        self.assertEqual([a["episode"] for a in apps], [1, 3])
        self.assertTrue(all(a["emb_dist"] is None or a["emb_dist"] >= 0 for a in apps))

    def test_without_embedding_old_behaviour(self):
        r1 = ch.resolve(self.sid, {"S1": P("male", .9, 120, 520, 30)}, 1)
        r2 = ch.resolve(self.sid, {"Z": P("male", .9, 122, 522, 30)}, 2)
        self.assertEqual(r1["S1"], r2["Z"])

    def test_lock_split_history_merge(self):
        cid = ch.resolve(self.sid, {"S1": P("female", .9, 210, 590, 20)}, 1)["S1"]
        before = ch.get(cid)["f0"]
        self.assertTrue(ch.lock(cid))
        ch.resolve(self.sid, {"S1": P("female", .9, 225, 590, 50)}, 2)          # 225/210 = 7% -> mos; qulflangani o'zgarmaydi
        self.assertEqual(ch.get(cid)["f0"], before)
        self.assertEqual(ch.get(cid)["admin_locked"], 1)
        ch.lock(cid, False)
        msg = ch.split(cid)
        self.assertIn("ajratildi", msg)
        nid = int(msg.split("c")[2].split(" ")[0])
        self.assertEqual(ch.get(nid)["needs_review"], 1)
        ch.sync_voice(cid, "gapi:zebo", "female", .9, False)
        ch.sync_voice(cid, "voicelab:ali", "female", .9, True)
        h = ch.history(cid)
        self.assertEqual([(v["voice_provider"], v["voice_id"], v["changed_by"]) for v in h["voices"]],
                         [("gapi", "zebo", "auto"), ("voicelab", "ali", "admin")])
        n_app = len(h["appearances"])
        self.assertIn("birlashtirildi", ch.merge(cid, nid))
        self.assertEqual(len(ch.history(nid)["appearances"]), n_app)             # tarix dst ga ko'chdi

    def test_low_confidence_or_neutral_requires_admin_even_in_first_episode(self):
        r = ch.resolve(self.sid, {"A": P("neutral", .8, 250, 600, 30), "B": P("male", .3, 120, 520, 30), "C": P("male", .9, 90, 505, 30)}, 1)
        self.assertEqual(ch.get(r["A"])["needs_review"], 1)
        self.assertEqual(ch.get(r["B"])["needs_review"], 1)
        self.assertEqual(ch.get(r["C"])["needs_review"], 0)             # ishonchli erkak ovozi — tasdiqsiz

    def test_short_speech_is_uncertain(self):
        cid = ch.resolve(self.sid, {"S1": P("male", .2, 110, 500, 1.0)}, 1)["S1"]
        self.assertEqual(ch.get(cid)["speaker_uncertain"], 1)
        self.assertEqual(ch.get(cid)["needs_review"], 1)


REAL = sorted(glob.glob("/mnt/user-data/uploads/*.mp4"))


@unittest.skipUnless(HAVE_NP and REAL and shutil.which("ffmpeg"), "haqiqiy audio yo'q (BLOCKED)")
class RealAudioExperiment(unittest.TestCase):
    """TAJRIBA, aniqlik o'lchovi EMAS: haqiqiy ovozda embedding hisoblanadi va siljitilgan (boshqa 'odam') ovoz
    bir xil oynaning o'z nusxasidan uzoqroq chiqadi. Speaker aniqligi (ground truth yo'q) TALAB QILINMAYDI."""

    def pcm(self, path, af=None):
        cmd = ["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "8000"] + (["-af", af] if af else []) + ["-f", "s16le", "-"]
        r = subprocess.run(cmd, capture_output=True, timeout=60)
        a = array.array("h")
        a.frombytes(r.stdout[: len(r.stdout) // 2 * 2])
        return a

    def test_shifted_voice_farther_than_copy(self):
        same, shifted = [], []
        for f in REAL[:3]:
            p, c, sh = self.pcm(f), self.pcm(f, "volume=0.7,highpass=f=100"), self.pcm(f, "asetrate=8000*0.82,aresample=8000")
            for t in range(0, min(len(p) // 8000 - 3, 36), 6):
                a, b, d = se.embed(p, t, t + 3), se.embed(c, t, t + 3), se.embed(sh, t, t + 3)
                if a is not None and b is not None and d is not None:
                    same.append(se.distance(a, b))
                    shifted.append(se.distance(a, d))
        self.assertGreaterEqual(len(same), 5)
        self.assertLess(sorted(same)[len(same) // 2], sorted(shifted)[len(shifted) // 2])


if __name__ == "__main__":
    unittest.main()
