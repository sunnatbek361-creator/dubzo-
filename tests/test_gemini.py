import asyncio
import json
import os
import sys
import types
import unittest

from tests import helpers
from tests.helpers import FakeTransport
import geminitr
from geminitr import GeminiClient, apply_edits, extract_text, parse_json, translate_all
from tts.errors import AuthError, QuotaExceededError, TransientError
from tts.http import HttpResponse
from tts.redact import Secret


def ok(obj):
    return HttpResponse(200, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}, "finishReason": "STOP"}]}).encode())


async def nosleep(_):
    return None


def run(c):
    return asyncio.run(c)


LINES = [{"i": 0, "sec": 2.0, "max_chars": 40, "text": "Hello there"}, {"i": 1, "sec": 2.0, "max_chars": 40, "text": "I am fine"}]


class ClientTests(unittest.TestCase):
    def mk(self, handler, models=("m1", "m2"), key="gem_KEY_one_123456"):
        tr = FakeTransport(handler)
        return GeminiClient(Secret(key), list(models), tr, sleep=nosleep), tr

    def test_request_matches_docs(self):
        c, tr = self.mk(lambda *a: ok({"translations": []}))
        run(c.generate_json("SYS", "USER"))
        call = tr.calls[0]
        self.assertEqual(call["url"], "https://generativelanguage.googleapis.com/v1beta/models/m1:generateContent")
        self.assertEqual(call["headers"]["x-goog-api-key"], "gem_KEY_one_123456")
        j = call["json"]
        self.assertEqual(j["systemInstruction"]["parts"][0]["text"], "SYS")
        self.assertEqual(j["contents"][0]["parts"][0]["text"], "USER")
        self.assertEqual(j["generationConfig"]["responseMimeType"], "application/json")
        self.assertTrue(all(s["threshold"] == "BLOCK_ONLY_HIGH" for s in j["safetySettings"]))
        self.assertNotIn("key=", call["url"])        # kalit URL ichida emas

    def test_retries_503_then_succeeds(self):
        seq = [HttpResponse(503, b"overloaded"), ok({"a": 1})]
        c, tr = self.mk(lambda *a: seq.pop(0))
        self.assertEqual(run(c.generate_json("s", "u")), {"a": 1})
        self.assertEqual(len(tr.calls), 2)

    def test_model_404_falls_to_next_model(self):
        def h(m, url, hd, js, f):
            return HttpResponse(404, b'{"error":{"message":"models/m1 is not found"}}') if "/m1:" in url else ok({"x": 1})
        c, tr = self.mk(h)
        run(c.generate_json("s", "u"))
        self.assertEqual(c.used_model, "m2")

    def test_daily_quota_raises_after_models_and_never_tries_other_keys(self):
        c, tr = self.mk(lambda *a: HttpResponse(429, b'{"error":{"message":"Quota exceeded: requests per day billing"}}'))
        with self.assertRaises(QuotaExceededError):
            run(c.generate_json("s", "u"))
        self.assertEqual(len(tr.calls), 2)            # har model bir martadan (Pro→Flash), kalit bitta
        self.assertEqual({c_["headers"]["x-goog-api-key"] for c_ in tr.calls}, {"gem_KEY_one_123456"})

    def test_bad_key_is_auth_error(self):
        c, _ = self.mk(lambda *a: HttpResponse(400, b'{"error":{"message":"API key not valid. Please pass a valid API key."}}'))
        with self.assertRaises(AuthError):
            run(c.generate_json("s", "u"))

    def test_rate_limit_retries_then_gives_up(self):
        c, tr = self.mk(lambda *a: HttpResponse(429, b'{"error":{"message":"rate limit per minute"}}'), models=("m1",))
        with self.assertRaises(TransientError):
            run(c.generate_json("s", "u"))
        self.assertEqual(len(tr.calls), 3)

    def test_json_in_code_fence_and_thought_parts_ignored(self):
        data = {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True},
                                                       {"text": "```json\n{\"k\": 2}\n```"}]}, "finishReason": "STOP"}]}
        self.assertEqual(parse_json(extract_text(data)), {"k": 2})

    def test_blocked_prompt_and_safety_finish(self):
        from geminitr import Blocked
        with self.assertRaises(Blocked):
            extract_text({"promptFeedback": {"blockReason": "SAFETY"}})
        with self.assertRaises(Blocked):
            extract_text({"candidates": [{"content": {"parts": []}, "finishReason": "SAFETY"}]})
        with self.assertRaises(TransientError):
            extract_text({"candidates": [{"content": {"parts": [{"text": "{}"}]}, "finishReason": "MAX_TOKENS"}]})

    def test_malformed_json_retried(self):
        seq = [HttpResponse(200, json.dumps({"candidates": [{"content": {"parts": [{"text": "{broken"}]}}]}).encode()), ok({"ok": 1})]
        c, tr = self.mk(lambda *a: seq.pop(0))
        self.assertEqual(run(c.generate_json("s", "u")), {"ok": 1})


class PipelineTests(unittest.TestCase):
    def clients(self, tr_handler, rev_handler=None):
        t = GeminiClient(Secret("translator_key_111"), ["g"], FakeTransport(tr_handler), sleep=nosleep)
        r = GeminiClient(Secret("reviewer_key_2222"), ["g"], FakeTransport(rev_handler), sleep=nosleep) if rev_handler else None
        return t, r

    def go(self, t, r, texts=("Hello there", "I am fine")):
        return run(translate_all(list(texts), "uz", [2.0] * len(texts), None, None, system_prompt="SYS",
                                 char_budget=lambda s: 40, translator=t, reviewer=r))

    def draft(self):
        return ok({"translations": [{"i": 0, "t": "Salom", "g": "m", "spk": "m1"}, {"i": 1, "t": "Yaxshiman", "g": "f", "spk": "F1"}]})

    def test_translator_then_editor_applies_safe_edits_only(self):
        edits = ok({"edits": [{"i": 0, "t": "Assalomu alaykum"}, {"i": 1, "t": "Men 5 yaxshiman"}]})   # 2-chi: raqam -> rad
        t, r = self.clients(lambda *a: self.draft(), lambda *a: edits)
        out, info = self.go(t, r)
        self.assertEqual(out[0], ("Assalomu alaykum", "male", "M1"))
        self.assertEqual(out[1], ("Yaxshiman", "female", "F1"))
        self.assertEqual((info["edits"], info["reviewed"], info["model"]), (1, True, "g"))

    def test_editor_failure_keeps_draft(self):
        t, r = self.clients(lambda *a: self.draft(), lambda *a: HttpResponse(403, b"denied"))
        out, info = self.go(t, r)
        self.assertEqual(out[0][0], "Salom")
        self.assertFalse(info["reviewed"])

    def test_editor_uses_its_own_key_and_translator_never_uses_it(self):
        t, r = self.clients(lambda *a: self.draft(), lambda *a: ok({"edits": []}))
        self.go(t, r)
        self.assertEqual(t.transport.calls[0]["headers"]["x-goog-api-key"], "translator_key_111")
        self.assertEqual(r.transport.calls[0]["headers"]["x-goog-api-key"], "reviewer_key_2222")

    def test_translator_quota_does_not_switch_to_editor_key(self):
        t, r = self.clients(lambda *a: HttpResponse(429, b"quota exceeded per day"), lambda *a: ok({"edits": []}))
        with self.assertRaises(QuotaExceededError):
            self.go(t, r)
        self.assertEqual(r.transport.calls, [])

    def test_incomplete_translation_is_requested_again_once(self):
        bad = ok({"translations": [{"i": 0, "t": "Salom", "g": "m", "spk": "M1"}]})
        seq = [bad, self.draft()]
        t, _ = self.clients(lambda *a: seq.pop(0))
        out, _ = self.go(t, None)
        self.assertEqual(len(out), 2)

    def test_chunks_of_40_with_previous_context(self):
        calls = []

        def h(m, url, hd, js, f):
            user = json.loads(js["contents"][0]["parts"][0]["text"])
            calls.append(user)
            return ok({"translations": [{"i": l["i"], "t": f"T{l['i']}", "g": "m", "spk": "M1"} for l in user["lines"]]})
        t, _ = self.clients(h)
        out, _ = self.go(t, None, texts=[f"line {i}" for i in range(55)])
        self.assertEqual(len(out), 55)
        self.assertEqual([len(c["lines"]) for c in calls], [40, 15])
        self.assertIn("prev", calls[1])
        self.assertNotIn("prev", calls[0])

    def test_apply_edits_rejects_empty_long_unchanged(self):
        lines = [{"i": 0, "max_chars": 10}, {"i": 1, "max_chars": 10}, {"i": 2, "max_chars": 10}]
        draft = [("a", None, None), ("b", None, None), ("c", None, None)]
        out, n = apply_edits({"edits": [{"i": 0, "t": ""}, {"i": 1, "t": "x" * 50}, {"i": 2, "t": "c"}, {"i": 9, "t": "z"}]}, lines, draft)
        self.assertEqual((out, n), (draft, 0))


class CloudDubChainTests(unittest.TestCase):
    def setUp(self):
        if "aiohttp" not in sys.modules:
            try:
                import aiohttp  # noqa
            except ImportError:
                stub = types.ModuleType("aiohttp")
                for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
                    setattr(stub, n, type(n, (Exception,), {}))
                sys.modules["aiohttp"] = stub
        import cloud_dub
        self.cd = cloud_dub
        self._orig = (cloud_dub._gemini_translate, cloud_dub._groq_translate)
        import db
        db.set_setting("translator_order", "")
        import provmgr
        self._env = {k: os.environ.get(k) for k in ("GEMINI_API_KEY_1", "GROQ_API_KEY")}
        os.environ["GEMINI_API_KEY_1"] = "g" * 20          # provmgr: kalitsiz provayder o'tkazib yuboriladi
        os.environ["GROQ_API_KEY"] = "q" * 20
        provmgr.reset_all_for_tests()

    def tearDown(self):
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.cd._gemini_translate, self.cd._groq_translate = self._orig
        import db
        db.set_setting("translator_order", "")

    def test_gemini_first_then_groq(self):
        calls = []
        self.cd._gemini_translate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("gemini down"))
        self.cd._groq_translate = lambda *a, **k: calls.append("groq") or [("T", "male", "M1")]
        res = self.cd._llm_translate(["x"], "uz", [1.0])
        self.assertEqual(calls, ["groq"])
        self.assertEqual(res[0][0], "T")

    def test_order_setting_respected(self):
        import db
        db.set_setting("translator_order", "groq")
        order_called = []
        self.cd._gemini_translate = lambda *a, **k: order_called.append("gemini") or [("G", None, None)]
        self.cd._groq_translate = lambda *a, **k: order_called.append("groq") or [("Q", None, None)]
        self.cd._llm_translate(["x"], "uz", [1.0])
        db.set_setting("translator_order", "")
        self.assertEqual(order_called, ["groq"])

    def test_all_fail_raises_for_azure_google_fallback(self):
        self.cd._gemini_translate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("a"))
        self.cd._groq_translate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("b"))
        with self.assertRaises(RuntimeError):
            self.cd._llm_translate(["x"], "uz", [1.0])


if __name__ == "__main__":
    unittest.main()


class GateTests(unittest.TestCase):
    def test_shared_gate_caps_parallel_requests_and_rate_limit_slows_all(self):
        from tts.gate import Gate
        active = {"now": 0, "max": 0}

        async def handler_async(*a):
            return None

        class SlowTransport:
            calls = 0

            async def request(self, *a, **k):
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
                await asyncio.sleep(0.02)
                active["now"] -= 1
                SlowTransport.calls += 1
                return ok({"a": 1})

            async def aclose(self):
                pass
        gate = Gate(2)
        clients = [GeminiClient(Secret("k_gate_123456"), ["m"], SlowTransport(), sleep=nosleep, gate=gate) for _ in range(8)]

        async def go():
            await asyncio.gather(*[c.generate_json("s", "u") for c in clients])
        run(go())
        self.assertEqual(SlowTransport.calls, 8)
        self.assertLessEqual(active["max"], 2)

    def test_gate_per_key_is_reused_across_jobs(self):
        from geminitr import _gate_for
        g1 = _gate_for(Secret("same_key_abcdef"), lambda k: "")
        g2 = _gate_for(Secret("same_key_abcdef"), lambda k: "")
        g3 = _gate_for(Secret("other_key_abcdef"), lambda k: "")
        self.assertIs(g1, g2)
        self.assertIsNot(g1, g3)


class ParallelTranslateTests(unittest.TestCase):
    def test_chunks_run_concurrently_and_merge_in_original_order(self):
        import asyncio as aio
        import geminitr
        state = {"cur": 0, "max": 0}

        class Fake:
            used_model = "fake"

            async def generate_json(self, system, user, temp=0.4):
                u = json.loads(user)
                state["cur"] += 1
                state["max"] = max(state["max"], state["cur"])
                await aio.sleep(0.05)
                state["cur"] -= 1
                if "edits" in system.lower() and False:
                    return {}
                return {"translations": [{"i": l["i"], "t": "T:" + l["text"], "g": "m", "spk": "M1"} for l in u["lines"]]}
        texts = [f"line {i}" for i in range(130)]
        out, info = aio.run(geminitr.translate_all(texts, "uz", None, None, None, system_prompt="s",
                                                   char_budget=lambda s: 80, translator=Fake(), parallel=4))
        self.assertEqual([o[0] for o in out], ["T:" + t for t in texts])     # tartib saqlangan
        self.assertGreaterEqual(state["max"], 3)                              # haqiqatan parallel
        self.assertEqual((info["chunks"], info["parallel"]), (4, 4))
