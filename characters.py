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
import speaker_embed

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
    emb: object = None          # MFCC ovoz izi (speaker_embed) yoki None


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
    for col in ("speaker_embedding TEXT DEFAULT ''", "admin_locked INTEGER DEFAULT 0", "speaker_uncertain INTEGER DEFAULT 0",
                "voice_settings TEXT DEFAULT ''"):
        try:
            db._x("ALTER TABLE characters ADD COLUMN " + col)
        except Exception:  # noqa: BLE001  (ustun bor)
            pass
    db._x("""CREATE TABLE IF NOT EXISTS character_appearances(
        id INTEGER PRIMARY KEY AUTOINCREMENT, character_id INTEGER, series_id INTEGER, episode INTEGER DEFAULT 0, label TEXT DEFAULT '',
        seconds REAL DEFAULT 0, f0 REAL DEFAULT 0, df REAL DEFAULT 0, emb_dist REAL, how TEXT DEFAULT '', created INTEGER)""")
    db._x("CREATE INDEX IF NOT EXISTS idx_app_char ON character_appearances(character_id)")
    db._x("""CREATE TABLE IF NOT EXISTS character_voice_history(
        id INTEGER PRIMARY KEY AUTOINCREMENT, character_id INTEGER, voice_provider TEXT DEFAULT '', voice_id TEXT DEFAULT '',
        changed_by TEXT DEFAULT 'auto', reason TEXT DEFAULT '', created INTEGER)""")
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
    ed = speaker_embed.distance(p.emb, speaker_embed.from_json(row["speaker_embedding"] if "speaker_embedding" in row.keys() else ""))
    if ed is not None:
        if ed > speaker_embed.EMB_MAX:
            return None                              # ovoz izi juda farq qiladi — boshqa personaj
        s += ed / speaker_embed.EMB_MAX
    return s, d0


def list_chars(series_id: int) -> list[dict]:
    _init()
    return [dict(r) for r in db._x("SELECT * FROM characters WHERE series_id=? ORDER BY character_id", (series_id,), "all")]


def get(cid: int) -> dict | None:
    _init()
    r = db._x("SELECT * FROM characters WHERE character_id=?", (cid,), "one")
    return dict(r) if r else None


def _new(series_id: int, p: Profile, needs_review: bool, note: str = "") -> int:
    uncertain = p.seconds < 2.0 or p.confidence < 0.35
    needs_review = needs_review or p.gender == "neutral" or p.confidence < 0.5      # ishonch past/jins noaniq -> admin tasdig'i kerak
    n = db._x("SELECT COUNT(*) n FROM characters WHERE series_id=?", (series_id,), "one")["n"] + 1
    tag = {"male": "Erkak", "female": "Ayol"}.get(p.gender, "Personaj")
    return db._x("INSERT INTO characters(series_id,character_name,voice_gender,confidence,f0,df,seconds,needs_review,note,created,"
                 "speaker_embedding,speaker_uncertain) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                 (series_id, f"{tag} {n}", p.gender, p.confidence, p.f0, p.df, p.seconds, int(needs_review or uncertain), note,
                  int(time.time()), speaker_embed.to_json(p.emb), int(uncertain)))


def resolve(series_id: int, profiles: dict[str, Profile], episode: int = 0) -> dict[str, int]:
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
            how = "profil"
            if not r["admin_locked"]:                   # qulflangan personaj profili avtomatik o'zgarmaydi
                w0, w1 = float(r["seconds"] or 0), max(p.seconds, 0.1)
                tot = w0 + w1
                old = speaker_embed.from_json(r["speaker_embedding"])
                emb = speaker_embed.aggregate([old, p.emb], [w0, w1]) if (old is not None and p.emb is not None) else (old if old is not None else p.emb)
                db._x("UPDATE characters SET f0=?, df=?, seconds=?, speaker_embedding=? WHERE character_id=?",
                      ((r["f0"] * w0 + p.f0 * w1) / tot, ((r["df"] or 0) * w0 + (p.df or r["df"] or 0) * w1) / tot, tot,
                       speaker_embed.to_json(emb), cid))
            else:
                how = "qulflangan"
        elif cands:     # bir nechta deyarli teng nomzod — birlashtirmaymiz, admin hal qiladi
            cid = _new(series_id, p, True, "mos nomzodlar: " + ",".join(str(c[1]["character_id"]) for c in cands[:3]))
            db._x("UPDATE characters SET speaker_uncertain=1 WHERE character_id=?", (cid,))
            how = "noaniq"
        else:
            cid = _new(series_id, p, bool(rows) and p.confidence < 0.5 and p.seconds >= 3.0,
                       "yangi personaj" if rows else "birinchi qism")
            how = "yangi"
        used.add(cid)
        try:
            ed = speaker_embed.distance(p.emb, speaker_embed.from_json(db._x("SELECT speaker_embedding e FROM characters WHERE character_id=?",
                                                                            (cid,), "one")["e"]))
            db._x("INSERT INTO character_appearances(character_id,series_id,episode,label,seconds,f0,df,emb_dist,how,created) VALUES(?,?,?,?,?,?,?,?,?,?)",
                  (cid, series_id, int(episode or 0), label, p.seconds, p.f0, p.df, ed, how, int(time.time())))
        except Exception:  # noqa: BLE001  (tarix yozilmasa ham dublyaj to'xtamaydi)
            pass
        out[label] = cid
    return out


def sync_voice(cid: int, voice_ref: str, gender: str, confidence: float, approved: bool):
    """Ovoz tanlovini personaj qatoriga yozadi (ko'rinish uchun; haqiqat manbai — tts_voice_map)."""
    _init()
    prov, _, vid = (voice_ref or "").partition(":")
    cur = db._x("SELECT voice_provider p, voice_id v FROM characters WHERE character_id=?", (cid,), "one")
    if cur and (cur["p"], cur["v"]) != (prov, vid) and (prov or vid):
        db._x("INSERT INTO character_voice_history(character_id,voice_provider,voice_id,changed_by,reason,created) VALUES(?,?,?,?,?,?)",
              (cid, prov, vid, "admin" if approved else "auto", "ovoz tanlandi" if not cur["v"] else "ovoz almashdi", int(time.time())))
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
    db._x("UPDATE character_appearances SET character_id=? WHERE character_id=?", (dst, src))
    db._x("UPDATE character_voice_history SET character_id=? WHERE character_id=?", (dst, src))
    db._x("DELETE FROM characters WHERE character_id=?", (src,))
    return f"c{src} → c{dst} birlashtirildi (ovoz: c{dst} ning ovozi)"


def lock(cid: int, on: bool = True) -> bool:
    """Admin personajni qulflaydi: profil avtomatik o'zgarmaydi va ovozi qayta tanlanmaydi."""
    _init()
    return bool(db._x("UPDATE characters SET admin_locked=?, needs_review=0, speaker_uncertain=0 WHERE character_id=?", (int(on), cid), "rowcount"))


def split(cid: int) -> str:
    """Noto'g'ri birlashgan personajni ajratadi: bir xil profilli YANGI personaj (ovozsiz, needs_review). Admin keyin /charvoice bilan ovoz beradi."""
    _init()
    r = get(cid)
    if not r:
        return "personaj topilmadi"
    n = db._x("INSERT INTO characters(series_id,character_name,voice_gender,confidence,f0,df,seconds,needs_review,speaker_uncertain,note,created,speaker_embedding) "
              "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
              (r["series_id"], f"{r['character_name']} (2)", r["voice_gender"], r["confidence"], r["f0"], r["df"], 0, 1, 1,
               f"c{cid} dan ajratildi", int(time.time()), r.get("speaker_embedding") or ""))
    return f"c{cid} dan c{n} ajratildi (ovozsiz, ko'rib chiqish kerak). Ovoz: /charvoice c{n} <ovoz>"


def history(cid: int) -> dict:
    _init()
    return {"voices": [dict(x) for x in db._x("SELECT * FROM character_voice_history WHERE character_id=? ORDER BY id", (cid,), "all")],
            "appearances": [dict(x) for x in db._x("SELECT * FROM character_appearances WHERE character_id=? ORDER BY id", (cid,), "all")]}
