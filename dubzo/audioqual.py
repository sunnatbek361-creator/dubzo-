"""v6.10 — audio SIFAT darvozasi. Sifat past bo'lsa jins/spiker qarori chiqarilmaydi (UNCERTAIN).
Hamma chegara TAXMINIY (haqiqiy yorliqli audioda kalibrlanmagan): ular "qaror chiqarmaslik" tomonga konservativ tanlangan."""
from __future__ import annotations

import numpy as np

MIN_SPEECH_S = 1.0        # segmentdagi faol nutq (s)
SNR_MIN_DB = 12.0         # taxminiy SNR (nutq kadrlari p90 energiyasi - shovqin poli p10)
CLIP_MAX = 0.01           # |x|>=0.98 namunalar ulushi
SPEECH_RATIO_MIN = 0.25   # kadrlarning kamida shuncha qismi nutq


def _frames(x: np.ndarray, sr: int, ms: float = 20.0) -> np.ndarray:
    h = int(sr * ms / 1000)
    n = len(x) // h
    return np.sqrt(np.mean(x[:n * h].reshape(n, h) ** 2, axis=1) + 1e-12) if n else np.array([])


def assess(x: np.ndarray, sr: int = 8000) -> dict:
    """x — float [-1,1]. Qaytaradi {"ok","reasons","snr_db","speech_s","speech_ratio","clip_ratio"}."""
    x = np.asarray(x, dtype=np.float64)
    r = {"ok": False, "reasons": [], "snr_db": None, "speech_s": 0.0, "speech_ratio": 0.0, "clip_ratio": 0.0}
    e = _frames(x, sr)
    if len(e) < 10:
        r["reasons"].append("too_short")
        return r
    db = 20 * np.log10(e)
    floor, top = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    act = db > max(floor + 6.0, top - 25.0)
    r["speech_ratio"] = float(act.mean())
    r["speech_s"] = float(act.sum() * 0.02)
    r["snr_db"] = round(top - floor, 1)
    r["clip_ratio"] = float(np.mean(np.abs(x) >= 0.98))
    if top < -50.0:
        r["reasons"].append("silent")
    if r["speech_s"] < MIN_SPEECH_S:
        r["reasons"].append("short_speech")
    if r["speech_ratio"] < SPEECH_RATIO_MIN:
        r["reasons"].append("low_speech_ratio")
    if r["snr_db"] < SNR_MIN_DB:
        r["reasons"].append("low_snr")
    if r["clip_ratio"] > CLIP_MAX:
        r["reasons"].append("clipped")
    r["ok"] = not r["reasons"]
    return r
