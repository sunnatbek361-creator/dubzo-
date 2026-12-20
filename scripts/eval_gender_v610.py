"""v6.10 jins tasnifi baholash: ALOHIDA SINTETIK to'plamlar (erkak, ayol, bola, past/baland registr, shovqinli) — REAL audio EMAS.
Natija: confusion matrix, precision/recall/F1, coverage, abstention; kalibrlangan model (SINTETIK o'qitilgan) va qoida rejimi.
  python3 scripts/eval_gender_v610.py [--n 20] [--out reports_data/gender_eval_v610.json]
Haqiqiy yorliqli audio uchun: scripts/calibrate_gender.py --labels labels.csv  (va --eval)."""
import argparse, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x")
import gendercls as G  # noqa: E402
import synthvoice as sv  # noqa: E402

ADULT = ("male", "female", "child")


def summarize(pcm, spans):
    segs = [G.segment_features(pcm, a, b) for a, b in spans]
    return segs


def run_suite(name, n, seed):
    rows = []
    for kind, pcm, spans, sp in sv.suite(name, n, seed):
        segs = summarize(pcm, spans)
        rows.append((kind, segs, round(sp["f0"])))
    return rows


def predict(rows, model):
    G.set_model(model)
    return [(k, G.classify_features(segs)) for k, segs, _ in rows]


def metrics(pairs):
    """pairs: [(true, Verdict)]; true in male|female|child. Sinflar: male, female (predictsiya) + uncertain."""
    cm = {t: {"male": 0, "female": 0, "uncertain": 0} for t in ADULT}
    for t, v in pairs:
        cm[t][v.label] += 1
    n = len(pairs)
    dec = sum(1 for _, v in pairs if v.label != "uncertain")
    out = {"n": n, "confusion": cm, "coverage": round(dec / max(1, n), 3), "abstention_rate": round(1 - dec / max(1, n), 3)}
    for c in ("male", "female"):
        tp = cm[c][c]
        pred = sum(cm[t][c] for t in ADULT)
        act = sum(cm[c].values())
        p = tp / pred if pred else None
        r = tp / act if act else None
        f1 = (2 * p * r / (p + r)) if p and r else (0.0 if (p is not None and r is not None) else None)
        out[c] = {"precision": None if p is None else round(p, 3), "recall": None if r is None else round(r, 3), "f1": None if f1 is None else round(f1, 3)}
    nonadult = sum(cm["child"].values())
    out["child_forced_to_adult"] = cm["child"]["male"] + cm["child"]["female"]
    out["child_n"] = nonadult
    wrong = cm["male"]["female"] + cm["female"]["male"]
    out["adult_wrong_decisions"] = wrong
    out["wrong_decision_rate_of_decided"] = round((wrong + out["child_forced_to_adult"]) / dec, 3) if dec else None
    return out


def main(n, out_path):
    t0 = time.time()
    # --- o'qitish/kalibrovka (SINTETIK; test seedlaridan alohida)
    train = []
    for nm in ("male", "female", "child", "male_low", "male_high", "female_low", "female_high"):
        for kind, segs, _ in run_suite(nm, max(10, n), 1000):
            good = [s for s in segs if s[0] is not None and not s[2]]
            if good:
                v = G.classify_features(segs)       # summary hisoblanadi (model None)
                if v.summary:
                    train.append((v.summary, kind))
    G.set_model(None)
    model = G.fit_model(train[: int(len(train) * 0.7)], data_note="SYNTHETIC (synthvoice.py) — REAL EMAS")
    val = train[int(len(train) * 0.7):]
    model["temperature"] = G.fit_temperature(model, val)
    model["calibrated"] = True
    res = {"data": "SYNTHETIC — real, yorliqli audio natijasi EMAS", "n_per_suite": n, "model_train_speakers": len(train), "temperature": model["temperature"], "suites": {}}
    allp = {"rules": [], "nb_synthetic": []}
    reliab = []
    for nm in sv.SUITES:
        rows = run_suite(nm, n, 5000)
        pr_r = predict(rows, None)
        pr_m = predict(rows, model)
        res["suites"][nm] = {"rules": metrics(pr_r), "nb_synthetic": metrics(pr_m)}
        if not nm.endswith("noisy"):
            allp["rules"] += pr_r; allp["nb_synthetic"] += pr_m
        for t, v in pr_m:
            if v.probs:
                top = max(v.probs, key=v.probs.get)
                reliab.append((v.probs[top], int(top == t)))
    res["pooled_clean"] = {k: metrics(v) for k, v in allp.items()}
    res["ece_nb_synthetic_all_top1"] = round(G.ece(reliab), 3)
    res["reliability_n"] = len(reliab)
    G.set_model(None)
    res["seconds"] = round(time.time() - t0, 1)
    json.dump(res, open(out_path, "w"), indent=1)
    json.dump(model, open(os.path.join(os.path.dirname(out_path), "gender_model_SYNTHETIC_demo.json"), "w"), indent=1)
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--n", type=int, default=20); ap.add_argument("--out", default="reports_data/gender_eval_v610.json")
    a = ap.parse_args()
    r = main(a.n, a.out)
    print(json.dumps({k: r[k] for k in ("seconds", "model_train_speakers", "temperature", "ece_nb_synthetic_all_top1")}))
    for k, m in r["pooled_clean"].items():
        print(k, json.dumps(m))
