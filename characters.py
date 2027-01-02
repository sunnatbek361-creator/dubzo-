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
F0_TIGHT = 0.05         # v6.10: neyron embedding YO'Q bo'lsa avtomatik birlashtirish faqat shu tor chegarada (aks holda 'ehtimol bir xil', birlashtirilmaydi)
DF_TIGHT = 0.025
MIN_NEW_SEC = 3.0       # v6.10: shundan kam nutqli profildan yaratilgan personaj 'vaqtinchalik' (provisional) — ovoz bog'lamasi tasdiqlanmaydi
_ready = False


@dataclass
class Profile:
    gender: str = "neutral"
    confidence: float = 0.0
    f0: float = 0.0
    df: float = 0.0
    seconds: float = 0.0
    emb: object = None          # MFCC ovoz izi (speaker_embed) yoki None
    ctx: dict | None = None     # v6.11: dialog konteksti (crossid.build_context) — ovozdan mustaqil dalil
    verdict: str = ""           # v6.11: shu videodagi jins verdikti (male|female|uncertain) — manba ovozi holati
    quality_low: bool = False   # v6.11: audio sifati past -> qat'iy MATCH/NEW qarori yo'q
    video_key: str = ""
    visual: str | None = None   # v6.11: vizual identifikator (ulangan bo'lsa); hozircha pipeline'ga ulanmagan
    backend: str = ""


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
                "voice_settings TEXT DEFAULT ''",
                # v6.11: manba (source) identifikatsiyasi va dublyaj ovozi (dub voice) ALOHIDA saqlanadi
                "source_profile TEXT DEFAULT ''", "gender_status TEXT DEFAULT 'uncertain'", "voice_lock INTEGER DEFAULT 0",
                "voice_assignment_source TEXT DEFAULT ''", "link_hint INTEGER DEFAULT 0", "crossid_json TEXT DEFAULT ''"):
        try:
            db._x("ALTER TABLE characters ADD COLUMN " + col)
        except Exception:  # noqa: BLE001  (ustun bor)
            pass
    db._x("""CREATE TABLE IF NOT EXISTS character_appearances(
        id INTEGER PRIMARY KEY AUTOINCREMENT, character_id INTEGER, series_id INTEGER, episode INTEGER DEFAULT 0, label TEXT DEFAULT '',
        seconds REAL DEFAULT 0, f0 REAL DEFAULT 0, df REAL DEFAULT 0, emb_dist REAL, how TEXT DEFAULT '', created INTEGER)""")
    db._x("CREATE INDEX IF NOT EXISTS idx_app_char ON character_appearances(character_id)")
    for col in ("video_key TEXT DEFAULT ''", "decision TEXT DEFAULT ''", "evidence TEXT DEFAULT ''"):
        try:
            db._x("ALTER TABLE character_appearances ADD COLUMN " + col)
        except Exception:  # noqa: BLE001
            pass
    db._x("""CREATE TABLE IF NOT EXISTS video_profiles(
        video_key TEXT PRIMARY KEY, scope TEXT DEFAULT '', episode INTEGER DEFAULT 0, profile_json TEXT DEFAULT '', created INTEGER)""")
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


def _tight(p: Profile, row) -> bool:
    d0 = abs(math.log(p.f0 / row["f0"]))
    if d0 > F0_TIGHT:
        return False
    if p.df > 0 and (row["df"] or 0) > 0 and abs(math.log(p.df / row["df"])) > DF_TIGHT:
        return False
    return True


def _policy() -> str:
    """char_match_policy: evidence (v6.11 standart: ovoz + mustaqil tasdiq) | strict (v6.10) | loose (v6.9)."""
    try:
        p = (db.get_setting("char_match_policy") or "evidence").lower()
    except Exception:  # noqa: BLE001
        p = "evidence"
    return p if p in ("evidence", "strict", "loose") else "evidence"


def source_profile(row) -> dict:
    import json
    try:
        v = json.loads((row["source_profile"] if "source_profile" in row.keys() else row.get("source_profile")) or "") if row else {}
        return v if isinstance(v, dict) else {}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def _save_sp(cid: int, sp: dict):
    import json
    import crossid
    db._x("UPDATE characters SET source_profile=?, gender_status=? WHERE character_id=?",
          (json.dumps(sp, ensure_ascii=False), crossid.gender_status(sp), cid))


def _strict_matching() -> bool:
    """Neyron embedding bo'lmasa (yoki char_match_policy=strict) o'xshash-lekin-tor-emas moslik avtomatik birlashtirilmaydi."""
    try:
        pol = (db.get_setting("char_match_policy") or "strict").lower()
        if pol == "loose":
            return False
        if pol == "evidence":
            pol = "strict"
        import embedder
        return not embedder.backend_info().get("neural")
    except Exception:  # noqa: BLE001
        return True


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


def _resolve_evidence(series_id: int, profiles: dict[str, Profile], episode: int, rows: list[dict]) -> dict[str, int]:
    """v6.11: har bir yorliq uchun crossid.decide -> MATCH | NEW | UNCERTAIN. Faqat ovoz o'xshashligi birlashtirmaydi."""
    import crossid
    try:
        import embedder
        neural = bool(embedder.backend_info().get("neural"))
    except Exception:  # noqa: BLE001
        neural = False
    for r in rows:
        r["_sp"] = source_profile(r)
    used: set[int] = set()
    out: dict[str, int] = {}
    for label in sorted(profiles, key=lambda s: -profiles[s].seconds):
        p = profiles[label]
        dec = crossid.decide(p, rows, used, episode, p.ctx, list(out.values()), neural, p.visual)
        how = {crossid.MATCH: "MATCH", crossid.NEW: "yangi", crossid.UNCERTAIN: "noaniq"}[dec.kind]
        import charprofile
        confirmed_variant = dec.kind == crossid.MATCH
        strong = dec.kind == crossid.MATCH and dec.score >= charprofile.PROFILE_UPDATE_SCORE
        if dec.kind == crossid.MATCH:
            cid = dec.cid
            r = next(x for x in rows if x["character_id"] == cid)
            if r["admin_locked"]:
                how = "qulflangan"
            elif not strong and not r.get("approved_by_admin"):
                how = "MATCH(kuchsiz)"            # v6.23: tasdiqlanmagan kuchsiz moslik doimiy profil markaziga YOZILMAYDI (faqat ko'rinish qayd etiladi)
                confirmed_variant = False
            else:
                w0, w1 = float(r["seconds"] or 0), max(p.seconds, 0.1)
                tot = w0 + w1
                old = speaker_embed.from_json(r["speaker_embedding"])
                emb = speaker_embed.aggregate([old, p.emb], [w0, w1]) if (old is not None and p.emb is not None) else (old if old is not None else p.emb)
                db._x("UPDATE characters SET f0=?, df=?, seconds=?, speaker_embedding=?, link_hint=0 WHERE character_id=?",
                      ((r["f0"] * w0 + p.f0 * w1) / tot, ((r["df"] or 0) * w0 + (p.df or r["df"] or 0) * w1) / tot, tot,
                       speaker_embed.to_json(emb), cid))
        elif dec.kind == crossid.NEW:
            cid = _new(series_id, p, bool(rows) and p.confidence < 0.5 and p.seconds >= 3.0, "yangi personaj" if rows else "birinchi qism")
            r = None
            confirmed_variant = True                      # yangi personaj o'zining birinchi ko'rinishi (tarix = 1)
        else:
            note = ("ehtimol c%d bilan bir xil (tasdiqlanmagan): %s" % (dec.hint, "; ".join(dec.reasons))) if dec.hint else ("vaqtinchalik: " + "; ".join(dec.reasons))
            cid = _new(series_id, p, True, note)
            db._x("UPDATE characters SET speaker_uncertain=1, link_hint=? WHERE character_id=?", (dec.hint or 0, cid))
            r = None
            confirmed_variant = True
        row_now = get(cid) or {}
        if how != "qulflangan":
            sp = crossid.add_variant(source_profile(row_now), crossid.new_variant(p, p.video_key, episode, p.verdict, p.backend, how), p.ctx,
                                     confirmed_variant, p.visual)
            sp = crossid.add_cooccur(sp, [x for x in out.values() if x != cid])
            _save_sp(cid, sp)
        import json
        db._x("UPDATE characters SET crossid_json=? WHERE character_id=?", (json.dumps(dec.as_dict(), ensure_ascii=False), cid))
        used.add(cid)
        try:
            ed = speaker_embed.distance(p.emb, speaker_embed.from_json(db._x("SELECT speaker_embedding e FROM characters WHERE character_id=?",
                                                                            (cid,), "one")["e"]))
            db._x("INSERT INTO character_appearances(character_id,series_id,episode,label,seconds,f0,df,emb_dist,how,created,video_key,decision,evidence) "
                  "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (cid, series_id, int(episode or 0), label, p.seconds, p.f0, p.df, ed, how, int(time.time()), p.video_key, dec.kind,
                   json.dumps(dec.evidence, ensure_ascii=False)))
        except Exception:  # noqa: BLE001
            pass
        try:
            charprofile.note_resolution(series_id, cid, label, episode, {crossid.MATCH: "MATCH", crossid.NEW: "NEW"}.get(dec.kind, "UNCERTAIN"), dec.score,
                                        p.seconds, p.confidence, bool(r and r["admin_locked"]))
        except Exception:  # noqa: BLE001  (profil yozilmasa ham dublyaj to'xtamaydi)
            pass
        out[label] = cid
    # kelgusi videolar uchun birga gaplashish tarixi (kontekst dalili)
    ids = list(out.values())
    for cid in ids:
        try:
            _save_sp(cid, crossid.add_cooccur(source_profile(get(cid)), [x for x in ids if x != cid]))
        except Exception:  # noqa: BLE001
            pass
    return out


def resolve(series_id: int, profiles: dict[str, Profile], episode: int = 0) -> dict[str, int]:
    """yorliq -> character_id. Ko'p gapirgan yorliqdan boshlab; bir personaj ikki yorliqqa berilmaydi."""
    _init()
    rows = list_chars(series_id)
    if _policy() == "evidence":
        return _resolve_evidence(series_id, profiles, episode, rows)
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
        if cands and (len(cands) == 1 or cands[1][0] - cands[0][0] >= AMBIG_MARGIN) and _strict_matching() and not _tight(p, cands[0][1]):
            # v6.10 ZERO-GUESS: o'xshash, lekin ishonchli emas — birlashtirmaymiz; vaqtinchalik personaj + "ehtimol c<ID>" izohi (admin /charmerge)
            cid = _new(series_id, p, True, f"ehtimol c{cands[0][1]['character_id']} bilan bir xil (tasdiqlanmagan)")
            db._x("UPDATE characters SET speaker_uncertain=1 WHERE character_id=?", (cid,))
            how = "noaniq"
        elif cands and (len(cands) == 1 or cands[1][0] - cands[0][0] >= AMBIG_MARGIN):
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
        elif p.seconds < MIN_NEW_SEC or p.f0 <= 0:
            # v6.10: dalil kam — "yangi personaj" qat'iy xulosa EMAS: vaqtinchalik (provisional) yozuv, needs_review + speaker_uncertain;
            # ovoz bog'lamasi tasdiqlanmaydi/saqlanmaydi (tts_bridge: pending), admin yoki keyingi qism hal qiladi.
            cid = _new(series_id, p, True, "vaqtinchalik: dalil kam")
            db._x("UPDATE characters SET speaker_uncertain=1 WHERE character_id=?", (cid,))
            how = "kutilmoqda"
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


def sync_voice(cid: int, voice_ref: str, gender: str, confidence: float, approved: bool, source: str = ""):
    """Ovoz tanlovini personaj qatoriga yozadi (ko'rinish uchun; haqiqat manbai — tts_voice_map). v6.11: source -> voice_assignment_source;
    admin tasdig'i (approved) dublyaj ovozini QULFLAYDI (voice_lock=1)."""
    _init()
    prov, _, vid = (voice_ref or "").partition(":")
    cur = db._x("SELECT voice_provider p, voice_id v FROM characters WHERE character_id=?", (cid,), "one")
    if cur and (cur["p"], cur["v"]) != (prov, vid) and (prov or vid):
        db._x("INSERT INTO character_voice_history(character_id,voice_provider,voice_id,changed_by,reason,created) VALUES(?,?,?,?,?,?)",
              (cid, prov, vid, "admin" if approved else "auto", "ovoz tanlandi" if not cur["v"] else "ovoz almashdi", int(time.time())))
    db._x("UPDATE characters SET voice_id=?, voice_provider=?, voice_gender=?, confidence=?, approved_by_admin=?, voice_assignment_source=? WHERE character_id=?",
          (vid, prov, gender or "neutral", float(confidence or 0), int(bool(approved)), source or ("admin" if approved else "auto"), cid))
    if approved:
        db._x("UPDATE characters SET voice_lock=1 WHERE character_id=?", (cid,))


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
    try:                                                 # v6.11: manba personajning ovoz variantlari va konteksti dst ga o'tadi (ovoz o'zgargan personaj keyingi videoda tanilsin)
        import crossid
        sa, sb = source_profile(a), source_profile(b)
        merged = dict(sb)
        merged["variants"] = ((sb.get("variants") or []) + [dict(v, how="merged") for v in (sa.get("variants") or [])])[-crossid.MAX_VARIANTS:]
        merged["context"] = crossid.merge_context(sb.get("context"), sa.get("context"))
        merged["n_confirmed"] = int(sb.get("n_confirmed", 0)) + int(sa.get("n_confirmed", 0)) + 1       # admin tasdig'i = tasdiqlangan ko'rinish
        merged["n_match"] = int(sb.get("n_match", 0)) + 1
        _save_sp(dst, merged)
        db._x("UPDATE characters SET link_hint=? WHERE link_hint=?", (dst, src))
    except Exception:  # noqa: BLE001
        pass
    db.tts_binding_delete(scope, key(src))
    db._x("UPDATE characters SET needs_review=0 WHERE character_id=?", (dst,))
    db._x("UPDATE character_appearances SET character_id=? WHERE character_id=?", (dst, src))
    db._x("UPDATE character_voice_history SET character_id=? WHERE character_id=?", (dst, src))
    db._x("DELETE FROM characters WHERE character_id=?", (src,))
    return f"c{src} → c{dst} birlashtirildi (ovoz: c{dst} ning ovozi)"


def lock(cid: int, on: bool = True) -> bool:
    """Admin personajni qulflaydi: profil avtomatik o'zgarmaydi va ovozi qayta tanlanmaydi."""
    _init()
    ok = bool(db._x("UPDATE characters SET admin_locked=?, voice_lock=?, needs_review=0, speaker_uncertain=0 WHERE character_id=?", (int(on), int(on), cid), "rowcount"))
    if ok:
        try:
            import dubvoice                              # v6.11: tts_voice_map bog'lamasi ham 'locked' bo'ladi (manager avtomatik almashtirmaydi)
            dubvoice.set_lock(cid, on)
        except Exception:  # noqa: BLE001
            pass
    return ok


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


def suggestions(series_id: int) -> list[dict]:
    """v6.11: UNCERTAIN personajlar uchun 'ehtimol bir xil' juftliklar (admin /charmerge bilan tasdiqlaydi) va dalillari."""
    import json
    _init()
    out = []
    for r in list_chars(series_id):
        h = int(r.get("link_hint") or 0)
        if h and get(h):
            try:
                dec = json.loads(r.get("crossid_json") or "{}")
            except ValueError:
                dec = {}
            out.append({"character": r["character_id"], "probably": h, "reasons": dec.get("reasons", []), "evidence": dec.get("evidence", {})})
    return out


def history(cid: int) -> dict:
    _init()
    return {"voices": [dict(x) for x in db._x("SELECT * FROM character_voice_history WHERE character_id=? ORDER BY id", (cid,), "all")],
            "appearances": [dict(x) for x in db._x("SELECT * FROM character_appearances WHERE character_id=? ORDER BY id", (cid,), "all")]}
