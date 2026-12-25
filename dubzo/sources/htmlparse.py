"""Kichik, bog'liqliksiz HTML ajratgich (stdlib): meta, JSON-LD, <video>/<source>, havolalar."""
from __future__ import annotations

import json
import re
from html.parser import HTMLParser
from urllib.parse import urljoin

VIDEO_EXT = (".mp4", ".webm", ".mov", ".m4v")


class Page(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.meta: dict[str, str] = {}
        self.title = ""
        self._in_title = False
        self.links: list[tuple[str, str]] = []      # (href, text)
        self._a_href: str | None = None
        self._a_text: list[str] = []
        self.videos: list[str] = []
        self.jsonld: list = []
        self._ld = False
        self._ld_buf: list[str] = []
        self.data_episodes: set[int] = set()
        self.blobs: list = []                         # <script type="application/json"> (Next/Nuxt ma'lumotlari) — JS bajarilmasdan
        self._bl = False
        self._bl_buf: list[str] = []
        self._skip = 0                                # script/style ichidagi matn ko'rinadigan matn emas
        self.text_parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        de = a.get("data-episode", "").strip()
        if de.isdigit() and 0 < int(de) < 5000:             # <button data-episode="N"> kabi qism tugmalari (havolasiz)
            self.data_episodes.add(int(de))
        for k in ("data-src", "data-video", "data-url", "data-source"):   # ochiq fayl bo'lsagina (.mp4/.webm/.mov/.m4v)
            if a.get(k, "").split("?")[0].lower().endswith(VIDEO_EXT):
                self._add_video(a[k], a.get("type", ""))
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if key and a.get("content") and key not in self.meta:
                self.meta[key] = a["content"].strip()
        elif tag == "title":
            self._in_title = True
        elif tag == "a" and a.get("href"):
            self._a_href, self._a_text = a["href"], []
        elif tag in ("video", "source") and a.get("src"):
            self._add_video(a["src"], a.get("type", ""))
        elif tag == "script" and "ld+json" in a.get("type", "").lower():
            self._ld, self._ld_buf = True, []
        elif tag == "script" and "json" in a.get("type", "").lower():
            self._bl, self._bl_buf = True, []
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._a_href is not None:
            self.links.append((urljoin(self.base, self._a_href), " ".join("".join(self._a_text).split())))
            self._a_href = None
        elif tag == "script" and self._bl:
            self._bl = False
            try:
                self.blobs.append(json.loads("".join(self._bl_buf)))
            except Exception:
                pass
        elif tag == "script" and self._ld:
            self._ld = False
            try:
                self.jsonld.append(json.loads("".join(self._ld_buf)))
            except Exception:
                pass

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._a_href is not None:
            self._a_text.append(data)
        if self._ld:
            self._ld_buf.append(data)
        if self._bl:
            self._bl_buf.append(data)
        if not self._skip and data.strip():
            self.text_parts.append(data.strip())

    def _add_video(self, src: str, typ: str = ""):
        u = urljoin(self.base, src)
        path = u.split("?", 1)[0].lower()
        if path.endswith(VIDEO_EXT) or typ.lower().startswith("video/mp4") or typ.lower().startswith("video/webm"):
            if u not in self.videos:
                self.videos.append(u)


def parse(html: bytes | str, base: str) -> Page:
    if isinstance(html, bytes):
        html = html.decode("utf-8", errors="replace")
    p = Page(base)
    p.feed(html)
    for key in ("og:video", "og:video:url", "og:video:secure_url", "twitter:player:stream"):
        if p.meta.get(key):
            p._add_video(p.meta[key], "video/mp4" if p.meta[key].lower().split("?")[0].endswith(VIDEO_EXT) else "")
    # JSON-LD VideoObject.contentUrl
    def walk(o):
        if isinstance(o, dict):
            if o.get("contentUrl"):
                p._add_video(str(o["contentUrl"]))
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(p.jsonld)
    return p


_BARE_NUM = re.compile(r"^\s*0*(\d{1,4})\s*$")
_E_PREFIX = re.compile(r"\bE0*(\d{1,3})\b")
_EP_PATTERNS = [
    re.compile(r"(?:episode|ep\.?|серия|qism)[\s\-_/#:]*0*(\d{1,4})\b", re.I),
    re.compile(r"\b0*(\d{1,4})[\s\-_]*(?:qism|серия|episode)\b", re.I),
    re.compile(r"[/\-_]ep(?:isode)?[\-_]?0*(\d{1,4})(?:[/\-_.?#]|$)", re.I),
]


def episode_number(text: str, url: str = "") -> int | None:
    """Qism raqami: "Episode 1", "EP 1", "1-qism", "Серия 1", "E01", yalang'och "1" (faqat havola MATNI), URL dagi /episode-1/."""
    m = _BARE_NUM.match(text or "")
    if m and 0 < int(m.group(1)) < 5000:
        return int(m.group(1))
    m = _E_PREFIX.search(text or "")
    if m and 0 < int(m.group(1)) < 1000:
        return int(m.group(1))
    for src in (text or "", url or ""):
        for rx in _EP_PATTERNS:
            m = rx.search(src)
            if m:
                n = int(m.group(1))
                if 0 < n < 5000:
                    return n
    return None


def jsonld_series(p: Page) -> dict:
    """JSON-LD dan TVSeries/Movie/CreativeWork nomi, tavsifi, janri, posteri."""
    out: dict = {}

    def walk(o):
        if isinstance(o, dict):
            t = o.get("@type")
            ts = t if isinstance(t, list) else [t]
            if any(x in ("TVSeries", "Movie", "CreativeWorkSeries", "VideoObject", "TVSeason") for x in ts):
                for k in ("name", "description"):
                    if o.get(k) and k not in out:
                        out[k] = str(o[k])
                g = o.get("genre")
                if g and "genre" not in out:
                    out["genre"] = g if isinstance(g, list) else [g]
                img = o.get("image")
                if isinstance(img, list) and img:
                    img = img[0]
                if isinstance(img, dict):
                    img = img.get("url")
                if img and "image" not in out:
                    out["image"] = str(img)
            for v in o.values():
                walk(v)
        elif isinstance(o, list):
            for v in o:
                walk(v)
    walk(p.jsonld)
    return out


_NUM_KEYS = ("episodeNumber", "episode_number", "episode", "ep", "number", "num", "index", "no")
_URL_KEYS = ("url", "link", "href", "path", "permalink")
_VID_KEYS = ("videoUrl", "video_url", "video", "src", "contentUrl", "file")


def json_episodes(p: Page) -> list[tuple[int, str, str]]:
    """JSON-LD ("episode": [...]) va <script type=application/json> ichidagi qismlar: [(raqam, sahifa_url, video_url)].
    Sahifa JavaScript BAJARILMAYDI: faqat HTML ichiga yozilgan tayyor ma'lumot o'qiladi."""
    out: dict[int, tuple[str, str]] = {}

    def num(o):
        for k in _NUM_KEYS:
            v = o.get(k)
            if isinstance(v, bool):
                continue
            if isinstance(v, int) or (isinstance(v, str) and v.strip().isdigit()):
                n = int(v)
                if 0 < n < 5000:
                    return n
        return None

    def walk(o, depth=0):
        if depth > 8:
            return
        if isinstance(o, dict):
            n = num(o)
            page = next((urljoin(p.base, str(o[k])) for k in _URL_KEYS if isinstance(o.get(k), str) and o[k]), "")
            vid = next((urljoin(p.base, str(o[k])) for k in _VID_KEYS if isinstance(o.get(k), str)
                        and str(o[k]).split("?")[0].lower().endswith(VIDEO_EXT)), "")
            if n and (page or vid) and n not in out:
                out[n] = (page if not page.split("?")[0].lower().endswith(VIDEO_EXT) else "", vid)
            for v in o.values():
                walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth + 1)
    walk(p.jsonld)
    walk(p.blobs)
    return [(n, a, b) for n, (a, b) in sorted(out.items())]


_RANGE = re.compile(r"(?:episodes?|eps?\.?|qism(?:lar)?|серии|серия)\D{0,12}?(\d{1,4})\s*[-–—]\s*(\d{1,4})", re.I)
_RANGE2 = re.compile(r"\b(\d{1,4})\s*[-–—]\s*(\d{1,4})\s*(?:episodes?|eps?\b|qism|серий|серии)", re.I)


def declared_range(p: Page) -> tuple[int, int] | None:
    """Matndagi "Episodes 1–50" / "1-50 qism" kabi e'lon qilingan diapazon (havolasiz qismlar uchun). Eng kattasi olinadi."""
    txt = " ".join(p.text_parts)[:20000]
    best = None
    for rx in (_RANGE, _RANGE2):
        for m in rx.finditer(txt):
            a, b = int(m.group(1)), int(m.group(2))
            if 1 <= a <= b <= 500 and (best is None or b - a > best[1] - best[0]):
                best = (a, b)
    return best
