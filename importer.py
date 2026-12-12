"""Manba (sahifa havolasi) → serial → qismlarni ketma-ket yuklash va dublyaj qilish.

Asosiy qoidalar:
- qaysi qismdan davom etish bazadan aniqlanadi (mavjud qismlar qayta yuklanmaydi, takror yaratilmaydi);
- har bir qism alohida holatga ega (source_items: pending/downloading/dubbing/done/failed/waiting_source) — xato bo'lsa
  faqat o'sha qism qayta ishlanadi, butun serial emas;
- bir xil video (sha1) ikki marta dublyaj qilinmaydi;
- qayta ishga tushganda tugamagan qismlar tiklanadi (resume).
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import config as cfg
import db
import netsafe
import sources

MAX_VIDEO_MB = 400
MAX_DURATION_S = 3 * 3600
DUB_WAIT_S = 60 * 60            # bitta qism dublyaji uchun kutish chegarasi
_bg: set = set()


@dataclass
class Plan:
    numbers: list[int] = field(default_factory=list)          # qayta ishlanadigan qismlar
    skipped_existing: list[int] = field(default_factory=list)  # allaqachon bor — tegilmaydi
    missing_in_source: list[int] = field(default_factory=list)  # so'ralgan, lekin manbada yo'q


def usable_episodes(series_id: int, lang: str = "uz") -> set[int]:
    """Haqiqatan ishlaydigan qismlar: fayli diskda bor YOKI zaxira kanalda file_id bor (tiklanadi)."""
    out = set()
    for e in db._x("SELECT ep,path,file_id FROM episodes WHERE series_id=? AND lang=?", (series_id, lang), "all"):
        if (e["path"] and Path(e["path"]).exists()) or e["file_id"]:
            out.add(int(e["ep"]))
    return out


def parse_numbers(text: str) -> list[int]:
    """'3,5-7,10' → [3,5,6,7,10]"""
    out: set[int] = set()
    for part in re.split(r"[,\s]+", (text or "").strip()):
        if not part:
            continue
        m = re.fullmatch(r"(\d{1,4})(?:-(\d{1,4}))?", part)
        if not m:
            raise ValueError(f"noto'g'ri qism ko'rsatkichi: {part}")
        a, b = int(m.group(1)), int(m.group(2) or m.group(1))
        if b < a or b - a > 500:
            raise ValueError(f"noto'g'ri oraliq: {part}")
        out.update(range(a, b + 1))
    return sorted(out)


def make_plan(source_numbers: list[int], usable: set[int], mode: str = "auto", arg: str = "") -> Plan:
    """mode: auto (mavjud bo'lmaganlarning hammasi) | from N | only 3,5-7 | redo 14.
    - auto/from/only: mavjud (usable) qismlarga tegilmaydi;
    - redo: ko'rsatilgan qismlar mavjud bo'lsa ham qayta dublyaj qilinadi."""
    src = sorted(set(source_numbers))
    p = Plan()
    if mode == "auto":
        want = src
    elif mode == "from":
        n = int(arg)
        want = [x for x in src if x >= n]
    elif mode in ("only", "redo"):
        want = parse_numbers(arg)
        p.missing_in_source = [x for x in want if x not in src]
        want = [x for x in want if x in src]
    else:
        raise ValueError(f"noma'lum rejim: {mode}")
    for x in want:
        if mode != "redo" and x in usable:
            p.skipped_existing.append(x)
        else:
            p.numbers.append(x)
    if mode in ("auto", "from"):
        p.skipped_existing = [x for x in src if x in usable and (mode == "auto" or x >= int(arg))]
    return p


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9а-яё]+", " ", (s or "").lower()).strip()


def find_series_by_title(title: str):
    n = _norm(title)
    if not n:
        return None
    for s in db.list_series():
        if n in (_norm(s["title_uz"]), _norm(s["title_ru"])):
            return s
    return None


async def ensure_series(info: sources.SourceInfo, sid: int = 0) -> tuple[int, bool, list[str]]:
    """Serialni aniqlaydi yoki yaratadi (nom/tavsif/janr o'zbekchaga tarjima qilinadi; xato bo'lsa asl matn qoladi).
    Qaytaradi: (series_id, yangi_yaratildimi, ogohlantirishlar)."""
    import textutil
    warns: list[str] = []
    link = db.source_series_get(info.source_id)
    if sid:
        if not db.get_series(sid):
            raise ValueError(f"serial №{sid} topilmadi")
        return sid, False, warns
    if link and db.get_series(link["series_id"]):
        return link["series_id"], False, warns
    found = find_series_by_title(info.title)
    if found:
        return found["id"], False, warns

    title_uz = await textutil.translate(info.title, "uz") or info.title
    if title_uz == info.title:
        warns.append("nom tarjima qilinmadi (asl nom qoldi) — keyin tahrirlash mumkin")
    desc_uz = await textutil.translate(info.description, "uz") if info.description else ""
    genre = ""
    if info.genres:
        genre = await textutil.translate(", ".join(info.genres), "uz") or ", ".join(info.genres)
    new = db.create_series(title_uz[:120], info.title[:120], genre[:120], max((e.number for e in info.episodes), default=0),
                           category="", desc_uz=desc_uz[:1500], desc_ru=info.description[:1500])
    if info.poster_url:
        try:
            dest = Path(cfg.get("storage_dir")) / "posters" / f"s{new}.jpg"
            dest.parent.mkdir(parents=True, exist_ok=True)
            await netsafe.download(info.poster_url, str(dest), max_mb=8, video=False)
            db.update_series(new, poster=str(dest))
        except Exception as e:  # noqa: BLE001
            warns.append(f"poster yuklanmadi: {str(e)[:100]}")
    return new, True, warns


async def resolve(url: str) -> tuple[sources.Adapter, sources.SourceInfo]:
    try:
        url = netsafe.check_url(url)
    except netsafe.UnsafeURL as e:
        raise sources.SourceError(str(e))
    a = sources.find_adapter(url)
    if not a:
        raise sources.SourceError("bu sayt qo'llab-quvvatlanmaydi. Hozircha: onshort.net sahifasi yoki to'g'ridan-to'g'ri .mp4 havola")
    try:
        info = await a.load(url, netsafe.fetch)
    except netsafe.UnsafeURL as e:
        raise sources.SourceError(str(e))
    return a, info


def adjust(info: sources.SourceInfo, mode: str, arg: str) -> None:
    """To'g'ridan-to'g'ri havola bitta fayl: 'only N' bilan uning qism raqami N qilinadi (aks holda 1-qism)."""
    if info.adapter == "direct" and mode == "only" and arg.strip().isdigit() and info.episodes:
        info.episodes[0].number = int(arg.strip())


def _sha1(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


async def _wait_episode(sid: int, ep: int, started: float, timeout: float = DUB_WAIT_S) -> bool:
    """Dublyaj tugaganini kutadi: katalogdagi qism fayli shu import boshlangandan KEYIN yozilgan bo'lsa — True.
    (Qayta dublyajda ham eski fayl bilan adashmaydi.)"""
    loop = asyncio.get_running_loop()
    end = loop.time() + timeout
    while loop.time() < end:
        row = db.get_episode(sid, ep, "uz")
        if row and row["path"]:
            try:
                if Path(row["path"]).stat().st_mtime >= started - 1:
                    return True
            except OSError:
                pass
        await asyncio.sleep(5)
    return False


async def process_episode(bot, chat_id: int, user_id: int, adapter: sources.Adapter, ssid: int, sid: int,
                          ep_ref: sources.EpisodeRef, *, queue, job_cls, redo: bool = False) -> str:
    """Bitta qism: video manbasini topish → yuklash → (cache bo'lmasa) dublyaj navbatiga qo'yish → kutish. Holatni qaytaradi."""
    n = ep_ref.number
    db.source_item_set(ssid, n, page_url=ep_ref.page_url, video_url=ep_ref.video_url, chat_id=chat_id)
    work = Path(cfg.get("storage_dir")) / "imports"
    work.mkdir(parents=True, exist_ok=True)
    dest = work / f"s{sid}_e{n:03d}.mp4"
    try:
        url = ep_ref.video_url or await adapter.find_video(ep_ref, netsafe.fetch)
        if not url:
            db.source_item_set(ssid, n, status="waiting_source",
                               error="Video manbasi kutilmoqda: sahifada ochiq (login/to'lovsiz) video fayl topilmadi — himoya aylanib o'tilmaydi")
            return "waiting_source"
        db.source_item_set(ssid, n, video_url=url, status="downloading", attempts=(_attempts(ssid, n) + 1), error="")
        free = shutil.disk_usage(work).free
        if free < 600 * 1024 * 1024:
            raise ValueError(f"diskda joy kam ({free // 1048576} MB). /disk, /compress")
        await netsafe.download(url, str(dest), max_mb=MAX_VIDEO_MB)
        import webvideo
        info = await asyncio.to_thread(webvideo.probe, str(dest))
        if not info["duration"] or info["duration"] <= 0:
            raise ValueError("yuklangan fayl video emas yoki buzilgan")
        if info["duration"] > MAX_DURATION_S:
            raise ValueError("video juda uzun (3 soatdan oshdi)")
        sha = await asyncio.to_thread(_sha1, str(dest))
        same = db.source_item_by_sha(sha, ssid, n)
        if same and not redo:
            dest.unlink(missing_ok=True)
            db.source_item_set(ssid, n, sha1=sha, status="done", error=f"bir xil video allaqachon qayta ishlangan (qism {same['episode_number']})")
            return "cached"
        started = time.time()
        db.source_item_set(ssid, n, sha1=sha, status="dubbing")
        # local_path: ishchi (worker) faylni o'zi oladi; navbatga bitta qismdan qo'yiladi
        job = job_cls(chat_id, user_id, "uz", "", "uz", "bg", sid, n, local_path=str(dest))
        await queue.put(job)
        if not await _wait_episode(sid, n, started):
            raise TimeoutError("dublyaj belgilangan vaqtda tugamadi (qism keyinroq qayta ishlanadi)")
        db.source_item_set(ssid, n, status="done", error="")
        return "done"
    except (netsafe.UnsafeURL, ValueError, TimeoutError, OSError) as e:
        db.source_item_set(ssid, n, status="failed", error=str(e)[:300])
        dest.unlink(missing_ok=True)
        return "failed"
    except Exception as e:  # noqa: BLE001 — kutilmagan xato ham faqat shu qismni yiqitadi
        logging.exception("import qism %s xatosi", n)
        db.source_item_set(ssid, n, status="failed", error=f"{type(e).__name__}: {str(e)[:200]}")
        dest.unlink(missing_ok=True)
        return "failed"


def _attempts(ssid: int, n: int) -> int:
    r = db._x("SELECT attempts FROM source_items WHERE source_series_id=? AND episode_number=?", (ssid, n), "one")
    return int(r["attempts"] or 0) if r else 0


async def run_import(bot, chat_id: int, user_id: int, info: sources.SourceInfo, adapter: sources.Adapter, sid: int,
                     numbers: list[int], *, redo: bool = False, queue=None, job_cls=None) -> dict:
    """Qismlarni ketma-ket qayta ishlaydi. Har bir qism mustaqil: xato bo'lsa keyingisiga o'tadi."""
    if queue is None or job_cls is None:
        import runner
        queue, job_cls = runner.queue, runner.Job
    ssid = db.source_series_link(info.source_id, info.adapter, info.url, sid)
    by_num = {e.number: e for e in info.episodes}
    for n in numbers:                                     # avval hammasi "pending" bo'lib yoziladi (restartdan keyin tiklanadi)
        e = by_num[n]
        db.source_item_set(ssid, n, page_url=e.page_url, video_url=e.video_url, status="pending", chat_id=chat_id)
    res = {"done": 0, "cached": 0, "failed": 0, "waiting_source": 0}
    for i, n in enumerate(numbers, 1):
        st = await process_episode(bot, chat_id, user_id, adapter, ssid, sid, by_num[n], queue=queue, job_cls=job_cls, redo=redo)
        res[st] = res.get(st, 0) + 1
        try:
            await bot.send_message(chat_id, f"📥 {i}/{len(numbers)} · {n}-qism: {_label(st)}")
        except Exception:  # noqa: BLE001
            pass
    return res


def _label(st: str) -> str:
    return {"done": "✅ tayyor", "cached": "♻️ bir xil video (qayta dublyaj qilinmadi)", "failed": "❌ xato (/importstatus)",
            "waiting_source": "⏳ Video manbasi kutilmoqda (ochiq fayl topilmadi)"}.get(st, st)


def status_text(source_id: str = "") -> str:
    rows = db._x("SELECT * FROM source_series ORDER BY id DESC LIMIT 5", (), "all")
    out = []
    for s in rows:
        if source_id and s["source_id"] != source_id:
            continue
        items = db.source_items(s["id"])
        counts: dict[str, int] = {}
        for it in items:
            counts[it["status"]] = counts.get(it["status"], 0) + 1
        errs = [f"  {it['episode_number']}: {it['error'][:90]}" for it in items if it["status"] in ("failed", "waiting_source") and it["error"]][:6]
        out.append(f"№{s['series_id']} {s['source_id']}\n" + ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
                   + ("\n" + "\n".join(errs) if errs else ""))
    return "\n\n".join(out) or "Import tarixi yo'q."


async def resume(bot, *, queue=None, job_cls=None):
    """Qayta ishga tushganda: tugamagan qismlarni 'pending' ga qaytarib, davom ettiradi (faqat shu qismlar)."""
    rows = db.source_unfinished()
    if not rows:
        return {}
    groups: dict[int, list] = {}
    for r in rows:
        db.source_item_set(r["source_series_id"], r["episode_number"], status="pending")
        groups.setdefault(r["source_series_id"], []).append(r)
    for ssid, items in groups.items():
        first = items[0]
        adapter = next((a for a in sources._REGISTRY if a.name == first["adapter"]), None)
        if not adapter:
            continue
        info = sources.SourceInfo(adapter=adapter.name, url=first["surl"], source_id="", episodes=[
            sources.EpisodeRef(number=i["episode_number"], page_url=i["page_url"], video_url=i["video_url"]) for i in items])
        src = db._x("SELECT source_id FROM source_series WHERE id=?", (ssid,), "one")
        info.source_id = src["source_id"]
        chat = int(first["chat_id"] or 0)
        t = asyncio.create_task(run_import(bot, chat, chat, info, adapter, first["series_id"],
                                           [i["episode_number"] for i in items], queue=queue, job_cls=job_cls))
        _bg.add(t)
        t.add_done_callback(_bg.discard)
    return {"resumed": sum(len(v) for v in groups.values())}
