import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path

from tests import helpers
from tests.helpers import FakeTransport, wav_bytes
from tts import redact
from tts.errors import (AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError)
from tts.gate import Gate
from tts.http import HttpResponse
from tts.models import TTSRequest, VoiceRef
from tts.providers import ElevenLabsProvider, GapiProvider, GapiringProvider, VoiceLabProvider
from tts.settings import ElevenAccountCfg, GapiCfg, GapiringCfg, VoiceLabCfg
from tts.redact import Secret


def run(c):
    return asyncio.run(c)


class VoiceLabTests(unittest.TestCase):
    def mk(self, **kw):
        cfg = VoiceLabCfg(key=Secret("vlk_testkey_12345"), **kw)
        return VoiceLabProvider(cfg, Gate(2))

    def handler(self, status=201, audio=None):
        def h(method, url, headers, js, form):
            if method == "POST":
                return HttpResponse(status, json.dumps({"audio_path": "/media/tts_audios/a.wav"}).encode())
            return HttpResponse(200, audio or wav_bytes())
        return h

    def test_builtin_request_matches_docs(self):
        p, tr = self.mk(), None
        tr = FakeTransport(self.handler())
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("Salom", VoiceRef("voicelab", "gulnoza"), TTSRequest("Salom", "uz", 1.05), Path(td), "s", tr))
            self.assertTrue(out.path.exists())
            self.assertEqual(out.fmt, "wav")
        post = tr.calls[0]
        self.assertEqual(post["url"], "https://back.aisha.group/api/v1/tts/post/")
        self.assertEqual(post["headers"]["X-Api-Key"], "vlk_testkey_12345")
        self.assertEqual(post["form"], {"transcript": "Salom", "language": "uz", "speed": "1.05", "model": "Gulnoza", "mood": "Neutral"})
        self.assertEqual(tr.calls[1]["url"], "https://back.aisha.group/media/tts_audios/a.wav")

    def test_custom_voice_has_no_mood_or_model(self):
        p, tr = self.mk(), FakeTransport(self.handler())
        with tempfile.TemporaryDirectory() as td:
            run(p.synthesize("x", VoiceRef("voicelab", "12"), TTSRequest("x", "uz"), Path(td), "s", tr))
        f = tr.calls[0]["form"]
        self.assertEqual(f["voice_id"], "12")
        self.assertNotIn("mood", f)
        self.assertNotIn("model", f)

    def test_ru_sends_no_model_mood_speed(self):
        p, tr = self.mk(), FakeTransport(self.handler())
        with tempfile.TemporaryDirectory() as td:
            run(p.synthesize("x", VoiceRef("voicelab", "default"), TTSRequest("x", "ru", 1.1), Path(td), "s", tr))
        self.assertEqual(tr.calls[0]["form"], {"transcript": "x", "language": "ru"})

    def test_long_text_chunked_by_limit_and_joined(self):
        p, tr = self.mk(max_chars=100), FakeTransport(self.handler())
        text = " ".join(f"Gap raqami {i} shu yerda." for i in range(20))
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize(text, VoiceRef("voicelab", "gulnoza"), TTSRequest(text), Path(td), "s", tr))
            posts = [c for c in tr.calls if c["method"] == "POST"]
            self.assertGreater(len(posts), 1)
            self.assertTrue(all(len(c["form"]["transcript"]) <= 100 for c in posts))
            self.assertGreater(out.path.stat().st_size, 44)

    def test_status_mapping(self):
        for status, exc in [(402, QuotaExceededError), (401, AuthError), (400, InvalidRequestError),
                            (503, TransientError), (429, RateLimitError)]:
            p, tr = self.mk(), FakeTransport(lambda *a, s=status: HttpResponse(s, b"{}"))
            with tempfile.TemporaryDirectory() as td, self.assertRaises(exc):
                run(p.synthesize("x", VoiceRef("voicelab", "gulnoza"), TTSRequest("x"), Path(td), "s", tr))

    def test_voices_use_admin_gender_for_builtin(self):
        p = self.mk(builtin_gender="female", voice_male="7")
        got = {v.voice_id: v.gender for v in p.voices("uz")}
        self.assertEqual(got, {"7": "male", "gulnoza": "female"})
        self.assertEqual(self.mk().voices("uz")[0].gender, "neutral")   # hujjat jinsni aytmaydi


class ElevenLabsTests(unittest.TestCase):
    def mk(self):
        cfg = ElevenAccountCfg(index=2, key=Secret("xikey_secret_value"), label="acc", voices_male=["vm"], voices_female=["vf"])
        return ElevenLabsProvider(cfg, Gate(2), "eleven_v3")

    def test_request_shape(self):
        p = self.mk()
        tr = FakeTransport(lambda *a: HttpResponse(200, b"MP3DATA"))
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("Salom", VoiceRef("elevenlabs_2", "vm", "male"), TTSRequest("Salom", "uz"), Path(td), "s", tr))
            self.assertEqual(out.path.read_bytes(), b"MP3DATA")
        c = tr.calls[0]
        self.assertEqual(c["url"], "https://api.elevenlabs.io/v1/text-to-speech/vm")
        self.assertEqual(c["headers"]["xi-api-key"], "xikey_secret_value")
        self.assertEqual(c["json"]["model_id"], "eleven_v3")
        self.assertEqual(c["json"]["language_code"], "uz")
        self.assertEqual(p.name, "elevenlabs_2")

    def test_language_code_retry_once(self):
        p = self.mk()
        seq = [HttpResponse(422, b'{"detail":"language_code not supported for this language"}'), HttpResponse(200, b"OK")]
        tr = FakeTransport(lambda *a: seq.pop(0))
        with tempfile.TemporaryDirectory() as td:
            run(p.synthesize("x", VoiceRef("elevenlabs_2", "vm"), TTSRequest("x"), Path(td), "s", tr))
        self.assertIn("language_code", tr.calls[0]["json"])
        self.assertNotIn("language_code", tr.calls[1]["json"])

    def test_error_classification_never_rotates(self):
        cases = [(401, b'{"detail":{"status":"quota_exceeded"}}', QuotaExceededError),
                 (401, b'{"detail":{"status":"invalid_api_key"}}', AuthError),
                 (402, b"{}", QuotaExceededError), (429, b"too_many_concurrent_requests", RateLimitError),
                 (500, b"", TransientError), (400, b"bad", InvalidRequestError)]
        for st, body, exc in cases:
            p = self.mk()
            tr = FakeTransport(lambda *a, s=st, b=body: HttpResponse(s, b))
            with tempfile.TemporaryDirectory() as td, self.assertRaises(exc):
                run(p.synthesize("x", VoiceRef("elevenlabs_2", "vm"), TTSRequest("x"), Path(td), "s", tr))

    def test_quota_refresh_and_blocker(self):
        p = self.mk()
        body = json.dumps({"character_limit": 10000, "character_count": 9800, "tier": "starter",
                           "next_character_count_reset_unix": 4102444800}).encode()
        run(p.refresh(FakeTransport(lambda *a: HttpResponse(200, body)), max_age=0))
        self.assertEqual(p.remaining, 200)
        self.assertIn("yetarli emas", p.quota_blocker(100))   # 200 < 100 + zaxira 500
        self.assertEqual(p.tier, "starter")

    def test_key_never_in_error_text(self):
        redact.register("xikey_secret_value")
        r = HttpResponse(401, b'{"detail":"bad key xikey_secret_value"}')
        self.assertNotIn("xikey_secret_value", r.text())


class FakeGapiModule:
    """gapiring o'rniga soxta modul (haqiqiysini o'rnatib bo'lmadi)."""
    instances = []

    class Gapiring:
        def __init__(self, *args, **kw):
            if "normalize" in kw and FakeGapiModule.reject_normalize:
                raise TypeError("unexpected kwarg normalize")
            self.args, self.kw, self.saved = args, kw, []
            FakeGapiModule.instances.append(self)

        def save(self, path, text, **kw):
            self.saved.append((text, kw))
            Path(path).write_bytes(wav_bytes())

    reject_normalize = False


class GapiringTests(unittest.TestCase):
    def setUp(self):
        import sys, types
        m = types.ModuleType("fake_gapiring")
        import importlib.machinery
        m.__spec__ = importlib.machinery.ModuleSpec("fake_gapiring", None)
        m.Gapiring = FakeGapiModule.Gapiring
        sys.modules["fake_gapiring"] = m
        FakeGapiModule.instances.clear()
        FakeGapiModule.reject_normalize = False

    def mk(self, **kw):
        return GapiringProvider(GapiringCfg(**kw), Gate(1), module_name="fake_gapiring")

    def test_voices_and_synth(self):
        p = self.mk(role="operator", manner="calm")
        self.assertTrue(p.configured())
        self.assertEqual({v.voice_id: v.gender for v in p.voices()}, {"f1": "female", "m1": "male"})
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("Salom", VoiceRef("gapiring", "m1"), TTSRequest("Salom"), Path(td), "s", None))
            self.assertTrue(out.path.exists())
        inst = FakeGapiModule.instances[0]
        self.assertEqual(inst.args, ("edge",))
        self.assertEqual(inst.saved[0][1], {"voice": "m1", "role": "operator", "manner": "calm"})

    def test_role_manner_omitted_when_not_configured(self):
        p = self.mk()
        with tempfile.TemporaryDirectory() as td:
            run(p.synthesize("x", VoiceRef("gapiring", "f1"), TTSRequest("x"), Path(td), "s", None))
        self.assertEqual(FakeGapiModule.instances[0].saved[0][1], {"voice": "f1"})

    def test_older_version_without_normalize_kwarg(self):
        FakeGapiModule.reject_normalize = True
        p = self.mk()
        with tempfile.TemporaryDirectory() as td:
            run(p.synthesize("x", VoiceRef("gapiring", "f1"), TTSRequest("x"), Path(td), "s", None))
        self.assertNotIn("normalize", FakeGapiModule.instances[-1].kw)

    def test_not_installed_means_not_configured(self):
        self.assertFalse(GapiringProvider(GapiringCfg(), Gate(1), module_name="definitely_missing_mod").configured())

    def test_uzbek_only(self):
        self.assertEqual(self.mk().voices("ru"), [])
        self.assertFalse(self.mk().supports("ru"))



from tts.providers.gapi import seconds_to_tashkent_midnight


class GapiCloudTests(unittest.TestCase):
    def mk(self, **kw):
        p = GapiProvider(GapiCfg(token=Secret("gapi_token_ABC123"), **kw), Gate(2))
        p._poll_interval = 0
        return p

    def audio(self, body=b"MP3DATA", ct="audio/mpeg"):
        return HttpResponse(200, body, {"Content-Type": ct, "X-Job-Id": "j1"})

    def test_request_matches_docs(self):
        p, tr = self.mk(), None
        tr = FakeTransport(lambda *a: self.audio())
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("Salom 10 ta", VoiceRef("gapi", "doston", "male"), TTSRequest("x", "uz", 1.1), Path(td), "s", tr))
            self.assertEqual(out.path.read_bytes(), b"MP3DATA")
            self.assertEqual(out.fmt, "mp3")
        c = tr.calls[0]
        self.assertEqual(c["url"], "https://console.gapi.uz/v1/tts")
        self.assertEqual(c["headers"]["Authorization"], "Bearer gapi_token_ABC123")
        self.assertEqual(c["json"], {"text": "Salom 10 ta", "voice": "doston", "role": "operator", "style": "neutral", "format": "mp3"})

    def test_dialect_and_hesitations_sent_only_when_configured(self):
        p = self.mk(dialect="false", hesitations="true", role="assistant", style="warm", format="wav")
        tr = FakeTransport(lambda *a: self.audio(b"WAV", "audio/wav"))
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("x", VoiceRef("gapi", "zebo"), TTSRequest("x"), Path(td), "s", tr))
            self.assertEqual(out.path.suffix, ".wav")
        j = tr.calls[0]["json"]
        self.assertIs(j["dialect"], False)
        self.assertIs(j["hesitations"], True)
        self.assertEqual((j["role"], j["style"]), ("assistant", "warm"))

    def test_voices_from_docs_and_agent_voices_optional(self):
        got = {v.voice_id: v.gender for v in self.mk().voices()}
        self.assertEqual(got, {"zebo": "female", "doston": "male", "malika": "female", "jahongir": "male"})
        self.assertIn("charos", {v.voice_id for v in self.mk(agent_voices=True).voices()})
        self.assertEqual(self.mk().voices("ru"), [])

    def test_202_then_poll_result(self):
        p = self.mk()
        seq = [HttpResponse(202, json.dumps({"id": "abc", "result_url": "https://console.gapi.uz/v1/tts/abc"}).encode()),
               HttpResponse(200, json.dumps({"state": "running"}).encode(), {"Content-Type": "application/json"}),
               self.audio(b"FINAL")]
        tr = FakeTransport(lambda *a: seq.pop(0))
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize("x", VoiceRef("gapi", "zebo"), TTSRequest("x"), Path(td), "s", tr))
            self.assertEqual(out.path.read_bytes(), b"FINAL")
        self.assertEqual(tr.calls[1]["url"], "https://console.gapi.uz/v1/tts/abc")
        self.assertEqual(tr.calls[1]["method"], "GET")

    def test_error_mapping(self):
        cases = [(429, b'{"error":"insufficient_balance"}', QuotaExceededError),
                 (429, b'{"error":"rate_limited"}', RateLimitError),
                 (429, b'{"error":"too_many_active_jobs"}', RateLimitError),
                 (401, b'{"error":"invalid_token"}', AuthError), (403, b'{"error":"tts_not_available"}', AuthError),
                 (400, b'{"error":"tts_text_empty"}', InvalidRequestError),
                 (400, b'{"error":"tts_voice_unknown"}', InvalidRequestError),
                 (503, b'{"error":"tts_voice_unavailable"}', TransientError),
                 (503, b'{"error":"no_runner_for_tts"}', TransientError), (500, b'{"error":"internal"}', TransientError)]
        for st, body, exc in cases:
            p, tr = self.mk(), FakeTransport(lambda *a, s=st, b=body: HttpResponse(s, b))
            with tempfile.TemporaryDirectory() as td, self.assertRaises(exc, msg=f"{st} {body}"):
                run(p.synthesize("x", VoiceRef("gapi", "zebo"), TTSRequest("x"), Path(td), "s", tr))

    def test_insufficient_balance_waits_until_tashkent_midnight(self):
        p, tr = self.mk(), FakeTransport(lambda *a: HttpResponse(429, b'{"error":"insufficient_balance"}'))
        with tempfile.TemporaryDirectory() as td:
            try:
                run(p.synthesize("x", VoiceRef("gapi", "zebo"), TTSRequest("x"), Path(td), "s", tr))
            except QuotaExceededError as e:
                self.assertGreaterEqual(e.retry_after, 300)
                self.assertLessEqual(e.retry_after, 86400)
        import datetime as dt
        now = dt.datetime(2026, 12, 6, 18, 0, tzinfo=dt.timezone.utc)      # Toshkentda 23:00
        self.assertAlmostEqual(seconds_to_tashkent_midnight(now), 3600 + 5, delta=2)

    def test_balance_refresh_and_blocker(self):
        p = self.mk()
        body = json.dumps({"unit": "g", "balance_g": 10.0, "available_g": 6.4}).encode()
        run(p.refresh(FakeTransport(lambda *a: HttpResponse(200, body)), max_age=0))
        self.assertEqual(p.available_g, 6.4)
        self.assertEqual(p.quota_blocker(1000), "")            # 3.2 g kerak
        self.assertIn("yetarli emas", p.quota_blocker(3000))   # 9.6 g kerak

    def test_long_text_split_to_4000_and_joined_as_wav(self):
        p = self.mk()
        tr = FakeTransport(lambda *a: self.audio(wav_bytes(100), "audio/wav"))
        text = " ".join(f"Bu {i}-gap shu yerda ketmoqda." for i in range(250))
        with tempfile.TemporaryDirectory() as td:
            out = run(p.synthesize(text, VoiceRef("gapi", "zebo"), TTSRequest(text), Path(td), "s", tr))
            self.assertEqual(out.fmt, "wav")
        self.assertGreater(len(tr.calls), 1)
        self.assertTrue(all(len(c["json"]["text"]) <= 4000 and c["json"]["format"] == "wav" for c in tr.calls))

    def test_check_uses_voices_endpoint_and_reads_balance(self):
        def h(m, url, hd, js, form):
            if url.endswith("/v1/tts/voices"):
                return HttpResponse(200, b'{"voices": []}')
            return HttpResponse(200, b'{"available_g": 12.5}')
        p = self.mk()
        r = run(p.check(FakeTransport(h)))
        self.assertTrue(r["ok"])
        self.assertIn("12.5", r["detail"])
        self.assertFalse(run(self.mk().check(FakeTransport(lambda *a: HttpResponse(401, b'{"error":"invalid_token"}'))))["ok"])

    def test_token_never_in_repr(self):
        self.assertNotIn("gapi_token_ABC123", repr(self.mk().cfg))


if __name__ == "__main__":
    unittest.main()
