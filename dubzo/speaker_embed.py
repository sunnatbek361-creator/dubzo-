"""Ovoz izi (speaker embedding) — v6.7. DIQQAT: bu NEYRON embedding EMAS (ECAPA/x-vector yo'q: torch o'rnatilmagan).
MFCC statistikasi (o'rtacha + std, numpy) — spektral tembrni tasvirlaydi. Faqat YORDAMCHI signal: F0 va formant bilan birga
ishlatiladi, yagona asos emas. Aniqligi haqiqiy kino bo'yicha o'lchanmagan; noaniq holatda personaj birlashtirilmaydi (needs_review).
"""
from __future__ import annotations

import math

NC = 20            # MFCC soni (c0 tashlab yuboriladi -> NC-1 ta)
DIM = 2 * (NC - 1)
EMB_MAX = 1.5      # veto chegarasi (SCALE'ga normallangan RMS masofa). Tajriba: qo'shni oynalar p90=1.44, +-20% pitch/formant siljish p10=1.29 -> ZAIF ajratish
# Har bir o'lchamning tipik o'zgaruvchanligi: haqiqiy epizod audiosining 2 soniyalik oynalaridan (6 fayl) olingan std (calibrate.py)
SCALE: list[float] | None = [10.0047, 7.2453, 3.9794, 3.4254, 3.6895, 2.7794, 2.4652, 2.0588, 2.292, 1.9805, 1.7237, 1.6309, 1.9195, 1.4292, 1.4253, 1.2651, 1.1949, 1.1224, 0.942, 5.3933, 3.6592, 2.8951, 1.9843, 1.404, 1.3866, 1.3614, 1.1072, 0.9679, 0.9098, 1.0157, 1.0738, 1.1732, 1.0676, 0.8965, 0.763, 0.7553, 0.6005, 0.5478]


def _np():
    try:
        import numpy as np
        return np
    except Exception:  # noqa: BLE001
        return None


def _mel_fb(np, sr: int, nfft: int, nm: int = 26):
    def hz2m(f): return 2595 * np.log10(1 + f / 700)
    def m2hz(m): return 700 * (10 ** (m / 2595) - 1)
    pts = m2hz(np.linspace(hz2m(80), hz2m(sr / 2 * 0.98), nm + 2))
    bins = np.floor((nfft + 1) * pts / sr).astype(int)
    fb = np.zeros((nm, nfft // 2 + 1))
    for i in range(nm):
        l, c, r = bins[i], bins[i + 1], bins[i + 2]
        for k in range(l, c):
            fb[i, k] = (k - l) / max(c - l, 1)
        for k in range(c, r):
            fb[i, k] = (r - k) / max(r - c, 1)
    return fb


def embed(pcm, start: float, end: float, sr: int = 8000):
    """pcm (int16 massiv) dagi [start,end) qismidan vektor (DIM,) yoki None (numpy yo'q / nutq yetarli emas)."""
    np = _np()
    if np is None:
        return None
    a, b = max(0, int(start * sr)), min(int(end * sr), len(pcm))
    if b - a < int(0.4 * sr):
        return None
    x = np.asarray(pcm[a:b], dtype=np.float64)
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    n, hop = int(0.025 * sr), int(0.010 * sr)
    nfft = 256 if sr <= 8000 else 512
    if len(x) < n + hop:
        return None
    idx = np.arange(n)[None, :] + hop * np.arange((len(x) - n) // hop)[:, None]
    fr = x[idx] * np.hamming(n)
    en = np.log(np.sum(fr ** 2, axis=1) + 1e-9)
    if float(np.sqrt(np.mean(x ** 2))) < 30.0:        # amalda sukunat (int16 shkalasida) — ovoz izi yo'q
        return None
    keep = en > (np.percentile(en, 90) - 4.5)          # faqat nutqli (baland energiyali) kadrlar; sukunat/shovqin tashlanadi
    if keep.sum() < 20:
        return None
    sp = np.abs(np.fft.rfft(fr[keep], nfft)) ** 2
    mel = np.log(sp @ _mel_fb(np, sr, nfft).T + 1e-9)
    k = np.arange(mel.shape[1])
    dct = np.cos(math.pi / mel.shape[1] * (k[None, :] + 0.5) * np.arange(NC)[:, None])
    c = (mel @ dct.T)[:, 1:]
    return np.concatenate([c.mean(axis=0), c.std(axis=0)])


def aggregate(vecs, weights):
    """Davomiylik bo'yicha vaznli o'rtacha. Bo'sh bo'lsa None."""
    np = _np()
    pairs = [(v, w) for v, w in zip(vecs, weights) if v is not None and w > 0]
    if np is None or not pairs:
        return None
    tot = sum(w for _, w in pairs)
    return sum(np.asarray(v) * w for v, w in pairs) / tot


def distance(a, b) -> float | None:
    """SCALE'ga normallangan RMS masofa (kichik = o'xshash). None — solishtirib bo'lmaydi."""
    np = _np()
    if np is None or a is None or b is None:
        return None
    a, b = np.asarray(a, dtype=float), np.asarray(b, dtype=float)
    if a.shape != b.shape or a.shape[0] != DIM:
        return None
    s = np.asarray(SCALE if SCALE else [1.0] * DIM)
    return float(np.sqrt(np.mean(((a - b) / s) ** 2)))


def to_json(v) -> str:
    import json
    return "" if v is None else json.dumps([round(float(x), 4) for x in v])


def from_json(s):
    import json
    try:
        v = json.loads(s) if s else None
    except ValueError:
        return None
    return v if isinstance(v, list) and len(v) == DIM else None
