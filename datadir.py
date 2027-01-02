"""v6.23 — ma'lumot papkalari va baza AVTOMATIK yaratilishi (Railway ham, Render ham, lokal ham).

Hech narsani qo'lda yaratish shart emas: birinchi ishga tushishda
- ma'lumot ildizi (DATA_DIR) topiladi: DATA_DIR env > Railway volume (RAILWAY_VOLUME_MOUNT_PATH) > Render disk (/var/data) > /data (yozish mumkin bo'lsa) > ./data;
- DB_PATH / STORAGE_DIR / TTS_CACHE_DIR / HF_HOME berilmagan bo'lsa shu ildiz ichida belgilanadi (berilgan bo'lsa O'ZGARMAYDI);
- barcha kerakli papkalar yaratiladi (baza papkasi, storage va ichki papkalar, kesh);
- papkaga yozib bo'lmasa — xavfsiz zaxira (lokal ./data) va logda ogohlantirish (ilova yiqilmaydi);
- jadvallar va standart sozlamalar db.py/ads/charprofile import paytida `CREATE TABLE IF NOT EXISTS` bilan yaratiladi (mavjud ma'lumot saqlanadi).
DIQQAT: Railway/Render'da DOIMIY disk (volume) ulanmasa, ma'lumot har deployda yo'qoladi — bu platforma cheklovi; modul buni logda ogohlantiradi."""
from __future__ import annotations

import logging
import os

log = logging.getLogger("datadir")
SUBDIRS = ("storage", "storage/ads", "storage/posters", "storage/imports", "storage/inbox", "storage/checkpoints", "storage/ytdl", "storage/vprofile",
           "tts_cache", "backups")
_done = False


def platform() -> str:
    e = os.environ
    if e.get("RAILWAY_ENVIRONMENT") or e.get("RAILWAY_PROJECT_ID") or e.get("RAILWAY_VOLUME_MOUNT_PATH"):
        return "railway"
    if e.get("RENDER") or e.get("RENDER_SERVICE_ID") or e.get("RENDER_EXTERNAL_URL"):
        return "render"
    return "local"


def _writable(path: str) -> bool:
    try:
        os.makedirs(path, exist_ok=True)
        probe = os.path.join(path, ".w_probe")
        with open(probe, "w") as f:
            f.write("1")
        os.unlink(probe)
        return True
    except OSError:
        return False


def find_root() -> tuple[str, str]:
    """-> (ildiz, sabab). Doimiy disk topilmasa ('./data', 'lokal/vaqtinchalik')."""
    e = os.environ
    if e.get("DATA_DIR"):
        return e["DATA_DIR"], "DATA_DIR"
    if e.get("RAILWAY_VOLUME_MOUNT_PATH"):
        return e["RAILWAY_VOLUME_MOUNT_PATH"], "Railway volume"
    if platform() == "render" and os.path.isdir("/var/data"):
        return "/var/data", "Render disk"
    if platform() in ("railway", "render") and os.path.isdir("/data"):
        return "/data", "/data"
    return os.path.join(os.getcwd(), "data"), "lokal ./data (doimiy disk EMAS)"


def setup(force: bool = False) -> dict:
    """Idempotent. Muhit o'zgaruvchilarini (faqat bo'sh bo'lsa) to'ldiradi va papkalarni yaratadi. DB_PATH=':memory:' bo'lsa tegmaydi."""
    global _done
    e = os.environ
    info = {"platform": platform(), "root": "", "reason": "", "created": [], "fallback": False}
    if _done and not force:
        return info
    if e.get("DB_PATH") == ":memory:":
        _done = True
        return info
    explicit_db = bool(e.get("DB_PATH"))
    if platform() == "local" and not e.get("DATA_DIR"):
        # lokal/Termux: ESKI standartlar saqlanadi (./dubzo.db, ./storage) — faqat kerakli papkalar yaratiladi
        dbdir = os.path.dirname(os.path.abspath(e.get("DB_PATH") or "dubzo.db"))
        st = e.get("STORAGE_DIR") or "storage"
        for d in (dbdir, st, e.get("TTS_CACHE_DIR") or "tts_cache"):
            try:
                if not os.path.isdir(d):
                    os.makedirs(d, exist_ok=True)
                    info["created"].append(d)
            except OSError:
                pass
        _done = True
        return info
    root, why = find_root()
    if not explicit_db or not e.get("STORAGE_DIR") or not e.get("TTS_CACHE_DIR"):
        if not _writable(root):
            fb = os.path.join(os.getcwd(), "data")
            log.warning("ma'lumot papkasi yozib bo'lmaydi (%s): %s — zaxira: %s", why, root, fb)
            root, why, info["fallback"] = fb, "zaxira ./data", True
            _writable(root)
    info["root"], info["reason"] = root, why
    e.setdefault("DB_PATH", os.path.join(root, "dubzo.db"))
    e.setdefault("STORAGE_DIR", os.path.join(root, "storage"))
    e.setdefault("TTS_CACHE_DIR", os.path.join(root, "tts_cache"))
    if platform() != "local":
        e.setdefault("HF_HOME", os.path.join(root, "hf"))
    # bazaning o'z papkasi (DB_PATH qo'lda berilgan bo'lsa ham)
    dbdir = os.path.dirname(os.path.abspath(e["DB_PATH"]))
    want = [dbdir, e["STORAGE_DIR"], e["TTS_CACHE_DIR"]] + [os.path.join(e["STORAGE_DIR"], s.split("/", 1)[1]) for s in SUBDIRS if s.startswith("storage/")]
    want.append(os.path.join(dbdir, "backups"))
    for d in want:
        try:
            if not os.path.isdir(d):
                os.makedirs(d, exist_ok=True)
                info["created"].append(d)
        except OSError as ex:
            log.warning("papka yaratilmadi %s: %s", d, type(ex).__name__)
    if info["platform"] in ("railway", "render") and info["reason"].startswith("lokal"):
        log.warning("DOIMIY DISK topilmadi (%s): baza/ma'lumot har deployda yo'qolishi mumkin. Railway: volume /data; Render: disk /var/data.", info["platform"])
    _done = True
    return info
