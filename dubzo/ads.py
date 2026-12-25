"""Reklama joylari (boshida / o'rtasida / oxirida / pauza / banner) va server tomondan tekshiriladigan kirish.

Halol cheklov: brauzer ichidagi (client) reklamani 100% bloklab bo'lmaydigan qilib bo'lmaydi. Mana nima qilinadi:
- `video` tarmog'i: sponsor videosi O'ZINGIZNING domeningizdan, neytral manzildan (/s/...) beriladi — reklama bloklovchi
  ro'yxatlari uchun uchinchi tomon domeni yo'q. `required` bo'lsa, asosiy video manzili reklama ko'rilganini server
  tasdiqlamaguncha BERILMAYDI (fail-closed): JS ni bloklash yordam bermaydi.
- `adsgram`/`html`/`image` (uchinchi tomon kodlari): faqat mijoz tomonda; `required` bo'lsa SDK bloklanganda video
  ijro etilmaydi (yoki `fallback` sponsor video ko'rsatiladi).
- O'rta (mid) va oxirgi (post) reklamalar mijoz tomonida — server ularni majburlay olmaydi (progressiv MP4).
  Haqiqiy majburlash uchun HLS + server tomonda reklama kiritish (SSAI) kerak: bu alohida katta ish.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time

BANNER_POSITIONS = ("banner", "list", "detail")      # banner: bosh sahifa tepasi, list: katalog orasida, detail: serial sahifasi
POSITIONS = ("pre", "mid", "post", "pause") + BANNER_POSITIONS
NETWORKS = ("adsgram", "video", "html", "image")
MAX_SLOTS = 20
_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def _num(v, default=0.0, lo=0.0, hi=86400.0) -> float:
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


def validate_slot(d: dict) -> dict:
    """Bitta slotni tekshirib, normallashtiradi. Xato bo'lsa ValueError (xabar o'zbekcha)."""
    if not isinstance(d, dict):
        raise ValueError("slot obyekt bo'lishi kerak")
    sid = str(d.get("id") or "")
    if not _ID.match(sid):
        raise ValueError(f"id noto'g'ri: {sid!r} (lotin harf, raqam, _ - ; 1-32 belgi)")
    pos, net = str(d.get("position") or ""), str(d.get("network") or "")
    if pos not in POSITIONS:
        raise ValueError(f"{sid}: position {'/'.join(POSITIONS)} dan biri bo'lishi kerak")
    if net not in NETWORKS:
        raise ValueError(f"{sid}: network {'/'.join(NETWORKS)} dan biri bo'lishi kerak")
    s = {"id": sid, "position": pos, "network": net, "enabled": bool(d.get("enabled", True)),
         "required": bool(d.get("required", False)), "strict": bool(d.get("strict", False)), "skip_after": _num(d.get("skip_after"), 0, 0, 120),
         "title": str(d.get("title") or "")[:60], "fallback": str(d.get("fallback") or "")}
    if net == "adsgram":
        bid = str(d.get("block_id") or "").strip()
        if not bid:
            raise ValueError(f"{sid}: adsgram uchun block_id kerak")
        s["block_id"] = bid
    elif net == "video":
        f = str(d.get("file") or "")
        if not _ID.match(f):
            raise ValueError(f"{sid}: video uchun yuklangan reklama fayli (file) kerak")
        s["file"] = f
        link = str(d.get("link") or "")
        if link and not link.startswith(("https://", "http://", "https://t.me/")):
            raise ValueError(f"{sid}: link http(s) bo'lishi kerak")
        s["link"] = link
        s["duration"] = _num(d.get("duration"), 0, 0, 600)
    elif net == "html":
        html = str(d.get("html") or "")
        if not html.strip() or len(html) > 20000:
            raise ValueError(f"{sid}: html bo'sh yoki 20000 belgidan uzun")
        s["html"] = html
    else:  # image
        src, link = str(d.get("src") or ""), str(d.get("link") or "")
        if not src.startswith("https://"):
            raise ValueError(f"{sid}: image src https:// bilan boshlanishi kerak")
        if link and not link.startswith(("https://", "http://")):
            raise ValueError(f"{sid}: link http(s) bo'lishi kerak")
        s["src"], s["link"] = src, link
    if pos == "mid":
        at = d.get("at_sec") or []
        if not isinstance(at, list):
            raise ValueError(f"{sid}: at_sec ro'yxat bo'lishi kerak, masalan [120, 300]")
        s["at_sec"] = sorted({int(_num(x, 0, 1, 86400)) for x in at})[:10]
        s["every_sec"] = int(_num(d.get("every_sec"), 0, 0, 86400))
        if not s["at_sec"] and s["every_sec"] < 30:
            raise ValueError(f"{sid}: mid uchun at_sec yoki every_sec (>=30) kerak")
    if pos == "pause":
        s["after_sec"] = int(_num(d.get("after_sec"), 5, 1, 600))
    return s


def parse_slots(raw: str | list | None) -> tuple[list[dict], list[str]]:
    """(to'g'ri slotlar, xatolar). Noto'g'ri slotlar tashlab yuboriladi (butun tizim buzilmaydi)."""
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            return [], ["JSON noto'g'ri"]
    else:
        data = raw or []
    if not isinstance(data, list):
        return [], ["slotlar ro'yxat bo'lishi kerak: [ {...}, {...} ]"]
    slots, errors, seen = [], [], set()
    for d in data[:MAX_SLOTS]:
        try:
            s = validate_slot(d)
        except ValueError as e:
            errors.append(str(e))
            continue
        if s["id"] in seen:
            errors.append(f"{s['id']}: id takrorlangan")
            continue
        seen.add(s["id"])
        slots.append(s)
    if len(data) > MAX_SLOTS:
        errors.append(f"faqat birinchi {MAX_SLOTS} ta slot olindi")
    return slots, errors


def mid_marks(slot: dict, duration: float) -> list[int]:
    """O'rta reklama vaqtlari (soniya). Oxirgi 20 soniyada yoki boshidan 30 soniya ichida reklama qo'yilmaydi."""
    marks = set(slot.get("at_sec") or [])
    ev = slot.get("every_sec") or 0
    if ev >= 30 and duration > 0:
        marks |= set(range(ev, int(duration), ev))
    lo, hi = 30, (duration - 20) if duration else 10 ** 9
    return sorted(m for m in marks if lo <= m <= hi)


def plan_for(slots: list[dict], duration: float, premium: bool, is_admin: bool = False) -> dict:
    """Foydalanuvchi uchun reja. Premium va admin uchun reklama yo'q."""
    if premium or is_admin:
        return {"slots": [], "banner": []}
    out, banner = [], []
    by_id = {s["id"]: s for s in slots}
    for s in slots:
        if not s["enabled"]:
            continue
        item = dict(s)
        if s["position"] == "mid":
            item["marks"] = mid_marks(s, duration)
            if not item["marks"]:
                continue
        if s["fallback"] and s["fallback"] in by_id and by_id[s["fallback"]]["enabled"]:
            item["fallback_slot"] = by_id[s["fallback"]]
        (banner if s["position"] in BANNER_POSITIONS else out).append(item)
    return {"slots": out, "banner": banner}


def gated_pre(slots: list[dict]) -> dict | None:
    """Server majburlaydigan reklama: `required` bo'lgan, `video` tarmog'idagi birinchi pre-roll."""
    for s in slots:
        if s["enabled"] and s["position"] == "pre" and s["network"] == "video" and s["required"]:
            return s
    return None


# ---------- imzolangan tokenlar (holatsiz) ----------
def _sig(secret: bytes, payload: str) -> str:
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_ad_token(secret: bytes, uid: int, eid: int, slot_id: str, now: float | None = None) -> str:
    p = f"adt.{uid}.{eid}.{slot_id}.{int(now if now is not None else time.time())}"
    return p + "." + _sig(secret, p)


def redeem_ad_token(secret: bytes, token: str, uid: int, min_seconds: float, now: float | None = None,
                    max_age: float = 900.0) -> tuple[int, str] | None:
    """Reklama haqiqatan ko'rilgan bo'lishi mumkinmi: token berilganidan beri kamida min_seconds o'tgan bo'lishi kerak.
    To'g'ri bo'lsa (eid, slot_id) qaytaradi."""
    try:
        kind, tuid, eid, slot_id, ts, sig = token.split(".")
        p = f"{kind}.{tuid}.{eid}.{slot_id}.{ts}"
        now = now if now is not None else time.time()
        if kind != "adt" or int(tuid) != uid or not hmac.compare_digest(_sig(secret, p), sig):
            return None
        if now - int(ts) < min_seconds or now - int(ts) > max_age:
            return None
        return int(eid), slot_id
    except (ValueError, TypeError):
        return None


def make_pass(secret: bytes, uid: int, eid: int, now: float | None = None, ttl: int = 600) -> str:
    p = f"pas.{uid}.{eid}.{int((now if now is not None else time.time()) + ttl)}"
    return p + "." + _sig(secret, p)


def check_pass(secret: bytes, token: str, uid: int, eid: int, now: float | None = None) -> bool:
    try:
        kind, tuid, teid, exp, sig = token.split(".")
        p = f"{kind}.{tuid}.{teid}.{exp}"
        return (kind == "pas" and int(tuid) == uid and int(teid) == eid and int(exp) >= (now if now is not None else time.time())
                and hmac.compare_digest(_sig(secret, p), sig))
    except (ValueError, TypeError, AttributeError):
        return False


def make_media_token(secret: bytes, uid: int, file: str, ttl: int = 1800, now: float | None = None) -> str:
    p = f"spn.{uid}.{file}.{int((now if now is not None else time.time()) + ttl)}"
    return p + "." + _sig(secret, p)


def check_media_token(secret: bytes, token: str, now: float | None = None) -> str | None:
    """To'g'ri bo'lsa sponsor fayl id sini qaytaradi."""
    try:
        kind, uid, file, exp, sig = token.split(".")
        p = f"{kind}.{uid}.{file}.{exp}"
        if kind != "spn" or int(exp) < (now if now is not None else time.time()) or not hmac.compare_digest(_sig(secret, p), sig):
            return None
        return file if _ID.match(file) else None
    except (ValueError, TypeError):
        return None
