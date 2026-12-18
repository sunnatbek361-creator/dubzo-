"""Majburiy obuna: aiogram qismi (middleware, admin buyruqlari). Mantiq — forcesub.py."""
from __future__ import annotations

import logging
import time

from aiogram import Bot, Router
from aiogram.filters import Command, CommandObject, Filter
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config as cfg
import forcesub

log = logging.getLogger("forcesub")
router = Router()


class _Admin(Filter):
    async def __call__(self, m: Message) -> bool:
        return bool(m.from_user) and cfg.is_admin(m.from_user.id)


def keyboard(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t, url=u) if u else InlineKeyboardButton(text=t, callback_data=c) for t, u, c in row] for row in rows])


_last_prompt: dict[int, float] = {}


class ForceSubMiddleware:
    """dp.message / dp.callback_query uchun OUTER middleware. Tekshiruv faqat yoqilgan bo'lsa va foydalanuvchi admin bo'lmasa."""

    async def __call__(self, handler, event, data):
        try:
            user = getattr(event, "from_user", None)
            if not user or user.is_bot or not forcesub.enabled() or cfg.is_admin(user.id):
                return await handler(event, data)
            is_cb = isinstance(event, CallbackQuery)
            if is_cb and (event.data or "").startswith("fsub:"):
                return await handler(event, data)
            msg = event.message if is_cb else event
            if msg is None or getattr(msg.chat, "type", "private") != "private":
                return await handler(event, data)
            if not is_cb and getattr(event, "successful_payment", None):
                return await handler(event, data)                   # to'lovni hech qachon bloklamaymiz
            miss = await forcesub.missing(data["bot"], user.id)
        except Exception:  # noqa: BLE001
            log.exception("majburiy obuna tekshiruvi xato — ruxsat berildi")
            return await handler(event, data)
        if not miss:
            return await handler(event, data)
        text, rows = forcesub.prompt(miss)
        now = time.time()
        if is_cb:
            try:
                await event.answer("Avval kanallarga a'zo bo'ling", show_alert=False)
            except Exception:  # noqa: BLE001
                pass
        if is_cb or now - _last_prompt.get(user.id, 0) > 2.0:      # spamda har xabarga javob bermaymiz
            _last_prompt[user.id] = now
            try:
                await data["bot"].send_message(user.id, text, reply_markup=keyboard(rows))
            except Exception:  # noqa: BLE001
                log.warning("obuna taklifini yuborib bo'lmadi", exc_info=True)
        return None


@router.message(Command("fsub"), _Admin())
async def fsub_cmd(m: Message, command: CommandObject, bot: Bot):
    a = (command.args or "").split()
    sub = a[0].lower() if a else ""
    try:
        if sub in ("on", "off"):
            forcesub.set_enabled(sub == "on")
            n = len(forcesub.channels())
            return await m.answer(f"Majburiy obuna: {'yoqildi ✅' if sub == 'on' else 'o`chirildi ⛔'}"
                                  + (f" ({n} kanal)" if sub == "on" else "")
                                  + ("\n⚠️ Kanal yo'q — /fsub add bilan qo'shing." if sub == "on" and not n else ""))
        if sub == "add" and len(a) >= 2:
            key, chat = forcesub.parse_chat(a[1])
            link = next((x for x in a[2:] if x.startswith("https://t.me/")), "")
            title = " ".join(x for x in a[2:] if x != link)
            try:
                c = await bot.get_chat(chat)
                title = title or c.title or key
                me = await bot.get_me()
                mem = await bot.get_chat_member(chat, me.id)
                if getattr(getattr(mem, "status", ""), "value", getattr(mem, "status", "")) not in ("administrator", "creator"):
                    return await m.answer("❌ Bot bu kanalda admin emas. Avval botni kanalga ADMIN qiling, keyin qayta urining.")
                if not link and not key.startswith("@") and not getattr(c, "username", None):
                    try:
                        link = await bot.export_chat_invite_link(chat)
                    except Exception:  # noqa: BLE001
                        pass
                if not link and getattr(c, "username", None):
                    link = f"https://t.me/{c.username}"
            except Exception as e:  # noqa: BLE001
                return await m.answer(f"❌ Kanal tekshirilmadi: {forcesub._why(e)}")  # noqa: SLF001
            cid = forcesub.add_channel(key, title, link)
            return await m.answer(f"✅ Kanal #{cid} qo'shildi: {title}. Yoqish: /fsub on")
        if sub in ("del", "rm") and len(a) == 2 and a[1].isdigit():
            return await m.answer("🗑 O'chirildi." if forcesub.remove_channel(int(a[1])) else "❌ Topilmadi.")
        if sub in ("pause", "resume") and len(a) == 2 and a[1].isdigit():
            ok = forcesub.toggle_channel(int(a[1]), sub == "resume")
            return await m.answer(("✅" if ok else "❌ Topilmadi.") + (" Qayta yoqildi." if sub == "resume" and ok else " Vaqtincha o'chirildi." if ok else ""))
        if sub == "check":
            return await m.answer(await forcesub.diagnose(bot))
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    rows = forcesub.channels(enabled_only=False)
    lines = [f"📢 Majburiy obuna: {'YOQILGAN ✅' if forcesub.enabled() else 'o`chiq ⛔'}"]
    lines += [f"#{r['id']} {'🟢' if r['enabled'] else '⚪'} {r['title']} · {r['chat_id']} · {r['link']}" for r in rows] or ["Kanal yo'q."]
    lines.append("\n/fsub add <@kanal|-100ID> [https://t.me/havola] [Nom] · /fsub del <id> · /fsub pause|resume <id> · /fsub on|off · /fsub check")
    await m.answer("\n".join(lines))
