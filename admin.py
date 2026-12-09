"""Admin panel va buyruqlar: boshqaruv paneli, sozlamalar, dublyaj, tariflar, webhook, statistika."""
import html
import logging
import re
from contextlib import suppress
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command, CommandObject, Filter
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, MenuButtonDefault, MenuButtonWebApp, Message, WebAppInfo

import cloud_dub
import config as cfg
import db
import pipeline
import runner
import tunnel
from i18n import t

router = Router()


class IsAdmin(Filter):
    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return bool(event.from_user) and cfg.is_admin(event.from_user.id)


router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())


class AdminState(StatesGroup):
    editing = State()
    editing_series = State()
    editing_poster = State()
    adding_category = State()


HELP = """🛠 Admin buyruqlari

/admin (/panel) — interaktiv boshqaruv paneli
/settings — joriy sozlamalar
/set KALIT QIYMAT — o'zgartirish (/set groq_api_key gsk_...)
/unset KALIT — bazadagi qiymatni o'chirish (env'ga qaytadi)

/plans — tariflar
/plan NOM KUN STARS — tarif qo'shish/yangilash (/plan week 7 100)
/delplan NOM

/grant ID KUN — premium berish
/revoke ID — premiumni olib tashlash
/addadmin ID, /deladmin ID

/mode polling | webhook | auto — bot rejimi (yoki /admin → 🌐 Webhook / Polling)
/webhook — holat
/webhook set [https://manzil] — webhook o'rnatish
/webhook delete — polling'ga qaytish

🎭 Personajlar ovozi (ElevenLabs):
/set el_voices_male ID1,ID2,ID3 — erkak personajlar ovozlari
/set el_voices_female ID1,ID2 — ayol personajlar ovozlari
🔊 TTS provayderlari (VoiceLab/Gapi/ElevenLabs/Edge): /tts · /ttsvoices · /ttsvoice · /ttsbind · /ttstest · /ttsstats
🔑 Kalitlar va sozlamalar chatdan: /setkey · /importkeys (.env qatorlari: kalit + WEBAPP_URL, BG_LEVEL...) · /delkey · /keys
/set dub_access admin|all — dublyaj bo'limi: faqat admin (standart) yoki hamma
/set max_speakers 6 — bir videodagi ovozlar soni
/set el_clone 0|1 — personaj ovozini klonlash
/set dub_langs uz — foydalanuvchi dublyaj tillari (uz yoki uz,ru)

/newseries, /series, /delseries ID, /delepisode ID
/backup, /requests, /done ID, /stats"""


def _panel_kb() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="📊 Statistika", callback_data="adm:stats"),
         InlineKeyboardButton(text="🎙 Dublyaj & Tarjima", callback_data="adm:dub")],
        [InlineKeyboardButton(text="📝 Start xabari", callback_data="adm:welcome"),
         InlineKeyboardButton(text="📱 Mini App URL", callback_data="adm:app")],
        [InlineKeyboardButton(text="⚙️ Sozlamalar", callback_data="adm:settings"),
         InlineKeyboardButton(text="💾 Backup", callback_data="adm:backup")],
        [InlineKeyboardButton(text="📺 Seriallar", callback_data="adm:series"),
         InlineKeyboardButton(text="📁 Kategoriyalar", callback_data="adm:cats")],
        [InlineKeyboardButton(text="🎞 So'rovlar", callback_data="adm:reqs"),
         InlineKeyboardButton(text="⭐ Tariflar", callback_data="adm:plans")],
        [InlineKeyboardButton(text="🌐 Webhook / Polling", callback_data="adm:hook"),
         InlineKeyboardButton(text="📖 Buyruqlar", callback_data="adm:help")],
        [InlineKeyboardButton(text="🔊 TTS provayderlari", callback_data="tts:home")],
    ]
    if cfg.webapp_url():
        rows.append([InlineKeyboardButton(text="📱 Web Admin Panel", web_app=WebAppInfo(url=cfg.webapp_url()))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _back_kb(extra: list[list[InlineKeyboardButton]] | None = None) -> InlineKeyboardMarkup:
    rows = list(extra or [])
    rows.append([InlineKeyboardButton(text="⬅️ Asosiy panel", callback_data="adm:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _home_text() -> str:
    s = db.stats()
    backend = pipeline.select_backend()
    ready = "✅ Tayyor" if pipeline.is_ready() else "❌ Kalit/kutubxona yo'q"
    groq_st = "✅ ulangan" if cfg.get("groq_api_key") else "❌ kiritilmagan"
    llm = cfg.get("groq_llm_model") or "openai/gpt-oss-120b"
    app_url = cfg.webapp_url() or "❌ kiritilmagan"
    return (
        "🛠 <b>Dubzo Admin Paneli</b>\n\n"
        f"🎙 Dublyaj: <b>{backend}</b> ({ready})\n"
        f"🔑 Groq API: {groq_st}\n"
        f"🧠 Tarjima LLM: <code>{llm}</code>\n"
        f"📱 Mini App: <code>{app_url}</code>\n"
        f"🌐 Rejim: <b>{runner.current_mode()}</b> (tanlov: {cfg.get('mode') or 'auto'})\n"
        f"📥 Navbat: <b>{runner.queue.qsize()}</b> | Bugun: <b>{s['jobs_today']}</b>\n"
        f"👥 Foydalanuvchilar: <b>{s['users']}</b> (⭐ {s['premium']})\n"
        f"🎞 Ochiq so'rovlar: <b>{s['open_requests']}</b> | 📺 Seriallar: <b>{s['series']}</b>"
    )


def _dub_text() -> str:
    el_st = cfg.mask_value("elevenlabs_api_key", cfg.get("elevenlabs_api_key"))
    return (
        "🎙 <b>Dublyaj va tarjima sozlamalari</b>\n\n"
        f"Rejim (<code>dub_backend</code>): <b>{cfg.get('dub_backend')}</b> → faol: <b>{pipeline.select_backend()}</b>\n"
        f"Groq Whisper (<code>groq_model</code>): <code>{cfg.get('groq_model')}</code>\n"
        f"Tarjima LLM (<code>groq_llm_model</code>): <code>{cfg.get('groq_llm_model')}</code>\n"
        f"Groq API kalit: <code>{cfg.mask_value('groq_api_key', cfg.get('groq_api_key'))}</code>\n"
        f"Ovoz klonlash (ElevenLabs <code>{cfg.get('elevenlabs_model') or 'eleven_v3'}</code>): <code>{el_st}</code>\n"
        f"Azure kalit: <code>{cfg.mask_value('azure_translator_key', cfg.get('azure_translator_key'))}</code>\n\n"
        "🎭 <b>Personajlar ovozi</b>\n"
        f"Alohida ovozlar soni (<code>max_speakers</code>): <b>{cfg.get_int('max_speakers', 6)}</b>\n"
        f"Erkak ovozlar (<code>el_voices_male</code>): <b>{len(cfg.voice_ids('el_voices_male'))}</b> ta\n"
        f"Ayol ovozlar (<code>el_voices_female</code>): <b>{len(cfg.voice_ids('el_voices_female'))}</b> ta\n"
        f"Klonlash (<code>el_clone</code>): <b>{cfg.get('el_clone')}</b>\n"
        f"Dublyaj tillari (<code>dub_langs</code>): <b>{', '.join(cfg.dub_langs())}</b>\n\n"
        "Kalit kiritish uchun:\n<code>/set groq_api_key KALIT</code>\n"
        "Ovoz klonlash uchun:\n<code>/set elevenlabs_api_key KALIT</code>\n"
        "Tayyor ovozlar (cast):\n<code>/set el_voices_male ID1,ID2,ID3</code>\n"
        "<code>/set el_voices_female ID1,ID2</code>"
    )


def _dub_kb() -> InlineKeyboardMarkup:
    cur_b = (cfg.get("dub_backend") or "auto").lower()
    cur_llm = (cfg.get("groq_llm_model") or "openai/gpt-oss-120b").lower()
    cur_stt = (cfg.get("groq_model") or "whisper-large-v3-turbo").lower()
    return _back_kb([
        [
            InlineKeyboardButton(text=("• " if cur_b == "auto" else "") + "auto", callback_data="adm:set:dub_backend:auto"),
            InlineKeyboardButton(text=("• " if cur_b == "cloud" else "") + "cloud", callback_data="adm:set:dub_backend:cloud"),
            InlineKeyboardButton(text=("• " if cur_b == "local" else "") + "local", callback_data="adm:set:dub_backend:local"),
        ],
        [
            InlineKeyboardButton(text=("• " if "turbo" in cur_stt else "") + "whisper-turbo", callback_data="adm:set:groq_model:whisper-large-v3-turbo"),
            InlineKeyboardButton(text=("• " if cur_stt == "whisper-large-v3" else "") + "whisper-v3", callback_data="adm:set:groq_model:whisper-large-v3"),
        ],
        [
            InlineKeyboardButton(text=("• " if "120b" in cur_llm else "") + "GPT-OSS 120B", callback_data="adm:set:groq_llm_model:openai/gpt-oss-120b"),
            InlineKeyboardButton(text=("• " if "20b" in cur_llm else "") + "20B", callback_data="adm:set:groq_llm_model:openai/gpt-oss-20b"),
            InlineKeyboardButton(text=("• " if cur_llm == "off" else "") + "LLM off", callback_data="adm:set:groq_llm_model:off"),
        ],
        [
            InlineKeyboardButton(text="🎭 ElevenLabs kalit kiritish", callback_data="adm:edit:elevenlabs_api_key"),
        ],
        [
            InlineKeyboardButton(text="👨 Erkak ovozlar (ID)", callback_data="adm:edit:el_voices_male"),
            InlineKeyboardButton(text="👩 Ayol ovozlar (ID)", callback_data="adm:edit:el_voices_female"),
        ],
        [
            InlineKeyboardButton(text=(("• " if cfg.get_int("max_speakers", 6) == n else "") + f"{n} ovoz"),
                                 callback_data=f"adm:set:max_speakers:{n}")
            for n in (4, 6, 8)
        ],
        [
            InlineKeyboardButton(text=("• " if (cfg.get("el_clone") or "1") not in ("0", "off") else "") + "Klonlash ON",
                                 callback_data="adm:set:el_clone:1"),
            InlineKeyboardButton(text=("• " if (cfg.get("el_clone") or "1") in ("0", "off") else "") + "Klonlash OFF",
                                 callback_data="adm:set:el_clone:0"),
        ],
    ])


def _welcome_text() -> str:
    uz = cfg.get("welcome_uz") or t("uz", "welcome")
    ru = cfg.get("welcome_ru") or t("ru", "welcome")
    return (
        "📝 <b>/start xabarlari</b>\n\n"
        f"🇺🇿 <b>O'zbekcha:</b>\n{uz}\n\n"
        f"🇷🇺 <b>Ruscha:</b>\n{ru}"
    )


def _welcome_kb() -> InlineKeyboardMarkup:
    return _back_kb([
        [InlineKeyboardButton(text="✏️ O'zbekcha tahrirlash", callback_data="adm:edit:welcome_uz"),
         InlineKeyboardButton(text="✏️ Ruscha tahrirlash", callback_data="adm:edit:welcome_ru")],
        [InlineKeyboardButton(text="♻️ Standart (UZ)", callback_data="adm:unset:welcome_uz"),
         InlineKeyboardButton(text="♻️ Standart (RU)", callback_data="adm:unset:welcome_ru")],
    ])


def _app_text() -> str:
    manual = cfg.manual_webapp_url()
    auto = cfg.auto_webapp_url()
    url = cfg.webapp_url()
    st = tunnel.status()
    if manual:
        src = "🔧 Qo'lda/platforma orqali"
    elif auto:
        src = f"🟢 Avto-tunnel ({st.get('provider') or 'tunnel'})"
    elif st.get("error"):
        src = f"⚠️ Xato: {st['error']}"
    else:
        src = "⏳ Avto-tunnel ishga tushmoqda..."
    return (
        "📱 <b>Mini App sozlamalari</b>\n\n"
        f"Joriy manzil: <code>{url or 'kiritilmagan'}</code>\n"
        f"Manba: {src}\n\n"
        "ℹ️ Agar qo'lda URL kiritilmasa, bot <code>cloudflared</code> (yoki <code>ssh</code>) orqali "
        "https:// manzilni avtomatik yaratadi va menyuga ulaydi."
    )


def _app_kb() -> InlineKeyboardMarkup:
    return _back_kb([
        [InlineKeyboardButton(text="🔄 Avto-URL yangilash", callback_data="adm:tunnel_refresh")],
        [InlineKeyboardButton(text="✏️ Mini App URL kiritish", callback_data="adm:edit:webapp_url")],
        [InlineKeyboardButton(text="🗑 Qo'lda URL ni o'chirish", callback_data="adm:unset:webapp_url")],
    ])


async def _hook_text(note: str = "") -> str:
    h = await runner.hook_info()
    active = h["active"]
    sel = h["setting"]
    txt = (
        "🌐 <b>Bot rejimi: Webhook yoki Polling</b>\n\n"
        f"Hozir ishlayapti: <b>{'🌐 webhook' if active == 'webhook' else '📡 polling'}</b>\n"
        f"Tanlov (qayta ishga tushganda ham): <b>{sel}</b>\n"
        f"public_url: <code>{html.escape(h['public_url'] or '—')}</code>\n"
        f"Telegram webhook: <code>{html.escape(h['webhook'] or '—')}</code>\n"
        f"Kutilayotgan: {h['pending']}\n"
        f"Oxirgi xato: {html.escape(h['error'] or '—')}\n\n"
        "📡 <b>Polling</b> — bot Telegram'dan o'zi so'raydi. Manzil kerak emas (Termux, uy kompyuteri uchun qulay).\n"
        "🌐 <b>Webhook</b> — Telegram serverga o'zi yuboradi: tezroq, lekin doimiy https manzil kerak "
        "(Render, Railway, Fly, o'z domeningiz). Avto-tunnel manzili vaqtinchalik — u bilan polling afzal.\n"
        "♻️ <b>Avto</b> — manzil bo'lsa webhook, bo'lmasa polling."
    )
    if note:
        txt = f"{html.escape(note)}\n\n" + txt
    return txt


def _hook_kb() -> InlineKeyboardMarkup:
    sel = (cfg.get("mode") or "auto").lower()
    mark = lambda m, label: ("• " if sel == m else "") + label
    return _back_kb([
        [InlineKeyboardButton(text=mark("polling", "📡 Polling"), callback_data="adm:mode:polling"),
         InlineKeyboardButton(text=mark("webhook", "🌐 Webhook"), callback_data="adm:mode:webhook"),
         InlineKeyboardButton(text=mark("auto", "♻️ Avto"), callback_data="adm:mode:auto")],
        [InlineKeyboardButton(text="✏️ Webhook manzilini kiritish", callback_data="adm:edit:public_url")],
        [InlineKeyboardButton(text="🔄 Yangilash", callback_data="adm:hook")],
    ])


async def _edit_panel(c: CallbackQuery, text: str, kb: InlineKeyboardMarkup):
    try:
        await c.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except TelegramBadRequest:
        pass


def _backup_text() -> str:
    ch = cfg.get("backup_channel_id") or "❌ kiritilmagan"
    return (
        "💾 <b>Backup sozlamalari</b>\n\n"
        f"Backup kanal (<code>backup_channel_id</code>): <code>{html.escape(str(ch))}</code>\n\n"
        "• Yangi serial qismlari va har 6 soatda DB nusxasi shu kanalga yuboriladi.\n"
        "• Kanal ID (masalan <code>-1001234567890</code>) yoki <code>@username</code> kiriting (bot kanalda admin bo'lishi kerak)."
    )


def _backup_kb() -> InlineKeyboardMarkup:
    return _back_kb([
        [InlineKeyboardButton(text="📤 Hozir DB Backup olish", callback_data="adm:backup_now")],
        [InlineKeyboardButton(text="✏️ Backup kanal kiritish", callback_data="adm:edit:backup_channel_id")],
        [InlineKeyboardButton(text="🗑 Kanalni o'chirish", callback_data="adm:unset:backup_channel_id")],
    ])


def _series_list_view() -> tuple[str, InlineKeyboardMarkup]:
    rows = db.list_series()
    if not rows:
        return "📺 <b>Seriallar</b>\n\nHozircha serial yo'q. /newseries orqali qo'shing.", _back_kb()
    lines = [
        f"№{s['id']} <b>{html.escape(s['title_uz'])}</b> [{html.escape(s['category'] or s['genre'] or '—')}] — {s['cnt']}/{s['total_eps']}"
        for s in rows[:20]
    ]
    btns = [
        [InlineKeyboardButton(text=f"✏️ №{s['id']} {s['title_uz'][:24]}", callback_data=f"adm:ser:{s['id']}")]
        for s in rows[:10]
    ]
    return "📺 <b>Seriallar</b>\n\n" + "\n".join(lines), _back_kb(btns)


def _series_one_view(sid: int) -> tuple[str, InlineKeyboardMarkup]:
    s = db.get_series(sid)
    if not s:
        return "Serial topilmadi.", _back_kb([[InlineKeyboardButton(text="📺 Seriallar", callback_data="adm:series")]])
    eps = db.episodes_of(sid)
    ep_txt = ", ".join(f"{e['ep']}({e['lang']})" for e in eps[:20]) or "yo'q"
    poster_ok = "✅ bor" if (s["poster"] and Path(s["poster"]).is_file()) else "❌ yo'q"
    txt = (
        f"📺 <b>№{sid} {html.escape(s['title_uz'])}</b> / {html.escape(s['title_ru'])}\n"
        f"Kategoriya: <code>{html.escape(s['category'] or '—')}</code> | Janr: <code>{html.escape(s['genre'] or '—')}</code>\n"
        f"Qismlar: {len(eps)} / {s['total_eps']} ({ep_txt})\n"
        f"Rasm (poster): {poster_ok}\n"
        f"Tavsif (UZ): {html.escape((s['desc_uz'] or '—')[:120])}\n"
        f"Tavsif (RU): {html.escape((s['desc_ru'] or '—')[:120])}"
    )
    kb = _back_kb([
        [InlineKeyboardButton(text="✏️ Tavsif (UZ)", callback_data=f"adm:ser_edit:{sid}:desc_uz"),
         InlineKeyboardButton(text="✏️ Tavsif (RU)", callback_data=f"adm:ser_edit:{sid}:desc_ru")],
        [InlineKeyboardButton(text="🏷 Kategoriya", callback_data=f"adm:ser_edit:{sid}:category"),
         InlineKeyboardButton(text="🖼 Rasm qo'shish", callback_data=f"adm:ser_poster:{sid}")],
        [InlineKeyboardButton(text="🗑 Serialni o'chirish", callback_data=f"adm:ser_del:{sid}")],
        [InlineKeyboardButton(text="⬅️ Seriallar", callback_data="adm:series")],
    ])
    return txt, kb


def _cats_view() -> tuple[str, InlineKeyboardMarkup]:
    cats = db.list_categories()
    lines = "\n".join(f"• {html.escape(c['name_uz'])} / {html.escape(c['name_ru'])}" for c in cats) or "Kategoriyalar yo'q."
    btns = [[InlineKeyboardButton(text="➕ Kategoriya qo'shish", callback_data="adm:cat_add")]]
    for c in cats[:10]:
        btns.append([InlineKeyboardButton(text=f"🗑 {c['name_uz']}", callback_data=f"adm:cat_del:{c['id']}")])
    return f"📁 <b>Kategoriyalar</b>\n\n{lines}", _back_kb(btns)


@router.message(Command("admin", "panel", "help"))
async def admin_help(m: Message):
    await m.answer(_home_text(), reply_markup=_panel_kb(), parse_mode="HTML")


@router.message(Command("cancel"))
async def admin_cancel(m: Message, state: FSMContext):
    await state.clear()
    await m.answer("Bekor qilindi.", reply_markup=_panel_kb())


@router.message(AdminState.editing_series, F.text)
async def admin_save_series_edit(m: Message, state: FSMContext):
    data = await state.get_data()
    sid = int(data["sid"])
    field = data["field"]
    val = m.text.strip()
    if field in ("title_uz", "title_ru", "genre", "category", "desc_uz", "desc_ru"):
        db.update_series(sid, **{field: val})
    await state.clear()
    txt, kb = _series_one_view(sid)
    await m.answer(f"✅ Yangilandi!\n\n{txt}", reply_markup=kb, parse_mode="HTML")


@router.message(AdminState.editing_poster, F.photo)
async def admin_save_poster(m: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    sid = int(data["sid"])
    s = db.get_series(sid)
    if not s:
        await state.clear()
        return await m.answer("Serial topilmadi.")
    dest = Path(cfg.get("storage_dir")) / "posters" / f"s{sid}.jpg"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if s["poster"] and s["poster"] != str(dest):
        with suppress(OSError):
            Path(s["poster"]).unlink(missing_ok=True)
    await bot.download(m.photo[-1].file_id, destination=str(dest))
    db.update_series(sid, poster=str(dest))
    await state.clear()
    txt, kb = _series_one_view(sid)
    await m.answer(f"✅ Poster saqlandi!\n\n{txt}", reply_markup=kb, parse_mode="HTML")


@router.message(AdminState.adding_category, F.text)
async def admin_save_category(m: Message, state: FSMContext):
    parts = [p.strip() for p in m.text.split("|", 1)]
    uz = parts[0][:40]
    ru = (parts[1] if len(parts) > 1 else parts[0])[:40]
    if uz:
        db.add_category(uz, ru)
    await state.clear()
    txt, kb = _cats_view()
    await m.answer(txt, reply_markup=kb, parse_mode="HTML")


async def _elevenlabs_status_note(api_key: str) -> str:
    res = await cloud_dub.check_elevenlabs_key(api_key)
    if res.get("ok"):
        rem = res.get("remaining", -1)
        rem_txt = f"{rem}" if rem >= 0 else "noma'lum"
        clone_txt = "faol ✅" if res.get("can_clone") else "yo'q (tayyor ovozlar ishlatiladi)"
        return f"\n✅ ElevenLabs ulandi (tarif: {res.get('tier')}, qolgan belgi: {rem_txt}, klonlash: {clone_txt})"
    st = res.get("status")
    err = res.get("error") or "noma'lum xato"
    return f"\n⚠️ ElevenLabs tekshiruv xatosi{f' ({st})' if st else ''}: {str(err)[:160]}"


@router.message(AdminState.editing, F.text, IsAdmin())
async def admin_save_edit(m: Message, state: FSMContext, bot: Bot):
    data = await state.get_data()
    key = data.get("edit_key")
    val = m.text.strip()
    if key in cfg.SECRETS:
        val = val.strip("'\"")
    if key in cfg.EDITABLE:
        try:
            val = cfg.clean_setting(key, val)
        except ValueError as e:
            return await m.answer(f"❌ {e} (yoki /cancel):")
    if key == "public_url":
        await state.clear()
        await m.answer("⏳ Webhook tekshirilmoqda va o'rnatilmoqda...")

        async def _done_url(note: str, m=m):
            tail = "\n\nWebhook o'rnatilmadi, bot avvalgi rejimda ishlayapti." if note.startswith("❌") else ""
            await m.answer(note + tail, reply_markup=_panel_kb())

        runner.apply_mode_bg("webhook", val, _done_url)
        return
    if key in cfg.EDITABLE:
        cfg.put(key, val)
    await state.clear()
    if key in ("el_voices_male", "el_voices_female"):
        ids = cfg.voice_ids(key)
        rows = await cloud_dub.describe_elevenlabs_voices(cfg.get("elevenlabs_api_key") or "", ids)
        return await m.answer(f"✅ {key}: {len(ids)} ta ovoz\n" + "\n".join(rows), reply_markup=_panel_kb())
    if key == "webapp_url":
        await refresh_menu_button(bot)
        await m.answer(f"✅ Mini App URL saqlandi: {val}", reply_markup=_panel_kb())
    elif key == "elevenlabs_api_key":
        note = await _elevenlabs_status_note(val)
        await m.answer(f"✅ {key} = {cfg.mask_value(key, val)}{note}", reply_markup=_panel_kb())
    elif key in ("welcome_uz", "welcome_ru"):
        await m.answer("✅ /start xabari yangilandi!", reply_markup=_panel_kb())
    else:
        await m.answer(f"✅ {key} = {cfg.mask_value(key, val)}", reply_markup=_panel_kb())


@router.callback_query(F.data.startswith("adm:"), IsAdmin())
async def admin_cb(c: CallbackQuery, bot: Bot, state: FSMContext):
    parts = c.data.split(":", 3)
    action = parts[1]

    if action == "home":
        await state.clear()
        await _edit_panel(c, _home_text(), _panel_kb())
    elif action == "stats":
        s = db.stats()
        txt = (
            "📊 <b>Statistika</b>\n\n"
            f"Foydalanuvchilar: <b>{s['users']}</b>\n"
            f"Premium: <b>{s['premium']}</b>\n"
            f"Referallar: <b>{s['referrals']}</b>\n"
            f"Bugungi dublyajlar: <b>{s['jobs_today']}</b>\n"
            f"Navbatdagi ishlar: <b>{runner.queue.qsize()}</b>\n"
            f"Seriallar: <b>{s['series']}</b> | Qismlar: <b>{s['episodes']}</b>\n"
            f"Ochiq so'rovlar: <b>{s['open_requests']}</b>"
        )
        await _edit_panel(c, txt, _back_kb([[InlineKeyboardButton(text="🔄 Yangilash", callback_data="adm:stats")]]))
    elif action == "dub":
        await _edit_panel(c, _dub_text(), _dub_kb())
    elif action == "welcome":
        await _edit_panel(c, _welcome_text(), _welcome_kb())
    elif action == "app":
        await _edit_panel(c, _app_text(), _app_kb())
    elif action == "tunnel_refresh":
        if cfg.manual_webapp_url():
            await c.answer("Qo'lda kiritilgan URL faol; avto-tunnel uchun avval uni o'chiring.", show_alert=True)
            return
        await c.answer("⏳ Tunnel yangilanmoqda...")
        await tunnel.restart(bot, cfg.get_int("port", 8000))
        await _edit_panel(c, _app_text(), _app_kb())
        return
    elif action == "edit" and len(parts) >= 3 and parts[2] in cfg.EDITABLE:
        key = parts[2]
        await state.set_state(AdminState.editing)
        await state.update_data(edit_key=key)
        prompt = {
            "welcome_uz": "🇺🇿 Yangi o'zbekcha /start xabarini yuboring (bekor qilish: /cancel):",
            "welcome_ru": "🇷🇺 Yangi ruscha /start xabarini yuboring (bekor qilish: /cancel):",
            "webapp_url": "📱 Mini App uchun https://... manzilini yuboring (bekor qilish: /cancel):",
            "public_url": "🌐 Webhook uchun https://... ommaviy manzilni yuboring (bekor qilish: /cancel):",
            "el_voices_male": "👨 ElevenLabs erkak ovozlar ID sini vergul bilan yuboring: ID1,ID2,ID3\n(Avval ovozlarni ElevenLabs'da My Voices'ga qo'shing; birinchi ovoz eng ko'p gapiradigan erkak personajga beriladi)\n/cancel:",
            "el_voices_female": "👩 ElevenLabs ayol ovozlar ID sini vergul bilan yuboring: ID1,ID2\n(birinchi ovoz eng ko'p gapiradigan ayol personajga beriladi)\n/cancel:",
        }.get(key, f"<code>{key}</code> uchun yangi qiymatni yuboring (/cancel):")
        await c.message.answer(prompt, parse_mode="HTML")
    elif action == "unset" and len(parts) >= 3 and parts[2] in cfg.EDITABLE:
        key = parts[2]
        db.del_setting(key)
        if key == "webapp_url":
            if not cfg.manual_webapp_url():
                await tunnel.ensure_running(bot, cfg.get_int("port", 8000))
                if not cfg.webapp_url():
                    try:
                        await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
                    except Exception:
                        pass
            await _edit_panel(c, _app_text(), _app_kb())
        elif key == "backup_channel_id":
            await _edit_panel(c, _backup_text(), _backup_kb())
        elif key in ("welcome_uz", "welcome_ru"):
            await _edit_panel(c, _welcome_text(), _welcome_kb())
        else:
            await _edit_panel(c, _settings_text(), _settings_kb())
    elif action == "set" and len(parts) == 4:
        k, v = parts[2], parts[3]
        if k in cfg.EDITABLE:
            cfg.put(k, v)
        if k in ("dub_backend", "groq_model", "groq_llm_model", "max_speakers", "el_clone"):
            await _edit_panel(c, _dub_text(), _dub_kb())
        else:
            await _edit_panel(c, _settings_text(), _settings_kb())
    elif action == "settings":
        await _edit_panel(c, _settings_text(), _settings_kb())
    elif action == "reqs":
        rows = db.open_requests()
        if not rows:
            await _edit_panel(c, "🎞 <b>Ochiq so'rovlar yo'q.</b>", _back_kb())
        else:
            lines = "\n".join(f"№{r['id']}: {r['title']} (user {r['user_id']})" for r in rows[:15])
            btns = [[InlineKeyboardButton(text=f"✅ Yopish №{r['id']}", callback_data=f"adm:done:{r['id']}")] for r in rows[:8]]
            await _edit_panel(c, f"🎞 <b>Ochiq so'rovlar</b>\n\n{lines}", _back_kb(btns))
    elif action == "done" and len(parts) >= 3 and parts[2].isdigit():
        r = db.close_request(int(parts[2]))
        if r:
            try:
                lang = db.get_lang(r["user_id"]) or "uz"
                await bot.send_message(r["user_id"], t(lang, "req_done", title=r["title"]))
            except Exception:
                pass
        rows = db.open_requests()
        lines = "\n".join(f"№{x['id']}: {x['title']} (user {x['user_id']})" for x in rows[:15]) or "Ochiq so'rovlar yo'q."
        btns = [[InlineKeyboardButton(text=f"✅ Yopish №{x['id']}", callback_data=f"adm:done:{x['id']}")] for x in rows[:8]]
        await _edit_panel(c, f"🎞 <b>Ochiq so'rovlar</b>\n\n{lines}", _back_kb(btns))
    elif action == "series":
        txt, kb = _series_list_view()
        await _edit_panel(c, txt, kb)
    elif action == "ser" and len(parts) >= 3 and parts[2].isdigit():
        txt, kb = _series_one_view(int(parts[2]))
        await _edit_panel(c, txt, kb)
    elif action == "ser_edit" and len(parts) == 4 and parts[2].isdigit():
        await state.set_state(AdminState.editing_series)
        await state.update_data(sid=int(parts[2]), field=parts[3])
        await c.message.answer(f"✏️ Serial №{parts[2]} uchun yangi <code>{parts[3]}</code> matnini yuboring (/cancel):", parse_mode="HTML")
    elif action == "ser_poster" and len(parts) >= 3 and parts[2].isdigit():
        await state.set_state(AdminState.editing_poster)
        await state.update_data(sid=int(parts[2]))
        await c.message.answer(f"🖼 Serial №{parts[2]} uchun rasm (photo) yuboring (/cancel):")
    elif action == "ser_del" and len(parts) >= 3 and parts[2].isdigit():
        for p in db.delete_series(int(parts[2])):
            with suppress(OSError):
                Path(p).unlink(missing_ok=True)
        txt, kb = _series_list_view()
        await _edit_panel(c, "✅ O'chirildi.\n\n" + txt, kb)
    elif action == "cats":
        txt, kb = _cats_view()
        await _edit_panel(c, txt, kb)
    elif action == "cat_add":
        await state.set_state(AdminState.adding_category)
        await c.message.answer("📁 Yangi kategoriya nomini yuboring (`Nomi UZ | Название RU` yoki bitta nom, /cancel):")
    elif action == "cat_del" and len(parts) >= 3 and parts[2].isdigit():
        db.delete_category(int(parts[2]))
        txt, kb = _cats_view()
        await _edit_panel(c, txt, kb)
    elif action == "backup":
        await _edit_panel(c, _backup_text(), _backup_kb())
    elif action == "backup_now":
        await c.answer("⏳ Backup tayyorlanmoqda...")
        ok, msg = await runner.send_db_backup(bot, extra_chat_id=c.from_user.id)
        if not ok:
            await c.message.answer(f"❌ Backup xatosi: {msg}")
        return
    elif action == "plans":
        txt = "\n".join(f"<b>{k}</b>: {d} kun — {s} ⭐" for k, (d, s) in cfg.plans().items())
        await _edit_panel(c, f"⭐ <b>Tariflar</b>\n\n{txt}", _back_kb())
    elif action == "hook":
        await _edit_panel(c, await _hook_text(), _hook_kb())
    elif action == "mode" and len(parts) >= 3 and parts[2] in ("polling", "webhook", "auto"):
        await c.answer("⏳ Rejim almashtirilmoqda...")

        async def _done(note: str, c=c):
            await _edit_panel(c, await _hook_text(note), _hook_kb())

        runner.apply_mode_bg(parts[2], "", _done)
        return
    elif action == "poll":
        async def _done_poll(note: str, c=c):
            await _edit_panel(c, await _hook_text(note), _hook_kb())

        runner.apply_mode_bg("polling", "", _done_poll)
    elif action == "help":
        await _edit_panel(c, HELP, _back_kb())
    await c.answer()


def _settings_text() -> str:
    lines = [f"<code>{k}</code> = {cfg.mask_value(k, cfg.get(k))}" for k in sorted(cfg.EDITABLE)]
    lines.append(f"public_url (avto) = {cfg.public_url() or '—'}")
    lines.append(f"webapp_url = {cfg.webapp_url() or '—'}")
    lines.append(f"adminlar = {sorted(cfg.admins())}")
    return "⚙️ <b>Sozlamalar</b>\n\n" + "\n".join(lines)


def _settings_kb() -> InlineKeyboardMarkup:
    return _back_kb([
        [InlineKeyboardButton(text="Limit: 5", callback_data="adm:set:daily_limit:5"),
         InlineKeyboardButton(text="Limit: 10", callback_data="adm:set:daily_limit:10"),
         InlineKeyboardButton(text="Limit: 25", callback_data="adm:set:daily_limit:25")],
        [InlineKeyboardButton(text="Max: 5 min", callback_data="adm:set:max_minutes:5"),
         InlineKeyboardButton(text="Max: 10 min", callback_data="adm:set:max_minutes:10"),
         InlineKeyboardButton(text="Max: 20 min", callback_data="adm:set:max_minutes:20")],
    ])


async def refresh_menu_button(bot: Bot):
    """Doimiy (qo'lda/platforma) manzil bor bo'lsa tunnelni to'xtatib, menyu tugmasini shu manzilga ulaydi;
    manzil yo'q bo'lsa avto-tunnelni qayta ishga tushiradi."""
    url = cfg.manual_webapp_url()
    if url:
        await tunnel.stop(bot=None)
        try:
            await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="Dubzo", web_app=WebAppInfo(url=url)))
        except Exception:
            logging.warning("Menu button yangilanmadi", exc_info=True)
    else:
        await tunnel.ensure_running(bot, cfg.get_int("port", 8000))


@router.message(Command("settings"), IsAdmin())
async def settings(m: Message):
    await m.answer(_settings_text(), parse_mode="HTML")


@router.message(Command("set"), IsAdmin())
async def set_cmd(m: Message, command: CommandObject, bot: Bot):
    parts = (command.args or "").split(maxsplit=1)
    if len(parts) != 2 or parts[0].lower() not in cfg.EDITABLE:
        return await m.answer("/set KALIT QIYMAT\nKalitlar: " + ", ".join(sorted(cfg.EDITABLE)))
    k, v = parts[0].lower(), parts[1].strip()
    try:
        v = cfg.clean_setting(k, v)
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    cfg.put(k, v)
    extra = ""
    if k in ("el_voices_male", "el_voices_female"):
        rows = await cloud_dub.describe_elevenlabs_voices(cfg.get("elevenlabs_api_key") or "", cfg.voice_ids(k))
        extra = "\n" + "\n".join(rows)
    elif k == "mode":
        runner.apply_mode_bg(v.lower(), "", lambda note, m=m: m.answer(note))
        extra = "\n⏳ Rejim almashtirilmoqda..."
    elif k == "elevenlabs_api_key":
        extra = await _elevenlabs_status_note(v)
    elif k in ("webapp_url", "public_url"):
        await refresh_menu_button(bot)
        extra = f"\n📱 Mini App manzili: {cfg.webapp_url() or '—'}"
    elif k == "auto_tunnel":
        if v.lower() in ("0", "off", "false"):
            await tunnel.stop(bot)
        else:
            await tunnel.ensure_running(bot, cfg.get_int("port", 8000))
    await m.answer(f"✅ {k} = {cfg.mask_value(k, v)}{extra}")


@router.message(Command("unset"), IsAdmin())
async def unset_cmd(m: Message, command: CommandObject, bot: Bot):
    k = (command.args or "").strip().lower()
    if k not in cfg.EDITABLE:
        return await m.answer("/unset KALIT")
    db.del_setting(k)
    if k in ("webapp_url", "public_url", "auto_tunnel") and not cfg.manual_webapp_url():
        await tunnel.ensure_running(bot, cfg.get_int("port", 8000))
    await m.answer(f"✅ {k} endi env/standart qiymatni ishlatadi: {cfg.mask_value(k, cfg.get(k))}")


# ---------- tariflar ----------
@router.message(Command("plans"), IsAdmin())
async def plans_cmd(m: Message):
    await m.answer("\n".join(f"{k}: {d} kun — {s} ⭐" for k, (d, s) in cfg.plans().items()))


@router.message(Command("plan"), IsAdmin())
async def plan_cmd(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if len(a) != 3 or not re.fullmatch(r"[a-z0-9_]{1,12}", a[0]) or not (a[1].isdigit() and a[2].isdigit()):
        return await m.answer("/plan NOM KUN STARS\nmasalan: /plan month 30 300")
    p = cfg.plans()
    p[a[0]] = (int(a[1]), int(a[2]))
    cfg.save_plans(p)
    await m.answer(f"✅ {a[0]}: {a[1]} kun — {a[2]} ⭐")


@router.message(Command("delplan"), IsAdmin())
async def delplan_cmd(m: Message, command: CommandObject):
    p = cfg.plans()
    name = (command.args or "").strip()
    if name not in p or len(p) == 1:
        return await m.answer("Topilmadi yoki oxirgi tarifni o'chirib bo'lmaydi")
    del p[name]
    cfg.save_plans(p)
    await m.answer("✅ O'chirildi")


# ---------- premium / adminlar ----------
@router.message(Command("grant"), IsAdmin())
async def grant(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if len(a) != 2 or not all(x.isdigit() for x in a):
        return await m.answer("/grant ID KUN")
    until = db.add_premium(int(a[0]), int(a[1]))
    await m.answer(f"✅ {a[0]} → premium {a[1]} kun (tugash: {until})")


@router.message(Command("revoke"), IsAdmin())
async def revoke(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/revoke ID")
    db.revoke_premium(int(command.args))
    await m.answer("✅ Olib tashlandi")


@router.message(Command("addadmin"), IsAdmin())
async def addadmin(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/addadmin ID")
    cfg.add_admin(int(command.args))
    await m.answer("✅ Admin qo'shildi")


@router.message(Command("deladmin"), IsAdmin())
async def deladmin(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/deladmin ID")
    cfg.del_admin(int(command.args))
    await m.answer("✅ O'chirildi (env'dagi ADMIN_IDS ni faqat env'dan o'zgartirish mumkin)")


@router.message(Command("stats"))
async def stats(m: Message):
    s = db.stats()
    await m.answer("\n".join(f"{k}: {v}" for k, v in s.items()))


@router.message(Command("backup"))
async def backup_cmd(m: Message, bot: Bot):
    ok, msg = await runner.send_db_backup(bot, extra_chat_id=m.from_user.id)
    await m.answer("✅ Backup yuborildi." if ok else f"❌ Backup xatosi: {msg}")


@router.message(Command("delseries"))
async def delseries_cmd(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/delseries <id>")
    for p in db.delete_series(int(command.args.strip())):
        with suppress(OSError):
            Path(p).unlink(missing_ok=True)
    await m.answer("✅ Serial o'chirildi.")


@router.message(Command("delepisode"))
async def delepisode_cmd(m: Message, command: CommandObject):
    if not (command.args or "").strip().isdigit():
        return await m.answer("/delepisode <episode_id>")
    p = db.delete_episode(int(command.args.strip()))
    if p is None:
        return await m.answer("Qism topilmadi.")
    with suppress(OSError):
        Path(p).unlink(missing_ok=True)
    await m.answer("✅ Qism o'chirildi.")


# ---------- rejim: webhook / polling ----------
@router.message(Command("mode"), IsAdmin())
async def mode_cmd(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if not a:
        return await m.answer(await _hook_text(), reply_markup=_hook_kb(), parse_mode="HTML")
    if a[0].lower() not in ("polling", "webhook", "auto"):
        return await m.answer("/mode polling | webhook [https://manzil] | auto")
    await m.answer("⏳ Rejim almashtirilmoqda...")
    runner.apply_mode_bg(a[0], a[1] if len(a) > 1 else "", lambda note, m=m: m.answer(note))


@router.message(Command("webhook"), IsAdmin())
async def webhook(m: Message, command: CommandObject):
    a = (command.args or "info").split()
    cmd = a[0].lower()
    if cmd == "set":
        base = a[1] if len(a) > 1 else cfg.public_url()
        if not base:
            return await m.answer("/webhook set https://manzil.example")
        await m.answer("⏳ Webhook tekshirilmoqda...")
        runner.apply_mode_bg("webhook", base, lambda note, m=m: m.answer(note))
        return
    if cmd in ("delete", "off", "poll"):
        await m.answer("⏳ Polling yoqilmoqda...")
        runner.apply_mode_bg("polling", "", lambda note, m=m: m.answer(note))
        return
    await m.answer(await _hook_text(), reply_markup=_hook_kb(), parse_mode="HTML")
