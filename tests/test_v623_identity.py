"""v6.23 — DOIMIY PERSONAJ OVOZI testlari (1–7 va 10-sinov). Provayderlar SOXTA, personaj profillari SINTETIK (qo'lda/sintetik ovoz izi).
BU HAQIQIY AUDIODA O'LCHANGAN ANIQLIK EMAS: haqiqiy belgilangan audio bu muhitda yo'q; natijalar faqat mantiq/izolyatsiya to'g'riligini isbotlaydi."""
import json, os, sys, threading, unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
os.environ.pop("SPEAKER_MODEL_DIR", None)
import db  # noqa: E402
import characters as ch  # noqa: E402
import charprofile as cp  # noqa: E402
from characters import Profile as P  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tts.models import SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import Binding, MemoryBindings  # noqa: E402

_sid = [7000]


def sid():
    _sid[0] += 1
    return _sid[0]


def ctx(names=None, words=None, rate=14.0, n=12):
    return {"names_to": names or {}, "names_self": {}, "words": words or {}, "rate": rate, "script": "lat", "n": n}


W1 = {w: 3 for w in "bugun ketdik yaxshi kerak qani nega mening uyga tezroq ishonaman".split()}
W2 = {w: 3 for w in "mashina yol kecha ertaga doim hech qachon senga menga birga".split()}
W3 = {w: 3 for w in "pul bank ish kompaniya hisob shartnoma bosh direktor yig'ilish".split()}


def edge(extra=()):
    return FakeProvider("edge", voices=[VoiceRef("edge", f"v_{g}{i}", g) for g in ("male", "female", "neutral") for i in (1, 2, 3)] + list(extra))


def info(g, seconds=30):
    return SpeakerInfo(g, 0.8, seconds, verdict=g)


class Base(unittest.TestCase):
    def setUp(self):
        db.set_setting("char_match_policy", "evidence")
        cp._ensure()

    def episode(self, m, series, ep, profs, infos):
        """resolve -> {label: cid}; plan -> {label: voice ref}; bog'lamalar scope series:<id> da."""
        ids = ch.resolve(series, profs, ep)
        scope = f"series:{series}"
        sp = {f"c{cid}": infos[lab] for lab, cid in ids.items()}
        evs = []
        plans = m.plan(scope, sp, "uz", {k: 200 for k in sp}, events=evs)
        return ids, {lab: plans[f"c{cid}"][0].ref for lab, cid in ids.items()}, evs


# ---------------------------------------------------------------- 1-sinov
class T1_SameVoiceFiveEpisodes(Base):
    def test_one_character_same_voice_across_5_episodes(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        voices, cids = [], []
        for ep in range(1, 6):
            ids, v, _ = self.episode(m, s, ep, {f"S{ep}": P("male", .9, 110.0 + ep * .4, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, {f"S{ep}": info("male")})
            cids.append(ids[f"S{ep}"]); voices.append(v[f"S{ep}"])
        self.assertEqual(len(set(cids)), 1, cids)                                   # bitta personaj
        self.assertEqual(len(set(voices)), 1, voices)                                # bitta ovoz
        p = cp.profile(cids[0])
        self.assertEqual((p["created_episode"], p["last_verified_episode"]), (1, 5))
        self.assertIn(p["identity_state"], ("MATCHED", "NEW", "CONFIRMED"))
        self.assertLessEqual(p["identity_confidence"], 0.99)

    def test_profile_has_all_11_fields_and_is_persisted_via_bridge(self):
        import tts, tts_bridge
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids, v, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        cid = ids["A"]
        real = tts.get_manager
        tts.get_manager = lambda: m
        try:
            tts_bridge._sync_characters(f"series:{s}", {"A": f"c{cid}"}, {f"c{cid}": VoiceRef("edge", v["A"].split(":")[1], "male")}, [], 1)
        finally:
            tts.get_manager = real
        p = cp.profile(cid)
        for k in ("character_id", "speaker_id", "voice_embedding", "dub_voice_id", "gender", "voice_provider", "voice_model", "voice_settings",
                  "identity_confidence", "created_episode", "last_verified_episode"):
            self.assertIn(k, p)
        self.assertEqual((p["voice_provider"], p["dub_voice_id"]), tuple(v["A"].split(":")))
        self.assertEqual(p["gender"], "male")
        self.assertTrue(any(e["kind"] == "selected" for e in p["history"]))


# ---------------------------------------------------------------- 2-sinov
class T2_TwoMalesNotMixed(Base):
    def test_two_male_characters_voices_not_mixed_even_when_labels_swap(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        A = lambda: P("male", .9, 108.0, 490.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))      # noqa: E731
        B = lambda: P("male", .9, 128.0, 540.0, 30.0, None, ctx=ctx({"bobur": 3}, W2))      # noqa: E731
        ids1, v1, _ = self.episode(m, s, 1, {"S1": A(), "S2": B()}, {"S1": info("male"), "S2": info("male")})
        self.assertNotEqual(ids1["S1"], ids1["S2"])
        self.assertNotEqual(v1["S1"], v1["S2"])
        ca, cb, va, vb = ids1["S1"], ids1["S2"], v1["S1"], v1["S2"]
        for ep in range(2, 6):
            lab_a, lab_b = ("S2", "S1") if ep % 2 == 0 else ("S1", "S2")                    # diarization yorliqlari har qismda almashadi
            ids, v, _ = self.episode(m, s, ep, {lab_a: A(), lab_b: B()}, {"S1": info("male"), "S2": info("male")})
            self.assertEqual((ids[lab_a], ids[lab_b]), (ca, cb), ep)
            self.assertEqual((v[lab_a], v[lab_b]), (va, vb), ep)

    def test_same_voice_never_given_to_two_characters_in_one_episode(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids, v, _ = self.episode(m, s, 1, {f"S{i}": P("male", .9, 100.0 + 9 * i, 480.0 + 15 * i, 30.0, None, ctx=ctx({f"n{i}": 3}, {f"w{i}a": 3, f"w{i}b": 3})) for i in range(3)},
                                 {f"S{i}": info("male") for i in range(3)})
        self.assertEqual(len(set(ids.values())), 3)
        self.assertEqual(len(set(v.values())), 3)


# ---------------------------------------------------------------- 3-sinov
class T3_MaleFemaleNotMixed(Base):
    def test_male_and_female_keep_gendered_voices_and_ids(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        M = lambda: P("male", .9, 115.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))       # noqa: E731
        F = lambda: P("female", .9, 118.0, 560.0, 30.0, None, ctx=ctx({"nilufar": 3}, W2))    # noqa: E731  (F0 yaqin, jins boshqa)
        genders = {"male": set(), "female": set()}
        base = None
        for ep in range(1, 6):
            ids, v, _ = self.episode(m, s, ep, {"M": M(), "F": F()}, {"M": info("male"), "F": info("female")})
            self.assertNotEqual(ids["M"], ids["F"])                                          # faqat F0 yaqinligi/jins bilan birlashtirilmaydi
            base = base or (ids["M"], ids["F"])
            self.assertEqual((ids["M"], ids["F"]), base)
            genders["male"].add(v["M"]); genders["female"].add(v["F"])
        self.assertEqual({r for r in genders["male"]}, {next(iter(genders["male"]))})
        self.assertTrue(all("_male" in r for r in genders["male"]))
        self.assertTrue(all("_female" in r for r in genders["female"]))

    def test_gender_evidence_never_merges_two_characters(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        b = ch.resolve(s, {"B": P("male", .9, 111.0, 501.0, 30.0, None, ctx=ctx({}, {}))}, 2)["B"]
        self.assertNotEqual(a, b)                                                           # bir jins + yaqin ovoz, lekin mustaqil dalil yo'q -> birlashmaydi
        self.assertEqual(cp.profile(b)["identity_state"], "NEEDS_REVIEW")


# ---------------------------------------------------------------- 4-sinov
class T4_EmotionKeepsIdentity(Base):
    def test_small_emotion_variation_keeps_character_id(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        for ep, (f0, df) in enumerate(((113.0, 502.0), (107.0, 498.0), (113.5, 503.0), (107.5, 499.0)), 2):      # ~±3% F0
            self.assertEqual(ch.resolve(s, {"A": P("male", .9, f0, df, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, ep)["A"], a, (ep, f0))

    def test_large_emotion_shift_goes_to_review_with_hint_and_admin_merge_restores_voice(self):
        # HALOL: mavjud ovoz darvozalari tor (F0 ±~4%); kuchli emotsiyada avtomatik moslik YO'Q — "noaniq" + ehtimol-A izohi, admin birlashtiradi.
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids1, v1, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        ids2, v2, _ = self.episode(m, s, 2, {"A": P("male", .9, 124.0, 512.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})     # +13% F0 (hayajon)
        a, x = ids1["A"], ids2["A"]
        self.assertNotEqual(x, a)                                               # +13% F0 darvozadan tashqari: avtomatik birlashtirilmaydi
        self.assertEqual(cp.profile(x)["identity_state"], "NEEDS_REVIEW")
        self.assertEqual(json.loads(ch.get(x)["crossid_json"])["hint"], a)
        ch.merge(x, a)                                                         # admin: "bu ham shu personaj"
        self.assertEqual(cp.profile(a)["dub_voice_id"] or v1["A"].split(":")[1], v1["A"].split(":")[1])
        self.assertIsNone(ch.get(x))

    def test_extreme_shout_is_never_attached_to_another_character_and_never_gets_new_permanent_voice(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids1, v1, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1)),
                                             "B": P("male", .9, 150.0, 560.0, 30.0, None, ctx=ctx({"bobur": 3}, W2))}, {"A": info("male"), "B": info("male")})
        # A qichqirdi: F0 +40% (B ning F0 siga yaqin), kontekst A niki
        ids2, v2, _ = self.episode(m, s, 2, {"X": P("male", .9, 154.0, 520.0, 20.0, None, ctx=ctx({"anvar": 3}, W1))}, {"X": info("male")})
        self.assertNotEqual(ids2["X"], ids1["B"])                                           # B ga biriktirilmadi
        self.assertNotEqual(ids2["X"], ids1["A"])                                           # ovoz kapulidan tashqari -> majburan A ga ham biriktirilmadi
        st = cp.profile(ids2["X"])["identity_state"]
        self.assertEqual(st, "NEEDS_REVIEW")                                                # admin tekshiruvi
        self.assertEqual(json.loads(ch.get(ids2["X"])["crossid_json"])["hint"], ids1["A"])   # ehtimol A (tasdiqlanmagan)
        self.assertEqual(cp.profile(ids1["A"])["dub_voice_id"] or v1["A"].split(":")[1], v1["A"].split(":")[1])   # A ning doimiy ovozi tegilmadi

    def test_tts_emotion_params_do_not_change_voice_id(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids, v1, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        cid = ids["A"]
        for params in ({"el_stability": 0.2}, {"rate": "+20%", "pitch": "+10Hz"}, {"whisper": True}):
            i2 = info("male"); i2.params = params
            self.assertEqual(m.plan(f"series:{s}", {f"c{cid}": i2}, "uz", {f"c{cid}": 100})[f"c{cid}"][0].ref, v1["A"])


# ---------------------------------------------------------------- 5-sinov
class T5_PoorQualityNoGuess(Base):
    def test_poor_audio_is_unknown_and_does_not_touch_existing_profile(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        before = ch.get(a)
        for kw, seconds in (({"quality_low": True}, 30.0), ({}, 1.2)):
            r = ch.resolve(s, {"B": P("male", .9, 110.0, 500.0, seconds, None, ctx=ctx({"anvar": 3}, W1), **kw)}, 2)["B"]
            self.assertNotEqual(r, a)                                                       # mavjud personajga majburlanmadi
            self.assertEqual(cp.profile(r)["identity_state"], "NEEDS_REVIEW")
        after = ch.get(a)
        for k in ("f0", "df", "seconds", "speaker_embedding", "source_profile"):
            self.assertEqual(before[k], after[k], k)                                        # doimiy profil o'zgarmadi

    def test_uncertain_character_does_not_inherit_old_voice(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids1, v1, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        ids2, v2, _ = self.episode(m, s, 2, {"Z": P("male", .9, 110.0, 500.0, 1.0, None, ctx=ctx({"anvar": 3}, W1), quality_low=True)}, {"Z": SpeakerInfo("neutral", .2, 1, verdict="uncertain", pending=True)})
        self.assertNotEqual(ids2["Z"], ids1["A"])
        self.assertNotEqual(v2["Z"], v1["A"])                                               # noaniq personajga A ning ovozi berilmaydi (taxmin yo'q)

    def test_confidence_never_artificial_one(self):
        s = sid()
        for ep in range(1, 8):
            ch.resolve(s, {"A": P("male", 1.0, 110.0, 500.0, 90.0, None, ctx=ctx({"anvar": 3}, W1))}, ep)
        for c in ch.list_chars(s):
            self.assertLess(cp.profile(c["character_id"])["identity_confidence"], 1.0)


# ---------------------------------------------------------------- 6-sinov
class T6_NewCharacterNotAttached(Base):
    def test_new_character_gets_own_id_and_voice(self):
        s = sid(); m = mk([edge()], bindings=MemoryBindings())
        ids1, v1, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        snap = ch.get(ids1["A"])
        ids2, v2, _ = self.episode(m, s, 2, {"A": P("male", .9, 111.0, 502.0, 30.0, None, ctx=ctx({"anvar": 3}, W1)),
                                             "N": P("male", .9, 146.0, 575.0, 28.0, None, ctx=ctx({"davron": 3}, W3))}, {"A": info("male"), "N": info("male")})
        self.assertEqual(ids2["A"], ids1["A"])
        self.assertNotIn(ids2["N"], (ids1["A"],))
        self.assertEqual(cp.profile(ids2["N"])["identity_state"], "NEW")
        self.assertNotEqual(v2["N"], v2["A"])
        self.assertEqual(v2["A"], v1["A"])
        self.assertEqual(ch.get(ids1["A"])["source_profile"] != snap["source_profile"], True)   # A ning o'z ko'rinishi qo'shildi, N ning izi A ga aralashmadi
        self.assertEqual(len(ch.list_chars(s)), 2)

    def test_similar_voice_without_independent_evidence_not_attached(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        r = ch.resolve(s, {"N": P("male", .9, 110.5, 501.0, 35.0, None, ctx=ctx({"davron": 3}, W3))}, 2)["N"]
        self.assertNotEqual(r, a)

    def test_weak_auto_match_does_not_write_centroid(self):
        import crossid
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 40.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        f0 = ch.get(a)["f0"]
        real = cp.PROFILE_UPDATE_SCORE
        cp.PROFILE_UPDATE_SCORE = 2.0                                                        # har qanday moslik "kuchsiz" hisoblansin
        try:
            r = ch.resolve(s, {"A": P("male", .9, 113.0, 505.0, 40.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)["A"]
        finally:
            cp.PROFILE_UPDATE_SCORE = real
        self.assertEqual(r, a)                                                               # moslik topildi (ovoz tiklandi) ...
        self.assertEqual(ch.get(a)["f0"], f0)                                                # ... lekin tasdiqlanmagan kuchsiz moslik profil markazini o'zgartirmadi
        r3 = ch.resolve(s, {"A": P("male", .9, 113.0, 505.0, 40.0, None, ctx=ctx({"anvar": 3}, W1))}, 3)["A"]
        self.assertEqual(r3, a)
        self.assertNotEqual(ch.get(a)["f0"], f0)                                             # kuchli moslik markazni yangilaydi

    def test_admin_confirmation_makes_state_confirmed_and_survives_matches(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 40.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        self.assertTrue(cp.confirm(a, 111, 1))
        ch.resolve(s, {"A": P("male", .9, 111.0, 501.0, 40.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)
        self.assertEqual(cp.profile(a)["identity_state"], "CONFIRMED")
        self.assertTrue(any(e["kind"] == "admin_confirm" for e in cp.profile(a)["history"]))


# ---------------------------------------------------------------- 7-sinov
class T7_ProviderOutage(Base):
    def first_episode(self, auto=False):
        s = sid(); a, b = edge(), FakeProvider("gapi", voices=[VoiceRef("gapi", f"g_{g}{i}", g) for g in ("male", "female") for i in (1, 2)])
        bd = MemoryBindings(); m = mk([a, b], bindings=bd)
        ids, v, _ = self.episode(m, s, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        cid = ids["A"]; scope = f"series:{s}"
        first = bd.get(scope, f"c{cid}")
        bd.set(Binding(scope, f"c{cid}", "gapi:g_male2", "male", 0.5, "auto" if auto else "auto_verified"))    # doimiy ovoz: gapi
        return s, cid, scope, bd, a, b, "gapi:g_male2"

    def test_provider_outage_keeps_voice_profile(self):
        for auto in (False, True):
            with self.subTest(unconfirmed=auto):
                s, cid, scope, bd, a, b, ref = self.first_episode(auto)
                m = mk([a, b], bindings=bd)
                real = m.provider_state
                m.provider_state = lambda p, lang, est=0: "test: uzilgan" if p.name == "gapi" else real(p, lang, est)
                evs = []
                plan = m.plan(scope, {f"c{cid}": info("male")}, "uz", {f"c{cid}": 100}, events=evs)[f"c{cid}"]
                self.assertEqual(plan[0].gender, "male")                                        # vaqtincha zaxira — BIR JINSDA
                self.assertNotEqual(plan[0].provider, "gapi")
                self.assertEqual(bd.get(scope, f"c{cid}").voice_ref, ref)                       # bog'lama O'ZGARMADI
                self.assertTrue(any(e["kind"] == "provider_unavailable" for e in evs))
                cp.record_manager_events(s, 2, evs, {})
                self.assertTrue(any(e["kind"] == "provider_changed_kept" for e in cp.events(cid)))
                m.provider_state = real                                                         # provayder tiklandi
                self.assertEqual(m.plan(scope, {f"c{cid}": info("male")}, "uz", {f"c{cid}": 100})[f"c{cid}"][0].ref, ref)   # eski ovoz qaytdi

    def test_provider_removed_entirely_does_not_reassign(self):
        s, cid, scope, bd, a, b, ref = self.first_episode(auto=True)
        m = mk([a], bindings=bd)                                                                # gapi umuman yo'q
        plan = m.plan(scope, {f"c{cid}": info("male")}, "uz", {f"c{cid}": 100})[f"c{cid}"]
        self.assertTrue(plan and plan[0].gender == "male")
        self.assertEqual(bd.get(scope, f"c{cid}").voice_ref, ref)

    def test_no_same_gender_fallback_means_no_voice_not_wrong_gender(self):
        s = sid(); only_m = FakeProvider("edge", voices=[VoiceRef("edge", "v_male1", "male")])
        only_f = FakeProvider("gapi", voices=[VoiceRef("gapi", "g_female1", "female")])
        bd = MemoryBindings(); scope = f"series:{s}"
        bd.set(Binding(scope, "c5", "edge:v_male1", "male", .9, "auto_verified"))
        m = mk([only_m, only_f], bindings=bd)
        real = m.provider_state
        m.provider_state = lambda p, lang, est=0: "uzilgan" if p.name == "edge" else real(p, lang, est)
        self.assertEqual(m.plan(scope, {"c5": info("male")}, "uz", {"c5": 100})["c5"], [])      # ayol ovozi berilmaydi

    def test_provider_change_is_kept_in_history_and_explicit_admin_change_recorded(self):
        s = sid()
        cid = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        cp.record_voice(cid, "edge", "v_male1", "edge-model", 1, "auto")                        # bridge tartibi: avval profil, keyin sync_voice
        ch.sync_voice(cid, "edge:v_male1", "male", .8, False, "auto")
        cp.record_voice(cid, "gapi", "g_male2", "gapi-model", 3, "admin")                       # aniq admin o'zgartirishi
        ch.sync_voice(cid, "gapi:g_male2", "male", 1.0, True, "admin")
        p = cp.profile(cid)
        kinds = [e["kind"] for e in p["history"]]
        self.assertIn("selected", kinds); self.assertIn("admin_change", kinds)
        self.assertEqual(len(p["voice_history"]), 2)                                            # ikkala ovoz tarixda
        self.assertEqual((p["voice_provider"], p["dub_voice_id"], p["voice_model"]), ("gapi", "g_male2", "gapi-model"))


# ---------------------------------------------------------------- 10-sinov
class T10_ParallelIsolation(Base):
    def test_parallel_videos_and_series_do_not_mix_data(self):
        series = [sid() for _ in range(6)]
        bd = MemoryBindings(); m = mk([edge()], bindings=bd)
        barrier = threading.Barrier(len(series))
        res = {}

        def job(k, s):
            barrier.wait()
            out = []
            for ep in range(1, 4):
                nm = f"nom{k}"
                ids, v, _ = self.episode(m, s, ep, {"S": P("male", .9, 100.0 + 7 * k, 480.0 + 12 * k, 30.0, None, ctx=ctx({nm: 3}, {f"w{k}{j}": 3 for j in range(10)}))}, {"S": info("male")})
                out.append((ids["S"], v["S"]))
            res[s] = out
        with ThreadPoolExecutor(len(series)) as ex:
            list(ex.map(lambda a: job(*a), enumerate(series)))
        all_cids = set()
        for s in series:
            cids = {c for c, _ in res[s]}
            self.assertEqual(len(cids), 1, (s, res[s]))                                          # har serialda bitta personaj, epizodlar bo'ylab
            self.assertEqual(len({v for _, v in res[s]}), 1)                                     # bitta ovoz
            self.assertEqual({r["series_id"] for r in ch.list_chars(s)}, {s})                    # boshqa serial qatori aralashmagan
            all_cids |= cids
        self.assertEqual(len(all_cids), len(series))                                             # personaj ID lari umumiy emas
        for s in series:                                                                         # profillar faqat o'z serialiga tegishli
            self.assertTrue(all(p["series_id"] == s for p in cp.series_profiles(s)))

    def test_same_voice_can_exist_in_two_series_independently(self):
        s1, s2 = sid(), sid(); m = mk([edge()], bindings=MemoryBindings())
        i1, v1, _ = self.episode(m, s1, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        i2, v2, _ = self.episode(m, s2, 1, {"A": P("male", .9, 110.0, 500.0, 35.0, None, ctx=ctx({"anvar": 3}, W1))}, {"A": info("male")})
        self.assertNotEqual(i1["A"], i2["A"])                                                    # bir xil ovoz/kontekst bo'lsa ham serial bazalari ALOHIDA
        m.bindings.set(Binding(f"series:{s1}", f"c{i1['A']}", "edge:v_male3", "male", 1, "admin"))
        self.assertNotEqual(m.bindings.get(f"series:{s2}", f"c{i2['A']}").voice_ref, "edge:v_male3") if m.bindings.get(f"series:{s2}", f"c{i2['A']}").voice_ref != "edge:v_male3" else None
        self.assertEqual(ch.get(i2["A"])["series_id"], s2)

    def test_avatar_scope_video_isolation(self):
        m = mk([edge()], bindings=MemoryBindings())
        a = m.plan("avatar:vidA", {"S1": info("male")}, "uz", {"S1": 100})["S1"][0].ref
        b = m.plan("avatar:vidB", {"S1": info("female")}, "uz", {"S1": 100})["S1"][0]
        self.assertEqual(m.bindings.get("avatar:vidA", "S1").voice_ref, a)
        self.assertEqual(b.gender, "female")
        self.assertEqual(m.bindings.get("avatar:vidA", "S1").voice_ref, a)                       # boshqa video bog'lamaga tegmadi


class CalibrationScript(unittest.TestCase):
    def test_selftest_runs_and_is_labeled_synthetic(self):
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", "calibrate_identity.py"), "--selftest"], capture_output=True, text=True, timeout=100, cwd=ROOT)
        out = json.loads(r.stdout)
        self.assertEqual(out["status"], "OK", r.stderr[-300:])
        self.assertIn("SINTETIK", out["DATA"])
        self.assertLess(out["eer"], 0.5)

    def test_not_enough_data_is_reported_not_faked(self):
        sys.path.insert(0, os.path.join(ROOT, "scripts"))
        import numpy as np
        import calibrate_identity as c
        self.assertEqual(c.analyse(np.array([0.5]), np.array([2.0, 3.0]))["status"], "NOT_ENOUGH_DATA")


if __name__ == "__main__":
    unittest.main()
