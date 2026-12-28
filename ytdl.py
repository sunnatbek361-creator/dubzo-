"""v6.19: yt-dlp orqali YouTube videoni (faqat HUQUQ DARVOZASIDAN o'tgan holda) olish.

HUQUQ / SHARTLAR (aylanib o'tilmaydi):
* Yuklash faqat (a) video muallifi (admin) "own" bilan huquqini tasdiqlagan yoki (b) YouTube'da Creative Commons litsenziyasi belgilangan videoga ruxsat.
* Login/cookie, yosh cheklovi, geo-blok, maxfiy/yopiq video, jonli efir, DRM, bot-tekshiruv (CAPTCHA/"Sign in") — AYLANIB O'TILMAYDI: aniq sabab aytib to'xtaydi.
* cookie/proksi/PO-token/geo-bypass ishlatilmaydi. Sekinlashtirish/limit (HTTP 429) — kutiladi yoki to'xtaydi, kuchaytirilmaydi.
* Faqat dublyajga yetarli format: <=720p video + <=128k audio, hajm/davomiylik limiti oldindan tekshiriladi.
* Vaqtinchalik fayllar `<storage>/ytdl/<uuid>/` da; xatoda darhol, aks holda eskirgach tozalanadi.
yt-dlp o'rnatilmagan bo'lsa — aniq xabar (bot ishlashda davom etadi)."""
from __future__ import annotations

import asyncio
import re
import shutil
import threading
import time
import uuid
from pathlib import Path

import youtube

MAX_MB_DEFAULT = 400
MAX_ADMIN_MIN = 180
FORMAT = "bv*[height<=720][ext=mp4]+ba[ext=m4a][abr<=160]/bv*[height<=720]+ba[abr<=160]/b[height<=720][ext=mp4]/b[height<=720]"


class YtdlError(Exception):
    """Foydalanuvchiga ko'rsatiladigan aniq sabab."""
    def __init__(self, msg: str, code: str = "error"):
        super().__init__(msg)
        self.code = code


def available() -> bool:
    try:
        import yt_dlp  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def _opts(extra: dict | None = None) -> dict:
    o = {"quiet": True, "no_warnings": True, "noplaylist": True, "socket_timeout": 20, "retries": 3, "fragment_retries": 3,
         "extractor_retries": 2, "geo_bypass": False, "cachedir": False, "nocheckcertificate": False, "noprogress": True,
         "concurrent_fragment_downloads": 4, "ignoreconfig": True}
    o.update(extra or {})
    return o


def map_error(msg: str) -> YtdlError:
    """yt-dlp xabarini aniq o'zbekcha sababga aylantiradi (aylanib o'tish YO'Q)."""
    low = (msg or "").lower()
    rules = [
        (("private video", "video is private"), "Video yopiq (private) — yuklab bo'lmaydi.", "private"),
        (("sign in to confirm your age", "age-restricted", "age restricted", "confirm your age"), "Video yosh cheklovi ostida — login talab qilinadi, aylanib o'tilmaydi.", "age"),
        (("not a bot", "sign in to confirm", "captcha"), "YouTube bot-tekshiruvi/login so'radi — bu himoya aylanib o'tilmaydi. Video faylni o'zingiz yuboring.", "botcheck"),
        (("not available in your country", "geo", "blocked it in your country", "uploader has not made this video available"), "Video bu hududda mavjud emas (geo-blok) — aylanib o'tilmaydi.", "geo"),
        (("copyright", "blocked it on copyright", "removed by the uploader", "has been removed"), "Video mualliflik huquqi yoki egasi tomonidan cheklangan/o'chirilgan.", "copyright"),
        (("video unavailable", "this video is unavailable", "does not exist"), "Video mavjud emas yoki o'chirilgan.", "unavailable"),
        (("members-only", "members only", "join this channel"), "Video faqat a'zolar uchun — yuklab bo'lmaydi.", "members"),
        (("drm",), "Video DRM bilan himoyalangan — yuklab bo'lmaydi.", "drm"),
        (("429", "too many requests", "rate limit"), "YouTube so'rovlarni cheklayapti (429). Keyinroq urinib ko'ring (limit aylanib o'tilmaydi).", "ratelimit"),
        (("timed out", "timeout", "temporary failure", "connection reset", "network is unreachable", "name or service not known"), "Tarmoq xatosi/timeout — keyinroq qayta urinib ko'ring.", "network"),
        (("ffmpeg", "postprocessing"), "Video/audio birlashtirishda xato (ffmpeg).", "ffmpeg"),
    ]
    for keys, text, code in rules:
        if any(k in low for k in keys):
            return YtdlError(text, code)
    return YtdlError("YouTube'dan olishda xato: " + re.sub(r"\s+", " ", (msg or "noma'lum"))[:160], "error")


def check_rights(info: dict, *, is_admin: bool, attested: bool) -> str:
    """Qaytaradi: 'own' | 'cc'. Aks holda YtdlError(code='rights')."""
    lic = str(info.get("license") or "").lower()
    if "creative commons" in lic:
        return "cc"
    if is_admin and attested:
        return "own"
    raise YtdlError("Bu videoda ochiq (Creative Commons) litsenziya ko'rsatilmagan. Faqat o'zingizga tegishli video bo'lsa, admin `/ytdub <havola> own` bilan huquqni tasdiqlashi mumkin; aks holda video faylni o'zingiz yuboring.", "rights")


def check_limits(info: dict, *, is_admin: bool, max_minutes: int, max_mb: int = MAX_MB_DEFAULT) -> None:
    if info.get("_type") in ("playlist", "multi_video") or info.get("entries"):
        raise YtdlError("Pleylist qabul qilinmaydi — bitta video havolasini yuboring.", "playlist")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise YtdlError("Jonli efir/premyera yuklanmaydi.", "live")
    avail = info.get("availability")
    if avail in ("needs_auth", "subscriber_only", "premium_only", "private"):
        raise YtdlError("Video login/obuna/to'lov talab qiladi — aylanib o'tilmaydi.", "auth")
    if int(info.get("age_limit") or 0) >= 18:
        raise YtdlError("Video yosh cheklovi (18+) ostida — aylanib o'tilmaydi.", "age")
    dur = float(info.get("duration") or 0)
    lim = MAX_ADMIN_MIN if is_admin else max_minutes
    if dur <= 0:
        raise YtdlError("Video davomiyligi aniqlanmadi.", "duration")
    if lim and dur > lim * 60:
        raise YtdlError(f"Video juda uzun ({dur / 60:.0f} daqiqa; maksimum {lim}).", "too_long")
    size = 0
    for f in info.get("requested_formats") or [info]:
        size += int(f.get("filesize") or f.get("filesize_approx") or 0)
    if size and size > max_mb * 1048576:
        raise YtdlError(f"Fayl taxminan {size // 1048576} MB — chegarasi {max_mb} MB.", "too_big")


def extract_meta(url: str, *, ydl_factory=None) -> dict:
    """Faqat metadata (yuklamasdan). Sinxron (threadda chaqiring)."""
    if ydl_factory is None:
        if not available():
            raise YtdlError("Serverda yt-dlp o'rnatilmagan (requirements.txt). Video faylni o'zingiz yuboring.", "missing")
        import yt_dlp
        ydl_factory = yt_dlp.YoutubeDL
    try:
        with ydl_factory(_opts({"skip_download": True, "format": FORMAT})) as y:
            return y.extract_info(url, download=False) or {}
    except YtdlError:
        raise
    except Exception as e:  # noqa: BLE001
        raise map_error(str(e)) from e


def download(url: str, dest_dir: Path, *, progress=None, ydl_factory=None, max_mb: int = MAX_MB_DEFAULT) -> Path:
    """Tanlangan formatni yuklaydi (audio+video alohida bo'lsa ffmpeg birlashtiradi). Qaytaradi: mp4 yo'li. Sinxron."""
    if ydl_factory is None:
        if not available():
            raise YtdlError("Serverda yt-dlp o'rnatilmagan.", "missing")
        import yt_dlp
        ydl_factory = yt_dlp.YoutubeDL
    dest_dir.mkdir(parents=True, exist_ok=True)
    last = [0.0]

    def hook(d):
        if not progress or d.get("status") not in ("downloading", "finished"):
            return
        now = time.monotonic()
        if d["status"] == "downloading" and now - last[0] < 3.0:
            return                                         # progress 3 s dan tez-tez yuborilmaydi
        last[0] = now
        tot = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
        done = d.get("downloaded_bytes") or 0
        try:
            progress(int(100 * done / tot) if tot else -1, d.get("speed") or 0, d.get("eta"))
        except Exception:  # noqa: BLE001
            pass
    opts = _opts({"format": FORMAT, "outtmpl": str(dest_dir / "%(id)s.%(ext)s"), "merge_output_format": "mp4", "max_filesize": max_mb * 1048576,
                  "progress_hooks": [hook], "writethumbnail": False, "writesubtitles": False})
    try:
        with ydl_factory(opts) as y:
            info = y.extract_info(url, download=True) or {}
    except Exception as e:  # noqa: BLE001
        raise map_error(str(e)) from e
    cand = sorted(dest_dir.glob("*.mp4")) or sorted(p for p in dest_dir.iterdir() if p.suffix.lower() in (".mkv", ".webm", ".mov"))
    if not cand or cand[0].stat().st_size <= 0:
        raise YtdlError("Yuklash tugadi, lekin fayl topilmadi" + (" (hajm chegarasidan oshgan bo'lishi mumkin)" if info else ""), "nofile")
    return cand[0]


def cleanup_stale(root: str, max_age_h: float = 6.0) -> int:
    """Eskirgan vaqtinchalik papkalar (yiqilgan/to'xtatilgan yuklashlar) tozalanadi."""
    base = Path(root) / "ytdl"
    n = 0
    if not base.exists():
        return 0
    for d in base.iterdir():
        try:
            if d.is_dir() and time.time() - d.stat().st_mtime > max_age_h * 3600:
                shutil.rmtree(d, ignore_errors=True)
                n += 1
        except OSError:
            pass
    return n


async def fetch_and_queue(url: str, *, chat_id: int, user_id: int, lang: str, target: str, mode: str, queue, job_cls, storage_dir: str,
                          is_admin: bool, attested: bool = False, max_minutes: int = 10, progress=None, ydl_factory=None, probe=None) -> dict:
    """URL tekshiruvi -> metadata -> huquq/limit darvozasi -> yuklash -> video tekshiruvi -> navbat. Xatoda papka o'chiriladi."""
    vid = youtube.parse_video_id(url)
    if not vid:
        raise YtdlError("YouTube havolasi noto'g'ri yoki to'liq emas.", "bad_url")
    canon = f"https://www.youtube.com/watch?v={vid}"           # faqat bitta video (list=/index= parametrlari tashlanadi)
    info = await asyncio.to_thread(extract_meta, canon, ydl_factory=ydl_factory)
    check_limits(info, is_admin=is_admin, max_minutes=max_minutes)
    basis = check_rights(info, is_admin=is_admin, attested=attested)
    work = Path(storage_dir) / "ytdl" / uuid.uuid4().hex
    await asyncio.to_thread(cleanup_stale, storage_dir)
    try:
        if shutil.disk_usage(work.parent if work.parent.exists() else Path(storage_dir)).free < 800 * 1024 * 1024:
            raise YtdlError("Serverda joy kam — keyinroq urinib ko'ring.", "disk")
        path = await asyncio.to_thread(download, canon, work, progress=progress, ydl_factory=ydl_factory)
        if probe is None:
            import webvideo
            probe = webvideo.probe
        meta = await asyncio.to_thread(probe, str(path))
        if not meta.get("duration") or not meta.get("vcodec"):
            raise YtdlError("Yuklangan fayl video emas yoki buzilgan.", "badfile")
        title = str(info.get("title") or vid)[:80]
        await queue.put(job_cls(chat_id, user_id, lang, "", target, mode, title=title, local_path=str(path)))
        return {"path": str(path), "title": title, "duration": float(meta["duration"]), "basis": basis, "video_id": vid}
    except BaseException:
        shutil.rmtree(work, ignore_errors=True)
        raise
