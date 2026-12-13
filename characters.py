"""Doimiy personaj identifikatorlari (serial bo'yicha) — v6.6.

Muammo: diarization har qismda speaker yorliqlarini (S1, S2...) qaytadan beradi; shu sabab "S1" ning ovozi keyingi qismda boshqa
personajga o'tib ketishi mumkin. Bu modul har bir yorliqni ovoz profili (F0, formant masofasi, jins) bo'yicha serialdagi
DOIMIY personajga (character_id) bog'laydi; ovoz bog'lamasi (tts_voice_map) endi `c<character_id>` kaliti bilan saqlanadi.

Qoidalar:
- moslik faqat aniq bo'lsa: bir xil jins (yoki neytral), F0 farqi <= 12%, formant masofasi farqi <= 5% (ikkalasida bo'lsa);
- bir qismda ikki yorliq bitta personajga bog'lanmaydi;
- bir nechta nomzod bir-biriga juda yaqin bo'lsa YOKI mos nomzod yo'q bo'lsa — yangi personaj yaratiladi va
  `needs_review=1` bilan admin tasdig'iga qo'yiladi (noto'g'ri birlashtirish o'rniga). /characters, /charmerge;
- admin tasdiqlagan ovoz (approved_by_admin=1) avtomatik o'zgarmaydi.
DIQQAT: profil mosligi evristika (F0/tembr) — haqiqiy kinolarda aniqligi o'lchanmagan; embedding asosidagi diarization yo'q.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass

import db

F0_TOL = 0.12
DF_TOL = 0.05
AMBIG_MARGIN = 0.35
_ready = False


@dataclass
class Profile:
    gender: str = "neutral"
    confidence: float = 0.0
    f0: float = 0.0
    df: float = 0.0
    seconds: float = 0.0


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS characters(
        character_id INTEGER PRIMARY KEY AUTOINCREMENT, series_id INTEGER NOT NULL, character_name TEXT DEFAULT '',
        voice_id TEXT DEFAULT '', voice_provider TEXT DEFAULT '', voice_gender TEXT DEFAULT 'neutral',
        confidence REAL DEFAULT 0, approved_by_admin INTEGER DEFAULT 0, needs_review INTEGER DEFAULT 0,
        f0 REAL DEFAULT 0, df REAL DEFAULT 0, seconds REAL DEFAULT 0, note TEXT DEFAULT '', created INTEGER)""")
    db._x("CREATE INDEX IF NOT EXISTS idx_char_series ON characters(series_id)")
    _ready = True


def key(cid: int) -> str:
    return f"c{int(cid)}"


def _compat(a: str, b: str) -> bool:
    return a == b or "neutral" in (a, b) or not a or not b


def _dist(p: Profile, row) -> tuple[float, float] | None:
    """(f0 farq/tol + df farq/tol, f0 farq) yoki None (mos emas)."""
    if not _compat(p.gender, row["voice_gender"] or "neutral"):
        return None
    if p.f0 <= 0 or (row["f0"] or 0) <= 0:
        return None                                  # F0 yo'q — ishonchli moslik bo'lmaydi
    d0 = abs(math.log(p.f0 / row["f0"]))
    if d0 > F0_TOL:
        return None
    s = d0 / F0_TOL
    if p.df > 0 and (row["df"] or 0) > 0:
        d1 = abs(math.log(p.df / row["df"]))
        if d1 > DF_TOL:
            return None
        s += d1 / DF_TOL
    return s, d0


def list_chars(series_id: int) -> list[dict]:
    _init()
    return [dict(r) for r in db._x("SELECT * FROM characters WHERE series_id=? ORDER BY character_id", (series_id,), "all")]


def get(cid: int) -> dict | None:
    _init()
    r = db._x("SELECT * FROM characters WHERE character_id=?", (cid,), "one")
    return dict(r) if r else None


def _new(series_id: int, p: Profile, needs_review: bool, note: str = "") -> int:
    n = db._x("SELECT COUNT(*) n FROM characters WHERE series_id=?", (series_id,), "one")["n"] + 1
    tag = {"male": "Erkak", "female": "Ayol"}.get(p.gender, "Personaj")
    return db._x("INSERT INTO characters(series_id,character_name,voice_gender,confidence,f0,df,seconds,needs_review,note,created) "
                 "VALUES(?,?,?,?,?,?,?,?,?,?)",
                 (series_id, f"{tag} {n}", p.gender, p.confidence, p.f0, p.df, p.seconds, int(needs_review), note, int(time.time())))


def resolve(series_id: int, profiles: dict[str, Profile]) -> dict[str, int]:
    """yorliq -> character_id. Ko'p gapirgan yorliqdan boshlab; bir personaj ikki yorliqqa berilmaydi."""
    _init()
    rows = list_chars(series_id)
    used: set[int] = set()
    out: dict[str, int] = {}
    for label in sorted(profiles, key=lambda s: -profiles[s].seconds):
        p = profiles[label]
        cands = []
        for r in rows:
            if r["character_id"] in used:
                continue
            d = _dist(p, r)
            if d:
                cands.append((d[0], r))
        cands.sort(key=lambda t: t[0])
        if cands and (len(cands) == 1 or cands[1][0] - cands[0][0] >= AMBIG_MARGIN):
            r = cands[0][1]
            cid = r["character_id"]
            w0, w1 = float(r["seconds"] or 0), max(p.seconds, 0.1)
            tot = w0 + w1
            db._x("UPDATE characters SET f0=?, df=?, seconds=? WHERE character_id=?",
                  ((r["f0"] * w0 + p.f0 * w1) / tot, ((r["df"] or 0) * w0 + (p.df or r["df"] or 0) * w1) / tot, tot, cid))
        elif cands:     # bir nechta deyarli teng nomzod — birlashtirmaymiz, admin hal qiladi
            cid = _new(series_id, p, True, "mos nomzodlar: " + ",".join(str(c[1]["character_id"]) for c in cands[:3]))
        else:
            cid = _new(series_id, p, bool(rows) and p.confidence < 0.5 and p.seconds >= 3.0,
                       "yangi personaj" if rows else "birinchi qism")
        used.add(cid)
        out[label] = cid
    return out


def sync_voice(cid: int, voice_ref: str, gender: str, confidence: float, approved: bool):
    """Ovoz tanlovini personaj qatoriga yozadi (ko'rinish uchun; haqiqat manbai — tts_voice_map)."""
    _init()
    prov, _, vid = (voice_ref or "").partition(":")
    db._x("UPDATE characters SET voice_id=?, voice_provider=?, voice_gender=?, confidence=?, approved_by_admin=? WHERE character_id=?",
          (vid, prov, gender or "neutral", float(confidence or 0), int(bool(approved)), cid))


def rename(cid: int, name: str) -> bool:
    _init()
    return bool(db._x("UPDATE characters SET character_name=? WHERE character_id=?", (name[:60], cid), "rowcount"))


def approve(cid: int) -> bool:
    _init()
    return bool(db._x("UPDATE characters SET needs_review=0, approved_by_admin=1 WHERE character_id=?", (cid,), "rowcount"))


def merge(src: int, dst: int) -> str:
    """src personajni dst ga birlashtiradi (admin noto'g'ri bo'lingan personajni tuzatishi uchun)."""
    _init()
    a, b = get(src), get(dst)
    if not a or not b or src == dst or a["series_id"] != b["series_id"]:
        return "personajlar topilmadi yoki bir serialniki emas"
    scope = f"series:{a['series_id']}"
    db.tts_binding_delete(scope, key(src))
    db._x("UPDATE characters SET needs_review=0 WHERE character_id=?", (dst,))
    db._x("DELETE FROM characters WHERE character_id=?", (src,))
    return f"c{src} → c{dst} birlashtirildi (ovoz: c{dst} ning ovozi)"
