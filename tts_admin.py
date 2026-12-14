"""Telegram admin: TTS provayderlari. Faqat adminlar. API kalitlari hech qachon xabarlarda ko'rsatilmaydi va
bu yerdan kiritilmaydi (faqat .env / Railway Variables).

OGOHLANTIRISH: bu fayl aiogram'ga bog'liq va ishlab chiqish muhitida (aiogram o'rnatilmagan) ISHGA TUSHIRILMAGAN —
faqat sintaksis tekshirilgan. Mantiq tts/admin_logic.py va TTSManager'da (testlangan).
"""
import asyncio
import html
import logging
import tempfile
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, FSInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

import tts
from admin import IsAdmin
from tts import admin_logic as al

router = Router()
router.message.filter(IsAdmin())
router.callback_query.filter(IsAdmin())
log = logging.getLogger("tts.admin")

CB = "tts:"


def _kb(mgr) -> InlineKeyboardMarkup:
    st = mgr.status()
    rows = []
    row = []
    for p in st["providers"]:
        if not p["configured"]:
            continue
        row.append(InlineKeyboardButton(text=("⏸ " if not p["enabled"] else "✅ ") + p["name"],
                                        callback_data=f"{CB}toggle:{p['name']}"))
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    rows.append([InlineKeyboardButton(text=("• " if st["mode"] == "auto" else "") + "Avto", callback_data=f"{CB}mode:auto")] +
                [InlineKeyboardButton(text=("• " if st["mode"] == "manual" and st["manual"] == f else "") + f"Qo'lda: {f}",
                                      callback_data=f"{CB}pick:{f}") for f in sorted({p['family'] for p in st['providers'] if p['configured']})][:3])
    rows.append([InlineKeyboardButton(text="🩺 API tekshirish", callback_data=f"{CB}check"),
                 InlineKeyboardButton(text="📊 Statistika", callback_data=f"{CB}stats")])
    rows.append([InlineKeyboardButton(text="🎤 Ovozlar", callback_data=f"{CB}voices"),
                 InlineKeyboardButton(text="🔊 Sinov", callback_data=f"{CB}testmenu")])
    rows.append([InlineKeyboardButton(text="⬅️ Asosiy panel", callback_data="adm:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show(c: CallbackQuery, text: str, kb: InlineKeyboardMarkup):
    try:
        await c.message.edit_text(text, reply_markup=kb, parse_mode="HTML")
    except Exception:
        await c.message.answer(text, reply_markup=kb, parse_mode="HTML")


@router.message(Command("tts"))
async def tts_panel(m: Message):
    mgr = tts.get_manager()
    await m.answer(al.render_status(mgr.status(), mgr.env.get("last_translator")), reply_markup=_kb(mgr), parse_mode="HTML")


@router.callback_query(F.data.startswith(CB))
async def tts_cb(c: CallbackQuery, bot: Bot):
    mgr = tts.get_manager()
    parts = c.data[len(CB):].split(":", 1)
    action, arg = parts[0], (parts[1] if len(parts) > 1 else "")
    try:
        if action == "home":
            pass
        elif action == "toggle":
            mgr.toggle(arg)
        elif action == "mode":
            mgr.set_mode("auto")
        elif action == "pick":
            mgr.set_mode("manual", arg)
        elif action == "check":
            await c.answer("⏳ Tekshirilmoqda...")
            res = await mgr.check_all()
            return await _show(c, al.render_check(res), InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ TTS", callback_data=f"{CB}home")]]))
        elif action == "stats":
            return await _show(c, al.render_stats(mgr.status(), al.usage_rows(mgr)), InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ TTS", callback_data=f"{CB}home")]]))
        elif action == "voices":
            return await _show(c, al.render_voices(mgr.list_voices()), InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="⬅️ TTS", callback_data=f"{CB}home")]]))
        elif action == "testmenu":
            rows = [[InlineKeyboardButton(text=f"🔊 {p['name']}", callback_data=f"{CB}test:{p['name']}")]
                    for p in mgr.status()["providers"] if p["configured"]]
            rows.append([InlineKeyboardButton(text="⬅️ TTS", callback_data=f"{CB}home")])
            return await _show(c, "Qaysi provayderni sinaymiz? (bir qisqa gap, ~35 belgi sarflanadi)",
                               InlineKeyboardMarkup(inline_keyboard=rows))
        elif action == "test":
            await c.answer("⏳ Sinov...")
            return await _send_test(c.message, mgr, arg, "female")
    except ValueError as e:
        await c.answer(str(e)[:150], show_alert=True)
        return
    await c.answer()
    await _show(c, al.render_status(mgr.status(), mgr.env.get("last_translator")), _kb(mgr))


async def _to_mp3(src: Path) -> Path:
    if src.suffix == ".mp3":
        return src
    dst = src.with_suffix(".mp3")
    proc = await asyncio.create_subprocess_exec("ffmpeg", "-y", "-i", str(src), "-b:a", "128k", str(dst),
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
    await proc.wait()
    return dst if proc.returncode == 0 and dst.exists() else src


async def _send_test(m: Message, mgr, provider: str, gender: str, text: str = al.TEST_TEXT):
    with tempfile.TemporaryDirectory(prefix="tts_test_") as td:       # vaqtinchalik fayllar avtomatik o'chadi
        try:
            path, voice = await mgr.synthesize_text(text, "uz", gender, Path(td), provider=provider or None)
        except Exception as e:
            return await m.answer(f"❌ Sinov muvaffaqiyatsiz: {html.escape(tts.redact.scrub(e))[:300]}")
        path = await _to_mp3(path)
        cap = f"{voice.provider} · {voice.ref} · {voice.gender}"
        if path.suffix == ".mp3":
            await m.answer_audio(FSInputFile(path), caption=cap)
        else:
            await m.answer_document(FSInputFile(path), caption=cap)


@router.message(Command("ttsvoices"))
async def tts_voices(m: Message, command: CommandObject):
    mgr = tts.get_manager()
    scope = (command.args or "").strip()
    binds = mgr.bindings.list(scope) if scope else None
    await m.answer(al.render_voices(mgr.list_voices(), binds), parse_mode="HTML")


@router.message(Command("ttsvoice"))
async def tts_voice(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if len(a) != 2:
        return await m.answer("/ttsvoice REF male|female|neutral|auto\nREF: /ttsvoices dagi <code>provayder:ovoz</code>",
                              parse_mode="HTML")
    try:
        tts.get_manager().set_voice_gender(a[0], a[1].lower())
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    await m.answer(f"✅ {html.escape(a[0])} → {html.escape(a[1].lower())}", parse_mode="HTML")


@router.message(Command("ttsbind"))
async def tts_bind(m: Message, command: CommandObject):
    a = (command.args or "").split()
    if len(a) != 3:
        return await m.answer("/ttsbind SCOPE PERSONAJ REF\nmasalan: /ttsbind series:12 M_Jon voicelab:12")
    try:
        tts.get_manager().bind_speaker(a[0], a[1], a[2])
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    await m.answer("✅ Personaj ovozi saqlandi (qismlar bo'ylab o'zgarmaydi).")


@router.message(Command("ttstest"))
async def tts_test(m: Message, command: CommandObject):
    a = (command.args or "").split(maxsplit=2)
    prov = a[0] if a else ""
    gender = a[1] if len(a) > 1 and a[1] in ("male", "female", "neutral") else "female"
    text = a[2] if len(a) > 2 else al.TEST_TEXT
    await _send_test(m, tts.get_manager(), prov, gender, text[:200])


@router.message(Command("ttsstats"))
async def tts_stats(m: Message):
    mgr = tts.get_manager()
    await m.answer(al.render_stats(mgr.status(), al.usage_rows(mgr)), parse_mode="HTML")


# ---------- Kalitlarni bot orqali kiritish ----------
import os  # noqa: E402

from tts import keystore  # noqa: E402


async def _secret_cmd(m: Message, reply: str):
    """Kalit yozilgan xabarni DARHOL o'chiradi (private chatda bot kiruvchi xabarni o'chira oladi)."""
    deleted = True
    try:
        await m.delete()
    except Exception:
        deleted = False
    tts.reset_manager()          # yangi kalitlar bilan provayderlar qayta quriladi
    await m.answer(reply + ("" if deleted else "\n⚠️ Xabarni o'chira olmadim — o'zingiz o'chiring!"))


@router.message(Command("setkey"))
async def cmd_setkey(m: Message, command: CommandObject):
    import db
    await _secret_cmd(m, keystore.cmd_setkey(db, command.args or ""))


@router.message(Command("delkey"))
async def cmd_delkey(m: Message, command: CommandObject):
    import db
    await _secret_cmd(m, keystore.cmd_delkey(db, command.args or ""))


@router.message(Command("importkeys", "importenv"))
async def cmd_importkeys(m: Message, command: CommandObject, bot: Bot):
    import config as cfg
    import db
    text = command.args or ""
    reply, saved = keystore.cmd_import_ex(db, text)
    await _secret_cmd(m, reply)
    if "webapp_url" in saved or "public_url" in saved:
        from admin import refresh_menu_button
        await refresh_menu_button(bot)
        await m.answer(f"📱 Mini App manzili: {cfg.webapp_url() or '—'}")


@router.message(Command("keys"))
async def cmd_keys(m: Message):
    import db
    await m.answer(keystore.cmd_keys(db, dict(os.environ)))


# ---------- v6.6: doimiy personajlar (serial bo'yicha) ----------
@router.message(Command("characters"))
async def cmd_characters(m: Message, command: CommandObject):
    import characters
    a = (command.args or "").strip()
    if not a.isdigit():
        return await m.answer("/characters <serial_id> — serialning doimiy personajlari va ovozlari")
    rows = characters.list_chars(int(a))
    if not rows:
        return await m.answer("Bu serialda hali personaj yo'q (dublyajdan keyin paydo bo'ladi).")
    out = [f"🎭 Serial {a}: {len(rows)} personaj"]
    for r in rows[:40]:
        v = f"{r['voice_provider']}:{r['voice_id']}" if r["voice_id"] else "ovoz hali tanlanmagan"
        flag = ((" ✅admin" if r["approved_by_admin"] else "") + (" 🔒" if r.get("admin_locked") else "")
                + (" ⚠️tasdiq kerak" if r["needs_review"] else "") + (" ❔speaker_uncertain" if r.get("speaker_uncertain") else ""))
        out.append(f"c{r['character_id']} · {html.escape(r['character_name'])} · {r['voice_gender']} · "
                   f"F0≈{r['f0']:.0f} · {html.escape(v)}{flag}")
        if r["note"] and r["needs_review"]:
            out.append("   ↳ " + html.escape(r["note"]))
    out.append("\n/charvoice c<ID> REF · /charname c<ID> NOM · /charapprove c<ID> · /charmerge c<ID> c<ID> · /charlock c<ID> [off] · /charsplit c<ID> · /charhist c<ID>")
    await m.answer("\n".join(out), parse_mode="HTML")


def _cid(s: str):
    s = (s or "").lower().lstrip("c")
    return int(s) if s.isdigit() else None


@router.message(Command("charvoice"))
async def cmd_charvoice(m: Message, command: CommandObject):
    import characters
    a = (command.args or "").split()
    cid = _cid(a[0]) if a else None
    row = characters.get(cid) if cid else None
    if len(a) != 2 or not row:
        return await m.answer("/charvoice c<ID> REF   (REF: /ttsvoices dagi provayder:ovoz)")
    try:
        tts.get_manager().bind_speaker(f"series:{row['series_id']}", characters.key(cid), a[1])
    except ValueError as e:
        return await m.answer(f"❌ {e}")
    characters.sync_voice(cid, a[1], row["voice_gender"], 1.0, True)
    await m.answer("✅ Ovoz admin tomonidan tasdiqlandi — keyingi qismlarda avtomatik o'zgarmaydi.")


@router.message(Command("charname"))
async def cmd_charname(m: Message, command: CommandObject):
    import characters
    a = (command.args or "").split(maxsplit=1)
    cid = _cid(a[0]) if a else None
    if len(a) != 2 or not cid or not characters.rename(cid, a[1]):
        return await m.answer("/charname c<ID> Nom")
    await m.answer("✅ Nom saqlandi.")


@router.message(Command("charapprove"))
async def cmd_charapprove(m: Message, command: CommandObject):
    import characters
    cid = _cid((command.args or "").strip())
    await m.answer("✅ Tasdiqlandi." if cid and characters.approve(cid) else "/charapprove c<ID>")


@router.message(Command("charmerge"))
async def cmd_charmerge(m: Message, command: CommandObject):
    import characters
    a = (command.args or "").split()
    if len(a) != 2 or not _cid(a[0]) or not _cid(a[1]):
        return await m.answer("/charmerge c<MANBA> c<MAQSAD> — bir personaj ikkiga bo'lingan bo'lsa birlashtiradi")
    await m.answer("✅ " + characters.merge(_cid(a[0]), _cid(a[1])))


@router.message(Command("charlock"))
async def cmd_charlock(m: Message, command: CommandObject):
    import characters
    a = (command.args or "").split()
    cid = _cid(a[0]) if a else None
    if not cid or not characters.lock(cid, not (len(a) > 1 and a[1].lower() == "off")):
        return await m.answer("/charlock c<ID> [off] — personaj profili va ovozini qulflash")
    await m.answer("🔒 Qulflandi." if not (len(a) > 1 and a[1].lower() == "off") else "🔓 Qulf ochildi.")


@router.message(Command("charsplit"))
async def cmd_charsplit(m: Message, command: CommandObject):
    import characters
    cid = _cid((command.args or "").strip())
    await m.answer(characters.split(cid) if cid else "/charsplit c<ID> — noto'g'ri birlashgan personajni ajratish")


@router.message(Command("charhist"))
async def cmd_charhist(m: Message, command: CommandObject):
    import characters
    cid = _cid((command.args or "").strip())
    if not cid or not characters.get(cid):
        return await m.answer("/charhist c<ID>")
    h = characters.history(cid)
    out = [f"c{cid}: {len(h['appearances'])} ta ko'rinish, {len(h['voices'])} ta ovoz o'zgarishi"]
    for a in h["appearances"][-10:]:
        out.append(f"  {a['episode'] or '?'}-qism {a['label']} · {a['seconds']:.0f}s · {a['how']}")
    for v in h["voices"][-5:]:
        out.append(f"  🎙 {html.escape(v['voice_provider'])}:{html.escape(v['voice_id'])} ({v['changed_by']}, {v['reason']})")
    await m.answer("\n".join(out), parse_mode="HTML")


# ---------- v6.7: provayder registry + router (yangi provayderlar uchun) ----------
@router.message(Command("providers"))
async def cmd_providers(m: Message):
    import providers
    await m.answer(providers.report()[:3900])


@router.message(Command("provadd"))
async def cmd_provadd(m: Message, command: CommandObject):
    import providers
    a = (command.args or "").split()
    if len(a) < 2:
        return await m.answer("/provadd <tur> <nom> [https-endpoint] [priority] [kvota/kun] [rate/min] [parallel]\nTur: " + " | ".join(providers.KINDS)
                              + "\nKalit: /provkey <nom> <KALIT> (xabar o'chiriladi). Kalit soniga limit yo'q.")
    try:
        ep = a[2] if len(a) > 2 and a[2].startswith("http") else ""
        nums = [x for x in a[2:] if not x.startswith("http")]
        nums = [int(x) for x in nums]
        providers.add_provider(a[0], a[1], ep, *nums[:4])
    except (ValueError, TypeError) as e:
        return await m.answer(f"❌ {e}")
    await m.answer("✅ Provayder qo'shildi. Kalit: /provkey " + html.escape(a[1].lower()) + " <KALIT>")


@router.message(Command("provkey"))
async def cmd_provkey(m: Message, command: CommandObject):
    import providers
    a = (command.args or "").split()
    try:
        if len(a) < 2:
            raise ValueError("/provkey <provayder> <KALIT> [yorliq]")
        kid = providers.add_key(a[0], a[1], a[2] if len(a) > 2 else "")
        reply = f"✅ Kalit #{kid} shifrlab saqlandi (qiymat ko'rsatilmaydi)."
    except Exception as e:  # noqa: BLE001
        reply = f"❌ {type(e).__name__}: {str(e)[:120]}".replace(a[1] if len(a) > 1 else "\0", "***")
    await _secret_cmd(m, reply)


def _prov_toggle(on: bool):
    async def h(m: Message, command: CommandObject):
        import providers
        n = (command.args or "").strip()
        try:
            if n.isdigit():
                ok = providers.key_enabled(int(n), on)
                return await m.answer("✅" if ok else "❌ kalit topilmadi")
            providers.set_enabled(n, on)
            await m.answer("✅ Yoqildi." if on else "⏸ Vaqtincha o'chirildi.")
        except ValueError as e:
            await m.answer(f"❌ {e}   (/provon <nom> yoki kalit uchun /provon <kalit_id>)")
    return h


router.message.register(_prov_toggle(True), Command("provon"))
router.message.register(_prov_toggle(False), Command("provoff"))


@router.message(Command("provprio"))
async def cmd_provprio(m: Message, command: CommandObject):
    import providers
    a = (command.args or "").split()
    try:
        providers.set_priority(a[0], int(a[1]))
        await m.answer("✅ Priority o'zgardi (kichik raqam = birinchi).")
    except (ValueError, IndexError):
        await m.answer("/provprio <nom> <son>")


@router.message(Command("provdel"))
async def cmd_provdel(m: Message, command: CommandObject):
    import providers
    try:
        providers.delete_provider((command.args or "").strip())
        await m.answer("🗑 O'chirildi (kalitlari ham).")
    except ValueError as e:
        await m.answer(f"❌ {e}")


@router.message(Command("provtest"))
async def cmd_provtest(m: Message, command: CommandObject):
    """Endpoint ochiqligini tekshiradi: bitta GET, SSRF himoyali, KALITSIZ (redirect orqali kalit sizib chiqmasligi uchun).
    Kalitning yaroqliligi haqiqiy chaqiruvda (router) aniqlanadi: 401/403 -> kalit avtomatik o'chiriladi."""
    import netsafe
    import providers
    try:
        p = providers._prov((command.args or "").strip())  # noqa: SLF001
        if not p["endpoint"]:
            return await m.answer("Endpoint kiritilmagan.")
        url, body, ctype = await netsafe.fetch(p["endpoint"], max_bytes=20000, timeout=10, accept_prefix=("",))
        await m.answer(f"✅ Endpoint javob berdi ({ctype or '?'}, {len(body)} bayt). Kalitsiz tekshirildi.")
    except Exception as e:  # noqa: BLE001
        await m.answer(f"❌ {type(e).__name__}: {str(e)[:100]}")
