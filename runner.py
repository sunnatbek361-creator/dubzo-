"""Botni polling yoki webhook rejimida ishga tushirish va ish vaqtida almashtirish."""
import asyncio
import hashlib
import logging
import os
import tempfile
from contextlib import suppress

import aiohttp
from dataclasses import dataclass
from aiogram import Bot, Dispatcher
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import FSInputFile

import config as cfg
import db

@dataclass
class Job:
    chat_id: int
    user_id: int
    lang: str
    file_id: str
    target: str
    mode: str  # bg | only | raw
    series_id: int = 0  # >0 bo'lsa: katalogga saqlanadi
    ep: int = 0
    title: str = ""
    local_path: str = ""  # web orqali yuklangan fayl (Telegram 20 MB chegarasiz)
    uniq: str = ""        # Telegram file_unique_id: bir xil faylni qayta yuborish dublikat deb topiladi (file_id har safar boshqa)


dp = Dispatcher(storage=MemoryStorage())
bot: Bot | None = None
import jobqueue  # noqa: E402
queue = jobqueue.JobQueue(Job)        # doimiy (DB) navbat: asyncio.Queue bilan mos API
_poll_task: asyncio.Task | None = None


def hook_secret() -> str:
    return hashlib.sha256(("hook:" + cfg.TOKEN).encode()).hexdigest()[:32]


async def use_polling(persist: bool = True):
    """persist=False: vaqtincha zaxira (adminning tanlagan rejimi bazada o'zgarmaydi)."""
    global _poll_task
    if _poll_task and not _poll_task.done():
        if persist:
            cfg.put("mode", "polling")
        return
    await bot.delete_webhook(drop_pending_updates=False)
    _poll_task = asyncio.create_task(dp.start_polling(bot, handle_signals=False, close_bot_session=False))
    if persist:
        cfg.put("mode", "polling")
    logging.info("Rejim: polling")


async def stop_polling():
    t = _poll_task
    if not t or t.done():
        return
    for _ in range(6):
        if t.done():
            return
        try:
            await asyncio.wait_for(dp.stop_polling(), timeout=15)
            break
        except RuntimeError:  # polling hali to'liq boshlanmagan bo'lishi mumkin: biroz kutib qayta urinamiz
            await asyncio.sleep(0.5)
        except asyncio.TimeoutError:
            break
    await asyncio.wait([t], timeout=10)


async def _reachable(base: str) -> bool:
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=6)) as s:
            async with s.get(base.rstrip("/") + "/api/config") as r:
                return r.status == 200
    except Exception:
        return False


async def use_webhook(base: str, retries: int = 1, persist_url: bool = True):
    """Manzil ishlayotganini tekshirib, so'ng webhook o'rnatadi (xato manzil botni o'chirib qo'ymasin)."""
    base = base.rstrip("/")
    if not base.startswith("https://"):
        raise RuntimeError("Manzil https:// bilan boshlanishi kerak")
    for _ in range(retries):
        if await _reachable(base):
            break
        await asyncio.sleep(2)
    else:
        raise RuntimeError(f"{base}/api/config javob bermadi. Server ochiq va manzil to'g'rimi?")
    await stop_polling()
    await bot.set_webhook(f"{base}/tg/{hook_secret()}", secret_token=hook_secret(),
                          allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=False)
    cfg.put("mode", "webhook")
    if persist_url:  # avto-tunnel manzili vaqtinchalik: uni doimiy public_url qilib saqlamaymiz
        cfg.put("public_url", base)
    logging.info("Rejim: webhook %s", base)


async def delete_hook():
    await bot.delete_webhook(drop_pending_updates=False)
    await use_polling()


def current_mode() -> str:
    """Hozir haqiqatda ishlayotgan rejim: polling yoki webhook (Telegram'dan so'ralmasdan, taxminiy)."""
    return "polling" if (_poll_task and not _poll_task.done()) else "webhook"


async def hook_info() -> dict:
    """Admin panel uchun: sozlangan rejim, faol rejim va Telegram webhook holati."""
    info = {"setting": (cfg.get("mode") or "auto").lower(), "active": current_mode(),
            "public_url": cfg.public_url(), "webhook": "", "pending": 0, "error": ""}
    try:
        wi = await bot.get_webhook_info()
        info.update(webhook=wi.url or "", pending=wi.pending_update_count or 0,
                    error=wi.last_error_message or "")
    except Exception as e:
        info["error"] = f"{type(e).__name__}: {e}"
    return info


async def apply_mode(mode: str, url: str = "") -> str:
    """Admin tanlovini darhol qo'llaydi. Xatoda RuntimeError (matni adminga ko'rsatiladi).

    polling — webhook o'chiriladi, bot Telegram'dan o'zi so'rab oladi (ommaviy manzil shart emas)
    webhook — Telegram xabarlarni serverga o'zi yuboradi (https manzil kerak)
    auto    — manzil topilsa webhook, aks holda polling (qayta ishga tushganda ham shunday)
    """
    mode = (mode or "").strip().lower()
    if mode not in ("polling", "webhook", "auto"):
        raise RuntimeError("Rejim: polling | webhook | auto")
    if mode == "polling":
        await bot.delete_webhook(drop_pending_updates=False)
        await use_polling()
        return "📡 Polling rejimi yoqildi (webhook o'chirildi)."
    base = (url or cfg.public_url() or cfg.webapp_url() or "").strip().rstrip("/")
    persist_url = bool(url) or base == cfg.public_url()
    if mode == "webhook":
        if not base:
            raise RuntimeError("Webhook uchun https:// manzil kerak. Manzilni kiriting yoki Polling'ni tanlang.")
        await use_webhook(base, retries=3, persist_url=persist_url)
        return f"🌐 Webhook rejimi yoqildi:\n{base}/tg/…"
    cfg.put("mode", "auto")
    if base:
        try:
            await use_webhook(base, retries=3, persist_url=persist_url)
            cfg.put("mode", "auto")
            return f"♻️ Avto rejim: manzil topildi, webhook yoqildi ({base})."
        except Exception as e:
            logging.warning("Avto rejim: webhook bo'lmadi (%s), polling", e)
    await use_polling()
    cfg.put("mode", "auto")
    return "♻️ Avto rejim: ommaviy manzil yo'q — polling ishlayapti."


_bg: set = set()


def apply_mode_bg(mode: str, url: str, reply):
    """Rejimni alohida vazifada almashtiradi.

    Polling ichida ishlayotgan buyruq ichidan polling'ni to'xtatish "o'zini kutib qolish"ga olib kelishi mumkin,
    shuning uchun buyruq darhol tugaydi, almashtirish esa fonda bajariladi va natija `reply(note)` bilan yuboriladi.
    """
    async def job():
        await asyncio.sleep(0.4)
        try:
            note = await apply_mode(mode, url)
        except Exception as e:
            note = f"❌ {e}"
        with suppress(Exception):
            await reply(note)

    t = asyncio.create_task(job())
    _bg.add(t)
    t.add_done_callback(_bg.discard)


async def autostart():
    mode = (cfg.get("mode") or "auto").lower()
    base = cfg.public_url()
    try:
        if mode == "polling":
            await use_polling()
        elif not base:
            await use_polling(persist=False)
        else:
            await use_webhook(base, retries=8)
    except Exception:
        logging.exception("Webhook o'rnatilmadi, polling'ga o'tildi")
        await use_polling(persist=False)
        # Tanlangan rejim (webhook/auto) saqlanib qoladi: manzil tiklansa keyingi ishga tushishda ishlaydi.


def parse_chat_id(raw: str | None) -> int | str | None:
    s = (raw or "").strip()
    if not s:
        return None
    if s.lstrip("-").isdigit():
        return int(s)
    return s


async def send_db_backup(target_bot: Bot | None, extra_chat_id: int | str | None = None) -> tuple[bool, str]:
    """Bazadan xavfsiz nusxa olib, backup kanalga va/yoki adminga yuboradi."""
    if not target_bot:
        return False, "Bot ulanmagan"
    targets: list[int | str] = []
    backup = parse_chat_id(cfg.get("backup_channel_id"))
    if backup is not None:
        targets.append(backup)
    if extra_chat_id is not None and extra_chat_id not in targets:
        targets.append(extra_chat_id)
    if not targets:
        return False, "backup_channel_id kiritilmagan"

    fd, tmp_path = tempfile.mkstemp(prefix="dubzo_backup_", suffix=".db")
    os.close(fd)
    ok_any = False
    last_err = ""
    try:
        await asyncio.to_thread(db.snapshot, tmp_path)
        for chat in targets:
            try:
                await target_bot.send_document(chat, FSInputFile(tmp_path, filename="dubzo_backup.db"), caption="#db backup")
                ok_any = True
            except Exception as e:
                last_err = f"{type(e).__name__}: {e}"
                logging.exception("db backup failed for %s", chat)
    finally:
        with suppress(OSError):
            os.remove(tmp_path)
    return (True, "OK") if ok_any else (False, last_err or "Yuborib bo'lmadi")
