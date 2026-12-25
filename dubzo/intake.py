"""Admin yuborgan video(lar)ni qabul qilish — v6.7.

Oqim: admin loyihani tanlaydi (`/project <papka>`), keyin Telegram orqali bitta yoki bir nechta video yuboradi.
Har bir fayl: ffprobe bilan tekshiriladi -> SHA-256 -> takroriy bo'lsa rad -> fayl nomi/izohdan sezon va qism aniqlanadi ->
ishonch yetarli bo'lsa `inbox/<papka>/episode-NNN.mp4` ga qo'yiladi (status `stored`), aks holda
`inbox/<papka>/_unconfirmed/<sha8>.mp4` va status `episode_unconfirmed` (admin `/epset <id> <qism>` bilan tasdiqlaydi).
Qism raqamini TOPA OLMASA O'YLAB TOPMAYDI. Manba saytga hech qanday so'rov yuborilmaydi.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

import db

CONFIRM_AT = 0.7        # shundan past ishonch -> episode_unconfirmed
_ready = False

# (regex, ishonch, sezon guruhi bormi)
_PATTERNS = [
    (re.compile(r"(?i)s(?:eason)?[ ._-]?(\d{1,2})[ ._-]?e(?:p(?:isode)?)?[ ._-]?(\d{1,4})(?!\d)"), 0.98, True),
    (re.compile(r"(?i)(?<![a-z0-9])(?:episode|ep|e)[ ._-]?(\d{1,4})(?!\d)"), 0.92, False),
    (re.compile(r"(?i)(?<!\d)(\d{1,4})[ ._-]?(?:-|\s)?(?:qism|seriya|серия|часть)(?![a-z])"), 0.95, False),
    (re.compile(r"(?i)(?:qism|seriya|серия|часть|part|pt)[ ._-]?(\d{1,4})(?!\d)"), 0.9, False),
    (re.compile(r"(?i)(?<!\d)(\d{1,3})[ ._-]?(?:episode|ep)(?![a-z])"), 0.9, False),
]
_BARE = re.compile(r"^\s*0*(\d{1,3})\s*$")
_CAMERA = re.compile(r"(?i)^(vid|img|pxl|mov|video|screen|rec|clip|wa|signal)[ ._-]?\d")
_SEASON_WORD = re.compile(r"(?i)(?:season|sezon|сезон)[ ._-]?(\d{1,2})")


@dataclass
class Guess:
    season: int | None = None
    episode: int | None = None
    confidence: float = 0.0
    why: str = ""

    @property
    def confirmed(self) -> bool:
        return self.episode is not None and self.confidence >= CONFIRM_AT


def parse_episode(name: str, caption: str = "") -> Guess:
    """Izoh (caption) fayl nomidan ustun. Kamera nomlari (VID_2026..._598) qism hisoblanmaydi."""
    stem = re.sub(r"^[0-9a-f]{8}-", "", Path(name or "").stem, flags=re.I)         # yuklash tizimi qo'shgan uuid prefiksi
    for label, text in (("izoh", caption or ""), ("fayl nomi", stem)):
        text = text.strip()
        if not text:
            continue
        if label == "fayl nomi" and _CAMERA.match(text):
            continue
        sea = _SEASON_WORD.search(text)
        for rx, conf, has_season in _PATTERNS:
            m = rx.search(text)
            if not m:
                continue
            if has_season:
                s, e = int(m.group(1)), int(m.group(2))
            else:
                s, e = (int(sea.group(1)) if sea else None), int(m.group(1))
            if 0 < e < 5000:
                return Guess(s, e, conf if label == "izoh" else conf - 0.02, f"{label}: '{m.group(0)}'")
        m = _BARE.match(text)
        if m and int(m.group(1)) > 0:
            return Guess(None, int(m.group(1)), 0.8 if label == "izoh" else 0.75, f"{label}: faqat raqam '{text}'")
    return Guess(why="fayl nomi/izohda qism raqami yo'q")


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS intake_videos(
        id INTEGER PRIMARY KEY AUTOINCREMENT, series_id INTEGER DEFAULT 0, project TEXT DEFAULT '',
        season_number INTEGER DEFAULT 0, episode_number INTEGER DEFAULT 0, video_id TEXT DEFAULT '',
        duration REAL DEFAULT 0, sha256 TEXT DEFAULT '', size INTEGER DEFAULT 0, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0,
        filename TEXT DEFAULT '', path TEXT DEFAULT '', status TEXT DEFAULT '', confidence REAL DEFAULT 0, note TEXT DEFAULT '',
        dup_of INTEGER DEFAULT 0, created INTEGER)""")
    db._x("CREATE INDEX IF NOT EXISTS idx_intake_sha ON intake_videos(sha256)")
    db._x("CREATE INDEX IF NOT EXISTS idx_intake_proj ON intake_videos(project)")
    _ready = True


def sha256_file(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def probe(path) -> dict:
    """ffprobe: davomiylik, o'lcham, video+audio oqimi. Xato bo'lsa ValueError."""
    ff = shutil.which("ffprobe")
    if not ff:
        raise ValueError("ffprobe topilmadi")
    r = subprocess.run([ff, "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
                       capture_output=True, text=True, timeout=40)
    if r.returncode != 0:
        raise ValueError("fayl ochilmadi (buzilgan yoki video emas)")
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v:
        raise ValueError("video oqimi yo'q")
    dur = float(j.get("format", {}).get("duration") or v.get("duration") or 0)
    if dur < 1:
        raise ValueError("davomiylik noto'g'ri")
    return {"duration": dur, "width": int(v.get("width") or 0), "height": int(v.get("height") or 0),
            "has_audio": any(s.get("codec_type") == "audio" for s in j.get("streams", []))}


def set_project(user_id: int, project: str) -> None:
    db.set_setting(f"intake_project_{user_id}", project)


def get_project(user_id: int) -> str:
    return db.get_setting(f"intake_project_{user_id}") or ""


def ingest(path, *, project: str, filename: str = "", caption: str = "", video_id: str = "", series_id: int = 0, root: Path) -> dict:
    """Bitta faylni qabul qiladi. `path` vaqtinchalik fayl (yuklab olingan). Natija: dict(id, status, note, ...).
    Fayl `root/<project>/` ichiga ko'chiriladi (path o'chiriladi)."""
    _init()
    path = Path(path)
    now = int(time.time())
    base = dict(series_id=series_id, project=project, filename=filename, video_id=video_id, created=now)
    try:
        from importer import _check_file_is_video
        _check_file_is_video(path)
        info = probe(path)
    except Exception as e:  # noqa: BLE001
        rid = db._x("INSERT INTO intake_videos(series_id,project,video_id,filename,status,note,created) VALUES(?,?,?,?,?,?,?)",
                    (series_id, project, video_id, filename, "invalid", str(e)[:200], now))
        path.unlink(missing_ok=True)
        return {"id": rid, "status": "invalid", "note": str(e)[:200]}
    digest = sha256_file(path)
    dup = db._x("SELECT id, episode_number, status FROM intake_videos WHERE sha256=? AND status IN ('stored','episode_unconfirmed') LIMIT 1",
                (digest,), "one")
    if dup:
        rid = db._x("INSERT INTO intake_videos(series_id,project,video_id,filename,sha256,size,duration,status,note,dup_of,created) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                    (series_id, project, video_id, filename, digest, path.stat().st_size, info["duration"], "duplicate",
                     f"#{dup['id']} bilan bir xil fayl", dup["id"], now))
        path.unlink(missing_ok=True)
        return {"id": rid, "status": "duplicate", "dup_of": dup["id"], "note": f"#{dup['id']} bilan bir xil (SHA-256)"}
    g = parse_episode(filename, caption)
    d = Path(root) / project
    if g.confirmed:
        taken = db._x("SELECT id FROM intake_videos WHERE project=? AND episode_number=? AND status='stored'", (project, g.episode), "one")
        if taken:                                                          # ikkita fayl bir xil qism deb aniqlandi -> aralashtirmaymiz
            g = Guess(g.season, g.episode, 0.0, f"{g.episode}-qism allaqachon #{taken['id']} da band")
    if g.confirmed:
        dest, status = d / f"episode-{g.episode:03d}.mp4", "stored"
    else:
        dest, status = d / "_unconfirmed" / f"{digest[:12]}.mp4", "episode_unconfirmed"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(path), str(dest))
    rid = db._x("INSERT INTO intake_videos(series_id,project,season_number,episode_number,video_id,duration,sha256,size,width,height,"
                "filename,path,status,confidence,note,created) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (series_id, project, g.season or 0, g.episode or 0 if g.confirmed else 0, video_id, info["duration"], digest,
                 dest.stat().st_size, info["width"], info["height"], filename, str(dest), status, g.confidence, g.why, now))
    return {"id": rid, "status": status, "episode": g.episode if g.confirmed else None, "season": g.season,
            "confidence": g.confidence, "note": g.why, "duration": info["duration"], "sha256": digest}


def confirm(item_id: int, episode: int, root: Path, season: int = 0) -> str:
    """Admin qism raqamini tasdiqlaydi: fayl episode-NNN.mp4 ga ko'chadi."""
    _init()
    r = db._x("SELECT * FROM intake_videos WHERE id=?", (item_id,), "one")
    if not r:
        return "❌ Bunday yozuv yo'q"
    if r["status"] not in ("episode_unconfirmed", "stored"):
        return f"❌ Holati {r['status']} — tasdiqlab bo'lmaydi"
    if not 0 < episode < 5000:
        return "❌ Qism raqami 1-4999"
    other = db._x("SELECT id FROM intake_videos WHERE project=? AND episode_number=? AND status='stored' AND id<>?",
                  (r["project"], episode, item_id), "one")
    if other:
        return f"❌ {episode}-qism allaqachon #{other['id']} da (avval uni boshqa raqamga o'tkazing)"
    src = Path(r["path"])
    if not src.exists():
        return "❌ Fayl topilmadi"
    dest = Path(root) / r["project"] / f"episode-{episode:03d}.mp4"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(dest))
    db._x("UPDATE intake_videos SET episode_number=?, season_number=?, path=?, status='stored', confidence=1, note='admin tasdiqladi' WHERE id=?",
          (episode, season or r["season_number"] or 0, str(dest), item_id))
    return f"✅ #{item_id} → {episode}-qism"


def listing(project: str = "", limit: int = 40) -> list:
    _init()
    if project:
        return db._x("SELECT * FROM intake_videos WHERE project=? ORDER BY id DESC LIMIT ?", (project, limit), "all")
    return db._x("SELECT * FROM intake_videos ORDER BY id DESC LIMIT ?", (limit,), "all")


def report(project: str = "") -> str:
    rows = listing(project)
    if not rows:
        return "Yuborilgan video yo'q."
    ico = {"stored": "✅", "episode_unconfirmed": "❓", "duplicate": "♻️", "invalid": "❌"}
    out = []
    for r in reversed(rows):
        ep = f"{r['episode_number']}-qism" if r["episode_number"] else "qism ?"
        out.append(f"{ico.get(r['status'], '•')} #{r['id']} {r['project']} · {ep} · {int(r['duration'])}s · {r['status']}"
                   + (f" — {r['note']}" if r["status"] in ("episode_unconfirmed", "invalid", "duplicate") and r["note"] else ""))
    if any(r["status"] == "episode_unconfirmed" for r in rows):
        out.append("\n❓ Qismini aniqlab bo'lmaganlar: /epset <id> <qism>")
    return "\n".join(out)
