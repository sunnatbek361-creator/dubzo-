"""Qism va dublyajlarni saqlash (aiogram'ga bog'liq emas — testlanadi).

Har bir video Mini App uchun tayyorlanadi: faststart (davomiylik darrov ma'lum, tez boshlanadi) va brauzer kodeki.
"""
import asyncio
import logging
import shutil
import time
from pathlib import Path

import config as cfg
import db
import pipeline
import runner
import webvideo
from runner import Job


async def store_dub(src: str, job: Job) -> int:
    dest = Path(cfg.get("storage_dir")) / "dubs" / f"u{job.user_id}" / f"{int(time.time())}_{job.target}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(shutil.copy, src, dest)
    try:
        dur = (await asyncio.to_thread(webvideo.ensure_web_ready, str(dest)))["duration"]   # faststart + brauzer kodeki
    except Exception:
        logging.exception("webvideo (dub) ishlamadi")
        try:
            dur = await asyncio.to_thread(pipeline.probe_duration, str(dest))
        except Exception:
            dur = 0.0
    return db.add_dub(job.user_id, job.title or "Dublyaj video", job.target, job.mode, str(dest), dur)


# ---------- Saqlash + backup kanal ----------
async def store_episode(bot, src: str, job: Job):
    dest = Path(cfg.get("storage_dir")) / f"s{job.series_id}" / f"e{job.ep:03d}_{job.target}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    await asyncio.to_thread(shutil.copy, src, dest)
    duration = 0.0
    try:  # Mini App uchun: faststart + brauzer kodeki + davomiylik (00:00 va sekin yuklanish sababi)
        duration = (await asyncio.to_thread(webvideo.ensure_web_ready, str(dest)))["duration"]
    except Exception:
        logging.exception("webvideo (qism) ishlamadi — fayl asl holida saqlandi")
    msg_id, file_id = 0, ""
    backup = runner.parse_chat_id(cfg.get("backup_channel_id"))
    if backup is not None:
        s = db.get_series(job.series_id)
        send_src = str(dest)
        shrunk_tmp = None
        try:
            if dest.stat().st_size > 49 * 1024 * 1024:
                shrunk_tmp = await asyncio.to_thread(pipeline.shrink, str(dest))
                send_src = shrunk_tmp
            sent = await bot.send_video(
                backup, _fsinput(send_src), protect_content=True,
                caption=f"#s{job.series_id} #e{job.ep:03d} #{job.target}\n{s['title_uz']} — {job.ep}")
            msg_id, file_id = sent.message_id, sent.video.file_id
        except Exception as e:
            logging.exception("backup failed")
            try:
                await bot.send_message(job.chat_id, f"⚠️ Backup kanalga yuborilmadi: {type(e).__name__}: {str(e)[:160]}")
            except Exception:
                pass
        finally:
            if shrunk_tmp and shrunk_tmp != str(dest):
                Path(shrunk_tmp).unlink(missing_ok=True)
    db.upsert_episode(job.series_id, job.ep, job.target, str(dest), msg_id, file_id, duration)


def _fsinput(path: str):
    from aiogram.types import FSInputFile
    return FSInputFile(path)
