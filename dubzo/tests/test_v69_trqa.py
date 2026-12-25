"""v6.9 tarjima QA (trqa), Groq kontekst tuzatishi (asl prev + next), _qa_fix qayta urinish. Tarmoq yo'q: soxta transport."""
import os, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import trqa  # noqa: E402

PRE = r'''
import os, sys, types, json, asyncio
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = ":memory:"
try:
    import aiohttp
except ImportError:
    stub = types.ModuleType("aiohttp")
    for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(stub, n, type(n, (Exception,), {}))
    sys.modules["aiohttp"] = stub
import cloud_dub as cd
'''


def run_body(tc, body):
    env = dict(os.environ, DUBZO_ROOT=ROOT); env.pop("DB_PATH", None)
    r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
    tc.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-1800:])
    tc.assertIn("OK", r.stdout)


class TrqaTests(unittest.TestCase):
    SRC = ["Where were you last night? I called you three times.", "I was at work, Anna. The boss kept us until midnight.",
           "You always say that. I don't believe you anymore."]

    def kinds(self, out, **kw):
        return {i["kind"] for i in trqa.check(self.SRC, out, **kw)["issues"]}

    def test_clean_translation(self):
        out = ["Kecha kechqurun qayerda eding? Senga uch marta qo'ng'iroq qildim.", "Ishda edim, Anna. Boshliq bizni yarim tungacha ushlab qoldi.",
               "Sen doim shunday deysan. Menga endi ishonmayman."]
        self.assertTrue(trqa.check(self.SRC, out)["ok"])

    def test_dropped_and_count(self):
        self.assertIn("dropped", self.kinds(["Salom, qalaysan do'stim", "", "Bu juda yomon, men sendan xafaman"]))
        self.assertIn("count_mismatch", self.kinds(["a", "b"]))

    def test_untranslated_and_english_residue(self):
        self.assertIn("untranslated", self.kinds([self.SRC[0], "x", "y"]))
        k = self.kinds(["Kecha qayerda eding sen", "I was at work and the boss said that you are not here", "Men ishonmayman"])
        self.assertIn("english_residue", k)

    def test_duplicates_between_different_sources(self):
        d = "Men bilmayman, nima qilishni bilmayman hozir"
        self.assertIn("duplicated", self.kinds([d, d, "Bu emas, boshqa gap bu"]))

    def test_script_digits_budget_short(self):
        self.assertIn("script_mismatch", self.kinds(["Привет как дела у тебя", "ok bu", "ha"]))
        self.assertIn("digits", self.kinds(["Men 3 marta qo'ng'iroq qildim", "ok", "ok"]))
        long = "Juda uzun jumla " * 12
        self.assertIn("over_budget", trqa.check(self.SRC[:1], [long], budgets=[1.0])["counts"])
        self.assertIn("too_short", trqa.check(["x" * 60], ["a"])["counts"])

    def test_name_consistency(self):
        rep = trqa.check(["Hello John", "John, come here"], ["Salom Jon", "Djon, bu yoqqa kel"], names={"John": "Jon"})
        self.assertEqual(rep["counts"].get("name_inconsistent"), 1)

    def test_compare_and_order(self):
        good = ["Kecha qayerda eding sen, ayt", "Ishda edim, boshliq ushlab qoldi", "Sen doim shunday deysan menga"]
        bad = [self.SRC[0], "", "Sen doim shunday deysan menga"]
        r = trqa.compare(self.SRC, {"a": good, "b": bad})
        self.assertLess(r["providers"]["a"]["issue_rate"], r["providers"]["b"]["issue_rate"])
        self.assertIn("a~b", r["exact_agreement"])
        self.assertTrue(trqa.order_ok([0, 1, 2], [0, 1, 2]))
        self.assertFalse(trqa.order_ok([0, 2, 1], [0, 1, 2]))
        self.assertFalse(trqa.order_ok([0, 1, 1], [0, 1, 2]))


class PipelineHooks(unittest.TestCase):
    def test_groq_gets_original_prev_and_next(self):
        run_body(self, '''
seen = {}
async def fake(session, key, payload):
    seen["u"] = json.loads(payload["messages"][1]["content"]); return {"translations": [{"i": 0, "t": "x", "g": "m", "spk": "M1"}]}
cd._groq_json = fake
r = asyncio.run(cd._groq_llm_chunk(None, "k", "m", "uz", [{"i": 0, "text": "Hi"}], context=["orig prev 1", "orig prev 2"], following=["orig next 1", "orig next 2", "orig next 3"]))
assert seen["u"]["prev"] == ["orig prev 1", "orig prev 2"] and seen["u"]["next"] == ["orig next 1", "orig next 2"], seen
print("OK")''')

    def test_qa_fix_retranslates_only_flagged(self):
        run_body(self, '''
texts = ["Where were you last night? I called you three times.", "I was at work, Anna. The boss kept us until midnight.", "You always say that. I don't believe you anymore.",
         "Fine, then. We will talk about it tomorrow morning.", "Good night, everyone. Sleep well and see you soon."]
res = [("Kecha qayerda eding sen? Uch marta qo'ng'iroq qildim", "female", "F1"), ("", "male", "M1"), ("Sen doim shunday deysan menga endi", "female", "F1"),
       ("Mayli, unda ertaga ertalab gaplashamiz bu haqda", "male", "M1"), ("Xayrli tun hammaga, yaxshi uxlang, ko'rishguncha", "male", "M1")]
calls = []
def fake(sub, target, sl, hints=None, budgets=None):
    calls.append(list(sub)); return [("Ishda edim, Anna. Boshliq bizni yarim tungacha ushladi", None, None)]
cd._llm_translate = fake
out = cd._qa_fix(texts, res, "uz", None, None, None)
assert calls == [[texts[1]]], calls
assert out[1][0].startswith("Ishda edim") and out[1][1:] == ("male", "M1"), out[1]
assert [o[0] for i, o in enumerate(out) if i != 1] == [r[0] for i, r in enumerate(res) if i != 1]
assert cd.TR_QA_LAST["retried"] == 1 and cd.TR_QA_LAST["fixed"] == 1, cd.TR_QA_LAST
print("OK")''')

    def test_qa_fix_failure_keeps_original(self):
        run_body(self, '''
texts = ["Where were you last night? I called you three times.", "I was at work, Anna. The boss kept us until midnight."]
res = [("Kecha qayerda eding sen? Uch marta qo'ng'iroq qildim", None, None), ("", None, None)]
def boom(*a, **k): raise RuntimeError("down")
cd._llm_translate = boom
assert cd._qa_fix(texts, res, "uz", None, None, None) == res
print("OK")''')

    def test_qa_off_switch(self):
        run_body(self, '''
os.environ["TR_QA"] = "0"
def boom(*a, **k): raise AssertionError("chaqirilmasligi kerak")
cd._llm_translate = boom
res = [("", None, None)]
assert cd._qa_fix(["Hello there my friend, how are you doing?"], res, "uz", None, None, None) == res
print("OK")''')


if __name__ == "__main__":
    unittest.main()
