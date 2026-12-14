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
    d = ad_dir()
    fid = f"sp{int(time.time()) % 10_000_000}"
    while (d / f"{fid}.mp4").exists():          # bir soniyada ikki yuklash bir-birini ustidan yozmasin
        fid += "x"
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
            "strict": False, "skip_after": cfg.get_int("sponsor_skip_after", 5), "title": "Sponsor", "link": link, "duration": round(dur, 1)}
    slots.append(ads.validate_slot(slot))
    db.set_setting("ad_slots", json.dumps(slots[: ads.MAX_SLOTS], ensure_ascii=False))
    hashes[sha] = fid
    db.set_setting("sponsor_hashes", json.dumps(hashes))
    return {"id": fid, "file": fid, "duration": dur, "mb": dst.stat().st_size / 1048576}


def attach(fid: str, link: str = "") -> dict:
    """Mini App orqali yuklangan ads/<fid>.mp4 ni sponsor sifatida ro'yxatga oladi: takrorni rad etadi va 'pre' slotga biriktiradi.
    Qaytaradi: {'id','created'(slot yaratildimi)}. Takror bo'lsa ValueError (fayl chaqiruvchi tomonidan o'chiriladi)."""
    p = ad_dir() / f"{fid}.mp4"
    if not p.exists():
        raise ValueError("fayl topilmadi")
    sha = _sha1(str(p))
    hashes = _hashes()
    if sha in hashes and hashes[sha] != fid:
        raise ValueError(f"bu video allaqachon qo'shilgan ({hashes[sha]})")
    hashes = {k: v for k, v in hashes.items() if v != fid}          # shu id ning eski (almashtirilgan) videosi hash'i
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    created = False
    if not any(x.get("network") == "video" and x.get("file") == fid for x in slots):
        try:
            dur = webvideo.probe(str(p))["duration"]
        except Exception:
            dur = 0.0
        slots.append(ads.validate_slot({"id": fid, "position": "pre", "network": "video", "file": fid, "enabled": True,
                                        "required": True, "strict": False, "skip_after": cfg.get_int("sponsor_skip_after", 5), "title": "Sponsor", "link": link,
                                        "duration": round(dur, 1)}))
        db.set_setting("ad_slots", json.dumps(slots[: ads.MAX_SLOTS], ensure_ascii=False))
        created = True
    hashes[sha] = fid
    db.set_setting("sponsor_hashes", json.dumps(hashes))
    return {"id": fid, "created": created}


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
    """Sponsor slotini, faylini va hash yozuvini o'chiradi (slotsiz qolgan yetim fayl ham o'chadi). True = nimadir o'chirildi."""
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    gone = next((x for x in slots if x["id"] == sid), None)
    fid = (gone or {}).get("file") or sid
    keep = [x for x in slots if x["id"] != sid]
    orphan = ad_dir() / f"{fid}.mp4"
    if gone is None and not (ads._ID.match(fid) and orphan.exists()):
        return False
    if gone is not None:
        db.set_setting("ad_slots", json.dumps(keep, ensure_ascii=False))
    if not any(x.get("file") == fid for x in keep):
        orphan.unlink(missing_ok=True)
        hashes = {k: v for k, v in _hashes().items() if v not in (sid, fid)}
        db.set_setting("sponsor_hashes", json.dumps(hashes))
    return True


async def download_url(url: str, dest: str, max_mb: int = MAX_URL_MB, *, resolver=netsafe.resolve_host) -> None:
    """To'g'ridan-to'g'ri video havolasini yuklaydi (SSRF himoyasi, redirectlar qayta tekshiriladi)."""
    try:
        await netsafe.download(url, dest, max_mb=max_mb, resolver=resolver)
    except netsafe.UnsafeURL as e:
        raise ValueError(str(e))


def set_skip(seconds: int, fid: str = "") -> int:
    """Sponsor slotlarining 'o'tkazish' vaqtini o'zgartiradi (fid bo'sh bo'lsa — hamma video-sponsorlar). FAQAT ad_slots JSON'dagi
    skip_after maydoni o'zgaradi: asosiy video, uning URL'i va fayllari tegilmaydi. Qaytaradi: o'zgargan slotlar soni."""
    if not 0 <= int(seconds) <= 120:
        raise ValueError("0 dan 120 gacha soniya")
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    n = 0
    for x in slots:
        if x.get("network") == "video" and (not fid or x.get("id") == fid):
            x["skip_after"] = int(seconds)
            n += 1
    if n:
        db.set_setting("ad_slots", json.dumps([ads.validate_slot(x) for x in slots][: ads.MAX_SLOTS], ensure_ascii=False))
    return n
