import json
import os
import sys
import tempfile
import types
import unittest
import asyncio
from pathlib import Path

from tests import helpers
from tests.helpers import FakeProvider, FakeTransport
import db
import tts
from tts import admin_logic as al
from tts.classify import build_speaker_infos
from tts.errors import TransientError
from tts.health import DbUsage
from tts.manager import TTSManager
from tts.models import SpeakerInfo, VoiceRef
from tts.settings import Env
from tts.voices import DbBindings


class ClassifyTests(unittest.TestCase):
    def hint(self, hz, conf=True):
        return (("male" if hz < 162 else "female"), hz, conf, 0.1)

    def test_consistent_strong_speaker_high_confidence(self):
        hints = [self.hint(100)] * 6 + [self.hint(220)] * 6
        sp = ["M"] * 6 + ["F"] * 6
        g = ["male"] * 6 + ["female"] * 6
        infos = build_speaker_infos(sp, g, hints, [1.0] * 12)
        self.assertGreaterEqual(infos["M"].confidence, 0.9)
        self.assertGreaterEqual(infos["F"].confidence, 0.9)
        self.assertEqual(infos["M"].seconds, 6.0)

    def test_no_acoustic_evidence_is_low_confidence(self):
        hints = [(None, None, False, 0.0)] * 3
        infos = build_speaker_infos(["A"] * 3, ["female"] * 3, hints, [1.0] * 3)
        self.assertLess(infos["A"].confidence, 0.6)

    def test_borderline_pitch_lowers_confidence(self):
        hints = [self.hint(160), self.hint(166), self.hint(158)]
        infos = build_speaker_infos(["A"] * 3, ["male"] * 3, hints, [1.0] * 3)
        self.assertLess(infos["A"].confidence, 0.6)

    def test_conflicting_evidence_lowers_confidence(self):
        hints = [self.hint(100)] * 3 + [self.hint(230)] * 3
        infos = build_speaker_infos(["A"] * 6, ["male"] * 6, hints, [1.0] * 6)
        self.assertLess(infos["A"].confidence, 0.6)


class DbTests(unittest.TestCase):
    def test_bindings_roundtrip_and_upsert(self):
        b = DbBindings(db)
        from tts.voices import Binding
        b.set(Binding("t:1", "M1", "gapi:m1", "male", 0.8, "auto"))
        b.set(Binding("t:1", "M1", "voicelab:5", "male", 1.0, "admin"))
        got = b.get("t:1", "M1")
        self.assertEqual((got.voice_ref, got.source), ("voicelab:5", "admin"))
        self.assertEqual(len(b.list("t:1")), 1)
        b.delete("t:1", "M1")
        self.assertIsNone(b.get("t:1", "M1"))

    def test_usage_accumulates(self):
        u = DbUsage(db)
        before = u.chars_today("zz")
        u.add("zz", 1, 0, 40)
        u.add("zz", 0, 1, 0)
        self.assertEqual(u.chars_today("zz"), before + 40)
        row = [r for r in u.summary() if r[1] == "zz"][0]
        self.assertGreaterEqual(row[3], 1)

    def test_manager_with_db_persists_everything(self):
        env = Env(env={}, override=db.get_setting)
        p = FakeProvider("gapi")
        m = TTSManager([p], env, FakeTransport(lambda *a: None), bindings=DbBindings(db), usage=DbUsage(db),
                       put_setting=db.set_setting)
        from tests.test_manager import script, go
        go(m, script(2), {"A": SpeakerInfo("male", 0.9, 5)}, scope="series:99")
        self.assertEqual(db.tts_binding_get("series:99", "A")["voice_ref"], "gapi:m")
        self.assertGreater(db.tts_usage_chars_today("gapi"), 0)
        m.toggle("gapi")
        self.assertEqual(db.get_setting("tts_gapi_enabled"), "0")
        m.set_voice_gender("gapi:f", "neutral")
        self.assertIn("gapi:f", json.loads(db.get_setting("tts_voice_gender")))


class AdminLogicTests(unittest.TestCase):
    def test_no_secret_in_any_rendering(self):
        from tts.providers import ElevenLabsProvider
        from tts.gate import Gate
        from tts.redact import Secret
        from tts.settings import ElevenAccountCfg
        key = "SUPERSECRETKEY_abc123"
        acc = ElevenAccountCfg(1, Secret(key), "acc <b>1</b>", voices_male=["v"])
        el = ElevenLabsProvider(acc, Gate(1))
        bad = FakeProvider("voicelab"); bad.default_outcome = TransientError(f"boom key={key}")
        m = TTSManager([el, bad], Env(env={}), FakeTransport(lambda *a: None), sleep=lambda s: asyncio.sleep(0))
        from tests.test_manager import script, go
        go(m, script(1), {"A": SpeakerInfo("male", 0.9, 1)})
        st = m.status()
        txt = "\n".join([al.render_status(st), al.render_stats(st, []), al.render_voices(m.list_voices()),
                         al.render_check({"x": {"ok": False, "detail": f"HTTP 401 {key}"}})])
        self.assertNotIn(key, txt)
        self.assertNotIn("<b>1</b>", txt)       # HTML ekranlangan

    def test_render_status_shapes(self):
        m = TTSManager([FakeProvider("gapi")], Env(env={}), FakeTransport(lambda *a: None))
        t = al.render_status(m.status())
        self.assertIn("gapi", t)
        self.assertIn("Tartib", t)


class BridgeTests(unittest.TestCase):
    """tts_bridge: aiohttp stub bilan (cloud_dub aiohttp import qiladi; u bu muhitda yo'q)."""

    def setUp(self):
        if "aiohttp" not in sys.modules:
            try:
                import aiohttp  # noqa
            except ImportError:
                stub = types.ModuleType("aiohttp")
                for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
                    setattr(stub, n, type(n, (Exception,), {}))
                sys.modules["aiohttp"] = stub
        os.environ["TTS_ENGINE"] = "manager"
        tts.reset_manager()
        self.p = FakeProvider("gapi")
        env = Env(env={"TTS_ENGINE": "manager"})
        tts._manager = TTSManager([self.p, FakeProvider("edge")], env, FakeTransport(lambda *a: None))

    def tearDown(self):
        os.environ.pop("TTS_ENGINE", None)
        tts.reset_manager()

    def test_bridge_produces_paths_and_skips_symbol_only_lines(self):
        import tts_bridge
        texts = ["Salom dunyo", "...", "Yaxshimisiz"]
        hints = [("male", 110.0, True, 0.1)] * 3
        with tempfile.TemporaryDirectory() as td:
            paths = tts_bridge.synthesize(texts, ["male"] * 3, ["M1"] * 3, {"M1": 110.0}, hints, [1.5, 0.5, 1.5], "uz", Path(td), "")
            self.assertIsNotNone(paths[0])
            self.assertIsNone(paths[1])
            self.assertIsNotNone(paths[2])
            self.assertTrue(paths[0].exists())
        self.assertEqual(len(self.p.calls), 2)

    def test_engine_legacy_returns_none(self):
        import tts_bridge
        os.environ["TTS_ENGINE"] = "legacy"
        self.assertIsNone(tts_bridge.synthesize(["a"], ["male"], ["M1"], {}, [("male", 1.0, True, 0.1)], [1.0], "uz", Path("."), ""))

    def test_all_fail_raises_so_legacy_path_can_take_over(self):
        import tts_bridge
        self.p.default_outcome = TransientError("x")
        tts._manager.providers["edge"].default_outcome = TransientError("x")
        with tempfile.TemporaryDirectory() as td, self.assertRaises(RuntimeError):
            tts_bridge.synthesize(["Salom"], ["male"], ["M1"], {"M1": 110.0}, [("male", 110.0, True, 0.1)], [1.0], "uz", Path(td), "")

    def test_auto_engine_inactive_without_new_keys(self):
        os.environ.pop("TTS_ENGINE", None)
        for k in ("VOICELAB_API_KEY", "ELEVENLABS_API_KEY_1"):
            os.environ.pop(k, None)
        import importlib.util
        if importlib.util.find_spec("gapiring") is None:
            self.assertFalse(tts.engine_active(db))


if __name__ == "__main__":
    unittest.main()


class TranslatorNoteTests(unittest.TestCase):
    """Tarjima qaysi dvigatelda bo'lgani log/sozlamaga yoziladi (aiohttp va Groq soxta)."""

    def setUp(self):
        BridgeTests.setUp.__func__(self) if False else None
        if "aiohttp" not in sys.modules:
            try:
                import aiohttp  # noqa
            except ImportError:
                stub = types.ModuleType("aiohttp")
                for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
                    setattr(stub, n, type(n, (Exception,), {}))
                sys.modules["aiohttp"] = stub
        import cloud_dub
        self.cd = cloud_dub
        class Sess:
            def __init__(s, *a, **k): pass
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
        self.orig = (cloud_dub.aiohttp.ClientSession, getattr(cloud_dub.aiohttp, "ClientTimeout", None), cloud_dub._groq_llm_chunk)
        cloud_dub.aiohttp.ClientSession = Sess
        cloud_dub.aiohttp.ClientTimeout = lambda **k: None

    def tearDown(self):
        a = self.cd.aiohttp
        a.ClientSession, a.ClientTimeout, self.cd._groq_llm_chunk = self.orig

    def test_primary_model_is_recorded(self):
        async def fake(s, key, model, target, chunk, context=None, following=None):
            return [(f"T{c['i']}", "m", "M1") for c in chunk]
        self.cd._groq_llm_chunk = fake
        db.set_setting("groq_api_key", "gsk_test_key_123456")
        db.set_setting("groq_llm_model", "")
        self.cd._groq_translate(["a", "b"], "uz", [1.0, 1.0])
        self.assertIn("openai/gpt-oss-120b", self.cd.LAST_TRANSLATOR["engine"])
        self.assertIn("openai/gpt-oss-120b", db.get_setting("last_translator"))
        self.assertNotIn("zaxira", db.get_setting("last_translator"))

    def test_fallback_model_is_marked(self):
        async def fake(s, key, model, target, chunk, context=None, following=None):
            if model == "openai/gpt-oss-120b":
                raise RuntimeError("Groq LLM 429")
            return [(f"T{c['i']}", "m", "M1") for c in chunk]
        self.cd._groq_llm_chunk = fake
        db.set_setting("groq_api_key", "gsk_test_key_123456")
        self.cd._groq_translate(["a"], "uz", [1.0])
        label = db.get_setting("last_translator")
        self.assertIn("gpt-oss-20b", label)
        self.assertIn("zaxira", label)

    def test_admin_panel_shows_translator(self):
        m = TTSManager([FakeProvider("gapi")], Env(env={}), FakeTransport(lambda *a: None))
        self.assertIn("Groq LLM", al.render_status(m.status(), "Groq LLM · openai/gpt-oss-120b"))


class ReportTests(unittest.TestCase):
    def test_report_names_provider_per_speaker_and_has_no_secrets(self):
        import tts_bridge
        from tts.models import ScriptLine, ScriptResult
        lines = [ScriptLine(0, "a", "M1"), ScriptLine(1, "b", "F1"), ScriptLine(2, "c", "F1")]
        infos = {"M1": SpeakerInfo("male", 0.92, 5), "F1": SpeakerInfo("female", 0.4, 4)}
        plan = {"M1": VoiceRef("gapi", "doston", "male", "Doston"), "F1": VoiceRef("edge", "uz-UZ-MadinaNeural", "female", "Madina")}
        txt = tts_bridge.build_report(lines, infos, plan, ScriptResult(paths=[], plan=plan, fallbacks=1), "Groq LLM · x")
        self.assertIn("M1 (erkakcha, ishonch 0.92) → gapi · Doston", txt)
        self.assertIn("⚠️ taxminiy", txt)
        self.assertIn("edge 2", txt)
        self.assertIn("Groq LLM", txt)
