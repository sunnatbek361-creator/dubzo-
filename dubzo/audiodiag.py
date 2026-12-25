"""Audio diagnostika (v6.9): TTS/dublyaj audiosidagi titrash, uzilish, "tiq", kesilish, kechikish va balandlik farqini O'LCHASH uchun.
Faqat numpy/ffmpeg (bepul). Bu o'lchov asboblari — filtr EMAS: muammo sababini aniqlash va tuzatishni tekshirish uchun.
Barcha metrikalar NISBIY: qayta ishlangan audio asl/mos yozuv bilan solishtiriladi (nutqning o'zida tabiiy modulyatsiya bor)."""
from __future__ import annotations

import subprocess

import numpy as np


def load(path: str, sr: int = 24000, start: float = 0.0, dur: float | None = None) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}"] + (["-t", f"{dur:.3f}"] if dur else []) + \
          ["-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True, timeout=120)
    return np.frombuffer(p.stdout, dtype=np.float32).astype(np.float64)


def rms_db(x: np.ndarray) -> float:
    return float(20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-9)) if len(x) else -120.0


def vad_segments(x: np.ndarray, sr: int, min_len: float = 1.2, max_len: float = 5.0, gap: float = 0.3) -> list[tuple[float, float]]:
    """Oddiy energiya VAD (yorliqsiz haqiqiy audiodan namunalar kesish uchun; STT emas)."""
    hop = int(0.02 * sr)
    n = len(x) // hop
    if n < 10:
        return []
    e = np.array([np.sqrt(np.mean(x[i * hop:(i + 1) * hop] ** 2)) for i in range(n)])
    thr = max(np.percentile(e, 60) * 0.6, 0.01)
    on = e > thr
    segs, i = [], 0
    while i < n:
        if on[i]:
            j = i
            last = i
            while j < n and (on[j] or (j - last) * 0.02 < gap):
                if on[j]:
                    last = j
                j += 1
            s, t = i * 0.02, (last + 1) * 0.02
            if t - s >= min_len:
                segs.append((s, min(t, s + max_len)))
            i = j
        else:
            i += 1
    return segs


def f0_track(x: np.ndarray, sr: int, fmin: float = 70.0, fmax: float = 400.0) -> np.ndarray:
    """Kadrlar bo'yicha F0 (Hz), jarangsiz kadr = nan. Normallashgan avtokorrelyatsiya (FFT), 30 ms oyna, 10 ms qadam."""
    w, h = int(0.03 * sr), int(0.01 * sr)
    lo, hi = int(sr / fmax), int(sr / fmin)
    out = []
    for s in range(0, len(x) - w - hi, h):
        f = x[s:s + w + hi]
        a = f[:w]
        if np.sqrt(np.mean(a ** 2)) < 0.01:
            out.append(np.nan)
            continue
        a = a - a.mean()
        n = 1 << (w + hi - 1).bit_length()
        fa = np.fft.rfft(f - f.mean(), n)
        ac = np.fft.irfft(fa * np.conj(fa), n)[lo:hi + 1]
        e0 = float(np.dot(a, a)) + 1e-9
        k = int(np.argmax(ac))
        out.append(sr / (lo + k) if ac[k] / e0 > 0.5 else np.nan)
    return np.array(out)


def jitter(f0: np.ndarray) -> float:
    """O'rtacha |ΔF0|/F0 qo'shni jarangli kadrlar orasida (oktava sakrashlari tashlanadi) — ovoz "titrashi" ko'rsatkichi."""
    v = f0[:-1], f0[1:]
    m = ~np.isnan(v[0]) & ~np.isnan(v[1])
    if m.sum() < 8:
        return float("nan")
    r = np.abs(v[1][m] - v[0][m]) / v[0][m]
    r = r[r < 0.2]
    return float(np.mean(r)) if len(r) else float("nan")


def median_f0(f0: np.ndarray) -> float:
    v = f0[~np.isnan(f0)]
    return float(np.median(v)) if len(v) else float("nan")


def flutter_index(x: np.ndarray, sr: int, band=(10.0, 30.0)) -> float:
    """Amplituda konvertining 10–30 Hz polosadagi nisbiy quvvati (tremolo/"g'ijirlash"). Konvert 1 kHz ga tushiriladi."""
    hop = sr // 1000
    n = len(x) // hop
    if n < 200:
        return float("nan")
    env = np.sqrt(np.mean(x[:n * hop].reshape(n, hop) ** 2, axis=1))
    loud = env > np.percentile(env, 50) * 0.5
    if loud.sum() < 150:
        return float("nan")
    env = np.log(env + 1e-4)
    env = env - np.convolve(env, np.ones(100) / 100, mode="same")        # sekin (bo'g'in) o'zgarishni olib tashlaymiz
    sp = np.abs(np.fft.rfft(env * np.hanning(n))) ** 2
    fr = np.fft.rfftfreq(n, 1e-3)
    tot = sp[(fr >= 1) & (fr <= 100)].sum() + 1e-12
    return float(sp[(fr >= band[0]) & (fr <= band[1])].sum() / tot)


def click_count(x: np.ndarray, sr: int, k: float = 12.0) -> int:
    """Keskin uzilish ("tiq"): qo'shni namunalar farqi mahalliy me'yordan k marta katta. 3 ms ichidagilar bitta deb sanaladi."""
    d = np.abs(np.diff(x))
    win = max(int(0.01 * sr), 8)
    pad = np.pad(d, (win, win), mode="edge")
    base = np.convolve(pad, np.ones(2 * win + 1) / (2 * win + 1), mode="same")[win:-win] + 1e-4
    idx = np.where((d > k * base) & (d > 0.08))[0]
    if len(idx) == 0:
        return 0
    return int(1 + np.sum(np.diff(idx) > int(0.003 * sr)))


def tail_db(x: np.ndarray, sr: int, ms: float = 10.0) -> float:
    """Oxirgi `ms` energiyasi klip o'rtacha energiyasiga nisbatan (dB). 0 ga yaqin = nutq o'rtasida kesilgan (so'nmagan)."""
    n = int(sr * ms / 1000)
    return rms_db(x[-n:]) - rms_db(x) if len(x) > 2 * n else float("nan")


def head_db(x: np.ndarray, sr: int, ms: float = 10.0) -> float:
    n = int(sr * ms / 1000)
    return rms_db(x[:n]) - rms_db(x) if len(x) > 2 * n else float("nan")


def lag_ms(ref: np.ndarray, test: np.ndarray, sr: int, max_ms: float = 300.0) -> float:
    """Konvert o'zaro korrelyatsiyasi bo'yicha test ref'dan necha ms KECH boshlanadi (musbat = kechikish)."""
    hop = sr // 1000

    def env(v):
        n = len(v) // hop
        return np.sqrt(np.mean(v[:n * hop].reshape(n, hop) ** 2, axis=1))
    a, b = env(ref), env(test)
    m = min(len(a), len(b))
    a, b = a[:m] - a[:m].mean(), b[:m] - b[:m].mean()
    n = 1 << (2 * m - 1).bit_length()
    c = np.fft.irfft(np.fft.rfft(b, n) * np.conj(np.fft.rfft(a, n)), n)
    mx = int(max_ms)
    pos, neg = c[:mx + 1], c[-mx:][::-1]
    k = int(np.argmax(np.concatenate([neg[::-1], pos])))
    return float(k - mx)


def loudness_spread_db(clips: list[np.ndarray]) -> float:
    """Klip-klip RMS (dB) standart og'ishi: bir personaj/qatorlar orasida baland-past sakrashlar."""
    v = [rms_db(c) for c in clips if len(c) > 400]
    return float(np.std(v)) if len(v) > 1 else 0.0
