"""v6.9 — MALE / FEMALE / UNCERTAIN tasnifi (F0 + tembr/formant + prosodiya birgalikda).

Qoidalar (konservativ):
  * F0 yolg'iz qaror chiqarmaydi: yorliq uchun tembr (formant masofasi) F0 ga qarshi chiqmasligi kerak; tembr yo'q bo'lsa
    (numpy yo'q / nutq qisqa) yorliq faqat `allow_f0_only=True` va F0 juda aniq zonada beriladi, ishonch cheklanadi.
  * Bola / juda baland ovoz, F0 noaniq zona (150-185 Hz) va dalil yetarli emasligi -> UNCERTAIN (neytral ovoz, admin tuzatadi).
  * Prosodiya (F0 o'zgaruvchanligi) faqat ishonchni biroz o'zgartiradi, yorliqni belgilamaydi.
DIQQAT: chegaralar adabiyotdagi taxminiy F0 diapazonlari va loyihadagi mavjud formant chegaralari (voice_gender.MALE_DF/FEMALE_DF/CHILD_DF).
Haqiqiy yorliqlangan audioda aniqlik O'LCHANMAGAN — scripts/eval_gender.py foydalanuvchi yorliqlari bilan o'lchaydi.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

MALE, FEMALE, UNCERTAIN = "male", "female", "uncertain"

MIN_SECONDS = 1.5          # kamida shuncha nutq vaqti (F0 qiymati bor segmentlar)
MIN_SEGMENTS = 1
F0_CHILD = 255.0           # shundan baland mediana — bola/falset ehtimoli -> UNCERTAIN
F0_AMBIG = (150.0, 185.0)  # erkak/ayol ustma-ust tushadigan zona
F0_MALE_SURE = 135.0       # shundan past -> F0 bo'yicha erkak aniq
F0_FEMALE_SURE = (195.0, 245.0)
F0_CENTER = 165.0
F0_SLOPE = 5.0             # logistik egrilik (log2 shkalada)
F0_UNSTABLE_ST = 4.0       # segment F0 medianalarining std (yarim ton) shundan katta bo'lsa ishonch -0.1 (taxminiy, kalibrlanmagan)


@dataclass
class Verdict:
    label: str = UNCERTAIN
    confidence: float = 0.0
    basis: str = ""                     # "f0+timbre" | "f0_only" | "timbre+f0" | ""
    reasons: list = field(default_factory=list)
    f0: float | None = None
    df: float | None = None
    seconds: float = 0.0
    f0_cv: float | None = None          # prosodiya: segment F0 medianalarining o'zgaruvchanligi (yarim ton std)

    def as_dict(self) -> dict:
        return {"label": self.label, "confidence": round(self.confidence, 3), "basis": self.basis, "reasons": list(self.reasons),
                "f0": None if self.f0 is None else round(self.f0, 1), "df": None if self.df is None else round(self.df, 1),
                "seconds": round(self.seconds, 2), "f0_std_st": None if self.f0_cv is None else round(self.f0_cv, 2)}


def _wmedian(vals: list[float], ws: list[float]) -> float:
    pairs = sorted(zip(vals, ws))
    tot = sum(w for _, w in pairs)
    acc = 0.0
    for v, w in pairs:
        acc += w
        if acc >= tot / 2:
            return v
    return pairs[-1][0]


def p_female_f0(f0: float) -> float:
    return 1.0 / (1.0 + math.exp(-F0_SLOPE * math.log2(f0 / F0_CENTER)))


def _timbre(df):
    from voice_gender import timbre_label
    return timbre_label(df)


def classify(f0s: list, dfs: list | None = None, weights: list | None = None, allow_f0_only: bool = False) -> Verdict:
    """f0s/dfs — bir spiker segmentlari bo'yicha parallel ro'yxatlar (None bo'lishi mumkin); weights — segment davomiyligi (s)."""
    n = len(f0s)
    dfs = list(dfs) if dfs else [None] * n
    ws = list(weights) if weights else [1.0] * n
    v = Verdict()
    fv = [(f, w) for f, w in zip(f0s, ws) if f and 66.0 <= f <= 364.0 and w > 0]
    if len(fv) < MIN_SEGMENTS or sum(w for _, w in fv) < MIN_SECONDS:
        v.reasons.append("low_evidence")
        v.seconds = sum(w for _, w in fv)
        return v
    f0 = _wmedian([f for f, _ in fv], [w for _, w in fv])
    v.f0, v.seconds = f0, sum(w for _, w in fv)
    if len(fv) >= 3:
        st = [12 * math.log2(f / f0) for f, _ in fv]
        m = sum(st) / len(st)
        v.f0_cv = math.sqrt(sum((x - m) ** 2 for x in st) / len(st))
    dv = [(d, w) for d, w in zip(dfs, ws) if d and w > 0]
    if dv:
        v.df = _wmedian([d for d, _ in dv], [w for _, w in dv])
    tl = _timbre(v.df)

    if tl == "child":
        v.reasons.append("timbre_child")
        return v
    if f0 >= F0_CHILD:
        v.reasons.append("very_high_f0_child_or_falsetto")
        return v

    pf = p_female_f0(f0)
    strength = abs(pf - 0.5) * 2.0                      # 0..1
    lean = FEMALE if pf > 0.5 else MALE
    ambiguous = F0_AMBIG[0] <= f0 <= F0_AMBIG[1]
    f0_sure = f0 <= F0_MALE_SURE or F0_FEMALE_SURE[0] <= f0 <= F0_FEMALE_SURE[1]

    if tl is None and v.df is not None:
        v.reasons.append("timbre_midrange")               # formant oraliq zonada — dalil emas

    if ambiguous:
        # F0 noaniq zonada tembr YOLG'IZ qaror chiqarmaydi (sintetik o'lchovda formant yolg'iz bo'lganda xato berdi): tembr F0 ning
        # kuchsiz yo'nalishiga (lean) mos kelsagina yorliq beriladi, aks holda UNCERTAIN.
        if tl == lean:
            v.label, v.basis = lean, "f0+timbre"
            v.confidence = 0.45
            v.reasons.append("f0_ambiguous_timbre_agrees_with_lean")
        else:
            v.reasons.append("f0_ambiguous_no_support" if tl is None else "f0_ambiguous_timbre_disagrees_with_lean")
        return _finish(v)

    if tl in (MALE, FEMALE) and tl != lean:
        if f0_sure and strength >= 0.8:
            # F0 juda aniq, tembr qarshi: yorliq saqlanadi, lekin ishonch past (admin ko'rib chiqsin)
            v.label, v.basis = lean, "f0+timbre"
            v.confidence = 0.35
            v.reasons.append("timbre_disagrees_f0_decisive")
        else:
            v.reasons.append("f0_timbre_conflict")
        return _finish(v)

    if tl == lean:
        v.label, v.basis = lean, "f0+timbre"
        v.confidence = min(0.95, 0.45 + 0.4 * strength + 0.1 * min(1.0, v.seconds / 8.0))
    elif allow_f0_only and f0_sure:
        v.label, v.basis = lean, "f0_only"
        v.confidence = min(0.6, 0.25 + 0.35 * strength)
        v.reasons.append("f0_only_capped")
    else:
        v.reasons.append("no_timbre_f0_not_enough")
    return _finish(v)


def _finish(v: Verdict) -> Verdict:
    if v.label in (MALE, FEMALE) and v.f0_cv is not None:
        # prosodiya: juda yassi yoki juda o'zgaruvchan F0 (> F0_UNSTABLE_ST yarim ton) — dalil sifati past, ishonch biroz tushadi
        if v.f0_cv > F0_UNSTABLE_ST:
            v.confidence = max(0.0, v.confidence - 0.1)
            v.reasons.append("f0_unstable")
    if v.label == UNCERTAIN:
        v.confidence = 0.0
    v.confidence = round(v.confidence, 3)
    return v


def classify_hints(hints: list, dfs: list | None, durations: list, allow_f0_only: bool = False) -> Verdict:
    """voice_gender.analyze_speaker natijalaridan (gender, f0, confident, rms) bitta spiker uchun hukm."""
    f0s = [h[1] if (h and h[1] and h[2]) else None for h in hints]
    return classify(f0s, dfs, durations, allow_f0_only)
