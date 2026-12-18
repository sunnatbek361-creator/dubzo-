"""Cloudflare Workers AI adapteri — MOCK testlar (soxta transport; HAQIQIY Cloudflare chaqirilmaydi: token yo'q).
Javob shakllari Cloudflare hujjatlaridan olingan; haqiqiy API bilan moslik token kiritilgach `/cf test` bilan tekshiriladi.
Har test alohida subprocess (muhit va holat ifloslanmasin)."""
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, types, json, logging
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = ":memory:"
for k in ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID", "CLOUDFLARE_AI_MODEL", "GROQ_API_KEY"):
    os.environ.pop(k, None)
try:
    import aiohttp
except ImportError:
    stub = types.ModuleType("aiohttp")
    for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(stub, n, type(n, (Exception,), {}))
    sys.modules["aiohttp"] = stub
import cfai, db, config as cfg
from tts import redact
TOKEN = "cfTOKEN_secret_0123456789abcdef"
ACC = "a1b2c3d4" * 4
def enable(tok=TOKEN):
    os.environ["CLOUDFLARE_API_TOKEN"] = tok; os.environ["CLOUDFLARE_ACCOUNT_ID"] = ACC
calls, sleeps, vcalls = [], [], []
VERIFY = {"h": lambda url: (200, {"success": True, "errors": [], "messages": [], "result": {"id": "t" * 32, "status": "active"}})}
cfai._sleep = lambda s: sleeps.append(s)
def ok(result): return 200, {"result": result, "success": True, "errors": [], "messages": []}
def err(status, code, msg): return status, {"result": None, "success": False, "errors": [{"code": code, "message": msg}], "messages": []}
def install(handler):
    def tr(url, headers, body, timeout):
        if "tokens/verify" in url:
            vcalls.append(url)
            return VERIFY["h"](url)
        calls.append((url, headers, json.loads(body.decode()) if body else None))
        return handler(len(calls), url, headers, calls[-1][2])
    cfai.transport = tr
    cfai.reset_for_tests(); calls.clear(); vcalls.clear()
'''


def run_body(body: str, extra_env: dict | None = None) -> str:
    env = dict(os.environ, DUBZO_ROOT=ROOT, **(extra_env or {}))
    p = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=120)
    if p.returncode != 0:
        raise AssertionError(p.stdout[-1500:] + "\n" + p.stderr[-2500:])
    return p.stdout


class CfAiTests(unittest.TestCase):
    def test_no_token_disabled_and_system_continues(self):
        out = run_body(r'''
install(lambda n, *a: ok({"response": "x"}))
s = cfai.status()
assert s["state"] == "DISABLED" and "CLOUDFLARE_API_TOKEN" in s["reason"], s
assert not cfai.enabled() and not s["token_set"]
try:
    cfai.chat([{"role": "user", "content": "hi"}]); raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "config"
assert calls == [], "token yo'q: tarmoqqa chiqmasligi kerak"
# token bor, account yo'q
os.environ["CLOUDFLARE_API_TOKEN"] = TOKEN
assert "ACCOUNT_ID" in cfai.disabled_reason()
os.environ["CLOUDFLARE_ACCOUNT_ID"] = "short"
assert "formati" in cfai.disabled_reason()
# cloud_dub: cloudflare jimgina o'tkaziladi, mavjud tarjimon xatosi o'zgarmaydi
os.environ.pop("CLOUDFLARE_API_TOKEN")
import cloud_dub as cd
cfg.put("translator_order", "groq,cloudflare")
try:
    cd._llm_translate(["a"], "uz", None); raise SystemExit("must fail")
except RuntimeError as e:
    assert "groq" in str(e) and "cloudflare: CLOUDFLARE_API_TOKEN kiritilmagan" in str(e), str(e)   # sabablar aniq ko'rsatiladi
cfg.put("translator_order", "cloudflare")
try:
    cd._llm_translate(["a"], "uz", None); raise SystemExit("must fail")
except RuntimeError as e:
    assert "sozlanmagan" in str(e)
try:
    cd.transcribe("/nonexistent.mp3"); raise SystemExit("must fail")
except RuntimeError as e:
    assert "GROQ_API_KEY kiritilmagan" in str(e)
assert calls == []
print("OK")''')
        self.assertIn("OK", out)

    def test_wrong_token_diagnostics_and_no_retry_storm(self):
        out = run_body(r'''
enable("wrongTOKEN_0123456789abcdefghij")
install(lambda n, *a: err(403, 10000, "Authentication error"))
VERIFY["h"] = lambda url: err(401, 1000, "Invalid API Token")
r = cfai.self_test()
assert r["ok"] is False and r["kind"] == "auth" and "Workers AI" in r["hint"], r
assert len(vcalls) == 2 and "/accounts/" in vcalls[0] and vcalls[1].endswith("/user/tokens/verify"), vcalls   # ikkala endpoint sinaldi
assert r["verify"]["ok"] is False and r["real"] is False
assert cfai.status()["state"] == "DISABLED" and "rad etilgan" in cfai.status()["reason"]
n = len(calls); assert n == 0, n                        # verify rad etdi: model so'rovi yuborilmaydi
try:
    cfai.chat([{"role": "user", "content": "x"}])
except cfai.CFError as e:
    assert e.kind == "config"
assert len(calls) == n, "rad etilgan token bilan yana so'rov ketmasligi kerak"
# yangi token kiritilsa qayta yoqiladi
enable(TOKEN)
VERIFY["h"] = lambda url: ok({"id": "t" * 32, "status": "active"}) if "/user/" in url else err(401, 1000, "not an account token")
install(lambda n, *a: ok({"response": "pong"}))
r = cfai.self_test()
assert r["ok"] is True and r["verify"]["scope"] == "user" and r["verify"]["ok"], r      # user-token: ikkinchi endpoint ishladi
VERIFY["h"] = lambda url: ok({"id": "t" * 32, "status": "expired"})
cfai.reset_for_tests(); r = cfai.self_test()
assert r["ok"] is False and r["kind"] == "auth" and "expired" in r["verify"]["detail"], r
print("OK")''')
        self.assertIn("OK", out)

    def test_success_request_shape_and_token_never_leaks(self):
        out = run_body(r'''
enable()
install(lambda n, *a: ok({"response": "pong", "usage": {"prompt_tokens": 3}}))
r = cfai.self_test()
assert r["ok"] and r["sample"] == "pong", r
url, headers, body = calls[0]
assert url == f"https://api.cloudflare.com/client/v4/accounts/{ACC}/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast", url
assert headers["Authorization"] == "Bearer " + TOKEN
assert body["messages"][0]["role"] == "user"
# model sozlamasi (env CLOUDFLARE_AI_MODEL)
os.environ["CLOUDFLARE_AI_MODEL"] = "@cf/meta/llama-3.1-8b-instruct"
cfai.chat([{"role": "user", "content": "model?"}])
assert calls[-1][0].endswith("/ai/run/@cf/meta/llama-3.1-8b-instruct"), calls[-1][0]
# noto'g'ri model nomi tarmoqqa chiqmaydi (URL inyeksiyasi)
n = len(calls)
try:
    cfai.run("../../evil", {}, "llm"); raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "model"
assert len(calls) == n
# token hech qayerda ko'rinmaydi
import io
buf = io.StringIO(); h = logging.StreamHandler(buf); logging.getLogger().addHandler(h); logging.getLogger().setLevel(logging.DEBUG)
redact.install_log_redaction()
logging.warning("provider xatosi: Authorization: Bearer %s / %s", TOKEN, TOKEN)
st = json.dumps(cfai.status())
assert TOKEN not in st and TOKEN not in buf.getvalue() and TOKEN not in repr(cfai.models()), "LEAK"
assert ACC not in st
# xato matnida token bo'lsa ham yashiriladi
install(lambda n, *a: err(400, 7000, "bad request token=" + TOKEN))
try:
    cfai.chat([{"role": "user", "content": "x"}]); raise SystemExit("must fail")
except cfai.CFError as e:
    assert TOKEN not in str(e), str(e)
assert TOKEN not in json.dumps(cfai.status())
print("OK")''')
        self.assertIn("OK", out)

    def test_quota_exhausted_falls_to_next_provider_and_recovers(self):
        out = run_body(r'''
enable()
os.environ["GEMINI_API_KEY_1"] = "g" * 20; os.environ["GROQ_API_KEY"] = "q" * 20
import time, cloud_dub as cd, provmgr
cfai._now = provmgr._now = lambda: 1_800_000_000.0
install(lambda n, *a: err(429, 3036, "you have used up your daily free allocation of 10,000 neurons"))
cfg.put("translator_order", "gemini,cloudflare,groq")
def boom(*a, **k): raise RuntimeError("gemini down")
cd._gemini_translate = boom
cd._groq_translate = lambda texts, target, slots, hints=None, budgets=None: [("GROQ:" + t, None, None) for t in texts]
res = cd._llm_translate(["salom", "dunyo"], "uz", [2.0, 2.0])
assert res[0][0] == "GROQ:salom", res                    # cloudflare quota -> groq ga o'tdi
assert len(calls) == 1, "quota: qayta urinish yo'q"
s = cfai.status()
assert s["state"] == "COOLDOWN" and s["errors"].get("quota") == 1, s
cd._llm_translate(["x"], "uz", None); assert len(calls) == 1, "cooldown paytida Cloudflare'ga so'rov yo'q"
# 00:00 UTC dan keyin yana urinadi
cfai._now = provmgr._now = lambda: 1_800_000_000.0 + 86400
install(lambda n, *a: ok({"response": json.dumps({"translations": [{"i": 0, "t": "CF", "g": "m", "spk": "A"}]})}))
cfai._state["quota_until"] = 0.0
cfg.put("translator_order", "cloudflare")
r = cd._llm_translate(["x"], "uz", [2.0])
assert r == [("CF", "male", "A")], r
print("OK")''')
        self.assertIn("OK", out)

    def test_retry_backoff_and_exhaustion(self):
        out = run_body(r'''
enable()
# 429 (rate) ikki marta, keyin muvaffaqiyat
install(lambda n, *a: err(429, 0, "slow down") if n < 3 else ok({"response": "fine"}))
assert cfai.chat([{"role": "user", "content": "a"}], use_cache=False) == "fine"
assert len(calls) == 3 and sleeps == [1, 2], (len(calls), sleeps)
assert cfai.status()["retries"] == 2
# 5xx doimiy: urinishlar tugagach xato (kind=server)
sleeps.clear(); calls.clear(); install(lambda n, *a: (503, {"_raw": "unavailable"}))
try:
    cfai.chat([{"role": "user", "content": "b"}], use_cache=False); raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "server" and e.status == 503
assert len(calls) == 3
# timeout
calls.clear()
def to(n, *a): raise cfai.CFError("timeout", "timeout")
install(to)
try:
    cfai.chat([{"role": "user", "content": "c"}], use_cache=False); raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "timeout"
assert len(calls) == 3
# kontekst/model xatolari qayta urinilmaydi
for st, code, kind in ((403, 5035, "plan"), (400, 5007, "model"), (400, 5004, "input")):
    calls.clear(); install(lambda n, *a, st=st, code=code: err(st, code, "x"))
    try:
        cfai.chat([{"role": "user", "content": "d"}], use_cache=False); raise SystemExit("must fail")
    except cfai.CFError as e:
        assert e.kind == kind, (e.kind, kind)
    assert len(calls) == 1
# 3040 (sig'im) qayta uriniladi
calls.clear(); install(lambda n, *a: err(429, 3040, "capacity") if n == 1 else ok({"response": "ok"}))
assert cfai.chat([{"role": "user", "content": "e"}], use_cache=False) == "ok" and len(calls) == 2
# plan xatosi auth sifatida o'chirib qo'ymaydi
assert cfai.status()["state"] == "ENABLED"
print("OK")''')
        self.assertIn("OK", out)

    def test_cache_memory_and_persistent_translation(self):
        out = run_body(r'''
enable()
install(lambda n, *a: ok({"response": "cached"}))
m = [{"role": "user", "content": "same"}]
cfai.chat(m); cfai.chat(m); assert len(calls) == 1 and cfai.status()["cache_hits"] == 1
import cloud_dub as cd, trcache
reply = {"translations": [{"i": 0, "t": "Salom", "g": "f", "spk": "a"}, {"i": 1, "t": "Dunyo", "g": "male", "spk": "B"}]}
install(lambda n, *a: ok({"response": "```json\n" + json.dumps(reply) + "\n```"}))
cache = trcache.DbCache()
kw = dict(system_prompt="sys", char_budget=lambda s: 80, cache=cache)
hints = [("female", 220.0, False, 1.0), (None, None, False, 1.0)]
r1 = cfai.translate_lines(["hello", "world"], "uz", [2.0, 2.0], hints, None, **kw)
assert r1 == [("Salom", "female", "A"), ("Dunyo", "male", "B")], r1
body = calls[0][2]; user = json.loads(body["messages"][1]["content"])
assert body["messages"][0]["content"] == "sys" and user["lines"][0]["ag"] == "f" and user["lines"][1]["ag"] == "?", user
n = len(calls)
r2 = cfai.translate_lines(["hello", "world"], "uz", [2.0, 2.0], hints, None, **kw)
assert r2 == r1 and len(calls) == n, "doimiy kesh: ikkinchi marta API'ga bormaydi"
# to'liq bo'lmagan javob = xato (jim qabul qilinmaydi)
install(lambda n, *a: ok({"response": json.dumps({"translations": [{"i": 0, "t": "faqat bitta"}]})}))
try:
    cfai.translate_lines(["x1", "x2"], "uz", None, None, None, system_prompt="s2", char_budget=lambda s: 80)
    raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "response"
install(lambda n, *a: ok({"response": "not json at all"}))
try:
    cfai.translate_lines(["y1"], "uz", None, None, None, system_prompt="s3", char_budget=lambda s: 80)
    raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "response"
print("OK")''')
        self.assertIn("OK", out)

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg yo'q")
    def test_transcription_chunks_offsets_and_fallback(self):
        out = run_body(r'''
import base64, subprocess, tempfile
enable()
wd = tempfile.mkdtemp(); mp3 = wd + "/a.mp3"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300:d=70", mp3], check=True)
cfg.put("cloudflare_stt_chunk", "30")
def h(n, url, headers, body):
    raw = base64.b64decode(body["audio"])
    assert raw[:3] == b"ID3" or raw[0] == 0xFF, "mp3 emas"
    assert body["model"] if "model" in body else True
    return ok({"text": "t%d" % n, "segments": [{"start": 0.5, "end": 2.0, "text": " gap%d " % n}], "transcription_info": {"language": "uz"}})
install(h)
segs = cfai.transcribe(mp3, 70.0, language="uz")
assert [round(s[0], 1) for s in segs] == [0.5, 30.5, 60.5] and segs[0][2] == "gap1", segs
assert "whisper-large-v3-turbo" in calls[0][0] and calls[0][2]["language"] == "uz"
# segmentsiz javob: butun matn bo'lak oralig'iga qo'yiladi
install(lambda n, *a: ok({"text": "faqat matn"}))
s2 = cfai.transcribe(mp3, 20.0)
assert s2 and s2[0][2] == "faqat matn"
# qo'llanmaydigan model: aniq xato, so'rov ketmaydi
cfg.put("cloudflare_stt_model", "@cf/openai/whisper")
install(lambda n, *a: ok({"text": "x"}))
try:
    cfai.transcribe(mp3, 10.0); raise SystemExit("must fail")
except cfai.CFError as e:
    assert e.kind == "unsupported"
assert calls == []
cfg.put("cloudflare_stt_model", "@cf/openai/whisper-large-v3-turbo")
# cloud_dub.transcribe: Groq kalit yo'q -> Cloudflare; Groq xato -> Cloudflare; Groq ishlasa -> Cloudflare ishlatilmaydi
import cloud_dub as cd
install(h)
assert cd.transcribe(mp3)[0][2] == "gap1"
cfg.put("groq_api_key", "gsk_" + "x" * 30)
def groq_fail(p, k): raise RuntimeError("Groq 500")
cd._groq_transcribe = groq_fail
n = len(calls); assert cd.transcribe(mp3)[0][2].startswith("gap") and len(calls) > n
cd._groq_transcribe = lambda p, k: [(0.0, 1.0, "GROQ")]
n = len(calls); assert cd.transcribe(mp3) == [(0.0, 1.0, "GROQ")] and len(calls) == n
print("OK")''')
        self.assertIn("OK", out)

    def test_m2m_optin_and_config_keystore_validation(self):
        out = run_body(r'''
enable()
install(lambda n, url, h_, b: ok({"translated_text": "Salom " + b["text"]}))
assert cfai.m2m_translate(["a", "b"], "uz", "en") == ["Salom a", "Salom b"]
assert calls[0][2] == {"text": "a", "source_lang": "en", "target_lang": "uz"} and "m2m100" in calls[0][0]
import cloud_dub as cd
cfg.put("translator_order", "cloudflare_mt")
assert cd._llm_translate(["q"], "uz", None) == [("Salom q", None, None)]
# config / keystore
for bad in ("llama", "@cf/../x", "http://evil/x"):
    try:
        cfg.clean_setting("cloudflare_ai_model", bad); raise SystemExit("must fail " + bad)
    except ValueError:
        pass
assert cfg.clean_setting("cloudflare_ai_model", "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
try:
    cfg.clean_setting("cloudflare_stt_chunk", "5"); raise SystemExit("must fail")
except ValueError:
    pass
from tts import keystore
found, skipped = keystore.parse_env_block("CLOUDFLARE_API_TOKEN=%s\nCLOUDFLARE_ACCOUNT_ID=%s\nBOT_TOKEN=123456:abcdefghijklmnopqrstuvwxyzABCDEFGH" % (TOKEN, ACC))
assert set(found) == {"CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"}, found
assert keystore.env_name("cloudflare") == "CLOUDFLARE_API_TOKEN"
# token/account sozlamalar ro'yxati (CHAT_SETTINGS) ichida emas -> /set orqali ochiq matnda kirmaydi
assert "cloudflare_api_token" not in cfg.EDITABLE and "cloudflare_account_id" not in cfg.EDITABLE
# Mini App/API manbalarida Cloudflare kalitlariga havola yo'q
for f in ("api.py", "miniapp/index.html"):
    src = open(os.path.join(os.environ["DUBZO_ROOT"], f), encoding="utf-8").read().lower()
    assert "cloudflare_api_token" not in src and "cfai" not in src, f
print("OK")''')
        self.assertIn("OK", out)

    def test_existing_translation_path_unchanged_when_cf_disabled(self):
        out = run_body(r'''
import cloud_dub as cd
os.environ["GEMINI_API_KEY_1"] = "g" * 20; os.environ["GROQ_API_KEY"] = "q" * 20
install(lambda n, *a: ok({"response": "x"}))
cfg.put("translator_order", "gemini,groq,cloudflare")
cd._gemini_translate = lambda *a, **k: [("G:" + t, "male", "A") for t in a[0]]
cd._groq_translate = lambda *a, **k: (_ for _ in ()).throw(AssertionError("groq chaqirilmasligi kerak"))
assert cd._llm_translate(["z"], "uz", None) == [("G:z", "male", "A")]
assert calls == []
# default tartib cloudflare'ni oxirida saqlaydi
assert cfg.DEFAULTS["translator_order"].split(",") == ["gemini", "groq", "cloudflare"]
print("OK")''')
        self.assertIn("OK", out)

    def test_vtt_fallback_when_segments_missing_or_malformed(self):
        """Hujjatda segment maydonlari yozilmagan (faqat text/vtt/word_count) -> vtt, so'ng text bo'yicha zaxira (MOCK)."""
        out = run_body(r'''
vtt = "WEBVTT\n\n00:00:01.500 --> 00:00:03.000\nsalom dunyo\n\n00:00:03.000 --> 00:00:05.250\nqalaysan\nbrat\n"
assert cfai._parse_vtt(vtt) == [(1.5, 3.0, "salom dunyo"), (3.0, 5.25, "qalaysan brat")], cfai._parse_vtt(vtt)
assert cfai._parse_vtt("") == [] and cfai._parse_vtt("garbage") == []
print("OK")''')
        self.assertIn("OK", out)

    def test_default_http_transport_against_local_server(self):
        """Standart (stdlib) transport: haqiqiy HTTP orqali (lokal server, Cloudflare EMAS) — URL, sarlavha, JSON, 4xx/5xx, timeout."""
        out = run_body(r'''
import threading, time
from http.server import BaseHTTPRequestHandler, HTTPServer
seen = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        n = int(self.headers.get("content-length", 0)); body = json.loads(self.rfile.read(n))
        seen.append((self.path, self.headers.get("Authorization"), body))
        mode = body["messages"][0]["content"]
        if mode == "slow": time.sleep(2)
        code, payload = 200, {"result": {"response": "hello"}, "success": True, "errors": [], "messages": []}
        if mode == "auth": code, payload = 403, {"success": False, "errors": [{"code": 10000, "message": "Authentication error"}], "result": None}
        if mode == "quota": code, payload = 429, {"success": False, "errors": [{"code": 3036, "message": "daily free allocation"}], "result": None}
        if mode == "html": code, payload = 502, None
        raw = json.dumps(payload).encode() if payload is not None else b"<html>bad gateway</html>"
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw)
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
cfai.API_BASE = "http://127.0.0.1:%d/client/v4" % srv.server_port
enable(); cfai.reset_for_tests()
assert cfai.chat([{"role": "user", "content": "hi"}], use_cache=False) == "hello"
assert seen[0][0] == "/client/v4/accounts/%s/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast" % ACC and seen[0][1] == "Bearer " + TOKEN
try: cfai.chat([{"role": "user", "content": "auth"}], use_cache=False); raise SystemExit("x")
except cfai.CFError as e: assert e.kind == "auth" and e.status == 403
enable("otherTOKEN_0123456789abcdefgh")
try: cfai.chat([{"role": "user", "content": "quota"}], use_cache=False); raise SystemExit("x")
except cfai.CFError as e: assert e.kind == "quota"
cfai._state["quota_until"] = 0.0
cfai._sleep = lambda s: None
try: cfai.chat([{"role": "user", "content": "html"}], use_cache=False); raise SystemExit("x")
except cfai.CFError as e: assert e.kind == "server", e.kind
try: cfai.run(cfai.models()["llm"], {"messages": [{"role": "user", "content": "slow"}]}, "llm", timeout=0.5, retries=0); raise SystemExit("x")
except cfai.CFError as e: assert e.kind == "timeout", e.kind
cfai.API_BASE = "http://127.0.0.1:1/client/v4"
try: cfai.run(cfai.models()["llm"], {"messages": []}, "llm", retries=0); raise SystemExit("x")
except cfai.CFError as e: assert e.kind == "network", e.kind
print("OK")''')
        self.assertIn("OK", out)


if __name__ == "__main__":
    unittest.main()
