"""v6.6: doimiy personaj ID va 1 personaj = 1 ovoz (qismlar bo'ylab). Sintetik profillar — haqiqiy kino audiosi BLOCKED."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

BODY = r'''
import os, sys, asyncio
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db, characters as ch
db.set_setting("char_match_policy", "strict")   # v6.11: bu test v6.6-v6.10 ovoz-asosli moslikni tekshiradi
from characters import Profile as P
from tests.test_manager import mk, MemoryBindings, FakeProvider
from tts.models import SpeakerInfo, VoiceRef, ScriptLine
SID = 7
SCOPE = f"series:{SID}"
GAPI = [("zebo","female"),("doston","male"),("malika","female"),("jahongir","male"),("dilnoza","female"),("akbar","male")]
def manager(b):
    accs = [FakeProvider("gapi_1", "gapi", voices=[VoiceRef("gapi_1", v, g) for v, g in GAPI])]
    return mk(accs, bindings=b)
def episode(m, profs, lab2cid):
    infos = {ch.key(lab2cid[l]): SpeakerInfo(p.gender, p.confidence, p.seconds) for l, p in profs.items()}
    plan = m.plan(SCOPE, infos, "uz", {k: 50 for k in infos})
    return {cid: plan[ch.key(cid)][0].ref for cid in lab2cid.values()}

# 1-qism: ikki erkak (110 Hz va 150 Hz) va ayol (210 Hz)
e1 = {"S1": P("male", .9, 112, 505, 60), "S2": P("male", .9, 150, 515, 40), "S3": P("female", .9, 212, 590, 30)}
# 2-qism: yorliqlar ALMASHGAN (S1 endi ayol!) va profil ozgina siljigan
e2 = {"S1": P("female", .9, 208, 592, 50), "S2": P("male", .9, 148, 512, 35), "S3": P("male", .9, 114, 508, 45)}
e3 = {"A": P("male", .8, 110, 500, 20), "B": P("female", .8, 215, 585, 25), "C": P("male", .8, 152, 518, 15)}
b = MemoryBindings(); m = manager(b)
r1 = ch.resolve(SID, e1); v1 = episode(m, e1, r1)
r2 = ch.resolve(SID, e2); v2 = episode(manager(b), e2, r2)
r3 = ch.resolve(SID, e3); v3 = episode(manager(b), e3, r3)
assert len(set(r1.values())) == 3 and set(r2.values()) == set(r1.values()) == set(r3.values()), (r1, r2, r3)
assert r2["S3"] == r1["S1"] and r2["S1"] == r1["S3"] and r2["S2"] == r1["S2"]            # yorliq almashsa ham personaj o'sha
assert r3["A"] == r1["S1"] and r3["B"] == r1["S3"] and r3["C"] == r1["S2"]
for cid in r1.values():
    assert v1[cid] == v2[cid] == v3[cid], (cid, v1, v2, v3)                              # 3 qismda bir xil voice_id
assert len(set(v1.values())) == 3, v1                                                    # turli personajlar — turli ovoz
males = [v1[r1["S1"]], v1[r1["S2"]]]; assert males[0] != males[1]                        # ikki erkak ham farqli
assert len(ch.list_chars(SID)) == 3 and not any(c["needs_review"] for c in ch.list_chars(SID))

# bazaga yozish (voice_id/provider/gender/approved)
c = r1["S1"]; ch.sync_voice(c, v1[c], "male", .9, False)
row = ch.get(c); assert row["voice_provider"] == "gapi_1" and row["voice_id"] and row["approved_by_admin"] == 0, row

# admin ovozni tanlaydi -> keyingi qismlarda o'zgarmaydi
from tts.voices import Binding
b.set(Binding(SCOPE, ch.key(c), "gapi_1:akbar", "male", 1.0, "admin"))
v4 = episode(manager(b), e3, ch.resolve(SID, e3)); assert v4[c] == "gapi_1:akbar", v4
assert all(v4[x] != "gapi_1:akbar" for x in r1.values() if x != c)                      # boshqa personaj admin tanlagan ovozni olmaydi

# noaniq: ikkita deyarli bir xil nomzod -> yangi personaj + admin tasdig'i (noto'g'ri birlashtirish emas)
SID2 = 9
ch.resolve(SID2, {"X": P("male", .9, 120, 0, 30), "Y": P("male", .9, 123, 0, 29)})   # bir qismda 2 ta deyarli bir xil personaj
amb = ch.resolve(SID2, {"Z": P("male", .9, 121, 0, 10)})
rows = {r["character_id"]: r for r in ch.list_chars(SID2)}
assert rows[amb["Z"]]["needs_review"] == 1 and len(rows) == 3, rows
# mos nomzod yo'q (F0 juda boshqa) -> yangi personaj
far = ch.resolve(SID2, {"W": P("male", .9, 90, 0, 10)}); assert len(ch.list_chars(SID2)) == 4
# F0 noma'lum bo'lsa moslashtirilmaydi
nof = ch.resolve(SID2, {"N": P("male", .9, 0, 0, 10)}); assert len(ch.list_chars(SID2)) == 5
# bir qismda ikki yorliq bitta personajga berilmaydi
two = ch.resolve(SID, {"P": P("male", .9, 111, 505, 10), "Q": P("male", .9, 112, 506, 9)}); assert two["P"] != two["Q"], two
# merge va rename
assert ch.rename(c, "Jon") and ch.get(c)["character_name"] == "Jon"
a, bb = list(r1.values())[1], list(r1.values())[2]
assert "birlashtirildi" in ch.merge(bb, a) and ch.get(bb) is None
print("OK")
'''


class CharacterTests(unittest.TestCase):
    def setUp(self):
        __import__("db").set_setting("char_match_policy", "strict")   # v6.11: bu testlar v6.6-v6.10 ovoz-asosli moslikni tekshiradi (endi aniq sozlama)
    def test_same_character_same_voice_across_three_episodes(self):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", BODY], capture_output=True, text=True, env=env, timeout=100, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-2500:])
        self.assertIn("OK", r.stdout)


if __name__ == "__main__":
    unittest.main()
