"""v6.21 — Telegram bot reklamasi: start menyusi (start), tarjima boshlanishidan oldin (pre), tarjima tugagach (post).

- Reklama turlari: matn, rasm+matn; ixtiyoriy havola tugmasi. Xom HTML YO'Q (Telegram HTML bo'laklari ham maskalanadi).
- Chastota: foydalanuvchi+joy bo'yicha pauza (bot_ad_cooldown_min), kunlik umumiy chegara (bot_ad_daily_cap), ketma-ket bir xil reklama ko'rsatilmaydi.
- Premium va adminlarga reklama ko'rsatilmaydi (server tomonida db.is_premium).
- Reklama HECH QACHON tarjimani to'smaydi: yuborish alohida task (create_task) + timeout; har qanday xato yutiladi (faqat log).
- Statistika: faqat agregat sonlar (kun/reklama/joy/ko'rish|bosish). Havola bosishi /r/<token> orqali sanaladi (imzolangan token; URL bazadan qayta tekshiriladi).

Telegram'ning RASMIY reklamasi (Sponsored Messages / Telegram Ads) Bot API orqali boshqarilmaydi: u Telegram mijozlarida avtomatik
ko'rsatiladi va daromad ulushi BotFather/Telegram tomonida sozlanadi. Bu modul faqat O'Z reklamalaringiz uchun.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import random
import re
import time
from datetime import datetime, timedelta, timezone

import ads
import config as cfg
import db

log = logging.getLogger("botads")
PLACEMENTS = ("start", "pre", "post")
MAX_ADS = 30
_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
TZ = timezone(timedelta(hours=5))                    # Asia/Tashkent


def _int(key: str, default: int) -> int:
    try:
        return int(float(cfg.get(key) or default))
    except (TypeError, ValueError):
        return default


def _secret() -> bytes:
    return hashlib.sha256(("botads:" + (cfg.TOKEN or "")).encode()).digest()


def today() -> str:
    return datetime.now(TZ).strftime("%Y-%m-%d")


def sign(ad_id: str, placement: str) -> str:
    p = f"{ad_id}.{placement}"
    return p + "." + hmac.new(_secret(), p.encode(), hashlib.sha256).hexdigest()[:20]


def unsign(token: str) -> tuple[str, str] | None:
    try:
        ad_id, placement, sig = token.split(".")
        good = hmac.new(_secret(), f"{ad_id}.{placement}".encode(), hashlib.sha256).hexdigest()[:20]
        if not hmac.compare_digest(good, sig) or not _ID.match(ad_id) or placement not in PLACEMENTS:
            return None
        return ad_id, placement
    except (ValueError, AttributeError):
        return None


# ---------------------------------------------------------------- tekshirish / saqlash
def validate_ad(d: dict) -> dict:
    if not isinstance(d, dict):
        raise ValueError("reklama obyekt bo'lishi kerak")
    aid = str(d.get("id") or "")
    if not _ID.match(aid):
        raise ValueError(f"id noto'g'ri: {aid!r} (lotin harf, raqam, _ - ; 1-32 belgi)")
    pls = d.get("placements") or []
    if not isinstance(pls, list) or not pls or any(p not in PLACEMENTS for p in pls):
        raise ValueError(f"{aid}: placements {'/'.join(PLACEMENTS)} dan bo'lishi kerak")
    title, text = str(d.get("title") or "")[:80], str(d.get("text") or "")[:900]
    if not (title.strip() or text.strip()):
        raise ValueError(f"{aid}: title yoki text kerak")
    try:
        ads.check_ad_text(title, text, str(d.get("button") or ""))
        photo = ads.check_ad_url(str(d["photo"])) if d.get("photo") else ""
        link = ads.check_ad_url(str(d["link"])) if d.get("link") else ""
    except ValueError as e:
        raise ValueError(f"{aid}: {e}")
    if photo.startswith("http://"):
        raise ValueError(f"{aid}: rasm https:// bo'lishi kerak")
    try:
        weight = max(1, min(100, int(d.get("weight") or 1)))
    except (TypeError, ValueError):
        weight = 1
    return {"id": aid, "enabled": bool(d.get("enabled", True)), "placements": sorted(set(pls)), "title": title, "text": text,
            "photo": photo, "link": link, "button": str(d.get("button") or "Ochish")[:24], "weight": weight}


def parse_ads(raw) -> tuple[list[dict], list[str]]:
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            return [], ["JSON noto'g'ri"]
    else:
        data = raw or []
    if not isinstance(data, list):
        return [], ["reklamalar ro'yxat bo'lishi kerak"]
    out, errs, seen = [], [], set()
    for d in data[:MAX_ADS]:
        try:
            a = validate_ad(d)
        except ValueError as e:
            errs.append(str(e))
            continue
        if a["id"] in seen:
            errs.append(f"{a['id']}: id takrorlangan")
            continue
        seen.add(a["id"])
        out.append(a)
    return out, errs


def load() -> list[dict]:
    a, errs = parse_ads(cfg.get("bot_ads") or "[]")
    if errs:
        log.warning("bot_ads: %d ta noto'g'ri yozuv tashlandi", len(errs))
    return a


# ---------------------------------------------------------------- tanlash (sof mantiq + DB holati)
def pick(uid: int, placement: str, ad_list: list[dict] | None = None, now: float | None = None, rng=random) -> dict | None:
    """Foydalanuvchiga shu joyda reklama ko'rsatish kerakmi? Premium/admin -> yo'q; pauza/kunlik chegara/ketma-ket takror cheklanadi."""
    if (cfg.get("bot_ads_on") or "1") in ("0", "off", "false"):
        return None
    if placement not in PLACEMENTS:
        return None
    if cfg.is_admin(uid) or db.is_premium(uid):
        return None
    now = time.time() if now is None else now
    ad_list = load() if ad_list is None else ad_list
    cand = [a for a in ad_list if a["enabled"] and placement in a["placements"]]
    if not cand:
        return None
    day = datetime.fromtimestamp(now, TZ).strftime("%Y-%m-%d")
    row = db.bot_ad_get(uid, placement)
    cool = _int("bot_ad_cooldown_min", 30) * 60
    if row and cool and now - int(row["last_ts"] or 0) < cool:
        return None
    cap = _int("bot_ad_daily_cap", 6)
    if cap and db.bot_ad_day_total(uid, day) >= cap:
        return None
    last = row["last_ad"] if row else ""
    pool = [a for a in cand if a["id"] != last] or ([] if len(cand) > 1 or not _int("bot_ad_allow_repeat", 0) else cand)
    if not pool:
        return None                                       # yagona reklama va takror taqiqlangan
    return rng.choices(pool, weights=[a["weight"] for a in pool], k=1)[0]


def _kb(ad: dict):
    if not ad.get("link"):
        return None
    from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
    pub = (cfg.get("public_url") or "").rstrip("/")
    url = f"{pub}/r/{sign(ad['id'], ad['_pl'])}" if pub.startswith("https://") else ad["link"]
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=ad["button"], url=url)]])


def render_text(ad: dict) -> str:
    import html as _h
    head = f"<b>{_h.escape(ad['title'])}</b>\n" if ad["title"] else ""
    return (head + _h.escape(ad["text"]) + "\n\n<i>Reklama</i>")[:1000]


async def show(bot, uid: int, placement: str, *, chat_id: int | None = None, timeout: float = 6.0) -> bool:
    """Reklamani yuboradi. HECH QACHON istisno ko'tarmaydi va pipeline'ni kutdirmaydi (chaqiruvchi create_task qiladi)."""
    try:
        ad = pick(uid, placement)
        if not ad:
            return False
        ad = {**ad, "_pl": placement}
        cid = chat_id or uid
        kb = _kb(ad)
        txt = render_text(ad)
        if ad.get("photo"):
            coro = bot.send_photo(cid, ad["photo"], caption=txt, parse_mode="HTML", reply_markup=kb)
        else:
            coro = bot.send_message(cid, txt, parse_mode="HTML", reply_markup=kb, disable_web_page_preview=True)
        await asyncio.wait_for(coro, timeout=timeout)
        db.bot_ad_mark(uid, placement, today(), ad["id"])
        db.ad_stat_inc(today(), ad["id"], "bot_" + placement, "view")
        return True
    except Exception as e:  # noqa: BLE001 — reklama xatosi tarjimaga ta'sir qilmasin
        log.info("bot reklama yuborilmadi (%s): %s", placement, type(e).__name__)
        return False


def fire(bot, uid: int, placement: str, **kw):
    """Fon rejimida (kutmasdan) ko'rsatish. Event loop bo'lmasa — jim o'tadi."""
    try:
        t = asyncio.get_running_loop().create_task(show(bot, uid, placement, **kw))
        _tasks.add(t)
        t.add_done_callback(_tasks.discard)
    except RuntimeError:
        pass


_tasks: set = set()


def resolve_click(token: str) -> str | None:
    """/r/<token> -> bazadagi tekshirilgan havola (yoki None). Bosishni sanaydi. Token imzosi + havola qayta tekshiriladi (ochiq redirect yo'q)."""
    r = unsign(token)
    if not r:
        return None
    ad_id, placement = r
    for a in load():
        if a["id"] == ad_id and a["link"]:
            try:
                url = ads.check_ad_url(a["link"])
            except ValueError:
                return None
            db.ad_stat_inc(today(), ad_id, "bot_" + placement, "click")
            return url
    return None
