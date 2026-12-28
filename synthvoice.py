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
    from scipy.signal import lfilter
    r = np.exp(-np.pi * bw / sr)
    return lfilter([1.0], [1.0, -2 * r * np.cos(2 * np.pi * f / sr), r * r], x)


def make_speaker(kind: str, rng: np.random.Generator, f0: float | None = None, scale: float | None = None) -> dict:
    m0, s0, m1, s1 = CLASS_PRIORS[kind]
    return {"kind": kind, "f0": float(f0 if f0 else max(70.0, rng.normal(m0, s0))), "scale": float(scale if scale else rng.normal(m1, s1)),
            "tilt": float(rng.uniform(0.94, 0.985)), "breath": float(rng.uniform(0.005, 0.03))}


def utterance(spk: dict, rng: np.random.Generator, dur: float = 2.0, noise_db: float = -35.0) -> np.ndarray:
    """int16 massiv (8 kHz)."""
    n = int(dur * SR)
    # F0 konturi: sekin intonatsiya + jitter
    t = np.arange(n) / SR
    flat = bool(spk.get("flat"))        # v6.11: "AI-o'xshash" sintetik ovoz: deyarli tekis F0, jittersiz (HAQIQIY AI-TTS EMAS)
    f0 = spk["f0"] * (1 + (0.01 if flat else float(spk.get('depth', 0.10))) * np.sin(2 * np.pi * rng.uniform(0.4, 0.9) * t + rng.uniform(0, 6))) * (1 + (0.0 if flat else 0.004) * rng.standard_normal(n))
    if spk.get('tremor'):                 # v6.14 (sinov): F0 titrashi (yig'i/qo'rquv ishorasi)
        f0 = f0 * (1 + float(spk['tremor']) * np.sin(2 * np.pi * 9.0 * t))
    ph = np.cumsum(f0 / SR)
    pulses = np.zeros(n)
    idx = np.where(np.diff(np.floor(ph)) > 0)[0]
    pulses[idx] = 1.0
    src = np.convolve(pulses, np.exp(-np.arange(40) / 8.0) * (1 - np.exp(-np.arange(40) / 1.5)), mode="same")
    if spk.get('whisper'):                # v6.14 (sinov): ovozsiz (shovqin-qo'zg'atilgan) nutq
        src = 0.6 * rng.standard_normal(n)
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


# ---------------- v6.10: alohida SINTETIK test to'plamlari (REAL audio EMAS) ----------------
SUITES = {  # nomi: (haqiqiy yorliq, F0 diapazoni yoki None=sinf standarti, shovqin dB, tavsif)
    "male": ("male", None, -35.0), "female": ("female", None, -35.0), "child": ("child", None, -35.0),
    "male_low": ("male", (82.0, 105.0), -35.0), "male_high": ("male", (150.0, 175.0), -35.0),
    "female_low": ("female", (165.0, 185.0), -35.0), "female_high": ("female", (235.0, 265.0), -35.0),
    "male_noisy": ("male", None, -8.0), "female_noisy": ("female", None, -8.0), "child_noisy": ("child", None, -8.0),
}


def speaker_signal(kind: str, rng, f0_range=None, noise_db: float = -35.0, dur: float = 4.0, n_utt: int = 2):
    """Bitta 'spiker': n_utt ta gap birlashtirilgan int16 massiv + (start,end) oraliqlar + F0."""
    f0 = float(rng.uniform(*f0_range)) if f0_range else None
    sp = make_speaker(kind, rng, f0=f0)
    parts = [utterance(sp, rng, dur, noise_db) for _ in range(n_utt)]
    spans = [(i * dur, (i + 1) * dur) for i in range(n_utt)]
    return np.concatenate(parts), spans, sp


def suite(name: str, n: int = 15, seed: int = 100):
    kind, f0r, nz = SUITES[name]
    import zlib
    rng = np.random.default_rng(seed + zlib.crc32(name.encode()) % 9973)
    return [(kind, *speaker_signal(kind, rng, f0r, nz)) for _ in range(n)]


def similar_pairs(n_pairs: int = 12, seed: int = 300, kind: str = "male", st_gap: float = 1.5, scale_gap: float = 0.03):
    """Bir xil jinsdagi o'xshash ovoz juftliklari: F0 farqi st_gap yarim ton, formant masshtabi farqi scale_gap."""
    rng = np.random.default_rng(seed)
    out = []
    for _ in range(n_pairs):
        a = make_speaker(kind, rng)
        b = dict(a)
        b["f0"] = a["f0"] * 2 ** (st_gap / 12.0)
        b["scale"] = a["scale"] * (1 + scale_gap)
        ua = [utterance(a, rng, 3.0, -35.0) for _ in range(2)]
        ub = [utterance(b, rng, 3.0, -35.0) for _ in range(2)]
        out.append((ua, ub))
    return out
