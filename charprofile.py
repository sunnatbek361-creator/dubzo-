"""v6.23 — DOIMIY PERSONAJ OVOZ PROFILI (serial bo'yicha).

Bu modul `characters` jadvali ustidagi profil qatlami: har personaj uchun 11 maydonli doimiy profil
(character_id, speaker_id, voice_embedding, dub_voice_id, gender, voice_provider, voice_model, voice_settings,
identity_confidence, created_episode, last_verified_episode) + identity_state + o'zgarishlar tarixi.

Qoidalar:
- bitta personaj = bitta doimiy dub_voice_id; keyingi qismlarda qayta tanlanmaydi (tts/manager.plan — `_permanent`);
- provayder/ovoz yo'qolsa: bog'lama O'ZGARMAYDI, faqat shu ishga bir jinsdagi vaqtincha zaxira (voqea: provider_unavailable);
- shaxsiyat (kim gapiryapti) ovoz/emotsiya/qichqiriq/pichirlashdan EMAS, ovoz izi + mustaqil dalildan (crossid) aniqlanadi;
- dalil yetarli bo'lmasa: UNKNOWN yoki NEEDS_REVIEW — mavjud personajga majburan bog'lanmaydi;
- admin tasdiqlamagan kuchsiz moslik doimiy profil markaziga (centroid) YOZILMAYDI;
- ishonch (identity_confidence) hech qachon sun'iy 1.00 bo'lmaydi (yuqori chegara 0.99).
HALOL QAYD: ishonch chegaralari (PROFILE_UPDATE_SCORE va crossid.* ) HAQIQIY belgilangan ma'lumotlarda KALIBRLANMAGAN
(scripts/calibrate_identity.py tayyor, ma'lumot kerak). Yuz/lab-sinxron (vizual) identifikatsiya ulanmagan: crossid `visual` ilgagi bor, manba yo'q."""
from __future__ import annotations

import json
import time

import db

STATES = ("CONFIRMED", "MATCHED", "NEW", "NEEDS_REVIEW", "UNKNOWN")
PROFILE_UPDATE_SCORE = 0.70       # KALIBRLANMAGAN: shundan past avtomatik moslik profil markazini yangilamaydi
MAX_CONF = 0.99
_ready = False


def _ensure():
    global _ready
    if _ready and db._conn is not None:     # noqa: SLF001
        return
    import characters
    characters._init()
    for col in ("voice_model TEXT DEFAULT ''", "created_episode INTEGER DEFAULT 0", "last_verified_episode INTEGER DEFAULT 0",
                "identity_confidence REAL DEFAULT 0", "identity_state TEXT DEFAULT 'UNKNOWN'", "speaker_id TEXT DEFAULT ''"):
        try:
            db._x("ALTER TABLE characters ADD COLUMN " + col)
        except Exception:  # noqa: BLE001
            pass
    db._x("""CREATE TABLE IF NOT EXISTS character_profile_events(
        id INTEGER PRIMARY KEY AUTOINCREMENT, character_id INTEGER, series_id INTEGER DEFAULT 0, episode INTEGER DEFAULT 0, kind TEXT DEFAULT '',
        provider TEXT DEFAULT '', voice_id TEXT DEFAULT '', model TEXT DEFAULT '', detail TEXT DEFAULT '', actor TEXT DEFAULT 'auto', ts INTEGER)""")
    db._x("CREATE INDEX IF NOT EXISTS idx_cpe_char ON character_profile_events(character_id)")
    _ready = True


def log_event(cid: int, kind: str, episode: int = 0, provider: str = "", voice_id: str = "", model: str = "", detail: str = "", actor: str = "auto", series_id: int = 0):
    _ensure()
    db._x("INSERT INTO character_profile_events(character_id,series_id,episode,kind,provider,voice_id,model,detail,actor,ts) VALUES(?,?,?,?,?,?,?,?,?,?)",
          (int(cid), int(series_id or 0), int(episode or 0), kind[:32], provider[:40], voice_id[:80], model[:60], str(detail)[:300], actor[:20], int(time.time())))


def events(cid: int, limit: int = 50) -> list[dict]:
    _ensure()
    return [dict(r) for r in db._x("SELECT * FROM character_profile_events WHERE character_id=? ORDER BY id DESC LIMIT ?", (int(cid), limit), "all")]


def note_resolution(series_id: int, cid: int, label: str, episode: int, kind: str, score: float, seconds: float, confidence: float, admin_locked: bool):
    """characters.resolve har yorliq uchun chaqiradi. kind: MATCH | NEW | UNCERTAIN (crossid)."""
    _ensure()
    row = db._x("SELECT created_episode, last_verified_episode, identity_state, approved_by_admin, admin_locked FROM characters WHERE character_id=?", (cid,), "one")
    if not row:
        return
    confirmed = bool(admin_locked or row["admin_locked"] or row["approved_by_admin"] or row["identity_state"] == "CONFIRMED")
    if kind == "MATCH":
        state, conf, verified = ("CONFIRMED" if confirmed else "MATCHED"), min(MAX_CONF, max(0.0, score)), int(episode or 0)
    elif kind == "NEW":
        ok = seconds >= 3.0 and confidence >= 0.35
        state, conf, verified = ("CONFIRMED" if confirmed else ("NEW" if ok else "UNKNOWN")), min(MAX_CONF, max(0.0, confidence)), (int(episode or 0) if ok else 0)
    else:                                   # UNCERTAIN: majburan birlashtirilmaydi
        state, conf, verified = "NEEDS_REVIEW", min(MAX_CONF, max(0.0, score)), 0
    sets = {"identity_state": state, "identity_confidence": round(conf, 3), "speaker_id": (label or "")[:32]}
    if not row["created_episode"]:
        sets["created_episode"] = int(episode or 0)
    if verified:
        sets["last_verified_episode"] = verified
    db._x("UPDATE characters SET " + ",".join(f"{k}=?" for k in sets) + " WHERE character_id=?", (*sets.values(), cid))
    if kind == "UNCERTAIN":
        log_event(cid, "needs_review", episode, detail="shaxsiyat noaniq — doimiy profilga yozilmadi", series_id=series_id)


def confirm(cid: int, admin_id: int = 0, episode: int = 0) -> bool:
    """Admin tasdig'i: shaxsiyat va ovoz doimiy."""
    _ensure()
    r = db._x("UPDATE characters SET identity_state='CONFIRMED', approved_by_admin=1, needs_review=0 WHERE character_id=?", (int(cid),), "rowcount")
    if r:
        log_event(cid, "admin_confirm", episode, actor=f"admin:{admin_id}")
    return bool(r)


def record_voice(cid: int, provider: str, voice_id: str, model: str = "", episode: int = 0, source: str = "", settings: dict | None = None):
    """Ovoz tanlanganda (birinchi marta) yoki o'zgarganda (admin) yoziladi. Model/sozlama profilga yoziladi."""
    _ensure()
    cur = db._x("SELECT voice_provider p, voice_id v, voice_model m FROM characters WHERE character_id=?", (cid,), "one")
    if not cur:
        return
    sets = {}
    if model and cur["m"] != model:
        sets["voice_model"] = model
    if settings:
        sets["voice_settings"] = json.dumps(settings, ensure_ascii=False)
    if sets:
        db._x("UPDATE characters SET " + ",".join(f"{k}=?" for k in sets) + " WHERE character_id=?", (*sets.values(), cid))
    if not (cur["v"] or cur["p"]):
        log_event(cid, "selected", episode, provider, voice_id, model, source)
    elif (cur["p"], cur["v"]) != (provider, voice_id):
        log_event(cid, "admin_change" if source == "admin" else "voice_changed", episode, provider, voice_id, model, f"{cur['p']}:{cur['v']} -> {provider}:{voice_id}",
                  actor="admin" if source == "admin" else "auto")
    elif model and cur["m"] and cur["m"] != model:
        log_event(cid, "model_changed", episode, provider, voice_id, model, f"{cur['m']} -> {model}")


def record_manager_events(series_id: int, episode: int, evs: list[dict], models: dict | None = None):
    """tts/manager.plan voqealari -> tarix. provider_unavailable: dub_voice_id O'ZGARMAGAN (faqat vaqtincha zaxira)."""
    _ensure()
    for e in evs or []:
        sp = str(e.get("speaker") or "")
        if not (sp.startswith("c") and sp[1:].isdigit()):
            continue
        cid, kind = int(sp[1:]), e.get("kind")
        prov, _, vid = str(e.get("voice") or "").partition(":")
        if kind == "provider_unavailable":
            log_event(cid, "provider_changed_kept", episode, prov, vid, (models or {}).get(prov, ""), f"vaqtincha zaxira: {e.get('fallback') or '—'}; doimiy ovoz saqlandi", series_id=series_id)
        elif kind == "needs_review":
            db._x("UPDATE characters SET needs_review=1 WHERE character_id=?", (cid,))
            st = db._x("SELECT identity_state s FROM characters WHERE character_id=?", (cid,), "one")
            if st and st["s"] != "CONFIRMED":
                db._x("UPDATE characters SET identity_state='NEEDS_REVIEW' WHERE character_id=?", (cid,))
            log_event(cid, "needs_review", episode, prov, vid, "", str(e.get("reason") or ""), series_id=series_id)
        elif kind == "admin_change":
            log_event(cid, "admin_change", episode, prov, vid, "", str(e.get("reason") or ""), actor="admin", series_id=series_id)


def profile(cid: int) -> dict | None:
    """11 maydonli doimiy profil + holat + tarix."""
    _ensure()
    import characters
    import speaker_embed
    r = characters.get(int(cid))
    if not r:
        return None
    emb = speaker_embed.from_json(r.get("speaker_embedding") or "")
    try:
        settings = json.loads(r.get("voice_settings") or "{}")
    except ValueError:
        settings = {}
    return {"character_id": r["character_id"], "series_id": r["series_id"], "speaker_id": r.get("speaker_id") or f"c{r['character_id']}",
            "voice_embedding": (list(map(float, getattr(emb, "tolist", lambda: emb)())) if emb is not None else None),
            "dub_voice_id": r.get("voice_id") or "", "gender": r.get("voice_gender") or "neutral", "voice_provider": r.get("voice_provider") or "",
            "voice_model": r.get("voice_model") or "", "voice_settings": settings, "identity_confidence": float(r.get("identity_confidence") or 0),
            "created_episode": int(r.get("created_episode") or 0), "last_verified_episode": int(r.get("last_verified_episode") or 0),
            "identity_state": r.get("identity_state") or "UNKNOWN", "needs_review": bool(r.get("needs_review")),
            "history": events(cid, 30), "voice_history": [dict(x) for x in db._x("SELECT * FROM character_voice_history WHERE character_id=? ORDER BY id DESC", (cid,), "all")]}


def series_profiles(series_id: int) -> list[dict]:
    """Faqat SHU serial personajlari (serial bazalari aralashmaydi)."""
    _ensure()
    import characters
    return [p for p in (profile(r["character_id"]) for r in characters.list_chars(int(series_id))) if p]
