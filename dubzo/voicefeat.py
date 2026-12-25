"""v6.10 — ovoz belgilari: F0 statistikasi/o'zgarishi, formant, spektral, ovoz sifati (jitter/shimmer/HNR), prosodiya, overlap shubhasi.
Bitta segment (8 kHz int16/float) -> dict. numpy kerak; yo'q bo'lsa None (chaqiruvchi UNCERTAIN qaytaradi)."""
from __future__ import annotations

import math

try:
    import numpy as np
except Exception:  # noqa: BLE001
    np = None

SR = 8000
FMIN, FMAX = 70.0, 400.0


def _pitch(x, sr=SR):
    """Kadrlar bo'yicha (f0, r, 2-cho'qqi nisbati, energiya). Normallashgan avtokorrelyatsiya (FFT), 30 ms oyna, 10 ms qadam."""
    w, h = int(0.03 * sr), int(0.01 * sr)
    lo, hi = int(sr / FMAX), int(sr / FMIN)
    f0s, rs, sec, en = [], [], [], []
    for s in range(0, len(x) - w - hi, h):
        f = x[s:s + w + hi]
        a = f[:w] - f[:w].mean()
        e0 = float(np.dot(a, a)) + 1e-9
        en.append(math.sqrt(e0 / w))
        n = 1 << (w + hi - 1).bit_length()
        fa = np.fft.rfft(f - f.mean(), n)
        ac = np.fft.irfft(fa * np.conj(fa), n)[lo:hi + 1] / e0
        k = int(np.argmax(ac))
        r = float(ac[k])
        f0s.append(sr / (lo + k) if r > 0.5 else float("nan"))
        rs.append(r)
        # overlap shubhasi: 1-cho'qqidan ancha uzoq (oktavaviy emas) ikkinchi kuchli cho'qqi
        mask = np.ones_like(ac, dtype=bool)
        lag = lo + k
        for m in (0.5, 1.0, 2.0):
            c = int(lag * m) - lo
            mask[max(0, c - 4):c + 5] = False
        sec.append(float(ac[mask].max()) / r if (r > 0.5 and mask.any()) else 0.0)
    return np.array(f0s), np.array(rs), np.array(sec), np.array(en)


def extract(pcm, start: float, end: float, sr: int = SR):
    """pcm — int16 massiv (array('h')/ndarray) 8 kHz. None = hisoblab bo'lmadi."""
    if np is None:
        return None
    a, b = max(0, int(start * sr)), min(int(end * sr), len(pcm))
    if b - a < int(0.4 * sr):
        return None
    x = np.asarray(pcm[a:b], dtype=np.float64)
    if np.max(np.abs(x)) > 1.5:
        x = x / 32768.0
    f0, r, sec, en = _pitch(x, sr)
    if len(f0) < 10:
        return None
    voiced = ~np.isnan(f0)
    nv = int(voiced.sum())
    out = {"dur": (b - a) / sr, "n_frames": len(f0), "n_voiced": nv, "voiced_ratio": nv / len(f0)}
    if nv >= 8:
        v = f0[voiced]
        st = 12 * np.log2(v / 100.0)
        out.update(f0_med=float(np.median(v)), f0_st=float(np.median(st)), f0_iqr_st=float(np.percentile(st, 75) - np.percentile(st, 25)),
                   f0_std_st=float(np.std(st)), f0_range_st=float(np.percentile(st, 95) - np.percentile(st, 5)))
        rv = np.clip(r[voiced], 0.05, 0.995)
        out["hnr_db"] = float(np.median(10 * np.log10(rv / (1 - rv))))
        d = np.abs(np.diff(v)) / v[:-1]
        d = d[d < 0.25]                                   # oktava sakrashlari tashlanadi
        out["jitter"] = float(np.mean(d)) if len(d) >= 5 else None
        ev = en[voiced]
        da = np.abs(np.diff(ev)) / (ev[:-1] + 1e-9)
        out["shimmer"] = float(np.mean(da[da < 1.0])) if len(da) >= 5 else None
    # formant (mavjud LPC usuli)
    try:
        from array import array
        import voice_gender
        p16 = array("h", (np.clip(x, -1, 1) * 32767).astype("<i2").tolist())
        out["df"] = voice_gender.formant_dispersion(p16, 0, len(p16) / sr, sr)
    except Exception:  # noqa: BLE001
        out["df"] = None
    # spektral belgilar (nutqli kadrlar bo'yicha o'rtacha spektr)
    n, hop = int(0.032 * sr), int(0.016 * sr)
    if len(x) > n + hop:
        idx = np.arange(n)[None, :] + hop * np.arange((len(x) - n) // hop)[:, None]
        fr = x[idx] * np.hamming(n)
        e = np.sqrt(np.mean(fr ** 2, axis=1))
        keep = e > np.percentile(e, 60)
        if keep.sum() >= 8:
            sp = np.abs(np.fft.rfft(fr[keep], 512)).mean(axis=0) ** 2
            fq = np.fft.rfftfreq(512, 1 / sr)
            band = (fq >= 100) & (fq <= 3800)
            p = sp[band]; q = fq[band]
            out["centroid"] = float(np.sum(p * q) / np.sum(p))
            cs = np.cumsum(p) / np.sum(p)
            out["rolloff85"] = float(q[int(np.searchsorted(cs, 0.85))])
            ldb = 10 * np.log10(p + 1e-12)
            out["tilt_db_khz"] = float(np.polyfit(q / 1000.0, ldb, 1)[0])
            out["flatness"] = float(np.exp(np.mean(np.log(p + 1e-12))) / np.mean(p))
    # prosodiya: energiya modulyatsiyasi (bo'g'in ritmi proksi), F0 diapazoni yuqorida
    e_s = en - en.mean()
    if len(e_s) > 30 and np.std(e_s) > 0:
        sm = np.convolve(e_s, np.ones(5) / 5, mode="same")
        pk = int(np.sum((sm[1:-1] > sm[:-2]) & (sm[1:-1] > sm[2:]) & (sm[1:-1] > 0.3 * np.std(sm))))
        out["syl_rate"] = pk / (len(en) * 0.01)
    out["overlap_score"] = float(np.mean(sec[voiced] > 0.8)) if nv >= 8 else None
    return out
