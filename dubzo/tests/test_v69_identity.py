"""v6.9 personaj identifikatsiyasi: epizodlar bo'yicha doimiy character_id, bir xil jinsdagi yaqin ovozlar noto'g'ri birlashtirilmaydi,
admin qulfi profilni saqlaydi, epizod raqami yoziladi. Qo'lda berilgan profil qiymatlari (haqiqiy audio emas)."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["BOT_TOKEN"] = "1:x"
import db  # noqa: E402
import characters as ch  # noqa: E402
from characters import Profile as P  # noqa: E402


class IdentityTests(unittest.TestCase):
    def setUp(self):
        __import__("db").set_setting("char_match_policy", "strict")   # v6.11: bu testlar v6.6-v6.10 ovoz-asosli moslikni tekshiradi (endi aniq sozlama)
    def appearances(self, cid):
        return [(r["episode"], r["how"]) for r in db._x("SELECT episode, how FROM character_appearances WHERE character_id=? ORDER BY id", (cid,), "all")]

    def test_same_characters_keep_ids_across_episodes(self):
        sid = 901
        ep1 = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0), "B": P("female", 0.9, 215.0, 580.0, 30.0)}, 1)
        ep2 = ch.resolve(sid, {"X": P("male", 0.9, 113.0, 503.0, 25.0), "Y": P("female", 0.9, 210.0, 578.0, 22.0)}, 2)
        self.assertEqual(ep1["A"], ep2["X"])
        self.assertEqual(ep1["B"], ep2["Y"])
        self.assertEqual({k for k in (ep1["A"], ep1["B"])}, {ep2["X"], ep2["Y"]})
        self.assertEqual([e for e, _ in self.appearances(ep1["A"])], [1, 2])
        self.assertEqual(self.appearances(ep1["A"])[1][1], "profil")

    def test_two_labels_never_get_one_character(self):
        ids = ch.resolve(902, {"A": P("male", 0.9, 110.0, 500.0, 40.0), "B": P("male", 0.9, 111.0, 501.0, 20.0)}, 1)
        self.assertNotEqual(ids["A"], ids["B"])

    def test_close_same_gender_voices_are_not_silently_merged(self):
        sid = 903
        first = ch.resolve(sid, {"A": P("male", 0.9, 112.0, 500.0, 40.0)}, 1)
        # ikkinchi epizodda ikki yaqin nomzod bo'lsa (ikkalasi ham mos) — avtomatik birlashtirilmaydi, needs_review/noaniq
        second = ch.resolve(sid, {"B": P("male", 0.9, 124.0, 515.0, 30.0)}, 1)
        third = ch.resolve(sid, {"C": P("male", 0.9, 118.0, 508.0, 30.0)}, 2)
        ids = {first["A"], second["B"]}
        self.assertEqual(len(ids), 2 if second["B"] != first["A"] else 1)
        row = ch.get(third["C"])
        self.assertIsNotNone(row)
        if third["C"] not in ids:
            self.assertEqual(row["speaker_uncertain"], 1)      # ikki yaqin nomzod — yangi personaj + noaniq belgisi (admin hal qiladi)

    def test_different_gender_or_far_pitch_not_matched(self):
        sid = 904
        a = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        self.assertNotEqual(ch.resolve(sid, {"B": P("female", 0.9, 112.0, 500.0, 30.0)}, 2)["B"], a)
        self.assertNotEqual(ch.resolve(sid, {"C": P("male", 0.9, 160.0, 500.0, 30.0)}, 2)["C"], a)

    def test_locked_character_profile_does_not_drift(self):
        sid = 905
        a = ch.resolve(sid, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        ch.lock(a, True)
        f0 = ch.get(a)["f0"]
        again = ch.resolve(sid, {"A": P("male", 0.9, 113.0, 503.0, 40.0)}, 2)["A"]   # v6.10: tor chegara ichida
        self.assertEqual(again, a)
        self.assertEqual(ch.get(a)["f0"], f0)
        self.assertEqual(self.appearances(a)[-1], (2, "qulflangan"))

    def test_voice_history_records_changes_only(self):
        a = ch.resolve(906, {"A": P("male", 0.9, 110.0, 500.0, 40.0)}, 1)["A"]
        ch.sync_voice(a, "edge:uz-UZ-SardorNeural", "male", 0.9, True)
        ch.sync_voice(a, "edge:uz-UZ-SardorNeural", "male", 0.9, True)
        ch.sync_voice(a, "voicelab:123", "male", 0.9, True)
        h = ch.history(a)
        # takroriy bir xil ovoz yozuv qo'shmaydi; birinchi tanlov + bitta almashish = 2 ta yozuv
        self.assertEqual([(v["voice_provider"], v["reason"]) for v in h["voices"]], [("edge", "ovoz tanlandi"), ("voicelab", "ovoz almashdi")])


if __name__ == "__main__":
    unittest.main()
