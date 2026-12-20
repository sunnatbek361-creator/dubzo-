"""v6.10 diarizatsiya baholash — SINTETIK (REAL EMAS). Bir-biriga o'xshash bir xil jinsli juftliklar, overlap, qisqa gaplar.
  python3 scripts/eval_diarize_v610.py [--pairs 12] [--out reports_data/diarize_eval_v610.json]"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x")
import numpy as np  # noqa: E402
import diarize as D  # noqa: E402
import embedder  # noqa: E402
import gendercls as G  # noqa: E402
import synthvoice as sv  # noqa: E402


def pair_experiment(kind, st_gap, scale_gap, n):
    res = {"pairs": n, "separated_clean": 0, "merged_both_in_one": 0, "mixed_cluster": 0, "split_one_speaker": 0, "uncertain_segments": 0, "segments": 0}
    for ua, ub in sv.similar_pairs(n, seed=int(st_gap * 100 + scale_gap * 1000) + 7, kind=kind, st_gap=st_gap, scale_gap=scale_gap):
        utts = [(0, u) for u in ua] + [(1, u) for u in ub]
        segs, truth = [], []
        for t, u in utts:
            segs.append(D.seg_from_pcm(u, 0, 3.0)); truth.append(t)
        order = [0, 2, 1, 3]
        r = D.cluster([segs[i] for i in order])
        lab = r["labels"]; tr = [truth[i] for i in order]
        res["segments"] += len(lab); res["uncertain_segments"] += sum(1 for l in lab if l == D.UNCERTAIN)
        dec = [(t, l) for t, l in zip(tr, lab) if l != D.UNCERTAIN]
        cl = {}
        for t, l in dec: cl.setdefault(l, set()).add(t)
        if any(len(v) > 1 for v in cl.values()): res["mixed_cluster"] += 1
        sp = {}
        for t, l in dec: sp.setdefault(t, set()).add(l)
        if any(len(v) > 1 for v in sp.values()): res["split_one_speaker"] += 1
        if len(dec) == 4 and len(cl) == 2 and all(len(v) == 1 for v in cl.values()) and all(len(v) == 1 for v in sp.values()): res["separated_clean"] += 1
        if len(dec) >= 2 and len(cl) == 1 and len({t for t, _ in dec}) == 2: res["merged_both_in_one"] += 1
    return res


def overlap_experiment(n):
    rng = np.random.default_rng(77)
    det, fp = 0, 0
    for _ in range(n):
        a = sv.make_speaker("male", rng); b = sv.make_speaker("female", rng)
        ua, ub = sv.utterance(a, rng, 3.0), sv.utterance(b, rng, 3.0)
        mix = np.clip(ua.astype(np.int32) // 2 + ub.astype(np.int32) // 2, -32768, 32767).astype(np.int16)
        f, q, why = G.segment_features(mix, 0, 3.0)
        det += int("overlap_suspected" in why) 
        f2, q2, why2 = G.segment_features(ua, 0, 3.0)
        fp += int("overlap_suspected" in why2)
    return {"n": n, "overlap_detected": det, "single_speaker_flagged_overlap": fp}


def short_experiment(n):
    rng = np.random.default_rng(88)
    out = {}
    for dur in (0.6, 0.9, 1.2, 2.0):
        ok = 0
        for _ in range(n):
            sp = sv.make_speaker("male", rng)
            u = sv.utterance(sp, rng, dur)
            s = D.seg_from_pcm(u, 0, dur)
            ok += int(s.ok and dur >= D.MIN_SEC)
        out[str(dur)] = {"n": n, "accepted": ok}
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--pairs", type=int, default=12); ap.add_argument("--out", default="reports_data/diarize_eval_v610.json")
    a = ap.parse_args()
    res = {"data": "SYNTHETIC — real audio EMAS", "backend": embedder.backend_info()}
    for kind in ("male", "female"):
        res[f"similar_{kind}_1.5st_3pct"] = pair_experiment(kind, 1.5, 0.03, a.pairs)
        res[f"less_similar_{kind}_4st_10pct"] = pair_experiment(kind, 4.0, 0.10, a.pairs)
    res["overlap"] = overlap_experiment(20)
    res["short_utterance"] = short_experiment(10)
    json.dump(res, open(a.out, "w"), indent=1)
    print(json.dumps(res, indent=1))
