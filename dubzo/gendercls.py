"""v6.10 — ZERO-GUESS jins tasnifi: natija faqat MALE | FEMALE | UNCERTAIN.
Tartib: (1) belgilar hisoblanadimi (numpy) (2) har segment sifat darvozasi (SNR, clipping, qisqa/kam nutq, overlap shubhasi, jarangli kadrlar)
(3) yetarli sifatli nutq (>= MIN_SPEECH_S) (4) model:
   - KALIBRLANGAN model (gender_model.json, scripts/calibrate_gender.py bilan YORLIQLI audioda o'qitilgan; Gauss naive-Bayes + temperature
     kalibrovka): confidence = kalibrlangan ehtimol; p < threshold, bola sinfi yoki distribusiyadan tashqari -> UNCERTAIN.
   - Model YO'Q: qat'iy qoidalar (F0 aniq zonada VA formant tembri mos, F0 barqaror) -> yorliq, confidence=None (KALIBRLANMAGAN —
     son to'qib chiqarilmaydi). Boshqa hamma holat UNCERTAIN.
Bu modul ovoz TANLAMAYDI (voicepick.py bor)."""
from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, field

import audioqual
import voicefeat

MALE, FEMALE, UNCERTAIN = "male", "female", "uncertain"
MIN_SPEECH_S = 3.0        # sifatli nutq jami (s) — shundan kam bo'lsa UNCERTAIN
MIN_VOICED = 30           # segmentda jarangli kadrlar (10 ms) soni
MAX_OVERLAP = 0.20        # overlap_score shundan katta bo'lsa segment rad etiladi
RULE_MALE_F0 = 140.0      # qoida rejimi: F0 shundan past bo'lishi shart (erkak)
RULE_FEMALE_F0 = (190.0, 245.0)
RULE_MAX_F0_STD_ST = 5.0
FEATURES = ["f0_st", "df", "centroid", "rolloff85", "tilt_db_khz", "hnr_db", "f0_iqr_st"]
DEFAULT_THRESHOLD = 0.90
OOD_Z = 4.0

_MODEL = None
_MODEL_LOADED = False


@dataclass
class Verdict:
    label: str = UNCERTAIN
    confidence: float | None = None        # None = kalibrlanmagan / UNCERTAIN
    calibrated: bool = False
    mode: str = "abstain"                  # calibrated_nb | rules_uncalibrated | abstain
    reasons: list = field(default_factory=list)
    probs: dict = field(default_factory=dict)
    n_used: int = 0
    n_rejected: int = 0
    speech_s: float = 0.0
    summary: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"label": self.label, "confidence": self.confidence, "calibrated": self.calibrated, "mode": self.mode,
                "reasons": list(self.reasons), "probs": {k: round(v, 3) for k, v in self.probs.items()},
                "n_used": self.n_used, "n_rejected": self.n_rejected, "speech_s": round(self.speech_s, 2), "summary": self.summary}


# ------------------------------------------------------------------ model
def load_model(path: str | None = None, force: bool = False):
    global _MODEL, _MODEL_LOADED
    if _MODEL_LOADED and not force and path is None:
        return _MODEL
    p = path or os.environ.get("GENDER_MODEL_PATH", "")
    if not p:
        root = os.environ.get("STORAGE_DIR", "")
        cand = os.path.join(root, "gender_model.json") if root else ""
        p = cand if cand and os.path.exists(cand) else ""
    _MODEL = None
    if p and os.path.exists(p):
        try:
            m = json.load(open(p, encoding="utf-8"))
            if m.get("kind") == "nb_gauss" and set(m.get("classes", {})) >= {"male", "female"}:
                _MODEL = m
        except Exception:  # noqa: BLE001
            _MODEL = None
    _MODEL_LOADED = True
    return _MODEL


def set_model(m: dict | None):
    global _MODEL, _MODEL_LOADED
    _MODEL, _MODEL_LOADED = m, True


def _vec(summary: dict, feats: list):
    v = [summary.get(f) for f in feats]
    return None if any(x is None or (isinstance(x, float) and math.isnan(x)) for x in v) else v


def _logpost(model: dict, v: list) -> dict:
    out = {}
    for c, p in model["classes"].items():
        ll = math.log(max(p["prior"], 1e-9))
        for x, m, s in zip(v, p["mean"], p["std"]):
            s = max(s, 1e-6)
            ll += -0.5 * ((x - m) / s) ** 2 - math.log(s)
        out[c] = ll
    return out


def _softmax(d: dict, T: float = 1.0) -> dict:
    mx = max(d.values())
    e = {k: math.exp((x - mx) / T) for k, x in d.items()}
    z = sum(e.values())
    return {k: x / z for k, x in e.items()}


def predict_probs(model: dict, summary: dict):
    v = _vec(summary, model["features"])
    if v is None:
        return None, None
    lp = _logpost(model, v)
    return _softmax(lp, float(model.get("temperature", 1.0))), v


def fit_model(samples: list, feats: list | None = None, data_note: str = "") -> dict:
    """samples: [(summary_dict, label)], label in male|female|child. Gauss naive-Bayes (sinf boshiga o'rtacha/std)."""
    feats = feats or FEATURES
    by: dict = {}
    for s, y in samples:
        v = _vec(s, feats)
        if v is not None:
            by.setdefault(y, []).append(v)
    tot = sum(len(v) for v in by.values())
    classes = {}
    for y, vs in by.items():
        n = len(vs)
        mean = [sum(r[i] for r in vs) / n for i in range(len(feats))]
        std = [max(math.sqrt(sum((r[i] - mean[i]) ** 2 for r in vs) / max(1, n - 1)), 1e-3) for i in range(len(feats))]
        classes[y] = {"prior": n / tot, "mean": mean, "std": std, "n": n}
    return {"version": 1, "kind": "nb_gauss", "features": feats, "classes": classes, "temperature": 1.0, "threshold": DEFAULT_THRESHOLD,
            "n": tot, "data": data_note or "UNSPECIFIED"}


def fit_temperature(model: dict, samples: list) -> float:
    """Validatsiya to'plamida NLL ni minimallashtiruvchi T (kalibrovka). Qaytaradi T."""
    val = []
    for s, y in samples:
        v = _vec(s, model["features"])
        if v is not None and y in model["classes"]:
            val.append((_logpost(model, v), y))
    if not val:
        return 1.0
    best, bt = 1e18, 1.0
    for i in range(1, 400):
        T = i / 10.0 * 0.5            # 0.05 .. 20
        nll = 0.0
        for lp, y in val:
            nll -= math.log(max(_softmax(lp, T)[y], 1e-9))
        if nll < best:
            best, bt = nll, T
    return bt


def ece(pairs: list, bins: int = 10) -> float:
    """pairs: [(confidence, correct 0/1)] — Expected Calibration Error."""
    if not pairs:
        return float("nan")
    tot, e = len(pairs), 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        sel = [(c, k) for c, k in pairs if lo <= c < hi or (b == bins - 1 and c == 1.0)]
        if sel:
            e += len(sel) / tot * abs(sum(k for _, k in sel) / len(sel) - sum(c for c, _ in sel) / len(sel))
    return e


# ------------------------------------------------------------------ segment va spiker darajasi
def segment_features(pcm, start: float, end: float):
    """-> (features | None, quality dict | None, rad etish sabablari)."""
    f = voicefeat.extract(pcm, start, end)
    if f is None:
        return None, None, ["no_features"]
    import numpy as np
    a, b = max(0, int(start * 8000)), min(int(end * 8000), len(pcm))
    x = np.asarray(pcm[a:b], dtype=np.float64)
    if np.max(np.abs(x)) > 1.5:
        x = x / 32768.0
    q = audioqual.assess(x, 8000)
    why = list(q["reasons"])
    if f["n_voiced"] < MIN_VOICED:
        why.append("few_voiced_frames")
    if f.get("overlap_score") is not None and f["overlap_score"] > MAX_OVERLAP:
        why.append("overlap_suspected")
    return f, q, why


def summarize_good(good: list) -> dict:
    """good: [(features, quality)] — jarangli kadrlar soni bo'yicha vaznlangan o'rtacha belgilar (spiker darajasi)."""
    w = [f["n_voiced"] for f, _ in good]
    keys = set(FEATURES) | {"f0_med", "f0_std_st"}
    summ = {}
    for k in keys:
        pairs = [(f.get(k), wi) for (f, _), wi in zip(good, w) if f.get(k) is not None]
        if pairs:
            summ[k] = sum(a * b for a, b in pairs) / sum(b for _, b in pairs)
    return summ


def speaker_summary(segs: list):
    """[(features, quality, why)] -> (summ | None, clean_speech_s). Kalibrlash/baholash skriptlari uchun (sifat darvozasidan o'tganlar)."""
    good = [(f, q) for f, q, why in segs if f is not None and not why]
    sp = sum(q["speech_s"] for _, q in good)
    if sp < MIN_SPEECH_S:
        return None, sp
    return summarize_good(good), sp


def classify_features(segs: list, threshold: float | None = None) -> Verdict:
    """segs: [(features, quality, why)] bitta spiker segmentlari."""
    v = Verdict()
    good = [(f, q) for f, q, why in segs if f is not None and not why]
    v.n_used, v.n_rejected = len(good), len(segs) - len(good)
    for f, q, why in segs:
        for w in why:
            if w not in v.reasons:
                v.reasons.append("seg:" + w)
    if not segs:
        v.reasons.append("no_segments")
        return v
    v.speech_s = sum(q["speech_s"] for _, q in good)
    if v.speech_s < MIN_SPEECH_S:
        v.reasons.append("insufficient_clean_speech")
        return v
    summ = summarize_good(good)
    v.summary = {k: round(x, 2) for k, x in summ.items()}
    model = load_model()
    if model:
        pr, vec = predict_probs(model, summ)
        if pr is None:
            v.reasons.append("model_features_missing")
            return v
        v.probs = pr
        top = max(pr, key=pr.get)
        # distribusiyadan tashqari: tanlangan sinf o'rtachasidan |z|>OOD_Z
        c = model["classes"][top]
        zmax = max(abs((x - m) / max(s, 1e-6)) for x, m, s in zip(vec, c["mean"], c["std"]))
        if zmax > OOD_Z:
            v.reasons.append("out_of_distribution")
            return v
        thr = float(threshold if threshold is not None else model.get("threshold", DEFAULT_THRESHOLD))
        if top not in (MALE, FEMALE):
            v.reasons.append(f"class_{top}_abstain")
            return v
        if pr[top] < thr:
            v.reasons.append("below_threshold")
            return v
        cal = bool(model.get("calibrated", True))
        # confidence FAQAT kalibrlangan modeldan; kalibrlanmagan modelda son ko'rsatilmaydi (None). Hech qachon "100 %" emas.
        v.label, v.confidence, v.calibrated, v.mode = top, (round(min(pr[top], 0.99), 3) if cal else None), cal, "calibrated_nb" if cal else "nb_uncalibrated"
        return v
    # model yo'q: qat'iy qoidalar, confidence=None
    import voice_gender
    f0, df, sd = summ.get("f0_med"), summ.get("df"), summ.get("f0_std_st")
    tl = voice_gender.timbre_label(df)
    if f0 is None or df is None:
        v.reasons.append("rules_need_f0_and_formant")
        return v
    if sd is not None and sd > RULE_MAX_F0_STD_ST:
        v.reasons.append("f0_unstable")
        return v
    if tl == "child":
        v.reasons.append("timbre_child")
        return v
    if f0 <= RULE_MALE_F0 and tl == "male":
        v.label, v.mode = MALE, "rules_uncalibrated"
    elif RULE_FEMALE_F0[0] <= f0 <= RULE_FEMALE_F0[1] and tl == "female":
        v.label, v.mode = FEMALE, "rules_uncalibrated"
    else:
        v.reasons.append("rules_no_agreement" if tl else "rules_timbre_midrange")
    return v


def classify_pcm(pcm, spans: list, threshold: float | None = None) -> Verdict:
    """pcm 8 kHz int16; spans [(start,end)] — BIR spikerning segmentlari."""
    try:
        return classify_features([segment_features(pcm, s, e) for s, e in spans], threshold)
    except Exception as e:  # noqa: BLE001 — hech qachon taxmin emas
        v = Verdict()
        v.reasons.append(f"error:{type(e).__name__}")
        return v
