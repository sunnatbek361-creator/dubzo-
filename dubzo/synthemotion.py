"""v6.14 — SINTETIK emotsional nutq (FAQAT sinov). Ma'lum parametrlar (balandlik, F0 siljishi/o'zgaruvchanligi, ovozsizlik, titrash, davomiylik) bilan
yasalgan 'emotsiya'lar: bu HAQIQIY emotsiya EMAS — faqat aniqlash MANTIG'ining nazorat ostidagi tekshiruvi. Real nutqdagi aniqlik shu bilan tasdiqlanmaydi."""
from __future__ import annotations

import numpy as np

import synthvoice

SR = synthvoice.SR
# emotsiya -> (f0 koeffitsiyent, f0 chuqurligi, balandlik dB (bazaga nisbatan), davomiylik koeffitsiyenti, qo'shimcha)
PROFILES = {
    "neutral": (1.00, 0.10, 0.0, 1.0, {}),
    "happy": (1.22, 0.22, +1.0, 0.8, {}),
    "sad": (0.84, 0.04, -4.0, 1.3, {}),
    "angry": (1.04, 0.20, +5.0, 0.8, {}),
    "shouting": (1.28, 0.14, +11.0, 0.9, {}),
    "whispering": (1.00, 0.10, -14.0, 1.1, {"whisper": True}),
    "fearful": (1.35, 0.10, -1.0, 0.75, {"tremor": 0.04}),
    "crying": (0.95, 0.10, -3.0, 1.2, {"tremor": 0.06}),
}


def speaker(rng, f0=120.0, kind="male"):
    return synthvoice.make_speaker(kind, rng, f0=f0)


def utt(spk: dict, emotion: str, rng, base_dur: float = 2.0) -> np.ndarray:
    k, depth, db, dk, extra = PROFILES[emotion]
    sp = dict(spk, f0=spk["f0"] * k, depth=depth, **extra)
    x = synthvoice.utterance(sp, rng, dur=base_dur * dk, noise_db=-40.0).astype(np.float64)
    e = np.sqrt(np.mean(x ** 2) + 1e-9)
    target = 1200.0 * 10 ** (db / 20)                                       # faol RMS: neytral ~ -20 dBFS; emotsiya dB siljishi ANIQ
    return np.clip(x / e * target, -32768, 32767).astype(np.int16)


def scene(spk: dict, emotions: list[str], rng, base_dur: float = 2.0, gap: float = 0.6, words: int = 6):
    """-> (pcm int16 8 kHz, segments [(s,e,text)], speakers). Matn: so'zlar soni davomiylikka qarab (tezlik tabiiy)."""
    parts, segs, t = [], [], 0.0
    for emo in emotions:
        u = utt(spk, emo, rng, base_dur)
        parts.append(np.zeros(int(gap * SR), dtype=np.int16))
        t += gap
        d = len(u) / SR
        segs.append((t, t + d, ("boo hoo " if emo == "crying" else "") + " ".join(["soz"] * words)))                 # so'zlar soni doimiy -> tezlik davomiylikdan
        parts.append(u)
        t += d
    parts.append(np.zeros(int(gap * SR), dtype=np.int16))
    return np.concatenate(parts), segs
