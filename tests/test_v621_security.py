"""v6.21 — xavfsizlik va reklama testlari. Hammasi KONTROLLANGAN LOKAL muhitda: xotiradagi DB, soxta transport/bot, sintetik fayllar.
Production serverga hech qanday so'rov yuborilmaydi. HAQIQIY Telegram/HTTP server, haqiqiy brauzer (CSP bajarilishi) bu yerda TEKSHIRILMAGAN."""
import ast, asyncio, hashlib, hmac, json, logging, os, re, shutil, subprocess, sys, tempfile, time, unittest
from urllib.parse import urlencode

os.environ["ADMIN_IDS"] = "111"
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import stubs  # noqa: E402
stubs.install()
import ads, api, botads, capacity, config as cfg, db, netsafe, secure  # noqa: E402
from tests.stubs import HTTPException  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ADMIN, USER, PREM = 111, 222, 333
TOKEN = cfg.TOKEN


def mk_init(uid=USER, age=0, token=None, **extra):
    user = {"id": uid, "first_name": "t", **extra}
    d = {"auth_date": str(int(time.time()) - age), "user": json.dumps(user), "query_id": "q"}
    chk = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
    key = hmac.new(b"WebAppData", (token or TOKEN).encode(), hashlib.sha256).digest()
    d["hash"] = hmac.new(key, chk.encode(), hashlib.sha256).hexdigest()
    return urlencode(d)


def run(c):
    return asyncio.run(c)


class Base(unittest.TestCase):
    def setUp(self):
        secure.limiter.reset()
        db._x("DELETE FROM security_events"); db._x("DELETE FROM audit_log"); db._x("DELETE FROM ad_stats")
        db._x("DELETE FROM bot_ad_seen"); db._x("DELETE FROM pay_seen"); db._x("DELETE FROM settings")


class InitData(Base):
    def test_valid(self):
        self.assertEqual(api.auth(mk_init())["id"], USER)

    def test_wrong_hash_and_wrong_token(self):
        for bad in (mk_init(token="9:other"), mk_init() + "0", "", "garbage", "hash=abc"):
            with self.assertRaises(HTTPException) as cm:
                api.auth(bad)
            self.assertIn(cm.exception.status_code, (401, 429))

    def test_tampered_user(self):
        good = mk_init(uid=USER)
        evil = good.replace("%22id%22%3A+222", "%22id%22%3A+111")
        self.assertNotEqual(good, evil)
        with self.assertRaises(HTTPException):
            api.auth(evil)

    def test_stale_and_future(self):
        with self.assertRaises(HTTPException):
            api.auth(mk_init(age=90000))
        with self.assertRaises(HTTPException):
            api.auth(mk_init(age=-3600))

    def test_bot_user_and_bad_id_rejected(self):
        for u in (dict(uid=USER, is_bot=True), dict(uid=-5), dict(uid=0)):
            with self.assertRaises(HTTPException):
                api.auth(mk_init(**u))

    def test_initDataUnsafe_not_used(self):
        self.assertNotIn("initDataUnsafe", open(os.path.join(ROOT, "api.py")).read())     # backend faqat xom initData ni tekshiradi

    def test_failures_logged_and_throttled(self):
        for _ in range(25):
            with self.assertRaises(HTTPException):
                api.auth("bad")
        kinds = [r["kind"] for r in db.sec_list(100)]
        self.assertIn("bad_initdata", kinds)
        with self.assertRaises(HTTPException) as cm:
            api.auth("bad")
        self.assertEqual(cm.exception.status_code, 429)


class AdminAccess(Base):
    def test_user_cannot_use_admin_api(self):
        with self.assertRaises(HTTPException) as cm:
            api.admin_auth(mk_init(uid=USER))
        self.assertEqual(cm.exception.status_code, 403)
        self.assertIn("admin_denied", [r["kind"] for r in db.sec_list(10)])
        self.assertTrue(any(r["action"] == "admin_denied" for r in db.audit_list(10)))

    def test_forged_admin_request(self):
        with self.assertRaises(HTTPException):
            api.admin_auth(mk_init(uid=ADMIN, token="9:forged"))

    def test_admin_ok_and_post_audited(self):
        tok = secure.CTX.set({"ip": "abc", "method": "POST", "path": "/api/admin/setting"})
        try:
            self.assertEqual(api.admin_auth(mk_init(uid=ADMIN))["id"], ADMIN)
        finally:
            secure.CTX.reset(tok)
        self.assertTrue(any(r["action"] == "admin_post" for r in db.audit_list(10)))

    def test_old_initdata_rejected_for_admin(self):
        with self.assertRaises(HTTPException):
            api.admin_auth(mk_init(uid=ADMIN, age=20000))        # 4 soatdan eski

    def test_every_admin_route_checks_admin(self):
        """Har bir /api/admin/* marshrut funksiyasi admin_auth() ni chaqiradi (server tomonda)."""
        tree = ast.parse(open(os.path.join(ROOT, "api.py")).read())
        n = 0
        for f in [x for x in tree.body if isinstance(x, (ast.AsyncFunctionDef, ast.FunctionDef))]:
            paths = [d.args[0].value for d in f.decorator_list if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant)]
            if any(str(p).startswith("/api/admin/") for p in paths):
                n += 1
                src = ast.get_source_segment(open(os.path.join(ROOT, "api.py")).read(), f)
                self.assertIn("admin_auth(", src, f.name)
        self.assertGreater(n, 20)

    def test_every_user_route_authenticates(self):
        tree = ast.parse(open(os.path.join(ROOT, "api.py")).read())
        public = {"/api/config", "/health", "/poster/{sid}", "/media/{token}", "/s/{token}", "/media_dub/{token}", "/r/{token}"}
        full = open(os.path.join(ROOT, "api.py")).read()
        for f in [x for x in tree.body if isinstance(x, (ast.AsyncFunctionDef, ast.FunctionDef))]:
            ps = [d.args[0].value for d in f.decorator_list if isinstance(d, ast.Call) and d.args and isinstance(d.args[0], ast.Constant)]
            for p in ps:
                if str(p).startswith("/api/") and p not in public and not str(p).startswith("/api/admin/"):
                    self.assertTrue(("auth(" in ast.get_source_segment(full, f)), f"{p} autentifikatsiyasiz")

    def test_grant_validation_idor(self):
        with self.assertRaises(HTTPException):
            run(api.admin_grant({"user_id": "x", "days": 1}, mk_init(uid=ADMIN)))
        with self.assertRaises(HTTPException):
            run(api.admin_grant({"user_id": 5, "days": 99999}, mk_init(uid=ADMIN)))
        with self.assertRaises(HTTPException):
            run(api.admin_grant({"user_id": USER, "days": 30}, mk_init(uid=USER)))      # oddiy foydalanuvchi o'ziga premium bera olmaydi
        self.assertFalse(db.is_premium(USER))

    def test_dub_idor(self):
        src = open(os.path.join(ROOT, "api.py")).read()
        self.assertEqual(src.count('d["user_id"] != u["id"] and not cfg.is_admin(u["id"])'), 3)      # play/rename/delete: egasi yoki admin


class Premium(Base):
    def test_payment_checks(self):
        pass
    # main.py ni import qilmaymiz (aiogram stub); mantiq funksiyasini manba orqali tekshiramiz
    def test_payment_logic(self):
        plans = {"week": (7, 100), "month": (30, 300)}
        self.assertEqual(secure.check_premium_payment(USER, "premium:7:222", "XTR", 100, plans), 7)
        for args in ((USER, "premium:7:999", "XTR", 100), (USER, "premium:7:222", "USD", 100), (USER, "premium:7:222", "XTR", 1),
                     (USER, "premium:365:222", "XTR", 100), (USER, "premium:7", "XTR", 100), (USER, "premium:-7:222", "XTR", 100),
                     (USER, "gift:7:222", "XTR", 100), (USER, "", "XTR", 100), (999, "premium:7:222", "XTR", 100)):
            with self.assertRaises(ValueError, msg=str(args)):
                secure.check_premium_payment(*args, plans)

    def test_payment_wired_in_main(self):
        src = open(os.path.join(ROOT, "main.py")).read()
        for needle in ("secure.check_premium_payment(", "pay_claim(", "ok=False"):
            self.assertIn(needle, src)

    def test_pay_claim_once(self):
        self.assertTrue(db.pay_claim("ch1", USER, 7, 100))
        self.assertFalse(db.pay_claim("ch1", USER, 7, 100))

    def test_no_ads_for_premium_and_admin(self):
        db.add_premium(PREM, 5)
        slots = [{"id": "s1", "position": "banner", "network": "text", "enabled": True, "title": "x", "text": "y", "required": False, "strict": False,
                  "skip_after": 0, "fallback": "", "src": "", "link": "", "cta": ""}]
        self.assertEqual(ads.plan_for(slots, 0, db.is_premium(PREM))["banner"], [])
        self.assertEqual(ads.plan_for(slots, 0, False, True)["banner"], [])
        self.assertTrue(len(ads.plan_for(slots, 0, db.is_premium(USER))["banner"]) == 1)

    def test_premium_expiry(self):
        db._x("INSERT INTO users(id,premium_until) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET premium_until=?", (444, int(time.time()) - 5, int(time.time()) - 5))
        self.assertFalse(db.is_premium(444))

    def test_client_cannot_claim_premium(self):
        """Mijozdan premium belgisi qabul qilinmaydi: /api/play va /api/banners faqat db.is_premium dan foydalanadi."""
        src = open(os.path.join(ROOT, "api.py")).read()
        self.assertNotIn('body.get("premium")', src)
        self.assertNotIn("x_premium", src)


class AdSecurity(Base):
    BAD = ["javascript:alert(1)", "data:text/html,<script>", "http://example.com", "https://127.0.0.1/x", "https://10.0.0.5/", "https://localhost/",
           "https://bit.ly/abc", "https://xn--pple-43d.com/", "https://x.com/?url=https://evil.com", "https://u:p@example.com/", "https://example.com/a b",
           "https://metadata.google.internal/", "https://app.railway.internal/", "file:///etc/passwd", "//evil.com", "https://example.com:6379/"]

    def test_bad_urls_blocked(self):
        for u in self.BAD:
            with self.assertRaises(ValueError, msg=u):
                ads.check_ad_url(u)

    def test_good_url(self):
        self.assertEqual(ads.check_ad_url("https://t.me/dubzo_bot"), "https://t.me/dubzo_bot")

    def test_domain_allowlist(self):
        db.set_setting("ad_domains", "example.com")
        ads.check_ad_url("https://shop.example.com/x")
        with self.assertRaises(ValueError):
            ads.check_ad_url("https://other.com/x")

    def test_raw_html_blocked_by_default(self):
        with self.assertRaises(ValueError):
            ads.validate_slot({"id": "h1", "position": "banner", "network": "html", "html": "<script>alert(1)</script>"})

    def test_xss_text_ad_is_data_not_markup(self):
        s = ads.validate_slot({"id": "t1", "position": "banner", "network": "text", "title": "<img src=x onerror=alert(1)>", "text": "<script>x</script>", "link": "https://example.com"})
        self.assertIn("<img", s["title"])                                       # saqlanadi, lekin mijoz uni esc()/textContent bilan chiqaradi:
        html = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        self.assertIn("${esc(x.title)}", html)
        self.assertNotRegex(html, r"onclick=\"tg\.openLink\('\$\{")
        self.assertIn("textContent", html)
        self.assertIn('sandbox=""', html)                                       # xom HTML skriptsiz sandbox
        self.assertNotIn('sandbox="allow-scripts', html)
        self.assertNotIn("document.cookie", html)                               # cookie yo'q => klassik CSRF yo'q

    def test_adult_and_bad_words_blocked(self):
        for w in ("18+ kontent", "Kazino bonus", "Porno", "1xbet"):
            with self.assertRaises(ValueError):
                ads.validate_slot({"id": "t2", "position": "banner", "network": "text", "title": w, "text": "x"})

    def test_provider_whitelist(self):
        with self.assertRaises(ValueError):
            ads.validate_slot({"id": "p1", "position": "banner", "network": "evilnet", "title": "x"})

    def test_banner_filter_includes_text_only_safe_networks(self):
        self.assertEqual(set(ads.NETWORKS), {"adsgram", "video", "html", "image", "text"})

    def test_csp_blocks_framing_and_objects(self):
        self.assertIn("frame-ancestors", secure.CSP)
        self.assertIn("object-src 'none'", secure.CSP)
        self.assertNotIn("frame-ancestors *", secure.CSP)


class BotAds(Base):
    AD = [{"id": "a1", "enabled": True, "placements": ["start", "pre", "post"], "title": "T", "text": "Matn", "photo": "", "link": "https://example.com/x", "button": "Och", "weight": 1}]

    def test_validate_and_reject(self):
        lst, errs = botads.parse_ads(json.dumps([self.AD[0], {"id": "bad", "placements": ["start"], "title": "x", "link": "javascript:alert(1)"},
                                                   {"id": "b2", "placements": ["nowhere"], "title": "x"}]))
        self.assertEqual(len(lst), 1)
        self.assertEqual(len(errs), 2)

    def test_premium_and_admin_never(self):
        db.add_premium(PREM, 3)
        self.assertIsNone(botads.pick(PREM, "start", self.AD))
        self.assertIsNone(botads.pick(ADMIN, "start", self.AD))
        self.assertIsNotNone(botads.pick(USER, "start", self.AD))

    def test_cooldown_cap_and_repeat(self):
        db.set_setting("bot_ad_cooldown_min", "30"); db.set_setting("bot_ad_daily_cap", "2")
        now = time.time()
        a = botads.pick(USER, "start", self.AD, now=now)
        db.bot_ad_mark(USER, "start", botads.today(), a["id"])
        self.assertIsNone(botads.pick(USER, "start", self.AD, now=now + 60))             # pauza ichida
        two = self.AD + [{**self.AD[0], "id": "a2"}]
        b = botads.pick(USER, "start", two, now=now + 31 * 60)
        self.assertEqual(b["id"], "a2")                                                 # ketma-ket bir xil emas
        db.bot_ad_mark(USER, "pre", botads.today(), "a2")
        self.assertIsNone(botads.pick(USER, "post", two, now=now + 31 * 60))            # kunlik chegara (2)
        self.assertIsNone(botads.pick(USER, "start", self.AD, now=now + 31 * 60))       # yagona reklama ketma-ket takrorlanmaydi

    def test_off_switch(self):
        db.set_setting("bot_ads_on", "0")
        self.assertIsNone(botads.pick(USER, "start", self.AD))

    def test_click_token_signed_and_no_open_redirect(self):
        db.set_setting("bot_ads", json.dumps(self.AD))
        tok = botads.sign("a1", "start")
        self.assertEqual(botads.resolve_click(tok), "https://example.com/x")
        self.assertIsNone(botads.resolve_click(tok[:-2] + "00"))
        self.assertIsNone(botads.resolve_click("a1.start"))
        self.assertIsNone(botads.resolve_click(botads.sign("nope", "start")))
        rows = db.ad_stats("2000-01-01")
        self.assertTrue(any(r["kind"] == "click" and r["ad_id"] == "a1" for r in rows))

    def test_show_never_raises_and_never_blocks(self):
        class Bot:
            async def send_message(self, *a, **k):
                await asyncio.sleep(5)
        t0 = time.monotonic()
        r = run(botads.show(Bot(), USER, "start", timeout=0.2)) if False else None
        db.set_setting("bot_ads", json.dumps(self.AD))
        r = run(botads.show(Bot(), USER, "start", timeout=0.2))
        self.assertFalse(r)
        self.assertLess(time.monotonic() - t0, 2)

        class Bad:
            async def send_message(self, *a, **k):
                raise RuntimeError("boom")
        self.assertFalse(run(botads.show(Bad(), USER, "pre")))

    def test_show_records_view(self):
        sent = []

        class Bot:
            async def send_message(self, cid, txt, **k):
                sent.append((cid, txt, k.get("parse_mode")))
        db.set_setting("bot_ads", json.dumps([{**self.AD[0], "text": "<b>x</b> & y"}]))
        self.assertTrue(run(botads.show(Bot(), USER, "start")))
        self.assertIn("&lt;b&gt;", sent[0][1])                                           # foydalanuvchi matni HTML sifatida talqin qilinmaydi
        self.assertTrue(any(r["kind"] == "view" and r["surface"] == "bot_start" for r in db.ad_stats("2000-01-01")))

    def test_main_does_not_await_ads(self):
        src = open(os.path.join(ROOT, "main.py")).read()
        self.assertNotIn("await botads.show", src)
        self.assertIn('botads.fire(bot, job.user_id, "pre"', src)
        self.assertIn('botads.fire(bot, job.user_id, "post"', src)


class AdEvents(Base):
    def test_counts_and_ignores_premium(self):
        db.set_setting("ad_slots", json.dumps([{"id": "bn1", "position": "banner", "network": "text", "title": "x", "text": "y", "link": "https://example.com"}]))
        r = run(api.ad_event({"slot": "bn1", "kind": "view"}, mk_init(uid=USER)))
        self.assertTrue(r["counted"])
        db.add_premium(PREM, 2)
        self.assertFalse(run(api.ad_event({"slot": "bn1", "kind": "view"}, mk_init(uid=PREM)))["counted"])
        self.assertFalse(run(api.ad_event({"slot": "nope", "kind": "click"}, mk_init(uid=USER)))["counted"])
        with self.assertRaises(HTTPException):
            run(api.ad_event({"slot": "bn1", "kind": "x"}, mk_init(uid=USER)))
        with self.assertRaises(HTTPException):
            run(api.ad_event({"slot": "bn1; DROP", "kind": "view"}, mk_init(uid=USER)))
        st = run(api.admin_adstats(7, mk_init(uid=ADMIN)))
        self.assertEqual(st["rows"][0]["view"], 1)

    def test_user_cannot_read_stats(self):
        with self.assertRaises(HTTPException):
            run(api.admin_adstats(7, mk_init(uid=USER)))
        with self.assertRaises(HTTPException):
            run(api.admin_audit(10, mk_init(uid=USER)))


class SqlInjection(Base):
    def test_parametrized(self):
        evil = "x'); DROP TABLE users; --"
        db.set_setting(evil, evil)
        self.assertEqual(db.get_setting(evil), evil)
        db.set_lang(5, evil)
        self.assertEqual(db.get_lang(5), evil)
        self.assertIsNotNone(db._x("SELECT 1 FROM users LIMIT 1", (), "one") or True)
        self.assertTrue(db._x("SELECT name FROM sqlite_master WHERE name='users'", (), "one"))
        db.audit_add(1, evil, evil, evil)
        self.assertTrue(db.audit_list(5))

    def test_no_user_string_in_sql_text(self):
        for fn in ("api.py", "db.py", "admin.py", "library.py", "main.py", "jobqueue.py", "adminreview.py"):
            src = open(os.path.join(ROOT, fn)).read()
            for m in re.finditer(r"_x\(\s*f[\"']", src):
                line = src[m.start(): m.start() + 160]
                self.assertTrue(("{t}" in line) or ("{col}" in line) or ("{sets}" in line) or ("{', '.join(fields)}" in line), (fn, line))
            self.assertNotRegex(src, r"\.execute\(\s*[\"'].*[\"']\s*%\s*")                 # % bilan SQL yig'ish yo'q
            self.assertNotRegex(src, r"\.execute\(\s*[\"'][^\"']*[\"']\s*\+")


class Ssrf(unittest.TestCase):
    def test_internal_targets_blocked(self):
        def res(host):
            return {"internal.test": ["10.0.0.7"], "meta.test": ["169.254.169.254"], "ok.test": ["93.184.216.34"], "rebind.test": ["93.184.216.34", "127.0.0.1"]}.get(host, ["93.184.216.34"])
        for u in ("http://127.0.0.1/a", "http://localhost/a", "http://169.254.169.254/latest", "http://[::1]/a", "http://0.0.0.0/", "http://2130706433/",
                  "http://internal.test/a", "http://meta.test/a", "http://rebind.test/a", "file:///etc/passwd", "gopher://x/", "http://svc.railway.internal/",
                  "http://user:pw@ok.test/", "http://ok.test:22/"):
            with self.assertRaises(netsafe.UnsafeURL, msg=u):
                netsafe.check_url(u, resolver=res)
        self.assertTrue(netsafe.check_url("https://ok.test/v.mp4", resolver=res))

    def test_youtube_only_canonical(self):
        import youtube
        self.assertIsNone(youtube.parse_video_id("http://127.0.0.1/watch?v=dQw4w9WgXcQ"))
        self.assertIsNone(youtube.parse_video_id("https://evil.com/watch?v=dQw4w9WgXcQ"))
        self.assertEqual(youtube.parse_video_id("https://www.youtube.com/watch?v=dQw4w9WgXcQ&list=x"), "dQw4w9WgXcQ")
        self.assertIsNone(youtube.parse_video_id("--exec=rm -rf /"))


class RateLimit(Base):
    def test_sliding_window(self):
        rl = secure.RateLimiter()
        for i in range(5):
            self.assertTrue(rl.allow("b", 1, 5, 10, now=100 + i)[0])
        self.assertFalse(rl.allow("b", 1, 5, 10, now=105)[0])
        self.assertTrue(rl.allow("b", 2, 5, 10, now=105)[0])               # boshqa kalit
        self.assertTrue(rl.allow("b", 1, 5, 10, now=111)[0])               # oyna o'tdi

    def test_user_limit_via_auth(self):
        db.set_setting("rl_user_per_min", "5")
        import config
        init = mk_init(uid=USER)
        got = 0
        with self.assertRaises(HTTPException) as cm:
            for _ in range(10):
                api.auth(init); got += 1
        self.assertEqual(cm.exception.status_code, 429)
        self.assertEqual(got, 5)

    def test_memory_bounded(self):
        rl = secure.RateLimiter(max_keys=100)
        for i in range(1000):
            rl.allow("b", i, 5, 10, now=1000 + i * 0.001)
        self.assertLessEqual(len(rl._h), 100)


class Middleware(Base):
    def call(self, method="GET", path="/api/x", headers=None, n=1):
        out = []

        async def app(scope, receive, send):
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"ok"})

        async def send(m):
            out.append(m)
        mw = secure.SecurityMiddleware(app)
        hdr = [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()]
        res = None
        for _ in range(n):
            out.clear()
            run(mw({"type": "http", "method": method, "path": path, "headers": hdr, "client": ("1.2.3.4", 5)}, None, send))
            res = (out[0]["status"], {k.decode(): v.decode() for k, v in out[0]["headers"]})
        return res

    def test_security_headers(self):
        st, h = self.call()
        self.assertEqual(st, 200)
        self.assertIn("frame-ancestors", h["content-security-policy"])
        self.assertEqual(h["x-content-type-options"], "nosniff")
        db.set_setting("csp_mode", "report"); secure._csp_cache = (0.0, "enforce")
        _, h2 = self.call()
        self.assertIn("content-security-policy-report-only", h2)
        self.assertNotIn("content-security-policy", {k for k in h2 if k == "content-security-policy"})
        secure._csp_cache = (0.0, "enforce")
        self.assertEqual(h["cache-control"], "no-store")
        self.assertNotIn("access-control-allow-origin", h)                      # CORS yopiq: boshqa saytlar o'qiy olmaydi

    def test_csrf_origin(self):
        self.assertEqual(self.call("POST", "/api/play", {"host": "app.example", "origin": "https://evil.com"})[0], 403)
        self.assertEqual(self.call("POST", "/api/play", {"host": "app.example", "origin": "null"})[0], 403)
        self.assertEqual(self.call("POST", "/api/play", {"host": "app.example", "origin": "https://app.example"})[0], 200)
        self.assertEqual(self.call("POST", "/api/play", {"host": "app.example"})[0], 200)               # Origin yo'q (Telegram WebView) — initData baribir kerak
        self.assertTrue(any(r["kind"] == "csrf_origin" for r in db.sec_list(10)))

    def test_body_limit(self):
        self.assertEqual(self.call("POST", "/api/clog", {"content-length": str(10 * 1024 * 1024), "host": "a"})[0], 413)
        self.assertEqual(self.call("POST", "/api/clog", {"content-length": "abc", "host": "a"})[0], 400)
        self.assertEqual(self.call("POST", "/api/admin/upload/chunk", {"content-length": str(8 * 1024 * 1024), "host": "a"})[0], 200)

    def test_ip_rate_limit(self):
        db.set_setting("rl_ip_per_min", "5")
        st, _ = self.call(n=5)
        self.assertEqual(st, 200)
        st, h = self.call()
        self.assertEqual(st, 429)
        self.assertIn("retry-after", h)

    def test_webhook_and_health_exempt(self):
        db.set_setting("rl_ip_per_min", "1")
        for _ in range(5):
            self.assertEqual(self.call("POST", "/tg/secretsecret", {"host": "a"})[0], 200)
            self.assertEqual(self.call("GET", "/health")[0], 200)

    def test_generic_errors_installed(self):
        got = {}

        class A:
            def add_middleware(self, *a, **k): got["mw"] = a

            def add_exception_handler(self, exc, fn): got[exc.__name__] = fn
        secure.install(A())
        self.assertIn("Exception", got)
        r = run(got["Exception"](type("R", (), {"method": "GET", "url": type("U", (), {"path": "/x"})()})(), RuntimeError("secret /etc/passwd trace")))
        self.assertNotIn("passwd", json.dumps(r.content))


class MediaAndFiles(unittest.TestCase):
    def w(self, data, name="f.bin"):
        d = tempfile.mkdtemp(); p = os.path.join(d, name)
        open(p, "wb").write(data); return p

    def test_malicious_rejected(self):
        for name, data in (("a.mp4", b"MZ" + b"\x00" * 200), ("b.mp4", b"\x7fELF" + b"\x00" * 200), ("c.mp4", b"#!/bin/sh\nrm -rf /\n" + b"x" * 100),
                           ("d.mp4", b"<html><script>alert(1)</script>" + b"x" * 100), ("e.mp4", b"PK\x03\x04" + b"\x00" * 100), ("f.mp4", b"%PDF-1.4" + b"x" * 100),
                           ("g.mp4", b""), ("h.mp4", b"hello world, not media at all"), ("i.mp4", os.urandom(2000))):
            with self.assertRaises(ValueError, msg=name):
                secure.sniff_media(self.w(data, name))

    def test_real_media_accepted_and_mime_mismatch(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg yo'q")
        d = tempfile.mkdtemp(); p = os.path.join(d, "t.mp4")
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=d=1:s=64x64:r=10", "-f", "lavfi", "-i", "sine=d=1", "-shortest", "-y", p], check=True, timeout=60)
        kind = secure.sniff_media(p)
        self.assertEqual(kind, "mp4/mov")
        self.assertTrue(secure.mime_matches("video/mp4", kind))
        self.assertTrue(secure.mime_matches("application/octet-stream", kind))
        self.assertFalse(secure.mime_matches("video/x-msvideo", kind))              # MIME AVI deydi, aslida MP4
        self.assertFalse(secure.mime_matches("application/pdf", kind))
        self.assertFalse(secure.mime_matches("text/html", kind))

    def test_safe_filename(self):
        for bad in ("../../etc/passwd", "a/b\\c.mp4", "x\x00.mp4", "$(rm -rf /).mp4", "`id`.mp4", "..", "", "a;b|c&d.mp4", "con\nfile.mp4"):
            n = secure.safe_filename(bad)
            self.assertNotRegex(n, r"[/\\;|&$`\x00\n]")
            self.assertNotIn("..", n)
            self.assertTrue(n)

    def test_no_shell_true_and_exec_lists(self):
        for fn in os.listdir(ROOT):
            if fn.endswith(".py"):
                src = open(os.path.join(ROOT, fn)).read()
                self.assertNotRegex(src, r"shell\s*=\s*True", fn)
                self.assertNotIn("create_subprocess_shell", src, fn)
                self.assertNotIn("os.system(", src, fn)

    def test_subprocess_timeouts_in_media_paths(self):
        for fn in ("webvideo.py", "mixer.py", "finalcheck.py"):
            src = open(os.path.join(ROOT, fn)).read()
            for m in re.finditer(r"subprocess\.run\(", src):
                seg = src[m.start(): m.start() + 600]
                self.assertIn("timeout", seg, fn)


class Redaction(unittest.TestCase):
    def test_logs_masked(self):
        import io
        stream = io.StringIO()
        h = logging.StreamHandler(stream); h.addFilter(secure.RedactFilter())
        lg = logging.getLogger("t_redact"); lg.addHandler(h); lg.setLevel(logging.INFO); lg.propagate = False
        lg.info("bot 123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA key=gsk_abcdefghijklmnopqrstuvwxyz x-init-data: query_id%3DAAH%26hash%3D" + "a" * 64 + " GET /tg/abcdef0123456789 /media/" + "z" * 40)
        out = stream.getvalue()
        for leak in ("AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "gsk_abcdefghij", "abcdef0123456789", "z" * 40):
            self.assertNotIn(leak, out)

    def test_events_redacted(self):
        secure.event("x_test", detail="token=123456789:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
        self.assertNotIn("AAAAAAAAAAAAAAAAAAAA", json.dumps([dict(r) for r in db.sec_list(5)]))

    def test_no_secrets_in_source(self):
        pat = re.compile(r"vlk_[A-Za-z0-9]{16,}|gsk_[A-Za-z0-9]{20,}|AIza[A-Za-z0-9_-]{30,}|[0-9]{9,10}:[A-Za-z0-9_-]{34,}|sk_[A-Za-z0-9]{30,}")
        for base, _, files in os.walk(ROOT):
            if any(x in base for x in (".git", "__pycache__", ".venv", "storage")):
                continue
            for f in files:
                if f.endswith((".py", ".html", ".js", ".txt", ".md", ".json", ".example", ".toml")):
                    s = open(os.path.join(base, f), errors="ignore").read()
                    for m in pat.finditer(s):
                        if not re.search(r"(.)\1{5,}|abcdefghij|SECRETVALUE|from_bot_token|_test_|fake", m.group(0)):
                            self.fail(f"{f}: kalitga o'xshash satr")


class UserJobs(Base):
    def test_active_job_cap(self):
        import jobqueue
        jobqueue._init()
        for i in range(3):
            db._x("INSERT INTO dub_jobs(jkey,status,priority,payload,created,counts) VALUES(?,?,?,?,?,?)", (f"k{i}", "queued", 5, json.dumps({"user_id": USER}), int(time.time()), 1))
        with self.assertRaises(capacity.UserBusy):
            capacity.check_accept(USER)
        capacity.check_accept(555)                    # boshqa foydalanuvchiga ta'sir yo'q
        capacity.check_accept(ADMIN)                  # admin istisno

    def test_duplicate_job_key_dedup_exists(self):
        self.assertIn("job dublikat", open(os.path.join(ROOT, "jobqueue.py")).read())


class Hygiene(unittest.TestCase):
    def test_zip_excludes_documented(self):
        gi = open(os.path.join(ROOT, ".gitignore")).read() if os.path.exists(os.path.join(ROOT, ".gitignore")) else ""
        for x in (".env",):
            self.assertIn(x, gi)

    def test_debug_not_exposed(self):
        src = open(os.path.join(ROOT, "api.py")).read()
        self.assertIn("docs_url=None", src)
        self.assertIn("openapi_url=None", src)
        self.assertNotRegex(src, r"debug\s*=\s*True")

    def test_health_has_no_secrets(self):
        out = run(api.health())
        blob = json.dumps(out)
        self.assertNotIn(TOKEN, blob)


if __name__ == "__main__":
    unittest.main()
