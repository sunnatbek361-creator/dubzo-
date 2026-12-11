"""Qism va dublyajlarni saqlash (aiogram'ga bog'liq emas — testlanadi).

Har bir video Mini App uchun tayyorlanadi: faststart (davomiylik darrov ma'lum, tez boshlanadi) va brauzer kodeki.
"""
import asyncio
import hashlib
import logging
import re
import shutil
import time
from pathlib import Path

import config as cfg
import db
import pipeline
import runner
import webvideo
from runner import Job


async def _shrink(path: str) -> float | None:
    """Joy tejash: saqlangan videoni siqadi (o'chirilgan bo'lsa jim o'tadi). Yangi davomiylikni qaytaradi."""
    if str(cfg.get("store_compress", "1")) != "1":
        return None
    try:
        r = await asyncio.to_thread(webvideo.compress_for_storage, path)
        if r["action"] == "compressed":
            logging.info("siqildi %s: %.1f -> %.1f MB", path, r["before"] / 1e6, r["after"] / 1e6)
            return await asyncio.to_thread(pipeline.probe_duration, path)
    except Exception:
        logging.exception("siqish ishlamadi (fayl asl holida): %s", path)
    return None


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
    dur = (await _shrink(str(dest))) or dur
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
    duration = (await _shrink(str(dest))) or duration
    msg_id, file_id = 0, ""
    backup = runner.parse_chat_id(cfg.get("backup_channel_id"))
    if backup is not None:
        await backup_series(bot, job.series_id)       # poster + tavsif ham zaxirada bo'lsin
        s = db.get_series(job.series_id)
        send_src = str(dest)
        shrunk_tmp = None
        try:
            # Bot API faqat <=20 MB faylni qaytarib yuklaydi: imkon bo'lsa zaxira nusxani 19 MB ga sig'diramiz
            dur = duration or 0.0
            limit_mb = 19 if dur and (19 * 8 * 1024 * 0.92 / dur - 128) >= 250 else 49
            if dest.stat().st_size > limit_mb * 1024 * 1024:
                shrunk_tmp = await asyncio.to_thread(pipeline.shrink, str(dest), limit_mb)
                send_src = shrunk_tmp
            sent = await bot.send_video(
                backup, _fsinput(send_src), protect_content=str(cfg.get("backup_protect", "0")) == "1",
                caption=episode_tag(job.series_id, job.ep, job.target) + f"\n{s['title_uz']} — {job.ep}-qism")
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


def episode_tag(sid: int, ep: int, lang: str) -> str:
    """Zaxira kanaldagi har bir xabarning takrorlanmas yorlig'i: boshqa qism bilan adashmaydi."""
    return f"🆔 DZ-s{sid}-e{ep:03d}-{lang}\n#s{sid} #e{ep:03d} #{lang}"


def _series_sig(s) -> str:
    size = 0
    try:
        if s["poster"]:
            size = Path(s["poster"]).stat().st_size
    except OSError:
        size = 0
    raw = "|".join(str(s[k] or "") for k in ("title_uz", "title_ru", "category", "genre", "desc_uz", "desc_ru")) + f"|{size}"
    return hashlib.sha1(raw.encode()).hexdigest()[:16]


async def backup_series(bot, sid: int) -> bool:
    """Serial poster + tavsifini zaxira kanalga yuboradi (o'zgargan bo'lsagina). file_id bazaga yoziladi."""
    backup = runner.parse_chat_id(cfg.get("backup_channel_id"))
    s = db.get_series(sid)
    if backup is None or not bot or not s:
        return False
    sig = _series_sig(s)
    if s["meta_sig"] == sig:
        return True
    cap = (f"🆔 DZ-s{sid}\n#s{sid} 📺 {s['title_uz']}"
           + (f" / {s['title_ru']}" if s["title_ru"] and s["title_ru"] != s["title_uz"] else "")
           + (f"\n🏷 {s['category']}" if s["category"] else "")
           + (f"\n\n{s['desc_uz']}" if s["desc_uz"] else ""))[:1020]
    fid = s["poster_fid"] or ""
    try:
        if s["poster"] and Path(s["poster"]).exists():
            sent = await bot.send_photo(backup, _fsinput(s["poster"]), caption=cap, protect_content=True)
            fid = sent.photo[-1].file_id
        else:
            await bot.send_message(backup, cap)
            fid = ""
        db.set_series_backup(sid, fid, sig)
        return True
    except Exception:
        logging.warning("serial zaxirasi yuborilmadi s%s", sid, exc_info=True)
        return False


def schedule_series_backup(sid: int):
    """Tahrirlashdan keyin fonda (so'rovni kutdirmasdan) zaxiralaydi."""
    if not runner.bot:
        return
    t = asyncio.create_task(backup_series(runner.bot, sid))
    _bg.add(t)
    t.add_done_callback(_bg.discard)


_bg: set = set()


async def restore_missing(bot) -> dict:
    """Fayli yo'q qismlarni zaxira kanaldagi file_id orqali qayta yuklab oladi (Bot API: faqat <=20 MB;
    o'z Bot API serveri (bot_api_url) bo'lsa cheklov yo'q). Adashishdan himoya:
    - bir xil file_id ikki qismda bo'lsa ikkalasi ham o'tkazib yuboriladi;
    - yuklangan video davomiyligi bazadagi davomiylikka mos kelmasa fayl o'chiriladi."""
    from aiogram.exceptions import TelegramBadRequest
    res = {"ok": 0, "big": 0, "fail": 0, "dup": 0, "mismatch": 0}
    rows = db._x("SELECT id,series_id,ep,lang,path,file_id,duration FROM episodes WHERE COALESCE(file_id,'')!=''", (), "all")
    count: dict[str, int] = {}
    for r in rows:
        count[r["file_id"]] = count.get(r["file_id"], 0) + 1
    base = Path(cfg.get("storage_dir"))
    for r in rows:
        old = Path(r["path"])
        if old.exists():
            continue
        if count[r["file_id"]] > 1:
            res["dup"] += 1
            continue
        dest = old if old.is_absolute() and str(old).startswith(str(base)) else base / f"s{r['series_id']}" / f"e{r['ep']:03d}_{r['lang']}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            await bot.download(r["file_id"], destination=str(dest), timeout=600)
            dur = (await asyncio.to_thread(webvideo.ensure_web_ready, str(dest)))["duration"]
            want = float(r["duration"] or 0)
            if want > 0 and abs(dur - want) > max(3.0, want * 0.05):
                dest.unlink(missing_ok=True)
                res["mismatch"] += 1
                continue
            db.set_episode_path(r["id"], str(dest))
            db.set_episode_duration(r["id"], dur)
            res["ok"] += 1
        except TelegramBadRequest:
            dest.unlink(missing_ok=True)
            res["big"] += 1
        except Exception:
            dest.unlink(missing_ok=True)
            logging.warning("zaxiradan tiklash xatosi id=%s", r["id"], exc_info=True)
            res["fail"] += 1
    return res


_TAG_RE = re.compile(r"DZ-s(\d+)-e(\d+)-([a-z]{2,3})\b")
_HASH_RE = re.compile(r"#s(\d+)\b.*?#e(\d+)\b.*?#([a-z]{2,3})\b", re.S)
_EPNUM_RE = re.compile(r"(\d{1,4})\s*[-\s]?\s*(?:qism|серия|ep\b|episode)", re.I)


def parse_backup_caption(caption: str, series: list) -> tuple[int, int, str, str] | None:
    """Zaxira kanal xabari izohidan (serial_id, qism, til, usul) ni topadi.
    usul: 'tag' (🆔 DZ-s1-e014-uz — aniq), 'hash' (#s1 #e014 #uz), 'title' (serial nomi + "14-qism" — taxminiy)."""
    cap = caption or ""
    m = _TAG_RE.search(cap)
    if m:
        return int(m.group(1)), int(m.group(2)), m.group(3), "tag"
    m = _HASH_RE.search(cap)
    if m:
        return int(m.group(1)), int(m.group(2)), m.group(3), "hash"
    low = cap.lower()
    hits = [s for s in series if s["title_uz"] and s["title_uz"].lower() in low]
    if len(hits) != 1:             # nom topilmasa yoki bir nechta mos kelsa — taxmin qilmaymiz (adashmaslik uchun)
        return None
    e = _EPNUM_RE.search(cap)
    if not e:
        return None
    return hits[0]["id"], int(e.group(1)), "uz", "title"


def index_backup_message(sid: int, ep: int, lang: str, msg_id: int, file_id: str, duration: float, how: str) -> tuple[str, str]:
    """Zaxira kanaldagi xabarni qismga bog'laydi. Qaytaradi: (holat, izoh); holat: ok|same|new|conflict|skip."""
    if not db.get_series(sid):
        return "skip", f"serial №{sid} bazada yo'q"
    other = [r for r in db.episode_by_file_id(file_id) if not (r["series_id"] == sid and r["ep"] == ep and r["lang"] == lang)]
    if other:
        o = other[0]
        return "conflict", f"bu video allaqachon s{o['series_id']} e{o['ep']} ga bog'langan"
    row = db.get_episode(sid, ep, lang)
    if row is None:
        dest = Path(cfg.get("storage_dir")) / f"s{sid}" / f"e{ep:03d}_{lang}.mp4"
        db.upsert_episode(sid, ep, lang, str(dest), msg_id, file_id, float(duration or 0))
        return "new", f"s{sid} e{ep} yaratildi (fayl /restorevideos bilan tiklanadi)"
    want = float(row["duration"] or 0)
    if how != "tag" and want > 0 and duration and abs(duration - want) > max(3.0, want * 0.05):
        return "conflict", f"davomiylik mos emas ({duration:.0f}s ≠ {want:.0f}s) — taxminiy yorliq, o'tkazildi"
    if row["file_id"] == file_id:
        return "same", "o'zgarmadi"
    db.set_episode_backup(row["id"], msg_id, file_id)
    return "ok", f"s{sid} e{ep} yangilandi"


def normalize_layout() -> dict:
    """Fayllarni yagona tartibga keltiradi: <storage>/s<serial>/e<qism:03>_<til>.mp4 (bazadagi yo'l ham yangilanadi)."""
    base = Path(cfg.get("storage_dir"))
    res = {"moved": 0, "ok": 0, "missing": 0, "clash": 0}
    for r in db.all_episodes():
        src = Path(r["path"] or "")
        want = base / f"s{r['series_id']}" / f"e{int(r['ep']):03d}_{r['lang']}.mp4"
        if not src.exists():
            res["missing"] += 1
            continue
        if src.resolve() == want.resolve():
            res["ok"] += 1
            continue
        if want.exists():
            res["clash"] += 1
            continue
        want.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(want))
        db.set_episode_path(r["id"], str(want))
        res["moved"] += 1
    return res


def library_report() -> str:
    """Har bir serial bo'yicha qismlar holati: ✅ fayl bor · ☁️ faqat zaxirada (tiklanadi) · ❌ yo'q."""
    out = []
    for s in sorted(db.list_series(), key=lambda x: x["id"]):
        rows = sorted(db._x("SELECT ep,lang,path,file_id,premium_only FROM episodes WHERE series_id=?", (s["id"],), "all"),
                      key=lambda r: (r["ep"], r["lang"]))
        if not rows:
            continue
        cells = []
        for r in rows:
            ok = bool(r["path"]) and Path(r["path"]).exists()
            mark = "✅" if ok else "☁️" if r["file_id"] else "❌"
            cells.append(f"{r['ep']}{'' if r['lang'] == 'uz' else r['lang']}{mark}{'👑' if r['premium_only'] else ''}")
        out.append(f"№{s['id']} {s['title_uz'][:30]}\n" + " ".join(cells))
    return "\n\n".join(out) or "Kutubxona bo'sh."
