"""v6.13 — ADMIN INSON TEKSHIRUVI: noaniq (UNCERTAIN) spiker jinsi va noaniq til segmentlari admin tasdig'isiz ovozga o'tmaydi.

Oqim: UNCERTAIN -> audio parcha kesiladi -> admin Telegram chatiga (♂/♀/⚪/🔁/⏭ tugmalari) -> job WAITING_ADMIN_REVIEW -> qaror saqlanadi
-> job qayta navbatga (STT/tarjima/TTS bosqichlari checkpoint/keshdan tiklanadi). Admin javob bermasa: `admin_review_timeout_h` dan keyin
(standart 24 s; 0 = cheksiz kutish) jins uchun NEYTRAL ovoz siyosati (erkak/ayol ovozi TANLANMAYDI); til tasdiqlanmasa job quality_review da qoladi.
Bu modul faqat DB + mantiq (aiogram yo'q) — Telegram qatlami adminreview_bot.py (aiogram o'rnatilmagan muhitda ISHGA TUSHIRILMAGAN).
Maxfiy kalitlar bu yerda ishlatilmaydi va saqlanmaydi.
"""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import db

log = logging.getLogger("adminreview")
WAIT = "waiting_admin_review"
GENDERS = ("male", "female", "unknown")
_ready = False


class WaitingAdminReview(Exception):
    """cloud_dub.dub tashlaydi: boshqa spikerlar tayyor, noaniq spiker(lar) admin tasdig'ini kutadi. jobqueue bu nomni WAITING_ADMIN_REVIEW ga aylantiradi."""

    def __init__(self, review_ids, video_id="", detail=""):
        self.review_ids, self.video_id = list(review_ids), video_id
        super().__init__(detail or f"{len(self.review_ids)} ta admin tekshiruvi kutilmoqda")


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS admin_reviews(
        id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL, job_id INTEGER DEFAULT 0, project_id TEXT DEFAULT '', video_id TEXT DEFAULT '',
        episode_id INTEGER DEFAULT 0, speaker_id TEXT DEFAULT '', char_key TEXT DEFAULT '', segment_id INTEGER DEFAULT -1, samples TEXT DEFAULT '[]',
        cursor INTEGER DEFAULT 0, status TEXT DEFAULT 'pending', created INTEGER, notified INTEGER DEFAULT 0, meta TEXT DEFAULT '{}')""")
    db._x("CREATE INDEX IF NOT EXISTS idx_ar_video ON admin_reviews(video_id, status)")
    db._x("""CREATE TABLE IF NOT EXISTS admin_decisions(
        id INTEGER PRIMARY KEY AUTOINCREMENT, review_id INTEGER DEFAULT 0, kind TEXT NOT NULL, project_id TEXT DEFAULT '', video_id TEXT DEFAULT '',
        episode_id INTEGER DEFAULT 0, speaker_id TEXT DEFAULT '', char_key TEXT DEFAULT '', segment_id INTEGER DEFAULT -1,
        gender TEXT DEFAULT '', lang TEXT DEFAULT '', admin_id INTEGER DEFAULT 0, decision_timestamp INTEGER, voice_id TEXT DEFAULT '',
        active INTEGER DEFAULT 1, superseded_by INTEGER DEFAULT 0, note TEXT DEFAULT '')""")
    db._x("CREATE INDEX IF NOT EXISTS idx_ad_scope ON admin_decisions(kind, video_id, speaker_id, active)")
    db._x("CREATE INDEX IF NOT EXISTS idx_ad_char ON admin_decisions(kind, project_id, char_key, active)")
    _ready = True


def _now() -> int:
    return int(time.time())


def review_dir(video_id: str) -> Path:
    base = os.environ.get("STORAGE_DIR") or os.path.join(os.environ.get("TMPDIR", "/tmp"), "dubzo_storage")
    p = Path(base) / "reviews" / (video_id[:40] or "x")
    p.mkdir(parents=True, exist_ok=True)
    return p


# ------------------------------------------------------------------ so'rov yaratish (idempotent)
def _existing(kind, video_id, speaker_id, segment_id):
    return db._x("SELECT * FROM admin_reviews WHERE kind=? AND video_id=? AND speaker_id=? AND segment_id=? AND status IN ('pending','decided') ORDER BY id DESC",
                 (kind, video_id, speaker_id, segment_id), "one")


def request_review(kind: str, project_id: str, video_id: str, episode_id: int, speaker_id: str, samples: list[dict], char_key: str = "",
                   segment_id: int = -1, meta: dict | None = None, job_id: int = 0) -> int:
    """samples: [{idx,start,end,path}] — gender uchun bir nechta nomzod parcha (⏭ keyingisi); language uchun bitta. Bir xil so'rov qayta yaratilmaydi."""
    _init()
    assert kind in ("gender", "language")
    old = _existing(kind, video_id, speaker_id, segment_id)
    if old:
        return int(old["id"])
    return int(db._x("INSERT INTO admin_reviews(kind,job_id,project_id,video_id,episode_id,speaker_id,char_key,segment_id,samples,created,meta) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                     (kind, int(job_id), str(project_id or ""), video_id, int(episode_id or 0), speaker_id, char_key or "", int(segment_id),
                      json.dumps(samples, ensure_ascii=False), _now(), json.dumps(meta or {}, ensure_ascii=False))))


def get_review(rid: int) -> dict | None:
    _init()
    r = db._x("SELECT * FROM admin_reviews WHERE id=?", (int(rid),), "one")
    if not r:
        return None
    d = dict(r)
    d["samples"] = json.loads(d.get("samples") or "[]")
    d["meta"] = json.loads(d.get("meta") or "{}")
    return d


def attach_job(video_id: str, job_id: int) -> int:
    _init()
    return db._x("UPDATE admin_reviews SET job_id=? WHERE video_id=? AND status='pending' AND job_id=0", (int(job_id), video_id), "rowcount")


def pending(video_id: str = "", job_id: int = 0) -> list[dict]:
    _init()
    q, a = "SELECT id FROM admin_reviews WHERE status='pending'", []
    if video_id:
        q += " AND video_id=?"
        a.append(video_id)
    if job_id:
        q += " AND job_id=?"
        a.append(int(job_id))
    return [get_review(r["id"]) for r in db._x(q + " ORDER BY id", tuple(a), "all")]


def current_sample(rid: int) -> dict | None:
    r = get_review(rid)
    if not r or not r["samples"]:
        return None
    return r["samples"][r["cursor"] % len(r["samples"])]


def next_sample(rid: int) -> dict | None:
    """⏭ Keyingi parcha: shu spikerning keyingi nomzod parchasi (aylanma)."""
    r = get_review(rid)
    if not r or not r["samples"]:
        return None
    c = (r["cursor"] + 1) % len(r["samples"])
    db._x("UPDATE admin_reviews SET cursor=? WHERE id=?", (c, int(rid)), "rowcount")
    return r["samples"][c]


def caption(rid: int) -> str:
    r = get_review(rid)
    if not r:
        return "so'rov topilmadi"
    s = (r["samples"] or [{}])[r["cursor"] % max(len(r["samples"]), 1)]
    what = "🔎 JINS TEKSHIRUVI" if r["kind"] == "gender" else "🌐 TIL TEKSHIRUVI (UNCERTAIN_LANGUAGE)"
    n = len(r["samples"])
    lines = [f"{what}  #{rid}", f"Loyiha: {r['project_id'] or '—'} · Video: {r['video_id'][:10]} · Epizod: {r['episode_id'] or '—'}",
             f"Spiker: {r['speaker_id'] or '—'}" + (f" · Personaj: {r['char_key']}" if r["char_key"] else ""),
             f"Segment #{s.get('idx', r['segment_id'])}: {s.get('start', 0):.1f}–{s.get('end', 0):.1f} s" + (f" · parcha {r['cursor'] % n + 1}/{n}" if n > 1 else "")]
    if s.get("text"):
        lines.append("Matn: " + str(s["text"])[:160])
    lines.append("Bu spiker jinsini tanlang. Tasdiqlamaguncha erkak/ayol ovozi TANLANMAYDI." if r["kind"] == "gender" else "Segment tilini tanlang (yoki dublyajsiz qoldiring).")
    return "\n".join(lines)


# ------------------------------------------------------------------ qaror
def _valid(kind: str, value: str) -> bool:
    if kind == "gender":
        return value in GENDERS
    import langs
    return value == "skip" or value in langs.SUPPORTED


def _active(kind, video_id, speaker_id, segment_id=-1):
    if kind == "gender":
        return db._x("SELECT * FROM admin_decisions WHERE kind='gender' AND video_id=? AND speaker_id=? AND active=1 ORDER BY id DESC", (video_id, speaker_id), "one")
    return db._x("SELECT * FROM admin_decisions WHERE kind='language' AND video_id=? AND segment_id=? AND active=1 ORDER BY id DESC", (video_id, int(segment_id)), "one")


def decide(rid: int, value: str, admin_id: int, voice_id: str = "", note: str = "") -> dict:
    """Admin qarorini saqlaydi. Avvalgi faol qaror bo'lsa — u 'superseded' bo'ladi (o'zgartirish). Qaytaradi: {ok, decision_id, changed, released}."""
    _init()
    r = get_review(rid)
    if not r:
        return {"ok": False, "error": "so'rov topilmadi"}
    if not _valid(r["kind"], value):
        return {"ok": False, "error": f"noto'g'ri qiymat: {value}"}
    old = _active(r["kind"], r["video_id"], r["speaker_id"], r["segment_id"])
    cur = r["samples"][r["cursor"] % len(r["samples"])] if r["samples"] else {}
    did = int(db._x("INSERT INTO admin_decisions(review_id,kind,project_id,video_id,episode_id,speaker_id,char_key,segment_id,gender,lang,admin_id,decision_timestamp,voice_id,note) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (rid, r["kind"], r["project_id"], r["video_id"], r["episode_id"], r["speaker_id"], r["char_key"],
                     r["segment_id"] if r["segment_id"] >= 0 else int(cur.get("idx", -1)),
                     value if r["kind"] == "gender" else "", value if r["kind"] == "language" else "", int(admin_id), _now(), voice_id, note)))
    if old:
        db._x("UPDATE admin_decisions SET active=0, superseded_by=? WHERE id=?", (did, old["id"]), "rowcount")
    db._x("UPDATE admin_reviews SET status='decided' WHERE id=?", (rid,), "rowcount")
    return {"ok": True, "decision_id": did, "changed": bool(old), "previous": (old["gender"] or old["lang"]) if old else "", "job_id": r["job_id"],
            "released": job_ready(r["job_id"]) if r["job_id"] else False}


def job_ready(job_id: int) -> bool:
    """Job'ning barcha tekshiruvlari hal qilinganmi (qayta navbatga qo'yish mumkinmi)."""
    _init()
    n = db._x("SELECT COUNT(*) AS n FROM admin_reviews WHERE job_id=? AND status='pending'", (int(job_id),), "one")
    return bool(job_id) and int(n["n"]) == 0


def revoke(decision_id: int, admin_id: int = 0) -> bool:
    """Qarorni bekor qilish: spiker yana UNCERTAIN; keyingi ishda yangi tekshiruv so'raladi. Tayyor videolar O'ZGARMAYDI (manba saqlanmaydi)."""
    _init()
    n = db._x("UPDATE admin_decisions SET active=0, note=COALESCE(note,'')||?  WHERE id=? AND active=1", (f" revoked_by={admin_id}", int(decision_id)), "rowcount")
    return bool(n)


def change(decision_id: int, value: str, admin_id: int, voice_id: str = "") -> dict:
    """Mavjud (xato) qarorni o'zgartirish — yangi yozuv, eskisi tarixda qoladi (audit)."""
    _init()
    d = db._x("SELECT * FROM admin_decisions WHERE id=?", (int(decision_id),), "one")
    if not d:
        return {"ok": False, "error": "qaror topilmadi"}
    if not _valid(d["kind"], value):
        return {"ok": False, "error": f"noto'g'ri qiymat: {value}"}
    did = int(db._x("INSERT INTO admin_decisions(review_id,kind,project_id,video_id,episode_id,speaker_id,char_key,segment_id,gender,lang,admin_id,decision_timestamp,voice_id,note) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (d["review_id"], d["kind"], d["project_id"], d["video_id"], d["episode_id"], d["speaker_id"], d["char_key"], d["segment_id"],
                     value if d["kind"] == "gender" else "", value if d["kind"] == "language" else "", int(admin_id), _now(), voice_id or d["voice_id"], f"changed_from={d['id']}")))
    db._x("UPDATE admin_decisions SET active=0, superseded_by=? WHERE kind=? AND video_id=? AND speaker_id=? AND segment_id=? AND active=1 AND id<>?",
          (did, d["kind"], d["video_id"], d["speaker_id"], d["segment_id"], did), "rowcount")
    return {"ok": True, "decision_id": did, "from": d["gender"] or d["lang"], "to": value}


def set_voice(decision_id: int, voice_id: str):
    _init()
    db._x("UPDATE admin_decisions SET voice_id=? WHERE id=?", (voice_id, int(decision_id)), "rowcount")


# ------------------------------------------------------------------ qarorlarni qidirish (pipeline uchun)
def gender_for_video(video_id: str, speaker_id: str, seg_speaker_of=None) -> dict | None:
    """(video, spiker yorlig'i) bo'yicha faol qaror. seg_speaker_of(idx)->joriy yorliq: qaror qilingan segment hozir ham shu spikerga tegishli bo'lsagina amal qiladi
    (qayta ishlashda yorliqlar siljisa, qaror BOSHQA personajga noto'g'ri qo'llanmaydi)."""
    _init()
    r = _active("gender", video_id, speaker_id)
    if not r:
        return None
    if seg_speaker_of is not None and r["segment_id"] >= 0:
        try:
            if seg_speaker_of(int(r["segment_id"])) != speaker_id:
                return None
        except Exception:  # noqa: BLE001
            return None
    return dict(r)


def gender_for_char(project_id: str, char_key: str) -> dict | None:
    """Personaj (c<id>) bo'yicha faol qaror — FAQAT personaj aniq (tasdiqlangan MATCH, speaker_uncertain=0) bo'lganda chaqiriladi."""
    _init()
    if not project_id or not char_key:
        return None
    r = db._x("SELECT * FROM admin_decisions WHERE kind='gender' AND project_id=? AND char_key=? AND active=1 ORDER BY id DESC", (str(project_id), char_key), "one")
    return dict(r) if r else None


def language_for_segment(video_id: str, idx: int) -> dict | None:
    _init()
    r = _active("language", video_id, "", idx)
    if r:
        return dict(r)
    r = db._x("SELECT * FROM admin_decisions WHERE kind='language' AND video_id=? AND segment_id=? AND active=1 ORDER BY id DESC", (video_id, int(idx)), "one")
    return dict(r) if r else None


def history(video_id: str = "", char_key: str = "", limit: int = 30) -> list[dict]:
    _init()
    q, a = "SELECT * FROM admin_decisions WHERE 1=1", []
    if video_id:
        q += " AND video_id=?"
        a.append(video_id)
    if char_key:
        q += " AND char_key=?"
        a.append(char_key)
    return [dict(r) for r in db._x(q + " ORDER BY id DESC LIMIT ?", tuple(a + [int(limit)]), "all")]


# ------------------------------------------------------------------ taymaut
def timeout_s() -> float:
    try:
        return float(db.get_setting("admin_review_timeout_h") or 24) * 3600.0
    except ValueError:
        return 24 * 3600.0


def expire_due(now: int | None = None, timeout: float | None = None) -> list[dict]:
    """Javobsiz qolgan tekshiruvlar. Jins -> 'unknown' qarori (admin_id=0, note=timeout): NEYTRAL ovoz siyosati (erkak/ayol ovozi TANLANMAYDI).
    Til -> 'expired' (job quality_review ga o'tadi, taxmin qilinmaydi). Qaytaradi: [{id,kind,job_id,action}]."""
    _init()
    tmo = timeout_s() if timeout is None else timeout
    if tmo <= 0:
        return []
    now = now or _now()
    out = []
    for r in db._x("SELECT id FROM admin_reviews WHERE status='pending' AND created<=?", (now - int(tmo),), "all"):
        rv = get_review(r["id"])
        if rv["kind"] == "gender":
            res = decide(rv["id"], "unknown", 0, note="timeout")
            out.append({"id": rv["id"], "kind": "gender", "job_id": rv["job_id"], "action": "neutral_policy", "released": res.get("released", False)})
        else:
            db._x("UPDATE admin_reviews SET status='expired' WHERE id=?", (rv["id"],), "rowcount")
            out.append({"id": rv["id"], "kind": "language", "job_id": rv["job_id"], "action": "expired", "released": job_ready(rv["job_id"])})
    return out


# ------------------------------------------------------------------ namunalar
def pick_samples(speaker: str, speakers: list[str], segments, overlaps=None, limit: int = 5, min_s: float = 0.8) -> list[tuple[int, float, float]]:
    """Spikerning eng toza (overlapsiz, uzunroq) nomzod segmentlari: [(idx,start,end)] — admin tinglashi uchun."""
    ov = overlaps or set()
    c = [(i, s, e) for i, ((s, e, _t), sp) in enumerate(zip(segments, speakers)) if sp == speaker and e - s >= min_s and i not in ov]
    if not c:
        c = [(i, s, e) for i, ((s, e, _t), sp) in enumerate(zip(segments, speakers)) if sp == speaker]
    c.sort(key=lambda x: -(x[2] - x[1]))
    return sorted(c[:limit], key=lambda x: x[1])


def cut_samples(video_id: str, tag: str, items: list[tuple[int, float, float]], texts: list[str], cut_fn) -> list[dict]:
    """cut_fn(start,end,out_path)->bool. Parchalar STORAGE_DIR/reviews/<video> ga yoziladi (job temp papkasi o'chsa ham qoladi)."""
    out = []
    d = review_dir(video_id)
    for idx, s, e in items:
        p = d / f"{tag}_{idx}.mp3"
        try:
            if p.exists() or cut_fn(max(s - 0.1, 0.0), e + 0.1, str(p)):
                out.append({"idx": idx, "start": round(s, 2), "end": round(e, 2), "path": str(p), "text": (texts[idx] if idx < len(texts) else "")[:200]})
        except Exception as ex:  # noqa: BLE001
            log.warning("parcha kesilmadi: %s", type(ex).__name__)
    return out


def purge_old(days: int = 30) -> int:
    """Eski tekshiruv audio parchalari (faqat fayl; qarorlar auditi bazada qoladi)."""
    base = os.environ.get("STORAGE_DIR") or os.path.join(os.environ.get("TMPDIR", "/tmp"), "dubzo_storage")
    root = Path(base) / "reviews"
    n = 0
    if root.exists():
        for f in root.rglob("*.mp3"):
            try:
                if time.time() - f.stat().st_mtime > days * 86400:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    return n
