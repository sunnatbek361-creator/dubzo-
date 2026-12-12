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

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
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

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        elif tag == "a" and self._a_href is not None:
            self.links.append((urljoin(self.base, self._a_href), " ".join("".join(self._a_text).split())))
            self._a_href = None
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


_EP_PATTERNS = [
    re.compile(r"(?:episode|ep\.?|серия|qism)[\s\-_/#:]*0*(\d{1,4})\b", re.I),
    re.compile(r"\b0*(\d{1,4})[\s\-_]*(?:qism|серия|episode)\b", re.I),
    re.compile(r"[/\-_]ep(?:isode)?[\-_]?0*(\d{1,4})(?:[/\-_.?#]|$)", re.I),
]


def episode_number(text: str, url: str = "") -> int | None:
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
