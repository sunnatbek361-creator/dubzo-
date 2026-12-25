"""Jins tasnifi + diarizatsiya aniqligini o'lchash.
  python3 scripts/eval_gender.py --synthetic [--seed N]      # SINTETIK (synthvoice) — faqat mantiq tekshiruvi, REAL aniqlik EMAS
  python3 scripts/eval_gender.py --labels labels.csv         # HAQIQIY yorliqlangan audio: CSV ustunlari wav,start,end,speaker,gender
      gender: male|female|child|other.  wav — 16-bit mono yoki ffmpeg o'qiy oladigan fayl (8 kHz ga o'tkaziladi)
Natija JSON (stdout). Haqiqiy yorliqlarsiz real aniqlik haqida da'vo qilinmaydi."""
from __future__ import annotations

import argparse, csv, json, os, subprocess, sys
from array import array

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import diarize, voicecls  # noqa: E402
import speaker_embed, voice_gender  # noqa: E402


def _feat(pcm, a, b):
    g, f0, conf, rms = voice_gender.analyze_speaker(pcm, a, b)
    return {"f0": f0 if conf else None, "df": voice_gender.formant_dispersion(pcm, a, b),
            "emb": speaker_embed.embed(pcm, a, b), "sec": b - a}


def _load8k(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    a = array("h"); a.frombytes(raw[:len(raw) // 2 * 2]); return a


def gender_metrics(rows):
    """rows: [(true_label, Verdict)]. true: male|female|child|other."""
    m = {"n": len(rows), "decided": 0, "correct": 0, "wrong": 0, "uncertain": 0, "child_as_mf": 0, "child_n": 0, "by_true": {}}
    for t, v in rows:
        d = m["by_true"].setdefault(t, {"n": 0, "male": 0, "female": 0, "uncertain": 0}); d["n"] += 1; d[v.label] += 1
        if t in ("child", "other"):
            m["child_n"] += 1
            if v.label != "uncertain":
                m["child_as_mf"] += 1
        if v.label == "uncertain":
            m["uncertain"] += 1; continue
        m["decided"] += 1
        if t == v.label: m["correct"] += 1
        else: m["wrong"] += 1
    m["coverage"] = round(m["decided"] / max(1, m["n"]), 3)
    m["accuracy_decided"] = round(m["correct"] / m["decided"], 3) if m["decided"] else None
    m["accuracy_all_adult"] = None
    ad = [(t, v) for t, v in rows if t in ("male", "female")]
    if ad: m["accuracy_all_adult"] = round(sum(1 for t, v in ad if t == v.label) / len(ad), 3)
    return m


def run_synthetic(seed):
    import synthvoice as sv
    out = {"data": "SYNTHETIC (synthvoice.py) - real accuracy NOT measured", "seed": seed}
    rows = sv.corpus(n_per_class=15, utt_per_spk=3, seed=seed, dur=2.0)
    by: dict = {}
    for sid, kind, pcm in rows:
        by.setdefault((sid, kind), []).append(array("h", pcm.tolist()))
    g_f0only, g_full = [], []
    for (sid, kind), utts in by.items():
        fs = [_feat(u, 0, 2.0) for u in utts]
        g_f0only.append((kind, voicecls.classify([f["f0"] for f in fs], None, [f["sec"] for f in fs], allow_f0_only=True)))
        g_full.append((kind, voicecls.classify([f["f0"] for f in fs], [f["df"] for f in fs], [f["sec"] for f in fs])))
    out["gender_f0_only_baseline"] = gender_metrics(g_f0only)
    out["gender_v69_f0_timbre"] = gender_metrics(g_full)
    # F0-only eski usul (voice_gender standart chegara 162 Hz): bolani ham erkak/ayol deb belgilaydi
    old = []
    for (sid, kind), utts in by.items():
        gs = [voice_gender.analyze_speaker(u, 0, 2.0) for u in utts]
        hz = sorted(g[1] for g in gs if g[1])
        lab = "uncertain" if not hz else ("male" if hz[len(hz) // 2] < voice_gender.DEFAULT_T else "female")
        old.append((kind, voicecls.Verdict(label=lab)))
    out["gender_old_f0_threshold"] = gender_metrics(old)
    # diarizatsiya: har bir jins ichida (bir xil jinsdagi turli personajlar), segmentlar aralashtirilgan
    import random
    rng = random.Random(seed)
    dia = {}
    for kind in ("male", "female"):
        segs, truth = [], []
        for sid, k, pcm in rows:
            if k != kind: continue
            a = array("h", pcm.tolist()); f = _feat(a, 0, 2.0)
            segs.append(diarize.Seg(f["f0"], f["sec"], f["df"], f["emb"])); truth.append(sid)
        idx = list(range(len(segs))); rng.shuffle(idx)
        res = diarize.cluster([segs[i] for i in idx])
        dia[kind] = diarize.score([truth[i] for i in idx], res["labels"])
    out["diarization_same_gender"] = dia
    return out


def run_labeled(path):
    segs = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    cache: dict = {}
    by: dict = {}
    for r in segs:
        pcm = cache.setdefault(r["wav"], None) or _load8k(r["wav"]); cache[r["wav"]] = pcm
        f = _feat(pcm, float(r["start"]), float(r["end"]))
        by.setdefault((r["speaker"], r["gender"]), []).append(f)
    rows = [(g, voicecls.classify([f["f0"] for f in fs], [f["df"] for f in fs], [f["sec"] for f in fs])) for (sp, g), fs in by.items()]
    return {"data": "REAL labeled (user-supplied)", "gender_v69": gender_metrics(rows), "speakers": len(by)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--synthetic", action="store_true"); ap.add_argument("--labels"); ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    if a.labels: print(json.dumps(run_labeled(a.labels), indent=1, ensure_ascii=False))
    else: print(json.dumps(run_synthetic(a.seed), indent=1, ensure_ascii=False))


def sweep_diarization(seed=7, f0_list=(1.0, 1.5, 2.0, 3.0), n=12):
    """SINTETIK: F0 chegarasi o'zgarganda ortiqcha birlashtirish va ortiqcha bo'linish kelishuvi (tuning emas — kelishuv jadvali)."""
    import random, synthvoice as sv
    rows = sv.corpus(n_per_class=n, utt_per_spk=3, seed=seed, dur=2.0)
    feats = []
    for sid, k, pcm in rows:
        if k not in ("male", "female"): continue
        f = _feat(array("h", pcm.tolist()), 0, 2.0); feats.append((k, sid, f))
    out = {}
    old = diarize.F0_ST_MAX
    for thr in f0_list:
        diarize.F0_ST_MAX = thr
        for kind in ("male", "female"):
            sg = [(sid, diarize.Seg(f["f0"], f["sec"], f["df"], f["emb"])) for k, sid, f in feats if k == kind]
            random.Random(seed).shuffle(sg)
            res = diarize.cluster([s for _, s in sg])
            out[f"{kind}_f0st{thr}"] = diarize.score([t for t, _ in sg], res["labels"])
    diarize.F0_ST_MAX = old
    return out
