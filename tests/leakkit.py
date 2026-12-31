"""v6.22 test yordamchisi: SINTETIK 'ovoz' (glottal puls + formantlar) va haqiqiy audio ustida oyna aniqlash. Bu HAQIQIY TTS EMAS."""
from __future__ import annotations

import numpy as np
from scipy.signal import lfilter

SR = 16000
FORMANTS = {"male": (700, 1220, 2600), "female": (850, 1500, 3000)}
F0 = {"male": 110.0, "female": 210.0}


def synth_voice(dur: float, gender: str = "male", level_db: float = -20.0, seed: int = 0, sr: int = SR) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(dur * sr)
    t = np.arange(n) / sr
    f0 = F0[gender] * (1 + 0.04 * np.sin(2 * np.pi * 0.7 * t + seed))
    ph = np.cumsum(f0) / sr + np.cumsum(rng.normal(0, 0.004, n))          # tabiiy jitter: puls vaqtlari qat'iy davriy emas
    ph = np.maximum.accumulate(ph)
    src = (np.diff(np.floor(ph), prepend=0) > 0).astype(np.float64)        # puls qatori
    src *= 0.6 + 0.8 * rng.random(n)                                      # puls amplitudasi o'zgaruvchan
    src = lfilter([1.0], [1.0, -0.97], src) + 0.02 * rng.standard_normal(n)
    y = src
    for fc in FORMANTS[gender]:
        r = 0.97
        th = 2 * np.pi * fc / sr
        y = lfilter([1.0 - r], [1.0, -2 * r * np.cos(th), r * r], y)
    y *= 0.5 + 0.5 * np.abs(np.sin(2 * np.pi * 3.5 * t + seed))            # bo'g'in modulyatsiyasi
    y /= max(float(np.sqrt(np.mean(y ** 2))), 1e-9)
    y *= 10 ** (level_db / 20.0)
    return y.astype(np.float32)


def energy_windows(x: np.ndarray, sr: int = SR, min_len: float = 0.8, gap: float = 0.3, rel_db: float = -12.0, n_max: int = 99) -> list[tuple[float, float]]:
    """Haqiqiy audioda nutq bloklari (energiya VAD; STT EMAS): 150-3800 Hz kadr darajasi eng baland blok darajasidan rel_db ichida bo'lsa."""
    import mixer
    lv = mixer._frame_levels(x, 0.0, len(x) / sr, sr)
    if lv.size < 5:
        return []
    top = float(np.percentile(lv, 90))
    on = lv > top + rel_db
    fr = 0.05
    out, i = [], 0
    while i < len(on):
        if on[i]:
            j, last = i, i
            while j < len(on) and (on[j] or (j - last) * fr < gap):
                if on[j]:
                    last = j
                j += 1
            a, b = i * fr, (last + 1) * fr
            if b - a >= min_len:
                out.append((round(a, 2), round(b, 2)))
            i = j
        else:
            i += 1
    return out[:n_max]


def truncate(wins, head: float = 0.30, tail: float = 0.50):
    """STT vaqt belgilari so'z boshi/oxirini kesib qo'yishini taqlid qiladi (oyna biroz torroq)."""
    return [(a + head, max(b - tail, a + head + 0.3)) for a, b in wins]
