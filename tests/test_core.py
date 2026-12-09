import io
import logging
import time
import unittest
import wave

from tests import helpers  # noqa: F401
from tts import redact
from tts.cache import AudioCache, make_key
from tts.health import CircuitBreaker
from tts.providers.base import split_text
from tts.providers.voicelab import concat_wavs
from tts.settings import Env, load_elevenlabs_accounts


class RedactTests(unittest.TestCase):
    def setUp(self):
        redact._reset_for_tests()

    def test_secret_repr_hides_value(self):
        s = redact.Secret("sk_abcdefghijklmnop1234")
        self.assertNotIn("abcdef", repr(s))
        self.assertNotIn("abcdef", str(s))
        self.assertEqual(s.reveal(), "sk_abcdefghijklmnop1234")

    def test_scrub_known_and_patterns(self):
        redact.register("MYSECRETKEY123")
        out = redact.scrub("failed key=MYSECRETKEY123 and xi-api-key: zzzzzz999 Authorization: Bearer abc.def")
        self.assertNotIn("MYSECRETKEY123", out)
        self.assertNotIn("zzzzzz999", out)
        self.assertNotIn("abc.def", out)

    def test_log_records_are_scrubbed(self):
        redact.install_log_redaction()
        redact.register("LOGSECRET_9999")
        stream = io.StringIO()
        h = logging.StreamHandler(stream)
        lg = logging.getLogger("tts.test_redact")
        lg.addHandler(h)
        lg.setLevel(logging.INFO)
        lg.info("request with %s failed", "LOGSECRET_9999")
        lg.removeHandler(h)
        self.assertNotIn("LOGSECRET_9999", stream.getvalue())
        self.assertIn("***", stream.getvalue())


class SplitTests(unittest.TestCase):
    def test_short_text_untouched(self):
        self.assertEqual(split_text("Salom.", 100), ["Salom."])

    def test_split_on_sentences_and_limit(self):
        text = " ".join(f"Bu {i}-gap, ancha uzun emas." for i in range(60))
        chunks = split_text(text, 200)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(c) <= 200 for c in chunks))
        self.assertEqual(" ".join(chunks).split(), text.split())

    def test_very_long_sentence_split_on_words(self):
        text = "so'z " * 500
        chunks = split_text(text, 100)
        self.assertTrue(all(len(c) <= 100 for c in chunks))

    def test_concat_wavs(self):
        out = concat_wavs([helpers.wav_bytes(100), helpers.wav_bytes(200)])
        with wave.open(io.BytesIO(out)) as w:
            self.assertEqual(w.getnframes(), 300)


class BreakerTests(unittest.TestCase):
    def test_opens_after_threshold_then_half_open(self):
        t = [1000.0]
        b = CircuitBreaker("x", threshold=3, base_cooldown=30, clock=lambda: t[0])
        for _ in range(2):
            b.failure("e")
            self.assertTrue(b.allow()); b.release()
        b.failure("e")
        self.assertFalse(b.allow())
        t[0] += 31
        self.assertTrue(b.allow())          # half-open: bitta sinov
        self.assertFalse(b.allow())         # ikkinchisi kutadi
        b.success()
        self.assertTrue(b.allow())

    def test_cooldown_grows_and_exhaust(self):
        t = [0.0]
        b = CircuitBreaker("x", threshold=1, base_cooldown=10, clock=lambda: t[0])
        b.failure("1")
        self.assertEqual(b.snapshot()["retry_in"], 10)
        t[0] += 11
        self.assertTrue(b.allow())
        b.failure("2")
        self.assertEqual(b.snapshot()["retry_in"], 20)
        b.reset()
        b.exhaust(100)
        self.assertEqual(b.snapshot()["state"], "exhausted")


class CacheTests(unittest.TestCase):
    def setUp(self):
        import tempfile, pathlib
        self.td = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.td.name)
        self.src = self.root / "src.mp3"
        self.src.write_bytes(b"x" * 1000)

    def tearDown(self):
        self.td.cleanup()

    def test_put_get_and_key_stability(self):
        c = AudioCache(self.root / "c", ttl_days=1, max_mb=1)
        k = make_key(a=1, b="x")
        self.assertEqual(k, make_key(b="x", a=1))
        self.assertIsNone(c.get(k))
        c.put(k, self.src, "mp3")
        self.assertIsNotNone(c.get(k))

    def test_ttl_expiry(self):
        t = [time.time()]
        c = AudioCache(self.root / "c", ttl_days=1, max_mb=1, clock=lambda: t[0])
        c.put("k", self.src, "mp3")
        t[0] += 2 * 86400
        self.assertIsNone(c.get("k"))

    def test_size_cap_prunes_oldest(self):
        import os
        c = AudioCache(self.root / "c", ttl_days=30, max_mb=0.0025)   # ~2.6 KB
        for i in range(5):
            c.put(f"k{i}", self.src, "mp3")
            t0 = time.time() - 1000 + i
            os.utime(c.root / f"k{i}.mp3", (t0, t0))
        c.prune()
        left = sorted(p.name for p in c.root.glob("*.mp3"))
        self.assertLessEqual(len(left), 2)
        self.assertIn("k4.mp3", left)

    def test_stale_tmp_cleaned(self):
        import os
        c = AudioCache(self.root / "c")
        tmp = c.root / ".abc.tmp"
        tmp.write_bytes(b"1")
        os.utime(tmp, (1, 1))
        c.prune()
        self.assertFalse(tmp.exists())


class SettingsTests(unittest.TestCase):
    def test_five_accounts_loaded_from_env_only(self):
        env = {f"ELEVENLABS_API_KEY_{i}": f"key{i}key{i}" for i in range(1, 6)}
        env["ELEVENLABS_ACCOUNT_2_VOICES_MALE"] = "v1, v2"
        accs = load_elevenlabs_accounts(Env(env=env))
        self.assertEqual([a.index for a in accs], [1, 2, 3, 4, 5])
        self.assertEqual(accs[1].voices_male, ["v1", "v2"])
        self.assertNotIn("key1key1", repr(accs[0]))

    def test_duplicate_key_not_registered_twice(self):
        env = {"ELEVENLABS_API_KEY_1": "samekeysame", "ELEVENLABS_API_KEY_2": "samekeysame"}
        self.assertEqual(len(load_elevenlabs_accounts(Env(env=env))), 1)

    def test_legacy_single_key_only_without_numbered(self):
        env = {"ELEVENLABS_API_KEY": "legacykey123", "EL_VOICES_MALE": "a,b"}
        accs = load_elevenlabs_accounts(Env(env=env))
        self.assertEqual(accs[0].index, 0)
        self.assertEqual(accs[0].voices_male, ["a", "b"])
        env["ELEVENLABS_API_KEY_1"] = "numberedkey1"
        self.assertEqual([a.index for a in load_elevenlabs_accounts(Env(env=env))], [1])

    def test_admin_override_beats_env_but_secrets_are_env_only(self):
        e = Env(env={"TTS_MODE": "auto", "VOICELAB_API_KEY": "abcdef123"}, override=lambda k: {"tts_mode": "manual", "voicelab_api_key": "HACK"}.get(k))
        self.assertEqual(e.get("tts_mode"), "manual")
        self.assertEqual(e.secret("VOICELAB_API_KEY").reveal(), "abcdef123")


if __name__ == "__main__":
    unittest.main()
