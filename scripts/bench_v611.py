"""v6.11: HAQIQIY videolarda audio-tahlil benchmark (STT/tarjima/TTS YO'Q — faqat tahlil bosqichi: VAD -> segment tahlili -> spiker belgilash -> jins verdikti -> profil).
Audio: foydalanuvchining 6 ta HAQIQIY videosi (yorliqsiz). 10 va 50 videoli partiyalar shu 6 faylni AYLANTIRIB tuziladi (kontent takrorlanadi, kesh o'chiq).
Natija faqat VAQT/RESURS — aniqlik EMAS.  python3 scripts/bench_v611.py MODE N file1.mp4 file2.mp4 ...
MODE: seq1 (1 ishchi) | par (videoprofile.workers_for) | conc2 (2 video bir vaqtda, har biri 1 ishchi) | warm (par, so'ng kesh bilan qayta)"""
import json, os, resource, sys, tempfile, time, array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="bench611_")
try:
    import aiohttp  # noqa: F401
except ImportError:
    import types
    _st = types.ModuleType("aiohttp")
    for _n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(_st, _n, type(_n, (Exception,), {}))
    sys.modules["aiohttp"] = _st
import logging; logging.disable(logging.CRITICAL)
import numpy as np
import audiodiag, cloud_dub as cd, videoprofile as vpf
from voice_gender import analyze_speaker, formant_dispersion, assign_speakers, limit_speakers


def extract(path):
    wd = Path(tempfile.mkdtemp()); t = time.perf_counter()
    media = cd.probe_media(path)
    pcm, _, _ = cd.extract_audio(path, str(wd / "a.mp3"), wd / "p.raw", v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"])
    pcm = array.array("h", pcm)
    x = np.asarray(pcm, dtype=np.float64) / 32768.0
    segs = [(s, e, "") for s, e in audiodiag.vad_segments(x, 8000, min_len=0.8, max_len=6.0, gap=0.3)]
    return {"pcm": pcm, "segs": segs, "extract_s": time.perf_counter() - t, "dur": len(pcm) / 8000}


def analyze(item, workers, cache):
    t = time.perf_counter(); pcm, segs = item["pcm"], item["segs"]
    key = vpf.digest(pcm)
    hints, timbres, embeds, info = vpf.analyze_segments(pcm, segs, analyze_speaker, formant_dispersion, workers=workers, use_cache=cache, pcm_key=key)
    t1 = time.perf_counter()
    genders, speakers, spk_hz = assign_speakers(hints, [None] * len(segs), [None] * len(segs))
    genders, speakers, spk_hz = limit_speakers(genders, speakers, spk_hz, [e - s for s, e, _ in segs], 6)
    verdicts, vinfo = vpf.verdicts_for(pcm, segs, speakers, workers=workers, use_cache=cache, pcm_key=key)
    t2 = time.perf_counter()
    vp = vpf.build(pcm, segs, speakers, [""] * len(segs), hints, timbres, embeds, verdicts, [e - s for s, e, _ in segs], video_key=key)
    t3 = time.perf_counter()
    return {"segments": round(t1 - t, 3), "speakers+verdicts": round(t2 - t1, 3), "profile": round(t3 - t2, 3), "total": round(t3 - t, 3), "n_segs": len(segs),
            "n_speakers": len(vp.speakers), "cache": info["cache"] + "/" + vinfo["cache"]}


def main():
    mode, n, files = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
    uniq = [extract(f) for f in files]
    items = [uniq[i % len(uniq)] for i in range(n)]
    cpu0 = time.process_time(); w0 = time.perf_counter()
    workers = 1 if mode in ("seq1", "conc2") else None
    cache = False
    res = []
    if mode == "conc2":
        with ThreadPoolExecutor(2) as ex:
            res = list(ex.map(lambda it: analyze(it, 1, False), items))
    else:
        res = [analyze(it, workers or 4, False) for it in items]
    wall = time.perf_counter() - w0; cpu = time.process_time() - cpu0
    out = {"mode": mode, "videos": n, "unique_real_files": len(uniq), "audio_minutes": round(sum(i["dur"] for i in items) / 60, 1),
           "wall_s": round(wall, 2), "cpu_s": round(cpu, 2), "s_per_video": round(wall / n, 3), "videos_per_min": round(60 * n / wall, 1),
           "peak_rss_mb": round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1), "cores": os.cpu_count(),
           "stage_mean_s": {k: round(float(np.mean([r[k] for r in res])), 3) for k in ("segments", "speakers+verdicts", "profile", "total")},
           "workers_used_last": vpf.STATS["last_workers"]}
    if mode == "warm":
        for it in items:
            analyze(it, 4, True)                           # keshni to'ldirish (1-o'tish)
        w1 = time.perf_counter(); r2 = [analyze(it, 4, True) for it in items]; warm = time.perf_counter() - w1
        out["warm_wall_s"] = round(warm, 2); out["warm_s_per_video"] = round(warm / n, 3); out["warm_cache_all_hit"] = all(r["cache"] == "hit/hit" for r in r2)
    out["extract_s_unique"] = [round(u["extract_s"], 2) for u in uniq]; out["durations_s"] = [round(u["dur"], 1) for u in uniq]
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
