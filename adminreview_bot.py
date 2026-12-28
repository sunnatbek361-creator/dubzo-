"""v6.13 — admin tekshiruvi: Telegram (aiogram) qatlami. Audio parcha + tugmalar yuboradi, javobni saqlaydi, WAITING job'ni davom ettiradi.

OGOHLANTIRISH: aiogram o'rnatilmagan muhitda ISHGA TUSHIRILMAGAN (faqat sintaksis). Mantiq adminreview_ui.py/adminreview.py da (testlangan)."""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

import adminreview
import adminreview_ui as ui
import config as cfg
from admin import IsAdmin

log = logging.getLogger("adminreview.bot")
router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


def _kb(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=t, callback_data=c) for t, c in row] for row in rows])


async def _send_sample(bot: Bot, chat_id: int, rid: int):
    r = adminreview.get_review(rid)
    if not r:
        return
    s = adminreview.current_sample(rid) or {}
    kb = _kb(ui.keyboard_spec(rid, r["kind"], (r["meta"] or {}).get("guess", "")))
    cap = adminreview.caption(rid)
    p = s.get("path")
    if p and Path(p).exists():
        await bot.send_audio(chat_id, FSInputFile(p), caption=cap[:1000], reply_markup=kb)
    else:
        await bot.send_message(chat_id, cap + "\n⚠️ audio parcha topilmadi", reply_markup=kb)


async def notify(bot: Bot, review_ids: list[int], job=None):
    """Barcha adminlarga audio parcha + tugmalar. Xato bitta adminda boshqalarga to'sqinlik qilmaydi."""
    for rid in review_ids:
        for uid in sorted(cfg.admins()):
            try:
                await _send_sample(bot, uid, rid)
            except Exception as e:  # noqa: BLE001
                log.warning("admin %s ga yuborilmadi: %s", uid, type(e).__name__)


@router.callback_query(F.data.startswith(ui.CB))
async def on_button(c: CallbackQuery, bot: Bot):
    res = ui.handle(c.data, c.from_user.id)
    try:
        if res["audio"] and Path(res["audio"]).exists():          # ⏭ / 🔁: yangi parcha yuboriladi
            r = adminreview.get_review(ui.parse(c.data)[1])
            await bot.send_audio(c.message.chat.id, FSInputFile(res["audio"]), caption=res["text"][:1000],
                                 reply_markup=_kb(res["keyboard"]) if res["keyboard"] else None)
            await c.answer()
        else:
            await c.answer(res["text"][:190], show_alert=not res["ok"])
            if res["done"] and res["ok"]:
                try:
                    await c.message.edit_caption(caption=res["text"], reply_markup=None)
                except Exception:  # noqa: BLE001
                    pass
    finally:
        if res.get("released_job"):
            asyncio.get_running_loop().call_later(3, lambda j=res["released_job"]: asyncio.ensure_future(_release(j)))


async def _release(jid: int):
    import runner
    msg = await runner.queue.release(jid)
    log.info("job %s: %s", jid, msg)


@router.message(Command("reviews"))
async def cmd_reviews(m: Message, bot: Bot):
    rows = adminreview.pending()
    if not rows:
        await m.answer("Kutayotgan admin tekshiruvi yo'q.")
        return
    await m.answer(f"Kutayotgan tekshiruvlar: {len(rows)}")
    for r in rows[:10]:
        await _send_sample(bot, m.chat.id, r["id"])


@router.message(Command("reviewhistory"))
async def cmd_history(m: Message, command: CommandObject):
    rows = adminreview.history(video_id=(command.args or "").strip(), limit=15)
    await m.answer("\n".join(f"#{d['id']} {d['kind']} v={d['video_id'][:8]} sp={d['speaker_id'] or d['segment_id']} → {d['gender'] or d['lang']} "
                             f"admin={d['admin_id']} {'✓' if d['active'] else '✗'}" for d in rows) or "Qarorlar yo'q.")


@router.message(Command("reviewchange"))
async def cmd_change(m: Message, command: CommandObject):
    p = (command.args or "").split()
    if len(p) != 2:
        await m.answer("Foydalanish: /reviewchange <qaror_id> <male|female|unknown | til kodi | skip>")
        return
    res = adminreview.change(int(p[0]), p[1], m.from_user.id) if p[0].isdigit() else {"ok": False, "error": "qaror_id son bo'lsin"}
    await m.answer(("✅ qaror o'zgartirildi (keyingi dublyajda amal qiladi; tayyor video o'zgarmaydi)" if res.get("ok") else "❌ " + res.get("error", "xato")))


@router.message(Command("reviewrevoke"))
async def cmd_revoke(m: Message, command: CommandObject):
    a = (command.args or "").strip()
    await m.answer("✅ qaror bekor qilindi (spiker yana UNCERTAIN)" if a.isdigit() and adminreview.revoke(int(a), m.from_user.id) else "❌ topilmadi")


@router.message(Command("dubqa"))
async def cmd_dubqa(m: Message):
    import db
    await m.answer(db.get_setting("last_dub_qa") or "Hali QA yo'q.")


async def sweeper(queue, every: float = 300.0):
    """main.py: asyncio.create_task(adminreview_bot.sweeper(queue)). Taymaut + poyga/restartdan keyin release."""
    while True:
        try:
            await ui.sweep(queue.release)
            adminreview.purge_old(30)
        except Exception:  # noqa: BLE001
            log.exception("admin sweeper")
        await asyncio.sleep(every)
