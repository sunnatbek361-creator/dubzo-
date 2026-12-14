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
    pending: list[str] = []
    if title_uz == info.title:
        pending.append("nom tarjima qilinmadi")
    if not info.description:
        pending.append("tavsif topilmadi")
    elif not desc_uz or desc_uz == info.description:
        pending.append("tavsif tarjima qilinmadi")
    if not info.poster_url:
        pending.append("poster topilmadi")
    else:
        try:
            from sources.medialinks import sniff
            dest = Path(cfg.get("storage_dir")) / "posters" / f"s{new}.jpg"
            dest.parent.mkdir(parents=True, exist_ok=True)
            await netsafe.download(info.poster_url, str(dest), max_mb=8, video=False)
            with open(dest, "rb") as f:
                kind = sniff(f.read(64))
            if kind != "image":                      # rasm emas (HTML/boshqa) — poster sifatida BOG'LANMAYDI
                dest.unlink(missing_ok=True)
                raise ValueError(f"fayl rasm emas ({kind})")
            db.update_series(new, poster=str(dest))
        except Exception as e:  # noqa: BLE001
            warns.append(f"poster yuklanmadi: {str(e)[:100]}")
            pending.append("poster yuklanmadi")
    try:
        db.set_series_meta(new, "metadata_pending" if pending else "ok", "; ".join(pending))
    except Exception:  # noqa: BLE001
        pass
    if pending:
        warns.append("metadata_pending: " + "; ".join(pending))
    return new, True, warns


async def resolve(url: str) -> tuple[sources.Adapter, sources.SourceInfo]:
    try:
        if not url.lower().startswith("inbox://"):          # inbox:// — mahalliy papka, tarmoq emas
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
    """Fayl SHA-256 (nomi tarixiy: baza ustuni `sha1`, lekin qiymat SHA-256)."""
    h = hashlib.sha256()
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
        db.source_item_set(ssid, n, status="scanning", error="")
        try:
            from sources.medialinks import kind_by_ext
            direct = ep_ref.video_url if kind_by_ext(ep_ref.video_url or "") != "image" else ""     # rasm havolasi video emas
            url = direct or await adapter.find_video(ep_ref, netsafe.fetch)
        except sources.ImageOnly as e:                       # faqat rasm: video EMAS; cover bo'lishi mumkin
            note = await _save_cover(sid, e.image_url)
            db.source_item_set(ssid, n, status="image_found", error=(str(e) + (f" {note}" if note else ""))[:400])
            return "image_found"
        except sources.NoOpenSource as e:
            db.source_item_set(ssid, n, status="waiting_source", error=str(e)[:400])
            return "waiting_source"
        if not url:
            db.source_item_set(ssid, n, status="waiting_source",
                               error="Video manbasi kutilmoqda: sahifada ochiq (login/to'lovsiz) video fayl topilmadi — himoya aylanib o'tilmaydi")
            return "waiting_source"
        db.source_item_set(ssid, n, video_url=url, status="video_found", error="")
        db.source_item_set(ssid, n, status="downloading", attempts=(_attempts(ssid, n) + 1))
        free = shutil.disk_usage(work).free
        if free < 600 * 1024 * 1024:
            raise ValueError(f"diskda joy kam ({free // 1048576} MB). /disk, /compress")
        if url.startswith("inbox://"):                       # admin bergan fayl (ruxsatli manba) — tarmoqdan yuklanmaydi
            await asyncio.to_thread(_take_inbox, url, dest)
        else:
            await netsafe.download(url, str(dest), max_mb=MAX_VIDEO_MB)
        import webvideo
        db.source_item_set(ssid, n, status="validating")
        _check_file_is_video(dest)                           # bo'sh/rasm/HTML fayl video sifatida qabul qilinmaydi
        info = await asyncio.to_thread(webvideo.probe, str(dest))
        if not info["duration"] or info["duration"] <= 0 or not info.get("vcodec"):
            raise ValueError("yuklangan fayl video emas yoki buzilgan (davomiylik/video oqimi yo'q)")
        if info["duration"] > MAX_DURATION_S:
            raise ValueError("video juda uzun (3 soatdan oshdi)")
        db.source_item_set(ssid, n, status="downloaded", duration=float(info["duration"]))
        sha = await asyncio.to_thread(_sha1, str(dest))
        same = db.source_item_by_sha(sha, ssid, n)
        if same and not redo:
            dest.unlink(missing_ok=True)
            db.source_item_set(ssid, n, sha1=sha, status="done", dup_of=int(same["episode_number"]),
                               error=f"takroriy fayl: qism {same['episode_number']} bilan bir xil (SHA-256) — qayta dublyaj qilinmadi")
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


def inbox_root() -> Path:
    return Path(cfg.get("storage_dir")) / "inbox"


def _take_inbox(url: str, dest: Path) -> None:
    """inbox://<papka>/<fayl> -> ishchi fayl. Yo'l inbox ildizidan chiqib ketmasligi shart (path traversal himoyasi)."""
    root = inbox_root().resolve()
    src = (root / url[len("inbox://"):]).resolve()
    if root not in src.parents or not src.is_file():
        raise ValueError("inbox fayli topilmadi yoki ruxsat etilmagan yo'l")
    shutil.copyfile(src, dest)


def _check_file_is_video(path: Path) -> None:
    """Hajm > 0 va fayl imzosi video (mp4/mov/webm/mkv) bo'lishi shart."""
    from sources.medialinks import sniff
    if not path.exists() or path.stat().st_size <= 0:
        raise ValueError("yuklangan fayl bo'sh (0 bayt)")
    with open(path, "rb") as f:
        kind = sniff(f.read(64))
    if kind != "video":
        raise ValueError(f"yuklangan fayl video emas ({kind}): rasm/HTML/boshqa fayl video sifatida qabul qilinmaydi")


async def _save_cover(sid: int, image_url: str) -> str:
    """Topilgan RASMni serial cover'i qilib saqlaydi (faqat serialda poster yo'q bo'lsa). Video o'rnini BOSMAYDI."""
    if not image_url:
        return ""
    try:
        row = db.get_series(sid)
        if row and (row["poster"] or ""):
            return "(serialda poster bor — cover almashtirilmadi)"
        from sources.medialinks import sniff
        dest = Path(cfg.get("storage_dir")) / "posters" / f"s{sid}.img"
        dest.parent.mkdir(parents=True, exist_ok=True)
        await netsafe.download(image_url, str(dest), max_mb=8, video=False)
        with open(dest, "rb") as f:
            if sniff(f.read(64)) != "image":
                dest.unlink(missing_ok=True)
                return "(rasm tasdiqlanmadi, cover saqlanmadi)"
        db.update_series(sid, poster=str(dest))
        return "(rasm cover sifatida saqlandi)"
    except Exception as e:  # noqa: BLE001
        return f"(cover saqlanmadi: {str(e)[:80]})"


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
    res = {"done": 0, "cached": 0, "failed": 0, "waiting_source": 0, "image_found": 0}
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
            "waiting_source": "⏳ Video manbasi kutilmoqda (ochiq fayl topilmadi)",
            "image_found": "🖼 faqat rasm topildi (video emas) — video manbasi kutilmoqda"}.get(st, st)


def _ranges(nums: list[int]) -> str:
    nums = sorted(nums)
    out, start, prev = [], None, None
    for x in nums:
        if start is None:
            start = prev = x
        elif x == prev + 1:
            prev = x
        else:
            out.append(f"{start}" if start == prev else f"{start}–{prev}")
            start = prev = x
    if start is not None:
        out.append(f"{start}" if start == prev else f"{start}–{prev}")
    return ", ".join(out)


# Ichki holat -> ko'rsatiladigan nom. Talab qilingan statuslar: scanning, image_found, video_found, downloading, downloaded,
# uploaded (= ichki "done": dublyaj qilinib katalogga/kanalga tushgan), waiting_source, failed.
STATUS_NAMES = {"pending": "navbatda", "scanning": "scanning (havolalar qidirilmoqda)", "image_found": "image_found (faqat rasm, video yo'q)",
                "video_found": "video_found", "validating": "validating (tekshirilmoqda)", "downloading": "downloading (yuklanmoqda)", "downloaded": "downloaded (yuklandi, tekshirildi)",
                "dubbing": "dublyaj qilinmoqda", "done": "uploaded (tayyor)", "failed": "failed (xato)",
                "waiting_source": "waiting_source (video manbasi kutilmoqda)"}


def status_text(source_id: str = "") -> str:
    """Batafsil: holat bo'yicha qismlar oralig'i; xato matnlari bir xil bo'lsa guruhlanadi (50 marta takrorlanmaydi)."""
    rows = db._x("SELECT * FROM source_series ORDER BY id DESC LIMIT 5", (), "all")
    out = []
    for s in rows:
        if source_id and s["source_id"] != source_id:
            continue
        items = db.source_items(s["id"])
        by: dict[str, list[int]] = {}
        for it in items:
            by.setdefault(it["status"], []).append(it["episode_number"])
        lines = [f"№{s['series_id']} {s['source_id']} — aniqlangan qismlar: {len(items)}"]
        for st in ("done", "dubbing", "downloaded", "validating", "downloading", "video_found", "scanning", "pending", "image_found", "failed", "waiting_source"):
            if st in by:
                lines.append(f"• {STATUS_NAMES[st]}: {len(by[st])} ta ({_ranges(by[st])})")
        groups: dict[str, list[int]] = {}
        for it in items:
            if it["status"] in ("failed", "waiting_source", "image_found") and it["error"]:
                groups.setdefault(it["error"], []).append(it["episode_number"])
        for err, nums in list(groups.items())[:5]:
            lines.append(f"  ↳ {_ranges(nums)}: {err[:260]}")
        durs = [f"{it['episode_number']}: {int(it['duration'] // 60)}:{int(it['duration'] % 60):02d}" for it in items if (it["duration"] or 0) > 0]
        if durs:
            lines.append("⏱ davomiylik (qism: m:ss) — " + ", ".join(durs[:60]) + (" …" if len(durs) > 60 else ""))
        dups = [f"{it['episode_number']}={it['dup_of']}" for it in items if (it["dup_of"] or 0) > 0]
        if dups:
            lines.append("♻️ takroriy fayllar (qism=asl qism): " + ", ".join(dups))
        out.append("\n".join(lines))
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
