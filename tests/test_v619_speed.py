"""v6.19 — tezlik: Gemini vaqt byudjeti/model xotirasi/brief o'tkazish, parallel STT bo'laklari, parallel jins tekshiruvi, PERF.
SINTETIK: transport soxta, vaqt haqiqiy (juda qisqa byudjetlar). Real API tezligi bu testlarda O'LCHANMAYDI."""
import asyncio, json, os, sys, threading, time, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x")
from tests import stubs  # noqa: E402
stubs.install()
import dialogue, geminitr, perf  # noqa: E402
from geminitr import Budget, GeminiClient, translate_all  # noqa: E402
from tests.helpers import FakeTransport  # noqa: E402
from tests.test_gemini import ok, nosleep, run  # noqa: E402
from tts.errors import TransientError  # noqa: E402
from tts.http import HttpResponse  # noqa: E402
from tts.redact import Secret  # noqa: E402


class Gem(unittest.TestCase):
    def setUp(self):
        geminitr.reset_state()

    def test_default_models_flash_first(self):
        self.assertIn("flash", geminitr.DEFAULT_MODELS[0])
        import config
        self.assertTrue(config.DEFAULTS["gemini_models"].split(",")[0].endswith("flash-latest") if hasattr(config, "DEFAULTS") else True)

    def test_budget_stops_retry_storm(self):
        """Hamma urinish 503: byudjet tugagach yangi urinish BOSHLANMAYDI (ilgari 5 model x 3 urinish)."""
        tr = FakeTransport(lambda *a: HttpResponse(503, b"busy"))
        c = GeminiClient(Secret("k_budget_1234567"), ["a", "b", "c", "d", "e"], tr, sleep=nosleep, budget=Budget(0.0001))
        time.sleep(0.01)
        with self.assertRaises(TransientError) as cm:
            run(c.generate_json("S", "U"))
        self.assertIn("byudjet", str(cm.exception))
        self.assertEqual(len(tr.calls), 0)

    def test_without_budget_old_behaviour_all_attempts(self):
        tr = FakeTransport(lambda *a: HttpResponse(503, b"busy"))
        c = GeminiClient(Secret("k_nobudget_123456"), ["a", "b"], tr, sleep=nosleep, retries=2)
        with self.assertRaises(TransientError):
            run(c.generate_json("S", "U"))
        self.assertEqual(len(tr.calls), 6)

    def test_last_good_model_first_and_dead_model_skipped(self):
        def h(method, url, headers, body, form):
            return HttpResponse(404, b"model not found") if "/m1:" in url else ok({"x": 1})
        tr = FakeTransport(h)
        key = Secret("k_memory_12345678")
        c1 = GeminiClient(key, ["m1", "m2"], tr, sleep=nosleep, use_cache=False)
        run(c1.generate_json("S", "U"))
        n1 = len(tr.calls)                                  # m1 (404) + m2
        c2 = GeminiClient(key, ["m1", "m2"], tr, sleep=nosleep, use_cache=False)
        run(c2.generate_json("S", "U"))
        self.assertEqual(len(tr.calls) - n1, 1)             # m1 qayta urinilmadi, to'g'ridan-to'g'ri m2
        self.assertIn("/m2:", tr.calls[-1]["url"])

    def test_brief_skipped_for_single_chunk_and_made_for_long(self):
        calls = []

        def h(method, url, headers, body, form):
            txt = body["contents"][0]["parts"][0]["text"]
            calls.append(txt)
            if '"lines"' in txt:
                n = len(__import__("json").loads(txt)["lines"])
                return ok({"translations": [{"i": i, "t": f"t{i}", "g": None, "spk": None} for i in range(n)]})
            return ok({"summary": "x"})

        def go(n):
            calls.clear()
            tr = GeminiClient(Secret("k_brief_123456789"), ["g"], FakeTransport(h), sleep=nosleep)
            texts = [f"line number {i}" for i in range(n)]
            run(translate_all(texts, "uz", [2.0] * n, None, None, system_prompt="SYS", char_budget=lambda s: 40, translator=tr))
            return [c for c in calls if '"lines"' not in c]
        self.assertEqual(go(30), [])                       # 30 qator: xulosa chaqiruvi yo'q
        self.assertEqual(len(go(80)), 1)                   # 80 qator (2 bo'lak): xulosa bor

    def test_reviewer_skipped_when_budget_low(self):
        def tr_h(*a, **k):
            return ok({"translations": [{"i": 0, "t": "Salom", "g": None, "spk": None}, {"i": 1, "t": "Yaxshi", "g": None, "spk": None}]})
        rev_tr = FakeTransport(lambda *a, **k: ok({"edits": []}))
        t = GeminiClient(Secret("translator_key_zz1"), ["g"], FakeTransport(tr_h), sleep=nosleep)
        r = GeminiClient(Secret("reviewer_key_zz22"), ["g"], rev_tr, sleep=nosleep)
        b = Budget(10.0)                                    # 25 s dan kam qoldi
        out, info = run(translate_all(["Hello", "Fine"], "uz", [2.0, 2.0], None, None, system_prompt="S", char_budget=lambda s: 40,
                                      translator=t, reviewer=r, budget=b))
        self.assertEqual(out[0][0], "Salom")
        self.assertEqual(len(rev_tr.calls), 0)
        self.assertTrue(info.get("review_skipped"))

    def test_perf_records_api_calls(self):
        j = perf.begin_job("t")
        j.mark("translation")
        tr = FakeTransport(lambda *a, **k: ok({"x": 1}))
        run(GeminiClient(Secret("k_perf_123456789"), ["g"], tr, sleep=nosleep, kind="translate").generate_json("S", "U"))
        s = j.finish()
        st = s["stages"][0]
        self.assertEqual((st["stage"], st["api_calls"], st["retries"]), ("translation", 1, 0))
        self.assertEqual(s["api"][0]["kind"], "translate")
        perf.adopt(None)


class SttParallel(unittest.TestCase):
    def run_rt(self, workers):
        seen, lock, active, peak = [], threading.Lock(), [0], [0]

        def transcribe(path, language=None):
            if path == "full":
                return [(0.0, 2.0, "hello there")]
            with lock:
                active[0] += 1
                peak[0] = max(peak[0], active[0])
            time.sleep(0.05)
            with lock:
                active[0] -= 1
            k = float(path.split("_")[1])
            return [(0.0, 1.0, f"gap {k:g}")]

        def cut(a, b):
            return f"gap_{a + 0.2:g}"
        regions = [(0.0, 2.0)] + [(10.0 * i, 10.0 * i + 1.5) for i in range(1, 9)]
        segs, meta = dialogue.robust_transcribe("full", transcribe, lambda: regions, cut, workers=workers)
        return segs, meta, peak[0]

    def test_parallel_same_result_as_sequential_and_ordered(self):
        s1, m1, p1 = self.run_rt(1)
        s4, m4, p4 = self.run_rt(4)
        self.assertEqual(s1, s4)
        self.assertEqual([x[0] for x in s4], sorted(x[0] for x in s4))
        self.assertEqual((p1, m1["gap_recovered"]), (1, m4["gap_recovered"]))
        self.assertGreater(p4, 1)

    def test_parallel_is_faster_than_sequential_real_clock(self):
        t = time.perf_counter(); self.run_rt(1); seq = time.perf_counter() - t
        t = time.perf_counter(); self.run_rt(4); par = time.perf_counter() - t
        self.assertLess(par, seq * 0.7, f"seq={seq:.2f}s par={par:.2f}s")


class GenderPrefetch(unittest.TestCase):
    def test_prefetched_votes_used_without_second_call(self):
        import cloud_dub
        from concurrent.futures import ThreadPoolExecutor
        calls = {"clips": 0, "run": 0}
        old_clips, old_run = cloud_dub._segment_clips, geminitr.segment_gender_run

        def fake_clips(video, segments, speakers, **k):
            calls["clips"] += 1
            self.assertTrue(all(speakers))                  # placeholder spikerlar bo'sh emas
            return {str(i): b"x" * 5000 for i in range(len(segments))}

        def fake_run(clips, **k):
            calls["run"] += 1
            return {k_: ("male", 0.9) for k_ in clips}
        cloud_dub._segment_clips, geminitr.segment_gender_run = fake_clips, fake_run
        try:
            segs = [(i * 3.0, i * 3.0 + 2.0, "hi") for i in range(4)]
            with ThreadPoolExecutor(1) as ex:
                fut = ex.submit(cloud_dub._prefetch_gender_votes, "v.mp4", segs, None)
            n, votes = fut.result(timeout=5)
            self.assertEqual((n, len(votes), calls), (4, 4, {"clips": 1, "run": 1}))
        finally:
            cloud_dub._segment_clips, geminitr.segment_gender_run = old_clips, old_run


if __name__ == "__main__":
    unittest.main()
