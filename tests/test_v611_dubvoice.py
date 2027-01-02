"""v6.11: DUB VOICE ID — tasdiqlangan ovoz manba ovozi o'zgarsa ham saqlanadi; voice_lock; cross_video_policy. Provayderlar SOXTA, profillar SINTETIK."""
import os, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db  # noqa: E402
import characters as ch  # noqa: E402
import dubvoice as DV  # noqa: E402
from characters import Profile as P  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tts.models import SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import Binding, DbBindings, MemoryBindings  # noqa: E402

SCOPE = "series:777"


def prov():
    return FakeProvider("edge", voices=[VoiceRef("edge", f"v_{g}{i}", g) for g in ("male", "female", "neutral") for i in (1, 2)])


def info(verdict, gender=None):
    return SpeakerInfo(gender or (verdict if verdict in ("male", "female") else "neutral"), 0.8, 10, verdict=verdict)


def plan(m, sp, i):
    return m.plan(SCOPE, {sp: i}, "uz", {sp: 100})[sp]


def m_plan_scope(m, scope, sp, i):
    return m.plan(scope, {sp: i}, "uz", {sp: 100})[sp]


class ConfirmedVoiceKept(unittest.TestCase):
    def test_auto_verified_voice_survives_source_gender_change(self):
        b = MemoryBindings(); b.set(Binding(SCOPE, "c1", "edge:v_male1", "male", 0.9, "auto_verified"))
        c = plan(mk([prov()], bindings=b), "c1", info("female"))          # yangi videoda manba ovozi 'female' (noodatiy registr)
        self.assertEqual(c[0].ref, "edge:v_male1")
        self.assertEqual(b.get(SCOPE, "c1").voice_ref, "edge:v_male1")        # bog'lama O'ZGARMADI

    def test_locked_and_admin_survive(self):
        for src in ("locked", "admin"):
            b = MemoryBindings(); b.set(Binding(SCOPE, "c2", "edge:v_female2", "female", 1.0, src))
            self.assertEqual(plan(mk([prov()], bindings=b), "c2", info("male"))[0].ref, "edge:v_female2", src)

    def test_unconfirmed_auto_binding_is_still_rebound_on_conflict(self):
        # v6.23: serial personajida (series:<id> + c<id>) doimiy ovoz QAYTA TANLANMAYDI (NEEDS_REVIEW) — eski qayta-bog'lash faqat serialdan tashqari (avatar) doirada qoladi
        b = MemoryBindings(); b.set(Binding("avatar:vid1", "c3", "edge:v_male1", "male", 0.5, "auto"))
        c = m_plan_scope(mk([prov()], bindings=b), "avatar:vid1", "c3", info("female"))
        self.assertEqual(c[0].gender, "female")

    def test_series_unconfirmed_binding_is_permanent_v623(self):
        b = MemoryBindings(); b.set(Binding(SCOPE, "c3", "edge:v_male1", "male", 0.5, "auto"))
        ev = []
        c = mk([prov()], bindings=b).plan(SCOPE, {"c3": info("female")}, "uz", {"c3": 100}, events=ev)["c3"]
        self.assertEqual(c[0].ref, "edge:v_male1")                                  # ovoz saqlandi
        self.assertEqual(b.get(SCOPE, "c3").voice_ref, "edge:v_male1")
        self.assertTrue(any(e["kind"] == "needs_review" for e in ev))              # zid dalil admin tekshiruviga

    def test_uncertain_new_character_does_not_get_old_voice(self):
        b = MemoryBindings(); b.set(Binding(SCOPE, "c4", "edge:v_male1", "male", 0.9, "auto_verified"))
        c = plan(mk([prov()], bindings=b), "c5", info("uncertain"))       # yangi personaj kaliti: eski ovoz majburlanmaydi
        self.assertEqual(c[0].gender, "neutral")
        self.assertNotEqual(b.get(SCOPE, "c5").voice_ref, "edge:v_male1")      # yangi personajga eski ovoz bog'lanmadi (neytral, o'z kaliti bilan)


class LockAndRecord(unittest.TestCase):
    def setUp(self):
        db.set_setting("char_match_policy", "evidence"); db.set_setting("cross_video_policy", "")
        self.sid = 880 + (id(self) % 1000)
        self.cid = ch.resolve(self.sid, {"A": P("male", .9, 110.0, 500.0, 30.0, None)}, 1)["A"]
        self.scope = f"series:{self.sid}"
        self.b = DbBindings(db)

    def test_lock_sets_binding_source_and_unlock_restores_auto(self):
        self.b.set(Binding(self.scope, ch.key(self.cid), "edge:v_male1", "male", .9, "auto_verified"))
        self.assertTrue(DV.set_lock(self.cid, True))
        self.assertEqual(self.b.get(self.scope, ch.key(self.cid)).source, "locked")
        self.assertEqual(DV.record(self.cid)["voice_lock"], True)
        DV.set_lock(self.cid, False)
        self.assertEqual(self.b.get(self.scope, ch.key(self.cid)).source, "auto")

    def test_admin_binding_not_downgraded_by_lock(self):
        self.b.set(Binding(self.scope, ch.key(self.cid), "edge:v_male2", "male", 1.0, "admin"))
        DV.set_lock(self.cid, True)
        self.assertEqual(self.b.get(self.scope, ch.key(self.cid)).source, "admin")

    def test_record_has_the_six_fields(self):
        ch.sync_voice(self.cid, "edge:v_male1", "male", 1.0, True)
        r = DV.record(self.cid)
        self.assertEqual(set(r), {"character_id", "source_speaker_profile", "gender_status", "dub_voice_id", "voice_lock", "voice_assignment_source"})
        self.assertEqual((r["dub_voice_id"], r["voice_lock"], r["voice_assignment_source"]), ("edge:v_male1", True, "admin"))

    def test_charlock_via_characters_lock(self):
        self.b.set(Binding(self.scope, ch.key(self.cid), "edge:v_male1", "male", .9, "auto"))
        ch.lock(self.cid, True)
        self.assertEqual(self.b.get(self.scope, ch.key(self.cid)).source, "locked")

    def test_inherit_probable_is_opt_in_and_provisional(self):
        parent = self.cid
        self.b.set(Binding(self.scope, ch.key(parent), "edge:v_male1", "male", .9, "auto_verified"))
        child = ch.resolve(self.sid, {"B": P("male", .9, 110.0, 500.0, 30.0, None, ctx={"names_to": {}, "words": {}, "n": 3})}, 2)["B"]
        self.assertEqual(ch.get(child)["link_hint"], parent)
        m = mk([prov()], bindings=self.b)
        alias = {"B": ch.key(child)}
        self.assertEqual(DV.inherit_probable(self.scope, alias, m), [f"{ch.key(child)}←c{parent}"])
        nb = self.b.get(self.scope, ch.key(child))
        self.assertEqual((nb.voice_ref, nb.source), ("edge:v_male1", "provisional"))
        self.assertFalse(__import__("voicepick").is_confirmed(nb))         # tasdiqlanmagan


class BridgePolicy(unittest.TestCase):
    def test_source_voice_changed_warning_and_zero_pitch(self):
        import tts_bridge
        b = MemoryBindings(); b.set(Binding("series:9", "c1", "edge:v_male1", "male", .9, "auto_verified"))
        m = mk([prov()], bindings=b)
        i = info("female"); i.params = {"pitch": "+12Hz"}
        db.set_setting("cross_video_policy", "strict")
        tts_bridge._v611_voice_policy("series:9", m, {"S1": "c1"}, {"c1": i})
        self.assertEqual(i.params["pitch"], "+0Hz")
        self.assertIn("saqlandi", DV.source_voice_changed("female", "male", ""))
        self.assertEqual(DV.source_voice_changed("male", "male", ""), "")
        self.assertEqual(DV.source_voice_changed("uncertain", "male", ""), "")

    def test_assignment_label(self):
        self.assertEqual(DV.assignment_label("auto", "uncertain", "neutral"), "neutral_policy")
        self.assertEqual(DV.assignment_label("admin", "male", "male"), "admin")


if __name__ == "__main__":
    unittest.main()
