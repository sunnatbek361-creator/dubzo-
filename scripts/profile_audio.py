"""Audio bosqichlarini HAQIQIY videolarda profil qilish (yorliqsiz). STT o'rniga energiya-VAD segmentlari ishlatiladi (STT tarmoq kerak).
  python3 scripts/profile_audio.py video1.mp4 [video2.mp4 ...]   -> JSON
Natijalar shu mashina/CPU uchun; boshqa muhitda farq qiladi."""
import json, os, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
try:
    import aiohttp  # noqa: F401
except ImportError:                      # faqat profil uchun: tarmoq chaqirilmaydi
    import types
    _st = types.ModuleType("aiohttp")
    for _n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(_st, _n, type(_n, (Exception,), {}))
    sys.modules["aiohttp"] = _st
import numpy as np  # noqa: E402
import audiodiag, speaker_embed, voice_gender  # noqa: E402
import cloud_dub as cd  # noqa: E402


def prof(path):
    wd = Path(tempfile.mkdtemp())
    t = time.perf_counter(); media = cd.probe_media(path); t_probe = time.perf_counter() - t
    t = time.perf_counter()
    pcm, _, _ = cd.extract_audio(path, str(wd / "a.mp3"), wd / "p.raw", v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"])
    t_ext = time.perf_counter() - t
    x = np.asarray(pcm, dtype=np.float64) / 32768.0
    segs = audiodiag.vad_segments(x, 8000, min_len=0.8, max_len=6.0, gap=0.3)
    T = {"f0": 0.0, "formant": 0.0, "embed": 0.0}
    got = {"f0": 0, "formant": 0, "embed": 0}
    sec = 0.0
    for s, e in segs:
        sec += e - s
        t = time.perf_counter(); g = voice_gender.analyze_speaker(pcm, s, e); T["f0"] += time.perf_counter() - t; got["f0"] += bool(g[1] and g[2])
        t = time.perf_counter(); d = voice_gender.formant_dispersion(pcm, s, e); T["formant"] += time.perf_counter() - t; got["formant"] += d is not None
        t = time.perf_counter(); m = speaker_embed.embed(pcm, s, e); T["embed"] += time.perf_counter() - t; got["embed"] += m is not None
    n = max(1, len(segs))
    return {"file": os.path.basename(path), "dur_s": round(media["dur"], 1), "probe_s": round(t_probe, 3), "extract_audio_s": round(t_ext, 2),
            "segments": len(segs), "speech_s": round(sec, 1),
            "analysis_s": {k: round(v, 3) for k, v in T.items()}, "analysis_total_s": round(sum(T.values()), 3),
            "analysis_per_segment_ms": {k: round(1000 * v / n, 1) for k, v in T.items()},
            "yield": {k: round(v / n, 2) for k, v in got.items()}}


if __name__ == "__main__":
    out = [prof(p) for p in sys.argv[1:]]
    print(json.dumps(out, indent=1))
