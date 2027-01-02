"""v6.10: ovoz tanlash siyosati (voicepick+TTSManager), TTS tekshiruvi (voicecheck), provisional personaj, embedder fallback, diarizatsiya darvozalari.
Audio — SINTETIK (REAL EMAS); providerlar — soxta."""
import os, sys, tempfile, unittest, wave
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
os.environ.pop("SPEAKER_MODEL_DIR", None)
import numpy as np  # noqa: E402
import db  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import go, mk, script  # noqa: E402
from tts.models import SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import Binding, MemoryBindings  # noqa: E402
import voicepick as VP  # noqa: E402


def info(verdict, gender=None, pending=False):
    g = gender or (verdict if verdict in ("male", "female") else "neutral")
    return SpeakerInfo(g, 0.8, 10, verdict=verdict, pending=pending)


def prov(*genders, name="edge"):
    return FakeProvider(name, voices=[VoiceRef(name, f"v_{g}", g) for g in genders])


class PolicyTests(unittest.TestCase):
    def plan(self, p, speakers, scope="", bindings=None, **cfg):
        m = mk([p], cfg, bindings=bindings or MemoryBindings())
        return m, m.plan(scope, speakers, "uz", {sp: 100 for sp in speakers})

    def test_uncertain_never_gets_gendered_voice(self):
        _, pl = self.plan(prov("male", "female"), {"A": info("uncertain")})
        self.assertEqual(pl["A"], [])

    def test_uncertain_gets_neutral_when_available(self):
        _, pl = self.plan(prov("male", "female", "neutral"), {"A": info("uncertain")})
        self.assertEqual([v.gender for v in pl["A"]], ["neutral"])

    def test_uncertain_line_is_not_synthesized_and_reported(self):
        m = mk([prov("male", "female")], {}, bindings=MemoryBindings())
        res = go(m, script(2), {"A": info("uncertain")})
        self.assertEqual(res.contents, [None, None])
        self.assertTrue(any("mos provayder" in n for n in res.notes))

    def test_male_never_gets_female_voice(self):
        _, pl = self.plan(prov("female"), {"A": info("male")})
        self.assertEqual(pl["A"], [])
        _, pl = self.plan(prov("male", "female"), {"A": info("female")})
        self.assertEqual({v.gender for v in pl["A"]}, {"female"})

    def test_allow_any_is_explicit_admin_risk(self):
        _, pl = self.plan(prov("male", "female"), {"A": info("uncertain")}, tts_uncertain_policy="allow_any")
        self.assertTrue(pl["A"])

    def test_legacy_without_verdict_keeps_old_behaviour(self):
        _, pl = self.plan(prov("male", "female"), {"A": SpeakerInfo("neutral", 0.0, 5)})
        self.assertTrue(pl["A"])

    def test_preferences_unit(self):
        self.assertEqual(VP.preferences(info("male"), 0.6, False), ["male", "neutral"])
        self.assertEqual(VP.preferences(info("uncertain"), 0.6, False), ["neutral"])
        self.assertTrue(VP.fallback_ok("male", "male", info("uncertain")))
        self.assertFalse(VP.fallback_ok("female", "male", info("uncertain")))
        self.assertTrue(VP.gender_conflict(info("male"), "female"))


class BindingTests(unittest.TestCase):
    def test_verified_binding_created_and_not_replaced_by_later_uncertainty(self):
        b = MemoryBindings()
        p = prov("male", "female", "neutral")
        m = mk([p], {}, bindings=b)
        m.plan("series:1", {"c1": info("male")}, "uz", {"c1": 100})
        self.assertEqual((b.get("series:1", "c1").source, b.get("series:1", "c1").voice_ref), ("auto_verified", "edge:v_male"))
        m2 = mk([p], {}, bindings=b)
        pl = m2.plan("series:1", {"c1": info("uncertain")}, "uz", {"c1": 100})      # keyingi qismda audio yomon -> UNCERTAIN
        self.assertEqual(pl["c1"][0].ref, "edge:v_male")                          # ovoz O'ZGARMAYDI
        self.assertEqual(b.get("series:1", "c1").voice_ref, "edge:v_male")

    def test_unverified_neutral_binding_upgrades_with_confident_verdict(self):
        b = MemoryBindings()
        p = prov("male", "female", "neutral")
        # v6.23: serial personaji (series:N + c<id>) ovozi doimiy — bu qoida avatar/oddiy scope uchun.
        mk([p], {}, bindings=b).plan("avatar:1", {"c1": info("uncertain")}, "uz", {"c1": 100})
        self.assertEqual(b.get("avatar:1", "c1").source, "auto")
        pl = mk([p], {}, bindings=b).plan("avatar:1", {"c1": info("female")}, "uz", {"c1": 100})
        self.assertEqual(pl["c1"][0].gender, "female")

    def test_series_neutral_binding_stays_permanent_v623(self):
        b = MemoryBindings()
        p = prov("male", "female", "neutral")
        mk([p], {}, bindings=b).plan("series:1", {"c1": info("uncertain")}, "uz", {"c1": 100})
        first = b.get("series:1", "c1").voice_ref
        mk([p], {}, bindings=b).plan("series:1", {"c1": info("female")}, "uz", {"c1": 100})
        self.assertEqual(b.get("series:1", "c1").voice_ref, first)

    def test_verified_fallback_only_same_gender_and_binding_untouched(self):
        b = MemoryBindings()
        b.set(Binding("series:1", "c1", "gapi:g_male", "male", 0.9, "auto_verified"))
        down = prov("male", name="gapi"); down._ok = False
        edge = prov("male", "female", "neutral", name="edge")
        m = mk([down, edge], {}, bindings=b)
        pl = m.plan("series:1", {"c1": info("uncertain")}, "uz", {"c1": 100})
        self.assertTrue(pl["c1"] == [] or all(v.gender == "male" for v in pl["c1"]))
        self.assertEqual(b.get("series:1", "c1").voice_ref, "gapi:g_male")

    def test_admin_binding_wins_over_verdict(self):
        b = MemoryBindings()
        b.set(Binding("series:1", "c1", "edge:v_female", "female", 1.0, "admin"))
        pl = mk([prov("male", "female")], {}, bindings=b).plan("series:1", {"c1": info("male")}, "uz", {"c1": 100})
        self.assertEqual(pl["c1"][0].ref, "edge:v_female")

    def test_pending_character_binding_is_provisional_never_confirmed(self):
        import voicepick
        b = MemoryBindings()
        mk([prov("male", "female", "neutral")], {}, bindings=b).plan("series:1", {"c9": info("male", pending=True)}, "uz", {"c9": 100})
        got = b.get("series:1", "c9")
        self.assertIsNotNone(got)
        self.assertEqual(got.source, "provisional")
        self.assertFalse(voicepick.is_confirmed(got))

    def test_pending_character_keeps_same_voice_next_episode(self):
        b = MemoryBindings()
        m = mk([prov("male", "female", "neutral")], {}, bindings=b)
        first = m.plan("series:1", {"c9": info("uncertain", pending=True)}, "uz", {"c9": 100})["c9"][0].ref
        second = m.plan("series:1", {"c9": info("uncertain", pending=True), "c8": info("male")}, "uz", {"c9": 100, "c8": 100})["c9"][0].ref
        self.assertEqual(first, second)


def wav(path, pcm):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(pcm.astype("<i2").tobytes())


class VoiceCheckTests(unittest.TestCase):
    def setUp(self):
        import synthvoice as sv, voicecheck
        self.sv, self.vc = sv, voicecheck
        self.rng = np.random.default_rng(11)
        self.td = Path(tempfile.mkdtemp())

    def clip(self, name, f0, scale=1.0):
        sp = self.sv.make_speaker("male", self.rng, f0=f0, scale=scale)
        p = self.td / f"{name}.wav"; wav(p, self.sv.utterance(sp, self.rng, 3.0)); return p

    def test_reference_built_then_same_voice_ok_and_other_voice_flagged(self):
        a1, a2 = self.clip("a1", 110.0), self.clip("a2", 112.0)
        r1 = self.vc.check_clips("series:1", "c5", "edge:v_m", "male", [a1])
        self.assertEqual((r1["checked"], r1["flags"]), (1, []))
        r2 = self.vc.check_clips("series:1", "c5", "edge:v_m", "male", [a2])
        self.assertEqual(r2["flags"], [])
        self.assertEqual(self.vc.reference("c5", "edge:v_m")["n"], 2)
        other = self.clip("o", 170.0)
        r3 = self.vc.check_clips("series:1", "c5", "edge:v_m", "male", [other])
        self.assertIn("f0_drift", r3["flags"])
        self.assertEqual(self.vc.reference("c5", "edge:v_m")["n"], 2)       # drift ma'lumotnomaga qo'shilmaydi

    def test_gender_implausible_and_voice_changed(self):
        hi = self.clip("hi", 230.0)
        r = self.vc.check_clips("series:1", "c6", "edge:v_f", "male", [hi], prev_voice_ref="edge:v_m")
        self.assertIn("gender_implausible", r["flags"])
        self.assertIn("voice_changed", r["flags"])
        self.assertTrue(self.vc.gender_implausible("female", 100.0))
        self.assertFalse(self.vc.gender_implausible("neutral", 100.0))

    def test_never_raises_on_bad_clip(self):
        bad = self.td / "bad.mp3"; bad.write_bytes(b"junk" * 50)
        r = self.vc.check_clips("series:1", "c7", "edge:v_m", "male", [bad, None])
        self.assertEqual(r["checked"], 0)


class ProvisionalCharacterTests(unittest.TestCase):
    def setUp(self):
        __import__("db").set_setting("char_match_policy", "strict")   # v6.11: bu testlar v6.6-v6.10 ovoz-asosli moslikni tekshiradi (endi aniq sozlama)
    def test_weak_profile_is_provisional_not_confirmed(self):
        import characters as ch
        from characters import Profile as P
        a = ch.resolve(950, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        w = ch.resolve(950, {"W": P("male", 0.3, 0.0, 0.0, 1.0)}, 2)["W"]
        self.assertNotEqual(a, w)
        row = ch.get(w)
        self.assertEqual((row["speaker_uncertain"], row["needs_review"]), (1, 1))
        self.assertEqual(ch.get(a)["speaker_uncertain"], 0)
        self.assertEqual(ch.history(w)["appearances"][-1]["how"], "kutilmoqda")


class EmbedderDiarizeTests(unittest.TestCase):
    def test_explicit_fallback_when_no_neural_backend(self):
        import embedder
        info = embedder.backend_info(refresh=True)
        self.assertEqual((info["name"], info["neural"], info["status"]), ("mfcc_stat", False, "fallback"))
        self.assertTrue(info["reason"])
        os.environ["SPEAKER_MODEL_DIR"] = "/nonexistent"
        try:
            info = embedder.backend_info(refresh=True)
            self.assertFalse(info["neural"])
            self.assertIn("papkasi yo'q", info["reason"])
        finally:
            os.environ.pop("SPEAKER_MODEL_DIR", None)
            embedder.backend_info(refresh=True)

    def test_cluster_reports_unreliable_separation_and_rejects_bad_segments(self):
        import diarize as D
        r = D.cluster([D.Seg(120, 3, 500), D.Seg(121, 3, 502), D.Seg(120, 2, 500, ok=False, reason="overlap_suspected"), D.Seg(120, 0.5, 500)])
        self.assertEqual(r["labels"], [0, 0, D.UNCERTAIN, D.UNCERTAIN])
        self.assertFalse(r["separation_reliable"])
        self.assertTrue(r["warning"])
        self.assertEqual(r["cluster_status"], ["confirmed"])
        self.assertEqual(D.cluster([D.Seg(120, 2, 500)])["cluster_status"], ["tentative"])

    def test_seg_from_pcm_gates(self):
        import diarize as D, synthvoice as sv
        rng = np.random.default_rng(3)
        sp = sv.make_speaker("male", rng, f0=110.0)
        good = D.seg_from_pcm(sv.utterance(sp, rng, 3.0), 0, 3.0)
        self.assertTrue(good.ok and good.f0)
        noisy = D.seg_from_pcm(sv.utterance(sp, rng, 3.0, noise_db=-8.0), 0, 3.0)
        self.assertFalse(noisy.ok)
        short = D.seg_from_pcm(sv.utterance(sp, rng, 0.6), 0, 0.6)
        self.assertFalse(short.ok)


if __name__ == "__main__":
    unittest.main()
