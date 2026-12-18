"""Sintetik (manba-filtr) ovoz generatori — FAQAT sinov uchun. Bilingan (yorliqli) erkak/ayol/bola ovozlari, bir xil jinsdagi turli
"personajlar", shovqin. DIQQAT: bu HAQIQIY nutq emas — natijalar tasnif/klasterlash MANTIG'ining nazorat ostidagi tekshiruvi, real aniqlik EMAS.
Parametrlar adabiyotdagi taxminiy diapazonlar (Peterson–Barney/Hillenbrand tipidagi): F0 va yo'l uzunligi (formant masshtabi)."""
from __future__ import annotations

import numpy as np

SR = 8000
# unlilar: (F1, F2, F3) Hz, o'rtacha erkak yo'li uchun
VOWELS = {"a": (730, 1090, 2440), "e": (530, 1840, 2480), "i": (270, 2290, 3010), "o": (570, 840, 2410), "u": (300, 870, 2240)}
CLASS_PRIORS = {  # (F0 o'rt, F0 std, formant masshtabi o'rt, std)
    "male": (120.0, 18.0, 1.00, 0.05),
    "female": (205.0, 22.0, 1.17, 0.05),
    "child": (290.0, 30.0, 1.38, 0.06),
}


def _resonator(x, f, bw, sr):
    r = np.exp(-np.pi * bw / sr)
    a1, a2 = -2 * r * np.cos(2 * np.pi * f / sr), r * r
    y = np.zeros_like(x)
    for n in range(len(x)):
        y[n] = x[n] - a1 * (y[n - 1] if n >= 1 else 0.0) - a2 * (y[n - 2] if n >= 2 else 0.0)
    return y


def make_speaker(kind: str, rng: np.random.Generator, f0: float | None = None, scale: float | None = None) -> dict:
    m0, s0, m1, s1 = CLASS_PRIORS[kind]
    return {"kind": kind, "f0": float(f0 if f0 else max(70.0, rng.normal(m0, s0))), "scale": float(scale if scale else rng.normal(m1, s1)),
            "tilt": float(rng.uniform(0.94, 0.985)), "breath": float(rng.uniform(0.005, 0.03))}


def utterance(spk: dict, rng: np.random.Generator, dur: float = 2.0, noise_db: float = -35.0) -> np.ndarray:
    """int16 massiv (8 kHz)."""
    n = int(dur * SR)
    # F0 konturi: sekin intonatsiya + jitter
    t = np.arange(n) / SR
    f0 = spk["f0"] * (1 + 0.10 * np.sin(2 * np.pi * rng.uniform(0.4, 0.9) * t + rng.uniform(0, 6))) * (1 + 0.004 * rng.standard_normal(n))
    ph = np.cumsum(f0 / SR)
    pulses = np.zeros(n)
    idx = np.where(np.diff(np.floor(ph)) > 0)[0]
    pulses[idx] = 1.0
    src = np.convolve(pulses, np.exp(-np.arange(40) / 8.0) * (1 - np.exp(-np.arange(40) / 1.5)), mode="same")
    src += spk["breath"] * rng.standard_normal(n)
    # unlilar ketma-ketligi (har ~0.18 s), formantlar yo'l masshtabiga ko'ra
    out = np.zeros(n)
    seg = int(0.18 * SR)
    keys = list(VOWELS)
    for s in range(0, n, seg):
        v = VOWELS[keys[rng.integers(len(keys))]]
        x = src[s:s + seg]
        y = x
        for fi, (fv, bw) in enumerate(zip(v, (70, 110, 160))):
            y = _resonator(y, min(fv * spk["scale"], 3500.0), bw, SR)
        env = np.hanning(len(y)) ** 0.5
        out[s:s + len(y)] += y * env
    out = np.append(out[0], out[1:] - spk["tilt"] * 0.0 * out[:-1])
    out /= (np.max(np.abs(out)) + 1e-9)
    out = out * 0.5 * 32767
    out += rng.standard_normal(n) * 32767 * 0.5 * 10 ** (noise_db / 20)
    return np.clip(out, -32768, 32767).astype(np.int16)


def corpus(n_per_class: int = 12, utt_per_spk: int = 3, seed: int = 7, dur: float = 2.0, noise_db: float = -35.0):
    """[(speaker_id, kind, pcm)] — har bir 'personaj' alohida id."""
    rng = np.random.default_rng(seed)
    rows = []
    sid = 0
    for kind in ("male", "female", "child"):
        for _ in range(n_per_class):
            sp = make_speaker(kind, rng)
            for _ in range(utt_per_spk):
                rows.append((sid, kind, utterance(sp, rng, dur, noise_db)))
            sid += 1
    return rows
