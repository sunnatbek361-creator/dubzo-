"""HAQIQIY Chromium (Playwright): Mini App sponsor oqimi asosiy video holatiga tegmaydi.
Telegram WebApp va /api — STUB (haqiqiy Telegram Android WebView EMAS, haqiqiy server EMAS). Playwright/Chromium/ffmpeg bo'lmasa — o'tkazib yuboriladi."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    from playwright.sync_api import sync_playwright
    HAVE_PW = True
except Exception:  # noqa: BLE001
    HAVE_PW = False

STUB = """<script>window.Telegram={WebApp:{ready(){},expand(){},disableVerticalSwipes(){},initData:'x',initDataUnsafe:{user:{id:1}},showAlert(){},openLink(){},
openTelegramLink(){},HapticFeedback:{impactOccurred(){}},BackButton:{show(){},hide(){},onClick(){}},MainButton:{},themeParams:{},colorScheme:'dark',
onEvent(){},offEvent(){},isVersionAtLeast(){return true},platform:'android',version:'7.0',viewportHeight:800,setHeaderColor(){},setBackgroundColor(){}}}</script>"""

JS = """async(skipAfter)=>{
  const v=document.getElementById('vid');v.src='/media/main.mp4';v.muted=true;
  await new Promise(r=>v.addEventListener('loadedmetadata',r,{once:true}));
  v.currentTime=7;v.volume=0.35;v.playbackRate=1.5;
  await new Promise(r=>setTimeout(r,300));
  const before={src:v.src,t:v.currentTime,vol:v.volume,rate:v.playbackRate};window.__mark=v;
  const t0=Date.now(),sk=document.getElementById('sx_skip');let shown=null;
  const iv=setInterval(()=>{if(shown===null&&sk.style.display!=='none')shown=(Date.now()-t0)/1000},100);
  const ok=await runSponsor({url:'/media/spn.mp4',duration:6,skip_after:skipAfter,link:''});
  clearInterval(iv);const v2=document.getElementById('vid');
  return {ok,shown,sameEl:v2===window.__mark,sameSrc:v2.src===before.src,t:v2.currentTime,vol:v2.volume,rate:v2.playbackRate,before}}"""


@unittest.skipUnless(HAVE_PW and shutil.which("ffmpeg"), "Playwright/ffmpeg yo'q (BLOCKED)")
class SponsorInBrowser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        for name, src, dur in (("main.mp4", "testsrc=s=320x240:r=15", 20), ("spn.mp4", "color=c=blue:s=320x240:r=15", 6)):
            subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{src}:d={dur}", "-f", "lavfi", "-i", f"sine=frequency=440:d={dur}",
                            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", os.path.join(cls.d, name)], check=True)

    def run_case(self, skip_after):
        html = open(os.path.join(ROOT, "miniapp", "index.html"), encoding="utf-8").read()
        sched = open(os.path.join(ROOT, "miniapp", "sched.js"), encoding="utf-8").read()
        with sync_playwright() as p:
            try:
                b = p.chromium.launch(args=["--autoplay-policy=no-user-gesture-required"])
            except Exception as e:  # noqa: BLE001
                self.skipTest(f"Chromium ishga tushmadi: {type(e).__name__}")
            pg = b.new_page()
            errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            ranges = []

            def route(r):
                u = r.request.url
                if u.endswith("/"):
                    return r.fulfill(body=STUB + html, content_type="text/html")
                if u.endswith("sched.js"):
                    return r.fulfill(body=sched, content_type="application/javascript")
                if "telegram-web-app" in u:
                    return r.fulfill(body="", content_type="application/javascript")
                if "/media/" in u:
                    data = open(os.path.join(self.d, u.rsplit("/", 1)[1]), "rb").read()
                    rng = r.request.headers.get("range")
                    if rng:
                        ranges.append(rng)
                        a, bb = rng.replace("bytes=", "").split("-")
                        a, bb = int(a), int(bb) if bb else len(data) - 1
                        return r.fulfill(status=206, body=data[a:bb + 1], headers={"content-type": "video/mp4", "accept-ranges": "bytes",
                                                                                   "content-range": f"bytes {a}-{bb}/{len(data)}"})
                    return r.fulfill(body=data, headers={"content-type": "video/mp4", "accept-ranges": "bytes"})
                if "/api/" in u:
                    return r.fulfill(body="[]", content_type="application/json")
                r.fulfill(status=404, body="")

            pg.route("http://dubzo.test/**", route)
            pg.goto("http://dubzo.test/")
            pg.wait_for_timeout(1200)
            res = pg.evaluate(JS, skip_after)
            b.close()
        self.assertEqual(errs, [])
        return res

    def test_skip_time_is_respected_and_main_video_untouched(self):
        for sa in (1, 3):
            r = self.run_case(sa)
            self.assertTrue(r["ok"], r)
            self.assertGreaterEqual(r["shown"], sa - 0.1, r)         # skip tugmasi belgilangan vaqtdan oldin chiqmaydi
            self.assertLess(r["shown"], sa + 1.2, r)
            self.assertTrue(r["sameEl"] and r["sameSrc"], r)          # asosiy <video> va uning URL'i o'zgarmadi (qayta yuklanmadi)
            self.assertEqual((r["t"], r["vol"], r["rate"]), (r["before"]["t"], r["before"]["vol"], r["before"]["rate"]), r)


if __name__ == "__main__":
    unittest.main()
