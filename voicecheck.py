"""v6.10 — TTS natijasini TEKSHIRISH va oldingi ovoz bilan SOLISHTIRISH. Faqat ogohlantiradi (hech qachon dublyajni to'xtatmaydi / ovozni o'zi almashtirmaydi).
Har (personaj, ovoz) juftligi uchun birinchi sifatli klip(lar)dan ma'lumotnoma (F0, formant, spektral, MFCC izi) saqlanadi; keyingi klip/epizodlar u
bilan solishtiriladi. Belgilar: f0_drift, timbre_drift, emb_drift, gender_implausible, voice_changed. Chegaralar taxminiy (kalibrlanmagan).
DIQQAT: bu TTS chiqishining ESHITILADIGAN sifatini baholamaydi (titrash va h.k.) — faqat ovoz identifikatsiyasi barqarorligini o'lchaydi."""
from __future__ import annotations

import json
import logging
import subprocess
import time

import db
import speaker_embed
import voicefeat

log = logging.getLogger("voicecheck")
F0_DIFF_ST = 3.0
DF_REL = 0.15      # SINTETIK o'lchov: bir ovozning turli gaplarida DF farqi p95=10 %, maks 17 % -> timbre_drift ZAIF belgi (F0 drift ishonchliroq)
CENTROID_REL = 0.35
_ready = False


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("""CREATE TABLE IF NOT EXISTS voice_ref(character_key TEXT, voice_ref TEXT, n INTEGER DEFAULT 0, f0 REAL, df REAL, centroid REAL,
             emb TEXT DEFAULT '', updated INTEGER, PRIMARY KEY(character_key, voice_ref))""", (), "rowcount")
    db._x("""CREATE TABLE IF NOT EXISTS voice_check_log(id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, character_key TEXT, voice_ref TEXT,
             flags TEXT, f0 REAL, df REAL, created INTEGER)""", (), "rowcount")
    _ready = True


def analyze_clip(path):
    """TTS klip (mp3/wav) -> belgilar dict yoki None (ffmpeg/numpy yo'q yoki klip qisqa)."""
    try:
        import numpy as np
        raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
                             capture_output=True, timeout=30).stdout
        x = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2")
        if len(x) < 8000 * 0.8:
            return None
        f = voicefeat.extract(x, 0, len(x) / 8000)
        if not f or f.get("f0_med") is None:
            return None
        e = speaker_embed.embed(x, 0, len(x) / 8000)
        return {"f0": f["f0_med"], "df": f.get("df"), "centroid": f.get("centroid"), "emb": e, "dur": f["dur"]}
    except Exception:  # noqa: BLE001
        return None


def compare(ref: dict | None, cur: dict) -> list[str]:
    """ref/cur: {"f0","df","centroid","emb"}. Qaytaradi flaglar ro'yxati (bo'sh = o'xshash)."""
    flags = []
    if not ref:
        return flags
    import math
    if ref.get("f0") and cur.get("f0") and abs(12 * math.log2(cur["f0"] / ref["f0"])) > F0_DIFF_ST:
        flags.append("f0_drift")
    if ref.get("df") and cur.get("df") and abs(cur["df"] / ref["df"] - 1) > DF_REL:
        flags.append("timbre_drift")
    if ref.get("centroid") and cur.get("centroid") and abs(cur["centroid"] / ref["centroid"] - 1) > CENTROID_REL:
        flags.append("spectral_drift")
    d = speaker_embed.distance(ref.get("emb"), cur.get("emb"))
    if d is not None and d > speaker_embed.EMB_MAX:
        flags.append("emb_drift")
    return flags


def gender_implausible(expected: str, f0: float | None) -> bool:
    """Kutilgan jins aniq erkak/ayol bo'lsa va klip F0 si QARAMA-QARSHI aniq zonada bo'lsa True (konservativ)."""
    if not f0:
        return False
    return (expected == "male" and f0 >= 200.0) or (expected == "female" and f0 <= 125.0)


def reference(key: str, voice_ref: str) -> dict | None:
    _init()
    r = db._x("SELECT * FROM voice_ref WHERE character_key=? AND voice_ref=?", (key, voice_ref), "one")
    if not r:
        return None
    return {"n": r["n"], "f0": r["f0"], "df": r["df"], "centroid": r["centroid"], "emb": speaker_embed.from_json(r["emb"])}


def _merge(key, voice_ref, ref, cur):
    n0 = (ref or {}).get("n", 0)
    w0, w1 = n0, 1

    def mix(a, b):
        return b if a is None else (a if b is None else (a * w0 + b * w1) / (w0 + w1))
    emb = speaker_embed.aggregate([(ref or {}).get("emb"), cur.get("emb")], [w0 or 0.0001, w1]) if (ref or {}).get("emb") is not None and cur.get("emb") is not None \
        else ((ref or {}).get("emb") if (ref or {}).get("emb") is not None else cur.get("emb"))
    vals = (mix((ref or {}).get("f0"), cur.get("f0")), mix((ref or {}).get("df"), cur.get("df")), mix((ref or {}).get("centroid"), cur.get("centroid")))
    db._x("INSERT INTO voice_ref(character_key,voice_ref,n,f0,df,centroid,emb,updated) VALUES(?,?,?,?,?,?,?,?) "
          "ON CONFLICT(character_key,voice_ref) DO UPDATE SET n=excluded.n,f0=excluded.f0,df=excluded.df,centroid=excluded.centroid,emb=excluded.emb,updated=excluded.updated",
          (key, voice_ref, w0 + 1, vals[0], vals[1], vals[2], speaker_embed.to_json(emb), int(time.time())), "rowcount")


def check_clips(scope: str, key: str, voice_ref: str, expected_gender: str, clips: list, max_clips: int = 3, prev_voice_ref: str = "") -> dict:
    """Bitta personaj klip(lar)ini tekshiradi. Qaytaradi {"checked": n, "flags": [...], "details": {...}}. Hech qachon istisno ko'tarmaydi."""
    out = {"checked": 0, "flags": [], "voice_ref": voice_ref}
    try:
        _init()
        if prev_voice_ref and prev_voice_ref != voice_ref:
            out["flags"].append("voice_changed")
        ref = reference(key, voice_ref)
        merged = 0
        for c in [c for c in clips if c][:max_clips]:
            cur = analyze_clip(c)
            if not cur:
                continue
            out["checked"] += 1
            fl = compare(ref, cur)
            if gender_implausible(expected_gender, cur["f0"]):
                fl.append("gender_implausible")
            for f in fl:
                if f not in out["flags"]:
                    out["flags"].append(f)
            out["f0"], out["df"] = round(cur["f0"], 1), cur.get("df")
            if not fl:                       # faqat o'xshash klip ma'lumotnomaga qo'shiladi (drift to'planib ketmasin)
                _merge(key, voice_ref, ref, cur)
                ref = reference(key, voice_ref)
                merged += 1
        out["merged"] = merged
        if out["flags"]:
            db._x("INSERT INTO voice_check_log(scope,character_key,voice_ref,flags,f0,df,created) VALUES(?,?,?,?,?,?,?)",
                  (scope, key, voice_ref, ",".join(out["flags"]), out.get("f0"), out.get("df"), int(time.time())), "rowcount")
    except Exception:  # noqa: BLE001
        log.warning("TTS tekshiruvi xato (e'tiborsiz)", exc_info=True)
    return out
