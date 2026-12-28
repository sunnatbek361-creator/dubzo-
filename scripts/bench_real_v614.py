"""v6.14: HAQIQIY videolarda miks bosqichi o'lchovi: VAD oynalari (STT yo'q) -> mixer.make_gated_bg -> asl nutq polosasi oynada qanchaga pasaydi,
oyna tashqarisida (musiqa/effekt/jimlik) qanchaga o'zgardi; vaqt va xotira. Dublyaj ovozi sintetik ton (300 Hz) — HAQIQIY TTS EMAS.
Nutq/tarjima/TTS aniqligi bu skriptda O'LCHANMAYDI.   python3 scripts/bench_real_v614.py a.mp4 ... > reports_data/real_bench_v614.json"""
import json, os, resource, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
try:
    import aiohttp  # noqa: F401
except ImportError:
    import types
    _st = types.ModuleType("aiohttp")
    for _n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(_st, _n, type(_n, (Exception,), {}))
    sys.modules["aiohttp"] = _st
import numpy as np  # noqa: E402
import audiodiag, mixer, cloud_dub as cd  # noqa: E402

SR = 16000


def rss_mb():
    return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 0)


def one(path):
    wd = Path(tempfile.mkdtemp())
    media = cd.probe_media(path)
    t0 = time.perf_counter()
    pcm, _, _ = cd.extract_audio(path, str(wd / "a.mp3"), wd / "p.raw", v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"])
    t_ext = time.perf_counter() - t0
    x8 = np.asarray(pcm, dtype=np.float64) / 32768.0
    segs = audiodiag.vad_segments(x8, 8000, min_len=0.8, max_len=8.0, gap=0.3)
    total = media["dur"]
    if len(segs) < 2:
        return {"file": os.path.basename(path)[9:], "note": "VAD segment kam"}
    t0 = time.perf_counter()
    g = mixer.make_gated_bg(path, segs, str(wd / "gated.wav"), wd, total, db=-30.0)
    t_gate = time.perf_counter() - t0
    if not g:
        return {"file": os.path.basename(path)[9:], "error": "make_gated_bg None"}
    o = mixer.decode_mono(path, SR)
    y = mixer.decode_mono(g, SR)
    wins = mixer.merge_windows(segs, total)
    inside, outside = [], []
    for a, b in wins:
        a2, b2 = a + 0.2, b - 0.2
        if b2 - a2 >= 0.5:
            inside.append(mixer.band_rms_db(o, a2, b2, SR) - mixer.band_rms_db(y, a2, b2, SR))
    pos = 0.0
    for a, b in wins + [(total, total)]:
        if a - pos >= 0.8:
            for lo, hi in ((20, 100), (4200, 7500)):
                outside.append(abs(mixer.band_rms_db(o, pos + 0.15, a - 0.15, SR, lo, hi) - mixer.band_rms_db(y, pos + 0.15, a - 0.15, SR, lo, hi)))
        pos = b
    # to'liq miks: sintetik dublyaj izi + mux -> A/V davomiylik
    track = wd / "dub.wav"
    items = []
    tone = wd / "tone.wav"
    t = np.arange(int(1.0 * SR)) / SR
    mixer.write_wav(tone, (0.3 * np.sin(2 * np.pi * 300 * t)).astype(np.float32), SR)
    for i, (s, e) in enumerate(segs):
        items.append({"idx": i, "start": s, "path": str(tone), "speaker": f"S{i % 3}"})
    t0 = time.perf_counter()
    mixer.build_track_v2(items, total, str(track), SR)
    t_track = time.perf_counter() - t0
    out = wd / "out.mp4"
    t0 = time.perf_counter()
    cd.mux(path, str(track), str(out), "bg", orig_audio=media["has_a"], v_start=media["v_start"], has_stereo_side=media["channels"] >= 2, wd=wd,
           gate_windows=segs, total_s=total)
    t_mux = time.perf_counter() - t0
    ver = mixer.verify_output(str(out), segs)
    return {"file": os.path.basename(path)[9:], "dur_s": round(total, 1), "channels": media["channels"], "vad_windows": len(wins),
            "speech_band_reduction_db": {"median": round(float(np.median(inside)), 1) if inside else None, "min": round(float(min(inside)), 1) if inside else None,
                                         "n": len(inside)},
            "outside_window_music_band_change_db": {"median_abs": round(float(np.median(outside)), 2) if outside else None, "max_abs": round(float(max(outside)), 2) if outside else None, "n": len(outside)},
            "timing_s": {"extract": round(t_ext, 2), "gate": round(t_gate, 2), "track": round(t_track, 2), "mux": round(t_mux, 2)},
            "verify_output": {"ok": ver["ok"], "av_diff": ver["av_diff"], "problems": ver["problems"], "empty_windows": len(ver.get("empty_windows", []))},
            "peak_rss_mb": rss_mb(), "dub": "sintetik 300 Hz ton (HAQIQIY TTS EMAS)"}


if __name__ == "__main__":
    res = []
    for p in sys.argv[1:]:
        try:
            res.append(one(p))
        except Exception as e:  # noqa: BLE001
            res.append({"file": os.path.basename(p)[9:], "error": type(e).__name__ + ": " + str(e)[:150]})
    print(json.dumps(res, indent=1, ensure_ascii=False))
