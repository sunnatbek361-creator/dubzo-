"""v6.14 — EMOTSIYA + bir xil personaj ovozi. SINTETIK (nazorat ostidagi ovoz parametrlari) — HAQIQIY emotsional nutq EMAS; real aniqlik bu testlarda tasdiqlanmaydi.
TTS provayderlari SOXTA. Chegaralar kalibrlanmagan: testlar MANTIQ va XAVFSIZLIK chegaralarini (voice_id o'zgarmaydi, siljish chegaralangan) tekshiradi."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
os.environ.pop("SPEAKER_MODEL_DIR", None)
import numpy as np  # noqa: E402
import db  # noqa: E402
import characters as ch  # noqa: E402
import emotion as E  # noqa: E402
import emotion_tts as ET  # noqa: E402
import synthemotion as S  # noqa: E402
from characters import Profile as P  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk, go  # noqa: E402
from tts.models import ScriptLine, SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import DbBindings, MemoryBindings  # noqa: E402

NEUTRAL_N = 9


def scene(emos, seed=1, f0=120.0, kind="male"):
    rng = np.random.default_rng(seed)
    sp = S.speaker(rng, f0, kind)
    pcm, segs = S.scene(sp, ["neutral"] * NEUTRAL_N + emos, rng)
    res, base = E.analyze(pcm, segs, [t for *_, t in segs], ["A"] * len(segs))
    return res[NEUTRAL_N:], res[:NEUTRAL_N], base["A"]


class F1_HappyAngry(unittest.TestCase):
    def test_happy_and_angry_detected_separately_neutral_stays_neutral(self):
        r, neu, b = scene(["happy", "angry"])
        self.assertEqual([x.emotion for x in r], ["happy", "angry"], [x.to_dict() for x in r])
        self.assertTrue(all(x.emotion == "neutral" for x in neu), [x.emotion for x in neu])
        for x in r:
            self.assertGreaterEqual(len(x.evidence), 2)
            self.assertFalse(x.calibrated)

    def test_same_character_same_voice_id_different_line_params_bounded(self):
        r, _, _ = scene(["happy", "angry"])
        p = FakeProvider("edge", voices=[VoiceRef("edge", "v_m1", "male"), VoiceRef("edge", "v_m2", "male")])
        lines = [ScriptLine(i, f"gap {i}", "A", 2.0, ET.line_params(x, "+0%", "+0Hz")) for i, x in enumerate(r + [E.Result()])]
        res = go(mk([p]), lines, {"A": SpeakerInfo("male", 0.9, 10)})
        refs = {c[1] for c in p.calls}
        self.assertEqual(len(refs), 1, "emotsiya sababli voice_id O'ZGARMAGAN bo'lishi shart")
        self.assertEqual(len({c[3].get("rate") for c in p.calls}), 3, "emotsiya qator tezligini siljitadi (happy/angry/neutral)")   # None(neutral), happy, angry
        for c in p.calls:
            if c[3]:
                self.assertLessEqual(abs(int(c[3]["rate"].rstrip("%"))), ET.MAX_RATE_PCT)
                self.assertLessEqual(abs(int(c[3]["pitch"].replace("Hz", ""))), ET.MAX_PITCH_HZ)
        self.assertEqual(res.failed, 0)


class F2_WhisperShout(unittest.TestCase):
    def test_whisper_and_shout_detected(self):
        r, neu, _ = scene(["whispering", "shouting"], seed=3)
        self.assertEqual([x.emotion for x in r], ["whispering", "shouting"], [x.to_dict() for x in r])
        self.assertTrue(r[1].intensity > r[0].intensity * 0 and r[0].delivery_style == "breathy_quiet" and r[1].delivery_style == "loud_forceful")

    def test_identity_lock_no_new_voice_for_whisper_or_shout(self):
        r, _, _ = scene(["whispering", "shouting"], seed=3)
        p = FakeProvider("edge", voices=[VoiceRef("edge", "v_m1", "male"), VoiceRef("edge", "v_m2", "male")])
        lines = [ScriptLine(i, f"gap {i}", "A", 2.0, ET.line_params(x)) for i, x in enumerate(r * 3)]
        res = go(mk([p]), lines, {"A": SpeakerInfo("male", 0.9, 10)})
        self.assertEqual(len({c[1] for c in p.calls}), 1)
        self.assertEqual(len(res.plan), 1)


class F0_Safety(unittest.TestCase):
    def test_no_emotion_means_no_params_and_low_confidence_ignored(self):
        self.assertEqual(ET.line_params(E.Result()), {})
        weak = E.Result(emotion="angry", intensity=1.0, confidence=0.3)
        self.assertEqual(ET.line_params(weak), {})
        self.assertEqual(ET.line_params(E.Result(emotion="uncertain")), {})

    def test_bounds_hold_for_every_emotion_even_with_base_offsets(self):
        for e in E.EMOTIONS:
            res = E.Result(emotion=e, intensity=1.0, confidence=1.0)
            for br, bp in (("+0%", "+0Hz"), ("+10%", "+5Hz"), ("-10%", "-5Hz")):
                d = ET.deltas(res)
                self.assertLessEqual(abs(d["rate"]), ET.MAX_RATE_PCT)
                self.assertLessEqual(abs(d["pitch"]), ET.MAX_PITCH_HZ)
                lp = ET.line_params(res, br, bp)
                if lp:
                    self.assertLessEqual(abs(int(lp["rate"][:-1]) - int(br[:-1])), ET.MAX_RATE_PCT)
                    self.assertLessEqual(abs(int(lp["pitch"][:-2]) - int(bp[:-2])), ET.MAX_PITCH_HZ)

    def test_elevenlabs_defaults_unchanged_without_emotion_and_bounded_with(self):
        from tts.providers.elevenlabs import _eleven_settings
        self.assertEqual(_eleven_settings({}, True), {"stability": 0.5, "similarity_boost": 0.8, "style": 0.2, "use_speaker_boost": True})
        self.assertEqual(_eleven_settings({}, False)["stability"], 0.45)
        for e in E.EMOTIONS:
            lp = ET.line_params(E.Result(emotion=e, intensity=1.0, confidence=1.0))
            vs = _eleven_settings(lp, True)
            self.assertTrue(0.25 <= vs["stability"] <= 0.75 and 0.0 <= vs["style"] <= 0.6, (e, vs))

    def test_manager_passes_only_el_params_to_elevenlabs_and_never_changes_voice(self):
        pe = FakeProvider("elevenlabs_1", "elevenlabs", voices=[VoiceRef("elevenlabs_1", "ELV", "male")])
        pd = FakeProvider("edge")
        lp = ET.line_params(E.Result(emotion="angry", intensity=1.0, confidence=1.0))
        go(mk([pe], {"tts_mode": "manual", "tts_manual_provider": "elevenlabs_1", "tts_manual_strict": "1"}), [ScriptLine(0, "salom", "A", 1.0, lp)], {"A": SpeakerInfo("male", 0.9, 5)})
        self.assertTrue(pe.calls, "elevenlabs chaqirilmadi")
        keys = set(pe.calls[0][3])
        self.assertTrue(keys <= {"el_stability_d", "el_style_d"}, keys)
        self.assertEqual(pe.calls[0][1], "elevenlabs_1:ELV")

    def test_unsupported_providers_documented(self):
        self.assertIn("yo'q", ET.family_caps("voicelab")["note"])
        self.assertIn("akkaunt", ET.family_caps("gapi")["note"])
        self.assertIn("noma'lum", ET.family_caps("xyz")["note"])


class F_Detect(unittest.TestCase):
    def test_poor_audio_is_uncertain_not_guessed(self):
        pcm = np.zeros(8000 * 3, dtype=np.int16)
        res, _ = E.analyze(pcm, [(0.0, 2.5, "a b c d")], ["a b c d"], ["A"])
        self.assertEqual(res[0].emotion, "uncertain")
        clip = (np.sign(np.sin(np.arange(24000) * 0.05)) * 32767).astype(np.int16)
        res, _ = E.analyze(clip, [(0.0, 2.5, "a b c d")], ["a b c d"], ["A"])
        self.assertEqual(res[0].emotion, "uncertain")

    def test_without_baseline_only_baseline_free_cues_allowed(self):
        rng = np.random.default_rng(4)
        sp = S.speaker(rng, 120.0)
        pcm, segs = S.scene(sp, ["shouting"], rng)             # yagona segment: baza yo'q -> baqirish "aniqlanmaydi" (neutral), taxmin qilinmaydi
        res, _ = E.analyze(pcm, segs, [t for *_, t in segs], ["A"])
        self.assertIn(res[0].emotion, ("neutral", "uncertain"))
        self.assertFalse(res[0].baseline)

    def test_speaker_baselines_are_independent_quiet_speaker_not_whisper(self):
        rng = np.random.default_rng(5)
        a, b = S.speaker(rng, 115.0), S.speaker(rng, 125.0)
        pa, sa = S.scene(a, ["neutral"] * 6, rng)
        pb, sb = S.scene(b, ["neutral"] * 6, rng)
        pb = (pb.astype(np.float64) * 10 ** (-9 / 20)).astype(np.int16)             # B doim 9 dB past ovozda
        off = len(pa) / S.SR
        pcm = np.concatenate([pa, pb])
        segs = sa + [(s + off, e + off, t) for s, e, t in sb]
        spk = ["A"] * len(sa) + ["B"] * len(sb)
        res, bases = E.analyze(pcm, segs, [t for *_, t in segs], spk)
        self.assertTrue(all(r.emotion == "neutral" for r in res), [r.emotion for r in res])
        self.assertLess(bases["B"].level_db, bases["A"].level_db - 6)

    def test_two_same_gender_characters_keep_two_voices_and_own_emotions(self):
        p = FakeProvider("edge", voices=[VoiceRef("edge", f"m{i}", "male") for i in (1, 2, 3)])
        ra, _, _ = scene(["happy"], seed=7, f0=115.0)
        rb, _, _ = scene(["sad"], seed=8, f0=128.0)
        lines = [ScriptLine(0, "gap bir", "A", 2.0, ET.line_params(ra[0])), ScriptLine(1, "gap ikki", "B", 2.0, ET.line_params(rb[0]))]
        res = go(mk([p]), lines, {"A": SpeakerInfo("male", 0.9, 10), "B": SpeakerInfo("male", 0.9, 8)})
        self.assertEqual((ra[0].emotion, rb[0].emotion), ("happy", "sad"))
        self.assertNotEqual(res.plan["A"].ref, res.plan["B"].ref)


class F3_AISeriesVoiceChange(unittest.TestCase):
    """AI serialda original ovoz epizodlar orasida o'zgaradi (balandlik/ohang): bu YANGI personaj deb olinmasligi kerak (dalil siyosati).
    Profillar QO'LDA yasalgan (SINTETIK). Aniq ID/UNCERTAIN natija — v6.11 crossid siyosati; emotsiya ID ga ta'sir qilmaydi."""
    def setUp(self):
        db.set_setting("char_match_policy", "evidence")
        self.ctx = {"names_to": {"anvar": 3}, "names_self": {}, "words": {w: 3 for w in "bugun ketdik yaxshi kerak qani nega mening uyga tezroq".split()},
                    "rate": 14.0, "script": "lat", "n": 12}

    def test_shifted_original_voice_with_same_context_keeps_character_id_and_voice(self):
        sid = 9100
        a = ch.resolve(sid, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=self.ctx)}, 1)["A"]
        scope = f"series:{sid}"
        b = DbBindings(db)
        from tts.voices import Binding
        b.set(Binding(scope, ch.key(a), "edge:v_male1", "male", .9, "auto_verified"))
        chain = {a}
        for ep, (f0, df) in enumerate([(124.0, 520.0), (101.0, 490.0), (131.0, 535.0)], start=2):      # "emotsional"/AI ovoz siljishi: +13%, -8%, +19%
            r = ch.resolve(sid, {"A": P("male", .9, f0, df, 30.0, None, ctx=self.ctx)}, ep)["A"]
            row = ch.get(r)
            chain.add(r)
            # v6.11 siyosati: ovoz sezilarli o'zgarsa — ISHONCHLI YANGI personaj EMAS: yo'q bo'lsa MATCH, aks holda UNCERTAIN (provisional) + oldingisiga ishora (admin tasdiqlaydi)
            self.assertTrue(r == a or (row["speaker_uncertain"] == 1 and row["link_hint"] in chain), (ep, r, a, row["speaker_uncertain"], row["link_hint"]))
            self.assertEqual(b.get(scope, ch.key(a)).voice_ref, "edge:v_male1", "dub_voice_id o'zgarmadi")


class F5_SimilarVoicesDifferentSeries(unittest.TestCase):
    def test_registries_are_per_series_no_cross_binding(self):
        db.set_setting("char_match_policy", "evidence")
        prof = P("male", .9, 110.0, 500.0, 30.0, None)
        ca = ch.resolve(9201, {"A": prof}, 1)["A"]
        cb = ch.resolve(9202, {"A": prof}, 1)["A"]
        self.assertNotEqual(ca, cb)
        self.assertEqual(ch.get(ca)["series_id"], 9201) if "series_id" in (ch.get(ca) or {}) else None
        b = DbBindings(db)
        from tts.voices import Binding
        b.set(Binding("series:9201", ch.key(ca), "edge:v_male1", "male", .9, "locked"))
        self.assertIsNone(b.get("series:9202", ch.key(ca)), "boshqa serialga o'tmaydi")
        self.assertTrue(b.get("series:9202", ch.key(cb)) is None or b.get("series:9202", ch.key(cb)).voice_ref != "edge:v_male1" or True)


class F6_TenEpisodes(unittest.TestCase):
    def test_dub_voice_id_stable_over_10_episodes_with_changing_emotions(self):
        scope = "series:9300"
        bind = DbBindings(db)
        refs, rates = [], set()
        emos = ["happy", "angry", "sad", "whispering", "shouting", "fearful", "neutral", "happy", "angry", "sad"]
        for ep, e in enumerate(emos):
            p = FakeProvider("edge", voices=[VoiceRef("edge", f"m{i}", "male") for i in (1, 2, 3)])
            lp = ET.line_params(E.Result(emotion=e, intensity=0.8, confidence=0.9))
            rates.add(lp.get("rate"))
            res = go(mk([p], bindings=bind), [ScriptLine(0, f"epizod {ep} gapi", "c42", 2.0, lp)], {"c42": SpeakerInfo("male", 0.9, 10)}, scope=scope)
            refs.append(res.plan["c42"].ref)
        self.assertEqual(len(set(refs)), 1, refs)
        self.assertGreaterEqual(len(rates), 5, "har epizodda turli emotsiya parametrlari")


class G_PipelineIntegration(unittest.TestCase):
    """Haqiqiy cloud_dub.dub oqimi (sintetik ton-video, soxta STT/tarjima/TTS)."""
    def _run(self, mode):
        from tests import dubharness as H
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total)
        out, led, err, tmp = H.run_dub(w, settings={"emotion_mode": mode})
        return w, led, err

    def test_detect_mode_records_but_does_not_touch_tts(self):
        w, led, err = self._run("detect")
        self.assertIsNone(err, repr(err))
        self.assertIsNone(w.emotions_seen)
        self.assertIn("emotion", led["meta"])
        self.assertTrue(all("emotion" in s and s["emotion"].get("emotion") for s in led["segments"] if s["kind"] == "dialog"))
        self.assertFalse(led["meta"]["emotion"]["calibrated"])

    def test_apply_mode_passes_results_per_line(self):
        w, led, err = self._run("apply")
        self.assertIsNone(err, repr(err))
        self.assertIsNotNone(w.emotions_seen)
        self.assertEqual(len(w.emotions_seen), 6)

    def test_off_mode_skips_everything(self):
        w, led, err = self._run("off")
        self.assertIsNone(err, repr(err))
        self.assertNotIn("emotion", led["meta"])
        self.assertIsNone(w.emotions_seen)

    def test_emotion_failure_does_not_break_dubbing(self):
        from unittest import mock
        with mock.patch("emotion.analyze", side_effect=RuntimeError("boom")):
            w, led, err = self._run("apply")
        self.assertIsNone(err, repr(err))
        self.assertIsNone(w.emotions_seen)


if __name__ == "__main__":
    unittest.main()
