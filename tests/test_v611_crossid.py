"""v6.11: videolar aro identifikatsiya (crossid + characters.resolve evidence). PROFILLAR QO'LDA YASALGAN (SINTETIK) — haqiqiy audio EMAS."""
import json, os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
os.environ.pop("SPEAKER_MODEL_DIR", None)
import db  # noqa: E402
import characters as ch  # noqa: E402
import crossid as X  # noqa: E402
from characters import Profile as P  # noqa: E402


def ctx(names=None, words=None, rate=14.0, script="lat", n=12):
    return {"names_to": names or {}, "names_self": {}, "words": words or {}, "rate": rate, "script": script, "n": n}


W1 = {w: 3 for w in "bugun ketdik yaxshi kerak qani nega mening uyga tezroq ishonaman".split()}
W2 = {w: 3 for w in "mashina yol kecha ertaga doim hech qachon senga menga birga".split()}
_sid = [500]


def sid():
    _sid[0] += 1
    return _sid[0]


def setup_policy(p="evidence"):
    db.set_setting("char_match_policy", p)


class DecideTests(unittest.TestCase):
    def setUp(self):
        setup_policy("evidence")

    def first(self, s, f0=110.0, df=500.0, c=None, seconds=30.0, ep=1):
        ch.resolve(s, {"A": P("male", .9, f0, df, seconds, None, ctx=c)}, ep)
        return ch.list_chars(s)[0]["character_id"]

    def test_voice_only_never_merges(self):
        s = sid(); a = self.first(s, c=ctx({"anvar": 3}, W1))
        r = ch.resolve(s, {"B": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({}, {}))}, 2)["B"]      # ovoz aynan bir xil, kontekst yo'q
        self.assertNotEqual(r, a)
        row = ch.get(r); self.assertEqual(row["speaker_uncertain"], 1); self.assertEqual(row["link_hint"], a)
        self.assertIn("ehtimol", row["note"])

    def test_voice_plus_context_matches(self):
        s = sid(); a = self.first(s, c=ctx({"anvar": 3}, W1))
        r = ch.resolve(s, {"B": P("male", .9, 111.0, 503.0, 30.0, None, ctx=ctx({"anvar": 2}, W1))}, 2)["B"]
        self.assertEqual(r, a)

    def test_changed_voice_with_strong_context_is_uncertain_not_match(self):
        s = sid(); a = self.first(s, c=ctx({"anvar": 3}, W1))
        r = ch.resolve(s, {"B": P("male", .9, 165.0, 560.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)["B"]    # boshqa aktyor, kontekst bir xil
        self.assertNotEqual(r, a)
        dec = json.loads(ch.get(r)["crossid_json"]); self.assertEqual(dec["kind"], "UNCERTAIN"); self.assertEqual(dec["hint"], a)
        self.assertIn("o'zgargan", "; ".join(dec["reasons"]))

    def test_non_discriminating_context_is_not_confirmation(self):
        s = sid()
        ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"x": 3}, W1)), "B": P("male", .9, 112.0, 505.0, 25.0, None, ctx=ctx({"x": 3}, W1))}, 1)
        r = ch.resolve(s, {"C": P("male", .9, 111.0, 502.0, 30.0, None, ctx=ctx({"x": 3}, W1))}, 2)["C"]
        self.assertNotIn(r, (1, 2))

    def test_short_or_low_quality_is_uncertain_never_new_or_match(self):
        s = sid(); self.first(s, c=ctx({"anvar": 3}, W1))
        r = ch.resolve(s, {"B": P("male", .9, 110.0, 500.0, 1.5, None, ctx=ctx({"anvar": 3}, W1))}, 2)["B"]
        self.assertEqual(json.loads(ch.get(r)["crossid_json"])["kind"], "UNCERTAIN")
        r2 = ch.resolve(s, {"C": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1), quality_low=True)}, 3)["C"]
        self.assertEqual(json.loads(ch.get(r2)["crossid_json"])["kind"], "UNCERTAIN")

    def test_new_when_nothing_matches(self):
        s = sid(); self.first(s, c=ctx({"anvar": 3}, W1))
        r = ch.resolve(s, {"B": P("female", .9, 220.0, 640.0, 30.0, None, ctx=ctx({"dilnoza": 3}, W2))}, 2)["B"]
        self.assertEqual(json.loads(ch.get(r)["crossid_json"])["kind"], "NEW")

    def test_history_plus_adjacent_episode_matches_without_dialog_context(self):
        s = sid(); a = self.first(s, c=ctx({"anvar": 3}, W1))
        ch.resolve(s, {"B": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)     # MATCH (kontekst) -> tarix 2
        r = ch.resolve(s, {"C": P("male", .9, 110.5, 501.0, 30.0, None, ctx=ctx({}, {}))}, 3)["C"]        # kontekst YO'Q, lekin tarix + qo'shni epizod
        self.assertEqual(r, a)

    def test_history_does_not_merge_if_another_similar_voice_exists(self):
        s = sid()
        ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"a": 3}, W1)), "B": P("male", .9, 113.0, 506.0, 28.0, None, ctx=ctx({"b": 3}, W2))}, 1)
        for ep in (2, 3):
            ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"a": 3}, W1)), "B": P("male", .9, 113.0, 506.0, 28.0, None, ctx=ctx({"b": 3}, W2))}, ep)
        n0 = len(ch.list_chars(s))
        r = ch.resolve(s, {"C": P("male", .9, 111.5, 503.0, 30.0, None, ctx=ctx({}, {}))}, 4)["C"]
        self.assertGreater(len(ch.list_chars(s)), n0)       # ikki o'xshash nomzod bor, kontekst yo'q -> birlashtirilmaydi

    def test_unusual_register_does_not_block_match(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .0, 168.0, 540.0, 30.0, None, ctx=ctx({"anvar": 3}, W1), verdict="uncertain")}, 1)["A"]
        r = ch.resolve(s, {"B": P("female", .0, 170.0, 542.0, 30.0, None, ctx=ctx({"anvar": 2}, W1), verdict="female")}, 2)["B"]   # erkak personaj ayol registrida
        self.assertEqual(r, a)
        self.assertEqual(ch.get(a)["gender_status"], "female")        # manba holati yangilandi; dub ovozi jinsi alohida (dubvoice testlari)

    def test_gender_status_conflict(self):
        sp = {"variants": [{"verdict": "male"}, {"verdict": "female"}]}
        self.assertEqual(X.gender_status(sp), "conflict")
        self.assertEqual(X.gender_status({"variants": [{"verdict": "uncertain"}]}), "uncertain")
        self.assertEqual(X.gender_status({"variants": [{"verdict": "male"}, {"verdict": "uncertain"}]}), "male")


class ContextTests(unittest.TestCase):
    def test_script_mismatch_skips_lexicon(self):
        a = ctx({}, W1, script="lat"); b = ctx({}, W1, script="cyr")
        self.assertIsNone(X.context_scores(a, b)["lexicon"])

    def test_names_normalized_across_scripts(self):
        c1 = X.build_context(["A", "B"], ["Salom hammaga", "Anvar, qayerdasan"], [2, 2])
        c2 = X.build_context(["A", "B"], ["Привет всем", "Анвар, где ты"], [2, 2])
        self.assertEqual(set(c1["A"]["names_to"]), set(c2["A"]["names_to"]))

    def test_sentence_start_capital_is_not_a_name(self):
        c = X.build_context(["A", "B"], ["Ok then.", "Yaxshi boldi. Bugun ketdik"], [2, 2])
        self.assertEqual(c["A"]["names_to"], {})

    def test_merge_context_accumulates(self):
        m = X.merge_context({"names_to": {"a": 1}, "words": {"x": 1}, "rate": 10, "n": 2}, {"names_to": {"a": 2, "b": 1}, "words": {"x": 1}, "rate": 20, "n": 2, "script": "lat"})
        self.assertEqual(m["names_to"]["a"], 3); self.assertEqual(m["rate"], 15.0)


class AdminFlowTests(unittest.TestCase):
    def setUp(self):
        setup_policy("evidence")

    def test_merge_adds_variant_so_changed_voice_is_recognised_next_time(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        b = ch.resolve(s, {"B": P("male", .9, 165.0, 560.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)["B"]     # boshqa aktyor: UNCERTAIN
        self.assertNotEqual(a, b)
        self.assertEqual([x["probably"] for x in ch.suggestions(s)], [a])
        ch.merge(b, a)                                                                                             # admin tasdiqladi
        self.assertEqual(len(ch.source_profile(ch.get(a))["variants"]), 2)
        c = ch.resolve(s, {"C": P("male", .9, 166.0, 562.0, 30.0, None, ctx=ctx({"anvar": 2}, W1))}, 3)["C"]
        self.assertEqual(c, a)                         # keyingi videoda yangi ovoz endi variant sifatida taniladi

    def test_admin_locked_profile_not_changed_on_match(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 1)["A"]
        ch.lock(a, True)
        before = ch.get(a)["f0"]
        ch.resolve(s, {"B": P("male", .9, 113.0, 505.0, 30.0, None, ctx=ctx({"anvar": 3}, W1))}, 2)
        self.assertEqual(ch.get(a)["f0"], before)

    def test_appearance_log_has_decision_and_evidence(self):
        s = sid()
        a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0, None, ctx=ctx({"anvar": 3}, W1), video_key="vid1")}, 1)["A"]
        h = ch.history(a)["appearances"][-1]
        self.assertEqual(h["decision"], "NEW"); self.assertEqual(h["video_key"], "vid1")

    def test_legacy_policies_still_available(self):
        for pol in ("strict", "loose"):
            setup_policy(pol)
            s = sid()
            a = ch.resolve(s, {"A": P("male", .9, 110.0, 500.0, 30.0)}, 1)["A"]
            b = ch.resolve(s, {"B": P("male", .9, 110.5, 501.0, 30.0)}, 2)["B"]
            self.assertEqual(a, b, pol)
        setup_policy("evidence")


if __name__ == "__main__":
    unittest.main()
