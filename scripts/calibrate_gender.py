"""HAQIQIY yorliqli audioda jins modelini o'qitish + kalibrlash + HELD-OUT baholash (spiker bo'yicha ajratilgan).
  python3 scripts/calibrate_gender.py --labels labels.csv --out outdir [--min-speakers 10] [--seed 7]
labels.csv ustunlari: wav,start,end,speaker,gender   gender: male | female | child  (har bir speaker faqat bitta gender; bir speaker bir nechta qator)
Bo'linish: spikerlar sinf bo'yicha stratifikatsiya qilib 60% train / 20% val / 20% test (HECH BIR spiker ikki to'plamda emas).
  train -> Gauss naive-Bayes; val -> temperature (NLL) + qaror chegarasi (val'da qaror berilganlar precision >= 0.98 bo'lgan eng kichik p);
  test  -> confusion, precision/recall/F1, coverage, abstention, ECE (yakuniy raqamlar FAQAT test'dan).
Yetarli spiker bo'lmasa (--min-speakers har bir male/female sinfida) model YOZILMAYDI (chiqish kodi 2): kam ma'lumotda 'kalibrlangan' deb ko'rsatilmaydi.
child sinfi (>=3 spiker) bo'lmasa model calibrated=false deb yoziladi.
Natija: outdir/gender_model.json (STORAGE_DIR/gender_model.json ga qo'ying yoki GENDER_MODEL_PATH), outdir/calibration_report.json."""
import argparse, csv, json, os, random, subprocess, sys
from array import array

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import gendercls as G  # noqa: E402

CLASSES = ("male", "female", "child")


def load8k(path):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, check=True).stdout
    a = array("h"); a.frombytes(raw[:len(raw) // 2 * 2]); return a


def speakers_from_csv(path):
    rows = list(csv.DictReader(open(path, newline="", encoding="utf-8")))
    cache, by, lab = {}, {}, {}
    for r in rows:
        g = r["gender"].strip().lower()
        if g not in CLASSES:
            raise SystemExit(f"noto'g'ri gender '{g}' (male|female|child)")
        sp = r["speaker"].strip()
        if lab.setdefault(sp, g) != g:
            raise SystemExit(f"speaker {sp} bir necha xil gender bilan yorliqlangan")
        if r["wav"] not in cache:
            cache[r["wav"]] = load8k(r["wav"])
        by.setdefault(sp, []).append(G.segment_features(cache[r["wav"]], float(r["start"]), float(r["end"])))
    return by, lab


def split_speakers(lab, seed):
    rng = random.Random(seed)
    out = {"train": [], "val": [], "test": []}
    for c in CLASSES:
        ids = sorted(s for s, g in lab.items() if g == c)
        rng.shuffle(ids)
        n = len(ids)
        nt = max(1, round(n * 0.2)) if n >= 5 else 0
        nv = max(1, round(n * 0.2)) if n >= 5 else 0
        out["test"] += ids[:nt]; out["val"] += ids[nt:nt + nv]; out["train"] += ids[nt + nv:]
    return out


def wilson(k, n, z=1.96):
    """95% Wilson ishonch oralig'i (kichik tanlamada raqamlar qanchalik ishonchsizligini ko'rsatadi)."""
    if not n:
        return None
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / d
    return [round(max(0.0, c - h), 3), round(min(1.0, c + h), 3)]


def evaluate(model, items):
    """items: [(summ, true)] -> metrikalar (qaror = gendercls qoidalari: OOD/sinf/chegara)."""
    G.set_model(model)
    pairs = []
    for summ, y in items:
        v = G.Verdict()
        pr, vec = G.predict_probs(model, summ)
        if pr is None:
            pairs.append((y, "uncertain", None)); continue
        top = max(pr, key=pr.get); c = model["classes"][top]
        zmax = max(abs((x - m) / max(s, 1e-6)) for x, m, s in zip(vec, c["mean"], c["std"]))
        lab = top if (top in ("male", "female") and pr[top] >= model["threshold"] and zmax <= G.OOD_Z) else "uncertain"
        pairs.append((y, lab, pr[top]))
    cm = {t: {"male": 0, "female": 0, "uncertain": 0} for t in CLASSES}
    for y, lab, _ in pairs:
        cm[y][lab] += 1
    n = len(pairs); dec = sum(1 for _, l, _ in pairs if l != "uncertain")
    out = {"n": n, "confusion": cm, "coverage": round(dec / max(1, n), 3), "abstention_rate": round(1 - dec / max(1, n), 3)}
    for c in ("male", "female"):
        tp = cm[c][c]; pred = sum(cm[t][c] for t in CLASSES); act = sum(cm[c].values())
        p = tp / pred if pred else None; r = tp / act if act else None
        out[c] = {"precision": p and round(p, 3), "recall": r and round(r, 3), "f1": round(2 * p * r / (p + r), 3) if p and r else None,
                  "precision_ci95": wilson(tp, pred), "recall_ci95": wilson(tp, act), "n_pred": pred, "n_true": act}
    out["child_forced_to_adult"] = cm["child"]["male"] + cm["child"]["female"]
    out["ece"] = round(G.ece([(pr_, int(l == y)) for y, l, pr_ in pairs if l != "uncertain"]), 4) if dec else None
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--labels", required=True); ap.add_argument("--out", required=True)
    ap.add_argument("--min-speakers", type=int, default=10); ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    by, lab = speakers_from_csv(a.labels)
    summ = {}
    for sp, segs in by.items():
        s, secs = G.speaker_summary(segs)
        if s is not None:
            summ[sp] = s
    usable = {sp: lab[sp] for sp in summ}
    cnt = {c: sum(1 for g in usable.values() if g == c) for c in CLASSES}
    rep = {"data": "REAL labeled (foydalanuvchi yorliqlari)", "speakers_total": len(lab), "speakers_usable_after_quality_gate": cnt, "seed": a.seed}
    os.makedirs(a.out, exist_ok=True)
    if cnt["male"] < a.min_speakers or cnt["female"] < a.min_speakers:
        rep["result"] = f"REFUSED: har bir male/female sinfida >= {a.min_speakers} sifatli spiker kerak; model YOZILMADI"
        json.dump(rep, open(os.path.join(a.out, "calibration_report.json"), "w"), indent=1, ensure_ascii=False)
        print(json.dumps(rep, indent=1, ensure_ascii=False)); sys.exit(2)
    sp = split_speakers(usable, a.seed)
    tr = [(summ[s], usable[s]) for s in sp["train"]]
    va = [(summ[s], usable[s]) for s in sp["val"]]
    te = [(summ[s], usable[s]) for s in sp["test"]]
    model = G.fit_model(tr, data_note=f"REAL labeled; train speakers={len(sp['train'])}")
    model["temperature"] = G.fit_temperature(model, va)
    # chegara: val'da qaror berilganlar precision >= 0.98 bo'lgan eng kichik p (0.80..0.99)
    thr = 0.99
    for t in [x / 100 for x in range(80, 100)]:
        model["threshold"] = t
        m = evaluate(model, va)
        dec = [(y, l) for (_, y), l in zip(va, [None] * len(va))]
        pr_ok = all((m[c]["precision"] is None) or m[c]["precision"] >= 0.98 for c in ("male", "female"))
        if pr_ok and m["coverage"] > 0:
            thr = t; break
    model["threshold"] = thr
    adult_val = sum(1 for _, y in va if y != "child"); adult_test = sum(1 for _, y in te if y != "child")
    why = []
    if cnt["child"] < 3: why.append("child sinfi < 3 spiker")
    if adult_val < 20: why.append(f"val da {adult_val} ta katta spiker (<20): temperature/chegara ishonchsiz")
    if adult_test < 20: why.append(f"test da {adult_test} ta katta spiker (<20): baholash ishonchsiz")
    model["calibrated"] = not why
    model["data"] = f"REAL labeled; speakers train/val/test={len(sp['train'])}/{len(sp['val'])}/{len(sp['test'])}; child_speakers={cnt['child']}"
    rep.update({"split_speakers": {k: len(v) for k, v in sp.items()}, "temperature": model["temperature"], "threshold": thr, "calibrated": model["calibrated"],
                "val": evaluate(model, va), "test_heldout": evaluate(model, te)})
    if not model["calibrated"]:
        rep["warning"] = "model calibrated=false: " + "; ".join(why) + ". Ehtimollar KALIBRLANGAN deb ko'rsatilmaydi."
    json.dump(model, open(os.path.join(a.out, "gender_model.json"), "w"), indent=1)
    json.dump(rep, open(os.path.join(a.out, "calibration_report.json"), "w"), indent=1, ensure_ascii=False)
    print(json.dumps(rep, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
