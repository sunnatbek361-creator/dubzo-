"""Mini App'ni haqiqiy Chromium'da sinash (Telegram, API, reklama tarmog'i soxta). Playwright/Chromium bo'lmasa o'tkazib yuboriladi.
Video: WebM (headless Chromium'da H.264 yo'q); mantiq (hodisalar, reklama oqimi) kodek'ka bog'liq emas."""
import json
import re
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlparse

try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except ImportError:
    HAVE_PW = False

ROOT = Path(__file__).resolve().parent.parent
MEDIA = ROOT / "tests" / "media"
TG_STUB = """window.Telegram={WebApp:{initData:"x",initDataUnsafe:{user:{id:1,language_code:"uz"}},ready(){},expand(){},
disableVerticalSwipes(){},showAlert(m){(window.__alerts=window.__alerts||[]).push(m)},openLink(u){(window.__links=window.__links||[]).push(u)},
openInvoice(){},colorScheme:"dark",themeParams:{},isVersionAtLeast(){return true},setHeaderColor(){},setBackgroundColor(){}}};"""
ADS_OK = "window.Adsgram={init:function(o){return {show:function(){window.__adShow=(window.__adShow||0)+1;return Promise.resolve({done:true})}}}};"

SERIES = {"id": 1, "uz": "Test", "ru": "Тест", "genre": "drama", "category": "", "desc_uz": "", "desc_ru": "", "poster": "",
          "total": 2, "episodes": [{"ep": 1, "langs": ["uz"]}, {"ep": 2, "langs": ["uz"]}]}


def play_payload(slots=None, duration=4.0, banner=None):
    return {"url": "/media/x", "duration": duration, "ads": bool(slots), "watermark": "@bot",
            "plan": {"slots": slots or [], "banner": banner or []}}


class App:
    def __init__(self, play, admin=False, ads_script=ADS_OK, extra=None):
        self.play, self.admin, self.ads_script, self.extra = play, admin, ads_script, extra or {}
        self.log = []          # (kind, path, body) tartib bilan

    def handle(self, route, request):
        u = urlparse(request.url)
        path = u.path
        if u.netloc == "telegram.org":
            return route.fulfill(status=200, content_type="application/javascript", body=TG_STUB)
        if u.netloc == "sad.adsgram.ai":
            if self.ads_script is None:
                return route.abort()
            return route.fulfill(status=200, content_type="application/javascript", body=self.ads_script)
        if u.netloc == "x.test":
            import base64
            png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==")
            return route.fulfill(status=200, content_type="image/png", body=png)
        if u.netloc != "app.test":
            return route.abort()
        if path in ("/", "/index.html"):
            return route.fulfill(status=200, content_type="text/html", body=(ROOT / "miniapp" / "index.html").read_text(encoding="utf-8"))
        if path == "/sched.js":
            return route.fulfill(status=200, content_type="application/javascript", body=(ROOT / "miniapp" / "sched.js").read_text(encoding="utf-8"))
        if path.startswith("/media/"):
            self.log.append(("media", path, None))
            return route.fulfill(status=200, content_type="video/webm", body=(MEDIA / "main.webm").read_bytes())
        if path.startswith("/s/"):
            self.log.append(("sponsor", path, None))
            return route.fulfill(status=200, content_type="video/webm", body=(MEDIA / "sponsor.webm").read_bytes())
        if path.startswith("/api/"):
            body = None
            if request.post_data and request.method == "POST" and "octet" not in (request.header_value("content-type") or ""):
                try:
                    body = json.loads(request.post_data)
                except ValueError:
                    pass
            name = path[5:]
            self.log.append(("api", name, body))
            return route.fulfill(status=200, content_type="application/json", body=json.dumps(self.api(name, body, u)))
        return route.fulfill(status=404, body="")

    def api(self, name, body, u):
        if name in self.extra:
            r = self.extra[name]
            return r(body, u) if callable(r) else r
        if name == "config":
            return {"adsgram": "", "plans": {}}
        if name == "me":
            return {"id": 1, "name": "T", "premium": False, "until": 0, "admin": self.admin}
        if name == "series":
            return [{"id": 1, "uz": "Test", "ru": "Тест", "genre": "drama", "category": "", "poster": "", "cnt": 2, "total": 2}]
        if name == "series/1":
            return SERIES
        if name in ("dubs", "categories", "banners"):
            return []
        if name == "play":
            return self.play(body) if callable(self.play) else self.play
        if name == "ad_done":
            return {"pass": "PASS"}
        return {}

    def names(self):
        return [(k, n) for k, n, _ in self.log if k in ("api", "media", "sponsor")]


@unittest.skipUnless(HAVE_PW, "playwright yo'q")
class MiniAppBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pw = sync_playwright().start()
        try:
            cls.browser = cls.pw.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
        except Exception as e:                       # brauzer o'rnatilmagan
            cls.pw.stop()
            raise unittest.SkipTest(f"chromium ishga tushmadi: {str(e)[:80]}")

    @classmethod
    def tearDownClass(cls):
        cls.browser.close()
        cls.pw.stop()

    def open(self, app: App):
        ctx = self.browser.new_context(viewport={"width": 420, "height": 800})
        ctx.route("**/*", app.handle)
        page = ctx.new_page()
        self.errors = []
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.goto("http://app.test/")
        self.addCleanup(ctx.close)
        return page

    def play_first(self, page):
        page.wait_for_selector(".s")
        page.click(".s")
        page.wait_for_selector(".eps button:not([disabled])")
        page.click(".eps button:not([disabled])")

    def test_duration_comes_from_server_so_timecode_is_never_0_00_total(self):
        app = App(play_payload(duration=4.0))
        page = self.open(app)
        self.play_first(page)
        page.wait_for_function("document.getElementById('pl').style.display==='flex'")
        page.wait_for_function("document.getElementById('tc').textContent.endsWith('/ 0:04')", timeout=5000)
        page.wait_for_function("document.getElementById('vid').currentTime>0.5", timeout=8000)
        self.assertTrue(page.inner_text("#tc").endswith("/ 0:04"))
        self.assertEqual(self.errors, [])

    def test_locked_preroll_main_video_requested_only_after_sponsor_and_pass(self):
        sponsor = {"id": "pre1", "url": "/s/tok", "duration": 2, "skip_after": 0, "link": ""}

        def play(body):
            if not body.get("pass"):
                return {"locked": True, "duration": 4.0, "sponsor": sponsor, "ad_token": "adt.1.1.pre1.1.sig"}
            return play_payload()
        app = App(play)
        page = self.open(app)
        self.play_first(page)
        page.wait_for_function("document.getElementById('vid').currentTime>0.3", timeout=15000)
        seq = app.names()
        i_sp = seq.index(("sponsor", "/s/tok"))
        i_done = seq.index(("api", "ad_done"))
        i_media = next(i for i, x in enumerate(seq) if x[0] == "media")
        self.assertTrue(i_sp < i_done < i_media, seq)
        plays = [b for k, n, b in app.log if k == "api" and n == "play"]
        self.assertEqual([bool(b.get("pass")) for b in plays], [False, True])
        self.assertEqual(page.evaluate("document.getElementById('sp').style.display"), "none")

    def test_midroll_pauses_video_post_roll_overlay_then_skip(self):
        slots = [{"id": "m", "position": "mid", "network": "adsgram", "block_id": "1", "marks": [1], "enabled": True},
                 {"id": "p", "position": "post", "network": "html", "html": "<b>x</b>", "skip_after": 1, "enabled": True}]
        app = App(play_payload(slots))
        page = self.open(app)
        self.play_first(page)
        page.wait_for_function("window.__adShow===1", timeout=10000)
        page.wait_for_function("document.getElementById('vid').currentTime>1.2", timeout=10000)
        page.wait_for_function("document.getElementById('sp').style.display==='flex'", timeout=10000)   # post-roll
        self.assertEqual(page.evaluate("document.querySelectorAll('#sx_body iframe').length"), 1)
        self.assertEqual(page.evaluate("document.querySelector('#sx_body iframe').getAttribute('sandbox')"), "allow-scripts allow-popups")
        page.wait_for_function("document.getElementById('sx_skip').style.display===''", timeout=5000)
        page.click("#sx_skip")
        page.wait_for_function("document.getElementById('sp').style.display==='none'")
        self.assertEqual(page.evaluate("window.__adShow"), 1)

    def test_each_midroll_mark_fires_exactly_once_and_video_resumes(self):
        slots = [{"id": "m", "position": "mid", "network": "adsgram", "block_id": "1", "marks": [1, 2], "enabled": True}]
        page = self.open(App(play_payload(slots)))
        self.play_first(page)
        page.wait_for_function("window.__adShow===2", timeout=12000)
        page.wait_for_function("document.getElementById('vid').currentTime>2.3", timeout=8000)
        page.wait_for_timeout(1200)
        self.assertEqual(page.evaluate("window.__adShow"), 2)       # qayta ko'rsatilmaydi

    def test_blocked_third_party_sdk_falls_back_to_first_party_sponsor(self):
        fb = {"id": "f", "position": "pre", "network": "video", "sponsor": {"id": "f", "url": "/s/fb", "duration": 2, "skip_after": 0}}
        slots = [{"id": "a", "position": "pre", "network": "adsgram", "block_id": "1", "required": True, "enabled": True, "fallback_slot": fb}]
        app = App(play_payload(slots), ads_script=None)          # adsgram skripti bloklangan (adblock)
        page = self.open(app)
        self.play_first(page)
        page.wait_for_function("document.getElementById('vid').currentTime>0.3", timeout=15000)
        seq = app.names()
        self.assertIn(("sponsor", "/s/fb"), seq)
        self.assertEqual(page.evaluate("typeof window.Adsgram"), "undefined")

    def test_required_without_fallback_strict_blocks_video_non_strict_opens_after_retries(self):
        for strict, expect_play in ((True, False), (False, True)):
            slots = [{"id": "a", "position": "pre", "network": "adsgram", "block_id": "1", "required": True, "strict": strict, "enabled": True}]
            app = App(play_payload(slots), ads_script=None)
            page = self.open(app)
            self.play_first(page)
            if expect_play:
                page.wait_for_function("document.getElementById('vid').currentTime>0.3", timeout=15000)
            else:
                page.wait_for_function("document.getElementById('pl').style.display==='none'", timeout=15000)
                self.assertEqual(page.evaluate("document.getElementById('vid').currentTime"), 0)

    def test_banner_rendered_on_home_for_image_slot(self):
        ban = [{"id": "h", "position": "banner", "network": "image", "src": "https://x.test/b.png", "link": "https://x.test", "enabled": True}]
        app = App(play_payload(), extra={"banners": ban})
        page = self.open(app)
        page.wait_for_selector("#bn .bx img")
        self.assertEqual(page.get_attribute("#bn .bx img", "src"), "https://x.test/b.png")

    def test_player_has_save_deterrents(self):
        page = self.open(App(play_payload()))
        page.wait_for_selector("#vid", state="attached")
        self.assertIn("nodownload", page.get_attribute("#vid", "controlslist"))
        self.assertIsNotNone(page.get_attribute("#vid", "disablepictureinpicture"))
        prevented = page.evaluate("""()=>{const e=new MouseEvent('contextmenu',{bubbles:true,cancelable:true});
          document.getElementById('vid').dispatchEvent(e);return e.defaultPrevented}""")
        self.assertTrue(prevented)

    def _admin_extra(self, chunks, finishes):
        series = [{"id": 1, "uz": "Test", "ru": "Тест", "genre": "", "category": "", "desc_uz": "", "desc_ru": "", "poster": "", "cnt": 1,
                   "total": 5, "episodes": [{"id": 9, "ep": 1, "lang": "uz"}]}]
        overview = {"stats": {"users": 1, "premium": 0, "series": 1, "episodes": 1, "dubs": 0, "queue": 0, "requests": 0},
                    "backend": "cloud", "ready": True, "settings": {}, "hook": {}, "dub_langs": ["uz"], "categories": [],
                    "requests": [], "series": series}

        def chunk(body, u):
            q = parse_qs(u.query)
            chunks.append(q)
            return {"size": int(q["total"][0])}

        def finish(body, u):
            finishes.append(body)
            return {"ok": True, "queued": len(finishes)}
        return {"admin/overview": overview, "admin/queue": {"queued": 0, "done": 0, "failed": 0, "workers": 3, "running": [], "recent": []},
                "admin/ads": {"raw": "[]", "files": [], "positions": [], "networks": []},
                "admin/upload/status": {"size": 0}, "admin/upload/chunk": chunk, "admin/upload/finish": finish}

    def test_admin_multi_upload_numbers_from_file_names_and_warns_about_replace(self):
        chunks, finishes = [], []
        app = App(play_payload(), admin=True, extra=self._admin_extra(chunks, finishes))
        page = self.open(app)
        dialogs = []
        page.on("dialog", lambda d: (dialogs.append(d.message), d.accept()))
        page.wait_for_selector(".s")
        page.evaluate("admin()")
        page.wait_for_selector("#qmon")
        page.evaluate("toggleSerEdit(1)")      # serial tahrir paneli ochiladi
        page.wait_for_selector("#up_f_1")
        page.set_input_files("#up_f_1", [{"name": n, "mimeType": "video/mp4", "buffer": b"x" * 2048} for n in ("3.mp4", "1.mp4", "2.mp4")])
        page.select_option("#up_k_1", "raw")
        page.click("#up_b_1")
        page.wait_for_function("document.querySelectorAll('#up_list_1 span').length===3 && [...document.querySelectorAll('#up_list_1 span')].every(s=>s.textContent.startsWith('✅'))", timeout=15000)
        self.assertEqual(sorted(f["ep"] for f in finishes), [1, 2, 3])
        self.assertEqual({f["kind"] for f in finishes}, {"raw"})
        self.assertEqual({f["series"] for f in finishes}, {1})
        self.assertIn("Mavjud qism almashtiriladi: 1", dialogs[0])
        self.assertEqual(len(chunks), 3)
        self.assertEqual(self.errors, [])

    def test_admin_ads_panel_saves_json_and_shows_server_errors(self):
        saved = []
        chunks, finishes = [], []
        extra = self._admin_extra(chunks, finishes)
        extra["admin/ads"] = lambda body, u: ({"ok": False, "errors": ["x: noto'g'ri"]} if body and body.get("raw") == "BAD" else
                                              ({"ok": True, "saved": 1, "errors": []} if body else {"raw": "[]", "files": [{"file": "s1", "duration": 5, "mb": 1}]}))
        app = App(play_payload(), admin=True, extra=extra)
        page = self.open(app)
        page.wait_for_selector(".s")
        page.evaluate("admin()")
        page.wait_for_selector("#adj")
        page.wait_for_function("document.getElementById('adf').textContent.includes('s1')")
        page.fill("#adj", "BAD")
        page.click("text=💾 Saqlash")
        page.wait_for_function("document.getElementById('adm').textContent.includes('noto')")
        page.click("text=Namuna")
        self.assertIn('"position": "pre"', page.input_value("#adj"))
        page.click("text=💾 Saqlash")
        page.wait_for_function("document.getElementById('adm').textContent.includes('Saqlandi')")


if __name__ == "__main__":
    unittest.main()
