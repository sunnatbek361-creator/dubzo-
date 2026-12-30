"""SSRF himoyasi: foydalanuvchi bergan URL faqat ommaviy internet manzillariga boradi.

localhost, private/loopback/link-local/multicast/reserved IP, bulut metadata (169.254.169.254) va ichki servislar bloklanadi.
Har bir redirect qayta tekshiriladi (redirect orqali ichki manzilga o'tish mumkin emas).
"""
from __future__ import annotations

import ipaddress
import re
import socket
from urllib.parse import urljoin, urlparse

MAX_REDIRECTS = 5
_BAD_HOSTS = {"localhost", "localhost.localdomain", "ip6-localhost", "metadata.google.internal"}
_BAD_SUFFIX = (".internal", ".local", ".localhost", ".lan", ".intranet", ".railway.internal")


class UnsafeURL(ValueError):
    """URL xavfsiz emas yoki noto'g'ri (xabar foydalanuvchiga ko'rsatiladi)."""


def _ip_ok(ip: str) -> bool:
    try:
        a = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return False
    if isinstance(a, ipaddress.IPv6Address) and a.ipv4_mapped:
        a = a.ipv4_mapped
    return a.is_global and not (a.is_multicast or a.is_reserved or a.is_loopback or a.is_link_local or a.is_private)


def resolve_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    return sorted({i[4][0] for i in infos})


def check_url(url: str, *, resolver=resolve_host) -> str:
    """URL ni tekshiradi va (bo'sh joylari kesilgan) tozalangan URL ni qaytaradi; xavfli bo'lsa UnsafeURL."""
    url = (url or "").strip()
    if len(url) > 2000:
        raise UnsafeURL("havola juda uzun")
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise UnsafeURL("havola http(s):// bilan boshlanishi kerak")
    if p.username or p.password:
        raise UnsafeURL("havolada login/parol bo'lishi mumkin emas")
    host = (p.hostname or "").lower().rstrip(".")
    if not host:
        raise UnsafeURL("havolada domen yo'q")
    if p.port not in (None, 80, 443, 8080, 8443):
        raise UnsafeURL("bu port ruxsat etilmagan")
    if host in _BAD_HOSTS or host.endswith(_BAD_SUFFIX):
        raise UnsafeURL("ichki manzilga so'rov yuborib bo'lmaydi")
    if re.fullmatch(r"(0x[0-9a-f]+|\d+)(\.(0x[0-9a-f]+|\d+)){0,3}", host) and not re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host):
        raise UnsafeURL("sonli/o'n oltilik IP yozuvi ruxsat etilmaydi")          # 2130706433, 0x7f000001 kabi yashirin 127.0.0.1
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        if not _ip_ok(str(literal)):
            raise UnsafeURL("ichki/maxsus IP manzilga so'rov yuborib bo'lmaydi")
        return url
    try:
        ips = resolver(host)
    except OSError:
        raise UnsafeURL("domen topilmadi (DNS xatosi)")
    if not ips:
        raise UnsafeURL("domen topilmadi")
    bad = [ip for ip in ips if not _ip_ok(ip)]
    if bad:
        raise UnsafeURL("domen ichki/maxsus IP manzilga olib boradi — rad etildi")
    return url


def next_redirect(current: str, location: str, hops: int, *, resolver=resolve_host) -> str:
    """Redirect manzilini mutlaq qilib, qayta tekshiradi."""
    if hops >= MAX_REDIRECTS:
        raise UnsafeURL("juda ko'p yo'naltirish (redirect)")
    return check_url(urljoin(current, location), resolver=resolver)


async def fetch(url: str, *, max_bytes: int = 2_000_000, timeout: float = 20.0, headers: dict | None = None,
                accept_prefix: tuple[str, ...] = ("text/", "application/json", "application/xhtml", "application/xml"),
                resolver=resolve_host) -> tuple[str, bytes, str]:
    """Xavfsiz GET (redirect qo'lda kuzatiladi). Qaytaradi: (oxirgi_url, tana, content_type)."""
    import aiohttp
    cur = check_url(url, resolver=resolver)
    hdr = {"User-Agent": "Mozilla/5.0 (compatible; DubzoBot/6.0)", "Accept-Language": "en,ru;q=0.8,uz;q=0.6", **(headers or {})}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as s:
        for hop in range(MAX_REDIRECTS + 1):
            async with s.get(cur, headers=hdr, allow_redirects=False) as r:
                if r.status in (301, 302, 303, 307, 308):
                    loc = r.headers.get("Location")
                    if not loc:
                        raise UnsafeURL("redirect manzili yo'q")
                    cur = next_redirect(cur, loc, hop, resolver=resolver)
                    continue
                if r.status in (401, 402, 403):
                    raise UnsafeURL(f"sayt kirishni cheklagan (HTTP {r.status}) — login/to'lov/himoya talab qilinadi; aylanib o'tilmaydi")
                if r.status == 429:
                    raise UnsafeURL("sayt so'rovlarni cheklagan (HTTP 429), keyinroq urinib ko'ring")
                if r.status != 200:
                    raise UnsafeURL(f"sayt HTTP {r.status} qaytardi")
                ct = (r.headers.get("Content-Type") or "").lower()
                if accept_prefix and not ct.startswith(accept_prefix):
                    unknown = "noma'lum"
                    raise UnsafeURL("kutilmagan fayl turi: " + (ct or unknown))
                buf = bytearray()
                async for chunk in r.content.iter_chunked(65536):
                    buf += chunk
                    if len(buf) > max_bytes:
                        raise UnsafeURL("sahifa juda katta")
                return cur, bytes(buf), ct
    raise UnsafeURL("juda ko'p yo'naltirish (redirect)")


async def download(url: str, dest: str, *, max_mb: int = 300, timeout: float = 900.0, video: bool = True,
                   resolver=resolve_host) -> int:
    """Faylni oqim bilan yuklaydi (SSRF himoyasi + hajm chegarasi). Qaytaradi: bayt. Xatoda UnsafeURL."""
    import aiohttp
    cur = check_url(url, resolver=resolver)
    total = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout, connect=30)) as s:
        for hop in range(MAX_REDIRECTS + 1):
            async with s.get(cur, allow_redirects=False, headers={"User-Agent": "Mozilla/5.0 (compatible; DubzoBot/6.0)"}) as r:
                if r.status in (301, 302, 303, 307, 308):
                    cur = next_redirect(cur, r.headers.get("Location", ""), hop, resolver=resolver)
                    continue
                if r.status in (401, 402, 403):
                    raise UnsafeURL(f"fayl himoyalangan (HTTP {r.status}): login/to'lov kerak — aylanib o'tilmaydi")
                if r.status != 200:
                    raise UnsafeURL(f"havola HTTP {r.status} qaytardi")
                ct = (r.headers.get("Content-Type") or "").lower()
                if video and (ct.startswith("text/") or "mpegurl" in ct or "json" in ct):
                    raise UnsafeURL("havola video fayl emas (sahifa/HLS). To'g'ridan-to'g'ri .mp4 havola kerak")
                if video and ct.startswith("image/"):
                    raise UnsafeURL("havola RASM (" + ct + "), video emas — video o'rnida ishlatilmaydi")
                if not video and not ct.startswith("image/"):
                    raise UnsafeURL("havola rasm emas")
                cl = r.headers.get("Content-Length")
                if cl and cl.isdigit() and int(cl) > max_mb * 1048576:
                    raise UnsafeURL(f"fayl {max_mb} MB dan katta")
                with open(dest, "wb") as f:
                    async for chunk in r.content.iter_chunked(1 << 20):
                        total += len(chunk)
                        if total > max_mb * 1048576:
                            raise UnsafeURL(f"fayl {max_mb} MB dan katta")
                        f.write(chunk)
                return total
    raise UnsafeURL("juda ko'p yo'naltirish (redirect)")


async def probe(url: str, *, timeout: float = 15.0, resolver=resolve_host) -> tuple[str, int, str, int, bytes]:
    """Havolani yuklab OLMASDAN tekshiradi: Range bilan faqat boshidagi 4 KB. SSRF himoyasi + redirect qo'lda.
    Qaytaradi: (oxirgi_url, status, content_type, to'liq_hajm, fayl_boshi). Cookie/sessiya saqlanmaydi."""
    import aiohttp
    cur = check_url(url, resolver=resolver)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), cookie_jar=aiohttp.DummyCookieJar()) as s:
        for hop in range(MAX_REDIRECTS + 1):
            async with s.get(cur, allow_redirects=False,
                             headers={"User-Agent": "Mozilla/5.0 (compatible; DubzoBot/6.5)", "Range": "bytes=0-4095"}) as r:
                if r.status in (301, 302, 303, 307, 308):
                    cur = next_redirect(cur, r.headers.get("Location", ""), hop, resolver=resolver)
                    continue
                ct = (r.headers.get("Content-Type") or "").lower()
                total = 0
                cr = r.headers.get("Content-Range", "")
                if "/" in cr and cr.rsplit("/", 1)[1].isdigit():
                    total = int(cr.rsplit("/", 1)[1])
                elif (r.headers.get("Content-Length") or "").isdigit():
                    total = int(r.headers["Content-Length"])
                head = b""
                if r.status in (200, 206):
                    head = await r.content.read(4096)
                return cur, r.status, ct, total, head
    raise UnsafeURL("juda ko'p yo'naltirish (redirect)")
