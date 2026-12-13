"""v6.5: media havolalarini aniqlash/tasniflash. Playwright, haqiqiy onshort.net va Telegram bu yerda BLOCKED (tarmoq/brauzer yo'q)."""
import asyncio
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sources import medialinks as ml  # noqa: E402
import sources  # noqa: E402

MP4 = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 60
WEBM = b"\x1a\x45\xdf\xa3" + b"\x00" * 60
WEBP = b"RIFF\x24\x00\x00\x00WEBPVP8 " + b"\x00" * 40
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 60
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 60
HTML = b"<!doctype html><html>"
U = "https://onshort.net/serial/"


def probe_of(table):
    calls = []

    async def probe(url):
        calls.append(url)
        ct, size, head = table.get(url, ("text/html", 20, HTML))
        return url, 200, ct, size, head
    probe.calls = calls
    return probe


def run(c):
    return asyncio.run(c)


class ClassifyTests(unittest.TestCase):
    def test_by_extension(self):
        self.assertEqual([ml.kind_by_ext(u) for u in ("https://x/a.mp4", "https://x/a.WEBM?x=1", "https://x/a.webp", "https://x/a.jpg",
                                                      "https://x/a.png", "https://x/a.m3u8", "https://x/a.zip")],
                         ["video", "video", "image", "image", "image", "playlist", "other"])

    def test_sniff_magic(self):
        self.assertEqual([ml.sniff(x) for x in (MP4, WEBM, WEBP, JPG, PNG, HTML, b"#EXTM3U\n", b"\x00" * 30)],
                         ["video", "video", "image", "image", "image", "html", "playlist", "unknown"])

    def test_gated_urls(self):
        for u in ("https://onshort.net/wp-json/onshort-player/v1/episode?x=1", "https://c.net/a.mp4?token=abc",
                  "https://c.net/a.mp4?expires=1&signature=z", "https://c.net/relay/hls/a.m3u8", "https://c.net/a.m3u8"):
            self.assertTrue(ml.gated_reason(u), u)
        for u in ("https://onshort.net/wp-content/uploads/2026/01/ep1.mp4", "https://onshort.net/wp-content/uploads/a.webp"):
            self.assertEqual(ml.gated_reason(u), "")

    def test_episode_from_filename(self):
        self.assertEqual([ml.episode_of(f"https://x/{n}") for n in ("Episode-12.mp4", "ep_07.mp4", "show-3.mp4", "e01.webm", "cover.webp")],
                         [12, 7, 3, 1, None])


class JudgeTests(unittest.TestCase):
    def mk(self, u):
        return ml.Link(url=u, ext=ml.ext_of(u), kind=ml.kind_by_ext(u))

    def test_real_mp4_verified(self):
        l = ml.judge(self.mk("https://onshort.net/wp-content/uploads/e1.mp4"), "video/mp4", 1000, MP4)
        self.assertTrue(l.verified)
        self.assertEqual(l.kind, "video")

    def test_webp_is_image_never_video(self):
        l = ml.judge(self.mk("https://onshort.net/wp-content/uploads/e1.webp"), "image/webp", 1000, WEBP)
        self.assertEqual((l.kind, l.verified), ("image", True))

    def test_mp4_extension_but_image_content_rejected(self):
        l = ml.judge(self.mk("https://onshort.net/wp-content/uploads/fake.mp4"), "image/webp", 1000, WEBP)
        self.assertFalse(l.verified)
        self.assertNotEqual(l.kind, "video")

    def test_mp4_served_as_html_rejected(self):
        l = ml.judge(self.mk("https://x/a.mp4"), "text/html", 500, HTML)
        self.assertFalse(l.verified)

    def test_empty_and_unknown_rejected(self):
        self.assertFalse(ml.judge(self.mk("https://x/a.mp4"), "video/mp4", 0, b"").verified)
        self.assertFalse(ml.judge(self.mk("https://x/a.mp4"), "video/mp4", 500, b"\x01" * 40).verified)

    def test_octet_stream_with_real_video_ok(self):
        self.assertTrue(ml.judge(self.mk("https://x/a.mp4"), "application/octet-stream", 500, MP4).verified)


PAGE = b"""<html><head><meta property="og:image" content="https://onshort.net/wp-content/uploads/cover.webp"></head><body>
<div data-episode-list>%s</div>
<div data-episode="3"><video><source src="/wp-content/uploads/ep3.mp4"></video></div>
<a download href="/wp-content/uploads/episode-1.mp4">Download</a>
<img src="/wp-content/uploads/episode-2.webp" srcset="/wp-content/uploads/episode-2-300.webp 300w">
<script>var cfg={"u":"https:\\/\\/onshort.net\\/wp-content\\/uploads\\/episode-4.mp4?token=abc","h":"https://c.net/x/master.m3u8",
"api":"https://onshort.net/wp-json/onshort-player/v1/episode"};</script>
</body></html>""" % b"".join(b'<button data-episode="%d">%d</button>' % (i, i) for i in range(1, 51))


class ScanTests(unittest.TestCase):
    def setUp(self):
        self.table = {
            "https://onshort.net/wp-content/uploads/episode-1.mp4": ("video/mp4", 9000, MP4),
            "https://onshort.net/wp-content/uploads/ep3.mp4": ("video/mp4", 9000, MP4),
            "https://onshort.net/wp-content/uploads/episode-2.webp": ("image/webp", 900, WEBP),
            "https://onshort.net/wp-content/uploads/episode-2-300.webp": ("image/webp", 90, WEBP),
            "https://onshort.net/wp-content/uploads/cover.webp": ("image/webp", 900, WEBP),
        }
        self.probe = probe_of(self.table)
        self.sc = run(ml.scan_page(U, PAGE, probe=self.probe))

    def test_wp_content_links_found_and_split_by_kind(self):
        vids = {l.url for l in self.sc.videos()}
        imgs = {l.url for l in self.sc.images()}
        self.assertEqual(vids, {"https://onshort.net/wp-content/uploads/episode-1.mp4", "https://onshort.net/wp-content/uploads/ep3.mp4"})
        self.assertIn("https://onshort.net/wp-content/uploads/episode-2.webp", imgs)
        self.assertIn("https://onshort.net/wp-content/uploads/cover.webp", imgs)
        self.assertFalse(vids & imgs)

    def test_gated_streams_are_listed_but_never_probed_or_used(self):
        blocked = {l.url for l in self.sc.blocked()}
        self.assertTrue(any("token=abc" in u for u in blocked))
        self.assertTrue(any(u.endswith("master.m3u8") for u in blocked))
        self.assertTrue(any("wp-json" in u for u in blocked))
        self.assertFalse([u for u in self.probe.calls if "token=" in u or "m3u8" in u or "wp-json" in u])
        self.assertNotIn("episode-4.mp4?token=abc", " ".join(l.url for l in self.sc.videos()))

    def test_official_download_link_flagged(self):
        l = next(l for l in self.sc.links if l.url.endswith("episode-1.mp4"))
        self.assertTrue(l.official_download)
        self.assertEqual(l.episode, 1)

    def test_episode_pick_by_number_data_episode_ancestor_and_no_guessing(self):
        self.assertTrue(ml.pick_video(self.sc, 1, 50).url.endswith("episode-1.mp4"))
        self.assertTrue(ml.pick_video(self.sc, 3, 50).url.endswith("ep3.mp4"))      # data-episode=3 ichidagi video
        self.assertIsNone(ml.pick_video(self.sc, 2, 50))                             # 2-qismda faqat rasm
        self.assertIsNone(ml.pick_video(self.sc, 4, 50))                             # tokenli — yo'q
        self.assertIsNone(ml.pick_video(self.sc, 10, 50))                            # topilmadi — taxmin qilinmaydi

    def test_without_playwright_scan_says_so(self):
        self.assertFalse(self.sc.rendered)
        self.assertIn("render qilinmadi", self.sc.summary())

    def test_render_hook_used_when_present(self):
        async def render(url):
            return PAGE + b"<video src='/wp-content/uploads/episode-9.mp4'></video>", ["https://onshort.net/wp-content/uploads/n.webp"]
        t = dict(self.table)
        t["https://onshort.net/wp-content/uploads/episode-9.mp4"] = ("video/mp4", 100, MP4)
        sc = run(ml.scan_page(U, PAGE, probe=probe_of(t), render=render))
        self.assertTrue(sc.rendered)
        self.assertTrue(any(l.url.endswith("episode-9.mp4") for l in sc.videos()))
        self.assertTrue(any(l.src == "network" for l in sc.links))

    def test_render_failure_falls_back_to_static_html(self):
        async def render(url):
            raise RuntimeError("brauzer yo'q")
        sc = run(ml.scan_page(U, PAGE, probe=probe_of(self.table), render=render))
        self.assertFalse(sc.rendered)
        self.assertIn("brauzer yo'q", sc.render_note)
        self.assertTrue(sc.videos())

    def test_403_marks_blocked_not_bypassed(self):
        async def probe(url):
            return url, 403, "text/html", 0, b""
        sc = run(ml.scan_page(U, PAGE, probe=probe))
        self.assertFalse(sc.videos())
        self.assertTrue(sc.blocked())


class AdapterTests(unittest.TestCase):
    def adapter(self, table):
        a = sources.find_adapter(U)
        a._cache.clear()
        a.probe = probe_of(table)

        async def norender(u):
            return None, []
        a.render = norender
        return a

    @staticmethod
    def fetch(page):
        async def f(url, **kw):
            return url, page, "text/html"
        return f

    def test_only_webp_is_image_found_not_video(self):
        page = b"<html><body><div data-episode='1'></div><img src='/wp-content/uploads/e1.webp'></body></html>"
        a = self.adapter({"https://onshort.net/wp-content/uploads/e1.webp": ("image/webp", 500, WEBP)})
        ep = sources.EpisodeRef(1, page_url=U)
        with self.assertRaises(sources.ImageOnly) as cm:
            run(a.find_video(ep, self.fetch(page)))
        self.assertTrue(cm.exception.image_url.endswith("e1.webp"))
        self.assertIsInstance(cm.exception, sources.NoOpenSource)      # video qaytmaydi

    def test_open_mp4_found(self):
        page = b"<html><body><video><source src='/wp-content/uploads/e1.mp4'></video></body></html>"
        a = self.adapter({"https://onshort.net/wp-content/uploads/e1.mp4": ("video/mp4", 500, MP4)})
        self.assertEqual(run(a.find_video(sources.EpisodeRef(1, page_url=U), self.fetch(page))),
                         "https://onshort.net/wp-content/uploads/e1.mp4")

    def test_mp4_url_that_is_really_html_gives_no_video(self):
        page = b"<html><body><video><source src='/wp-content/uploads/e1.mp4'></video></body></html>"
        a = self.adapter({})
        with self.assertRaises(sources.NoOpenSource):
            run(a.find_video(sources.EpisodeRef(1, page_url=U), self.fetch(page)))

    def test_one_scan_for_fifty_episodes(self):
        a = self.adapter({"https://onshort.net/wp-content/uploads/episode-1.mp4": ("video/mp4", 500, MP4)})
        for n in range(1, 51):
            try:
                run(a.find_video(sources.EpisodeRef(n, page_url=U), self.fetch(PAGE)))
            except sources.NoOpenSource:
                pass
        self.assertEqual(len([c for c in a.probe.calls if c.endswith("episode-1.mp4")]), 1)


FLOW = r'''
import os, sys, asyncio, tempfile, types
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
import db, importer, netsafe, sources, webvideo
from tests.test_v6_5_medialinks import *
sid = db.create_series("T", "T", "", 50)
a = sources.find_adapter(U); a._cache.clear()
table = {"https://onshort.net/wp-content/uploads/episode-1.mp4": ("video/mp4", 9000, MP4),
         "https://onshort.net/wp-content/uploads/episode-2.mp4": ("video/mp4", 9000, MP4),
         "https://onshort.net/wp-content/uploads/episode-3.webp": ("image/webp", 900, WEBP),
         "https://onshort.net/wp-content/uploads/episode-5.mp4": ("video/mp4", 9000, MP4)}
a.probe = probe_of(table)
async def norender(u): return None, []
a.render = norender
page = (b"<html><head><title>T</title></head><body>" + b"".join(b'<button data-episode="%d">E</button>' % i for i in range(1, 51)) +
        b"<video src='/wp-content/uploads/episode-1.mp4'></video><video src='/wp-content/uploads/episode-2.mp4'></video>"
        b"<video src='/wp-content/uploads/episode-5.mp4'></video><img src='/wp-content/uploads/episode-3.webp'></body></html>")
async def fetch(url, **kw): return url, page, "text/html"
netsafe.fetch = fetch
dl = []; print = print
async def fake_download(url, dest, **kw):
    dl.append(url)
    if url.endswith("episode-5.mp4"):
        open(dest, "wb").write(WEBP)                       # server MP4 deb beradi, lekin haqiqatda rasm yuboradi
    elif url.endswith(".webp"):
        open(dest, "wb").write(WEBP)
    else:
        open(dest, "wb").write(MP4 + url.encode())
netsafe.download = fake_download
webvideo.probe = lambda p: {"duration": 10.0, "vcodec": "h264", "pix_fmt": "yuv420p", "acodec": "aac"}
class Q:
    def __init__(self): self.jobs = []
    async def put(self, job):
        self.jobs.append(job)
        p = os.path.join(d, f"new{job.ep}.mp4"); open(p, "wb").write(b"dubbed")
        db.upsert_episode(job.series_id, job.ep, "uz", p, 0, "", 5.0)
q = Q()
class Bot:
    async def send_message(self, *a, **k): pass
importer.DUB_WAIT_S = 3
info = asyncio.run(a.load(U, fetch))
assert [e.number for e in info.episodes] == list(range(1, 51)), len(info.episodes)          # 1..50, takrorsiz
jc = lambda *x, **k: types.SimpleNamespace(chat_id=x[0], user_id=x[1], lang=x[2], file_id=x[3], target=x[4], mode=x[5], series_id=x[6], ep=x[7], **k)
res = asyncio.run(importer.run_import(Bot(), 1, 1, info, a, sid, list(range(1, 51)), queue=q, job_cls=jc))
ssid = db.source_series_get(info.source_id)["id"]
rows = {i["episode_number"]: i for i in db.source_items(ssid)}
assert len(rows) == 50
st = {n: r["status"] for n, r in rows.items()}
assert st[1] == "done" and st[2] == "done", (rows[1]["error"], rows[1]["video_url"], rows[2]["error"], dl)
assert st[3] == "image_found" and "rasm" in rows[3]["error"].lower(), (st[3], rows[3]["error"])
assert st[5] == "failed" and "video emas" in rows[5]["error"], rows[5]["error"]       # rasm MP4 nomi bilan kelsa ham video EMAS
assert all(st[n] == "waiting_source" for n in range(4, 51) if n != 5), {n: st[n] for n in (4, 6, 50)}
assert res["done"] == 2 and res["image_found"] == 1 and res["failed"] == 1 and res["waiting_source"] == 46, res
assert sorted(j.ep for j in q.jobs) == [1, 2]                      # faqat haqiqiy videolar dublyajga
assert not any(r["video_url"].endswith(".webp") for r in rows.values())               # rasm hech qachon video_url bo'lmagan
eps = sorted(e["ep"] for e in db.episodes_of(sid)); assert eps == [1, 2], eps
# qayta import: takroriy qism yaratilmaydi, mavjudlar qayta yuklanmaydi
plan = importer.make_plan(list(range(1, 51)), importer.usable_episodes(sid), "auto")
assert plan.skipped_existing == [1, 2] and 1 not in plan.numbers and 2 not in plan.numbers, plan
before = len(dl)
asyncio.run(importer.run_import(Bot(), 1, 1, info, a, sid, plan.numbers, queue=q, job_cls=jc))
assert not any(u.endswith(("episode-1.mp4", "episode-2.mp4")) for u in dl[before:]), dl[before:]
assert sorted(e["ep"] for e in db.episodes_of(sid)) == [1, 2]
assert len(db.source_items(ssid)) == 50
t = importer.status_text()
assert "uploaded (tayyor): 2 ta (1–2)" in t and "image_found" in t and "waiting_source" in t, t
# bo'sh fayl video emas
p = os.path.join(d, "empty.mp4"); open(p, "wb").close()
from pathlib import Path
for body in (b"", WEBP, HTML):
    open(p, "wb").write(body)
    try: importer._check_file_is_video(Path(p)); raise SystemExit("qabul qilindi: %r" % body[:8])
    except ValueError: pass
open(p, "wb").write(MP4); importer._check_file_is_video(Path(p))
print("OK")
'''


class FlowTests(unittest.TestCase):
    def test_fifty_episode_flow_order_duplicates_and_honest_statuses(self):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", FLOW], capture_output=True, text=True, env=env, timeout=100, cwd=ROOT)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-2500:])
        self.assertIn("OK", r.stdout)


class PlaywrightRenderTests(unittest.TestCase):
    """HAQIQIY Chromium (Playwright) + lokal HTTP server. Haqiqiy onshort.net bu yerda BLOCKED (tarmoq yo'q)."""

    def test_missing_playwright_is_clear_error(self):
        from sources import render
        if render.available():
            self.skipTest("Playwright o'rnatilgan")
        with self.assertRaises(sources.SourceError) as cm:
            run(render.render_page("https://onshort.net/x/"))
        self.assertIn("Playwright", str(cm.exception))

    def test_real_browser_executes_js_blocks_player_endpoint_collects_media(self):
        from sources import render
        if not render.available():
            self.skipTest("Playwright yo'q")
        import http.server
        import threading
        import netsafe
        hits = []

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path == "/serial/":
                    body = (b"<html><body><div id=x></div><script>"
                            b"var v=document.createElement('video');v.src='/wp-content/uploads/js-ep1.mp4';document.body.appendChild(v);"
                            b"var i=new Image();i.src='/wp-content/uploads/pic.webp';document.body.appendChild(i);"
                            b"fetch('/wp-json/onshort-player/v1/episode?ticket=zzz').catch(function(){});"
                            b"</script></body></html>")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html")
                else:
                    body = WEBP if self.path.endswith(".webp") else MP4 + b"\x00" * 200
                    self.send_response(200)
                    self.send_header("Content-Type", "image/webp" if self.path.endswith(".webp") else "video/mp4")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        orig = netsafe.check_url
        netsafe.check_url = lambda u, **k: u            # faqat test: lokal serverga ruxsat (SSRF himoyasi odatda bloklaydi)
        try:
            html, net = run(render.render_page(f"http://127.0.0.1:{port}/serial/", wait_s=15))
        finally:
            netsafe.check_url = orig
            srv.shutdown()
        self.assertIn("js-ep1.mp4", html)                                        # JavaScript bajarildi (statik HTML'da yo'q edi)
        self.assertTrue(any(u.endswith("pic.webp") for u in net), net)           # rasm so'rovi tarmoqdan olindi
        self.assertFalse([h for h in hits if "wp-json" in h], hits)              # pleyer/ticket endpointi CHAQIRILMADI
        links = ml.extract_links(html, f"http://127.0.0.1:{port}/serial/", net)
        self.assertTrue(any(l.url.endswith("js-ep1.mp4") and l.kind == "video" for l in links))
        self.assertTrue(any(l.url.endswith("pic.webp") and l.kind == "image" for l in links))


if __name__ == "__main__":
    unittest.main()
