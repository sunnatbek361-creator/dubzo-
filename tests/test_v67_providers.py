"""Provayder registry + router: MOCK (soxta provayder funksiyalari, soxta soat). Haqiqiy tashqi API chaqirilmaydi."""
import asyncio
import os
import sqlite3
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["BOT_TOKEN"] = "1:testtoken"
import db  # noqa: E402
import providers as pv  # noqa: E402

pv._init()
import itertools
_CNT = itertools.count()


def nextkey():
    return f"fakekey_{next(_CNT):05d}_abcdefgh"


def run(c):
    return asyncio.run(c)


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    async def sleep(self, s):
        self.t += s


class T(unittest.TestCase):
    def setUp(self):
        for t in ("api_keys", "api_providers"):
            db._x(f"DELETE FROM {t}")
        self.ck = FakeClock()
        self.r = pv.Router(clock=self.ck, sleep=self.ck.sleep, retry_base=1.0)

    def prov(self, name, prio=10, kind="translation", keys=1, **kw):
        pv.add_provider(kind, name, "", prio, **kw)
        return [pv.add_key(name, nextkey()) for _ in range(keys)]

    def test_keys_encrypted_and_never_in_listing(self):
        self.prov("a")
        raw = db._x("SELECT secret_enc FROM api_keys", (), "one")["secret_enc"]
        self.assertNotIn("fakekey", raw)
        self.assertTrue(pv.decrypt(raw).startswith("fakekey_"))
        self.assertNotIn("fakekey", pv.report())
        self.assertNotIn("secret", str(pv.listing()[0]["keys"][0]).replace("secret_enc", ""))

    def test_no_artificial_key_limit(self):
        self.prov("many", keys=30)
        self.assertEqual(len(pv.listing()[0]["keys"]), 30)

    def test_priority_then_fallback_on_5xx(self):
        self.prov("low", 20)
        self.prov("high", 5)
        used = []

        async def fn(p, key):
            used.append(p["name"])
            if p["name"] == "high":
                raise pv.ProviderError(503)
            return "ok"
        res, name = run(self.r.call("translation", fn))
        self.assertEqual((res, name, used), ("ok", "low", ["high", "low"]))

    def test_429_backoff_then_success_and_waits(self):
        self.prov("p")
        n = {"c": 0}

        async def fn(p, key):
            n["c"] += 1
            if n["c"] < 3:
                raise pv.ProviderError(429)
            return "ok"
        t0 = self.ck.t
        self.assertEqual(run(self.r.call("translation", fn))[0], "ok")
        self.assertEqual(n["c"], 3)
        self.assertGreaterEqual(self.ck.t - t0, 3.0)                  # 1s + 2s backoff

    def test_429_exhausted_moves_to_next_key(self):
        ids = self.prov("p", keys=2)
        seen = []

        async def fn(p, key):
            seen.append(key)
            if len(set(seen)) == 1:
                raise pv.ProviderError(429, retry_after=1)
            return "ok"
        run(self.r.call("translation", fn))
        self.assertEqual(len(set(seen)), 2)

    def test_quota_exhausted_switches_provider(self):
        self.prov("small", 1, daily_quota=2)
        self.prov("big", 2)
        names = []

        async def fn(p, key):
            names.append(p["name"])
            return 1
        for _ in range(4):
            run(self.r.call("translation", fn))
        self.assertEqual(names, ["small", "small", "big", "big"])

    def test_auth_error_disables_key_and_uses_next(self):
        ids = self.prov("p", keys=2)

        async def fn(p, key):
            if key == pv.decrypt(db._x("SELECT secret_enc FROM api_keys WHERE id=?", (ids[0],), "one")["secret_enc"]):
                raise pv.ProviderError(401)
            return "ok"
        for _ in range(2):
            self.assertEqual(run(self.r.call("translation", fn))[0], "ok")
        self.assertEqual(db._x("SELECT enabled FROM api_keys WHERE id=?", (ids[0],), "one")["enabled"], 0)

    def test_circuit_breaker_opens_and_recovers(self):
        self.prov("flaky", 1, keys=4)
        self.prov("stable", 2)
        calls = []

        async def fn(p, key):
            calls.append(p["name"])
            if p["name"] == "flaky":
                raise asyncio.TimeoutError()
            return "ok"
        run(self.r.call("translation", fn))                            # flaky 3 marta xato -> breaker, keyin stable
        self.assertEqual(calls.count("flaky"), 3)
        calls.clear()
        run(self.r.call("translation", fn))
        self.assertEqual(calls, ["stable"])                            # breaker ochiq: flaky chetlab o'tildi
        self.ck.t += 31
        calls.clear()
        run(self.r.call("translation", fn))
        self.assertEqual(calls[0], "flaky")                            # vaqt o'tgach yana sinab ko'riladi

    def test_per_key_concurrency_one(self):
        self.prov("p", concurrency=1)
        cur = {"n": 0, "max": 0}

        async def fn(p, key):
            cur["n"] += 1
            cur["max"] = max(cur["max"], cur["n"])
            await asyncio.sleep(0.02)
            cur["n"] -= 1
            return 1

        async def many():
            r = pv.Router()
            await asyncio.gather(*[r.call("translation", fn) for _ in range(6)])
        run(many())
        self.assertEqual(cur["max"], 1)

    def test_rate_limit_per_minute(self):
        self.prov("p", 1, rate_per_min=2)
        self.prov("q", 2)
        names = []

        async def fn(p, key):
            names.append(p["name"])
            return 1
        for _ in range(3):
            run(self.r.call("translation", fn))
        self.assertEqual(names, ["p", "p", "q"])

    def test_all_down_raises_not_hang_and_other_kinds_isolated(self):
        self.prov("t", kind="tts")

        async def bad(p, key):
            raise pv.ProviderError(500)
        with self.assertRaises(pv.NoProvider):
            run(self.r.call("translation", bad))                       # translation provayderi yo'q
        with self.assertRaises(pv.NoProvider):
            run(self.r.call("tts", bad))

    def test_validation(self):
        for bad in (("zzz", "x"), ("tts", "Bad Name!"), ("tts", "ok", "http://insecure")):
            with self.assertRaises(ValueError):
                pv.add_provider(*bad)
        self.prov("dup")
        with self.assertRaises(ValueError):
            pv.add_provider("tts", "dup")
        with self.assertRaises(ValueError):
            pv.add_key("dup", "short")


if __name__ == "__main__":
    unittest.main()
