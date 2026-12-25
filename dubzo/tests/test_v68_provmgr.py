"""Provider Manager (provmgr): plagin qo'shish, tartib, fallback, breaker, kvota cooldown, rate limit, hisob, health/test (MOCK adapterlar)."""
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, types, json
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = ":memory:"
for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "GROQ_API_KEY", "GEMINI_API_KEY_1", "PROVIDER_PLUGINS"):
    os.environ.pop(k, None)
try:
    import aiohttp
except ImportError:
    stub = types.ModuleType("aiohttp")
    for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(stub, n, type(n, (Exception,), {}))
    sys.modules["aiohttp"] = stub
import db, config as cfg, provmgr
from provmgr import Adapter, ProviderError
clock = [1_800_000_000.0]
provmgr._now = lambda: clock[0]; provmgr._sleep = lambda s: clock.__setitem__(0, clock[0] + s)
class Fake(Adapter):
    kinds = ("translate",); key_names = ("FAKE_KEY",)
    def __init__(self, name, behaviour=None, **kw):
        self.name = name; self.beh = behaviour or (lambda: None); self.n = 0
        for k, v in kw.items(): setattr(self, k, v)
    def translate(self, texts, target, slots, hints, budgets):
        self.n += 1; self.beh(); return [(self.name + ":" + t, None, None) for t in texts]
def mk(name, beh=None, **kw):
    os.environ["FAKE_KEY"] = "k" * 20
    return provmgr.register(Fake(name, beh, **kw))
def raiser(e):
    def f(): raise e
    return f
'''


def run_body(body: str, env: dict | None = None) -> str:
    e = dict(os.environ, DUBZO_ROOT=ROOT, **(env or {}))
    p = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=e, timeout=120)
    if p.returncode != 0:
        raise AssertionError(p.stdout[-1500:] + "\n" + p.stderr[-2500:])
    return p.stdout


class ProvMgrTests(unittest.TestCase):
    def test_builtins_and_plugin_registration_without_touching_existing_code(self):
        out = run_body(r'''
assert {"gemini", "groq", "cloudflare", "cloudflare_mt"} <= set(provmgr.names())
assert provmgr.order("translate") == ["gemini", "groq", "cloudflare"] and provmgr.order("stt") == ["groq", "cloudflare"]
assert provmgr.get("cloudflare_mt") and "cloudflare_mt" not in provmgr.order("translate")      # opt-in
# yangi provayder: faqat register(); standart tartib oxiriga qo'shiladi
mk("newapi")
assert provmgr.order("translate")[-1] == "newapi", provmgr.order("translate")
# adapter kontrakti: e'lon qilingan tur uchun metod yo'q -> rad
class Bad(Adapter):
    name = "bad"; kinds = ("stt",)
try:
    provmgr.register(Bad()); raise SystemExit("must fail")
except ValueError: pass
# plagin moduli PROVIDER_PLUGINS orqali yuklanadi
import tempfile
d = tempfile.mkdtemp(); open(d + "/myplug.py", "w").write("import provmgr\nclass P(provmgr.Adapter):\n    name='plug'; kinds=('translate',); key_names=()\n    def translate(self,t,*a): return [('P:'+x,None,None) for x in t]\nprovmgr.register(P())\n")
sys.path.insert(0, d); os.environ["PROVIDER_PLUGINS"] = "myplug,doesnotexist"
assert provmgr.load_plugins() == ["myplug"] and "plug" in provmgr.names()
cfg.put("translator_order", "plug"); assert provmgr.call("translate", "translate", ["a"], "uz", None, None, None) == [("P:a", None, None)]
print("OK")''')
        self.assertIn("OK", out)

    def test_fallback_priority_enable_disable_and_usage(self):
        out = run_body(r'''
a = mk("p1", raiser(RuntimeError("boom"))); b = mk("p2"); c = mk("p3")
cfg.put("translator_order", "p1,p2,p3")
r = provmgr.call("translate", "translate", ["x"], "uz", None, None, None)
assert r == [("p2:x", None, None)] and a.n == 1 and b.n == 1 and c.n == 0 and provmgr.last_used("translate") == "p2"
u1, u2 = provmgr.usage_today("p1"), provmgr.usage_today("p2")
assert (u1["calls"], u1["errors"], u1["ok"]) == (1, 1, 0) and (u2["calls"], u2["ok"]) == (1, 1), (u1, u2)
# o'chirilgan provayder chaqirilmaydi
provmgr.set_on("p2", False)
r = provmgr.call("translate", "translate", ["y"], "uz", None, None, None)
assert r[0][0] == "p3:y" and b.n == 1
provmgr.set_on("p2", True)
# prioritet o'zgartirish
provmgr.set_order("translate", ["p3", "p2"]); assert provmgr.order("translate") == ["p3", "p2"]
assert provmgr.call("translate", "translate", ["z"], "uz", None, None, None)[0][0] == "p3:z"
for bad in (["nope"], ["groq", "p3", "cloudflare_mt"][:0] + ["cloudflare_mt", "zzz"]):
    try: provmgr.set_order("translate", bad); raise SystemExit("must fail")
    except ValueError: pass
try: provmgr.set_order("tts", ["p1"]); raise SystemExit("must fail")
except ValueError: pass
# kalitsiz provayder jimgina o'tkazib yuboriladi, sabab xatoda ko'rinadi
os.environ.pop("FAKE_KEY"); 
try: provmgr.call("translate", "translate", ["q"], "uz", None, None, None); raise SystemExit("must fail")
except provmgr.ChainError as e: assert e.all_skipped and "FAKE_KEY kiritilmagan" in str(e), str(e)
print("OK")''')
        self.assertIn("OK", out)

    def test_breaker_quota_auth_and_rate_limit(self):
        out = run_body(r'''
flaky = {"on": True}
def beh():
    if flaky["on"]: raise RuntimeError("503")
a = mk("flaky", beh); b = mk("steady")
cfg.put("translator_order", "flaky,steady")
for i in range(3): provmgr.call("translate", "translate", ["x"], "uz", None, None, None)
assert a.n == 3
provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert a.n == 3, "3 xatodan keyin breaker ochiq: so'rov yuborilmaydi"
assert "circuit breaker" in provmgr.health("flaky")["reason"]
clock[0] += 31; flaky["on"] = False                      # 30 s dan keyin yarim-ochiq: urinib ko'radi va tiklanadi
provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert a.n == 4
assert provmgr.health("flaky")["state"] == "ENABLED"
# kvota: retry_at gacha cooldown, boshqa providerga o'tadi
q = mk("quota", raiser(ProviderError("quota", "daily limit", retry_at=clock[0] + 7200)))
cfg.put("translator_order", "quota,steady")
provmgr.call("translate", "translate", ["x"], "uz", None, None, None); n = q.n
provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert q.n == n, "cooldown paytida chaqirilmaydi"
assert provmgr.usage_today("quota")["quota_hits"] == 1 and provmgr.health("quota")["state"] == "COOLDOWN"
clock[0] += 7201; provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert q.n == n + 1
# auth: kalit almashtirilguncha to'xtaydi; reset bilan tiklanadi
au = mk("authbad", raiser(ProviderError("auth", "401")))
cfg.put("translator_order", "authbad,steady")
provmgr.call("translate", "translate", ["x"], "uz", None, None, None); m = au.n
clock[0] += 400; provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert au.n == m
provmgr.reset_provider("authbad"); provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert au.n == m + 1
# mijoz tomonidagi rate limit: limit to'lganda va kutish uzoq bo'lsa keyingi provayderga o'tadi
rl = mk("limited", rate_per_min=2); cfg.put("translator_order", "limited,steady")
for i in range(3): provmgr.call("translate", "translate", ["x"], "uz", None, None, None)
assert rl.n == 2 and provmgr.last_used("translate") == "steady"
clock[0] += 61; provmgr.call("translate", "translate", ["x"], "uz", None, None, None); assert rl.n == 3
print("OK")''')
        self.assertIn("OK", out)

    def test_health_test_and_no_secret_leak(self):
        out = run_body(r'''
SECRET = "cfTOKEN_secret_0123456789abcdef"
os.environ["CLOUDFLARE_API_TOKEN"] = SECRET; os.environ["CLOUDFLARE_ACCOUNT_ID"] = "ab" * 16
os.environ["GROQ_API_KEY"] = "gsk_" + "z" * 30
h = provmgr.health("cloudflare"); g = provmgr.health("groq")
assert h["state"] == "ENABLED" and h["keys"] == {"CLOUDFLARE_API_TOKEN": True, "CLOUDFLARE_ACCOUNT_ID": True} and g["state"] == "ENABLED"
assert provmgr.health("gemini")["state"] == "DISABLED" and "GEMINI_API_KEY_1" in provmgr.health("gemini")["reason"]
blob = json.dumps(provmgr.health("cloudflare")) + json.dumps(g) + provmgr.report()
assert SECRET not in blob and "gsk_zzzz" not in blob and ("ab" * 16) not in blob, "LEAK"
# test(): adapter tarmoq chaqiruvi (soxta transport); kalitsiz provayder tarmoqqa chiqmaydi
seen = []
provmgr.http_get_json = lambda url, headers, timeout=15.0: (seen.append((url, headers)) or (200, "{}"))
r = provmgr.test("groq"); assert r["ok"] and r["real"] and seen[0][0] == "https://api.groq.com/openai/v1/models"
assert seen[0][1]["Authorization"].startswith("Bearer gsk_")
n = len(seen); r = provmgr.test("gemini"); assert not r["ok"] and len(seen) == n
os.environ["GEMINI_API_KEY_1"] = "AIza" + "y" * 30
provmgr.http_get_json = lambda url, headers, timeout=15.0: (seen.append((url, headers)) or (403, "denied"))
r = provmgr.test("gemini"); assert not r["ok"] and "403" in r["detail"] and "AIza" not in seen[-1][0], "kalit URL'ga qo'yilmasligi kerak"
assert provmgr.test("nope")["ok"] is False
print("OK")''')
        self.assertIn("OK", out)


if __name__ == "__main__":
    unittest.main()
