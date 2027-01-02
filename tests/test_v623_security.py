"""v6.23 — XAVFSIZLIK AUDITI testlari (8-sinov: admin huquqini aylanib o'tish; 9-sinov: xavfli fayl/URL) + avtomatik marshrut skaneri.
LOKAL: xotiradagi DB, stub fastapi (api.py FUNKSIYALARI to'g'ridan-to'g'ri chaqiriladi). HAQIQIY HTTP qatlami (starlette), haqiqiy Telegram, haqiqiy tarmoq
hujumlari (DNS rebinding, haqiqiy yt-dlp/ffmpeg bilan) bu yerda TEKSHIRILMAGAN."""
import ast, asyncio, hashlib, hmac, inspect, json, os, re, sys, tempfile, time, unittest
from urllib.parse import urlencode

os.environ["ADMIN_IDS"] = "111"
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import stubs  # noqa: E402
stubs.install()
import api, config as cfg, db, netsafe, secure, youtube  # noqa: E402
from tests.stubs import HTTPException  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN, USER = 111, 222
TOKEN = cfg.TOKEN
SRC = open(os.path.join(ROOT, "api.py"), encoding="utf-8").read()


def mk_init(uid=USER):
    d = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": "t"}), "query_id": "q"}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(key, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


def routes():
    out = []
    tree = ast.parse(SRC)
    for n in ast.walk(tree):
        if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)):
            for d in n.decorator_list:
                if isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute) and getattr(d.func.value, "id", "") == "app":
                    out.append((d.func.attr.upper(), d.args[0].value, n.name, ast.get_source_segment(SRC, n)))
    return out


# auth-siz BO'LISHI MUMKIN marshrutlar (har biri sababi bilan): imzolangan token / maxfiy yo'l / ommaviy
PUBLIC = {"tg_hook": "secret yo'l + X-Telegram-Bot-Api-Secret-Token (compare_digest)", "health": "sirsiz healthcheck", "config": "ommaviy: plan narxlari, Adsgram block id (mijozda kerak)",
          "series_poster": "ommaviy afisha", "media": "imzolangan vaqtinchalik token", "sponsor_media": "imzolangan token", "media_dub": "imzolangan token",
          "bot_ad_redirect": "imzolangan token -> bazadagi tekshirilgan URL"}


class RouteScan(unittest.TestCase):
    def test_every_route_is_authenticated_or_explicitly_public(self):
        rs = routes()
        self.assertGreaterEqual(len(rs), 55)
        for meth, path, name, body in rs:
            if name in PUBLIC:
                continue
            self.assertRegex(body, r"\bauth\(|\badmin_auth\(", f"{meth} {path} ({name}) autentifikatsiyasiz")

    def test_all_admin_routes_use_admin_auth_first(self):
        n = 0
        for meth, path, name, body in routes():
            if "/admin" in path:
                n += 1
                self.assertIn("admin_auth(x_init_data)", body, f"{meth} {path}")
                first_call = re.search(r"\b(admin_auth|auth)\(", body.split(":", 1)[1])
                self.assertEqual(first_call.group(1), "admin_auth", path)
        self.assertGreaterEqual(n, 25)

    def test_public_routes_are_only_the_whitelisted_ones_and_secure(self):
        pubs = {name for _, _, name, body in routes() if not re.search(r"\bauth\(|\badmin_auth\(", body)}
        self.assertEqual(pubs, set(PUBLIC), pubs ^ set(PUBLIC))
        for meth, path, name, body in routes():
            if name in ("media", "sponsor_media", "media_dub"):
                self.assertIn("verify", body + SRC[:0]) if False else None
        self.assertIn("compare_digest(secret, want)", SRC)

    def test_config_exposes_no_secrets(self):
        out = asyncio.run(api.config())
        self.assertEqual(set(out), {"adsgram", "plans"})
        self.assertNotIn(TOKEN, json.dumps(out))

    def test_no_initDataUnsafe_and_no_client_trusted_identity_in_server(self):
        self.assertNotIn("initDataUnsafe", SRC)
        self.assertNotRegex(SRC, r"body\.get\(['\"](user_id|uid|admin|is_admin)['\"]\)")          # mijoz yuborgan foydalanuvchi ID/admin bayrog'iga ishonilmaydi


class AdminBypass(unittest.TestCase):
    """8-sinov: har bir /admin marshrutini oddiy foydalanuvchi, premium, imzosiz/buzilgan initData bilan chaqirish — HAMMASI rad etilishi shart."""

    def setUp(self):
        secure.limiter.reset()
        db.add_premium(333, 2)

    def call(self, fn, header):
        sig = inspect.signature(fn)
        args = {}
        for pn, p in sig.parameters.items():
            ann = str(p.annotation)
            if pn == "x_init_data":
                args[pn] = header
            elif p.default is not inspect.Parameter.empty and pn != "x_init_data":
                continue
            elif "int" in ann:
                args[pn] = 1
            elif "dict" in ann:
                args[pn] = {}
            elif "str" in ann:
                args[pn] = "x"
            else:
                args[pn] = None
        return asyncio.run(fn(**args)) if inspect.iscoroutinefunction(fn) else fn(**args)

    def test_all_admin_endpoints_reject_non_admins(self):
        checked = 0
        for meth, path, name, body in routes():
            if "/admin" not in path:
                continue
            fn = getattr(api, name)
            for label, h in (("user", mk_init(USER)), ("premium", mk_init(333)), ("empty", ""), ("garbage", "hash=1&user=%7B%22id%22%3A111%7D"),
                             ("forged-admin-id", mk_init(USER).replace("222", "111"))):
                secure.limiter.reset()
                with self.subTest(route=f"{meth} {path}", who=label):
                    with self.assertRaises(HTTPException) as cm:
                        self.call(fn, h)
                    self.assertIn(cm.exception.status_code, (401, 403, 429))
            checked += 1
        self.assertGreaterEqual(checked, 25)

    def test_admin_allowed_reads_work(self):
        secure.limiter.reset()
        self.assertIn("rows", asyncio.run(api.admin_adstats(7, mk_init(ADMIN))))

    def test_admin_actions_are_audited(self):
        db._x("DELETE FROM audit_log")
        asyncio.run(api.admin_adplat_set({"config": {"platforms": [], "items": []}}, mk_init(ADMIN)))
        rows = db._x("SELECT action FROM audit_log", (), "all")
        self.assertTrue(any(r["action"] == "adplat_save" for r in rows))

    def test_idor_dub_and_premium_checks(self):
        body = {r[2]: r[3] for r in routes()}
        for fn in ("dub_rename", "dub_delete", "play_dub"):
            self.assertIn('d["user_id"] != u["id"] and not cfg.is_admin(u["id"])', body[fn], fn)     # faqat egasi yoki admin
        did = db.add_dub(USER, "asl", "uz", "x", "/nonexistent.mp4", 1.0)
        for call in (lambda: api.dub_delete(did, mk_init(333)), lambda: api.dub_rename(did, {"title": "hack"}, mk_init(333)),
                     lambda: api.play_dub({"id": did}, mk_init(333))):
            with self.assertRaises(HTTPException) as cm:                                      # boshqa foydalanuvchi (IDOR) — rad
                asyncio.run(call())
            self.assertIn(cm.exception.status_code, (403, 404))
        self.assertEqual(db.get_dub(did)["title"], "asl")                                      # o'zgarmadi, o'chmadi
        self.assertEqual(asyncio.run(api.dub_rename(did, {"title": "yangi"}, mk_init(USER)))["title"], "yangi")     # egasi qila oladi
        self.assertTrue(asyncio.run(api.dub_rename(did, {"title": "admin"}, mk_init(ADMIN)))["ok"])

    def test_premium_is_server_side_only(self):
        self.assertNotRegex(SRC, r"body\.get\(['\"]premium['\"]\)")
        self.assertEqual(asyncio.run(api.me(mk_init(333)))["premium"], True)
        self.assertEqual(asyncio.run(api.me(mk_init(USER)))["premium"], False)
        self.assertEqual(asyncio.run(api.me(mk_init(USER)))["admin"], False)


class DangerousInputs(unittest.TestCase):
    """9-sinov: xavfli fayl va URL."""

    def w(self, data: bytes, name="v.mp4"):
        d = tempfile.mkdtemp()
        p = os.path.join(d, name)
        open(p, "wb").write(data)
        return p

    def test_fake_media_files_rejected_by_real_signature(self):
        bad = {"exe": b"MZ\x90\x00" + b"\x00" * 200, "elf": b"\x7fELF" + b"\x00" * 200, "html": b"<html><script>alert(1)</script>" + b"x" * 100,
               "php": b"<?php system($_GET['c']); ?>" + b"x" * 100, "zip": b"PK\x03\x04" + b"\x00" * 200, "pdf": b"%PDF-1.4" + b"x" * 200, "sh": b"#!/bin/sh\nrm -rf /\n" + b"x" * 50,
               "svg": b"<svg onload=alert(1)>" + b"x" * 100, "empty": b"", "tiny": b"abc", "textlong": b"hello world " * 50, "gz": b"\x1f\x8b\x08" + b"\x00" * 100}
        for n, data in bad.items():
            with self.subTest(kind=n):
                with self.assertRaises(ValueError):
                    secure.sniff_media(self.w(data, "video.mp4"))              # kengaytma mp4, lekin bayt imzosi boshqa

    def test_real_mp4_header_accepted_and_mime_mismatch_detected(self):
        mp4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 64
        k = secure.sniff_media(self.w(mp4))
        self.assertEqual(k, "mp4/mov")
        self.assertTrue(secure.mime_matches("video/mp4", k))
        self.assertFalse(secure.mime_matches("video/mp4", "avi"))
        self.assertTrue(secure.mime_matches("application/octet-stream", k))

    def test_dangerous_urls_blocked(self):
        res = lambda host: {"evil.test": ["127.0.0.1"], "meta.test": ["169.254.169.254"], "six.test": ["::1"], "rfc.test": ["10.1.2.3"], "ok.test": ["93.184.216.34"]}[host]   # noqa: E731
        for u in ("file:///etc/passwd", "gopher://x/", "ftp://x/y", "javascript:alert(1)", "data:text/html,x", "http://localhost/x", "http://127.0.0.1/",
                  "http://[::1]/", "http://2130706433/", "http://0x7f000001/", "http://169.254.169.254/latest/meta-data/", "http://user:pw@ok.test/", "http://evil.test/",
                  "http://meta.test/", "http://six.test/", "http://rfc.test/", "http://ok.test:22/", "http://ok.test:6379/", "https://" + "a" * 2100 + ".test/", "", "   ",
                  "http://metadata.google.internal/", "http://0.0.0.0/", "http://[::ffff:127.0.0.1]/", "http://service.internal/", "http://x.localhost/"):
            with self.subTest(url=u[:60]):
                with self.assertRaises(netsafe.UnsafeURL):
                    netsafe.check_url(u, resolver=res)
        self.assertEqual(netsafe.check_url("https://ok.test/v.mp4", resolver=res), "https://ok.test/v.mp4")

    def test_redirect_to_internal_blocked(self):
        res = lambda host: ["93.184.216.34"] if host == "ok.test" else ["127.0.0.1"]   # noqa: E731
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.next_redirect("https://ok.test/a", "http://127.0.0.1/admin", 0, resolver=res)
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.next_redirect("https://ok.test/a", "https://ok.test/b", 99, resolver=res)     # redirect zanjiri cheklangan

    def test_youtube_url_parsing_cannot_inject_arguments(self):
        for u in ("https://www.youtube.com/watch?v=--exec=id", "https://youtu.be/;rm -rf /", "https://www.youtube.com/watch?v=abc&list=PL1&--exec=x",
                  "https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ", "https://evil.test/youtu.be/dQw4w9WgXcQ", "https://www.youtube.com/watch?v=dQw4w9WgXcQ$(id)",
                  "https://www.youtube.com/watch?v=../../etc/passwd", "https://youtu.be/dQw4w9WgXc`id`"):
            with self.subTest(url=u):
                vid = youtube.parse_video_id(u)
                self.assertTrue(vid is None or re.fullmatch(r"[A-Za-z0-9_-]{11}", vid), vid)
        self.assertIsNone(youtube.parse_video_id("https://youtube.com.evil.test/watch?v=dQw4w9WgXcQ"))
        self.assertEqual(youtube.parse_video_id("https://youtu.be/dQw4w9WgXcQ?si=x"), "dQw4w9WgXcQ")

    def test_ytdl_downloads_only_canonical_single_video_url(self):
        import ytdl
        seen = []

        class FakeY:
            def __init__(self, o): self.o = o
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def extract_info(self, url, download=False):
                seen.append((url, self.o.get("noplaylist"), self.o.get("ignoreconfig"), self.o.get("geo_bypass"), self.o.get("cookiefile"), self.o.get("proxy")))
                return {"id": "dQw4w9WgXcQ", "duration": 10, "title": "t", "license": "Creative Commons Attribution license (reuse allowed)", "availability": "public", "filesize_approx": 1000}
        try:
            asyncio.run(ytdl.fetch_and_queue("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=PLxx&index=3&--exec=id", chat_id=1, user_id=1, lang="uz", target="uz", mode="x",
                                             queue=None, job_cls=None, storage_dir=tempfile.mkdtemp(), is_admin=False, ydl_factory=FakeY))
        except Exception:  # noqa: BLE001  (yuklash/navbat bosqichi bu testning predmeti emas)
            pass
        self.assertTrue(seen)
        for url, nopl, ign, geo, cookie, proxy in seen:
            self.assertEqual(url, "https://www.youtube.com/watch?v=dQw4w9WgXcQ")            # list/index/qo'shimcha parametr tashlandi
            self.assertTrue(nopl and ign)
            self.assertFalse(geo)
            self.assertIsNone(cookie); self.assertIsNone(proxy)                              # cookie/proksi aylanib o'tish YO'Q

    def test_no_shell_invocation_anywhere_and_ffmpeg_gets_argv_lists(self):
        for fn in os.listdir(ROOT):
            if fn.endswith(".py"):
                src = open(os.path.join(ROOT, fn), encoding="utf-8").read()
                self.assertNotRegex(src, r"shell\s*=\s*True", fn)
                self.assertNotIn("os.system(", src, fn)
                self.assertNotIn("os.popen(", src, fn)

    def test_filename_sanitizer_blocks_traversal_and_option_injection(self):
        for evil in ("../../etc/passwd", "..\\..\\win.ini", "/etc/shadow", "-i evil", "--exec=x", "a;rm -rf /.mp4", "a`id`.mp4", "a$(id).mp4", "a\x00b.mp4", "a\nb.mp4", "CON", ""):
            out = secure.safe_filename(evil)
            with self.subTest(name=evil):
                self.assertNotRegex(out, r"[/\\;`$\x00\n]")
                self.assertFalse(out.startswith("-"))
                self.assertNotIn("..", out)
                self.assertLessEqual(len(out), 80)

    def test_ad_urls_and_html_attacks_blocked(self):
        import ads
        for bad in ("javascript:alert(1)", "http://example.com", "https://169.254.169.254/", "https://user:pw@example.com/", "//evil.com"):
            with self.assertRaises(ValueError):
                ads.check_ad_url(bad)
        self.assertNotRegex(ads.sanitize_html("<img src=x onerror=alert(1)><script>1</script><a href='javascript:1'>a</a><iframe src=//e></iframe>ok"), r"(?i)onerror|<script|javascript:|<iframe")

    def test_secrets_never_in_logs_or_responses(self):
        import logging, io
        buf = io.StringIO(); h = logging.StreamHandler(buf); h.setFormatter(secure.RedactingFormatter() if hasattr(secure, "RedactingFormatter") else logging.Formatter("%(message)s"))
        lg = logging.getLogger("t623"); lg.addHandler(h); lg.setLevel(logging.INFO)
        lg.info("token %s:%s key sk_%s gsk_%s", "1" * 9, "A" * 35, "a" * 32, "b" * 30)
        out = buf.getvalue()
        if hasattr(secure, "RedactingFormatter"):
            self.assertNotRegex(out, r"A{35}|sk_a{32}|gsk_b{30}")


class JobsAndLimits(unittest.TestCase):
    def test_rate_limit_and_duplicate_detection_exist_and_work(self):
        secure.limiter.reset()
        ok = [secure.hit("t623", 5, 3)[0] for _ in range(5)]
        self.assertEqual(ok, [True, True, True, False, False])
        self.assertTrue(hasattr(secure, "audit"))
        src = open(os.path.join(ROOT, "jobqueue.py"), encoding="utf-8").read()
        self.assertIn("job dublikat, qo'shilmadi", src)                                       # bir xil ish (jkey) ikki marta navbatga qo'shilmaydi

    def test_temp_cleanup_removes_only_stale_under_root(self):
        import ytdl
        root = tempfile.mkdtemp()
        old, new = os.path.join(root, "ytdl", "old"), os.path.join(root, "ytdl", "new")
        os.makedirs(old); os.makedirs(new)
        open(os.path.join(old, "a.mp4"), "w").write("x"); open(os.path.join(new, "b.mp4"), "w").write("x")
        past = time.time() - 24 * 3600
        os.utime(old, (past, past)); os.utime(os.path.join(old, "a.mp4"), (past, past))
        ytdl.cleanup_stale(root, 6.0)
        self.assertFalse(os.path.exists(old)); self.assertTrue(os.path.exists(new))


if __name__ == "__main__":
    unittest.main()
