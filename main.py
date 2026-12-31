import asyncio
import logging
import os
import re
import shutil
import signal
import tempfile
import time
from pathlib import Path

import uvicorn
from aiogram import Bot, F
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramBadRequest, TelegramNetworkError
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (CallbackQuery, FSInputFile, InlineKeyboardButton,
                           InlineKeyboardMarkup, KeyboardButton, MenuButtonWebApp,
                           Message, PreCheckoutQuery, ReplyKeyboardMarkup, WebAppInfo)

import config as cfg  # birinchi bo'lib: .env ni o'qiydi
import api
import db
import pipeline
import webvideo
import runner
import jobs
import library
import tts_bridge
import tunnel
import botads
import secure
from admin import IsAdmin, router as admin_router
from tts_admin import router as tts_admin_router
from filters import IsDubMedia
from i18n import all_langs, t

logging.basicConfig(level=logging.INFO)
secure.install_log_redaction()      # v6.21: loglarda token/kalit/initData maskalanadi
dp = runner.dp

# Taniladigan, lekin yuklab OLINMAYDIGAN himoyalangan platformalar
BLOCKED = {"reelshort": "ReelShort", "karatv": "KaraTV", "netflix": "Netflix", "youtube": "YouTube",
           "youtu.be": "YouTube", "tiktok": "TikTok", "instagram": "Instagram"}
URL_RE = re.compile(r"https?://\S+", re.I)
ADMIN_CAP = r"^\s*(\d+)\s+(\d+)\s+(uz|ru)\s+(raw|dub|dubonly)\s*$"


class S(StatesGroup):
    request = State()
    receipt = State()      # karta orqali to'lov: chek kutilmoqda


Job = runner.Job  # bot ham, web yuklash ham shu navbatdan foydalanadi
# v6.10: botning O'Z 20 MB cheklovi olib tashlandi — fayl hajmi oldindan tekshirilmaydi, yuklab olish urinib ko'riladi.
# (Telegramning bulutli Bot API serveri o'zi >20 MB faylni bermaydi — bu bizning kod emas, Telegram serveri cheklovi; o'z Bot API serveri (BOT_API_URL) bilan yo'qoladi.)

queue: asyncio.Queue = runner.queue


def _valid_webapp_url() -> str:
    url = cfg.webapp_url()
    return url if url.startswith("https://") else ""


def menu(lang: str, uid: int | None = None) -> ReplyKeyboardMarkup:
    rows = []        # "Dubzo ilovasi" tugmasi bu yerda yo'q: Mini App chat menyu tugmasi va xush kelibsiz xabaridagi tugma orqali ochiladi
    if uid is None or cfg.dub_allowed(uid):
        rows.append([KeyboardButton(text=t(lang, "btn_dub")), KeyboardButton(text=t(lang, "btn_req"))])
    else:
        rows.append([KeyboardButton(text=t(lang, "btn_req"))])
    rows.append([KeyboardButton(text=t(lang, "btn_ref")), KeyboardButton(text=t(lang, "btn_lang"))])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def start_inline_kb(lang: str, uid: int) -> InlineKeyboardMarkup | None:
    url = _valid_webapp_url()
    if url:
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=t(lang, "btn_app"), web_app=WebAppInfo(url=url)),
        ]])
    if cfg.is_admin(uid):
        return InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text=t(lang, "btn_app"), callback_data="app:setup"),
        ]])
    return None


async def send_welcome(m: Message, lang: str, uid: int):
    ikb = start_inline_kb(lang, uid)
    if ikb:
        await m.answer(t(lang, "menu_ready"), reply_markup=menu(lang, m.from_user.id))
        await m.answer(welcome_text(lang), reply_markup=ikb)
    else:
        await m.answer(welcome_text(lang), reply_markup=menu(lang, m.from_user.id))
    botads.fire(m.bot, uid, "start", chat_id=m.chat.id)         # v6.21: start menyusidagi reklama joyi (premium/admin uchun ko'rsatilmaydi)


def lang_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="🇺🇿 O'zbekcha", callback_data="lang:uz"),
        InlineKeyboardButton(text="🇷🇺 Русский", callback_data="lang:ru")]])


def L(uid: int) -> str:
    return db.get_lang(uid) or "uz"


def welcome_text(lang: str) -> str:
    return cfg.get(f"welcome_{lang}") or t(lang, "welcome")


# ---------- /start + referal ----------
@dp.message(CommandStart())
async def start(m: Message, state: FSMContext, command: CommandObject, bot: Bot):
    await state.clear()
    uid = m.from_user.id
    is_new = db.ensure_user(uid)
    arg = command.args or ""
    if is_new and arg.startswith("ref_") and arg[4:].isdigit():
        inviter = int(arg[4:])
        if inviter != uid and db.user_exists(inviter) and db.add_referral(inviter, uid):
            if db.ref_count(inviter) <= cfg.get_int("ref_max", 50):
                days = cfg.get_int("ref_days", 1)
                if days > 0:
                    db.add_premium(inviter, days)
                try:
                    await bot.send_message(inviter, t(L(inviter), "ref_reward", days=days))
                except Exception:
                    pass
    if arg.startswith("pay_") and db.get_lang(uid):
        return await _ask_receipt(m, state, arg[4:])
    if db.get_lang(uid):
        lang = L(uid)
        await send_welcome(m, lang, uid)
    else:
        await m.answer(t("uz", "choose_lang"), reply_markup=lang_kb())


def _tr(uid: int, uz: str, ru: str) -> str:
    return ru if L(uid) == "ru" else uz


async def _ask_receipt(m: Message, state: FSMContext, plan: str):
    uid = m.from_user.id
    card, pl = cfg.card_info(), cfg.plans()
    if not card or plan not in card["prices"] or plan not in pl:
        return await m.answer(_tr(uid, "Karta orqali to'lov hozircha o'chirilgan.", "Оплата картой сейчас отключена."))
    if len(db.pending_payments(uid)) >= 3:
        return await m.answer(_tr(uid, "Sizda tekshirilayotgan to'lovlar ko'p. Admin javobini kuting.",
                                  "У вас много платежей на проверке. Дождитесь ответа админа."))
    await state.set_state(S.receipt)
    await state.update_data(plan=plan)
    amount = card["prices"][plan]
    await m.answer(_tr(uid,
        f"💳 Karta: {cfg.fmt_card(card['number'])}\n{card['holder']}\nSumma: {amount:,} so'm ({pl[plan][0]} kun Premium)\n\n"
        "To'lovni qiling va chekni (rasm/skrinshot) shu yerga yuboring. Bekor qilish: /cancel",
        f"💳 Карта: {cfg.fmt_card(card['number'])}\n{card['holder']}\nСумма: {amount:,} сум ({pl[plan][0]} дн. Premium)\n\n"
        "Оплатите и отправьте чек (фото/скриншот) сюда. Отмена: /cancel").replace(",", " "))


@dp.message(Command("cancel"), StateFilter(S.receipt))
async def receipt_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer(_tr(m.from_user.id, "Bekor qilindi.", "Отменено."))


@dp.message(StateFilter(S.receipt), F.photo | F.document)
async def receipt_got(m: Message, state: FSMContext, bot: Bot):
    uid = m.from_user.id
    plan = (await state.get_data()).get("plan")
    card, pl = cfg.card_info(), cfg.plans()
    if m.document and not (m.document.mime_type or "").startswith(("image/", "application/pdf")):
        return await m.answer(_tr(uid, "Chekni rasm yoki PDF qilib yuboring.", "Отправьте чек картинкой или PDF."))
    if not card or plan not in card["prices"] or plan not in pl:
        await state.clear()
        return await m.answer(_tr(uid, "To'lov rejimi o'zgargan. Mini ilovadan qaytadan tanlang.",
                                  "Режим оплаты изменился. Выберите заново в мини-приложении."))
    fid = m.photo[-1].file_id if m.photo else m.document.file_id
    amount, days = card["prices"][plan], pl[plan][0]
    pid = db.add_payment(uid, plan, days, amount, fid)
    await state.clear()
    await m.answer(_tr(uid, f"✅ Chek qabul qilindi (№{pid}). Admin tekshirgach Premium yoqiladi.",
                       f"✅ Чек принят (№{pid}). После проверки админом Premium будет включён."))
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"pp:ok:{pid}"),
        InlineKeyboardButton(text="❌ Rad etish", callback_data=f"pp:no:{pid}")]])
    cap = (f"💳 To'lov №{pid}\nFoydalanuvchi: {uid} @{m.from_user.username or '-'}\n"
           f"Reja: {plan} ({days} kun)\nSumma: {amount} so'm")
    for a in cfg.admins():
        try:
            if m.photo:
                await bot.send_photo(a, fid, caption=cap, reply_markup=kb)
            else:
                await bot.send_document(a, fid, caption=cap, reply_markup=kb)
        except Exception:
            logging.warning("admin %s ga chek yuborilmadi", a, exc_info=True)


@dp.message(Command("ref"))
@dp.message(F.text.in_(all_langs("btn_ref")))
async def ref_cmd(m: Message, bot: Bot):
    lang = L(m.from_user.id)
    me = await bot.me()
    await m.answer(t(lang, "ref_text", days=cfg.get_int("ref_days", 1),
                     link=f"https://t.me/{me.username}?start=ref_{m.from_user.id}",
                     count=db.ref_count(m.from_user.id)))


@dp.message(F.text.in_(all_langs("btn_lang")))
async def change_lang(m: Message):
    await m.answer(t("uz", "choose_lang"), reply_markup=lang_kb())


@dp.callback_query(F.data.startswith("lang:"))
async def set_lang(c: CallbackQuery):
    lang = c.data.split(":")[1]
    db.set_lang(c.from_user.id, lang)
    await send_welcome(c.message, lang, c.from_user.id)
    await c.answer()


@dp.callback_query(F.data == "app:setup")
async def app_setup_hint(c: CallbackQuery):
    if not cfg.is_admin(c.from_user.id):
        return await c.answer("⛔ Faqat admin uchun", show_alert=True)
    lang = L(c.from_user.id)
    st = tunnel.status()
    if st.get("error"):
        await c.answer(f"⚠️ Avto-tunnel xatosi: {str(st['error'])[:160]}", show_alert=True)
    elif (cfg.get("auto_tunnel") or "1").lower() not in ("0", "off", "false"):
        await tunnel.ensure_running(c.bot, cfg.get_int("port", 8000))
        await c.answer("⏳ Mini App URL avtomatik olinmoqda, 5-10 soniyadan keyin /start bosing.", show_alert=True)
    else:
        await c.answer(t(lang, "app_not_set_admin"), show_alert=True)


@dp.message(F.text.in_(all_langs("btn_dub")))
async def ask_video(m: Message):
    if not cfg.dub_allowed(m.from_user.id):
        return await m.answer(t(L(m.from_user.id), "dub_closed"))
    await m.answer(t(L(m.from_user.id), "send_video", minutes=cfg.get_int("max_minutes", 10)))


# ---------- Admin: katalog ----------
@dp.message(Command("newseries"), IsAdmin())
async def new_series(m: Message, command: CommandObject):
    parts = [p.strip() for p in (command.args or "").split("|")]
    if len(parts) == 4 and parts[3].isdigit():
        sid = db.create_series(parts[0], parts[1], parts[2], int(parts[3]), category=parts[2])
    elif len(parts) == 5 and parts[4].isdigit():
        sid = db.create_series(parts[0], parts[1], parts[3], int(parts[4]), category=parts[2])
    else:
        return await m.answer("/newseries Sarlavha uz | Заголовок ru | Kategoriya | qismlar soni")
    await m.answer(f"✅ Serial №{sid}\nVideo yuborish: caption = {sid} <qism> <uz|ru> <raw|dub|dubonly>")


@dp.message(Command("series"), IsAdmin())
async def series_cmd(m: Message):
    rows = db.list_series()
    await m.answer("\n".join(f"№{s['id']} {s['title_uz']} — {s['cnt']}/{s['total_eps']}" for s in rows) or "—")


@dp.message(IsAdmin(), F.caption.regexp(ADMIN_CAP), F.video | F.document)
async def admin_upload(m: Message):
    sid, ep, lang, kind = re.match(ADMIN_CAP, m.caption).groups()
    if not db.get_series(int(sid)):
        return await m.answer("Serial topilmadi / /newseries")
    v = m.video or m.document
    size = getattr(v, "file_size", 0) or 0
    mode = {"raw": "raw", "dub": "bg", "dubonly": "only"}[kind]
    try:
        await queue.put(Job(m.chat.id, m.from_user.id, "uz", v.file_id, lang, mode, int(sid), int(ep), uniq=getattr(v, "file_unique_id", "") or ""))
    except _cap().DailyCapReached as e:
        return await m.answer(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    await m.answer(f"✅ Navbatga qo'shildi: №{sid}, {ep}-qism, {lang}, {kind}")


# ---------- Admin: botdagi videoni serialga qo'shish (tugmalar orqali) ----------
KIND_LABEL = {"raw": "✅ Tayyor video (o'zgartirmasdan)", "dub": "🎙 Dublyaj + orqa fon", "dubonly": "🎙 Faqat dublyaj"}


def _next_ep(sid: int) -> int:
    return max((int(r["ep"]) for r in db.episodes_of(sid)), default=0) + 1


def _ep_view(sid: int, ep: int):
    s = db.get_series(sid)
    title = (s["title_uz"] if s else str(sid))
    rows = [[InlineKeyboardButton(text="➖", callback_data=f"ad:e:{sid}:{max(1, ep - 1)}"),
             InlineKeyboardButton(text=f"{ep}-qism", callback_data="ad:noop"),
             InlineKeyboardButton(text="➕", callback_data=f"ad:e:{sid}:{ep + 1}")]]
    rows += [[InlineKeyboardButton(text=lbl, callback_data=f"ad:go:{sid}:{ep}:{k}")] for k, lbl in KIND_LABEL.items()]
    rows.append([InlineKeyboardButton(text="⬅️ Boshqa serial", callback_data="ad:add")])
    return f"№{sid} «{title}»\nQaysi qism sifatida qo'shamiz?", InlineKeyboardMarkup(inline_keyboard=rows)


@dp.callback_query(F.data == "ad:add")
async def ad_pick_series(c: CallbackQuery, state: FSMContext):
    if not cfg.is_admin(c.from_user.id):
        return await c.answer()
    if "file_id" not in await state.get_data():
        return await c.answer("Avval video yuboring", show_alert=True)
    rows = [[InlineKeyboardButton(text=f"№{s['id']} {s['title_uz'][:28]} — {s['cnt']}/{s['total_eps']}", callback_data=f"ad:s:{s['id']}")]
            for s in db.list_series()[:30]]
    if not rows:
        return await c.answer("Serial yo'q. Avval: /newseries", show_alert=True)
    await c.message.edit_text("Qaysi serialga qo'shamiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await c.answer()


@dp.callback_query(F.data.startswith("ad:s:"))
async def ad_series(c: CallbackQuery):
    if not cfg.is_admin(c.from_user.id):
        return await c.answer()
    sid = int(c.data.split(":")[2])
    if not db.get_series(sid):
        return await c.answer("Serial topilmadi", show_alert=True)
    text, kb = _ep_view(sid, _next_ep(sid))
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("ad:e:"))
async def ad_ep(c: CallbackQuery):
    if not cfg.is_admin(c.from_user.id):
        return await c.answer()
    _, _, sid, ep = c.data.split(":")
    text, kb = _ep_view(int(sid), int(ep))
    await c.message.edit_text(text, reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data == "ad:noop")
async def ad_noop(c: CallbackQuery):
    await c.answer()


@dp.callback_query(F.data.startswith("ad:go:"))
async def ad_go(c: CallbackQuery, state: FSMContext):
    if not cfg.is_admin(c.from_user.id):
        return await c.answer()
    _, _, sid, ep, kind = c.data.split(":")
    data = await state.get_data()
    if "file_id" not in data or kind not in KIND_LABEL or not db.get_series(int(sid)):
        return await c.answer("Video topilmadi — qaytadan yuboring", show_alert=True)
    lang = (cfg.dub_langs() or ["uz"])[0]
    await state.clear()
    mode = {"raw": "raw", "dub": "bg", "dubonly": "only"}[kind]
    try:
        await queue.put(Job(c.message.chat.id, c.from_user.id, "uz", data["file_id"], lang, mode, int(sid), int(ep), uniq=data.get("uniq", "")))
    except _cap().DailyCapReached as e:
        await c.message.edit_text(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
        return await c.answer()
    await c.message.edit_text(f"✅ Navbatga qo'shildi: №{sid}, {ep}-qism, {lang}, {KIND_LABEL[kind]}")
    await c.answer()


def _cap():
    import capacity
    return capacity


# ---------- Foydalanuvchi: video dublyaj ----------
@dp.message(IsDubMedia(), F.video | (F.document & F.document.mime_type.startswith("video/")))
async def got_video(m: Message, state: FSMContext):
    lang = L(m.from_user.id)
    if not cfg.dub_allowed(m.from_user.id):
        return await m.answer(t(lang, "dub_closed"))
    admin = cfg.is_admin(m.from_user.id)
    ready = pipeline.is_ready()
    if not ready and not admin:
        return await m.answer(t(lang, "fail"))
    v = m.video or m.document
    mx = cfg.get_int("max_minutes", 10)
    if not admin and (getattr(v, "duration", 0) or 0) > mx * 60:
        return await m.answer(t(lang, "too_long", minutes=mx))
    daily = cfg.get_int("daily_limit", 5)
    if db.jobs_today(m.from_user.id) >= daily and not cfg.is_admin(m.from_user.id):
        return await m.answer(t(lang, "limit", n=daily))
    import capacity
    try:
        capacity.check_accept(m.from_user.id)          # umumiy kunlik limit (Asia/Tashkent): oldindan xabar berish
    except capacity.DailyCapReached as e:
        return await m.answer(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    title = (getattr(v, "file_name", None) or m.caption or "Video")[:80]
    await state.update_data(file_id=v.file_id, uniq=getattr(v, "file_unique_id", "") or "", title=title, size=getattr(v, "file_size", 0) or 0)
    rows = []
    for tg in (cfg.dub_langs() if ready else []):  # standart: faqat o'zbekcha
        rows.append([InlineKeyboardButton(text=t(lang, f"quick_{tg}"), callback_data=f"qd:{tg}:bg"),
                     InlineKeyboardButton(text=t(lang, f"quick_{tg}_only"), callback_data=f"qd:{tg}:only")])
    if cfg.is_admin(m.from_user.id):      # admin: tayyor videoni to'g'ridan-to'g'ri serialga qo'shish
        rows.append([InlineKeyboardButton(text="➕ Serialga qo'shish", callback_data="ad:add")])
    note = "" if ready else "\n\nℹ️ Dublyaj kaliti (GROQ_API_KEY) yo'q — faqat tayyor videoni qo'shish mumkin."
    await m.answer(t(lang, "choose_target") + note, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))


@dp.callback_query(F.data.startswith("qd:"))
async def quick_dub(c: CallbackQuery, state: FSMContext):
    lang = L(c.from_user.id)
    if not cfg.dub_allowed(c.from_user.id):
        return await c.answer(t(lang, "dub_closed"), show_alert=True)
    data = await state.get_data()
    if "file_id" not in data:
        return await c.answer("—")
    _, target, mode = c.data.split(":", 2)
    if target not in cfg.dub_langs() or mode not in ("bg", "only"):
        return await c.answer("—")
    job = Job(c.message.chat.id, c.from_user.id, lang, data["file_id"], target, mode, title=data.get("title", "Video"), uniq=data.get("uniq", ""))
    await state.clear()
    try:
        await queue.put(job)
    except _cap().DailyCapReached as e:
        await c.message.edit_text(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
        return await c.answer()
    db.log_job(c.from_user.id)
    await c.message.edit_text(t(lang, "queued", pos=queue.qsize()))
    await c.answer()


@dp.callback_query(F.data.startswith("tgt:"))
async def chose_target(c: CallbackQuery, state: FSMContext):
    lang = L(c.from_user.id)
    if not cfg.dub_allowed(c.from_user.id):
        return await c.answer(t(lang, "dub_closed"), show_alert=True)
    await state.update_data(target=c.data.split(":")[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=t(lang, "mode_bg"), callback_data="mode:bg")],
        [InlineKeyboardButton(text=t(lang, "mode_only"), callback_data="mode:only")]])
    await c.message.edit_text(t(lang, "choose_mode"), reply_markup=kb)
    await c.answer()


@dp.callback_query(F.data.startswith("mode:"))
async def chose_mode(c: CallbackQuery, state: FSMContext):
    lang = L(c.from_user.id)
    if not cfg.dub_allowed(c.from_user.id):
        return await c.answer(t(lang, "dub_closed"), show_alert=True)
    data = await state.get_data()
    if "file_id" not in data or "target" not in data:
        return await c.answer("—")
    job = Job(c.message.chat.id, c.from_user.id, lang, data["file_id"], data["target"], c.data.split(":")[1], title=data.get("title", "Video"), uniq=data.get("uniq", ""))
    await state.clear()
    try:
        await queue.put(job)
    except _cap().DailyCapReached as e:
        await c.message.edit_text(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
        return await c.answer()
    db.log_job(c.from_user.id)
    await c.message.edit_text(t(lang, "queued", pos=queue.qsize()))
    await c.answer()


# ---------- Kino so'rash ----------
@dp.message(F.text.in_(all_langs("btn_req")))
async def req_start(m: Message, state: FSMContext):
    await state.set_state(S.request)
    await m.answer(t(L(m.from_user.id), "ask_req"))


@dp.message(S.request, F.text)
async def req_save(m: Message, state: FSMContext, bot: Bot):
    lang = L(m.from_user.id)
    title = m.text.strip()[:200]
    rid = db.add_request(m.from_user.id, title)
    await state.clear()
    await m.answer(t(lang, "req_saved", id=rid), reply_markup=menu(lang, m.from_user.id))
    for a in cfg.admins():
        try:
            await bot.send_message(a, f"🎞 So'rov №{rid}\n{title}\nUser: {m.from_user.id}\n\n/done {rid}")
        except Exception:
            pass


@dp.message(Command("requests"), IsAdmin())
async def list_req(m: Message):
    rows = db.open_requests()
    await m.answer("\n".join(f"№{r['id']}: {r['title']}" for r in rows) or "—")


@dp.message(Command("done"), IsAdmin())
async def done_req(m: Message, command: CommandObject, bot: Bot):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/done <id>")
    r = db.close_request(int(command.args))
    if r:
        await bot.send_message(r["user_id"], t(L(r["user_id"]), "req_done", title=r["title"]))
        await m.answer("OK")


# ---------- Premium (Telegram Stars) ----------
def _check_payment(uid: int, payload: str, currency: str, amount: int) -> int:
    return secure.check_premium_payment(uid, payload, currency, amount, cfg.plans())


@dp.pre_checkout_query()
async def pre_checkout(q: PreCheckoutQuery):
    try:
        _check_payment(q.from_user.id, q.invoice_payload, q.currency, q.total_amount)
    except ValueError as e:
        secure.event("bad_payment", actor=q.from_user.id, detail=f"precheckout:{e}", alert=True)
        return await q.answer(ok=False, error_message="To'lov ma'lumoti noto'g'ri / Неверные данные платежа")
    await q.answer(ok=True)


@dp.message(F.successful_payment)
async def paid(m: Message):
    sp = m.successful_payment
    try:
        days = _check_payment(m.from_user.id, sp.invoice_payload, sp.currency, sp.total_amount)
    except ValueError as e:
        secure.event("bad_payment", actor=m.from_user.id, detail=f"paid:{e}", alert=True)
        return
    if not db.pay_claim(sp.telegram_payment_charge_id, m.from_user.id, days, sp.total_amount):
        return                                         # takroriy yetkazib berish: premium ikki marta berilmaydi
    db.add_premium(m.from_user.id, days)
    secure.audit(m.from_user.id, "premium_paid", str(m.from_user.id), f"days={days} stars={sp.total_amount}")
    await m.answer(t(L(m.from_user.id), "premium_ok", days=days))


# ---------- v6.18: ruxsat etilgan to'g'ridan-to'g'ri video havola -> dublyaj ----------
async def _dub_from_link(m: Message, url: str, mode: str = "bg"):
    import linkdub
    lang = L(m.from_user.id)
    if not cfg.dub_allowed(m.from_user.id):
        return await m.answer(t(lang, "dub_closed"))
    if not pipeline.is_ready() and not cfg.is_admin(m.from_user.id):
        return await m.answer(t(lang, "fail"))
    import capacity
    try:
        capacity.check_accept(m.from_user.id)
    except capacity.DailyCapReached as e:
        return await m.answer(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    target = (cfg.dub_langs() or ["uz"])[0]
    wait = await m.answer("⏳ Havoladan yuklanmoqda…")
    try:
        r = await linkdub.fetch_and_queue(url, chat_id=m.chat.id, user_id=m.from_user.id, lang=lang, target=target, mode=mode, queue=queue,
                                          job_cls=Job, storage_dir=cfg.get("storage_dir"),
                                          max_minutes=0 if cfg.is_admin(m.from_user.id) else cfg.get_int("max_minutes", 10))
    except linkdub.LinkDubError as e:
        logging.warning("havoladan dublyaj rad etildi: %s", e)
        return await wait.edit_text("❌ " + str(e))
    except _cap().DailyCapReached as e:
        return await wait.edit_text(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    except Exception:  # noqa: BLE001
        logging.exception("havoladan dublyaj xatosi")
        return await wait.edit_text("❌ Havolani qayta ishlashda kutilmagan xato. Video faylni to'g'ridan-to'g'ri yuboring.")
    db.log_job(m.from_user.id)
    await wait.edit_text(t(lang, "queued", pos=queue.qsize()))


@dp.message(Command("ytdub"), StateFilter(None))
async def cmd_ytdub(m: Message):
    """v6.19: /ytdub <youtube havola> [own] [only]. Huquq darvozasi: Creative Commons yoki admin 'own' tasdig'i (ytdl.py)."""
    import ytdl
    lang = L(m.from_user.id)
    parts = (m.text or "").split()
    url = next((p for p in parts[1:] if URL_RE.match(p)), "")
    low = [p.lower() for p in parts[1:]]
    if not url:
        return await m.answer("Foydalanish: /ytdub <YouTube havola> [own] [only]\nown — video SIZGA tegishli ekanini tasdiqlaysiz (faqat admin). Aks holda faqat Creative Commons litsenziyali videolar.")
    if not cfg.dub_allowed(m.from_user.id):
        return await m.answer(t(lang, "dub_closed"))
    if (cfg.get("yt_enabled") or "1") == "0":
        return await m.answer("YouTube orqali yuklash admin tomonidan o'chirilgan. Video faylni yuboring.")
    if not pipeline.is_ready() and not cfg.is_admin(m.from_user.id):
        return await m.answer(t(lang, "fail"))
    import capacity
    try:
        capacity.check_accept(m.from_user.id)
    except capacity.DailyCapReached as e:
        return await m.answer(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    wait = await m.answer("⏳ YouTube tekshirilmoqda…")
    loop = asyncio.get_running_loop()
    last = {"txt": ""}

    def _progress(pct, speed, eta):
        txt = f"⬇️ Yuklanmoqda: {pct}%" if pct >= 0 else "⬇️ Yuklanmoqda…"
        if txt != last["txt"]:
            last["txt"] = txt
            asyncio.run_coroutine_threadsafe(wait.edit_text(txt), loop)
    try:
        r = await ytdl.fetch_and_queue(url, chat_id=m.chat.id, user_id=m.from_user.id, lang=lang, target=(cfg.dub_langs() or ["uz"])[0],
                                       mode="only" if "only" in low else "bg", queue=queue, job_cls=Job, storage_dir=cfg.get("storage_dir"),
                                       is_admin=cfg.is_admin(m.from_user.id), attested="own" in low,
                                       max_minutes=cfg.get_int("max_minutes", 10), progress=_progress)
    except ytdl.YtdlError as e:
        logging.warning("ytdub rad etildi [%s]: %s", e.code, e)
        return await wait.edit_text("❌ " + str(e))
    except _cap().DailyCapReached as e:
        return await wait.edit_text(t(lang, "user_busy" if getattr(e, "busy", False) else "cap_full", n=e.limit))
    except Exception:  # noqa: BLE001
        logging.exception("ytdub kutilmagan xato")
        return await wait.edit_text("❌ Kutilmagan xato. Video faylni to'g'ridan-to'g'ri yuboring.")
    db.log_job(m.from_user.id)
    logging.info("ytdub navbatga: id=%s asos=%s %.0fs", r["video_id"], r["basis"], r["duration"])
    await wait.edit_text(t(lang, "queued", pos=queue.qsize()))


@dp.message(Command("dublink"), StateFilter(None))
async def cmd_dublink(m: Message):
    parts = (m.text or "").split()
    urls = [p for p in parts[1:] if URL_RE.match(p)]
    if not urls:
        return await m.answer("Foydalanish: /dublink <to'g'ridan-to'g'ri .mp4 havola> [only]\nFaqat ruxsat etilgan manba (YouTube va himoyalangan saytlar qabul qilinmaydi).")
    await _dub_from_link(m, urls[0], "only" if "only" in [p.lower() for p in parts[1:]] else "bg")


# ---------- Havolalar ----------
@dp.message(StateFilter(None), F.text.regexp(URL_RE))
async def link(m: Message):
    lang = L(m.from_user.id)
    low = m.text.lower()
    if cfg.is_admin(m.from_user.id):  # admin qo'llab-quvvatlanadigan manba havolasini tashlasa — import rejasi
        import sources
        u = URL_RE.search(m.text).group(0)
        if sources.supported(u):
            from admin import import_start
            return await import_start(m, u)
    import linkdub
    if not cfg.is_admin(m.from_user.id) and linkdub.classify(URL_RE.search(m.text).group(0)) == "direct":
        return await _dub_from_link(m, URL_RE.search(m.text).group(0))
    import youtube          # v6.18: YouTube havolasi — taniladi, metadata ko'rsatiladi, aniq sabab aytiladi (yuklab OLINMAYDI)
    if youtube.is_youtube_url(m.text):
        _u, _vid = youtube.first_video(m.text)
        meta = await youtube.fetch_meta(_vid) if _vid else None
        logging.info("YouTube havola: id=%s holat=%s", _vid or "-", meta.status if meta else "bad_id")
        return await m.answer(youtube.reply_text(lang, meta, bad_id=not _vid))
    for key, name in BLOCKED.items():
        if key in low:
            return await m.answer(t(lang, "link_blocked", site=name))
    await m.answer(t(lang, "link_other"))


# ---------- v6.7: majburiy obuna (bir nechta kanal) ----------
import forcesub  # noqa: E402
from forcesub_bot import ForceSubMiddleware, keyboard as _fs_kb, router as fsub_router  # noqa: E402

from aiogram import BaseMiddleware  # noqa: E402


class FloodMiddleware(BaseMiddleware):
    """v6.21: foydalanuvchi bo'yicha xabar/tugma tezligi chegarasi (admin istisno). Oshsa — jim e'tiborsiz qoldiriladi, hodisa yoziladi."""

    async def __call__(self, handler, event, data):
        u = getattr(event, "from_user", None)
        if u is not None and not cfg.is_admin(u.id):
            ok, _ = secure.hit("bot", u.id, secure.setting("bot_rl_per_min"))
            if not ok:
                ok2, _ = secure.hit("bot_flood_log", u.id, 1, 300)
                if ok2:
                    secure.event("bot_flood", actor=u.id, detail="xabar tezligi oshdi")
                return None
        return await handler(event, data)


dp.message.outer_middleware(FloodMiddleware())
dp.callback_query.outer_middleware(FloodMiddleware())


async def _notify_admins(text: str):
    for a in sorted(cfg.admins()):
        try:
            await runner.bot.send_message(a, text)
        except Exception:  # noqa: BLE001
            pass


secure.set_notifier(_notify_admins)
dp.message.outer_middleware(ForceSubMiddleware())
dp.callback_query.outer_middleware(ForceSubMiddleware())
dp.include_router(fsub_router)


@dp.callback_query(F.data == "fsub:check")
async def fsub_check(c: CallbackQuery, bot: Bot):
    """«Obunani tekshirish»: keshni chetlab o'tib qayta tekshiradi; a'zo bo'lsa darrov ruxsat va bosh menyu."""
    miss = await forcesub.missing(bot, c.from_user.id, fresh=True)
    if miss:
        text, rows = forcesub.prompt(miss)
        await c.answer("Hali hammasiga a'zo emassiz: " + ", ".join(x["title"] for x in miss)[:150], show_alert=True)
        try:
            await c.message.edit_text(text, reply_markup=_fs_kb(rows))
        except Exception:  # noqa: BLE001  (matn o'zgarmagan bo'lsa Telegram xato beradi)
            pass
        return
    await c.answer("✅ Obuna tasdiqlandi")
    try:
        await c.message.delete()
    except Exception:  # noqa: BLE001
        pass
    uid = c.from_user.id
    db.ensure_user(uid)
    if db.get_lang(uid):
        lang = L(uid)
        ikb = start_inline_kb(lang, uid)
        if ikb:
            await bot.send_message(uid, t(lang, "menu_ready"), reply_markup=menu(lang, uid))
            await bot.send_message(uid, welcome_text(lang), reply_markup=ikb)
        else:
            await bot.send_message(uid, welcome_text(lang), reply_markup=menu(lang, uid))
    else:
        await bot.send_message(uid, t("uz", "choose_lang"), reply_markup=lang_kb())


dp.include_router(admin_router)
dp.include_router(tts_admin_router)
from adminreview_bot import router as adminreview_router  # noqa: E402
dp.include_router(adminreview_router)


async def _fix_library_startup():
    """Eski qism/dublyajlarni (moov oxirida bo'lganlarini) fonda tuzatadi: 00:00 va sekin yuklanish."""
    await asyncio.sleep(20)
    try:
        st = await asyncio.to_thread(webvideo.fix_library, db)
        logging.info("webvideo: kutubxona tekshirildi %s", st)
    except Exception:
        logging.exception("webvideo kutubxona tuzatish xatosi")
    # Fayli yo'qolgan (masalan, Volume yo'q joyda qayta ishga tushgan) qismlarni zaxira kanaldan tiklash
    try:
        r = await library.restore_missing(runner.bot)
        if any(r.values()):
            logging.info("zaxiradan tiklash: %s", r)
    except Exception:
        logging.exception("zaxiradan tiklash xatosi")
    try:   # zaxira kanalga yuborilmay qolgan qismlarni qayta urinish
        r = await library.retry_backups(runner.bot)
        if any(r.values()):
            logging.info("zaxira qayta urinish: %s", r)
    except Exception:
        logging.exception("zaxira qayta urinish xatosi")
    # Tugamagan manba importlarini (Railway qayta ishga tushgandan keyin) faqat shu qismlar bo'yicha davom ettirish
    try:
        import importer
        r = await importer.resume(runner.bot)
        if r:
            logging.info("import tiklandi: %s", r)
    except Exception:
        logging.exception("import tiklash xatosi")


@dp.message(Command("fixvideos"), IsAdmin())
async def cmd_fixvideos(m: Message):
    await m.answer("⏳ Barcha qism va dublyajlar Mini App uchun tekshirilmoqda (faststart + davomiylik)...")
    st = await asyncio.to_thread(webvideo.fix_library, db)
    await m.answer("✅ Tayyor: tekshirildi {checked}, tuzatildi {remux}, qayta kodlandi {transcode}, "
                   "avvaldan yaxshi {ok}, fayl yo'q {missing}, xato {failed}".format(**st))


async def backup_db_loop(bot: Bot):
    while True:
        await asyncio.sleep(6 * 3600)
        if runner.parse_chat_id(cfg.get("backup_channel_id")) is not None:
            await runner.send_db_backup(bot)


# ---------- Navbat ishchisi ----------
DL_TRIES = 3


async def download_with_retry(bot: Bot, job: Job, dest: str) -> bool:
    """aiogram'ning standart yuklash timeouti BUTUN yuklash uchun 30 s: sekin tarmoqda TimeoutError berardi.
    Bu yerda 15 daqiqa va 3 urinish. False = Telegram serveri faylni bermadi (odatda >20 MB, o'z Bot API serveri yo'q)."""
    last: Exception | None = None
    for n in range(1, DL_TRIES + 1):
        try:
            await bot.download(job.file_id, destination=dest, timeout=900)
            return True
        except TelegramBadRequest:
            return False
        except (asyncio.TimeoutError, TimeoutError, TelegramNetworkError, OSError) as e:
            last = e
            logging.warning("download urinish %d/%d: %s: %s", n, DL_TRIES, type(e).__name__, e)
            if n < DL_TRIES:
                try:
                    await bot.send_message(job.chat_id, t(job.lang, "dl_retry", n=n + 1, max=DL_TRIES))
                except Exception:
                    pass
                await asyncio.sleep(3 * n)
    raise RuntimeError(f"Telegramdan yuklab bo'lmadi: {type(last).__name__}") from last


async def worker(bot: Bot, n: int = 0):
    loop = asyncio.get_running_loop()
    import capacity
    while True:
        # dinamik parallellik: RAM/CPU tanqis bo'lsa yuqori raqamli ishchilar yangi job olmaydi (1-ishchi doim ishlaydi)
        while n >= await asyncio.to_thread(capacity.allowed_workers, jobs.worker_count(cfg.get("dub_workers"))):
            await asyncio.sleep(5)
        job: Job = await queue.get()
        tmp = tempfile.mkdtemp(prefix=f"dubzo_u{int(job.user_id) % 10**9}_")      # v6.21: har foydalanuvchi/job uchun alohida vaqtinchalik papka
        status_msg = None
        tkey = jobs.tracker.start(job, n)
        ok, err = False, ""
        state, oc = "done", {}          # v6.17: done | partial (failed -> istisno)
        try:
            if not job.series_id:
                status_msg = await bot.send_message(job.chat_id, t(job.lang, "working"))
            src = str(Path(tmp) / "in.mp4")
            if job.local_path:  # web orqali yuklangan (Telegram chegarasiz)
                await asyncio.to_thread(shutil.copyfile, job.local_path, src)   # ko'chirmaymiz: restartdan keyin ham manba qoladi (job tugagach o'chadi)
            else:
                try:
                    got = await download_with_retry(bot, job, src)
                except RuntimeError:
                    got = None
                if got is not True:
                    try:
                        await bot.send_message(job.chat_id, t(job.lang, "too_big" if got is False else "dl_fail"))
                    except Exception:
                        logging.exception("download msg send failed")
                    continue
            try:                                              # v6.21: haqiqiy fayl formati (bayt imzosi) — kengaytma/MIME ga ishonilmaydi
                await asyncio.to_thread(secure.sniff_media, src)
            except ValueError as _se:
                secure.event("bad_media", actor=job.user_id, detail=str(_se))
                try:
                    await bot.send_message(job.chat_id, t(job.lang, "bad_media"))
                except Exception:
                    pass
                continue
            if job.mode != "raw" and not job.series_id:
                botads.fire(bot, job.user_id, "pre", chat_id=job.chat_id)      # v6.21: tarjima oldidan reklama — fon rejimida, pipeline'ni kutdirmaydi
            if job.mode == "raw":
                out = src
            else:
                out = str(Path(tmp) / "out.mp4")
                async def _upd(st: str):
                    if status_msg:
                        try:
                            await status_msg.edit_text(t(job.lang, f"stage_{st}"))
                        except Exception:
                            pass

                def on_stage(st: str):
                    jobs.tracker.stage(tkey, st)
                    queue.set_stage(getattr(job, "jid", 0), st)
                    if status_msg:
                        loop.call_soon_threadsafe(lambda s=st: asyncio.create_task(_upd(s)))

                await asyncio.to_thread(
                    pipeline.dub, src, out, job.target, job.mode, str(Path(tmp) / "w"), on_stage=on_stage,
                    voice_scope=(f"series:{job.series_id}" if job.series_id else ""), episode=int(getattr(job, "ep", 0) or 0),
                    job_id=int(getattr(job, "jid", 0) or 0),
                )
            if job.mode != "raw":
                # v6.17: ASL VIDEO HECH QACHON dublyaj sifatida yuborilmaydi. Yuborish faqat job natijasi (outcome.json: done/partial),
                # fayl yo'li/hajmi/SHA-256 mosligi va "fayl asl video emas" tekshiruvidan keyin.
                import finalcheck
                import qc as _qc
                if os.path.realpath(out) == os.path.realpath(src):
                    raise _qc.QualityFailure("final fayl yo'li asl video yo'li bilan bir xil")
                state, why, oc = await asyncio.to_thread(finalcheck.gate_for_send, src, out, str(Path(tmp) / "w"))
                if state == "failed":
                    raise _qc.QualityFailure(why)
            if job.mode != "raw" and cfg.get("qc_enabled") != "0":
                import qc                    # sifat nazorati: sifatsiz natija katalogga qo'yilmaydi (faststart store_episode'da ta'minlanadi)
                rep = await asyncio.to_thread(qc.check, src, out, require_faststart=False)
                jobs.tracker.stage(tkey, "qc")
                if not rep.ok:
                    raise qc.QualityFailure(rep.text())
                logging.info("QC OK: %s", rep.metrics)
            if state == "partial":
                # QISMAN natija to'liq tayyor deb ko'rsatilmaydi: katalogga/Mini App'ga qo'yilmaydi; foydalanuvchiga aniq xabar; video faqat admin'ga
                info = {"dubbed": oc.get("dubbed", 0), "dialogs": oc.get("dialogs", 0)}
                if cfg.is_admin(job.user_id):
                    chat_file = await asyncio.to_thread(pipeline.shrink, out)
                    await bot.send_video(job.chat_id, FSInputFile(chat_file), protect_content=True, caption=t(job.lang, "partial_caption", **info))
                    rep = tts_bridge.read_report(Path(tmp) / "w")
                    if rep:
                        await bot.send_message(job.chat_id, rep)
                else:
                    await bot.send_message(job.chat_id, t(job.lang, "partial_notice", **info))
                if status_msg:
                    try:
                        await status_msg.delete()
                    except Exception:
                        pass
                err = "PARTIAL: " + f"{info['dubbed']}/{info['dialogs']} dialog dublyaj qilindi"
            elif job.series_id:
                await library.store_episode(bot, out, job)
                rep = tts_bridge.read_report(Path(tmp) / "w") if job.mode != "raw" else ""
                await bot.send_message(job.chat_id, f"✅ №{job.series_id} · {job.ep}-qism · {job.target} saqlandi"
                                       + (f"\n\n{rep}" if rep else ""))
            else:
                dub_id = await library.store_dub(out, job)      # Mini App uchun ASL sifatda (faststart bilan)
                app_url = cfg.webapp_url()
                kb = None
                if app_url:
                    kb = InlineKeyboardMarkup(inline_keyboard=[[
                        InlineKeyboardButton(
                            text=t(job.lang, "watch_app"),
                            web_app=WebAppInfo(url=f"{app_url}?dub={dub_id}"),
                        )
                    ]])
                # Siyosat: oddiy foydalanuvchi videoni FAQAT Mini App'da ko'radi; admin ikkala tomonda ham oladi.
                to_chat = (not app_url) or cfg.is_admin(job.user_id) or cfg.get("video_delivery") == "both"
                caption = t(job.lang, "done", lang=t(job.lang, "lang_" + job.target))
                if to_chat:
                    chat_file = await asyncio.to_thread(pipeline.shrink, out)
                    await bot.send_video(job.chat_id, FSInputFile(chat_file), protect_content=True,
                                         caption=caption, reply_markup=kb)
                else:
                    await bot.send_message(job.chat_id, caption, reply_markup=kb)
                if not job.series_id:
                    botads.fire(bot, job.user_id, "post", chat_id=job.chat_id)  # v6.21: tarjima tugagach reklama (fon rejimi)
                if cfg.is_admin(job.user_id):
                    rep = tts_bridge.read_report(Path(tmp) / "w")
                    if rep:
                        await bot.send_message(job.chat_id, rep)
                if status_msg:
                    try:
                        await status_msg.delete()
                    except Exception:
                        pass
            ok = True
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if type(e).__name__ == "WaitingAdminReview":      # v6.13: xato emas — admin tasdig'i kutilmoqda (boshqa spikerlar tayyor)
                logging.info("job %s WAITING_ADMIN_REVIEW: %s", getattr(job, "jid", 0), e)
                try:
                    import adminreview_bot
                    await adminreview_bot.notify(bot, list(getattr(e, "review_ids", []) or []), job)
                    await bot.send_message(job.chat_id, "⏳ Video admin tasdig'ini kutmoqda (noaniq ovoz/til). Tasdiqlangach avtomatik davom etadi.")
                except Exception:
                    logging.exception("admin tekshiruvi xabari yuborilmadi")
                continue
            logging.exception("job failed")
            msg = t(job.lang, "fail_quality" if type(e).__name__ in ("QualityFailure", "WaitingAdminReview") else "fail")
            if cfg.is_admin(job.user_id):
                detail = f"{type(e).__name__}: {e}".strip(": ")
                msg += f"\n\nℹ️ {detail[:300]}"
            try:
                await bot.send_message(job.chat_id, msg)
            except Exception:
                logging.exception("error notify failed")
        finally:
            stages = jobs.tracker.finish(tkey, ok, err)
            try:    # DBdagi job holati: done / qayta urinish / failed + bosqich vaqtlari (/perf)
                await queue.finish(job, ok, err, stages, outcome=state if ok else "done")
            except Exception:
                logging.exception("job holatini saqlab bo'lmadi")
            shutil.rmtree(tmp, ignore_errors=True)
            queue.task_done()


async def main():
    _have = [n for n in ("finalcheck", "subflow", "dialogue", "dubflow", "youtube", "ytdl", "perf", "secure", "botads", "voiceassign") if (Path(__file__).parent / (n + ".py")).exists()]
    logging.info("DUBZO v%s ishga tushdi (modullar: %s; yo'q: %s)", cfg.VERSION, ",".join(_have), ",".join(sorted({"finalcheck", "subflow", "dialogue", "dubflow", "youtube", "ytdl", "perf", "secure", "botads", "voiceassign"} - set(_have))) or "-")
    api_url = cfg.get("bot_api_url")
    session = (AiohttpSession(api=TelegramAPIServer.from_base(api_url), timeout=300) if api_url
               else AiohttpSession(timeout=300))   # katta videoni backup kanalga yuborishda 60 s yetmaydi
    bot = Bot(cfg.TOKEN, session=session)
    runner.bot = bot
    port = cfg.get_int("port", 8000)
    server = uvicorn.Server(uvicorn.Config(api.app, host="0.0.0.0", port=port,
                                           log_level="warning"))
    server_task = asyncio.create_task(server.serve())
    await asyncio.sleep(2)  # server ko'tarilsin (webhook/tunnel tekshiruvi uchun)
    if server_task.done():
        exc = server_task.exception()
        logging.error("❌ Port %s band (ehtimol botning boshqa nusxasi ishlayapti). `bash run.sh` dan foydalaning.", port)
        raise SystemExit(1) from exc
    if cfg.webapp_url():
        try:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Dubzo", web_app=WebAppInfo(url=cfg.webapp_url())))
        except Exception:
            logging.exception("menu button")
    else:
        await tunnel.ensure_running(bot, port)
    try:   # Railway qayta ishga tushganda yarim qolgan joblarni tiklash
        r = await runner.queue.restore()
        if r["restored"] or r["failed"]:
            logging.info("dublyaj navbati tiklandi: %s", r)
    except Exception:
        logging.exception("navbatni tiklash xatosi")
    n_workers = jobs.worker_count(cfg.get("dub_workers"))
    for i in range(n_workers):
        asyncio.create_task(worker(bot, i))
    logging.info("Ishchilar soni: %d (bir vaqtda %d video)", n_workers, n_workers)
    asyncio.create_task(backup_db_loop(bot))
    import adminreview_bot
    asyncio.create_task(adminreview_bot.sweeper(queue))
    asyncio.create_task(_fix_library_startup())
    await runner.autostart()
    stop_event = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop_event.set)
        except NotImplementedError:
            pass
    try:
        await stop_event.wait()
    finally:
        await tunnel.stop()
        server.should_exit = True


if __name__ == "__main__":
    asyncio.run(main())
