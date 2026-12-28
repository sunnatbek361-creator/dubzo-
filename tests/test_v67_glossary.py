"""Serial bo'yicha doimiy lug'at: ism imlosi qismlar orasida o'zgarmaydi (MOCK tarjimon; haqiqiy Gemini chaqirilmaydi)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = r'''
import os, sys, json, asyncio
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db, glossary, geminitr
seen = []
class Fake:
    used_model = "fake"
    def __init__(self, brief_gloss): self.bg = brief_gloss
    async def generate_json(self, system, user, temp=0.4):
        if "translation brief" in system:
            return {"synopsis": "s", "characters": [], "register": {}, "glossary": self.bg}
        u = json.loads(user); seen.append(u.get("brief"))
        return {"translations": [{"i": l["i"], "t": "T:" + l["text"], "g": "m", "spk": "M1"} for l in u["lines"]]}
texts = [f"line {i}" for i in range(8)]
def run(bg, scope):
    return asyncio.run(geminitr.translate_all(texts, "uz", None, None, None, system_prompt="s", char_budget=lambda s: 80,
                                               translator=Fake(bg), glossary=glossary.Store(scope)))
# 1-qism
run([{"src": "Zhang Wei", "uz": "Chjan Vey"}], "series:7")
assert seen[-1]["glossary"] == [{"src": "Zhang Wei", "uz": "Chjan Vey"}], seen[-1]
# 2-qism: model boshqacha yozishni taklif qiladi -> eski imlo ustun, yangi atama qo'shiladi
run([{"src": "zhang wei", "uz": "Jang Vey"}, {"src": "Lin", "uz": "Lin"}], "series:7")
g = {x["src"]: x["uz"] for x in seen[-1]["glossary"]}
assert g == {"Zhang Wei": "Chjan Vey", "Lin": "Lin"}, g
# boshqa serial aralashmaydi
run([{"src": "Zhang Wei", "uz": "Jang Vey"}], "series:8")
assert seen[-1]["glossary"] == [{"src": "Zhang Wei", "uz": "Jang Vey"}]
# admin qulflagan atama
glossary.set_term("series:7", "Lin", "Lin Syao")
run([{"src": "Lin", "uz": "Lin"}], "series:7")
assert {x["src"]: x["uz"] for x in seen[-1]["glossary"]}["Lin"] == "Lin Syao"
# qisqa qism (brief yo'q, <6 qator): saqlangan lug'at baribir beriladi
short = ["a", "b", "c"]
asyncio.run(geminitr.translate_all(short, "uz", None, None, None, system_prompt="s", char_budget=lambda s: 80, translator=Fake([]), glossary=glossary.Store("series:7")))
assert {x["src"] for x in seen[-1]["glossary"]} >= {"Zhang Wei", "Lin"}
# lug'atsiz (glossary=None) eski xatti-harakat
asyncio.run(geminitr.translate_all(texts, "uz", None, None, None, system_prompt="s", char_budget=lambda s: 80, translator=Fake([{"src":"X","uz":"Y"}]), brief_min_lines=6))   # v6.19: standart endi 1 bo'lakli videoda xulosani o'tkazadi
assert seen[-1]["glossary"] == [{"src": "X", "uz": "Y"}]
# merge: yaroqsiz yozuvlar tashlanadi
assert glossary.merge([], [{"src": "", "uz": "a"}, "x", {"src": "A", "uz": ""}, {"src": "B", "uz": "b"}]) == [{"src": "B", "uz": "b"}]
print("OK")
'''


class T(unittest.TestCase):
    def test_glossary(self):
        r = subprocess.run([sys.executable, "-c", BODY], env={**os.environ, "DUBZO_ROOT": ROOT}, capture_output=True, text=True, timeout=60)
        self.assertEqual(r.stdout.strip().splitlines()[-1:] or [""], ["OK"], r.stderr[-1500:] + r.stdout[-300:])


if __name__ == "__main__":
    unittest.main()
