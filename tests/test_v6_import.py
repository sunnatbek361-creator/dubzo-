"""v6.0: netsafe (SSRF), manba adapterlari (HTML fixture — HAQIQIY sayt EMAS), reja (qaysi qismdan davom etish), importer."""
import asyncio
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ.setdefault("DB_PATH", ":memory:")

import importer  # noqa: E402
import netsafe  # noqa: E402
import sources  # noqa: E402


def _res(ip):
    return lambda host: [ip]


class NetSafeTests(unittest.TestCase):
    def test_blocked(self):
        bad = ["http://localhost/a.mp4", "http://127.0.0.1/x", "http://169.254.169.254/latest/meta-data",
               "http://[::1]/x", "http://10.0.0.5/x", "ftp://example.com/x", "http://user:pw@example.com/x",
               "http://example.com:22/x", "http://svc.railway.internal/x", "file:///etc/passwd", ""]
        for u in bad:
            with self.assertRaises(netsafe.UnsafeURL, msg=u):
                netsafe.check_url(u, resolver=_res("93.184.216.34"))

    def test_private_dns_blocked(self):
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.check_url("http://good.example/a.mp4", resolver=_res("192.168.1.9"))
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.check_url("http://good.example/a.mp4", resolver=lambda h: ["93.184.216.34", "10.0.0.1"])

    def test_allowed_and_redirect_rechecked(self):
        self.assertEqual(netsafe.check_url("https://good.example/a.mp4", resolver=_res("93.184.216.34")),
                         "https://good.example/a.mp4")
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.next_redirect("https://good.example/a", "http://127.0.0.1/admin", 0, resolver=_res("93.184.216.34"))
        with self.assertRaises(netsafe.UnsafeURL):
            netsafe.next_redirect("https://good.example/a", "/b", 99, resolver=_res("93.184.216.34"))


PAGE = b"""<html><head><title>I Rule the Wasteland | ONShort</title>
<meta property="og:title" content="I Rule the Wasteland - ONShort">
<meta property="og:description" content="A survival story.">
<meta property="og:image" content="https://onshort.net/p.jpg"></head><body>
<a href="https://onshort.net/i-rule-the-wasteland/episode-1/">Episode 1</a>
<a href="https://onshort.net/i-rule-the-wasteland/episode-2/">Episode 2</a>
<a href="https://onshort.net/i-rule-the-wasteland/episode-14/">Episode 14</a>
<a href="https://other.example/episode-9/">Episode 9</a>
<a href="https://onshort.net/about/">About</a></body></html>"""


MP4_HEAD = b"\x00\x00\x00\x18ftypmp42" + b"\x00" * 40


def ok_probe(table):
    """table: url -> (content_type, size, head). Tarmoqsiz probe."""
    async def probe(url):
        ct, size, head = table.get(url, ("text/html", 10, b"<html>"))
        return url, 200, ct, size, head
    return probe


async def _norender(url):
    return None, []


def _fetch_map(pages):
    async def fetch(url, **kw):
        if url not in pages:
            raise sources.SourceError("404")
        final, body = pages[url]
        return final, body, "text/html"
    return fetch


class AdapterTests(unittest.TestCase):
    def test_onshort_parses_fixture(self):
        a = sources.find_adapter("https://onshort.net/i-rule-the-wasteland/")
        self.assertEqual(a.name, "onshort")
        u = "https://onshort.net/i-rule-the-wasteland/"
        info = asyncio.run(a.load(u, _fetch_map({u: (u, PAGE)})))
        self.assertEqual(info.title, "I Rule the Wasteland")
        self.assertEqual([e.number for e in info.episodes], [1, 2, 14])      # tashqi domen va "About" qism emas
        self.assertEqual(info.source_id, "onshort:i-rule-the-wasteland")
        self.assertEqual(info.poster_url, "https://onshort.net/p.jpg")
        self.assertTrue(any("ochiq video manbasini bermaydi" in n for n in info.notes) is False)  # page_url bor — note yo'q

    def test_onshort_no_open_video(self):
        a = sources.find_adapter("https://onshort.net/x/")
        a._cache.clear()
        ep = sources.EpisodeRef(number=1, page_url="https://onshort.net/x/episode-1/")
        page = b"<html><body><iframe src='https://player.example/embed'></iframe></body></html>"
        with self.assertRaises(sources.NoOpenSource) as cm:                   # iframe/DRM pleyer — video olinmaydi
            asyncio.run(a.find_video(ep, _fetch_map({ep.page_url: (ep.page_url, page)})))
        self.assertIn("Video manbasi kutilmoqda", str(cm.exception))

    def test_onshort_open_video_found(self):
        a = sources.find_adapter("https://onshort.net/x/")
        a._cache.clear()
        a.render = _norender
        a.probe = ok_probe({"https://onshort.net/media/e1.mp4": ("video/mp4", 5000, MP4_HEAD)})
        ep = sources.EpisodeRef(number=1, page_url="https://onshort.net/x/episode-1/")
        page = b"<html><body><video><source src='/media/e1.mp4'></video></body></html>"
        got = asyncio.run(a.find_video(ep, _fetch_map({ep.page_url: (ep.page_url, page)})))
        self.assertEqual(got, "https://onshort.net/media/e1.mp4")

    def test_onshort_redirect_to_other_domain_rejected(self):
        a = sources.find_adapter("https://onshort.net/x/")
        u = "https://onshort.net/x/"
        with self.assertRaises(sources.SourceError):
            asyncio.run(a.load(u, _fetch_map({u: ("https://evil.example/x/", PAGE)})))

    def test_onshort_homepage_rejected(self):
        a = sources.find_adapter("https://onshort.net/")
        with self.assertRaises(sources.SourceError):
            asyncio.run(a.load("https://onshort.net/", _fetch_map({})))

    def test_direct_and_unsupported(self):
        u = "https://cdn.example/path/My-Show_01.mp4"
        a = sources.find_adapter(u)
        self.assertEqual(a.name, "direct")
        info = asyncio.run(a.load(u, _fetch_map({})))
        self.assertEqual([e.number for e in info.episodes], [1])
        self.assertEqual(info.episodes[0].video_url, u)
        self.assertIsNone(sources.find_adapter("https://example.com/watch?v=1"))   # sahifa havolasi ≠ mp4

    def test_direct_only_sets_number(self):
        u = "https://cdn.example/a.mp4"
        info = asyncio.run(sources.find_adapter(u).load(u, _fetch_map({})))
        importer.adjust(info, "only", "14")
        self.assertEqual(info.episodes[0].number, 14)


class ParsingFormTests(unittest.TestCase):
    def test_episode_number_forms(self):
        from sources.htmlparse import episode_number as en
        for text, want in [("Episode 1", 1), ("EP 2", 2), ("1-qism", 1), ("3", 3), ("07", 7), ("E05", 5), ("Серия 4", 4), ("Ep.12", 12)]:
            self.assertEqual(en(text, ""), want, text)
        self.assertEqual(en("Watch", "https://onshort.net/x/episode-9/"), 9)
        for text in ("About", "2025 Movies are here", "Season", ""):
            self.assertIsNone(en(text, ""), text)

    def _load(self, html):
        a = sources.find_adapter("https://onshort.net/x/")
        u = "https://onshort.net/x/"
        return asyncio.run(a.load(u, _fetch_map({u: (u, html)})))

    def test_plain_numbers_links(self):
        html = b"<title>Show</title><a href='/x/1/'>1</a><a href='/x/2/'>2</a><a href='/x/10/'>10</a><a href='/x/about/'>About</a>"
        self.assertEqual([e.number for e in self._load(html).episodes], [1, 2, 10])

    def test_range_without_links_marks_waiting(self):
        html = b"<title>Show</title><h2>All Episodes (1\xe2\x80\x935 episodes)</h2><a href='/x/ep-2/'>Episode 2</a>"
        info = self._load(html)
        self.assertEqual([e.number for e in info.episodes], [1, 2, 3, 4, 5])
        self.assertEqual(info.episodes[1].page_url, "https://onshort.net/x/ep-2/")
        self.assertEqual(info.episodes[0].page_url, "")                   # havolasiz — video manbasi kutiladi
        self.assertTrue(any("kutilmoqda" in n for n in info.notes))

    def test_json_embedded_list(self):
        html = (b"<title>Show</title><script id='__NEXT_DATA__' type='application/json'>"
                b'{"props":{"eps":[{"episode":1,"url":"/x/e1/"},{"episode":2,"url":"/x/e2/","video":"/m/2.mp4"},'
                b'{"episode":3,"url":"https://evil.example/e3"}]}}</script>')
        info = self._load(html)
        by = {e.number: e for e in info.episodes}
        self.assertEqual(sorted(by), [1, 2, 3])
        self.assertEqual(by[2].video_url, "https://onshort.net/m/2.mp4")
        self.assertEqual(by[3].page_url, "")                              # tashqi domen qabul qilinmaydi

    def test_nothing_found_explains_js(self):
        info = self._load(b"<title>Show</title><div id='app'></div>")
        self.assertEqual(info.episodes, [])
        self.assertTrue(any("JavaScript" in n for n in info.notes))


class PlanTests(unittest.TestCase):
    def test_resume_after_manual_14(self):
        usable = set(range(1, 15))                     # 1–13 qo'lda, 14 oxirgisi
        p = importer.make_plan(list(range(1, 21)), usable, "auto")
        self.assertEqual(p.numbers, [15, 16, 17, 18, 19, 20])
        self.assertEqual(p.skipped_existing, list(range(1, 15)))

    def test_14_not_existing_starts_from_14(self):
        p = importer.make_plan(list(range(1, 21)), set(range(1, 14)), "auto")
        self.assertEqual(p.numbers[0], 14)

    def test_gap_filled(self):
        p = importer.make_plan(list(range(1, 8)), {1, 2, 4, 5, 6, 7}, "auto")
        self.assertEqual(p.numbers, [3])

    def test_from_only_redo(self):
        src = list(range(1, 11))
        self.assertEqual(importer.make_plan(src, {1, 2, 3}, "from", "2").numbers, [4, 5, 6, 7, 8, 9, 10])
        self.assertEqual(importer.make_plan(src, {1, 2, 3}, "only", "2,5-6").numbers, [5, 6])
        self.assertEqual(importer.make_plan(src, {1, 2, 3}, "only", "2,5-6").skipped_existing, [2])
        r = importer.make_plan(src, {1, 2, 3}, "redo", "2,99")
        self.assertEqual((r.numbers, r.missing_in_source), ([2], [99]))

    def test_parse_numbers(self):
        self.assertEqual(importer.parse_numbers("3, 5-7 10"), [3, 5, 6, 7, 10])
        for bad in ("a", "5-3", "1-9999"):
            with self.assertRaises(ValueError):
                importer.parse_numbers(bad)
        with self.assertRaises(ValueError):
            importer.make_plan([1], set(), "wat")


class ImporterDbTests(unittest.TestCase):
    def _run(self, code):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=90)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("OK", r.stdout)

    def test_import_flow_isolation_cache_no_duplicates(self):
        self._run(r'''
import os, sys, asyncio, tempfile, types
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
import db, importer, netsafe, sources, webvideo
sid = db.create_series("T", "T", "", 6)
# 1–2 allaqachon mavjud (qo'lda yuklangan), fayllari bor
for n in (1, 2):
    p = os.path.join(d, f"old{n}.mp4"); open(p, "wb").write(b"x"); db.upsert_episode(sid, n, "uz", p, 0, "", 5.0)
assert importer.usable_episodes(sid) == {1, 2}

info = sources.SourceInfo(adapter="onshort", url="https://onshort.net/t/", source_id="onshort:t", title="T", episodes=[
    sources.EpisodeRef(n, page_url=f"https://onshort.net/t/e{n}/", video_url=(f"https://cdn.example/{n}.mp4" if n != 4 else ""))
    for n in range(1, 7)])
class A(sources.Adapter):
    name = "onshort"
    async def find_video(self, ep, fetch): return ep.video_url      # 4-qismda ochiq video yo'q
adapter = A()
downloads = []
async def fake_download(url, dest, **kw):
    downloads.append(url)
    if url.endswith("5.mp4"): raise netsafe.UnsafeURL("xavfli")     # 5-qism yiqiladi, qolganlari davom etadi
    # 3 va 6 bir xil baytli video (sha1 cache tekshiruvi)
    open(dest, "wb").write(b"\x00\x00\x00\x18ftypmp42" + (b"same" if url.endswith(("3.mp4", "6.mp4")) else b"y" + url.encode()))
netsafe.download = fake_download
webvideo.probe = lambda p: {"duration": 10.0, "vcodec": "h264", "pix_fmt": "yuv420p", "acodec": "aac"}

class Q:
    def __init__(self): self.jobs = []
    async def put(self, job):
        self.jobs.append(job)
        p = os.path.join(d, f"new{job.ep}.mp4"); open(p, "wb").write(b"dubbed")
        db.upsert_episode(job.series_id, job.ep, "uz", p, 0, "", 5.0)      # ishchi (worker) o'rnini bosadi
q = Q()
class Bot:
    async def send_message(self, *a, **k): pass
importer.DUB_WAIT_S = 3
plan = importer.make_plan([e.number for e in info.episodes], importer.usable_episodes(sid), "auto")
assert plan.numbers == [3, 4, 5, 6] and plan.skipped_existing == [1, 2], plan
res = asyncio.run(importer.run_import(Bot(), 1, 1, info, adapter, sid, plan.numbers, queue=q, job_cls=lambda *a, **k: types.SimpleNamespace(
    chat_id=a[0], user_id=a[1], lang=a[2], file_id=a[3], target=a[4], mode=a[5], series_id=a[6], ep=a[7], **k)))
assert res == {"done": 1, "cached": 1, "failed": 1, "waiting_source": 1, "image_found": 0}, res
assert [j.ep for j in q.jobs] == [3], [j.ep for j in q.jobs]            # faqat 3 dublyajga ketdi; 6 — bir xil video (cache)
assert not any(u.endswith(("1.mp4", "2.mp4")) for u in downloads), downloads   # mavjud qismlar qayta yuklanmadi
rows = {i["episode_number"]: i["status"] for i in db.source_items(db.source_series_get("onshort:t")["id"])}
assert rows == {3: "done", 4: "waiting_source", 5: "failed", 6: "done"}, rows
eps = [e["ep"] for e in db.episodes_of(sid)]; assert eps == sorted(set(eps)) == [1, 2, 3], eps      # takror yo'q
# qayta ishga tushirish: faqat qolgan (failed) qismni qayta urinish; 1,2,3 tegilmaydi
before = len(downloads)
res2 = asyncio.run(importer.run_import(Bot(), 1, 1, info, adapter, sid, [5], queue=q, job_cls=lambda *a, **k: types.SimpleNamespace(
    chat_id=a[0], user_id=a[1], lang=a[2], file_id=a[3], target=a[4], mode=a[5], series_id=a[6], ep=a[7], **k)))
assert res2["failed"] == 1 and len(downloads) == before + 1
assert db.source_items(db.source_series_get("onshort:t")["id"])
print("OK")
''')

    def test_item_table_no_duplicate_and_unfinished(self):
        self._run(r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db
ssid = db.source_series_link("onshort:z", "onshort", "https://onshort.net/z/", 7)
assert db.source_series_link("onshort:z", "onshort", "https://onshort.net/z/", 7) == ssid
db.source_item_set(ssid, 3, status="pending", page_url="p"); db.source_item_set(ssid, 3, status="dubbing")
db.source_item_set(ssid, 4, status="done")
assert len(db.source_items(ssid)) == 2
assert [r["episode_number"] for r in db.source_unfinished()] == [3]
try:
    db.source_item_set(ssid, 3, evil="1"); raise SystemExit("ustun oq ro'yxati ishlamadi")
except (ValueError, KeyError):
    pass
print("OK")
''')

    def test_ensure_series_matches_existing_and_creates_new(self):
        self._run(r'''
import os, sys, asyncio, tempfile, types
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
import db, importer, netsafe, sources, textutil
async def tr(text, target): return "UZ:" + text
textutil.translate = tr
async def dl(url, dest, **kw): open(dest, "wb").write(b"\x89PNG\r\n\x1a\n" + b"0" * 40)
netsafe.download = dl
info = sources.SourceInfo(adapter="onshort", url="u", source_id="onshort:q", title="Wasteland", description="Desc",
                          poster_url="https://onshort.net/p.jpg", genres=["Action"], episodes=[sources.EpisodeRef(1)])
sid, new, w = asyncio.run(importer.ensure_series(info))
assert new and db.get_series(sid)["title_uz"] == "UZ:Wasteland" and db.get_series(sid)["title_ru"] == "Wasteland"
assert db.get_series(sid)["desc_uz"] == "UZ:Desc" and os.path.exists(db.get_series(sid)["poster"])
db.source_series_link("onshort:q", "onshort", "u", sid)
sid2, new2, _ = asyncio.run(importer.ensure_series(info))
assert sid2 == sid and not new2                                   # takror serial yaratilmaydi
info2 = sources.SourceInfo(adapter="onshort", url="u2", source_id="onshort:other", title="Wasteland", episodes=[])
assert asyncio.run(importer.ensure_series(info2))[0] == sid       # nom bo'yicha mavjud serial topiladi
print("OK")
''')


GATED_PAGE = (b"<title>Show | ONShort</title><div class='episode-strip'>"
              + b"".join(b"<button class='episode-button' data-episode='%d' aria-label='Episode %d'><span>%d</span></button>" % (n, n, n)
                         for n in range(1, 51))
              + b"<section data-transport='rest-get' data-player-ticket='1.abc' data-player-endpoint='https://onshort.net/wp-json/onshort-player/v1/episode'>"
                b"<video data-video playsinline preload='metadata'></video></section>")


class OnShortRealStructureTests(unittest.TestCase):
    """Haqiqiy sahifa tuzilishi (qism tugmalari data-episode, tokenli pleyer) — o'zim yozgan minimal fixture."""
    U = "https://onshort.net/show/"

    def _load(self):
        a = sources.find_adapter(self.U)
        a._cache.clear()
        return a, asyncio.run(a.load(self.U, _fetch_map({self.U: (self.U, GATED_PAGE)})))

    def test_50_buttons_detected_in_order(self):
        _, info = self._load()
        self.assertEqual([e.number for e in info.episodes], list(range(1, 51)))

    def test_gated_player_gives_specific_reason_and_no_download(self):
        a, info = self._load()
        with self.assertRaises(sources.NoOpenSource) as cm:
            asyncio.run(a.find_video(info.episodes[0], _fetch_map({self.U: (self.U, GATED_PAGE)})))
        self.assertIn("ticket", str(cm.exception))
        self.assertIn("olmaydi", str(cm.exception))

    def test_open_data_src_mp4_is_used(self):
        page = GATED_PAGE.replace(b"<video data-video", b"<video data-src='/files/episode-1.mp4' data-video")
        a = sources.find_adapter(self.U)
        a._cache.clear()
        a.render = _norender
        a.probe = ok_probe({"https://onshort.net/files/episode-1.mp4": ("video/mp4", 5000, MP4_HEAD)})
        info = asyncio.run(a.load(self.U, _fetch_map({self.U: (self.U, page)})))
        got = asyncio.run(a.find_video(info.episodes[0], _fetch_map({self.U: (self.U, page)})))
        self.assertEqual(got, "https://onshort.net/files/episode-1.mp4")
        with self.assertRaises(sources.NoOpenSource):                    # 2-qism uchun shu fayl ishlatilmaydi (raqami boshqa)
            asyncio.run(a.find_video(info.episodes[1], _fetch_map({self.U: (self.U, page)})))


class StatusGroupingTests(unittest.TestCase):
    def test_ranges_and_grouped_errors(self):
        self.assertEqual(importer._ranges([1, 2, 3, 5, 7, 8]), "1–3, 5, 7–8")
        code = r'''
import os, sys
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
import db, importer
ssid = db.source_series_link("onshort:z", "onshort", "https://onshort.net/z/", 3)
for n in range(1, 51):
    db.source_item_set(ssid, n, status="waiting_source", error="Video manbasi kutilmoqda: ticket")
db.source_item_set(ssid, 7, status="failed", error="HTTP 404")
db.source_item_set(ssid, 8, status="done", error="")
t = importer.status_text()
assert "aniqlangan qismlar: 50" in t and "uploaded (tayyor): 1 ta (8)" in t and "failed (xato): 1 ta (7)" in t, t
assert t.count("ticket") == 1 and "HTTP 404" in t, t           # bir xil sabab 50 marta takrorlanmaydi
print("OK")
'''
        import subprocess
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr[-800:])


if __name__ == "__main__":
    unittest.main()
