"""v6.14: emotsiya detektorini HAQIQIY (yorliqsiz) videolarda ishga tushirish + HAQIQIY nutq ustida NAZORATLI o'zgartirishlar.
Yorliq YO'Q => emotsiya ANIQLIGI O'LCHANMAGAN (NOT VERIFIED). Natijalar:
  (A) real_distribution: har videoda detektor qaysi emotsiyalarni (va qancha UNCERTAIN) chiqaradi + vaqt. Bu aniqlik EMAS.
  (B) real_speech_perturbation: HAQIQIY nutq segmenti -> sun'iy o'zgartirish (baland/past ovoz, ohang siljishi, ovozsiz). Bu HAQIQIY EMOTSIYA EMAS —
      detektor shu fizik o'zgarishlarga mos javob berishini (sezgirlik) tekshiradi. Matn yo'q (STT yo'q): so'z soni davomiylikka proporsional (tezlik ta'siri nol).
  python3 scripts/eval_emotion_v614.py a.mp4 ... > reports_data/emotion_eval_v614.json"""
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
import audiodiag, diarize, emotion, cloud_dub as cd  # noqa: E402


def load(path):
    wd = Path(tempfile.mkdtemp())
    media = cd.probe_media(path)
    pcm, _, _ = cd.extract_audio(path, str(wd / "a.mp3"), wd / "p.raw", v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"])
    x = np.asarray(pcm, dtype=np.float64) / 32768.0
    segs = audiodiag.vad_segments(x, 8000, min_len=0.8, max_len=6.0, gap=0.3)
    return pcm, x, segs, media


def texts_for(segs, wps=3.0):
    return [" ".join(["soz"] * max(int(round((e - s) * wps)), 1)) for s, e in segs]


def distribution(path):
    pcm, x, segs, media = load(path)
    if len(segs) < 4:
        return {"file": os.path.basename(path)[9:], "segments": len(segs), "note": "segment kam"}
    # diarizatsiya klasterlari = spikerlar (bazalar har spiker uchun alohida)
    ds = [diarize.seg_from_pcm(pcm, s, e) for s, e in segs]
    cl = diarize.cluster(ds)
    spk = [f"S{l}" for l in cl["labels"]]
    t = time.perf_counter()
    res, bases = emotion.analyze(pcm, [(s, e, "") for s, e in segs], texts_for(segs), spk)
    dt = time.perf_counter() - t
    c = collections.Counter(r.emotion for r in res)
    return {"file": os.path.basename(path)[9:], "dur_s": round(media["dur"], 1), "segments": len(segs), "speakers": len(set(spk)),
            "emotion_counts": dict(c), "uncertain_reasons": dict(collections.Counter(r.reason for r in res if r.emotion == "uncertain")),
            "baselines_usable": sum(1 for b in bases.values() if b.usable()), "seconds": round(dt, 2), "sec_per_segment": round(dt / len(segs), 3),
            "accuracy": "NOT VERIFIED (yorliq yo'q)"}


def perturb(x, kind, sr=8000, seed=0):
    rng = np.random.default_rng(seed)
    if kind == "louder_+12dB":
        return np.clip(x * 10 ** (12 / 20), -1, 1)
    if kind == "quieter_-12dB":
        return x * 10 ** (-12 / 20)
    if kind == "pitch_+4st":                         # tezlik/ohangni birga siljitadi (resample); davomiylik kamayadi (matn so'zlari saqlanadi -> tezlik ko'rsatkichi oshadi)
        k = 2 ** (4 / 12)
        return np.interp(np.arange(0, len(x) - 1, k), np.arange(len(x)), x)
    if kind == "pitch_-4st":
        k = 2 ** (-4 / 12)
        return np.interp(np.arange(0, len(x) - 1, k), np.arange(len(x)), x)
    if kind == "unvoiced_noise":                     # davriylikni yo'q qilish: nutq konturi bo'yicha modulyatsiyalangan shovqin (pichirlash modeli — taxminiy)
        from scipy.signal import butter, lfilter
        env = np.abs(x)
        b, a = butter(2, 30 / (sr / 2)); env = lfilter(b, a, env)
        return np.clip(rng.standard_normal(len(x)) * env * 1.5, -1, 1)
    return x


def perturbation(path, n_pick=12):
    pcm, x, segs, media = load(path)
    segs = [(s, e) for s, e in segs if e - s >= 1.2][:40]
    if len(segs) < 6:
        return {"file": os.path.basename(path)[9:], "note": "segment kam"}
    base_txt = texts_for(segs)
    # bazaviy: asl nutq (hamma segment bitta 'spiker' — bu qo'pol; asosiy maqsad: o'zgartirishning O'ZI ta'siri)
    rows = {}
    pick = list(range(0, len(segs), max(len(segs) // n_pick, 1)))[:n_pick]
    ref_pcm = np.asarray(pcm, dtype=np.float64) / 32768.0
    for kind in ("louder_+12dB", "quieter_-12dB", "pitch_+4st", "pitch_-4st", "unvoiced_noise"):
        cnt = collections.Counter()
        for i in pick:
            s, e = segs[i]
            seg = ref_pcm[int(s * 8000): int(e * 8000)]
            y = perturb(seg, kind)
            # bazani o'zgartirilmagan segmentlardan olamiz (asl nutq), faqat shu bitta segmentni almashtiramiz
            mod = (ref_pcm.copy())
            n = min(len(y), int(e * 8000) - int(s * 8000))
            mod[int(s * 8000): int(s * 8000) + n] = y[:n]
            mod[int(s * 8000) + n: int(e * 8000)] = 0.0
            seg_list = [(a, b, "") for a, b in segs]
            seg_list[i] = (s, s + n / 8000.0, base_txt[i])
            res, _ = emotion.analyze((mod * 32767).astype(np.int16), seg_list, base_txt, ["S"] * len(segs))
            cnt[res[i].emotion] += 1
        rows[kind] = dict(cnt)
    ctrl = collections.Counter()
    res, _ = emotion.analyze(pcm, [(s, e, "") for s, e in segs], base_txt, ["S"] * len(segs))
    for i in pick:
        ctrl[res[i].emotion] += 1
    return {"file": os.path.basename(path)[9:], "segments_used": len(segs), "tested_segments": len(pick), "control_unmodified": dict(ctrl), "perturbed": rows}


if __name__ == "__main__":
    paths = sys.argv[1:]
    out = {"real_distribution": [distribution(p) for p in paths], "real_speech_perturbation": [perturbation(p) for p in paths],
           "note": "Yorliqli emotsional audio YO'Q: aniqlik O'LCHANMAGAN. (B) — haqiqiy nutqning fizik o'zgartirilgan nusxalari, HAQIQIY emotsiya emas."}
    print(json.dumps(out, indent=1, ensure_ascii=False))
