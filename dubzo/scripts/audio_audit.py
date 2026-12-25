"""TTS/dublyaj audio auditi (v6.9). HAQIQIY nutq (foydalanuvchi videolari) namunalarini dublyaj yo'lining HAQIQIY funksiyalaridan
(cloud_dub._fit_clip_impl, build_track, mux filtri) o'tkazib, artefaktlarni o'lchaydi.
DIQQAT: manba — inson nutqi (TTS emas): bu TTS-provayder chiqishidagi artefaktlarni emas, bizning KEYINGI ishlov (trim, stretch, stitch, limiter)
sabab bo'ladigan artefaktlarni isbotlaydi. Provayderning o'z chiqishi (Edge/ElevenLabs/...) tarmoqsiz o'lchanmagan.
Ishga tushirish: python scripts/audio_audit.py [--json out.json] [--clips N]"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("BOT_TOKEN", "1:x")
try:
    import aiohttp  # noqa: F401
except ImportError:
    st = types.ModuleType("aiohttp")
    for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(st, n, type(n, (Exception,), {}))
    sys.modules["aiohttp"] = st
import audiodiag as ad  # noqa: E402
import cloud_dub as cd  # noqa: E402

SR = cd.SR
UP = os.environ.get("AUDIT_MEDIA", "/mnt/user-data/uploads")


def sh(cmd):
    subprocess.run(cmd, check=True, capture_output=True, timeout=120)


def pick_clips(n_per_video=2, limit=10):
    out = []
    for f in sorted(Path(UP).glob("*.mp4")):
        x = ad.load(str(f), SR)
        segs = [s for s in ad.vad_segments(x, SR, 1.8, 4.0) if True][:40]
        step = max(1, len(segs) // n_per_video)
        for s, e in segs[::step][:n_per_video]:
            out.append((f.name[:12], x[int(s * SR):int(e * SR)]))
    return out[:limit]


def write_mp3(x, path):
    wav = path + ".wav"
    import wave
    with wave.open(wav, "wb") as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())
    sh(["ffmpeg", "-y", "-v", "error", "-i", wav, "-c:a", "libmp3lame", "-b:a", "64k", path])


def stretch_experiment(clips, wd):
    res = []
    has_rb = cd._has_rubberband()
    for ratio in (1.0, 1.1, 1.2, 1.3, 1.5):
        for engine in ("rubberband", "atempo"):
            if engine == "rubberband" and not has_rb:
                continue
            cd._RB = (engine == "rubberband")
            rows = []
            for k, (name, x) in enumerate(clips):
                mp3 = Path(wd) / f"c{k}.mp3"
                write_mp3(x, str(mp3))
                ref = ad.load(str(mp3), SR)
                dur = len(ref) / SR
                out = cd._fit_clip_impl(mp3, dur, dur / ratio, Path(wd), 1000 + k)
                y = ad.load(str(out), SR)
                fr, fy = ad.f0_track(ref, SR), ad.f0_track(y, SR)
                rows.append({"flutter_ratio": ad.flutter_index(y, SR) / max(ad.flutter_index(ref, SR), 1e-6),
                             "jitter_ratio": ad.jitter(fy) / max(ad.jitter(fr), 1e-6),
                             "clicks": ad.click_count(y, SR) - ad.click_count(ref, SR),
                             "f0_shift_pct": 100 * (ad.median_f0(fy) / ad.median_f0(fr) - 1),
                             "lag_ms": ad.lag_ms(ref, y, SR) if ratio == 1.0 else float("nan"),
                             "out_over_in": len(y) / len(ref), "tail_db": ad.tail_db(y, SR)})
            agg = {m: float(np.nanmedian([r[m] for r in rows])) for m in rows[0]}
            agg["flutter_ratio_max"] = float(np.nanmax([r["flutter_ratio"] for r in rows]))
            agg["jitter_ratio_max"] = float(np.nanmax([r["jitter_ratio"] for r in rows]))
            res.append({"ratio": ratio, "engine": engine, "n": len(rows), **agg})
    return res


def trim_experiment(wd):
    """Yumshoq boshlanish/so'nish (TTS'da odatiy): silenceremove -45 dB qancha haqiqiy nutqni kesadi."""
    out = []
    t = np.arange(int(1.2 * SR)) / SR
    carrier = 0.5 * np.sin(2 * np.pi * 140 * t) * (1 + 0.3 * np.sin(2 * np.pi * 4 * t))
    for name, onset_ms, decay_ms in (("keskin", 5, 5), ("yumshoq 60 ms", 60, 60), ("yumshoq 150 ms", 150, 150)):
        env = np.ones_like(t)
        a, d = int(onset_ms / 1000 * SR), int(decay_ms / 1000 * SR)
        env[:a] = np.linspace(0, 1, a) ** 2          # kvadratik: 0 dan boshlanadi
        env[-d:] = np.linspace(1, 0, d) ** 2
        x = np.concatenate([np.zeros(int(0.3 * SR)), carrier * env, np.zeros(int(0.3 * SR))])
        mp3 = Path(wd) / "trim.mp3"
        write_mp3(x, str(mp3))
        ref = ad.load(str(mp3), SR)
        y = ad.load(str(cd._fit_clip_impl(mp3, len(ref) / SR, 99.0, Path(wd), 2000)), SR)
        sp_in = np.where(np.abs(ref) > 10 ** (-60 / 20))[0]            # -60 dB dan baland = haqiqiy nutq
        sp_out = np.where(np.abs(y) > 10 ** (-60 / 20))[0]
        lost = (len(sp_in) and (sp_in[-1] - sp_in[0]) / SR - (sp_out[-1] - sp_out[0]) / SR) * 1000
        out.append({"shakl": name, "yo'qotilgan_ms": round(float(lost), 1)})
    return out


def truncation_experiment(clips, wd):
    """Kerakli tezlatish ortgan sari klip nima bo'ladi — _fit_clip_impl ning HAQIQIY qarori (FIT_LOG)."""
    res = []
    name, x = clips[0]
    mp3 = Path(wd) / "tr.mp3"
    write_mp3(x, str(mp3))
    dur = len(ad.load(str(mp3), SR)) / SR
    for need in (1.0, 1.2, 1.3, 1.5, 1.8, 2.2, 3.0):
        slot = dur / need
        cd.FIT_LOG.clear()
        out = cd._fit_clip_impl(mp3, dur, slot, Path(wd), 3000)
        y = ad.load(str(out), SR)
        r = cd.FIT_LOG[-1] if cd.FIT_LOG else {"factor": 1.0, "cut_pct": 0.0, "over_s": 0.0}
        res.append({"kerakli_tezlik": need, "qo'llangan_omil": r["factor"], "slotdan_oshish_s": r["over_s"], "chiqish_s": round(len(y) / SR, 2),
                    "kesilgan_nutq_%": r["cut_pct"]})
    return res


def normalization_experiment(clips, wd):
    """Klip-klip balandlik tarqoqligi (haqiqiy nutq namunalari): me'yorlashdan oldin/keyin (dB std)."""
    import shutil
    raw, norm = [], []
    for k, (name, x) in enumerate(clips):
        gain = 10 ** (((k * 7) % 13 - 6) / 20)          # mavjud klip-klip farqni taqlid: ±6 dB
        y = np.clip(x * gain, -1, 1)
        p = Path(wd) / f"n{k}.wav"
        import wave
        with wave.open(str(p), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
            w.writeframes((y * 32767).astype("<i2").tobytes())
        raw.append(ad.load(str(p), SR))
        cd._normalize_clip(p)
        norm.append(ad.load(str(p), SR))
    act = lambda c: ad.rms_db(c[np.abs(c) > 10 ** (-45 / 20)])        # noqa: E731
    return {"n": len(clips), "spread_before_dB": round(float(np.std([act(c) for c in raw])), 2),
            "spread_after_dB": round(float(np.std([act(c) for c in norm])), 2),
            "peak_after_max": round(float(max(np.max(np.abs(c)) for c in norm)), 3)}


NEW = True


def drift_experiment():
    """build_track: kursor siljishi. Haqiqiy VAD vaqtlari (foydalanuvchi videolari), TTS davomiyligi = asl × k (taxminiy parametr)."""
    out = []
    for k in (1.0, 1.15, 1.3, 1.5):
        worst, late03, late1, n = 0.0, 0, 0, 0
        for f in sorted(Path(UP).glob("*.mp4")):
            x = ad.load(str(f), 16000)
            segs = ad.vad_segments(x, 16000, 0.6, 6.0)
            cursor = 0.0
            for i, (s, e) in enumerate(segs):
                nxt = segs[i + 1][0] if i + 1 < len(segs) else e + 5
                hard = max(nxt - s - 0.05, 0.25)
                dur = (e - s) * k
                fac = 1.0
                if dur > hard:
                    fac = min(dur / hard, cd.FIT_SPEEDUP)
                    if dur / fac > hard + cd.FIT_OVERRUN:
                        fac = min(dur / (hard + cd.FIT_OVERRUN), cd.FIT_SPEEDUP_MAX)
                lim = hard + cd.FIT_OVERRUN if dur > hard else hard
                if NEW and dur / fac > lim:
                    lim = min(dur / fac + 0.05, hard + cd.FIT_OVERRUN_HARD)
                clip = min(dur / fac, lim)
                start = max(s, cursor)                # build_track qoidasi
                drift = start - s
                worst = max(worst, drift)
                late03 += drift > 0.3
                late1 += drift > 1.0
                n += 1
                cursor = start + clip
        out.append({"k_tts_davomiylik": k, "segmentlar": n, "maks_kechikish_s": round(worst, 2),
                    ">0.3s": late03, ">1s": late1})
    return out


def limiter_experiment(clips, wd):
    """Mux filtri: eski `alimiter=limit=0.95` (level=1 standart) va yangi `level=0`. Float chiqish: haqiqiy cho'qqi o'lchanadi."""
    out = []
    name, x = clips[0]
    for peak in (0.5, 0.8, 0.9, 0.98):
        y = x / (np.max(np.abs(x)) + 1e-9) * peak
        raw = y.astype("<f4").tobytes()
        row = {"kirish_peak": peak, "peak_x1.25": round(peak * 1.25, 2)}
        for tag, flt in (("eski", "volume=1.25,alimiter=limit=0.95"), ("yangi", "volume=1.25,alimiter=limit=0.95:level=0")):
            p = subprocess.run(["ffmpeg", "-v", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af", flt, "-f", "f32le", "-"],
                               input=raw, capture_output=True, timeout=60)
            b = np.frombuffer(p.stdout, dtype="<f4").astype(np.float64)
            row[f"{tag}_chiqish_peak"] = round(float(np.max(np.abs(b))), 3)
            row[f"{tag}_>0.95_%"] = round(float(np.mean(np.abs(b) > 0.951) * 100), 3)
            row[f"{tag}_flutter"] = round(ad.flutter_index(b, SR) / max(ad.flutter_index(y, SR), 1e-6), 2)
        out.append(row)
    return out


def main(out_json=None, n=10):
    wd = tempfile.mkdtemp(prefix="audit_")
    clips = pick_clips(2, n)
    res = {"n_clips": len(clips), "rubberband_bor": cd._has_rubberband(),
           "stretch": stretch_experiment(clips, wd), "trim": trim_experiment(wd), "truncation": truncation_experiment(clips, wd),
           "normalization": normalization_experiment(clips, wd), "drift": drift_experiment(), "limiter": limiter_experiment(clips, wd)}
    print(json.dumps(res, indent=1, default=float))
    if out_json:
        json.dump(res, open(out_json, "w"), indent=1, default=float)


if __name__ == "__main__":
    main(sys.argv[sys.argv.index("--json") + 1] if "--json" in sys.argv else None,
         int(sys.argv[sys.argv.index("--clips") + 1]) if "--clips" in sys.argv else 10)
