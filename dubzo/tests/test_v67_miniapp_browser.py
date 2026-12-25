"""HAQIQIY Chromium: Mini App to'liq yuklanadi (JS xatosiz), majburiy obuna oynasi, 403 'subscribe' bilan ochiladi, 'Tekshirish' yopadi.
Telegram WebApp va /api — STUB (haqiqiy server/Telegram EMAS)."""
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:  # noqa: BLE001
    HAVE_PW = False

STUB = """<script>window.__alerts=[];window.__links=[];window.Telegram={WebApp:{ready(){},expand(){},disableVerticalSwipes(){},initData:'x',initDataUnsafe:{user:{id:1}},
showAlert(m){window.__alerts.push(m)},openLink(u){window.__links.push(u)},openTelegramLink(u){window.__links.push(u)},HapticFeedback:{impactOccurred(){}},
BackButton:{show(){},hide(){},onClick(){},offClick(){}},MainButton:{},themeParams:{},colorScheme:'dark',onEvent(){},offEvent(){},isVersionAtLeast(){return true},
platform:'android',version:'7.0',viewportHeight:800,setHeaderColor(){},setBackgroundColor(){},close(){}}}</script>"""


@unittest.skipUnless(HAVE_PW, "Playwright yo'q (BLOCKED)")
class MiniApp(unittest.TestCase):
    def open(self, state):
        html = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        sched = open(os.path.join(ROOT, "miniapp", "sched.js"), encoding="utf-8").read()
        self.errs, self.calls = [], []
        p = sync_playwright().start()
        try:
            b = p.chromium.launch()
        except Exception as e:  # noqa: BLE001
            p.stop()
            self.skipTest(f"Chromium yo'q: {type(e).__name__}")
        self.addCleanup(p.stop)
        self.addCleanup(b.close)
        pg = b.new_page()
        pg.on("pageerror", lambda e: self.errs.append(str(e)))
        pg.on("console", lambda m: self.errs.append("console: " + m.text) if m.type == "error" and "Failed to load resource" not in m.text else None)

        def j(r, obj, status=200):
            r.fulfill(status=status, body=json.dumps(obj), content_type="application/json")

        def route(r):
            u = r.request.url
            path = u.split("dubzo.test", 1)[1]
            if path == "/":
                return r.fulfill(body=STUB + html, content_type="text/html")
            if path.endswith("sched.js"):
                return r.fulfill(body=sched, content_type="application/javascript")
            if "telegram-web-app" in u:
                return r.fulfill(body="", content_type="application/javascript")
            if path.startswith("/api/"):
                self.calls.append(path)
                if path.startswith("/api/sub"):
                    fresh = "fresh=1" in path
                    chs = state["chs"]
                    if fresh and state.get("join_after_check"):
                        state["chs"] = chs = []
                    return j(r, {"channels": chs})
                if path.startswith("/api/play"):
                    return j(r, {"detail": "subscribe"}, 403) if state["chs"] else j(r, {"locked": False})
                if path.startswith("/api/me"):
                    return j(r, {"id": 1, "name": "T", "premium": False, "until": 0, "admin": False})
                if path.startswith("/api/config"):
                    return j(r, {})
                if path.startswith("/api/series/"):
                    return j(r, {"id": 1, "uz": "Serial bir", "ru": "Сериал", "genre": "Drama", "category": "", "desc_uz": "Tavsif", "desc_ru": "", "poster": "",
                                 "total": 3, "episodes": [{"ep": 1, "langs": ["uz"], "vip": False}, {"ep": 2, "langs": ["uz"], "vip": True}]})
                if path.startswith("/api/series"):
                    return j(r, [{"id": 1, "uz": "Serial bir", "ru": "Сериал", "genre": "Drama", "category": "", "desc_uz": "Tavsif", "desc_ru": "", "poster": "",
                                  "total": 3, "cnt": 2}])
                if path.startswith("/api/banners"):
                    return j(r, [])
                if path.startswith("/api/card"):
                    return j(r, {"enabled": False})
                if path.startswith("/api/ref"):
                    return j(r, {"link": "https://t.me/x?start=1", "count": 0, "days": 0})
                if path.startswith("/api/admin/overview"):
                    return j(r, {"stats": {"users": 1, "premium": 0, "series": 1, "episodes": 2, "views": 0}, "settings": {}, "requests": [], "queue": [], "plans": {}})
                return j(r, [])
            r.fulfill(status=404, body="")

        pg.route("http://dubzo.test/**", route)
        pg.goto("http://dubzo.test/")
        pg.wait_for_timeout(1200)
        return pg

    def test_loads_without_js_errors_when_no_subscription_needed(self):
        pg = self.open({"chs": []})
        self.assertEqual(self.errs, [])
        self.assertEqual(pg.locator("#subov").count(), 0)
        self.assertIn("/api/sub", self.calls)

    def test_click_through_main_screens_without_js_errors(self):
        pg = self.open({"chs": []})
        self.assertGreater(len(pg.inner_text("#v")), 5)                    # bosh sahifa chizildi
        self.assertIn("Serial bir", pg.inner_text("#v"))
        pg.evaluate("open_(1)")
        pg.wait_for_timeout(500)
        txt = pg.inner_text("#v")
        self.assertIn("Serial bir", txt)
        self.assertIn("Tavsif", txt)
        pg.evaluate("premium()")
        pg.wait_for_timeout(500)
        self.assertGreater(len(pg.inner_text("#v")), 5)
        pg.evaluate("home()")
        pg.wait_for_timeout(400)
        self.assertIn("Serial bir", pg.inner_text("#v"))
        for n in ("n1", "n2"):                                             # pastki tugmalar
            pg.click("#" + n)
            pg.wait_for_timeout(300)
        self.assertEqual(self.errs, [])

    def test_subscribe_overlay_check_button_and_links(self):
        chs = [{"title": "Kanal A", "link": "https://t.me/kanala"}, {"title": "Kanal B", "link": "https://t.me/+abc"}]
        st = {"chs": chs, "join_after_check": True}
        pg = self.open(st)
        self.assertEqual(pg.locator("#subov").count(), 1)
        btns = pg.locator("#subov button")
        self.assertEqual(btns.count(), 3)                                  # 2 kanal + tekshirish
        btns.nth(0).click()
        self.assertEqual(pg.evaluate("window.__links"), ["https://t.me/kanala"])
        btns.nth(2).click()                                                # obuna bo'lgach tekshirish -> oyna yopiladi
        pg.wait_for_timeout(800)
        self.assertEqual(pg.locator("#subov").count(), 0)
        self.assertEqual(self.errs, [])

    def test_still_missing_after_check_keeps_overlay(self):
        st = {"chs": [{"title": "Kanal A", "link": "https://t.me/kanala"}]}
        pg = self.open(st)
        pg.locator("#subov button").last.click()
        pg.wait_for_timeout(600)
        self.assertEqual(pg.locator("#subov").count(), 1)
        self.assertTrue(pg.evaluate("window.__alerts.length") >= 1)        # "hali a'zo bo'lmagan kanallar bor"
        self.assertEqual(self.errs, [])

    def test_play_403_subscribe_opens_overlay(self):
        st = {"chs": []}
        pg = self.open(st)
        st["chs"] = [{"title": "Kanal A", "link": "https://t.me/kanala"}]      # keyin obunadan chiqdi
        pg.evaluate("api('play',{series:1,ep:1}).catch(()=>0)")
        pg.wait_for_timeout(800)
        self.assertEqual(pg.locator("#subov").count(), 1)
        self.assertEqual(self.errs, [])


if __name__ == "__main__":
    unittest.main()
