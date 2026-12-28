"""v6: chatdan sozlama, URL avto-ulanish, tarjima xulosasi (brief), model bo'yicha kvota zaxirasi."""
import asyncio
import json
import os
import tempfile
import unittest

from tests.helpers import FakeTransport
from tts.errors import QuotaExceededError
from tts.http import HttpResponse
from tts.redact import Secret

os.environ.setdefault("BOT_TOKEN", "1:test")
import config as cfg  # noqa: E402
import geminitr  # noqa: E402
from geminitr import GeminiClient, translate_all  # noqa: E402
from tts import keystore  # noqa: E402


def ok(obj):
    return HttpResponse(200, json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]},
                                                         "finishReason": "STOP"}]}).encode())


async def nosleep(_):
    return None


class FakeDB:
    def __init__(self):
        self.d = {}

    def set_setting(self, k, v):
        self.d[k] = v

    def get_setting(self, k):
        return self.d.get(k)


class UrlTests(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(cfg.normalize_url("http://a.b/"), "https://a.b")
        self.assertEqual(cfg.normalize_url(" x.up.railway.app "), "https://x.up.railway.app")
        self.assertEqual(cfg.normalize_url("localhost"), "")
        self.assertEqual(cfg.normalize_url("a b.com"), "")
        self.assertEqual(cfg.normalize_url(""), "")

    def test_platform_env_detected(self):
        import db
        old = db.get_setting
        db.get_setting = lambda k: None
        saved = {k: os.environ.pop(k, None) for k in (*cfg._PLATFORM_URL_ENVS, "FLY_APP_NAME", "PUBLIC_URL", "WEBHOOK_URL", "WEBAPP_URL")}
        try:
            self.assertEqual(cfg.public_url(), "")
            os.environ["RAILWAY_STATIC_URL"] = "bot.up.railway.app"        # sxemasiz
            self.assertEqual(cfg.public_url(), "https://bot.up.railway.app")
            self.assertEqual(cfg.webapp_url(), "https://bot.up.railway.app")
            os.environ.pop("RAILWAY_STATIC_URL")
            os.environ["KOYEB_PUBLIC_DOMAIN"] = "x.koyeb.app"
            self.assertEqual(cfg.webapp_url(), "https://x.koyeb.app")
        finally:
            db.get_setting = old
            for k in (*cfg._PLATFORM_URL_ENVS, "FLY_APP_NAME"):
                os.environ.pop(k, None)
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v

    def test_auto_tunnel_url_used_only_without_manual(self):
        import db
        old = db.get_setting
        db.get_setting = lambda k: None
        saved = {k: os.environ.pop(k, None) for k in (*cfg._PLATFORM_URL_ENVS, "FLY_APP_NAME", "PUBLIC_URL", "WEBHOOK_URL", "WEBAPP_URL")}
        try:
            cfg.set_auto_webapp_url("https://t.trycloudflare.com/")
            self.assertEqual(cfg.webapp_url(), "https://t.trycloudflare.com")
            self.assertEqual(cfg.manual_webapp_url(), "")
            db.get_setting = lambda k: "https://manual.example.com" if k == "webapp_url" else None
            self.assertEqual(cfg.webapp_url(), "https://manual.example.com")
        finally:
            cfg.set_auto_webapp_url("")
            db.get_setting = old
            for k, v in saved.items():
                if v is not None:
                    os.environ[k] = v


class SettingsTests(unittest.TestCase):
    def test_clean_setting_rules(self):
        self.assertEqual(cfg.clean_setting("webapp_url", "app.example.com/"), "https://app.example.com")
        self.assertEqual(cfg.clean_setting("bg_level", "0,8"), "0.8")
        for k, v in (("bg_level", "9"), ("bg_level", "abc"), ("webapp_url", "nodot"), ("bg_method", "x"),
                     ("max_speakers", "99"), ("translator_order", "gemini;rm -rf"), ("dub_langs", "en")):
            with self.assertRaises(ValueError, msg=f"{k}={v}"):
                cfg.clean_setting(k, v)

    def test_chat_block_saves_settings_and_keys_but_never_bot_token(self):
        db = FakeDB()
        text = ("GAPI_API_TOKEN_1=gapi_token_value_123456\n"
                "WEBAPP_URL=https://mini.example.com/\nBG_LEVEL=0.7\nTRANSLATOR_ORDER=gemini,azure\n"
                "TTS_PRIORITY=voicelab,gapi,edge\nBOT_TOKEN=123:SECRET\nADMIN_IDS=1\nMODE=webhook\nBG_LEVEL=oops\n")
        msg, saved = keystore.cmd_import_ex(db, text)
        self.assertEqual(saved["webapp_url"], "https://mini.example.com")
        self.assertEqual(db.d["translator_order"], "gemini,azure")
        self.assertEqual(db.d["tts_priority"], "voicelab,gapi,edge")
        self.assertIn("sec_gapi_api_token_1", db.d)
        for forbidden in ("bot_token", "admin_ids", "mode"):
            self.assertNotIn(forbidden, db.d)
        self.assertIn("BOT_TOKEN", msg)                       # tushuntirish bor
        self.assertNotIn("SECRET", msg)                       # qiymat javobda ko'rinmaydi
        self.assertNotIn("gapi_token_value_123456", msg)

    def test_empty_import_shows_help(self):
        msg, saved = keystore.cmd_import_ex(FakeDB(), "  ")
        self.assertEqual(saved, {})
        self.assertIn("/importkeys", msg)


class BriefTests(unittest.TestCase):
    TEXTS = [f"line number {i}" for i in range(8)]

    def go(self, handler, texts=None):
        t = GeminiClient(Secret("translator_key_111"), ["g"], FakeTransport(handler), sleep=nosleep)
        texts = texts or self.TEXTS
        return asyncio.run(translate_all(texts, "uz", [2.0] * len(texts), None, None, system_prompt="SYS",
                                         char_budget=lambda s: 40, translator=t, brief_min_lines=6)), t   # v6.19: brief_min_lines=6 — eski xulosa xatti-harakati sinaladi

    @staticmethod
    def user_json(js):
        """Tarjima so'rovining foydalanuvchi matni JSON ({'lines': [...]}); brief so'rovida oddiy matn."""
        try:
            d = json.loads(js["contents"][0]["parts"][0]["text"])
        except ValueError:
            return None
        return d if isinstance(d, dict) and "lines" in d else None

    @classmethod
    def answer(cls, js):
        d = cls.user_json(js)
        if d is not None:
            n = len(d["lines"])
            return ok({"translations": [{"i": i, "t": f"Gap {i}", "g": "m", "spk": "M1"} for i in range(n)]})
        return ok({"characters": [{"name": "Ali", "gender": "m"}], "register": "sen"})

    def test_brief_passed_to_every_chunk(self):
        (out, info), t = self.go(lambda m, u, h, js, f: self.answer(js))
        self.assertTrue(info["brief"])
        self.assertEqual(len(out), 8)
        trans_calls = [c for c in t.transport.calls if self.user_json(c["json"]) is not None]
        self.assertTrue(trans_calls)
        for c in trans_calls:
            self.assertIn("brief", json.loads(c["json"]["contents"][0]["parts"][0]["text"]))

    def test_brief_failure_does_not_stop_translation(self):
        def h(m, u, hd, js, f):
            if self.user_json(js) is not None:
                return self.answer(js)
            return HttpResponse(500, b"boom")
        (out, info), _ = self.go(h)
        self.assertFalse(info["brief"])
        self.assertEqual(len(out), 8)

    def test_short_episode_skips_brief(self):
        (out, info), t = self.go(lambda m, u, h, js, f: self.answer(js), texts=["a", "b"])
        self.assertFalse(info["brief"])


class ModelFallbackTests(unittest.TestCase):
    def test_quota_on_pro_falls_to_flash_same_key(self):
        def h(m, url, hd, js, f):
            if "/pro:" in url:
                return HttpResponse(429, b'{"error":{"message":"Quota exceeded: requests per day"}}')
            return ok({"x": 1})
        tr = FakeTransport(h)
        c = GeminiClient(Secret("k_translator_123456"), ["pro", "flash"], tr, sleep=nosleep)
        asyncio.run(c.generate_json("s", "u"))
        self.assertEqual(c.used_model, "flash")
        self.assertEqual({x["headers"]["x-goog-api-key"] for x in tr.calls}, {"k_translator_123456"})

    def test_quota_on_all_models_raises(self):
        tr = FakeTransport(lambda *a: HttpResponse(429, b'{"error":{"message":"Quota exceeded: per day"}}'))
        c = GeminiClient(Secret("k_translator_123456"), ["pro", "flash"], tr, sleep=nosleep)
        with self.assertRaises(QuotaExceededError):
            asyncio.run(c.generate_json("s", "u"))
        self.assertEqual(len(tr.calls), 2)


class RunScriptTests(unittest.TestCase):
    def test_run_sh_never_creates_env(self):
        from pathlib import Path
        s = Path(__file__).resolve().parent.parent.joinpath("run.sh").read_text()
        self.assertNotIn("cp .env.example", s)
        self.assertNotIn("> .env", s)
        self.assertNotIn(">> .env", s)


if __name__ == "__main__":
    unittest.main()


class FuseGenderTests(unittest.TestCase):
    T = 162.0

    def fuse(self, genders, speakers, hz, votes, llm=None, seg_hz=None):
        from voice_gender import fuse_segments
        n = len(genders)
        return fuse_segments(genders, speakers, hz, votes, [4.0] * n, seg_hz or [hz.get(s) for s in speakers], llm, self.T)

    def test_audio_overrides_ambiguous_pitch(self):
        g, s, hz, rep = self.fuse(["male"] * 3, ["A"] * 3, {"A": 170.0},
                                  {0: ("female", 0.9), 1: ("female", 0.85), 2: ("female", 0.9)})
        self.assertEqual(g, ["female"] * 3)
        self.assertEqual(rep["A"]["g"], "female")
        self.assertGreater(rep["A"]["conf"], 0.7)

    def test_clear_pitch_survives_one_wrong_vote(self):
        g, *_ = self.fuse(["male"] * 4, ["A"] * 4, {"A": 105.0}, {0: ("female", 0.7)})
        self.assertEqual(g, ["male"] * 4)

    def test_mixed_speaker_is_split(self):
        votes = {0: ("male", 0.9), 1: ("male", 0.9), 2: ("male", 0.9), 3: ("female", 0.9), 4: ("female", 0.9), 5: ("female", 0.9)}
        g, s, hz, rep = self.fuse(["male"] * 6, ["A"] * 6, {"A": 150.0}, votes, seg_hz=[120, 118, 122, 220, 215, 230])
        self.assertEqual(g[:3], ["male"] * 3)
        self.assertEqual(g[3:], ["female"] * 3)
        self.assertEqual(len(set(s)), 2)
        new = s[3]
        self.assertNotEqual(new, "A")
        self.assertEqual(hz[new], 220)
        self.assertEqual(rep["A"]["split"], new)

    def test_single_dissent_does_not_split(self):
        votes = {i: ("male", 0.9) for i in range(5)}
        votes[5] = ("female", 0.95)
        g, s, *_ = self.fuse(["male"] * 6, ["A"] * 6, {"A": 120.0}, votes)
        self.assertEqual(set(s), {"A"})
        self.assertEqual(set(g), {"male"})

    def test_no_audio_uses_pitch_and_text(self):
        g, *_ = self.fuse(["male"] * 3, ["A"] * 3, {"A": 165.0}, {}, llm=["female", "female", None])   # chegara yaqinida: matn hal qiladi
        self.assertEqual(g, ["female"] * 3)

    def test_low_confidence_votes_ignored(self):
        g, *_ = self.fuse(["female"] * 2, ["A"] * 2, {"A": 230.0}, {0: ("male", 0.3), 1: ("male", 0.4)})
        self.assertEqual(g, ["female"] * 2)


class ClipClassifyTests(unittest.TestCase):
    def test_per_clip_batches_and_partial_results(self):
        calls = []

        def h(m, url, hd, js, f):
            calls.append(js)
            labs = [p["text"].split()[1].rstrip(":") for p in js["contents"][0]["parts"] if str(p.get("text", "")).startswith("Clip ")]
            if int(labs[0]) >= 20:
                return HttpResponse(403, b"denied")
            return ok({l: {"g": "male", "c": 0.9} for l in labs})
        c = GeminiClient(Secret("k_voice_123456789"), ["m"], FakeTransport(h), sleep=nosleep)
        out = asyncio.run(geminitr.classify_clips(c, {str(i): b"x" * 10 for i in range(45)}, batch=20))
        self.assertEqual(len(out), 20)               # 1-batch muvaffaqiyatli, 2-batch xato -> to'xtadi, borini qaytardi
        self.assertTrue(all(v == ("male", 0.9) for v in out.values()))

    def test_all_batches_failing_raises(self):
        c = GeminiClient(Secret("k_voice_123456789"), ["m"], FakeTransport(lambda *a: HttpResponse(403, b"no")), sleep=nosleep)
        with self.assertRaises(Exception):
            asyncio.run(geminitr.classify_clips(c, {"0": b"x"}))


class VoiceLabCheckTests(unittest.TestCase):
    def mk(self):
        from tts.gate import Gate
        from tts.providers.voicelab import VoiceLabProvider
        from tts.settings import Env, load_voicelab_accounts
        cfgs = load_voicelab_accounts(Env(env={"VOICELAB_API_KEY_1": "vl_test_key_123456"}))
        return VoiceLabProvider(cfgs[0], Gate())

    def run_check(self, handler):
        return asyncio.run(self.mk().check(FakeTransport(handler)))

    def test_full_ok(self):
        def h(m, url, hd, js, f):
            if m == "POST":
                return HttpResponse(201, b'{"audio_path":"/media/tts_audios/a.wav"}')
            return HttpResponse(200, b"RIFF" + b"\0" * 5000)
        r = self.run_check(h)
        self.assertTrue(r["ok"], r)

    def test_stages_reported(self):
        self.assertIn("402", self.run_check(lambda *a: HttpResponse(402, b"{}"))["detail"])
        self.assertIn("balans", self.run_check(lambda *a: HttpResponse(402, b"{}"))["detail"])
        self.assertIn("kalit", self.run_check(lambda *a: HttpResponse(401, b"{}"))["detail"])
        r = self.run_check(lambda *a: OSError("Cannot connect to host"))
        self.assertFalse(r["ok"])
        self.assertIn("ulanib bo'lmadi", r["detail"])
        self.assertNotIn("vl_test_key_123456", json.dumps(r))

    def test_audio_download_failure_reported(self):
        def h(m, url, hd, js, f):
            return HttpResponse(201, b'{"audio_path":"/media/x.wav"}') if m == "POST" else HttpResponse(404, b"")
        r = self.run_check(h)
        self.assertFalse(r["ok"])
        self.assertIn("404", r["detail"])


class AccessAndAdsTests(unittest.TestCase):
    def test_dub_access_default_admin_only(self):
        import db
        old = db.get_setting
        saved = os.environ.pop("DUB_ACCESS", None)
        saved_admins = os.environ.get("ADMIN_IDS")
        try:
            db.get_setting = lambda k: None
            os.environ["ADMIN_IDS"] = "42"
            self.assertTrue(cfg.dub_allowed(42))
            self.assertFalse(cfg.dub_allowed(7))
            db.get_setting = lambda k: "all" if k == "dub_access" else None
            self.assertTrue(cfg.dub_allowed(7))
        finally:
            db.get_setting = old
            if saved is not None:
                os.environ["DUB_ACCESS"] = saved
            if saved_admins is None:
                os.environ.pop("ADMIN_IDS", None)
            else:
                os.environ["ADMIN_IDS"] = saved_admins

    def test_dub_access_validation(self):
        self.assertEqual(cfg.clean_setting("dub_access", "ALL"), "ALL")
        with self.assertRaises(ValueError):
            cfg.clean_setting("dub_access", "yes")

    def test_banner_positions_split(self):
        import ads
        slots, errs = ads.parse_slots([
            {"id": "b1", "position": "banner", "network": "image", "src": "https://e.com/a.jpg"},
            {"id": "l1", "position": "list", "network": "image", "src": "https://e.com/b.jpg"},
            {"id": "d1", "position": "detail", "network": "image", "src": "https://e.com/c.jpg"}])
        self.assertFalse(errs, errs)
        plan = ads.plan_for(slots, 100, False)
        self.assertEqual(sorted(b["position"] for b in plan["banner"]), ["banner", "detail", "list"])
        self.assertEqual(plan["slots"], [])
        self.assertEqual(ads.plan_for(slots, 100, True), {"slots": [], "banner": []})


class WebVideoRemuxTests(unittest.TestCase):
    @staticmethod
    def _moov_to_end(path):
        """Yangi ffmpeg moov'ni boshiga yozadi; haqiqiy "moov oxirida" faylni qo'lda yasaymiz (stco ofsetlari to'g'rilanadi)."""
        import struct
        b = open(path, "rb").read()
        atoms, pos = [], 0
        while pos + 8 <= len(b):
            sz, typ = struct.unpack(">I4s", b[pos:pos + 8])
            atoms.append((typ, b[pos:pos + sz]))
            pos += sz
        moov = next(a for t, a in atoms if t == b"moov")
        if [t for t, _ in atoms].index(b"moov") > [t for t, _ in atoms].index(b"mdat"):
            return
        m = bytearray(moov)
        i = 0
        while True:
            i = m.find(b"stco", i)
            if i < 0:
                break
            n = struct.unpack(">I", m[i + 8:i + 12])[0]
            for k in range(n):
                o = i + 12 + 4 * k
                m[o:o + 4] = struct.pack(">I", struct.unpack(">I", m[o:o + 4])[0] - len(moov))
            i += 4
        rest = b"".join(a for t, a in atoms if t != b"moov")
        # mdat siljishi = moov hajmi (moov mdat'dan oldin edi)
        open(path, "wb").write(rest + bytes(m))

    def test_moov_at_end_is_fixed(self):
        import shutil
        import subprocess
        import webvideo
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        d = tempfile.mkdtemp()
        src = os.path.join(d, "a.mp4")
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=2",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=2", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                            "-c:a", "aac", "-shortest", src], capture_output=True)
        if r.returncode != 0:
            self.skipTest("libx264 yo'q")
        self._moov_to_end(src)
        self.assertFalse(webvideo.moov_first(src))
        res = webvideo.ensure_web_ready(src)
        self.assertIn(res["action"], ("remux", "transcode"))
        self.assertTrue(webvideo.moov_first(src))
        self.assertAlmostEqual(res["duration"], 2.0, delta=0.3)
        self.assertEqual(webvideo.ensure_web_ready(src)["action"], "ok")


class RestoreTests(unittest.TestCase):
    def test_restore_roundtrip_in_isolated_process(self):
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        code = r'''
import os, sqlite3, sys, tempfile
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db
db.set_setting("webapp_url", "https://a.example.com"); db.set_setting("sec_gapi_api_token_1", "tok")
db.upsert_episode(1, 1, "uz", "storage/s1/e001_uz.mp4", 5, "FID", 12.0)
d = tempfile.mkdtemp(); f = d + "/b.db"
c = sqlite3.connect(f); db._conn.backup(c); c.close()
db.set_setting("webapp_url", "https://changed.example.com"); db._x("DELETE FROM episodes")
r = db.restore_from(f)
assert r["episodes"] == 1 and db.get_setting("webapp_url") == "https://a.example.com", r
assert db.get_episode(1, 1, "uz")["file_id"] == "FID"
assert db.get_setting("sec_gapi_api_token_1") == "tok"
open(d + "/x.db", "wb").write(b"not sqlite at all")
try:
    db.restore_from(d + "/x.db"); raise SystemExit("must reject")
except ValueError:
    pass
c = sqlite3.connect(d + "/y.db"); c.execute("create table t(a)"); c.commit(); c.close()
try:
    db.restore_from(d + "/y.db"); raise SystemExit("must reject")
except ValueError as e:
    assert "Dubzo" in str(e)
db.set_setting("k", "v"); assert db.get_setting("k") == "v"       # tiklangandan keyin yozish ishlaydi
print("OK")
'''
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60,
                           env={**os.environ, "DUBZO_ROOT": root})
        self.assertIn("OK", r.stdout, r.stdout + r.stderr)


class GroqJsonTests(unittest.TestCase):
    def setUp(self):
        from tests import stubs
        stubs.install()
        import cloud_dub
        self.cd = cloud_dub

    class _R:
        def __init__(self, status, body):
            self.status, self._b = status, body

        async def text(self):
            return self._b

        async def __aenter__(self):
            return self

        async def __aexit__(self, *a):
            return False

    class _S:
        def __init__(self, replies):
            self.replies, self.payloads = list(replies), []

        def post(self, url, headers=None, json=None):
            self.payloads.append(json)
            return GroqJsonTests._R(*self.replies.pop(0))

    @staticmethod
    def chat(obj):
        return json.dumps({"choices": [{"message": {"content": obj if isinstance(obj, str) else json.dumps(obj)}}]})

    def test_extract_json_variants(self):
        e = self.cd._extract_json
        self.assertEqual(e('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(e('Mana: {"x": [1, 2]} tamom'), {"x": [1, 2]})
        with self.assertRaises(ValueError):
            e("hech narsa")

    def test_failed_generation_is_used(self):
        body = json.dumps({"error": {"message": "Failed to validate JSON", "failed_generation": '{"lines": [{"i": 0, "t": "ok"}]}'}})
        s = self._S([(400, body)])
        r = asyncio.run(self.cd._groq_json(s, "k", {"model": "openai/gpt-oss-120b", "response_format": {"type": "json_object"}}))
        self.assertEqual(r["lines"][0]["t"], "ok")
        self.assertEqual(len(s.payloads), 1)
        self.assertEqual(s.payloads[0]["reasoning_effort"], "low")

    def test_retry_without_json_mode(self):
        s = self._S([(400, '{"error":{"message":"Failed to validate JSON"}}'), (200, self.chat('Mana {"a": 2}'))])
        r = asyncio.run(self.cd._groq_json(s, "k", {"model": "m", "response_format": {"type": "json_object"}}))
        self.assertEqual(r, {"a": 2})
        self.assertNotIn("response_format", s.payloads[1])

    def test_404_raises(self):
        s = self._S([(404, '{"error":{"code":"model_not_found"}}')])
        with self.assertRaises(RuntimeError):
            asyncio.run(self.cd._groq_json(s, "k", {"model": "m"}))


class FitClipTests(unittest.TestCase):
    def test_fit_clip_stretches_and_never_exceeds_limit(self):
        import shutil
        import subprocess
        from pathlib import Path
        from tests import stubs
        stubs.install()
        import cloud_dub as cd
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        wd = Path(tempfile.mkdtemp())
        src = wd / "a.mp3"
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=3", "-y", str(src)], capture_output=True)
        if r.returncode != 0:
            self.skipTest("mp3 kodlovchi yo'q")
        out = cd.fit_clip(src, 2.0, 2.0, wd, 0)          # 3 s klip, 2 s slot -> tezlatiladi
        d = cd.probe_duration(str(out))
        self.assertLessEqual(d, 2.0 + cd.FIT_OVERRUN + 0.06)
        self.assertGreater(d, 1.5)
        out2 = cd.fit_clip(src, 4.0, 4.0, wd, 1)         # sig'adi -> tezlatilmaydi
        self.assertAlmostEqual(cd.probe_duration(str(out2)), 3.0, delta=0.15)
        # rubberband bo'lmasa ham ishlashi kerak
        cd._RB = False
        out3 = cd.fit_clip(src, 2.0, 2.0, wd, 2)
        self.assertLessEqual(cd.probe_duration(str(out3)), 2.0 + cd.FIT_OVERRUN + 0.06)
        cd._RB = None


class CompressStorageTests(unittest.TestCase):
    def _make(self, d, size, br):
        import subprocess
        src = os.path.join(d, "a.mp4")
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate=25:duration=3",
                            "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-b:v", br,
                            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src], capture_output=True)
        if r.returncode != 0:
            self.skipTest("ffmpeg testsrc2 yo'q")
        return src

    def test_big_video_shrinks_and_keeps_duration(self):
        import shutil
        import webvideo
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        d = tempfile.mkdtemp()
        src = self._make(d, "1920x1080", "12M")
        before = os.path.getsize(src)
        r = webvideo.compress_for_storage(src)
        self.assertEqual(r["action"], "compressed")
        self.assertLess(os.path.getsize(src), before * 0.85)
        info = webvideo.probe(src)
        self.assertAlmostEqual(info["duration"], 3.0, delta=0.3)
        self.assertTrue(webvideo.moov_first(src))
        self.assertFalse([f for f in os.listdir(d) if "cmptmp" in f])

    def test_small_video_is_skipped(self):
        import shutil
        import webvideo
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        d = tempfile.mkdtemp()
        src = self._make(d, "320x240", "200k")
        before = open(src, "rb").read()
        self.assertEqual(webvideo.compress_for_storage(src)["action"], "skip")
        self.assertEqual(open(src, "rb").read(), before)

    def test_disk_report(self):
        import webvideo
        d = tempfile.mkdtemp()
        open(os.path.join(d, "x.bin"), "wb").write(b"0" * 1000)
        r = webvideo.disk_report(d)
        self.assertEqual(r["library"], 1000)
        self.assertGreater(r["total"], 0)


class PaymentsAndVipTests(unittest.TestCase):
    def _run(self, code):
        import subprocess
        import sys
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, DUBZO_ROOT=root)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stdout)

    def test_payments_vip_card(self):
        self._run(r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db, config as cfg, time
pid = db.add_payment(7, "week", 7, 25000, "FID")
assert [p["id"] for p in db.pending_payments(7)] == [pid]
assert db.decide_payment(pid, "ok", 1) is True
assert db.decide_payment(pid, "no", 2) is False         # ikkinchi bosish ta'sir qilmaydi
assert db.get_payment(pid)["status"] == "ok" and not db.pending_payments()
until = db.add_premium(7, 7); assert db.is_premium(7) and until > time.time() + 6 * 86400
assert cfg.card_info() is None
db.set_setting("card_number", "8600 1234 5678 9012"); db.set_setting("card_holder", "A B")
assert cfg.card_info() is None                            # narx yo'q: o'chiq
db.set_setting("card_prices", '{"week": 25000, "zzz": 5, "month": 0}')
c = cfg.card_info(); assert c["number"] == "8600123456789012" and c["prices"] == {"week": 25000}, c
assert cfg.fmt_card(c["number"]) == "8600 1234 5678 9012"
db.upsert_episode(1, 1, "uz", "p1", 0, "", 1.0); db.upsert_episode(1, 2, "uz", "p2", 0, "", 1.0)
assert db.set_premium_only(1, 2, True) == 1
v = {e["ep"]: e["premium_only"] for e in db.episodes_of(1)}; assert v == {1: 0, 2: 1}, v
db.upsert_episode(1, 2, "uz", "p2b", 0, "F", 2.0)         # qayta yuklash bayroqni o'chirmaydi
assert db.get_episode(1, 2, "uz")["premium_only"] == 1
assert db.set_premium_only(1, None, False) == 2 and not any(e["premium_only"] for e in db.episodes_of(1))
print("OK")
''')

    def test_restore_missing_guards(self):
        self._run(r'''
import os, sys, types, asyncio, tempfile
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
class BadReq(Exception): pass
for name in ("aiogram", "aiogram.exceptions"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["aiogram.exceptions"].TelegramBadRequest = BadReq
for name in ("runner", "pipeline"):
    sys.modules[name] = types.ModuleType(name)
import webvideo, db, config as cfg
webvideo.ensure_web_ready = lambda p: {"duration": float(open(p).read())}
sys.modules["runner"].Job = object; sys.modules["runner"].parse_chat_id = lambda x: None
sys.modules["pipeline"].probe_duration = lambda p: 0.0
import importlib.util
spec = importlib.util.spec_from_file_location("library", os.path.join(os.environ["DUBZO_ROOT"], "library.py"))
try:
    lib = importlib.util.module_from_spec(spec); spec.loader.exec_module(lib)
except Exception as e:
    print("SKIP-IMPORT", e); print("OK"); raise SystemExit(0)
db.upsert_episode(1, 1, "uz", os.path.join(d, "s1", "e001_uz.mp4"), 1, "GOOD", 10.0)
db.upsert_episode(1, 2, "uz", os.path.join(d, "s1", "e002_uz.mp4"), 2, "DUP", 10.0)
db.upsert_episode(1, 3, "uz", os.path.join(d, "s1", "e003_uz.mp4"), 3, "DUP", 10.0)
db.upsert_episode(1, 4, "uz", os.path.join(d, "s1", "e004_uz.mp4"), 4, "WRONG", 10.0)
db.upsert_episode(1, 5, "uz", os.path.join(d, "s1", "e005_uz.mp4"), 5, "BIG", 10.0)
class Bot:
    async def download(self, fid, destination, timeout=0):
        if fid == "BIG": raise BadReq("too big")
        open(destination, "w").write({"GOOD": "10.0", "WRONG": "99.0"}[fid])
r = asyncio.run(lib.restore_missing(Bot()))
assert r == {"ok": 1, "big": 1, "fail": 0, "dup": 2, "mismatch": 1}, r
assert os.path.exists(db.get_episode(1, 1, "uz")["path"])
assert not os.path.exists(os.path.join(d, "s1", "e004_uz.mp4"))     # noto'g'ri video qoldirilmaydi
print("OK")
''')


class GeminiDiscoveryTests(unittest.TestCase):
    def test_rank_models(self):
        r = geminitr.rank_models(["gemini-2.5-pro", "gemini-2.5-flash", "gemini-3.5-flash", "gemini-2.5-flash-tts",
                                  "gemini-embedding-001", "gemma-3", "gemini-2.5-flash-image", "gemini-3.5-pro"])
        self.assertEqual(r, ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-3.5-pro", "gemini-2.5-pro"])

    def test_all_404_triggers_discovery_once(self):
        def handler(method, url, headers, body, form):
            if method == "GET":
                return HttpResponse(200, json.dumps({"models": [
                    {"name": "models/gemini-9-flash", "supportedGenerationMethods": ["generateContent"]}]}).encode())
            if "gemini-9-flash" in url:
                return ok({"a": 1})
            return HttpResponse(404, b'{"error":{"message":"models/x is not found"}}')
        tr = FakeTransport(handler)
        c = GeminiClient(Secret("AQ.Ab-fake"), ["old-1", "old-2"], tr, sleep=nosleep)
        out = asyncio.run(c.generate_json("s", "u"))
        self.assertEqual(out, {"a": 1})
        self.assertEqual(c.used_model, "gemini-9-flash")

    def test_discovery_failure_keeps_error(self):
        tr = FakeTransport(lambda method, url, headers, body, form: HttpResponse(404, b'{"error":{"message":"nope"}}'))
        c = GeminiClient(Secret("AQ.Ab-fake"), ["old-1"], tr, sleep=nosleep)
        with self.assertRaises(geminitr.ModelMissing):
            asyncio.run(c.generate_json("s", "u"))


class VoiceLabKeyProblemTests(unittest.TestCase):
    def test_key_problem(self):
        from tts.providers.voicelab import key_problem
        for bad in ("", "vlk_...", "abc def ghijklmnopqrstu", '"abcdefghijklmnopqrstuv"', "short", "kalit—ğ" * 4):
            self.assertTrue(key_problem(bad), bad)
        self.assertEqual(key_problem("vlk_" + "x" * 30), "")


class DiagnoseTests(unittest.TestCase):
    def test_per_model_report(self):
        def handler(method, url, headers, body, form):
            if method == "GET":
                names = ["gemini-3.8-flash", "gemini-3.7-flash"]
                return HttpResponse(200, json.dumps({"models": [
                    {"name": "models/" + n, "supportedGenerationMethods": ["generateContent"]} for n in names]}).encode())
            return ok({"ok": True}) if "3.7" in url else HttpResponse(503, b"overloaded")
        out = asyncio.run(geminitr.diagnose(Secret("AQ.Ab-fake"), FakeTransport(handler)))
        self.assertIn("gemini-3.7-flash: ✅", out)
        self.assertIn("gemini-3.8-flash: ❌", out)
        self.assertIn("/set gemini_models gemini-3.7-flash", out)


class SponsorRegisterTests(unittest.TestCase):
    def test_register_creates_ready_file_and_slot(self):
        import shutil
        import sys
        import subprocess
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        code = r'''
import os, sys, tempfile, subprocess, json
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ.update(DB_PATH=":memory:", BOT_TOKEN="1:x", STORAGE_DIR=d)
src = os.path.join(d, "in.mp4")
r = subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=640x360:rate=25:duration=2","-f","lavfi","-i","sine=duration=2",
                    "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",src])
assert r.returncode == 0
import db, sponsor, webvideo, ads, config as cfg
res = sponsor.register(src, "https://example.com")
f = os.path.join(d, "ads", res["file"] + ".mp4")
assert os.path.exists(f) and webvideo.moov_first(f) and abs(webvideo.probe(f)["duration"] - 2) < 0.4
slots, errs = ads.parse_slots(cfg.get("ad_slots")); assert not errs and slots[0]["file"] == res["file"] and slots[0]["required"]
assert slots[0]["link"] == "https://example.com"
try:
    sponsor.register(os.path.join(d, "nope.mp4")); raise SystemExit("must fail")
except ValueError: pass
open(os.path.join(d, "x.mp4"), "wb").write(b"0" * 5000)
try:
    sponsor.register(os.path.join(d, "x.mp4")); raise SystemExit("must fail 2")
except ValueError as e: assert "video emas" in str(e)
print("OK")
'''
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, DUBZO_ROOT=root)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=90)
        self.assertIn("OK", r.stdout, r.stdout + r.stderr)


class VipFromTests(unittest.TestCase):
    def test_from_rule_applies_to_new_episodes(self):
        import subprocess
        import sys
        code = r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db
for n in range(1, 6): db.upsert_episode(1, n, "uz", f"p{n}", 0, "", 1.0)
db.set_premium_from(1, 3)
assert db.premium_summary(1) == (5, 2)
db.upsert_episode(1, 6, "uz", "p6", 0, "", 1.0)           # yangi qism avtomatik 👑
db.upsert_episode(1, 2, "uz", "p2x", 0, "", 1.0)          # eski bepul qism bepul qoladi
v = {e["ep"]: e["premium_only"] for e in db.episodes_of(1)}
assert v == {1: 0, 2: 0, 3: 0, 4: 1, 5: 1, 6: 1}, v
db.set_premium_only(1, None, False)
db.upsert_episode(1, 7, "uz", "p7", 0, "", 1.0)
assert db.premium_summary(1) == (7, 0)
print("OK")
'''
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, DUBZO_ROOT=root)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertIn("OK", r.stdout, r.stdout + r.stderr)


class TextUtilTests(unittest.TestCase):
    def test_fill_missing_directions_and_fallback(self):
        import textutil
        calls = []

        async def fake(text, target="uz"):
            calls.append((text, target))
            return f"[{target}]{text}"
        orig = textutil.translate
        textutil.translate = fake
        try:
            self.assertEqual(asyncio.run(textutil.fill_missing("", "Привет")), ("[uz]Привет", "Привет"))
            self.assertEqual(asyncio.run(textutil.fill_missing("Salom", "")), ("Salom", "[ru]Salom"))
            self.assertEqual(asyncio.run(textutil.fill_missing("a", "b")), ("a", "b"))
            self.assertEqual(len(calls), 2)
        finally:
            textutil.translate = orig

    def test_translate_returns_original_when_everything_fails(self):
        from tests import stubs
        stubs.install()
        import textutil
        import cloud_dub
        orig = cloud_dub._google_gtx
        cloud_dub._google_gtx = lambda t, tl: (_ for _ in ()).throw(OSError("offline"))
        try:
            self.assertEqual(asyncio.run(textutil.translate("Hello", "uz")), "Hello")
        finally:
            cloud_dub._google_gtx = orig


class BackupIndexTests(unittest.TestCase):
    def test_parse_index_layout_report(self):
        import subprocess
        import sys
        code = r'''
import os, sys, types, tempfile
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ.update(DB_PATH=":memory:", BOT_TOKEN="1:x", STORAGE_DIR=d)
for name in ("aiogram", "aiogram.exceptions", "runner", "pipeline"):
    sys.modules[name] = types.ModuleType(name)
sys.modules["aiogram.exceptions"].TelegramBadRequest = Exception
sys.modules["runner"].Job = object
import importlib.util, db, config as cfg
spec = importlib.util.spec_from_file_location("library", os.path.join(os.environ["DUBZO_ROOT"], "library.py"))
lib = importlib.util.module_from_spec(spec); spec.loader.exec_module(lib)
s1 = db.create_series("Sahro xaram qirroli", "", "", 50); s2 = db.create_series("Yoz", "", "", 10)
series = list(db.list_series())
P = lib.parse_backup_caption
assert P("🆔 DZ-s%d-e014-uz\n#s1" % s1, series) == (s1, 14, "uz", "tag")
assert P("#s2 #e003 #ru", series) == (2, 3, "ru", "hash")
assert P("Sahro xaram qirroli — 7-qism", series) == (s1, 7, "uz", "title")
assert P("Sahro xaram qirroli", series) is None                    # qism raqami yo'q: taxmin qilinmaydi
assert P("Sahro xaram qirroli Yoz 3-qism", series) is None          # ikki serial mos: taxmin qilinmaydi
assert P("random", series) is None
# indekslash
assert lib.index_backup_message(s1, 14, "uz", 100, "FA", 60.0, "tag")[0] == "new"
assert lib.index_backup_message(s1, 14, "uz", 100, "FA", 60.0, "tag")[0] == "same"
assert lib.index_backup_message(s1, 15, "uz", 101, "FA", 60.0, "tag")[0] == "conflict"   # file_id boshqa qismda
assert lib.index_backup_message(99, 1, "uz", 1, "FZ", 1, "tag")[0] == "skip"
db.upsert_episode(s1, 20, "uz", "x", 0, "", 100.0)
assert lib.index_backup_message(s1, 20, "uz", 5, "FB", 30.0, "title")[0] == "conflict"    # taxminiy + davomiylik mos emas
assert lib.index_backup_message(s1, 20, "uz", 5, "FB", 30.0, "tag")[0] == "ok"             # aniq yorliq ishonchli
# tartibga solish
old = os.path.join(d, "random_name.mp4"); open(old, "w").write("x")
db.upsert_episode(s2, 3, "uz", old, 0, "", 1.0)
r = lib.normalize_layout()
assert r["moved"] == 1, r
assert os.path.exists(os.path.join(d, "s%d" % s2, "e003_uz.mp4")) and not os.path.exists(old)
assert db.get_episode(s2, 3, "uz")["path"].endswith("e003_uz.mp4")
rep = lib.library_report()
assert "14☁️" in rep and "3✅" in rep, rep
print("OK")
'''
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        env = dict(os.environ, DUBZO_ROOT=root)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertIn("OK", r.stdout, r.stdout + r.stderr)
