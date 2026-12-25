"""Tarjima keshi va davom ettirish (MOCK Gemini transporti — haqiqiy API chaqirilmaydi)."""
import asyncio
import json
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["BOT_TOKEN"] = "1:x"
import db  # noqa: E402,F401
import trcache  # noqa: E402
from geminitr import GeminiClient, translate_all  # noqa: E402
import tests.test_v6 as v6  # noqa: E402
from tts.redact import Secret  # noqa: E402

TEXTS = [f"source line {i}" for i in range(100)]          # CHUNK=40 -> 3 bo'lak


def translate(handler, texts=TEXTS, cache=None, parallel=3):
    t = GeminiClient(Secret("translator_key_111"), ["g"], v6.FakeTransport(handler), sleep=v6.nosleep)
    res = asyncio.run(translate_all(texts, "uz", [2.0] * len(texts), None, None, system_prompt="SYS", char_budget=lambda s: 40,
                                    translator=t, parallel=parallel, cache=cache))
    return res, t


def trans_calls(t):
    return [c for c in t.transport.calls if v6.BriefTests.user_json(c["json"]) is not None]


def echo(js):
    d = v6.BriefTests.user_json(js)
    if d is None:
        return v6.ok({"characters": [{"name": "Ali", "gender": "m"}], "register": "sen"})
    return v6.ok({"translations": [{"i": l["i"], "t": "UZ " + l["text"], "g": "m", "spk": "M1"} for l in d["lines"]]})


class T(unittest.TestCase):
    def setUp(self):
        trcache._init()
        db._x("DELETE FROM tr_cache")

    def test_second_run_makes_no_translation_calls_and_same_result(self):
        c = trcache.DbCache()
        (r1, i1), t1 = translate(lambda m, u, h, js, f: echo(js), cache=c)
        self.assertEqual(len(trans_calls(t1)), 3)
        (r2, i2), t2 = translate(lambda m, u, h, js, f: echo(js), cache=c)
        self.assertEqual(len(t2.transport.calls), 0)                    # na tarjima, na xulosa (brief) chaqiruvi
        self.assertEqual(i2["cache_hits"], 3)
        self.assertEqual([x[0] for x in r1], [x[0] for x in r2])
        self.assertEqual([x[0] for x in r2], ["UZ " + s for s in TEXTS])  # tartib saqlangan

    def test_resume_after_failure_only_failed_chunk_retried(self):
        c = trcache.DbCache()

        def bad(js):
            d = v6.BriefTests.user_json(js)
            if d is not None and d["lines"][0]["text"] == "source line 40":     # 2-bo'lak yiqiladi
                return v6.ok({"translations": []})
            return echo(js)
        with self.assertRaises(Exception):
            translate(lambda m, u, h, js, f: bad(js), cache=c)
        (res, info), t = translate(lambda m, u, h, js, f: echo(js), cache=c)
        firsts = sorted(v6.BriefTests.user_json(x["json"])["lines"][0]["text"] for x in trans_calls(t))
        self.assertNotIn("source line 0", firsts)                       # 1-bo'lak (tugagan) qayta tarjima qilinmadi
        self.assertIn("source line 40", firsts)
        self.assertEqual([x[0] for x in res], ["UZ " + s for s in TEXTS])

    def test_changed_text_is_a_miss(self):
        c = trcache.DbCache()
        translate(lambda m, u, h, js, f: echo(js), cache=c)
        texts2 = list(TEXTS)
        texts2[50] = "something else entirely"
        (r, info), t = translate(lambda m, u, h, js, f: echo(js), texts=texts2, cache=c)
        self.assertEqual(info["cache_hits"], 2)                         # o'zgarmagan 1- va 3-bo'lak keshdan; faqat o'zgargani qayta tarjima
        self.assertEqual(info["api_chunks"], 1)
        self.assertEqual(r[50][0], "UZ something else entirely")

    def test_no_cache_param_old_behaviour(self):
        (r, info), t = translate(lambda m, u, h, js, f: echo(js), cache=None)
        self.assertEqual(info["cache_hits"], 0)
        self.assertEqual(len(r), 100)


if __name__ == "__main__":
    unittest.main()
