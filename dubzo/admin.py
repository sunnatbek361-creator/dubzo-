"""Admin panel va buyruqlar: boshqaruv paneli, sozlamalar, dublyaj, tariflar, webhook, statistika."""
import html
import logging
import re
import shutil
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
import library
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
☁️ Cloudflare Workers AI (zaxira tarjima/STT): /cf · /cf test · /cf model ...
🔑 Kalitlar va sozlamalar chatdan: /setkey · /importkeys (.env qatorlari: kalit + WEBAPP_URL, BG_LEVEL...) · /delkey · /keys
/set dub_access admin|all — dublyaj bo'limi: faqat admin (standart) yoki hamma
/set max_speakers 6 — bir videodagi ovozlar soni
/set el_clone 0|1 — personaj ovozini klonlash
/set dub_langs uz — foydalanuvchi dublyaj tillari (uz yoki uz,ru)

/newseries, /series, /delseries ID, /delepisode ID
/backup, /restore (zaxira .db ni tiklash), /restorevideos, /bkch, /disk, /import, /importstatus, /sponsors, /sponsordel, /lib, /fixlayout, /reindex, /compress, /sponsor, /trdesc, /gemini, /vip, /card, /cardprice, /payments, /requests, /done ID, /stats"""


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
        if field in ("desc_uz", "desc_ru"):
            # Qarama-qarshi til bo'sh bo'lsa avtomatik tarjima qilib to'ldiramiz
            import textutil
            cur = db.get_series(sid)
            uz, ru = await textutil.fill_missing(cur["desc_uz"], cur["desc_ru"])
            db.update_series(sid, desc_uz=uz, desc_ru=ru)
        library.schedule_series_backup(sid)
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
    library.schedule_series_backup(sid)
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



def _restore_fixups() -> list[str]:
    """Tiklangan bazani joriy muhitga moslaydi: eski Mini App manzili (tunnel) o'rniga platforma manzili,
    va video yo'llari (storage/... → STORAGE_DIR/...)."""
    notes = []
    platform = ""
    for k in cfg._PLATFORM_URL_ENVS:
        platform = cfg.normalize_url(__import__("os").getenv(k, ""))
        if platform:
            break
    for key in ("webapp_url", "public_url"):
        cur = db.get_setting(key)
        if cur and platform and cfg.normalize_url(cur) != platform:
            db.delete_setting(key)
            notes.append(f"eski {key} o'chirildi (hozirgi: {platform})")
    base = Path(cfg.get("storage_dir"))
    moved = 0
    for e in db.all_episodes():
        p = Path(e["path"])
        if p.exists():
            continue
        parts = p.parts
        for i, part in enumerate(parts):
            if part.startswith("s") and part[1:].isdigit():       # s<id>/eNNN_xx.mp4 dan boshlab
                cand = base.joinpath(*parts[i:])
                if cand.exists():
                    db.set_episode_path(e["id"], str(cand))
                    moved += 1
                break
    if moved:
        notes.append(f"{moved} ta video yo'li to'g'rilandi")
    return notes


async def _do_restore(m: Message, bot: Bot, doc):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        dest = str(Path(td) / "restore.db")
        try:
            await bot.download(doc.file_id, destination=dest, timeout=120)
            counts = db.restore_from(dest)
        except ValueError as e:
            return await m.answer(f"❌ Tiklanmadi: {e}")
        except Exception as e:
            logging.warning("restore xato", exc_info=True)
            return await m.answer(f"❌ Tiklanmadi: {type(e).__name__}")
    notes = _restore_fixups()
    try:
        import tts
        tts.reset_manager()
    except Exception:
        pass
    await refresh_menu_button(bot)
    all_eps = db.all_episodes()
    missing = sum(1 for e in all_eps if not Path(e["path"]).exists())
    with_backup = db._x("SELECT COUNT(*) c FROM episodes WHERE COALESCE(file_id,'')!=''", (), "one")["c"]
    txt = ("✅ Baza tiklandi: " + ", ".join(f"{k} {v}" for k, v in counts.items())
           + ("\n" + "\n".join("• " + n for n in notes) if notes else "")
           + f"\n🎞 Video fayli yo'q qismlar: {missing}/{len(all_eps)}"
           + (f"\nZaxira kanalida nusxasi borlari: {with_backup} — /restorevideos" if missing and with_backup else "")
           + ("\nQolganlarini Mini App → Admin dan qayta yuklang." if missing else ""))
    await m.answer(txt)


@router.message(F.document, F.caption.startswith("/restore"))
async def restore_doc(m: Message, bot: Bot):
    await _do_restore(m, bot, m.document)


@router.message(Command("restore"))
async def restore_cmd(m: Message, bot: Bot):
    doc = m.reply_to_message.document if m.reply_to_message else None
    if not doc:
        return await m.answer("Foydalanish: zaxira .db faylini yuboring va izohiga /restore yozing "
                              "(yoki faylga javob sifatida /restore). Baza to'liq almashtiriladi — kalitlar ham tiklanadi.")
    await _do_restore(m, bot, doc)


@router.message(Command("restorevideos"))
async def restorevideos_cmd(m: Message, bot: Bot):
    """Zaxira kanaldagi file_id orqali yo'qolgan videolarni qayta yuklab oladi (Bot API: faqat ≤20 MB)."""
    import library
    await m.answer("⏳ Yo'qolgan videolar zaxira kanaldan tiklanmoqda...")
    r = await library.restore_missing(bot)
    await m.answer(f"✅ Tiklandi: {r['ok']}\n⚠️ Bot ololmadi (20 MB dan katta/yaroqsiz): {r['big']}\n"
                   f"🔁 Takroriy file_id (xavfsizlik uchun o'tkazildi): {r['dup']}\n"
                   f"🚫 Davomiylik mos kelmadi (o'chirildi): {r['mismatch']}\n❌ Xato: {r['fail']}")

_admin_tasks: set = set()


def _mb(n: float) -> str:
    return f"{n / 1e6:.0f} MB"


@router.message(Command("gemini"))
async def gemini_cmd(m: Message):
    """Gemini kalitlarini tekshiradi (kalit ko'rsatilmaydi): holat, mavjud modellar, sinov so'rovi."""
    import geminitr
    from tts.redact import Secret
    lines = []
    for i in (1, 2):
        v = cfg.secret(f"GEMINI_API_KEY_{i}") or ""
        if not v:
            lines.append(f"Kalit {i}: kiritilmagan")
            continue
        fmt = "AQ." if v.startswith("AQ.") else "AIza" if v.startswith("AIza") else "?"
        lines.append(f"Kalit {i} ({fmt}…, {len(v)} belgi): " + await geminitr.diagnose(Secret(v)))
    await m.answer("\n\n".join(lines))


@router.message(Command("sponsor"))
async def sponsor_cmd(m: Message, command: CommandObject, bot: Bot):
    """/sponsor <video havola> yoki videoga caption sifatida /sponsor [havola] — sponsor videoni qo'shadi
    (brauzer uchun tayyorlaydi, "video oldidan majburiy" slot yaratadi). Mini ilovadagi yuklashdan mustaqil."""
    import asyncio
    import tempfile
    import sponsor
    arg = (command.args or "").strip()
    vid = m.video or (m.document if m.document and (m.document.mime_type or "").startswith("video/") else None)
    if not vid and not arg.startswith(("http://", "https://")):
        return await m.answer("Foydalanish:\n1) Videoni yuboring va izohiga /sponsor yozing (≤20 MB; o'z Bot API serveri bo'lsa katta ham)\n"
                              "2) /sponsor https://.../video.mp4  (to'g'ridan-to'g'ri mp4 havola)\n"
                              "Havolasi bor sponsor uchun: /sponsor <video havola> yoki videoga izoh: /sponsor https://sayt")
    await m.answer("⏳ Sponsor video tayyorlanmoqda...")
    tmp = tempfile.mkdtemp()
    src = str(Path(tmp) / "in.mp4")
    link = ""
    try:
        if vid:
            link = arg if arg.startswith(("http://", "https://")) else ""
            await bot.download(vid.file_id, destination=src, timeout=600)
        else:
            await sponsor.download_url(arg, src)
        res = await asyncio.to_thread(sponsor.register, src, link)
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    except TelegramBadRequest:
        return await m.answer("❌ Telegram serveri bu faylni bermadi (bulutli Bot API >20 MB ni bermaydi). Havola bilan yuboring: /sponsor <mp4 havola> "
                              "yoki mini ilovadan yuklang.")
    except Exception as e:
        logging.warning("sponsor xatosi", exc_info=True)
        return await m.answer(f"❌ Xato: {type(e).__name__}: {str(e)[:150]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    await m.answer(f"✅ Sponsor qo'shildi: {res['id']} · {res['duration']:.0f} s · {res['mb']:.1f} MB\n"
                   "Video oldidan majburiy reklama sifatida ishlaydi (5 s dan keyin o'tkazib yuborish).\n"
                   "Majburiy tanlov oynasida «reklama ko'rish» ham shuni ishlatadi (/set gate_on 1).")
    try:   # admin oddiy rejada reklamani ko'rmaydi — tekshirish uchun chatga nusxa (50 MB gacha), Mini App: Admin → 👁 Ko'rish
        from aiogram.types import FSInputFile
        p = Path(cfg.get("storage_dir")) / "ads" / f"{res['file']}.mp4"
        if p.exists() and p.stat().st_size <= 49 * 1024 * 1024:
            await m.answer_video(FSInputFile(str(p)), caption=f"👁 Ko'rib chiqish: {res['id']}")
    except Exception:
        logging.info("sponsor ko'rib chiqish yuborilmadi", exc_info=True)


@router.message(Command("trdesc"))
async def trdesc_cmd(m: Message, command: CommandObject):
    """/trdesc <serial_id> — tavsifni (RU/EN matndan) o'zbekchaga qayta tarjima qiladi (mavjud UZ tavsifni almashtiradi)."""
    import textutil
    a = (command.args or "").split()
    if not a or not a[0].isdigit() or not db.get_series(int(a[0])):
        return await m.answer("Foydalanish: /trdesc <serial_id>. Avval boshqa tilda (RU) tavsifni kiriting.")
    sid = int(a[0])
    s = db.get_series(sid)
    src = (s["desc_ru"] or s["desc_uz"] or "").strip()
    if not src:
        return await m.answer("Tavsif bo'sh.")
    uz = await textutil.translate(src, "uz")
    db.update_series(sid, desc_uz=uz)
    library.schedule_series_backup(sid)
    await m.answer(f"✅ O'zbekcha tavsif:\n{uz[:900]}")


def _backup_chat():
    return runner.parse_chat_id(cfg.get("backup_channel_id"))


def _index_video(msg_id: int, caption: str, vid) -> tuple[str, str]:
    """Zaxira kanaldagi bitta video xabarini qismga bog'laydi (yorliq/nom bo'yicha). (holat, izoh)."""
    dur = float(getattr(vid, "duration", 0) or 0)
    got = library.parse_backup_caption(caption or "", list(db.list_series()))
    if not got:
        note = "izohdan serial/qismni aniqlab bo'lmadi (🆔 DZ-s…-e…-uz yorlig'i yoki «Serial nomi — 14-qism» kerak)"
        if msg_id:   # admin tasdig'iga: /bkch unknown, /bkch set <msg_id> <serial> <qism>
            db.backup_unknown_add(msg_id, vid.file_id, dur, caption, note)
        return "skip", note
    sid, ep, lang, how = got
    st, note = library.index_backup_message(sid, ep, lang, msg_id, vid.file_id, dur, how)
    if st == "conflict" and msg_id:
        db.backup_unknown_add(msg_id, vid.file_id, dur, caption, note)
    return st, note


def _fmt_ts(ts: int) -> str:
    import datetime
    return datetime.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M") if ts else "hali yo'q"


async def _chan_check(bot, raw: str, label: str) -> str:
    cid = runner.parse_chat_id(raw)
    if cid is None:
        return f"{label}: kiritilmagan"
    try:
        chat = await bot.get_chat(cid)
        me = await bot.get_me()
        mem = await bot.get_chat_member(cid, me.id)
        st = getattr(mem, "status", "?")
        good = st in ("administrator", "creator")
        return f"{label}: {'✅' if good else '⚠️'} {chat.title or cid} — bot holati: {st}" + ("" if good else " (admin qiling)")
    except Exception as e:  # noqa: BLE001
        return f"{label}: ❌ {type(e).__name__}: {str(e)[:100]}"


@router.message(Command("bkch"))
async def bkch_cmd(m: Message, command: CommandObject):
    """Zaxira kanal boshqaruvi: holat/tekshirish, yoqish-o'chirish, kanal ID, qayta urinish, raqami noaniq videolar."""
    parts = (command.args or "").split()
    sub = parts[0].lower() if parts else ""
    if sub in ("on", "off"):
        db.set_setting("backup_enabled", "1" if sub == "on" else "0")
        return await m.answer(f"Zaxira tizimi: {'yoqildi ✅' if sub == 'on' else 'o`chirildi ⛔'}")
    if sub in ("main", "backup") and len(parts) == 2:
        if runner.parse_chat_id(parts[1]) is None:
            return await m.answer("❌ Kanal ID noto'g'ri (masalan -1001234567890 yoki @kanal)")
        db.set_setting("gate_channel" if sub == "main" else "backup_channel_id", parts[1])
        return await m.answer(f"✅ {'Asosiy' if sub == 'main' else 'Zaxira'} kanal saqlandi. Tekshirish: /bkch")
    if sub == "retry":
        r = await library.retry_backups(m.bot)
        return await m.answer(f"Qayta urinish: ✅ {r['ok']} · ❌ {r['fail']} · fayli yo'q {r['skip']}")
    if sub == "unknown":
        rows = db.backup_unknown_list()
        if not rows:
            return await m.answer("Raqami noaniq video yo'q ✅")
        lines = [f"msg {r['msg_id']} · {r['duration']:.0f}s · {r['caption'][:40] or '(izohsiz)'} — {r['note'][:50]}" for r in rows[:25]]
        return await m.answer("\n".join(lines) + "\n\nTuzatish: /bkch set <msg_id> <serial_id> <qism>")
    if sub == "set" and len(parts) == 4 and all(p.isdigit() for p in parts[1:]):
        r = db.backup_unknown_get(int(parts[1]))
        if not r:
            return await m.answer("❌ Bunday msg_id ro'yxatda yo'q (/bkch unknown)")
        st, note = library.index_backup_message(int(parts[2]), int(parts[3]), "uz", r["msg_id"], r["file_id"], r["duration"], "tag")
        if st in ("ok", "same", "new"):
            db.backup_unknown_resolve(r["msg_id"])
        return await m.answer(f"{'✅' if st in ('ok', 'same', 'new') else '⚠️'} {st}: {note}")
    if sub:
        return await m.answer("Foydalanish: /bkch | on | off | main <id> | backup <id> | retry | unknown | set <msg_id> <serial> <qism>\n"
                              "Tartiblash xaritasi: /lib, /fixlayout, /reindex")
    st = db.backup_stats()
    lines = ["💾 Zaxira kanal tizimi", f"Holat: {'yoqilgan ✅' if library.backup_enabled() else 'o`chiq ⛔'}",
             await _chan_check(m.bot, cfg.get("gate_channel"), "Asosiy kanal"),
             await _chan_check(m.bot, cfg.get("backup_channel_id"), "Zaxira kanal"),
             f"Oxirgi muvaffaqiyatli zaxira: {_fmt_ts(st['last_ok'])}",
             f"Qismlar: {st['episodes']} · zaxirada (file_id): {st['with_file_id']} · xabar ID bor: {st['with_msg']}",
             f"Qayta urinish navbati: {st['queued']} · raqami noaniq: {st['unknown']}"]
    await m.answer("\n".join(lines))


@router.channel_post(F.video | F.document)
async def backup_channel_post(m: Message):
    """Zaxira kanalga (qo'lda yoki bot) tashlangan video avtomatik indekslanadi — bot kanalda admin bo'lishi kerak."""
    if _backup_chat() is None or m.chat.id != _backup_chat():
        return
    vid = m.video or m.document
    if m.document and not (m.document.mime_type or "").startswith("video/"):
        return
    st, note = _index_video(m.message_id, m.caption or "", vid)
    logging.info("zaxira kanal xabari %s: %s — %s", m.message_id, st, note)


class _FromBackup(Filter):
    """Zaxira kanaldan forward qilingan video (admin qayta indekslash uchun yuboradi)."""

    async def __call__(self, m: Message) -> bool:
        fo = getattr(m, "forward_origin", None)
        chat = getattr(fo, "chat", None)
        return bool(chat) and _backup_chat() is not None and chat.id == _backup_chat() and bool(m.video or m.document)


_reindex_stats: dict[int, dict] = {}


@router.message(_FromBackup())
async def reindex_forwarded(m: Message):
    """/reindex rejimi: zaxira kanaldan videolarni shu yerga forward qiling — har biri o'z qismiga bog'lanadi."""
    vid = m.video or m.document
    mid = getattr(m.forward_origin, "message_id", 0) or 0
    st, note = _index_video(mid, m.caption or "", vid)
    d = _reindex_stats.setdefault(m.from_user.id, {"ok": 0, "new": 0, "same": 0, "conflict": 0, "skip": 0, "notes": []})
    d[st] += 1
    if st in ("conflict", "skip") and len(d["notes"]) < 15:
        d["notes"].append(f"msg {mid}: {note}")


@router.message(Command("reindex"))
async def reindex_cmd(m: Message, bot: Bot):
    """/reindex — oldin forward qilingan videolar natijasi; so'ng yo'qolgan fayllarni tiklashga urinadi."""
    import library as lib
    if _backup_chat() is None:
        return await m.answer("Zaxira kanal sozlanmagan (backup_channel_id).")
    d = _reindex_stats.pop(m.from_user.id, None)
    if not d:
        return await m.answer("Zaxira kanaldan videolarni (bir nechtasini birdan belgilab) shu botga FORWARD qiling, so'ng yana /reindex yuboring.\n"
                              "Eslatma: kanalda «content protection» yoqilgan bo'lsa forward qilib bo'lmaydi; yangi yuklashlar uchun himoya "
                              "standart o'chiq (/set backup_protect 0).")
    r = await lib.restore_missing(bot)
    txt = (f"📥 Indekslandi: yangilandi {d['ok']}, yangi {d['new']}, o'zgarmadi {d['same']}\n"
           f"⚠️ Mos kelmadi: {d['conflict']}, aniqlanmadi: {d['skip']}\n"
           f"🎞 Fayl tiklash: {r['ok']} ta (katta {r['big']}, takror {r['dup']}, mos emas {r['mismatch']}, xato {r['fail']})")
    if d["notes"]:
        txt += "\n\n" + "\n".join(d["notes"])
    await m.answer(txt[:3900])


@router.message(Command("lib"))
async def lib_cmd(m: Message):
    """Kutubxona holati: ✅ fayl bor · ☁️ faqat zaxirada (/restorevideos) · ❌ yo'q · 👑 Premium."""
    import library as lib
    await m.answer(lib.library_report()[:3900])


@router.message(Command("fixlayout"))
async def fixlayout_cmd(m: Message):
    """Fayllarni yagona tartibga keltiradi: s<serial>/e<qism>_<til>.mp4."""
    import asyncio
    import library as lib
    r = await asyncio.to_thread(lib.normalize_layout)
    await m.answer(f"📁 Ko'chirildi {r['moved']}, joyida {r['ok']}, fayl yo'q {r['missing']}, nom band {r['clash']}")


@router.message(Command("sponsors"))
async def sponsors_cmd(m: Message):
    """Sponsor videolar ro'yxati."""
    import sponsor
    rows = sponsor.list_sponsors()
    if not rows:
        return await m.answer("Sponsor video yo'q. /sponsor bilan qo'shing.")
    missing = " · FAYL YO'Q"
    lines = [f"{'✅' if r['enabled'] and r['exists'] else '⚠️'} {r['id']} · {r['position']} · {r['mb']:.1f} MB"
             + ("" if r["exists"] else missing) for r in rows]
    await m.answer("\n".join(lines) + "\n\nO'chirish: /sponsordel <id>  (almashtirish: avval o'chiring, so'ng /sponsor)")


_IMP_PENDING: dict = {}   # token -> {"t": vaqt, "uid", "url", "mode", "arg", "sid"}


def _imp_args(raw: str):
    """'/import <url> [auto|from N|only 1,3-5|redo 14] [sid=<id>]' -> (url, mode, arg, sid)"""
    parts = (raw or "").split()
    if not parts:
        raise ValueError("havola ko'rsatilmagan")
    url, mode, arg, sid = parts[0], "auto", "", 0
    rest = []
    for x in parts[1:]:
        if x.lower().startswith("sid="):
            if not x[4:].isdigit():
                raise ValueError("sid=<raqam> bo'lishi kerak")
            sid = int(x[4:])
        else:
            rest.append(x)
    if rest:
        mode = rest[0].lower()
        arg = " ".join(rest[1:])
        if mode not in ("auto", "from", "only", "redo"):
            raise ValueError("rejim: auto | from N | only 1,3-5 | redo 14")
        if mode == "from" and not arg.strip().isdigit():
            raise ValueError("from N: N raqam bo'lishi kerak")
        if mode in ("only", "redo") and not arg.strip():
            raise ValueError(f"{mode}: qism raqamlarini yozing")
    return url, mode, arg.strip(), sid


async def import_start(m: Message, raw: str):
    """Havolani tahlil qiladi, REJA ko'rsatadi va huquq tasdig'ini so'raydi (hech narsa o'zi yuklanmaydi)."""
    import secrets
    import time as _t
    import importer
    import sources
    try:
        url, mode, arg, sid = _imp_args(raw)
        adapter, info = await importer.resolve(url)
        importer.adjust(info, mode, arg)
    except (ValueError, sources.SourceError) as e:
        return await m.answer(f"❌ {e}")
    except Exception as e:  # noqa: BLE001
        logging.exception("import resolve")
        return await m.answer(f"❌ Sahifani o'qib bo'lmadi: {type(e).__name__}: {str(e)[:150]}")
    link = db.source_series_get(info.source_id)
    target = sid or (link["series_id"] if link else 0)
    if not target:
        f = importer.find_series_by_title(info.title)
        target = f["id"] if f else 0
    usable = importer.usable_episodes(target) if target else set()
    try:
        plan = importer.make_plan([e.number for e in info.episodes], usable, mode, arg)
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    withvid = sum(1 for e in info.episodes if e.video_url)
    lines = [f"📺 <b>{html.escape(info.title or info.source_id)}</b>  ({info.adapter})",
             f"Manbada qismlar: {len(info.episodes)} · ochiq video havolasi ko'ringan: {withvid}",
             f"Serial: {'№' + str(target) if target else 'yangi yaratiladi'}",
             f"Mavjud (tegilmaydi): {len(plan.skipped_existing)}" + (f" — oxirgisi {max(usable)}" if usable else ""),
             f"Qayta ishlanadi: {len(plan.numbers)}" + (f" — {plan.numbers[0]}…{plan.numbers[-1]}" if plan.numbers else "")]
    if plan.missing_in_source:
        lines.append(f"Manbada yo'q: {plan.missing_in_source[:15]}")
    lines += [f"ℹ️ {html.escape(n)}" for n in info.notes[:4]]
    if not plan.numbers:
        return await m.answer("\n".join(lines) + "\n\nQayta ishlanadigan qism yo'q.", parse_mode="HTML")
    for k in [k for k, v in _IMP_PENDING.items() if _t.time() - v["t"] > 1800]:
        _IMP_PENDING.pop(k, None)
    tok = secrets.token_hex(4)
    _IMP_PENDING[tok] = {"t": _t.time(), "uid": m.from_user.id, "url": url, "mode": mode, "arg": arg, "sid": sid}
    kb = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="✅ Huquqim bor — boshlash", callback_data=f"imp:go:{tok}"),
        InlineKeyboardButton(text="✖️ Bekor", callback_data=f"imp:no:{tok}")]])
    await m.answer("\n".join(lines) + "\n\n⚠️ Faqat o'zingiz huquqqa ega (yoki ruxsat berilgan) kontentni yuklang. "
                   "Himoyalangan (login/to'lov/DRM) videolar aylanib o'tilmaydi.", parse_mode="HTML", reply_markup=kb)


@router.message(Command("import"))
async def import_cmd(m: Message, command: CommandObject):
    if not (command.args or "").strip():
        import sources
        return await m.answer("Foydalanish:\n/import <havola> — mavjud bo'lmagan qismlardan davom etadi\n"
                              "/import <havola> from 14 — 14-qismdan boshlab\n/import <havola> only 3,5-7\n"
                              "/import <havola> redo 14 — mavjud qismni qayta dublyaj\n/import <havola> sid=<serial id>\n"
                              "/importstatus — holat\nQo'llanadi: onshort.net sahifasi, to'g'ridan-to'g'ri .mp4 havola")
    await import_start(m, command.args)


def _dl_err(e: Exception) -> str:
    """v6.10: yuklab olish xatosi matni. 'file is too big' — Telegram bulutli Bot API serverining cheklovi (botning emas)."""
    if "too big" in str(e).lower():
        return ("Telegram serveri bu faylni botga bermadi (bulutli Bot API >20 MB ni bermaydi). "
                "Mini App → Admin → «Qism yuklash» (hajm cheklovisiz) yoki o'z Bot API serveringiz (BOT_API_URL).")
    return f"{type(e).__name__}: {str(e)[:120]}"


@router.message(F.caption.regexp(r"(?i)^\s*inbox\s+[A-Za-z0-9._-]+\s+\d+\s*$"), F.content_type.in_({"video", "document"}))
async def inbox_upload(m: Message, bot: Bot):
    """Admin yuborgan video: caption `inbox <papka> <qism>` -> inbox/<papka>/episode-NNN.mp4. Keyin: /import inbox://<papka> sid=<serial>.
    Telegram Bot API cheklovi: bot 20 MB gacha faylni yuklab oladi; kattasi uchun volume'ga to'g'ridan-to'g'ri qo'ying."""
    import re as _re
    import sources.inbox as ib
    mm = _re.match(r"(?i)^\s*inbox\s+([A-Za-z0-9._-]+)\s+(\d+)\s*$", m.caption or "")
    name, n = mm.group(1), int(mm.group(2))
    obj = m.video or m.document
    if not obj or (m.document and not (m.document.mime_type or "").startswith("video/")):
        return await m.answer("❌ Bu video fayl emas.")
    d = ib.root() / name
    d.mkdir(parents=True, exist_ok=True)
    dest = d / f"episode-{n:03d}.mp4"
    try:
        await bot.download(obj, destination=str(dest))
    except Exception as e:  # noqa: BLE001
        return await m.answer(f"❌ Yuklab bo'lmadi: {_dl_err(e)}")
    await m.answer(f"✅ {n}-qism inbox/{html.escape(name)} ga saqlandi.\nKeyin: /import inbox://{html.escape(name)} sid=<serial>", parse_mode="HTML")


class _IntakeActive(Filter):
    """Admin `/project <papka>` ni tanlagan bo'lsa, izohsiz yuborilgan videolar dublyajga emas, shu loyihaga qabul qilinadi."""

    async def __call__(self, m: Message) -> bool:
        import intake
        return bool(m.from_user) and bool(intake.get_project(m.from_user.id))


@router.message(Command("project"))
async def project_cmd(m: Message, command: CommandObject):
    import intake
    import sources.inbox as ib
    a = (command.args or "").strip()
    if not a:
        cur = intake.get_project(m.from_user.id)
        return await m.answer(f"Faol loyiha: <b>{html.escape(cur) if cur else 'yoq'}</b>\n/project <papka> — shu loyihaga video qabul qilish\n"
                              "/project off — o'chirish (videolar yana dublyajga ketadi)\n/intake — yuborilgan videolar", parse_mode="HTML")
    if a.lower() == "off":
        intake.set_project(m.from_user.id, "")
        return await m.answer("Loyiha o'chirildi. Videolar oddiy dublyajga ketadi.")
    try:
        name = ib.folder_of("inbox://" + a)
    except Exception as e:  # noqa: BLE001
        return await m.answer(f"❌ {e}")
    intake.set_project(m.from_user.id, name)
    await m.answer(f"✅ Faol loyiha: <b>{html.escape(name)}</b>. Endi videolarni (bittadan yoki ketma-ket ko'p) yuboring; "
                   "qism raqami fayl nomi/izohdan aniqlanadi (Episode 1, EP02, S01E03, 3-qism, 04, Part 5). "
                   "Aniqlanmasa ❓ belgilanadi — /epset bilan tasdiqlang. Keyin: /import inbox://" + html.escape(name) + " sid=<serial>",
                   parse_mode="HTML")


@router.message(Command("intake"))
async def intake_cmd(m: Message, command: CommandObject):
    import intake
    a = (command.args or "").strip() or intake.get_project(m.from_user.id)
    await m.answer(intake.report(a))


@router.message(Command("epset"))
async def epset_cmd(m: Message, command: CommandObject):
    import intake
    import sources.inbox as ib
    t = (command.args or "").split()
    if len(t) < 2 or not t[0].isdigit() or not t[1].isdigit():
        return await m.answer("Foydalanish: /epset <id> <qism>  (id — /intake dagi #raqam)")
    await m.answer(intake.confirm(int(t[0]), int(t[1]), ib.root()))


@router.message(_IntakeActive(), ~F.caption.regexp(r"(?i)^\s*(/sponsor|inbox\s)"), F.content_type.in_({"video", "document"}))
async def intake_upload(m: Message, bot: Bot):
    import asyncio
    import tempfile
    import intake
    import sources.inbox as ib
    obj = m.video or m.document
    if not obj or (m.document and not (m.document.mime_type or "").startswith("video/")):
        return
    project = intake.get_project(m.from_user.id)
    fname = getattr(obj, "file_name", "") or ""
    with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as tf:
        tmp = tf.name
    try:
        await bot.download(obj, destination=tmp)
        r = await asyncio.to_thread(intake.ingest, tmp, project=project, filename=fname, caption=m.caption or "",
                                    video_id=getattr(obj, "file_unique_id", "") or "", root=ib.root())
    except Exception as e:  # noqa: BLE001
        return await m.answer(f"❌ Qabul qilinmadi: {_dl_err(e)}")
    st = r["status"]
    if st == "stored":
        await m.answer(f"✅ #{r['id']} {r['episode']}-qism saqlandi ({int(r['duration'])}s). {r['note']}")
    elif st == "episode_unconfirmed":
        await m.answer(f"❓ #{r['id']} saqlandi, lekin qism raqami aniqlanmadi ({int(r['duration'])}s). Tasdiqlang: /epset {r['id']} <qism>")
    elif st == "duplicate":
        await m.answer(f"♻️ Takroriy: {r['note']}. Qayta saqlanmadi.")
    else:
        await m.answer(f"❌ Video emas yoki buzilgan: {r['note']}")


@router.message(Command("importstatus"))
async def importstatus_cmd(m: Message):
    import importer
    await m.answer(importer.status_text())


_IMP_RUNNING: set = set()


@router.callback_query(F.data.startswith("imp:"))
async def import_cb(c: CallbackQuery):
    import asyncio
    import importer
    import sources
    _, act, tok = c.data.split(":", 2)
    job = _IMP_PENDING.pop(tok, None)
    if not job or job["uid"] != c.from_user.id:
        return await c.answer("Muddati o'tgan. /import ni qayta yuboring.", show_alert=True)
    if act == "no":
        await c.answer("Bekor qilindi")
        return await c.message.edit_reply_markup(reply_markup=None)
    if job["url"] in _IMP_RUNNING:
        return await c.answer("Bu havola allaqachon ishlayapti.", show_alert=True)
    await c.answer("Boshlandi")
    await c.message.edit_reply_markup(reply_markup=None)
    _IMP_RUNNING.add(job["url"])
    chat, uid, bot = c.message.chat.id, c.from_user.id, c.bot

    async def go():
        try:
            adapter, info = await importer.resolve(job["url"])
            importer.adjust(info, job["mode"], job["arg"])
            sid, new, warns = await importer.ensure_series(info, job["sid"])
            usable = importer.usable_episodes(sid)
            plan = importer.make_plan([e.number for e in info.episodes], usable, job["mode"], job["arg"])
            await bot.send_message(chat, f"▶️ Serial №{sid}{' (yangi)' if new else ''}: {len(plan.numbers)} ta qism ketma-ket ishlanadi."
                                   + ("".join(f"\n⚠️ {w}" for w in warns)))
            res = await importer.run_import(bot, chat, uid, info, adapter, sid, plan.numbers, redo=job["mode"] == "redo")
            await bot.send_message(chat, f"🏁 Import tugadi: ✅ {res.get('done', 0)} · ♻️ {res.get('cached', 0)} · "
                                   f"❌ {res.get('failed', 0)} · ⚠️ video manbasi kutilmoqda {res.get('waiting_source', 0)} · 🖼 faqat rasm {res.get('image_found', 0)}\nBatafsil: /importstatus")
        except (ValueError, sources.SourceError) as e:
            await bot.send_message(chat, f"❌ {e}")
        except Exception as e:  # noqa: BLE001
            logging.exception("import")
            await bot.send_message(chat, f"❌ Import xatosi: {type(e).__name__}: {str(e)[:150]}")
        finally:
            _IMP_RUNNING.discard(job["url"])

    t = asyncio.create_task(go())
    _IMP_TASKS.add(t)
    t.add_done_callback(_IMP_TASKS.discard)


_IMP_TASKS: set = set()


def _jq():
    import runner
    return runner.queue


@router.message(Command("jobs"))
async def jobs_cmd(m: Message, command: CommandObject):
    """Dublyaj navbati (DBda saqlanadi): /jobs [queued|running|failed|done|all]"""
    arg = (command.args or "").strip().lower()
    sts = None if arg == "all" else ([arg] if arg in ("queued", "running", "failed", "done", "cancelled", "held", "quality_review") else ["queued", "running", "held", "failed", "quality_review"])
    rows = _jq().list(25, sts)
    head = f"📋 Navbat {'⏸ PAUZADA' if _jq().paused() else '▶️ ishlayapti'} · parallel: {cfg.get('dub_workers') or 3}"
    if not rows:
        return await m.answer(head + "\nBo'sh.")
    lines = [f"#{r['id']} {r['status']} p{r['priority']} x{r['attempts']} {r['jkey'][:34]}" + (f" — {r['error'][:50]}" if r["error"] else "") for r in rows]
    await m.answer(head + "\n" + "\n".join(lines) + "\n\n/jobpause /jobresume /jobcancel <id> /jobhold <id> /jobunhold <id> /jobretry <id> /jobprio <id> <1-9> /perf")


@router.message(Command("dubqa"))
async def dubqa_cmd(m: Message, command: CommandObject):
    """v6.15: segment darajasidagi dublyaj xatolari. /dubqa — oxirgi hisobotlar; /dubqa <video_id> — tafsilot (bosqich+sabab). Qayta ishlash: /jobretry <id>"""
    import dubflow
    arg = (command.args or "").strip()
    if not arg:
        rows = dubflow.list_ledgers(10)
        if not rows:
            return await m.answer("Hisobot yo'q.")
        return await m.answer("📑 Oxirgi dublyaj hisobotlari:\n" + "\n".join(
            f"{'✅' if ok else '⚠️'} {vid} · dialog {d} · muammo {f}" for vid, _t, ok, d, f in rows) + "\n\n/dubqa <video_id> · qayta ishlash: /jobretry <id>")
    await m.answer(dubflow.ledger_report(arg))


@router.message(Command("jobpause"))
async def jobpause_cmd(m: Message):
    await _jq().pause()
    await m.answer("⏸ Navbat pauzada (ishlayotganlari tugaydi, yangisi olinmaydi). Davom: /jobresume")


@router.message(Command("jobresume"))
async def jobresume_cmd(m: Message):
    await _jq().resume()
    await m.answer("▶️ Navbat davom etmoqda")


async def _job_id_cmd(m: Message, command: CommandObject, fn):
    a = (command.args or "").split()
    if not a or not a[0].isdigit():
        return await m.answer("Job ID kerak (/jobs)")
    await m.answer(await fn(int(a[0]), a))


@router.message(Command("jobcancel"))
async def jobcancel_cmd(m: Message, command: CommandObject):
    await _job_id_cmd(m, command, lambda i, a: _jq().cancel(i))


@router.message(Command("jobhold"))
async def jobhold_cmd(m: Message, command: CommandObject):
    await _job_id_cmd(m, command, lambda i, a: _jq().hold(i, True))


@router.message(Command("jobunhold"))
async def jobunhold_cmd(m: Message, command: CommandObject):
    await _job_id_cmd(m, command, lambda i, a: _jq().hold(i, False))


@router.message(Command("jobretry"))
async def jobretry_cmd(m: Message, command: CommandObject):
    await _job_id_cmd(m, command, lambda i, a: _jq().retry(i))


@router.message(Command("jobprio"))
async def jobprio_cmd(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if len(a) != 2 or not all(x.isdigit() for x in a) or not 1 <= int(a[1]) <= 9:
        return await m.answer("/jobprio <id> <1-9>  (1 = eng birinchi)")
    await m.answer(await _jq().set_priority(int(a[0]), int(a[1])))


@router.message(Command("perf"))
async def perf_cmd(m: Message):
    """Bosqich vaqtlari (oxirgi 200 job): qaysi bosqich eng ko'p vaqt oladi."""
    p = _jq().perf()
    if not p["stages"]:
        return await m.answer("Hali statistika yo'q (job tugagach to'planadi).")
    lines = [f"⏱ Oxirgi joblar: ✅ {p['done']} · ❌ {p['failed']} · muvaffaqiyat {p['success_pct']}%"]
    for k, v in sorted(p["stages"].items(), key=lambda kv: -kv[1]["total"]):
        if k != "total":
            lines.append(f"{k}: o'rtacha {v['avg']}s · maks {v['max']}s · n={v['n']}" + (" 🐢" if k == p["slowest"] else ""))
    if "total" in p["stages"]:
        lines.append(f"JAMI o'rtacha: {p['stages']['total']['avg']}s")
    await m.answer("\n".join(lines))


@router.message(Command("sponsorskip"))
async def sponsorskip_cmd(m: Message, command: CommandObject):
    """/sponsorskip <soniya> [sponsor_id] — sponsorni necha soniyadan keyin o'tkazish mumkin. Asosiy videoga tegmaydi."""
    import sponsor
    a = (command.args or "").split()
    if not a or not a[0].isdigit():
        return await m.answer("Foydalanish: /sponsorskip <soniya 0-120> [sponsor_id]\n0 = darrov o'tkazish mumkin. Standart: /set sponsor_skip_after 5")
    try:
        n = sponsor.set_skip(int(a[0]), a[1] if len(a) > 1 else "")
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    await m.answer(f"✅ {n} ta sponsor slotida o'tkazish vaqti {a[0]} soniya." if n else "Sponsor video slot topilmadi.")


@router.message(Command("sponsordel"))
async def sponsordel_cmd(m: Message, command: CommandObject):
    import sponsor
    sid = (command.args or "").strip()
    if not sid:
        return await m.answer("Foydalanish: /sponsordel <id>  (/sponsors ro'yxatidan)")
    await m.answer("✅ O'chirildi." if sponsor.delete(sid) else "❌ Bunday sponsor yo'q.")


@router.message(Command("disk"))
async def disk_cmd(m: Message):
    """Volume/disk holati: umumiy, band, bo'sh + kutubxona hajmi."""
    import asyncio
    import webvideo
    rep = await asyncio.to_thread(webvideo.disk_report, cfg.get("storage_dir"))
    pct = rep["used"] * 100 // max(rep["total"], 1)
    warn = "\n⚠️ Joy tugayapti! /compress yuboring yoki Railway → Volume hajmini oshiring." if pct >= 85 else ""
    await m.answer(f"💾 Disk: {_mb(rep['used'])} / {_mb(rep['total'])} ({pct}%)\n"
                   f"Bo'sh: {_mb(rep['free'])}\nVideo kutubxonasi: {_mb(rep['library'])}{warn}")


_compress_running = False


@router.message(Command("compress"))
async def compress_cmd(m: Message):
    """Mavjud videolarni fonda siqadi (720p, CRF 27). Sifat sezilarli buzilmaydi, hajm ko'pincha 2-4 baravar kamayadi."""
    global _compress_running
    import asyncio
    import webvideo
    if _compress_running:
        return await m.answer("⏳ Siqish allaqachon ketmoqda.")
    rows = [("ep", r["id"], r["path"]) for r in db.all_episodes()] + [("dub", r["id"], r["path"]) for r in db.all_dubs()]
    rows = [x for x in rows if x[2] and Path(x[2]).exists()]
    if not rows:
        return await m.answer("Siqiladigan video yo'q.")
    await m.answer(f"⏳ {len(rows)} ta video fonda siqilmoqda (ketma-ket). Tugagach xabar beraman.")
    _compress_running = True

    async def work():
        global _compress_running
        saved = n_ok = n_skip = n_fail = 0
        try:
            for kind, rid, path in rows:
                try:
                    r = await asyncio.to_thread(webvideo.compress_for_storage, path)
                    if r["action"] == "compressed":
                        n_ok += 1
                        saved += r["before"] - r["after"]
                        d = (await asyncio.to_thread(webvideo.probe, path))["duration"]
                        (db.set_episode_duration if kind == "ep" else db.set_dub_duration)(rid, d)
                    else:
                        n_skip += 1
                except Exception:
                    n_fail += 1
                    logging.warning("compress xato: %s", path, exc_info=True)
        finally:
            _compress_running = False
        with suppress(Exception):
            await m.answer(f"✅ Siqish tugadi: siqildi {n_ok}, o'zgarmadi {n_skip}, xato {n_fail}\n"
                           f"Tejaldi: {_mb(saved)}")

    task = asyncio.create_task(work())
    _admin_tasks.add(task)
    task.add_done_callback(_admin_tasks.discard)


@router.callback_query(F.data.startswith("pp:"))
async def pay_decide(c: CallbackQuery, bot: Bot):
    """Chekni tasdiqlash/rad etish. Bir marta hal qilinadi (ikkinchi bosish e'tiborsiz)."""
    _, act, pid = c.data.split(":")
    p = db.get_payment(int(pid))
    if not p:
        return await c.answer("Topilmadi", show_alert=True)
    ok = act == "ok"
    if not db.decide_payment(p["id"], "ok" if ok else "no", c.from_user.id):
        return await c.answer("Allaqachon hal qilingan", show_alert=True)
    uid = p["user_id"]
    lang = db.get_lang(uid) or "uz"
    if ok:
        until = db.add_premium(uid, p["days"])
        msg = (f"✅ To'lov tasdiqlandi! Premium {p['days']} kunga yoqildi." if lang != "ru"
               else f"✅ Платёж подтверждён! Premium включён на {p['days']} дн.")
    else:
        msg = ("❌ To'lov tasdiqlanmadi. Savol bo'lsa admin bilan bog'laning." if lang != "ru"
               else "❌ Платёж не подтверждён. Свяжитесь с админом.")
    with suppress(Exception):
        await bot.send_message(uid, msg)
    mark = "✅ TASDIQLANDI" if ok else "❌ RAD ETILDI"
    with suppress(Exception):
        await c.message.edit_caption(caption=(c.message.caption or "") + f"\n\n{mark} ({c.from_user.id})", reply_markup=None)
    await c.answer(mark)


@router.message(Command("payments"))
async def payments_cmd(m: Message):
    rows = db.pending_payments()
    if not rows:
        return await m.answer("Kutilayotgan to'lov yo'q.")
    await m.answer("\n".join(f"№{r['id']} · user {r['user_id']} · {r['plan']} · {r['amount']} so'm" for r in rows[:30])
                   + "\n\nChek xabaridagi tugmalar orqali tasdiqlang.")


@router.message(Command("card"))
async def card_cmd(m: Message, command: CommandObject):
    """/card 8600123412341234 | Ism Familiya  — karta raqami va egasi."""
    arg = (command.args or "").strip()
    if not arg:
        c = cfg.card_info()
        return await m.answer("Foydalanish: /card <16 raqam> | <egasi>\n/cardprice <reja> <so'm>\n"
                              + (f"Hozir: {cfg.fmt_card(c['number'])} {c['holder']} {c['prices']}" if c else "Hozir: sozlanmagan"))
    num, _, holder = arg.partition("|")
    num = re.sub(r"\D", "", num)
    if len(num) < 12 or len(num) > 19:
        return await m.answer("❌ Karta raqami noto'g'ri (12–19 raqam).")
    db.set_setting("card_number", num)
    db.set_setting("card_holder", holder.strip()[:60])
    await m.answer("✅ Karta saqlandi. Endi narx qo'ying: /cardprice week 25000")


@router.message(Command("cardprice"))
async def cardprice_cmd(m: Message, command: CommandObject):
    parts = (command.args or "").split()
    pl = cfg.plans()
    if len(parts) != 2 or parts[0] not in pl or not parts[1].isdigit():
        return await m.answer(f"Foydalanish: /cardprice <reja> <so'm>\nRejalar: {', '.join(pl)}   (0 = o'chirish)")
    import json
    try:
        cur = json.loads(db.get_setting("card_prices") or "{}")
    except Exception:
        cur = {}
    if int(parts[1]) > 0:
        cur[parts[0]] = int(parts[1])
    else:
        cur.pop(parts[0], None)
    db.set_setting("card_prices", json.dumps(cur))
    await m.answer(f"✅ Saqlandi: {cur}")


def _vip_kb(sid: int) -> InlineKeyboardMarkup:
    b = InlineKeyboardButton
    return InlineKeyboardMarkup(inline_keyboard=[
        [b(text="👑 Hammasi Premium", callback_data=f"vp:f:{sid}:0"), b(text="🆓 Hammasi bepul", callback_data=f"vp:a:{sid}:0")],
        [b(text="🆓 1–3 bepul, qolgani 👑", callback_data=f"vp:f:{sid}:3"), b(text="🆓 1–5 bepul, qolgani 👑", callback_data=f"vp:f:{sid}:5")],
        [b(text="🆓 1–10 bepul, qolgani 👑", callback_data=f"vp:f:{sid}:10"), b(text="⬅️ Ro'yxat", callback_data="vp:l:0:0")]])


def _vip_text(sid: int) -> str:
    s = db.get_series(sid)
    n, v = db.premium_summary(sid)
    return f"🎬 {s['title_uz']}\nQismlar: {n} · 👑 Premium: {v} · 🆓 Bepul: {n - v}\n\nTanlang:"


@router.message(Command("vip"))
async def vip_cmd(m: Message, command: CommandObject):
    """/vip — tugmali menyu. Yoki: /vip <serial_id> <qism|all|from N> <on|off>
    (/vip 1 all on · /vip 1 5 off · /vip 1 from 6 on = 6-qismdan boshlab Premium)."""
    a = (command.args or "").split()
    if not a:
        rows = db.list_series()
        if not rows:
            return await m.answer("Serial yo'q.")
        kb = [[InlineKeyboardButton(text=f"{'👑 ' if db.premium_summary(r['id'])[1] else ''}{r['title_uz'][:40]}",
                                    callback_data=f"vp:s:{r['id']}:0")] for r in rows[:40]]
        return await m.answer("Qaysi kinoni Premium qilamiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    if len(a) == 4 and a[0].isdigit() and a[1] == "from" and a[2].isdigit() and a[3] in ("on", "off"):
        if a[3] == "on":
            n = db.set_premium_from(int(a[0]), max(int(a[2]) - 1, 0))
            return await m.answer(f"✅ {int(a[2])}-qismdan boshlab 👑 Premium ({n} yozuv).")
        n = db.set_premium_only(int(a[0]), None, False)
        return await m.answer(f"✅ Hammasi bepul ({n}).")
    if len(a) != 3 or not a[0].isdigit() or a[2] not in ("on", "off") or not (a[1] == "all" or a[1].isdigit()):
        return await m.answer("Foydalanish: /vip  (tugmali menyu)\n/vip <serial_id> <qism|all> <on|off>\n/vip <serial_id> from <N> on")
    n = db.set_premium_only(int(a[0]), None if a[1] == "all" else int(a[1]), a[2] == "on")
    await m.answer(f"✅ {n} ta yozuv yangilandi ({'👑 faqat Premium' if a[2] == 'on' else 'bepul'}).")


@router.callback_query(F.data.startswith("vp:"))
async def vip_cb(c: CallbackQuery):
    _, act, sid, n = c.data.split(":")
    sid, n = int(sid), int(n)
    if act == "l":
        rows = db.list_series()
        kb = [[InlineKeyboardButton(text=f"{'👑 ' if db.premium_summary(r['id'])[1] else ''}{r['title_uz'][:40]}",
                                    callback_data=f"vp:s:{r['id']}:0")] for r in rows[:40]]
        return await c.message.edit_text("Qaysi kinoni Premium qilamiz?", reply_markup=InlineKeyboardMarkup(inline_keyboard=kb))
    if not db.get_series(sid):
        return await c.answer("Serial topilmadi", show_alert=True)
    if act == "f":
        db.set_premium_from(sid, n)
    elif act == "a":
        db.set_premium_only(sid, None, False)
    with suppress(TelegramBadRequest):
        await c.message.edit_text(_vip_text(sid), reply_markup=_vip_kb(sid))
    await c.answer("✅" if act != "s" else "")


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
