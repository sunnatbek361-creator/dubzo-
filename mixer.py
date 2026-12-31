"""v6.12 — dublyaj treki yig'ish va asl nutqni "darvoza" bilan bostirish (faqat bepul: numpy + ffmpeg).

build_track_v2: har klip O'Z vaqt kodida (eski build_track ustma-ust klipni KETMA-KET surib, sinxronni buzardi). Turli spikerlar overlapi
aralashtiriladi (qo'shiladi); bir spikerning ustma-ust klipi ko'pi bilan MAX_DELAY ga suriladi (kumulyativ siljish YO'Q).
speech_gate: asl audioning NUTQ polosasi (100-4200 Hz) FAQAT dublyaj qilingan segmentlar oynasida (-30 dB) bostiriladi; oynadan tashqarida musiqa/effektlar
to'liq saqlanadi. Bu "keep" usulida inglizcha nutq 0.6 balandlikda qolib ketishi muammosini (v6.11) yopadi.
Chegara (ochiq): nutq polosasidagi musiqa/effektlar ham oyna ichida bostiriladi; diarizatsiya/STT chegarasi noaniq bo'lsa nutq oyna chetida eshitilishi mumkin (pad bilan kamaytirilgan).
"""
from __future__ import annotations

import logging
import math
import os
import subprocess
import wave
from pathlib import Path

import numpy as np

log = logging.getLogger("mixer")
MAX_DELAY = 0.8            # bir spiker klipi ustma-ust tushsa ko'pi bilan shuncha suriladi (soniya)
PAD_PRE, PAD_POST = 0.10, 0.20
FADE = 0.045


def read_wav(path, sr: int | None = None) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as r:
        n, ch, w, fr = r.getnframes(), r.getnchannels(), r.getsampwidth(), r.getframerate()
        raw = r.readframes(n)
    if w != 2:
        raise ValueError("faqat 16-bit WAV")
    a = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if ch > 1:
        a = a.reshape(-1, ch).mean(axis=1)
    if sr and fr != sr:
        raise ValueError(f"chastota mos emas {fr}!={sr}")
    return a, fr


def write_wav(path, x: np.ndarray, sr: int, channels: int = 1):
    """channels=2: bir xil signal ikkala kanalga (maska uchun — mono->stereo 'upmix' maskani -3 dB ga tushirib yubormasligi kerak)."""
    y = np.clip(x, -1.0, 1.0)
    if channels > 1:
        y = np.repeat(y[:, None], channels, axis=1).reshape(-1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((y * 32767.0).astype("<i2").tobytes())


def clip_stats(x: np.ndarray, sr: int) -> dict:
    """Klip sifati: davomiylik, RMS (dBFS), cho'qqi, kesilgan (clipping) ulushi, faol nutq ulushi."""
    if x.size == 0:
        return {"dur": 0.0, "rms_db": -120.0, "peak": 0.0, "clip_pct": 0.0, "active": 0.0}
    rms = float(np.sqrt(np.mean(x ** 2)))
    hop = max(int(0.02 * sr), 1)
    n = len(x) // hop
    act = 0.0
    if n:
        e = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1))
        act = float(np.mean(e > max(1e-3, 0.1 * float(e.max())))) if e.max() > 0 else 0.0
    return {"dur": round(len(x) / sr, 3), "rms_db": round(20 * math.log10(max(rms, 1e-6)), 1), "peak": round(float(np.abs(x).max()), 4),
            "clip_pct": round(100.0 * float(np.mean(np.abs(x) >= 0.999)), 3), "active": round(act, 3)}


def validate_clip(path, min_dur: float = 0.15, min_rms_db: float = -55.0, max_clip_pct: float = 1.0) -> tuple[bool, str, dict]:
    """TTS/klip yaroqlimi: mavjud, bo'sh emas, o'qiladi, davomiylik, jim emas, kesilib ketmagan. Qiymat: (ok, sabab, statistika)."""
    try:
        p = Path(path)
        if not p.exists():
            return False, "missing", {}
        if p.stat().st_size < 200:
            return False, "empty_file", {}
        x, sr = read_wav(p)
    except Exception as e:  # noqa: BLE001
        return False, "unreadable:" + type(e).__name__, {}
    st = clip_stats(x, sr)
    if st["dur"] < min_dur:
        return False, "too_short", st
    if st["rms_db"] < min_rms_db or st["active"] < 0.05:
        return False, "silent", st
    if st["clip_pct"] > max_clip_pct:
        return False, "clipped", st
    if not np.isfinite(x).all():
        return False, "nan", st
    return True, "", st


CROSS_OVERLAP_S = 0.30      # v6.20: turli spikerlar klipi shundan ko'p ustma-ust tushsa (asl videoda ustma-ust gaplashuv bo'lmasa) navbatma-navbat qo'yiladi
SELF_FADE = 0.04            # v6.20: bir ovoz o'ziga ustma-ust tushmasligi uchun oldingi klip oxiri shu silliq so'ndirish bilan kesiladi


def build_track_v2(items: list[dict], total_s: float, out: str, sr: int, max_delay: float = MAX_DELAY) -> list[dict]:
    """items: [{idx, start, path, speaker, src_overlap?}] -> out WAV. Qaytaradi har klip hisobotini (joylashgan vaqt, kechikish, overlap, RMS).
    v6.20: (1) bir spiker klipi hech qachon o'ziga ustma-ust tushmaydi (kechiktiriladi, kerak bo'lsa oldingisining OXIRI silliq kesiladi);
    (2) turli spikerlar klipi asl videoda ustma-ust gaplashuv (src_overlap) bo'lmasa 0.30 s dan ko'p qoplanmaydi — ikki ovoz "bir-birining ustiga yozilmaydi"."""
    n_total = int(round((total_s + 0.1) * sr))
    plc: list[dict] = []                                                 # birinchi o'tish: joylashuv
    report: list[dict] = []
    last_end: dict[str, int] = {}
    for it in sorted(items, key=lambda d: (d["start"], d.get("idx", 0))):
        try:
            x, fsr = read_wav(it["path"])
            if fsr != sr:
                raise ValueError("sr")
        except Exception as e:  # noqa: BLE001
            report.append({"idx": it.get("idx"), "ok": False, "reason": "unreadable:" + type(e).__name__})
            continue
        want = int(round(it["start"] * sr))
        sp = it.get("speaker", "")
        st = want
        if sp in last_end and last_end[sp] > want:                       # bir spiker o'ziga ustma-ust tushmasin (cheklangan surish)
            st = min(last_end[sp], want + int(max_delay * sr))
        if not it.get("src_overlap"):                                    # turli spikerlar: haqiqiy ustma-ust gaplashuv bo'lmasa navbat bilan
            for q in plc:
                if q["sp"] != sp and q["st"] < st + len(x) and st < q["end"] - int(CROSS_OVERLAP_S * sr):
                    st = min(max(st, q["end"] - int(CROSS_OVERLAP_S * sr)), want + int(max_delay * sr))
        plc.append({"it": it, "x": x, "sp": sp, "want": want, "st": st, "end": st + len(x)})
        last_end[sp] = max(last_end.get(sp, 0), st + len(x))
    # ikkinchi o'tish: hali ham o'ziga ustma-ust tushgan bir xil spiker klipi — oldingisining oxirini silliq kesamiz
    by_sp: dict[str, list[dict]] = {}
    for q in plc:
        by_sp.setdefault(q["sp"], []).append(q)
    for lst in by_sp.values():
        lst.sort(key=lambda q: q["st"])
        for a, b in zip(lst, lst[1:]):
            if a["end"] > b["st"]:
                keep = max(b["st"] - a["st"], int(0.12 * sr))
                f = min(int(SELF_FADE * sr), keep)
                a["x"] = a["x"][:keep].copy()
                if f > 1:
                    a["x"][-f:] *= np.linspace(1.0, 0.0, f, dtype=np.float32)
                a["end"] = a["st"] + len(a["x"])
                a["trimmed"] = True
    buf = np.zeros(n_total + sr * 5, dtype=np.float32)
    placed: list[tuple[int, int, str]] = []
    for q in sorted(plc, key=lambda q: (q["st"], q["it"].get("idx", 0))):
        st, end, x, sp = q["st"], q["end"], q["x"], q["sp"]
        if end > len(buf):
            buf = np.concatenate([buf, np.zeros(end - len(buf) + sr, dtype=np.float32)])
        ov = any(a < end and st < b and s2 != sp for a, b, s2 in placed)
        g = 0.85 if ov else 1.0                                          # boshqa spiker bilan overlapda biroz pasaytiriladi (yig'indi sig'ishi uchun)
        buf[st:end] += x * g
        placed.append((st, end, sp))
        report.append({"idx": q["it"].get("idx"), "ok": True, "start": round(st / sr, 3), "want": round(q["want"] / sr, 3), "delay": round((st - q["want"]) / sr, 3),
                       "end": round(end / sr, 3), "overlap": ov, "trimmed": bool(q.get("trimmed")), **clip_stats(x, sr)})
    buf = buf[:max(n_total, int(max((r.get("end", 0) for r in report if r.get("ok")), default=0) * sr) + 1)]
    pk = float(np.abs(buf).max()) if buf.size else 0.0
    if pk > 0.97:                                                         # yumshoq limiter: kesilish (clipping) o'rniga
        buf = np.tanh(buf / pk * 1.2) / math.tanh(1.2) * 0.97
    write_wav(out, buf, sr)
    return report


def merge_windows(wins: list[tuple[float, float]], total_s: float) -> list[tuple[float, float]]:
    ws = sorted((max(0.0, a - PAD_PRE), min(total_s, b + PAD_POST)) for a, b in wins if b > a)
    out: list[list[float]] = []
    for a, b in ws:
        if out and a <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def gate_mask(windows: list[tuple[float, float]], total_s: float, gain: float, sr: int = 16000, fade: float = FADE) -> np.ndarray:
    """1.0 — oynadan tashqarida, `gain` — oyna ichida; chetlari `fade` soniya chiziqli (tiq yo'q)."""
    n = int(math.ceil((total_s + 0.5) * sr))
    m = np.ones(n, dtype=np.float32)
    f = max(int(fade * sr), 1)
    for a, b in windows:
        i, j = int(a * sr), min(int(b * sr), n)
        if j <= i:
            continue
        m[i:j] = np.minimum(m[i:j], gain)
        lo = max(i - f, 0)
        if i > lo:
            m[lo:i] = np.minimum(m[lo:i], np.linspace(1.0, gain, i - lo, dtype=np.float32))
        hi = min(j + f, n)
        if hi > j:
            m[j:hi] = np.minimum(m[j:hi], np.linspace(gain, 1.0, hi - j, dtype=np.float32))
    return m


def align_filter(a_start: float, v_start: float) -> str:
    """Asl audioni VIDEO BOSHIGA (T=0 = birinchi kadr PTS) tekislovchi filtr prefiksi. STT vaqtlari ham shu T-vaqtda
    (cloud_dub.extract_audio bilan bir xil qoida, |delta|<=0.015 s e'tiborsiz)."""
    delta = a_start - v_start
    if delta > 0.015:
        return f"adelay={int(round(delta * 1000))}:all=1,"
    if delta < -0.015:
        return f"atrim=start={-delta:.4f},asetpts=PTS-STARTPTS,"
    return ""


REFINE_PRE, REFINE_POST = 0.50, 0.80     # v6.22: STT oynasi chetidan asl nutq faolligi bo'yicha shuncha gacha kengaytiriladi (soniya)
REFINE_REL_DB = 18.0                     # kadr darajasi oyna ichidagi mediandan shuncha dB dan past tushmaguncha nutq davom etyapti deb hisoblanadi
REFINE_FRAME = 0.05


def _frame_levels(x: np.ndarray, a: float, b: float, sr: int, frame: float = REFINE_FRAME) -> np.ndarray:
    """[a,b] oralig'ida nutq polosasi (150-3800 Hz) kadr RMS dB (FFT, scipy'siz)."""
    n = max(int(frame * sr), 64)
    i0, i1 = max(int(a * sr), 0), min(int(b * sr), len(x))
    out = []
    win = np.hanning(n)
    f = np.fft.rfftfreq(n, 1 / sr)
    band = (f >= 150.0) & (f <= 3800.0)
    for k in range(i0, i1 - n + 1, n):
        sp = np.fft.rfft(x[k:k + n] * win)
        pw = (np.abs(sp[band]) ** 2).sum() / (n ** 2) * 2
        out.append(10 * math.log10(max(pw, 1e-12)))
    return np.array(out, dtype=np.float64)


def refine_windows(x_src: np.ndarray, wins: list[tuple[float, float]], total_s: float, sr: int = 16000,
                   pre: float = REFINE_PRE, post: float = REFINE_POST, rel_db: float = REFINE_REL_DB) -> list[tuple[float, float]]:
    """v6.22: STT vaqt belgilari ko'pincha so'z oxirini/boshini kesib qo'yadi -> asl inglizcha so'z dumi TTS tugagach qayta eshitiladi.
    Har oyna cheti asl audioning nutq polosasi darajasi oyna ichidagi mediandan `rel_db` dan baland bo'lib turguncha (ko'pi bilan pre/post)
    kengaytiriladi; qo'shni oynaga yetmaydi (oradagi masofaning yarmigacha). Aniq sukunat/musiqa-faqat joylarda kengaymaydi."""
    out = []
    ws = sorted(wins)
    for k, (a, b) in enumerate(ws):
        lv = _frame_levels(x_src, a, b, sr)
        if lv.size < 2:
            out.append((a, b))
            continue
        ctx = _frame_levels(x_src, max(a - 1.5, 0.0), min(b + 1.5, total_s), sr)
        floor = float(np.percentile(ctx, 10)) if ctx.size >= 6 else -120.0       # mahalliy fon (musiqa/shovqin) darajasi
        thr = max(float(np.median(lv)) - rel_db, floor + 8.0)
        lim_lo = (ws[k - 1][1] + a) / 2 if k else 0.0
        lim_hi = (b + ws[k + 1][0]) / 2 if k + 1 < len(ws) else total_s
        na, nb = a, b
        step = REFINE_FRAME
        t = a
        while t - step >= max(a - pre, lim_lo):
            q = _frame_levels(x_src, t - step, t, sr, frame=step)
            if q.size == 0 or q[0] < thr:
                break
            t -= step
            na = t
        t = b
        while t + step <= min(b + post, lim_hi):
            q = _frame_levels(x_src, t, t + step, sr, frame=step)
            if q.size == 0 or q[0] < thr:
                break
            t += step
            nb = t
        out.append((na, nb))
    return out


def separation_capability() -> dict:
    """v6.22: asl dialogni musiqa/effektdan ajratish imkoniyati (butunlay o'chirishdan OLDIN tekshiriladi). demucs bo'lsa — 'stem' (vokalsiz fon),
    aks holda 'gate' (oyna ichida nutq polosasini pasaytirish; fon musiqa oyna tashqarisida o'zgarmaydi), stereo markaz-yon (mid/side) cheklangan."""
    import importlib.util
    use = os.getenv("USE_DEMUCS")
    has = use == "1" or (use != "0" and importlib.util.find_spec("demucs") is not None)
    return {"demucs": bool(has), "method": "stem" if has else "gate",
            "note": ("demucs mavjud: vokalsiz fon ishlatiladi" if has else "demucs o'rnatilmagan: nutq polosasi dublyaj oynalarida pasaytiriladi (musiqaning nutq polosasi ham oynada pasayadi)")}


def make_gated_bg(video: str, windows: list[tuple[float, float]], out: str, wd: Path, total_s: float, db: float = -30.0, side: float = 0.35,
                  runner=None, align: str = "", hi_db: float | None = None, refine: bool = True, wideband: bool = False) -> str | None:
    """Asl audio -> 'nutq darvozasi' qo'llangan 48k stereo WAV (musiqa/effekt oyna tashqarisida o'zgarmaydi). Xato -> None (eski usulga qaytiladi).
    v6.17: `align` (align_filter) — asl audio T-vaqtga (video boshiga) tekislanadi, shunda maska (T-vaqt) va audio bir vaqt chizig'ida bo'ladi.
    v6.22: (1) oyna chegaralari asl nutq faolligi bo'yicha kengaytiriladi (`refine_windows`); (2) >4.2 kHz polosa (sibilant/artikulyatsiya) endi
    ALOHIDA, chuqurroq so'ndiriladi (`hi_db`, standart -18 dB; ilgari faqat ~ -9 dB edi -> inglizcha 's/sh/t' izlari eshitilardi)."""
    run = runner or (lambda cmd: subprocess.run(cmd, check=True, capture_output=True, timeout=1800))
    wd = Path(wd)
    try:
        wins = merge_windows(windows, total_s)
        if not wins:
            return None
        if refine:
            try:
                x_src = decode_mono_aligned(video, align, total_s, runner=runner)
                wins = merge_windows_raw(refine_windows(x_src, wins, total_s), total_s)
            except Exception as e:  # noqa: BLE001
                log.warning("gate oynalarini aniqlashtirib bo'lmadi (asl oynalar): %s", type(e).__name__)
        g_mid = 10 ** (db / 20.0)
        g_hi = 10 ** ((hi_db if hi_db is not None else max(db, -18.0)) / 20.0)
        g_hi = min(g_hi, max(side, g_mid))          # hi polosa hech qachon lo polosadan kuchsizroq so'ndirilmaydi
        m1, m2, m3 = wd / "gate_mid.wav", wd / "gate_side.wav", wd / "gate_hi.wav"
        write_wav(m1, gate_mask(wins, total_s, g_mid), 16000, channels=2)
        write_wav(m2, gate_mask(wins, total_s, max(side, g_mid)), 16000, channels=2)
        write_wav(m3, gate_mask(wins, total_s, g_hi), 16000, channels=2)
        fmt = "aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo"
        fc = (f"[0:a]{align}{fmt},acrossover=split=100 4200[lo][mid][hi];"
              f"[1:a]{fmt}[mm];[2:a]{fmt}[sa];[3:a]{fmt}[sb];"
              "[mid][mm]amultiply[midg];[lo][sa]amultiply[log];[hi][sb]amultiply[hig];"
              "[log][midg][hig]amix=inputs=3:duration=first:normalize=0[a]")
        ok = False
        if not wideband:
            try:
                run(["ffmpeg", "-y", "-i", video, "-i", str(m1), "-i", str(m2), "-i", str(m3), "-filter_complex", fc, "-map", "[a]", "-t", f"{total_s + 0.1:.3f}", "-c:a", "pcm_s16le", out])
                ok = Path(out).exists() and Path(out).stat().st_size > 1000
            except Exception as e:  # noqa: BLE001
                log.warning("3 polosali darvoza ishlamadi (acrossover/amultiply yo'q bo'lishi mumkin) -> keng polosali darvoza: %s", type(e).__name__)
        if not ok:        # v6.22 2-daraja: polosalarga bo'lmasdan butun spektr oyna ichida g_mid gacha pasaytiriladi (musiqa ham pasayadi, lekin asl nutq QOLMAYDI)
            write_wav(m1, gate_mask(wins, total_s, g_mid), 16000, channels=2)
            fc2 = f"[0:a]{align}{fmt}[o];[1:a]{fmt}[mm];[o][mm]amultiply[a]"
            run(["ffmpeg", "-y", "-i", video, "-i", str(m1), "-filter_complex", fc2, "-map", "[a]", "-t", f"{total_s + 0.1:.3f}", "-c:a", "pcm_s16le", out])
        return out if Path(out).exists() and Path(out).stat().st_size > 1000 else None
    except Exception as e:  # noqa: BLE001
        log.warning("nutq darvozasi qurilmadi (eski usul): %s", type(e).__name__)
        return None


def merge_windows_raw(wins: list[tuple[float, float]], total_s: float) -> list[tuple[float, float]]:
    """Allaqachon pad qo'llangan oynalarni (kengaytirilgan) faqat birlashtiradi (qayta pad YO'Q)."""
    out: list[list[float]] = []
    for a, b in sorted((max(0.0, a), min(total_s, b)) for a, b in wins if b > a):
        if out and a <= out[-1][1] + 0.05:
            out[-1][1] = max(out[-1][1], b)
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def decode_mono_aligned(video: str, align: str, total_s: float, sr: int = 16000, runner=None) -> np.ndarray:
    """Asl audio (T-vaqtga tekislangan) mono sr Hz — oyna kengaytirish uchun."""
    run = runner or (lambda cmd: subprocess.run(cmd, check=True, capture_output=True, timeout=600))
    af = f"{align}aresample={sr},aformat=channel_layouts=mono"
    r = run(["ffmpeg", "-v", "error", "-i", video, "-vn", "-af", af, "-t", f"{total_s + 0.1:.3f}", "-f", "s16le", "-"])
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0


def decode_mono(path: str, sr: int = 16000, runner=None) -> np.ndarray:
    run = runner or (lambda cmd: subprocess.run(cmd, check=True, capture_output=True, timeout=1800))
    r = run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"])
    return np.frombuffer(r.stdout, dtype="<i2").astype(np.float32) / 32768.0


def band_rms_db(x: np.ndarray, a: float, b: float, sr: int = 16000, lo: float = 100.0, hi: float = 4200.0) -> float:
    """[a,b] oynadagi nutq polosasi (lo-hi Hz) RMS, dBFS (FFT; scipy kerak emas)."""
    seg = x[int(a * sr): int(b * sr)]
    if seg.size < 256:
        return -120.0
    spec = np.fft.rfft(seg * np.hanning(len(seg)))
    f = np.fft.rfftfreq(len(seg), 1 / sr)
    p = (np.abs(spec[(f >= lo) & (f <= hi)]) ** 2).sum() / (len(seg) ** 2) * 2
    return round(10 * math.log10(max(p, 1e-12)), 1)


def verify_output(final_video: str, windows: list[tuple[float, float]], runner=None, min_db: float = -50.0, sync_tol: float = 0.10,
                  src_duration: float | None = None) -> dict:
    """Mikslangan videoni tekshiradi: audio bor, A/V tugash farqi (PAKET PTS bo'yicha, oqim 'duration' emas) <= sync_tol (v6.17: 0.30 -> 0.10),
    video/audio davomiyligi asl video (`src_duration`) bilan mos, har dublyaj oynasida nutq energiyasi bor."""
    out = {"ok": True, "problems": [], "empty_windows": [], "av_diff": None}
    try:
        import finalcheck
        info = finalcheck.stream_info(final_video)
        v, a = info.get("v"), info.get("a")
        if not v:
            out["problems"].append("video oqimi yo'q")
        if not a:
            out["problems"].append("audio treki yo'q")
        if v and a:
            out["av_diff"] = round(abs(a["end"] - v["end"]), 3)
            out["v_dur"], out["a_dur"] = round(v["dur"], 3), round(a["dur"], 3)
            if out["av_diff"] > sync_tol:
                out["problems"].append(f"A/V davomiylik farqi {out['av_diff']} s > {sync_tol} s")
            if src_duration:
                for nm, d in (("video", v["dur"]), ("audio", a["dur"])):
                    if abs(d - src_duration) > sync_tol:
                        out["problems"].append(f"{nm} davomiyligi asl videodan {abs(d - src_duration):.3f} s farq qiladi")
    except Exception as e:  # noqa: BLE001
        out["problems"].append("ffprobe:" + type(e).__name__)
    try:
        x = decode_mono(final_video, runner=runner)
        for a_, b_ in windows:
            if band_rms_db(x, a_, max(b_, a_ + 0.6)) < min_db:
                out["empty_windows"].append((round(a_, 2), round(b_, 2)))
    except Exception as e:  # noqa: BLE001
        out["problems"].append("decode:" + type(e).__name__)
    if out["empty_windows"]:
        out["problems"].append(f"{len(out['empty_windows'])} oynada dublyaj ovozi yo'q")
    out["ok"] = not out["problems"]
    return out


def validate_any(path, runner=None, **kw) -> tuple[bool, str, dict]:
    """Har qanday format (mp3/wav/ogg): ffmpeg bilan 16 kHz mono ga o'girib, validate_clip mantiqi bilan tekshiradi (TTS chiqishi mp3 bo'lishi mumkin)."""
    p = Path(path) if path else None
    if p is None or not p.exists():
        return False, "missing", {}
    if p.stat().st_size < 200:
        return False, "empty_file", {}
    if p.suffix.lower() == ".wav":
        ok, why, st = validate_clip(p, **kw)
        if ok or why not in ("unreadable:ValueError",):
            return ok, why, st
    try:
        x = decode_mono(str(p), 16000, runner)
    except Exception as e:  # noqa: BLE001
        return False, "unreadable:" + type(e).__name__, {}
    st = clip_stats(x, 16000)
    if st["dur"] < kw.get("min_dur", 0.15):
        return False, "too_short", st
    if st["rms_db"] < kw.get("min_rms_db", -55.0) or st["active"] < 0.05:
        return False, "silent", st
    if st["clip_pct"] > kw.get("max_clip_pct", 1.0):
        return False, "clipped", st
    return True, "", st
