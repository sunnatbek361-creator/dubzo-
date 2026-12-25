"""Sahifadagi media havolalarini topish, tasniflash va tekshirish (v6.5).

Qoidalar:
- faqat OCHIQ havolalar: <video>/<source>/<img>/<a>/og:meta/data-* va HTML/JS ichidagi to'liq URL'lar;
- token/ticket/imzo/muddat parametrli, /wp-json/ (pleyer endpointi), /relay/, HLS/DASH (.m3u8/.mpd) havolalar «himoyalangan oqim»
  deb belgilanadi va YUKLANMAYDI (login/DRM/token aylanib o'tilmaydi); cookie/sessiya tokeni yig'ilmaydi;
- rasm hech qachon video o'rniga ishlatilmaydi; faqat cover bo'lishi mumkin;
- havola turi kengaytma + Content-Type + fayl boshidagi (magic bytes) imzo bo'yicha tekshiriladi; uchalasi mos bo'lmasa rad etiladi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urljoin, urlparse

VIDEO_EXT = (".mp4", ".webm", ".mov", ".m4v")
IMAGE_EXT = (".webp", ".jpg", ".jpeg", ".png", ".gif", ".avif")
PLAYLIST_EXT = (".m3u8", ".mpd")
GATED_QUERY = {"ticket", "token", "signature", "sig", "expires", "expire", "exp", "policy", "key-pair-id", "hmac", "auth",
               "x-amz-signature", "x-amz-credential", "x-goog-signature", "x-onshort-ticket", "video_key", "session"}
GATED_PATH = ("/wp-json/", "/relay/", "/onshort-player/", "/onshort-goodshort/")
URL_RE = re.compile(r"""https?://[^\s"'<>\\)]+?\.(?:mp4|webm|mov|m4v|m3u8|mpd|webp|jpe?g|png|gif|avif)(?:\?[^\s"'<>\\)]*)?""", re.I)
GATED_RE = re.compile(r"""https?://[^\s"'<>\\)]*(?:/wp-json/|/relay/)[^\s"'<>\\)]*""", re.I)
WPC_RE = re.compile(r"""https?://(?:www\.)?onshort\.net/wp-content/[^\s"'<>\\)]+""", re.I)
EP_RES = (re.compile(r"(?:^|[^a-z0-9])(?:episode|ep|qism|e)[-_ ]?0*(\d{1,3})(?!\d)", re.I),
          re.compile(r"[-_]0*(\d{1,3})\.(?:mp4|webm|mov|m4v)$", re.I))


def ext_of(url: str) -> str:
    path = urlparse(url).path.lower()
    i = path.rfind(".")
    return path[i:] if i != -1 and len(path) - i <= 6 else ""


def kind_by_ext(url: str) -> str:
    e = ext_of(url)
    return ("video" if e in VIDEO_EXT else "image" if e in IMAGE_EXT else "playlist" if e in PLAYLIST_EXT else "other")


def gated_reason(url: str) -> str:
    """Bo'sh = ochiq; aks holda nima uchun himoyalangan oqim ekani."""
    u = urlparse(url)
    if ext_of(url) in PLAYLIST_EXT:
        return "HLS/DASH oqimi (playlist) — to'g'ridan-to'g'ri fayl emas"
    if any(p in u.path.lower() for p in GATED_PATH):
        return "pleyer/relay endpointi (sessiyaga bog'langan oqim)"
    bad = sorted({k.lower() for k, _ in parse_qsl(u.query, keep_blank_values=True)} & GATED_QUERY)
    if bad:
        return "token/imzo/muddat parametrli havola (" + ",".join(bad) + ")"
    return ""


def episode_of(url: str) -> int | None:
    name = urlparse(url).path.rsplit("/", 1)[-1]
    for rx in EP_RES:
        m = rx.search(name)
        if m and 0 < int(m.group(1)) < 1000:
            return int(m.group(1))
    return None


@dataclass
class Link:
    url: str
    src: str = "html"                # html | dom | network | download
    ext: str = ""
    kind: str = "other"              # video | image | playlist | other
    episode: int | None = None
    official_download: bool = False  # <a download> — saytning o'zi bergan ochiq yuklash havolasi
    gated: str = ""                  # bo'sh emas = himoyalangan oqim (yuklanmaydi)
    # tekshiruv natijasi (probe)
    content_type: str = ""
    size: int = 0
    verified: bool = False
    reason: str = ""

    def as_dict(self) -> dict:
        return dict(self.__dict__)


def sniff(head: bytes) -> str:
    """Fayl boshidan haqiqiy turi: video | image | playlist | html | unknown."""
    h = head[:64]
    if h[4:8] in (b"ftyp", b"moov", b"mdat", b"free", b"wide"):
        brand = h[8:12]
        return "image" if brand in (b"avif", b"avis", b"heic", b"heix") else "video"
    if h[:4] == b"\x1a\x45\xdf\xa3":
        return "video"
    if h[:4] == b"RIFF" and h[8:12] == b"WEBP":
        return "image"
    if h[:3] == b"\xff\xd8\xff" or h[:8] == b"\x89PNG\r\n\x1a\n" or h[:4] == b"GIF8":
        return "image"
    if h[:7] == b"#EXTM3U":
        return "playlist"
    if h.lstrip()[:1] == b"<":
        return "html"
    return "unknown"


def judge(link: Link, ct: str, size: int, head: bytes) -> Link:
    """Content-Type, hajm va fayl imzosiga ko'ra havolani tasdiqlaydi yoki sababi bilan rad etadi."""
    link.content_type, link.size, link.verified = (ct or "").lower().split(";")[0].strip(), int(size or 0), False
    real = sniff(head)
    ct_kind = ("video" if link.content_type.startswith("video/") else "image" if link.content_type.startswith("image/")
               else "playlist" if "mpegurl" in link.content_type or "dash" in link.content_type else "")
    if link.size <= 0 and not head:
        link.reason = "fayl bo'sh (0 bayt)"
        return link
    if real in ("html", "playlist"):
        link.kind, link.reason = "other", f"fayl {real} (video/rasm emas)"
        return link
    if real == "unknown":
        # imzo tanilmadi: faqat Content-Type va kengaytma BIR XIL bo'lsa (masalan, kam uchraydigan kodek) qabul qilinmaydi
        link.kind, link.reason = "other", "fayl imzosi tanilmadi (haqiqiy video/rasm ekani tasdiqlanmadi)"
        return link
    if ct_kind and ct_kind != real and link.content_type not in ("application/octet-stream", "binary/octet-stream"):
        link.kind, link.reason = "other", f"Content-Type ({link.content_type}) fayl mazmuniga ({real}) mos emas"
        return link
    ek = kind_by_ext(link.url)
    if ek in ("video", "image") and ek != real:
        link.kind, link.reason = "other", f"kengaytma ({link.ext}) fayl mazmuniga ({real}) mos emas"
        return link
    link.kind, link.verified, link.reason = real, True, ""
    return link


class _Scan(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.items: list[Link] = []
        self._stack: list[tuple[str, int | None]] = []
        self.text = ""

    VOID = {"img", "source", "meta", "br", "link", "input", "hr", "area", "base", "col", "embed", "track", "wbr"}

    def _add(self, raw: str, src: str, ep: int | None, dl: bool = False):
        raw = (raw or "").strip()
        if not raw or raw.startswith(("data:", "blob:", "javascript:", "#")):
            return
        url = urljoin(self.base, raw.split(" ")[0] if " " in raw and "," not in raw else raw)
        if not url.startswith(("http://", "https://")):
            return
        k = kind_by_ext(url)
        if k == "other" and "/wp-content/" not in url:
            return
        self.items.append(Link(url=url, src=src, ext=ext_of(url), kind=k, episode=ep or episode_of(url),
                               official_download=dl, gated=gated_reason(url)))

    def handle_starttag(self, tag, attrs):
        a = {k: (v or "") for k, v in attrs}
        de = a.get("data-episode", "").strip()
        ep = int(de) if de.isdigit() and 0 < int(de) < 1000 else next((e for _, e in reversed(self._stack) if e), None)
        if tag not in self.VOID:
            self._stack.append((tag, ep if de.isdigit() else None))
        if tag == "meta" and (a.get("property") or a.get("name") or "").lower() in ("og:image", "og:video", "og:video:url", "twitter:image"):
            self._add(a.get("content", ""), "html", None)
        for k in ("src", "data-src", "data-video", "data-url", "data-source", "data-lazy-src", "poster", "data-poster"):
            if a.get(k):
                self._add(a[k], "html", ep)
        if a.get("srcset"):
            for part in a["srcset"].split(","):
                self._add(part.strip().split(" ")[0], "html", ep)
        if tag == "a" and a.get("href"):
            self._add(a["href"], "download" if "download" in a else "html", ep, dl=("download" in a))

    def handle_endtag(self, tag):
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i][0] == tag:
                del self._stack[i:]
                break

    def handle_data(self, d):
        if len(self.text) < 400_000:
            self.text += d + " "


def extract_links(html: bytes | str, base: str, extra_urls: list[str] | None = None) -> list[Link]:
    """Sahifa HTML'i (+ Playwright tarmoq URL'lari) ichidagi barcha media havolalar, takrorlarsiz."""
    s = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
    sc = _Scan(base)
    try:
        sc.feed(s)
    except Exception:  # noqa: BLE001
        pass
    found = list(sc.items)
    s2 = s.replace("\\/", "/")                                               # JSON: https:\/\/host\/a.mp4
    for m in list(URL_RE.finditer(s2)) + list(WPC_RE.finditer(s2)) + list(GATED_RE.finditer(s2)):        # script/JSON ichidagi to'liq URL'lar
        u = m.group(0).rstrip(".,;")
        found.append(Link(url=u, src="html", ext=ext_of(u), kind=kind_by_ext(u), episode=episode_of(u), gated=gated_reason(u)))
    for u in extra_urls or []:
        found.append(Link(url=u, src="network", ext=ext_of(u), kind=kind_by_ext(u), episode=episode_of(u), gated=gated_reason(u)))
    out: dict[str, Link] = {}
    for l in found:
        old = out.get(l.url)
        if old is None:
            out[l.url] = l
        else:
            old.official_download = old.official_download or l.official_download
            old.episode = old.episode or l.episode
    return list(out.values())


@dataclass
class Scan:
    page_url: str
    links: list[Link] = field(default_factory=list)
    rendered: bool = False
    render_note: str = ""

    def videos(self) -> list[Link]:
        return [l for l in self.links if l.kind == "video" and l.verified and not l.gated]

    def images(self) -> list[Link]:
        return [l for l in self.links if l.kind == "image" and l.verified]

    def blocked(self) -> list[Link]:
        return [l for l in self.links if l.gated]

    def summary(self) -> str:
        v, i, g = len(self.videos()), len(self.images()), len(self.blocked())
        rej = [l for l in self.links if not l.gated and not l.verified and l.reason]
        s = f"havolalar: {len(self.links)} (ochiq video {v}, rasm {i}, himoyalangan oqim {g}, rad etilgan {len(rej)})"
        if not self.rendered:
            s += "; JavaScript render qilinmadi" + (f" ({self.render_note})" if self.render_note else "")
        return s


async def scan_page(page_url: str, html: bytes | str, *, probe, render=None, max_probe: int = 40) -> Scan:
    """HTML (+ixtiyoriy Playwright render) → havolalar → har biri probe() bilan tekshiriladi.
    probe(url) -> (final_url, status, content_type, size, head_bytes). Himoyalangan oqimlar probe qilinMAYDI."""
    extra: list[str] = []
    sc = Scan(page_url)
    if render is not None:
        try:
            r_html, r_net = await render(page_url)
            html, extra, sc.rendered = (r_html or html), list(r_net or []), True
        except Exception as e:  # noqa: BLE001
            sc.render_note = f"{type(e).__name__}: {str(e)[:120]}"
    else:
        sc.render_note = "Playwright o'chiq/yo'q"
    sc.links = extract_links(html, page_url, extra)
    n = 0
    for l in sc.links:
        if l.gated or l.kind in ("playlist",):
            l.reason = l.gated or "HLS/DASH playlist"
            continue
        if n >= max_probe:
            l.reason = "tekshirish limiti"
            continue
        n += 1
        try:
            final, status, ct, size, head = await probe(l.url)
        except Exception as e:  # noqa: BLE001
            l.reason = f"tekshirib bo'lmadi: {str(e)[:120]}"
            continue
        if status in (401, 402, 403):
            l.gated, l.reason = f"kirish cheklangan (HTTP {status})", f"kirish cheklangan (HTTP {status})"
            continue
        if status not in (200, 206):
            l.reason = f"HTTP {status}"
            continue
        if final != l.url and gated_reason(final):
            l.gated = l.reason = "redirect himoyalangan manzilga: " + gated_reason(final)
            continue
        judge(l, ct, size, head)
    return sc


def pick_video(sc: Scan, episode: int, total_episodes: int) -> Link | None:
    """Qism uchun ochiq video: avval shu raqamli, keyin rasmiy yuklash havolasi; raqamsiz yagona video faqat 1 qismli sahifada."""
    vids = sc.videos()
    num = [l for l in vids if l.episode == episode]
    if num:
        return sorted(num, key=lambda l: not l.official_download)[0]
    unnumbered = [l for l in vids if l.episode is None]
    if len(unnumbered) == 1 and total_episodes <= 1:
        return unnumbered[0]
    return None
