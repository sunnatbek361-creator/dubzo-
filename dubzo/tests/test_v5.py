"""Gemini audio jins tekshiruvi, fon balandligi filtri, 10 akkaunt, multipart yuborish."""
import asyncio
import json
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import helpers
from tests.helpers import FakeTransport
from tts.http import HttpResponse
from tts.redact import Secret
from tts.settings import Env, load_elevenlabs_accounts, load_gapi_accounts, load_voicelab_accounts

import geminitr
import pipeline
from voice_gender import apply_audio_gender


def gemini_reply(obj):
    return HttpResponse(200, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]},
                                                         "finishReason": "STOP"}]}).encode())


class AudioGenderFusionTests(unittest.TestCase):
    T = 162.0

    def test_gemini_fixes_ambiguous_acoustics(self):
        g, ch = apply_audio_gender(["male"] * 3, ["A"] * 3, {"A": 170.0}, {"A": ("female", 0.85)}, self.T)
        self.assertEqual(g, ["female"] * 3)
        self.assertEqual(ch, ["A"])

    def test_clear_acoustics_win_over_gemini(self):
        g, ch = apply_audio_gender(["male"] * 2, ["A"] * 2, {"A": 110.0}, {"A": ("female", 0.8)}, self.T)
        self.assertEqual(g, ["male"] * 2)
        self.assertEqual(ch, [])

    def test_very_confident_gemini_overrides_near_threshold(self):
        g, _ = apply_audio_gender(["male"], ["A"], {"A": 135.0}, {"A": ("female", 0.95)}, self.T)   # margin 16.7% -> acoustic "clear"? no (<18%)
        self.assertEqual(g, ["female"])

    def test_low_confidence_or_unknown_ignored(self):
        g, ch = apply_audio_gender(["male"], ["A"], {"A": 165.0}, {"A": ("female", 0.4)}, self.T)
        self.assertEqual((g, ch), (["male"], []))
        g, ch = apply_audio_gender(["male"], ["A"], {}, {"B": ("female", 0.9)}, self.T)
        self.assertEqual((g, ch), (["male"], []))

    def test_no_acoustics_uses_gemini(self):
        g, _ = apply_audio_gender(["male", "male"], ["A", "B"], {}, {"A": ("female", 0.7)}, self.T)
        self.assertEqual(g, ["female", "male"])        # faqat A o'zgaradi


class GeminiVoiceCallTests(unittest.TestCase):
    def test_request_has_audio_parts_and_parses(self):
        tr = FakeTransport(lambda *a: gemini_reply({"M1": {"g": "male", "c": 0.9}, "F1": {"g": "female", "c": 0.8},
                                                    "X": {"g": "unknown", "c": 0.9}}))
        cl = geminitr.GeminiClient(Secret("k"), ["m1"], tr)
        out = asyncio.run(geminitr.classify_voices(cl, {"M1": [b"RIFFxxxx"], "F1": [b"RIFFyyyy", b"RIFFzzzz"], "X": [b"RIFF1"]}))
        self.assertEqual(out, {"M1": ("male", 0.9), "F1": ("female", 0.8)})     # unknown tashlab yuboriladi
        parts = tr.calls[0]["json"]["contents"][0]["parts"]
        self.assertEqual(sum(1 for p in parts if "inline_data" in p), 4)
        self.assertEqual(parts[2]["inline_data"]["mime_type"], "audio/wav")
        self.assertEqual(tr.calls[0]["headers"]["x-goog-api-key"], "k")

    def test_garbage_reply_is_empty(self):
        self.assertEqual(geminitr.parse_voice_verdicts("nope", ["A"]), {})
        self.assertEqual(geminitr.parse_voice_verdicts({"A": {"g": "male", "c": "x"}}, ["A"]), {})
        self.assertEqual(geminitr.parse_voice_verdicts({"A": {"g": "male", "c": 7}}, ["A"]), {})

    def test_no_key_means_no_call(self):
        self.assertEqual(geminitr.voice_gender_run({"A": [b"x"]}, env_get=lambda k: "", secret_get=lambda n: ""), {})


def _rms(path, ss, t):
    o = subprocess.run(["ffmpeg", "-v", "info", "-ss", str(ss), "-t", str(t), "-i", path, "-af", "astats=metadata=0",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(re.findall(r"RMS level dB: (-?[\d.]+)", o)[-1])


class BackgroundLevelTests(unittest.TestCase):
    def test_background_stays_audible_and_follows_level(self):
        d = Path(tempfile.mkdtemp())
        sh = lambda *a: subprocess.run(["ffmpeg", "-y", "-v", "error", *a], check=True)
        sh("-f", "lavfi", "-i", "sine=f=220:d=6,volume=0.3", "-ac", "1", str(d / "orig.wav"))      # mono manba (eng qiyin hol)
        sh("-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo:d=3", "-f", "lavfi", "-i", "sine=f=1000:d=3,volume=0.5",
           "-filter_complex", "[0][1]concat=n=2:v=0:a=1[a]", "-map", "[a]", str(d / "dub.wav"))
        base = _rms(str(d / "orig.wav"), 0.2, 2.5)
        res = {}
        for lvl in (0.3, 0.6, 1.0):
            fc = pipeline.build_vocal_remove_filter(dub_in=1, orig_in=0, has_stereo_side=False, bg_level=lvl)
            sh("-i", str(d / "orig.wav"), "-i", str(d / "dub.wav"), "-filter_complex", fc, "-map", "[a]", str(d / f"o{lvl}.wav"))
            res[lvl] = _rms(str(d / f"o{lvl}.wav"), 0.2, 2.5) - base       # dublyaj jim: fon asl'ga nisbatan necha dB
        self.assertGreater(res[0.6], -8.5)          # (mono->stereo -3 dB ham shu yerda); eski mono yo'l ~ -12 dB edi
        self.assertLess(res[0.6], -3.0)
        self.assertGreater(res[1.0], res[0.6] + 2)
        self.assertGreater(res[0.6], res[0.3] + 3)


class AccountsAndTransportTests(unittest.TestCase):
    def test_ten_accounts_each(self):
        e = {}
        for i in range(1, 14):
            e[f"ELEVENLABS_API_KEY_{i}"] = f"sk_{i:02d}_aaaaaaaaaa"
            e[f"VOICELAB_API_KEY_{i}"] = f"vl_{i:02d}_aaaaaaaaaa"
            e[f"GAPI_API_TOKEN_{i}"] = f"gp_{i:02d}_aaaaaaaaaa"
        env = Env(env=e)
        self.assertEqual(len(load_elevenlabs_accounts(env)), 13)      # 10 dan ko'p kalit ham ishlaydi (sun'iy limit yo'q)
        self.assertEqual(len(load_voicelab_accounts(env)), 13)
        self.assertEqual(len(load_gapi_accounts(env)), 13)

    def test_keystore_accepts_10(self):
        from tts import keystore
        self.assertIn("VOICELAB_API_KEY_10", keystore.ALLOWED)
        self.assertIn("VOICELAB_API_KEY_11", keystore.ALLOWED)         # 10 dan keyingisi ham qabul qilinadi
        self.assertIn("GAPI_API_TOKEN_40", keystore.ALLOWED)
        self.assertGreaterEqual(keystore.MAX_ACC, 50)

    def test_form_is_multipart(self):
        try:
            import aiohttp
            fd = aiohttp.FormData(default_to_multipart=True)
        except (ImportError, TypeError):
            self.skipTest("haqiqiy aiohttp (default_to_multipart bilan) yo'q")
        fd.add_field("transcript", "Salom")
        self.assertTrue(fd.is_multipart)


if __name__ == "__main__":
    unittest.main()
