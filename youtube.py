"""YouTube havolalarini QABUL QILISH (v6.18): id tekshiruvi + ommaviy oEmbed metadata + aniq sabab.

MUHIM (YouTube Foydalanish shartlari / mualliflik huquqi): bu modul videoni YUKLAB OLMAYDI, himoyani aylanib o'tmaydi (yt-dlp va shu kabilar yo'q).
Faqat havolani taniydi, ommaviy oEmbed (kalitsiz, rasmiy) orqali sarlavha/kanalni ko'rsatadi va foydalanuvchiga video faylni o'zi yuborishini tushuntiradi.
Oddiy video yuklash (fayl yuborish) bu modulga bog'liq EMAS va hech qachon to'sqinlik qilmaydi."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, quote, urlparse

_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtube-nocookie.com", "www.youtube-nocookie.com", "youtu.be", "www.youtu.be"}
OEMBED = "https://www.youtube.com/oembed?format=json&url="
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"']+", re.I)


@dataclass
class Meta:
    video_id: str
    url: str
    title: str = ""
    channel: str = ""
    thumbnail: str = ""
    status: str = "unchecked"      # ok | not_found | restricted | unreachable | unchecked
    reason: str = ""


def is_youtube_url(text: str) -> bool:
    for u in URL_IN_TEXT.findall(text or ""):
        try:
            h = (urlparse(u).hostname or "").lower()
        except ValueError:
            continue
        if h in _HOSTS:
            return True
    return False


def parse_video_id(url: str) -> str | None:
    """watch?v= / youtu.be/ / shorts / embed / live / v/ shakllaridan 11 belgili id; aks holda None."""
    try:
        pu = urlparse(url.strip().rstrip(").,;!?"))
    except ValueError:
        return None
    h = (pu.hostname or "").lower()
    if h not in _HOSTS:
        return None
    vid = None
    if h.endswith("youtu.be"):
        vid = pu.path.strip("/").split("/")[0]
    else:
        parts = [p for p in pu.path.split("/") if p]
        if parts and parts[0] == "watch":
            vid = (parse_qs(pu.query).get("v") or [""])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "embed", "live", "v"):
            vid = parts[1]
    return vid if vid and _ID.match(vid) else None


def first_video(text: str) -> tuple[str | None, str | None]:
    """Matndagi birinchi YouTube havola: (url, id|None). Havola bor, lekin id noto'g'ri bo'lsa (url, None)."""
    for u in URL_IN_TEXT.findall(text or ""):
        try:
            h = (urlparse(u).hostname or "").lower()
        except ValueError:
            continue
        if h in _HOSTS:
            return u, parse_video_id(u)
    return None, None


async def fetch_meta(video_id: str, *, fetcher=None) -> Meta:
    """Ommaviy oEmbed. Tarmoq/sayt xatosi — istisno emas, Meta.status bilan qaytadi (bot hech qachon yiqilmaydi)."""
    canon = f"https://www.youtube.com/watch?v={video_id}"
    m = Meta(video_id, canon)
    try:
        if fetcher is None:
            import netsafe
            fetcher = netsafe.fetch
        _u, body, _ct = await fetcher(OEMBED + quote(canon, safe=""), max_bytes=100_000, timeout=8.0)
        d = json.loads(body.decode("utf-8", "replace"))
        m.title, m.channel, m.thumbnail = str(d.get("title") or "")[:200], str(d.get("author_name") or "")[:100], str(d.get("thumbnail_url") or "")
        m.status = "ok"
    except Exception as e:  # noqa: BLE001
        msg = str(e)
        if "HTTP 404" in msg:
            m.status, m.reason = "not_found", "video topilmadi (o'chirilgan yoki havola noto'g'ri)"
        elif "HTTP 401" in msg or "HTTP 403" in msg or "cheklagan" in msg:
            m.status, m.reason = "restricted", "video yopiq/shaxsiy yoki tashqarida ko'rsatish cheklangan"
        else:
            m.status, m.reason = "unreachable", "YouTube metadata hozir olinmadi (tarmoq/vaqt)"
    return m


def reply_text(lang: str, meta: Meta | None, bad_id: bool = False) -> str:
    """Foydalanuvchiga: tanildi + (bo'lsa) sarlavha + NIMA UCHUN yuklanmaydi + nima qilish kerak."""
    from i18n import t
    if bad_id or meta is None:
        return t(lang, "yt_bad_id")
    head = t(lang, "yt_found")
    if meta.status == "ok":
        head += "\n" + t(lang, "yt_title", title=meta.title, channel=meta.channel or "—")
    elif meta.status in ("not_found", "restricted"):
        head += "\n" + t(lang, "yt_unavailable", why=meta.reason)
    return head + "\n\n" + t(lang, "yt_policy")
