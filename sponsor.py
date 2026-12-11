"""Sponsor (reklama) videoni bot orqali qo'shish: fayl yoki to'g'ridan-to'g'ri havola → brauzerga tayyor mp4 + tayyor slot."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from pathlib import Path

import ads
import config as cfg
import db
import webvideo

MAX_URL_MB = 300


def ad_dir() -> Path:
    return Path(cfg.get("storage_dir")) / "ads"


def register(src: str, link: str = "") -> dict:
    """src faylini ads/<id>.mp4 ga tayyorlab (moov boshida, brauzer kodeki, siqilgan), reklama slotini yaratadi/yangilaydi.
    Qaytaradi: {'id','file','duration','mb','created'}. Xatoda ValueError (o'zbekcha xabar)."""
    if not os.path.exists(src) or os.path.getsize(src) < 1024:
        raise ValueError("fayl bo'sh yoki yuklanmadi")
    try:
        info = webvideo.probe(src)
    except Exception:
        raise ValueError("bu video emas yoki buzilgan (ffprobe o'qiy olmadi)")
    if info["duration"] <= 0:
        raise ValueError("videoning davomiyligi aniqlanmadi")
    if link and not link.startswith(("https://", "http://")):
        raise ValueError("link http(s):// bilan boshlanishi kerak")
    fid = f"sp{int(time.time()) % 10_000_000}"
    d = ad_dir()
    d.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(d).free
    need = os.path.getsize(src) * 2 + 50 * 1024 * 1024
    if free < need:
        raise ValueError(f"diskda joy yetarli emas (bo'sh {free // 1048576} MB). /disk va /compress ni ko'ring")
    dst = d / f"{fid}.mp4"
    shutil.copyfile(src, dst)
    try:
        webvideo.ensure_web_ready(str(dst))
        if str(cfg.get("store_compress", "1")) == "1":
            try:
                webvideo.compress_for_storage(str(dst), max_height=720, crf=28, target_kbps=900)
            except Exception:
                pass
        dur = webvideo.probe(str(dst))["duration"]
    except Exception as e:
        dst.unlink(missing_ok=True)
        raise ValueError(f"videoni tayyorlab bo'lmadi: {str(e)[:120]}")
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    slot = {"id": fid, "position": "pre", "network": "video", "file": fid, "enabled": True, "required": True,
            "strict": False, "skip_after": 5, "title": "Sponsor", "link": link, "duration": round(dur, 1)}
    slots.append(ads.validate_slot(slot))
    db.set_setting("ad_slots", json.dumps(slots[: ads.MAX_SLOTS], ensure_ascii=False))
    return {"id": fid, "file": fid, "duration": dur, "mb": dst.stat().st_size / 1048576}


async def download_url(url: str, dest: str, max_mb: int = MAX_URL_MB) -> None:
    """To'g'ridan-to'g'ri video havolasini (mp4) oqim bilan yuklaydi; hajm cheklangan."""
    import aiohttp
    if not re.match(r"^https?://", url or ""):
        raise ValueError("havola http(s):// bilan boshlanishi kerak")
    total = 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=900, connect=30)) as s:
        async with s.get(url, allow_redirects=True) as r:
            if r.status != 200:
                raise ValueError(f"havola HTTP {r.status} qaytardi")
            ct = (r.headers.get("Content-Type") or "").lower()
            if ct.startswith("text/html"):
                raise ValueError("havola video emas (sahifa). To'g'ridan-to'g'ri .mp4 havola kerak")
            with open(dest, "wb") as f:
                async for chunk in r.content.iter_chunked(1 << 20):
                    total += len(chunk)
                    if total > max_mb * 1048576:
                        raise ValueError(f"fayl {max_mb} MB dan katta")
                    f.write(chunk)
