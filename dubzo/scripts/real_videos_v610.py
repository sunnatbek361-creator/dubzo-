"""v6.10: HAQIQIY (yorliqsiz) videolarda sifat darvozasi, diarizatsiya klasterlari va jins hukmi: faqat qamrov/abstention/vaqt.
Yorliq YO'Q => aniqlik (accuracy) O'LCHANMAGAN (NOT VERIFIED). STT o'rniga energiya-VAD segmentlari ishlatiladi.
  python3 scripts/real_videos_v610.py a.mp4 b.mp4 ... > reports_data/real_videos_v610.json"""
import json, os, sys, tempfile, time, collections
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
import audiodiag, diarize, gendercls, cloud_dub as cd  # noqa: E402


def run(path):
    wd = Path(tempfile.mkdtemp())
    media = cd.probe_media(path)
    pcm, _, _ = cd.extract_audio(path, str(wd / "a.mp3"), wd / "p.raw", v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"])
    x = np.asarray(pcm, dtype=np.float64) / 32768.0
    segs = audiodiag.vad_segments(x, 8000, min_len=0.8, max_len=6.0, gap=0.3)
    t = time.perf_counter()
    ds = [diarize.seg_from_pcm(pcm, s, e) for s, e in segs]
    t_seg = time.perf_counter() - t
    rej = collections.Counter()
    for d in ds:
        if not d.ok:
            for r in (d.reason or "unknown").split(","):
                rej[r] += 1
    t = time.perf_counter(); cl = diarize.cluster(ds); t_cl = time.perf_counter() - t
    by = collections.defaultdict(list)
    for (s, e), lab in zip(segs, cl["labels"]):
        by[lab].append((s, e))
    verdicts = {}
    t = time.perf_counter()
    for lab, spans in by.items():
        if lab == diarize.UNCERTAIN:
            continue
        v = gendercls.classify_pcm(pcm, spans)
        verdicts[str(lab)] = {"label": v.label, "mode": v.mode, "calibrated": v.calibrated, "speech_s": round(v.speech_s, 1),
                              "reasons": list(v.reasons)[:4]}
    t_g = time.perf_counter() - t
    allv = gendercls.classify_pcm(pcm, segs)
    n = len(segs)
    return {"file": os.path.basename(path)[9:] or os.path.basename(path), "dur_s": round(media["dur"], 1), "segments": n,
            "segments_rejected_by_quality": sum(1 for d in ds if not d.ok), "reject_reasons": dict(rej),
            "clusters": cl["n"], "labels_uncertain": sum(1 for l in cl["labels"] if l == diarize.UNCERTAIN), "cluster_status": cl["cluster_status"],
            "separation_reliable": cl["separation_reliable"], "backend": cl["backend"],
            "cluster_verdicts": verdicts, "whole_video_verdict": allv.label,
            "timing_s": {"segment_features": round(t_seg, 2), "cluster": round(t_cl, 3), "gender": round(t_g, 2)},
            "accuracy": "NOT VERIFIED (yorliq yo'q)"}


if __name__ == "__main__":
    print(json.dumps([run(p) for p in sys.argv[1:]], indent=1, ensure_ascii=False))
