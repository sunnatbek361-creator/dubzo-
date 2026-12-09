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
                                         char_budget=lambda s: 40, translator=t)), t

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
