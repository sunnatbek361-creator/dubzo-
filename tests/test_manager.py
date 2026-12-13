import asyncio
import tempfile
import unittest
from pathlib import Path

from tests import helpers
from tests.helpers import FakeProvider, FakeTransport
from tts.cache import AudioCache
from tts.errors import AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError
from tts.manager import TTSManager, parse_priority, speed_hint
from tts.models import ScriptLine, SpeakerInfo, VoiceRef
from tts.settings import Env
from tts.voices import MemoryBindings


async def nosleep(_):
    return None


class Settings:
    """Env + admin override (baza o'rnini bosadi)."""
    def __init__(self, **kw):
        self.db = {k.lower(): v for k, v in kw.items()}

    def env(self):
        return Env(env={}, override=lambda k: self.db.get(k))


def mk(providers, db=None, cache=None, bindings=None, transport=None):
    s = Settings(**(db or {}))
    m = TTSManager(providers, s.env(), transport or FakeTransport(lambda *a: None), cache=cache,
                   bindings=bindings, put_setting=lambda k, v: s.db.__setitem__(k, v), sleep=nosleep)
    m.settings = s
    return m


def script(n=3, speaker="A", text="Salom dunyo"):
    return [ScriptLine(i, f"{text} {i}", speaker, 1.5) for i in range(n)]


def go(m, lines, speakers, scope="", language="uz"):
    with tempfile.TemporaryDirectory() as td:
        res = asyncio.run(m.synthesize_script(lines, speakers, scope, Path(td), language))
        res.contents = [p.read_bytes() if p else None for p in res.paths]
        return res


INFO_M = {"A": SpeakerInfo("male", 0.95, 10)}


class OrderTests(unittest.TestCase):
    def test_priority_parse(self):
        self.assertEqual(parse_priority("voicelab|gapi,elevenlabs,edge"), [["voicelab", "gapi"], ["elevenlabs"], ["edge"]])

    def test_default_order_follows_spec(self):
        m = mk([FakeProvider("edge"), FakeProvider("elevenlabs_1", "elevenlabs"), FakeProvider("gapi"), FakeProvider("voicelab")])
        self.assertEqual(m.families_order(), ["voicelab", "gapi", "elevenlabs", "edge"])

    def test_cost_aware_within_tier_only(self):
        m = mk([FakeProvider("voicelab", cost=2.0), FakeProvider("gapi", cost=0.0), FakeProvider("edge")], {"tts_cost_aware": "1"})
        self.assertEqual(m.families_order(), ["gapi", "voicelab", "edge"])

    def test_manual_mode_and_strict(self):
        m = mk([FakeProvider("voicelab"), FakeProvider("gapi"), FakeProvider("edge")],
               {"tts_mode": "manual", "tts_manual_provider": "edge"})
        self.assertEqual(m.families_order(), ["edge", "voicelab", "gapi"])
        m.settings.db["tts_manual_strict"] = "1"
        self.assertEqual(m.families_order(), ["edge"])

    def test_toggle_and_disabled_provider_skipped(self):
        vl, gp = FakeProvider("voicelab"), FakeProvider("gapi")
        m = mk([vl, gp])
        self.assertFalse(m.toggle("voicelab"))
        res = go(m, script(2), INFO_M)
        self.assertEqual(len(vl.calls), 0)
        self.assertEqual(len(gp.calls), 2)
        self.assertEqual(res.plan["A"].provider, "gapi")


class SelectionTests(unittest.TestCase):
    def test_gender_match_beats_priority_of_neutral(self):
        vl = FakeProvider("voicelab", voices=[VoiceRef("voicelab", "g", "neutral")])
        gp = FakeProvider("gapi")
        res = go(mk([vl, gp]), script(1), {"A": SpeakerInfo("female", 0.9, 5)})
        self.assertEqual(res.plan["A"].ref, "gapi:f")

    def test_low_confidence_uses_neutral_voice_only_when_enabled(self):
        vl = FakeProvider("voicelab", voices=[VoiceRef("voicelab", "g", "neutral")])
        gp = FakeProvider("gapi")
        res = go(mk([vl, gp], {"tts_low_conf_neutral": "1"}), script(1), {"A": SpeakerInfo("female", 0.3, 5)})
        self.assertEqual(res.plan["A"].ref, "voicelab:g")

    def test_low_confidence_defaults_to_best_guess_gender_not_neutral(self):
        """Foydalanuvchi shikoyati: erkak qatorga ayol/neytral ovoz tushmasin."""
        vl = FakeProvider("voicelab", voices=[VoiceRef("voicelab", "g", "neutral")])
        gp = FakeProvider("gapi")
        res = go(mk([vl, gp]), script(1), {"A": SpeakerInfo("male", 0.3, 5)})
        self.assertEqual(res.plan["A"].ref, "gapi:m")

    def test_low_confidence_without_neutral_falls_to_best_guess(self):
        res = go(mk([FakeProvider("gapi")]), script(1), {"A": SpeakerInfo("male", 0.2, 5)})
        self.assertEqual(res.plan["A"].ref, "gapi:m")

    def test_language_filter(self):
        ru_only = FakeProvider("edge", languages=("ru",))
        uz = FakeProvider("gapi")
        res = go(mk([ru_only, uz]), script(1), INFO_M, language="uz")
        self.assertEqual(res.plan["A"].provider, "gapi")

    def test_admin_gender_override_changes_selection(self):
        vl = FakeProvider("voicelab", voices=[VoiceRef("voicelab", "g", "neutral")])
        m = mk([vl, FakeProvider("gapi")])
        m.set_voice_gender("voicelab:g", "male")
        self.assertEqual(go(m, script(1), INFO_M).plan["A"].ref, "voicelab:g")

    def test_distinct_voices_for_same_gender_speakers(self):
        vs = [VoiceRef("voicelab", "1", "male"), VoiceRef("voicelab", "2", "male")]
        res = go(mk([FakeProvider("voicelab", voices=vs)]),
                 script(1, "A") + [ScriptLine(1, "Boshqa", "B", 1.0)],
                 {"A": SpeakerInfo("male", 0.9, 10), "B": SpeakerInfo("male", 0.9, 5)})
        self.assertNotEqual(res.plan["A"].ref, res.plan["B"].ref)

    def test_elevenlabs_quota_blocks_and_never_uses_other_account(self):
        e1 = FakeProvider("elevenlabs_1", "elevenlabs", voices=[VoiceRef("elevenlabs_1", "x1", "male")])
        e2 = FakeProvider("elevenlabs_2", "elevenlabs", voices=[VoiceRef("elevenlabs_2", "x2", "male")])
        e1.remaining_chars = 1
        edge = FakeProvider("edge")
        m = mk([e1, e2, edge], {"tts_priority": "elevenlabs,edge"})
        res = go(m, script(2), INFO_M)
        self.assertEqual(len(e2.calls), 0)           # limit tugagan akkaunt o'rniga BOSHQA AKKAUNT ishlatilmaydi
        self.assertEqual(res.plan["A"].provider, "edge")

    def test_daily_char_limit_enforced(self):
        vl = FakeProvider("voicelab")
        vl.daily_char_limit = 10
        res = go(mk([vl, FakeProvider("gapi")]), script(3), INFO_M)
        self.assertEqual(res.plan["A"].provider, "gapi")


class ResilienceTests(unittest.TestCase):
    def test_transient_retry_then_success(self):
        p = FakeProvider("gapi", outcomes=[TransientError("x"), TransientError("y")])
        res = go(mk([p]), script(1), INFO_M)
        self.assertIsNotNone(res.paths[0])
        self.assertEqual(len(p.calls), 3)
        self.assertEqual(res.fallbacks, 0)

    def test_fallback_to_next_provider_when_exhausted(self):
        bad = FakeProvider("voicelab"); bad.default_outcome = TransientError("503")
        good = FakeProvider("gapi")
        m = mk([bad, good])
        res = go(m, script(2), INFO_M)
        self.assertEqual(res.plan["A"].provider, "gapi")
        self.assertEqual(res.fallbacks, 1)
        self.assertEqual(res.failed, 0)

    def test_voice_constant_within_speaker_after_midway_failure(self):
        """Bitta qator provayderda yiqilsa: personajning BARCHA qatorlari yangi ovozda qayta sintez qilinadi."""
        a = FakeProvider("voicelab", outcomes=[None, TransientError("x"), TransientError("x"), TransientError("x"), TransientError("x")])
        a.default_outcome = TransientError("dead")
        b = FakeProvider("gapi")
        res = go(mk([a, b]), script(4), INFO_M)
        voices = {c.split(b"voicelab:")[-1] if b"voicelab" in c else c.split(b"gapi:")[-1] for c in res.contents}
        self.assertEqual(len(voices), 1)
        self.assertTrue(all(c.endswith(b"gapi:m") for c in res.contents))

    def test_breaker_opens_and_provider_skipped_next_job(self):
        bad = FakeProvider("voicelab"); bad.default_outcome = TransientError("503")
        good = FakeProvider("gapi")
        m = mk([bad, good])
        go(m, script(3), INFO_M)
        self.assertEqual(m.breakers["voicelab"].snapshot()["state"], "open")
        n = len(bad.calls)
        go(m, script(3), INFO_M)
        self.assertEqual(len(bad.calls), n)          # ochiq breaker: bu provayderga umuman so'rov yuborilmaydi

    def test_auth_error_disables_provider_long(self):
        bad = FakeProvider("voicelab"); bad.default_outcome = AuthError("401")
        m = mk([bad, FakeProvider("gapi")])
        go(m, script(2), INFO_M)
        snap = m.breakers["voicelab"].snapshot()
        self.assertEqual(snap["state"], "open")
        self.assertGreater(snap["retry_in"], 3000)

    def test_quota_error_marks_exhausted_no_retry(self):
        bad = FakeProvider("voicelab"); bad.default_outcome = QuotaExceededError("402", 600)
        m = mk([bad, FakeProvider("gapi")])
        res = go(m, script(1), INFO_M)
        self.assertEqual(len(bad.calls), 1)          # limit xatosida qayta urinilmaydi
        self.assertEqual(m.breakers["voicelab"].snapshot()["state"], "exhausted")
        self.assertEqual(res.plan["A"].provider, "gapi")

    def test_rate_limit_does_not_trip_breaker_and_penalizes_gate(self):
        p = FakeProvider("gapi", outcomes=[RateLimitError("429", 0.0)])
        m = mk([p])
        res = go(m, script(1), INFO_M)
        self.assertIsNotNone(res.paths[0])
        self.assertEqual(m.breakers["gapi"].snapshot()["state"], "closed")

    def test_invalid_request_line_is_not_provider_failure(self):
        p = FakeProvider("gapi", outcomes=[InvalidRequestError("bad text")])
        m = mk([p, FakeProvider("edge")])
        res = go(m, script(2), INFO_M)
        self.assertEqual(m.breakers["gapi"].snapshot()["state"], "closed")
        self.assertIsNotNone(res.paths[0])           # shu qator keyingi ovozda (qayd qilingan)
        self.assertTrue(any("0-qator" in n for n in res.notes))

    def test_timeout_is_retried_then_falls_back(self):
        slow = FakeProvider("voicelab"); slow.delay = 0.5; slow.timeout = 0.05
        res = go(mk([slow, FakeProvider("gapi")]), script(1), INFO_M)
        self.assertEqual(res.plan["A"].provider, "gapi")

    def test_all_providers_fail_returns_none_paths(self):
        a = FakeProvider("voicelab"); a.default_outcome = TransientError("x")
        res = go(mk([a]), script(2), INFO_M)
        self.assertEqual(res.paths, [None, None])
        self.assertEqual(res.failed, 2)

    def test_concurrency_never_exceeds_gate(self):
        p = FakeProvider("gapi", concurrency=2); p.delay = 0.02
        go(mk([p]), script(12), INFO_M)
        self.assertLessEqual(p.max_active, 2)

    def test_unexpected_exception_becomes_transient(self):
        p = FakeProvider("voicelab", outcomes=[ValueError("boom")])
        res = go(mk([p]), script(1), INFO_M)
        self.assertIsNotNone(res.paths[0])


class DirectCallTests(unittest.TestCase):
    def test_open_breaker_blocks_call_without_api_request(self):
        from tts.errors import ProviderUnavailable
        from tts.models import TTSRequest
        p = FakeProvider("gapi")
        m = mk([p])
        m.breakers["gapi"].trip(100, "x")
        with tempfile.TemporaryDirectory() as td, self.assertRaises(ProviderUnavailable):
            asyncio.run(m._call_with_retry(p, p.voices()[0], TTSRequest("a"), Path(td), "s", asyncio.Event()))
        self.assertEqual(p.calls, [])

    def test_abort_event_stops_further_calls(self):
        from tts.errors import ProviderUnavailable
        from tts.models import TTSRequest
        p = FakeProvider("gapi")
        m = mk([p])

        async def go_():
            ev = asyncio.Event(); ev.set()
            await m._call_with_retry(p, p.voices()[0], TTSRequest("a"), Path(tempfile.gettempdir()), "s", ev)
        with self.assertRaises(ProviderUnavailable):
            asyncio.run(go_())
        self.assertEqual(p.calls, [])


class CacheAndDedupeTests(unittest.TestCase):
    def test_cache_prevents_second_api_call(self):
        with tempfile.TemporaryDirectory() as cd:
            cache = AudioCache(cd)
            p = FakeProvider("gapi")
            m = mk([p], cache=cache)
            go(m, script(3), INFO_M)
            self.assertEqual(len(p.calls), 3)
            res = go(m, script(3), INFO_M)
            self.assertEqual(len(p.calls), 3)
            self.assertEqual(res.failed, 0)
            self.assertEqual(m.stats.snapshot()["gapi"]["cached"], 3)

    def test_identical_lines_synthesized_once(self):
        p = FakeProvider("gapi")
        lines = [ScriptLine(i, "Xuddi shu gap", "A", 1.5) for i in range(5)]
        res = go(mk([p]), lines, INFO_M)
        self.assertEqual(len(p.calls), 1)
        self.assertTrue(all(x is not None for x in res.paths))

    def test_cache_key_depends_on_voice(self):
        with tempfile.TemporaryDirectory() as cd:
            p = FakeProvider("gapi")
            m = mk([p], cache=AudioCache(cd))
            go(m, script(1), INFO_M)
            go(m, script(1), {"A": SpeakerInfo("female", 0.95, 10)})
            self.assertEqual(len(p.calls), 2)


class SpeedTests(unittest.TestCase):
    def test_hint_is_capped(self):
        self.assertEqual(speed_hint("a" * 100, 1.0, 1.15), 1.10)
        self.assertEqual(speed_hint("a" * 100, 1.0, 1.0), 1.0)      # hech qachon majburlamaydi
        self.assertEqual(speed_hint("salom", 3.0, 1.15), 1.0)

    def test_speed_passed_to_provider(self):
        p = FakeProvider("gapi")
        go(mk([p]), [ScriptLine(0, "a" * 100, "A", 1.0)], INFO_M)
        self.assertEqual(p.calls[0][2], 1.10)


class PersistenceTests(unittest.TestCase):
    def test_binding_saved_and_reused_across_jobs(self):
        b = MemoryBindings()
        vs = [VoiceRef("voicelab", "1", "male"), VoiceRef("voicelab", "2", "male")]
        p = FakeProvider("voicelab", voices=vs)
        m = mk([p], bindings=b)
        r1 = go(m, script(1), INFO_M, scope="series:7")
        # keyingi qismda personaj boshqa tartibda gapirsa ham ovoz o'sha
        lines = [ScriptLine(0, "Boshqa", "X", 5.0), ScriptLine(1, "Salom", "A", 1.0)]
        r2 = go(m, lines, {"X": SpeakerInfo("male", 0.9, 50), "A": INFO_M["A"]}, scope="series:7")
        self.assertEqual(r1.plan["A"].ref, r2.plan["A"].ref)
        self.assertEqual(b.get("series:7", "A").source, "auto")

    def test_admin_binding_wins_and_is_not_overwritten(self):
        b = MemoryBindings()
        vs = [VoiceRef("voicelab", "1", "male"), VoiceRef("voicelab", "2", "male")]
        m = mk([FakeProvider("voicelab", voices=vs)], bindings=b)
        m.bind_speaker("series:1", "A", "voicelab:2")
        res = go(m, script(1), INFO_M, scope="series:1")
        self.assertEqual(res.plan["A"].ref, "voicelab:2")
        self.assertEqual(b.get("series:1", "A").source, "admin")

    def test_outage_uses_fallback_without_rebinding(self):
        b = MemoryBindings()
        vl = FakeProvider("voicelab"); gp = FakeProvider("gapi")
        m = mk([vl, gp], bindings=b)
        go(m, script(1), INFO_M, scope="s")
        self.assertEqual(b.get("s", "A").voice_ref, "voicelab:m")
        m.breakers["voicelab"].trip(100, "down")
        res = go(m, script(1), INFO_M, scope="s")
        self.assertEqual(res.plan["A"].provider, "gapi")
        self.assertEqual(b.get("s", "A").voice_ref, "voicelab:m")     # doimiy bog'lama saqlanib qoladi

    def test_no_scope_means_no_persistence(self):
        b = MemoryBindings()
        go(mk([FakeProvider("gapi")], bindings=b), script(1), INFO_M, scope="")
        self.assertEqual(b.list(""), [])


class AdminApiTests(unittest.TestCase):
    def test_set_mode_validation_and_status(self):
        m = mk([FakeProvider("voicelab"), FakeProvider("gapi")])
        with self.assertRaises(ValueError):
            m.set_mode("manual", "nope")
        m.set_mode("manual", "gapi")
        self.assertEqual(m.status()["mode"], "manual")
        self.assertEqual(m.status()["order"][0], "gapi")

    def test_check_all_resets_breaker_on_success(self):
        p = FakeProvider("gapi")

        async def chk(t):
            return {"ok": True, "detail": "ok"}
        p.check = chk
        m = mk([p])
        m.breakers["gapi"].trip(500, "x")
        res = asyncio.run(m.check_all())
        self.assertTrue(res["gapi"]["ok"])
        self.assertEqual(m.breakers["gapi"].snapshot()["state"], "closed")

    def test_bind_unknown_voice_rejected(self):
        with self.assertRaises(ValueError):
            mk([FakeProvider("gapi")]).bind_speaker("s", "A", "gapi:zzz")

    def test_synthesize_text_with_fallback(self):
        bad = FakeProvider("voicelab"); bad.default_outcome = TransientError("x")
        m = mk([bad, FakeProvider("gapi")])
        with tempfile.TemporaryDirectory() as td:
            path, voice = asyncio.run(m.synthesize_text("Salom", "uz", "female", Path(td)))
            self.assertEqual(voice.provider, "gapi")
            self.assertTrue(path.exists())


if __name__ == "__main__":
    unittest.main()


class MultiAccountTests(unittest.TestCase):
    def accounts(self, family, n, voices):
        return [FakeProvider(f"{family}_{i}", family, voices=[VoiceRef(f"{family}_{i}", v, g) for v, g in voices]) for i in range(1, n + 1)]

    GAPI = [("zebo", "female"), ("doston", "male"), ("malika", "female"), ("jahongir", "male")]

    def test_two_male_speakers_get_different_voice_ids_not_just_different_accounts(self):
        accs = self.accounts("gapi", 5, self.GAPI)
        res = go(mk(accs), [ScriptLine(0, "a", "A", 1), ScriptLine(1, "b", "B", 1)],
                 {"A": SpeakerInfo("male", 0.9, 10), "B": SpeakerInfo("male", 0.9, 5)}, scope="s1")
        ids = {v.voice_id for v in res.plan.values()}
        self.assertEqual(ids, {"doston", "jahongir"})

    def test_account_assignment_is_stable_and_spreads(self):
        accs = self.accounts("gapi", 5, self.GAPI)
        m = mk(accs)
        chosen = {}
        for i in range(40):
            plans = m.plan(f"series:{i}", {"A": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 10})
            chosen[i] = plans["A"][0].provider
        again = {i: m.plan(f"series:{i}", {"A": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 10})["A"][0].provider for i in range(40)}
        self.assertEqual(chosen, again)                      # har safar bir xil akkaunt
        self.assertGreaterEqual(len(set(chosen.values())), 3)   # yuk akkauntlar bo'ylab taqsimlanadi

    def test_exhausted_assigned_account_falls_to_other_provider_not_other_account(self):
        accs = self.accounts("gapi", 3, self.GAPI)
        edge = FakeProvider("edge")
        m = mk(accs + [edge], {"tts_priority": "gapi,edge"})
        first = m.plan("sx", {"A": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 10})["A"][0]
        assigned = m.providers[first.provider]
        assigned.remaining_chars = 1                          # shu akkaunt limiti tugadi
        plan = m.plan("sx", {"A": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 500})["A"]
        self.assertEqual(plan[0].provider, "edge")            # boshqa gapi_N emas
        self.assertTrue(all(c.provider == "edge" for c in plan))

    def test_failure_on_assigned_account_replans_to_next_family(self):
        accs = self.accounts("voicelab", 2, [("gulnoza", "neutral")])
        for a in accs:
            a.default_outcome = TransientError("503")
        edge = FakeProvider("edge")
        res = go(mk(accs + [edge], {"tts_priority": "voicelab,edge"}), script(2),
                 {"A": SpeakerInfo("male", 0.9, 5)})
        self.assertEqual(res.plan["A"].provider, "edge")
        called = [a.name for a in accs if a.calls]
        self.assertLessEqual(len(called), 1)                  # ikkala akkauntga ketma-ket urinilmadi

    def test_stale_auto_binding_is_rebound_admin_binding_is_kept(self):
        b = MemoryBindings()
        from tts.voices import Binding
        b.set(Binding("t", "A", "gapi:doston", "male", 0.9, "auto"))       # eski nom: endi yo'q
        b.set(Binding("t", "B", "gapi:doston", "male", 1.0, "admin"))
        m = mk(self.accounts("gapi", 2, self.GAPI), bindings=b)
        m.plan("t", {"A": SpeakerInfo("male", 0.9, 9), "B": SpeakerInfo("male", 0.9, 1)}, "uz", {"A": 5, "B": 5})
        self.assertTrue(b.get("t", "A").voice_ref.startswith("gapi_"))
        self.assertEqual(b.get("t", "B").voice_ref, "gapi:doston")


class AccountSettingsTests(unittest.TestCase):
    def test_five_gapi_and_five_voicelab_accounts(self):
        from tts.settings import Env, load_gapi_accounts, load_voicelab_accounts
        env = {}
        for i in range(1, 6):
            env[f"GAPI_API_TOKEN_{i}"] = f"gapi_token_value_{i}"
            env[f"VOICELAB_API_KEY_{i}"] = f"vlk_key_value_{i}"
        env["VOICELAB_ACCOUNT_3_VOICE_MALE"] = "77"
        e = Env(env=env)
        g, v = load_gapi_accounts(e), load_voicelab_accounts(e)
        self.assertEqual([a.index for a in g], [1, 2, 3, 4, 5])
        self.assertEqual([a.index for a in v], [1, 2, 3, 4, 5])
        self.assertEqual(v[2].voice_male, "77")
        self.assertEqual(v[0].voice_male, "")
        self.assertNotIn("gapi_token_value_1", repr(g[0]))

    def test_legacy_single_key_keeps_old_provider_name(self):
        from tts.providers import GapiProvider, VoiceLabProvider
        from tts.gate import Gate
        from tts.settings import Env, load_gapi_accounts, load_voicelab_accounts
        e = Env(env={"GAPI_API_TOKEN": "legacy_gapi_token", "VOICELAB_API_KEY": "vlk_legacy_key"})
        self.assertEqual(GapiProvider(load_gapi_accounts(e)[0], Gate(1)).name, "gapi")
        self.assertEqual(VoiceLabProvider(load_voicelab_accounts(e)[0], Gate(1)).name, "voicelab")

    def test_numbered_keys_ignore_legacy_and_dedupe(self):
        from tts.settings import Env, load_gapi_accounts
        e = Env(env={"GAPI_API_TOKEN": "old", "GAPI_API_TOKEN_1": "same_token_x", "GAPI_API_TOKEN_2": "same_token_x"})
        self.assertEqual([a.index for a in load_gapi_accounts(e)], [1])

    def test_build_manager_registers_all_ten_providers(self):
        import tts
        env = {}
        for i in range(1, 6):
            env[f"GAPI_API_TOKEN_{i}"] = f"gapi_token_value_{i}"
            env[f"VOICELAB_API_KEY_{i}"] = f"vlk_key_value_{i}"
        m = tts.build_manager(env=tts.Env(env=env))
        names = set(m.providers)
        self.assertTrue({f"gapi_{i}" for i in range(1, 6)} | {f"voicelab_{i}" for i in range(1, 6)} <= names)
        self.assertNotIn("gapi", names)


class OneVoicePerCharacterTests(unittest.TestCase):
    GAPI = [("zebo", "female"), ("doston", "male"), ("malika", "female"), ("jahongir", "male")]

    def mgr(self, bindings):
        accs = [FakeProvider(f"gapi_{i}", "gapi", voices=[VoiceRef(f"gapi_{i}", v, g) for v, g in self.GAPI]) for i in (1, 2)]
        return mk(accs, bindings=bindings)

    def test_new_speaker_never_takes_voice_bound_to_another_speaker(self):
        from tts.voices import Binding
        b = MemoryBindings()
        b.set(Binding("s", "A", "gapi_1:jahongir", "male", 0.9, "auto"))     # A avvalgi qismda 2-erkak ovozni olgan
        m = self.mgr(b)
        for _ in range(3):                                                   # qayta rejalash ham o'zgarmasin
            plans = m.plan("s", {"A": SpeakerInfo("male", 0.9, 9), "B": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 5, "B": 5})
        self.assertEqual(plans["A"][0].voice_id, "jahongir")
        self.assertEqual(plans["B"][0].voice_id, "doston")
        # B alohida qismda (A yo'q) ham A ning ovozini olmaydi
        m2 = self.mgr(b)
        p2 = m2.plan("s", {"B": SpeakerInfo("male", 0.9, 5)}, "uz", {"B": 5})
        self.assertNotEqual(p2["B"][0].voice_id, "jahongir")

    def test_same_speaker_keeps_voice_across_episodes(self):
        b = MemoryBindings()
        m = self.mgr(b)
        first = m.plan("s", {"A": SpeakerInfo("female", 0.9, 9), "B": SpeakerInfo("male", 0.9, 5)}, "uz", {"A": 5, "B": 5})
        again = self.mgr(b).plan("s", {"B": SpeakerInfo("male", 0.9, 5), "A": SpeakerInfo("female", 0.9, 9)}, "uz", {"A": 5, "B": 5})
        for sp in "AB":
            self.assertEqual(first[sp][0].ref, again[sp][0].ref)
