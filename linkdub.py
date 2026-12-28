"""v6.18: RUXSAT ETILGAN manbadagi to'g'ridan-to'g'ri video havolasini (.mp4/.webm/.mov/.m4v) yuklab, dublyaj navbatiga qo'yadi.

YouTube/TikTok/Instagram va boshqa himoyalangan platformalar BU YERDA QABUL QILINMAYDI (ularning shartlari/mualliflik huquqi) — faqat ochiq fayl havolasi.
SSRF himoyasi va hajm cheklovi netsafe.download da; fayl video imzosi va ffprobe bilan tekshiriladi; xatoda yarim fayl o'chiriladi.
Natija fayli Telegramga yuborishdan oldin xuddi oddiy yuklangan video kabi finalcheck darvozasidan o'tadi."""
from __future__ import annotations

import asyncio
import shutil
import uuid
from pathlib import Path
from urllib.parse import urlparse

VIDEO_EXT = (".mp4", ".webm", ".mov", ".m4v")
PROTECTED = ("youtube.com", "youtu.be", "youtube-nocookie.com", "tiktok.com", "instagram.com", "netflix.com", "reelshort", "karatv")
MAX_MB = 400


class LinkDubError(Exception):
    """Xabar foydalanuvchiga ko'rsatiladi."""


def classify(url: str) -> str:
    """'direct' | 'protected' | 'other'."""
    try:
        pu = urlparse(url.strip())
    except ValueError:
        return "other"
    host = (pu.hostname or "").lower()
    if pu.scheme not in ("http", "https") or not host:
        return "other"
    if any(host == p or host.endswith("." + p) or p in host for p in PROTECTED):
        return "protected"
    return "direct" if pu.path.lower().endswith(VIDEO_EXT) else "other"


async def fetch_and_queue(url: str, *, chat_id: int, user_id: int, lang: str, target: str, mode: str, queue, job_cls, storage_dir: str,
                          max_minutes: int = 0, download=None, probe=None, check_video=None) -> dict:
    """Yuklaydi -> tekshiradi -> navbatga qo'yadi. Qaytaradi {"path", "duration", "title"}; xatoda LinkDubError (fayl o'chiriladi)."""
    kind = classify(url)
    if kind == "protected":
        raise LinkDubError("Bu platforma (YouTube/TikTok/Instagram va h.k.) himoyalangan — undan yuklamayman. Ruxsat etilgan manbadagi to'g'ridan-to'g'ri .mp4 havola yoki video fayl yuboring.")
    if kind != "direct":
        raise LinkDubError("Bu to'g'ridan-to'g'ri video fayl havolasi emas (.mp4/.webm/.mov/.m4v bilan tugashi kerak).")
    import netsafe
    download = download or netsafe.download
    if probe is None:
        import webvideo
        probe = webvideo.probe
    if check_video is None:
        import importer
        check_video = importer._check_file_is_video
    work = Path(storage_dir) / "linkdub"
    work.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(work).free < 600 * 1024 * 1024:
        raise LinkDubError("Serverda joy kam — keyinroq urinib ko'ring.")
    dest = work / f"{uuid.uuid4().hex}.mp4"
    try:
        try:
            await download(url, str(dest), max_mb=MAX_MB)
        except netsafe.UnsafeURL as e:
            raise LinkDubError(f"Havoladan yuklab bo'lmadi: {e}") from e
        try:
            check_video(dest)
            info = await asyncio.to_thread(probe, str(dest))
        except ValueError as e:
            raise LinkDubError(str(e)) from e
        dur = float(info.get("duration") or 0)
        if dur <= 0 or not info.get("vcodec"):
            raise LinkDubError("Yuklangan fayl video emas yoki buzilgan (davomiylik/video oqimi yo'q).")
        if max_minutes and dur > max_minutes * 60:
            raise LinkDubError(f"Video juda uzun (maksimum {max_minutes} daqiqa).")
        title = (urlparse(url).path.rsplit("/", 1)[-1].rsplit(".", 1)[0] or "Video")[:80]
        await queue.put(job_cls(chat_id, user_id, lang, "", target, mode, title=title, local_path=str(dest)))
        return {"path": str(dest), "duration": dur, "title": title}
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
