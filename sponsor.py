"""Sponsor (reklama) videoni bot orqali qo'shish: fayl yoki to'g'ridan-to'g'ri havola → brauzerga tayyor mp4 + tayyor slot."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from pathlib import Path

import ads
import config as cfg
import db
import netsafe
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
    sha = _sha1(src)
    hashes = _hashes()
    if sha in hashes:                       # bir xil videoni takror qo'shmaymiz
        raise ValueError(f"bu video allaqachon qo'shilgan ({hashes[sha]}). Almashtirish uchun avval /sponsordel {hashes[sha]}")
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
    hashes[sha] = fid
    db.set_setting("sponsor_hashes", json.dumps(hashes))
    return {"id": fid, "file": fid, "duration": dur, "mb": dst.stat().st_size / 1048576}


def _sha1(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _hashes() -> dict:
    try:
        return dict(json.loads(db.get_setting("sponsor_hashes") or "{}"))
    except Exception:
        return {}


def list_sponsors() -> list[dict]:
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    out = []
    for sl in slots:
        if sl.get("network") != "video":
            continue
        f = ad_dir() / f"{sl.get('file')}.mp4"
        out.append({"id": sl["id"], "file": sl.get("file"), "enabled": bool(sl.get("enabled", True)),
                    "position": sl.get("position"), "mb": f.stat().st_size / 1048576 if f.exists() else 0.0,
                    "exists": f.exists(), "link": sl.get("link", "")})
    return out


def delete(sid: str) -> bool:
    """Sponsor slotini, faylini va hash yozuvini o'chiradi."""
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    keep = [x for x in slots if x["id"] != sid]
    if len(keep) == len(slots):
        return False
    gone = next(x for x in slots if x["id"] == sid)
    db.set_setting("ad_slots", json.dumps(keep, ensure_ascii=False))
    if gone.get("file") and not any(x.get("file") == gone["file"] for x in keep):
        (ad_dir() / f"{gone['file']}.mp4").unlink(missing_ok=True)
    hashes = {k: v for k, v in _hashes().items() if v != sid}
    db.set_setting("sponsor_hashes", json.dumps(hashes))
    return True


async def download_url(url: str, dest: str, max_mb: int = MAX_URL_MB, *, resolver=netsafe.resolve_host) -> None:
    """To'g'ridan-to'g'ri video havolasini yuklaydi (SSRF himoyasi, redirectlar qayta tekshiriladi)."""
    try:
        await netsafe.download(url, dest, max_mb=max_mb, resolver=resolver)
    except netsafe.UnsafeURL as e:
        raise ValueError(str(e))
