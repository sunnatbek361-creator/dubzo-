"""Majburiy obuna (bir nechta kanal) — v6.7. aiogram'ga bog'liq EMAS (soxta bot bilan testlanadi); aiogram qismi: forcesub_bot.py.

Qoidalar:
- admin kanallarni qo'shadi/o'chiradi/vaqtincha o'chiradi, butun tizimni /fsub on|off bilan yoqadi/o'chiradi;
- foydalanuvchi BARCHA yoqilgan kanallarga a'zo bo'lishi shart (creator/administrator/member, yoki restricted+is_member);
- tekshiruv kanallar bo'yicha PARALLEL, har biri 5 s timeout; a'zolik natijasi 5 daqiqa keshlanadi (qolgan funksiyalar sekinlashmaydi);
  a'zo EMASlik keshlanmaydi (faqat 3 s — spamda API'ni bosmaslik uchun); «Obunani tekshirish» keshni chetlab o'tadi;
- Telegram xatosi (bot kanalda admin emas, kanal topilmadi, bot chiqarilgan, flood, tarmoq) foydalanuvchini BLOKLAMAYDI (fail-open):
  xato admin uchun saqlanadi (/fsub check). Sabab: noto'g'ri sozlama butun botni qulflab qo'ymasin.
- adminlar tekshirilmaydi.
"""
from __future__ import annotations

import asyncio
import re
import time

import db

OK_STATUSES = ("creator", "administrator", "member")
POS_TTL, NEG_TTL, TIMEOUT = 300.0, 3.0, 5.0
_ready = False
_chan_cache: tuple[float, list[dict]] | None = None
_member_cache: dict[tuple[int, str], tuple[float, bool]] = {}
LAST_ERRORS: dict[str, tuple[float, str]] = {}


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS required_channels(
        id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id TEXT UNIQUE, title TEXT DEFAULT '', link TEXT DEFAULT '',
        enabled INTEGER DEFAULT 1, created INTEGER)""")
    _ready = True


def enabled() -> bool:
    return (db.get_setting("force_sub_on") or "0") in ("1", "on", "true")


def set_enabled(on: bool) -> None:
    db.set_setting("force_sub_on", "1" if on else "0")


def _invalidate():
    global _chan_cache
    _chan_cache = None
    _member_cache.clear()


def channels(enabled_only: bool = True) -> list[dict]:
    global _chan_cache
    _init()
    if enabled_only and _chan_cache and time.time() - _chan_cache[0] < 30:
        return _chan_cache[1]
    rows = [dict(r) for r in db._x("SELECT * FROM required_channels ORDER BY id", (), "all")]
    en = [r for r in rows if r["enabled"]]
    if enabled_only:
        _chan_cache = (time.time(), en)
        return en
    return rows


def parse_chat(raw: str):
    """@kanal yoki -100... ID -> (kalit_matn, telegram_chat_id)."""
    raw = (raw or "").strip()
    m = re.fullmatch(r"(?:(?:https?://)?t\.me/)?@?([A-Za-z][A-Za-z0-9_]{3,31})", raw)
    if m and not raw.lstrip("-").isdigit():
        return "@" + m.group(1), "@" + m.group(1)
    if re.fullmatch(r"-100\d{5,}", raw):
        return raw, int(raw)
    raise ValueError("kanal: @kanalnom yoki -100... ID")


def add_channel(chat_key: str, title: str = "", link: str = "") -> int:
    _init()
    if link and not link.startswith("https://t.me/"):
        raise ValueError("havola https://t.me/... bo'lishi kerak")
    if not link and chat_key.startswith("@"):
        link = "https://t.me/" + chat_key[1:]
    if not link:
        raise ValueError("yopiq kanal uchun taklif havolasini ham bering: /fsub add -100... https://t.me/+xxxx Nom")
    if db._x("SELECT id FROM required_channels WHERE chat_id=?", (chat_key,), "one"):
        raise ValueError("bu kanal allaqachon bor")
    n = db._x("INSERT INTO required_channels(chat_id,title,link,created) VALUES(?,?,?,?)", (chat_key, title[:80] or chat_key, link, int(time.time())))
    _invalidate()
    return n


def remove_channel(cid: int) -> bool:
    _init()
    ok = bool(db._x("DELETE FROM required_channels WHERE id=?", (cid,), "rowcount"))
    _invalidate()
    return ok


def toggle_channel(cid: int, on: bool) -> bool:
    _init()
    ok = bool(db._x("UPDATE required_channels SET enabled=? WHERE id=?", (int(on), cid), "rowcount"))
    _invalidate()
    return ok


def _is_member(m) -> bool:
    st = getattr(m, "status", "")
    st = getattr(st, "value", st)
    return st in OK_STATUSES or (st == "restricted" and bool(getattr(m, "is_member", False)))


def _why(e: Exception) -> str:
    s = f"{type(e).__name__}: {e}".lower()
    if "chat not found" in s:
        return "kanal topilmadi (ID/nom noto'g'ri yoki bot qo'shilmagan)"
    if "not enough rights" in s or "member list is inaccessible" in s or "administrator" in s:
        return "bot kanalda ADMIN emas (a'zolarni ko'rish huquqi kerak)"
    if "forbidden" in s or "kicked" in s or "bot was" in s:
        return "bot kanaldan chiqarilgan yoki ruxsat yo'q"
    if "retry" in s or "flood" in s or "too many" in s:
        return "Telegram flood limiti"
    if isinstance(e, (asyncio.TimeoutError, TimeoutError)):
        return "Telegram javob bermadi (timeout)"
    return type(e).__name__


async def _one(bot, ch: dict, uid: int, fresh: bool):
    """-> (a'zomi|None(tekshirib bo'lmadi), sabab)."""
    key = (uid, ch["chat_id"])
    now = time.time()
    hit = _member_cache.get(key)
    if hit and not fresh and now - hit[0] < (POS_TTL if hit[1] else NEG_TTL):
        return hit[1], ""
    chat = ch["chat_id"]
    try:
        chat = int(chat) if str(chat).lstrip("-").isdigit() else chat
        m = await asyncio.wait_for(bot.get_chat_member(chat, uid), TIMEOUT)
        ok = _is_member(m)
    except Exception as e:  # noqa: BLE001  — fail-open
        why = _why(e)
        LAST_ERRORS[ch["chat_id"]] = (now, why)
        return None, why
    LAST_ERRORS.pop(ch["chat_id"], None)
    _member_cache[key] = (now, ok)
    return ok, ""


async def missing(bot, uid: int, *, fresh: bool = False) -> list[dict]:
    """Foydalanuvchi a'zo bo'lmagan (va tekshirilgan) kanallar. Bo'sh ro'yxat = ruxsat."""
    if not enabled():
        return []
    chs = channels()
    if not chs:
        return []
    res = await asyncio.gather(*(_one(bot, c, uid, fresh) for c in chs))
    return [c for c, (ok, _) in zip(chs, res) if ok is False]


def prompt(miss: list[dict]) -> tuple[str, list[list[tuple[str, str, str]]]]:
    """Matn va tugmalar: [[(matn, url, callback)]]. Obuna tugmalari + «Obunani tekshirish»."""
    text = ("📢 Botdan foydalanish uchun quyidagi kanallarga a'zo bo'ling, so'ng «✅ Obunani tekshirish» tugmasini bosing:\n\n"
            + "\n".join(f"• {c['title']}" for c in miss))
    rows = [[(f"➕ {c['title']}", c["link"], "")] for c in miss]
    rows.append([("✅ Obunani tekshirish", "", "fsub:check")])
    return text, rows


async def diagnose(bot) -> str:
    """Admin uchun: har bir kanalda bot holati va oxirgi xatolar."""
    _init()
    rows = channels(enabled_only=False)
    if not rows:
        return "Kanal yo'q."
    me = await bot.get_me()
    out = [f"Majburiy obuna: {'YOQILGAN ✅' if enabled() else 'o`chiq ⛔'}"]
    for c in rows:
        try:
            chat = int(c["chat_id"]) if str(c["chat_id"]).lstrip("-").isdigit() else c["chat_id"]
            mem = await asyncio.wait_for(bot.get_chat_member(chat, me.id), TIMEOUT)
            st = getattr(getattr(mem, "status", "?"), "value", getattr(mem, "status", "?"))
            note = "✅ admin" if st in ("administrator", "creator") else f"⚠️ bot holati: {st} — admin qiling"
        except Exception as e:  # noqa: BLE001
            note = "❌ " + _why(e)
        out.append(f"#{c['id']} {'🟢' if c['enabled'] else '⚪'} {c['title']} ({c['chat_id']}) — {note}")
    errs = {k: v for k, v in LAST_ERRORS.items()}
    if errs:
        out.append("Oxirgi tekshiruv xatolari (foydalanuvchilar bloklanmagan):")
        out += [f"  {k}: {w}" for k, (t, w) in errs.items()]
    return "\n".join(out)
