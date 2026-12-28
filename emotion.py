"""v6.14 — EMOTSIYA aniqlash (personaj identifikatsiyasidan ALOHIDA). Bepul: faqat numpy (+ mavjud voicefeat/audioqual). Neyron model YO'Q.

Nima qiladi: har segment uchun emotion (neutral|happy|sad|angry|fearful|surprised|whispering|shouting|crying|uncertain), intensity, delivery_style,
speaking_rate, pitch_variation, confidence (= dalil bali, KALIBRLANMAGAN — ehtimol emas) va dalillar ro'yxati.

Usul: har SPIKERNING O'Z bazasiga (median) nisbatan o'zgarish — balandlik (dB), F0 (yarim ton), F0 o'zgaruvchanligi, tezlik (so'z/s), ovozlilik ulushi,
spektral yassilik (pichirlash), F0 titrashi (yig'i/qo'rquv) + matn belgilari (!, ?, KATTA HARF, kulgi/yig'i so'zlari). Qaror faqat >=2 MUSTAQIL audio dalil
+ umumiy ball yetarli + ikkinchi nomzoddan ustunlik bo'lsa; aks holda neutral (dalil yo'q) yoki uncertain (audio sifati past / dalillar qarama-qarshi).

CHEGARALAR TAXMINIY — yorliqli HAQIQIY emotsional audioda kalibrlanmagan. Aniqlik o'lchanmagan (EMOTION_DETECTION_REPORT.md)."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, asdict

import numpy as np

SR = 8000
EMOTIONS = ("neutral", "happy", "sad", "angry", "fearful", "surprised", "whispering", "shouting", "crying")
UNCERTAIN = "uncertain"
STYLE = {"neutral": "plain", "happy": "bright", "sad": "soft_slow", "angry": "tense_loud", "fearful": "tense_fast", "surprised": "rising",
         "whispering": "breathy_quiet", "shouting": "loud_forceful", "crying": "broken_soft", UNCERTAIN: "plain"}
MIN_BASELINE_SEGS = 3
MIN_POINTS = 3.0          # umumiy dalil bali (har dalil 1, kuchli 2)
MIN_AUDIO_CUES = 2        # kamida shuncha MUSTAQIL audio dalil
MARGIN = 1.0              # ikkinchi nomzoddan ustunlik (ball)
TREMOR_MIN = 0.35         # F0 titrashi RMS (yarim ton)
CALIBRATED = False        # chegaralar real yorliqli audioda kalibrlanmagan

_LAUGH = re.compile(r"\b(ha[\s,.!-]*ha|hah+a+|he[\s,.!-]*he|haha|lol|kul|смех|ха-ха|хаха)\b", re.I)
_CRY = re.compile(r"\b(sob|sobbing|boo[\s-]*hoo|crying|cry|yig'?la|yig'lab|плач|рыда|плак)\w*", re.I)
_FEAR = re.compile(r"\b(help|please don'?t|no no|run|qo'?rq|yordam|ёрдам|помо[гщ]|боюсь|страшно)\w*", re.I)
_ANGER = re.compile(r"\b(shut up|damn|hell|idiot|stupid|jahl|ahmoq|жаҳл|дурак|идиот|заткни)\w*", re.I)


@dataclass
class Feat:
    ok: bool = False
    reason: str = ""
    level_db: float = -99.0
    f0_st: float = float("nan")       # o'rtacha F0, 100 Hz ga nisbatan yarim ton
    f0_std_st: float = 0.0            # F0 o'zgaruvchanligi (yarim ton std)
    voiced_ratio: float = 0.0         # FAOL kadrlar ichida ovozli ulush
    flatness: float = 0.0             # spektral yassilik (0 tonal ... 1 shovqin)
    tremor: float = 0.0               # F0 konturining tez tebranishi (yarim ton, 2-chi farq std)
    end_rise: float = 0.0             # F0 oxirgi 30% o'rtacha - qolgan (yarim ton)
    periodicity: float = 0.0          # faol kadrlarda avtokorrelyatsiya cho'qqisi o'rtachasi (davriy ovoz ~0.8+, shovqin past)
    f0_jump: float = 0.0              # F0 konturi sakrashi (yarim ton, mediana |diff|): shovqinsimon nutqda katta
    rate: float = 0.0                 # so'z/s (matndan / faol davomiylik)
    active_s: float = 0.0
    text_cues: dict = field(default_factory=dict)


def _text_cues(text: str) -> dict:
    t = text or ""
    letters = [c for c in t if c.isalpha()]
    caps = (sum(1 for c in letters if c.isupper()) / len(letters)) if len(letters) >= 4 else 0.0
    return {"excl": t.count("!"), "q": t.count("?"), "caps": caps >= 0.7, "laugh": bool(_LAUGH.search(t)), "cry": bool(_CRY.search(t)),
            "fear": bool(_FEAR.search(t)), "anger": bool(_ANGER.search(t)), "ellipsis": ("…" in t or "..." in t)}


def _words(text: str) -> float:
    t = (text or "").strip()
    if not t:
        return 0.0
    w = len(t.split())
    cjk = sum(1 for c in t if "\u3040" <= c <= "\u9fff" or "\uac00" <= c <= "\ud7af")
    return max(w, cjk / 2.0) if cjk > len(t) * 0.4 else float(w)


def _tremor(f0, act_f) -> float:
    """F0 konturining 5-12 Hz (titrash) tebranishi, yarim ton RMS. Faqat deyarli to'liq ovozli (>=80%) va >=0.5 s kontur uchun; aks holda 0."""
    voiced = ~np.isnan(f0)
    if int(act_f.sum()) < 50 or float((voiced & act_f).sum()) / max(int(act_f.sum()), 1) < 0.8:
        return 0.0
    idx = np.where(act_f)[0]
    seg = f0[idx[0]: idx[-1] + 1].copy()
    ok = ~np.isnan(seg)
    if ok.sum() < 50:
        return 0.0
    seg = np.interp(np.arange(len(seg)), np.where(ok)[0], seg[ok])
    st = 12.0 * np.log2(seg / 100.0)
    k = 5
    pad = np.pad(st, (k // 2, k // 2), mode="edge")
    st = np.median(np.lib.stride_tricks.sliding_window_view(pad, k), axis=1)               # sakrashlarni (oktava xatosi) olib tashlash
    st = st - np.convolve(st, np.ones(25) / 25, mode="same")                                 # 0.25 s dan sekin harakatni olib tashlash
    spec = np.fft.rfft(st * np.hanning(len(st)))
    fr = np.fft.rfftfreq(len(st), 0.01)
    band = (fr >= 5.0) & (fr <= 12.0)
    return float(np.sqrt(2.0 * (np.abs(spec[band]) ** 2).sum()) / (len(st) * 0.5)) if band.any() else 0.0


def features(pcm, start: float, end: float, text: str = "", sr: int = SR) -> Feat:
    """pcm: 8 kHz int16/float massiv (butun video). Faqat [start,end] segment tahlil qilinadi."""
    import voicefeat
    f = Feat(text_cues=_text_cues(text))
    a, b = max(0, int(start * sr)), min(int(end * sr), len(pcm))
    if b - a < int(0.5 * sr):
        f.reason = "too_short"
        return f
    x = np.asarray(pcm[a:b], dtype=np.float64)
    if np.max(np.abs(x)) > 1.5:
        x = x / 32768.0
    h = int(0.02 * sr)
    n = len(x) // h
    if n < 12:
        f.reason = "too_short"
        return f
    e = np.sqrt(np.mean(x[:n * h].reshape(n, h) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(e)
    floor, top = float(np.percentile(db, 10)), float(np.percentile(db, 90))
    act = db > max(floor + 6.0, top - 25.0)
    f.active_s = float(act.sum() * 0.02)
    if top < -55.0:
        f.reason = "silent"
        return f
    if f.active_s < 0.4:
        f.reason = "short_speech"
        return f
    if float(np.mean(np.abs(x) >= 0.98)) > 0.01:
        f.reason = "clipped"
        return f
    f.level_db = float(np.mean(np.sort(db[act])[len(db[act]) // 2:]))          # faol kadrlarning yuqori yarmi (nutq darajasi)
    f0, r, _sec, en10 = voicefeat._pitch(x, sr)                                    # 10 ms qadam
    if len(f0) < 10:
        f.reason = "too_short"
        return f
    d10 = 20 * np.log10(en10 + 1e-9)
    act_f = d10 > max(float(np.percentile(d10, 10)) + 6.0, float(np.percentile(d10, 90)) - 25.0)
    n_act = max(int(act_f.sum()), 1)
    voiced = ~np.isnan(f0)
    f.voiced_ratio = float((voiced & act_f).sum() / n_act)
    if int((voiced & act_f).sum()) >= 8:
        v = f0[voiced & act_f]
        st = 12.0 * np.log2(v / 100.0)
        f.f0_st = float(np.median(st))
        f.f0_std_st = float(np.std(st))
        f.f0_jump = float(np.median(np.abs(np.diff(st)))) if len(st) > 3 else 0.0
        if len(st) >= 10:
            k = max(len(st) * 3 // 10, 3)
            f.end_rise = float(np.mean(st[-k:]) - np.mean(st[:-k]))
    f.periodicity = float(np.mean(r[act_f])) if int(act_f.sum()) else 0.0
    f.tremor = _tremor(f0, act_f)
    seg = x[: n * h].reshape(n, h)[act]                                           # faol kadrlar spektri
    if len(seg):
        sp = np.abs(np.fft.rfft(seg * np.hanning(h), axis=1)) ** 2
        fr = np.fft.rfftfreq(h, 1 / sr)
        m = (fr >= 100) & (fr <= 3900)
        p = sp[:, m].mean(axis=0) + 1e-12
        f.flatness = float(np.exp(np.mean(np.log(p))) / np.mean(p))
    f.rate = _words(text) / f.active_s if f.active_s > 0 else 0.0
    f.ok = True
    return f


@dataclass
class Baseline:
    n: int = 0
    level_db: float = 0.0
    f0_st: float = float("nan")
    f0_std_st: float = 0.0
    rate: float = 0.0
    voiced_ratio: float = 0.0
    flatness: float = 0.0
    periodicity: float = 0.0

    def usable(self) -> bool:
        return self.n >= MIN_BASELINE_SEGS and not math.isnan(self.f0_st)

    def to_dict(self):
        return asdict(self)


def baseline_of(feats: list[Feat]) -> Baseline:
    g = [f for f in feats if f.ok]
    if not g:
        return Baseline()

    def med(vals):
        v = [x for x in vals if x is not None and not (isinstance(x, float) and math.isnan(x))]
        return float(np.median(v)) if v else float("nan")
    return Baseline(len(g), med([f.level_db for f in g]), med([f.f0_st for f in g]), med([f.f0_std_st for f in g]), med([f.rate for f in g if f.rate > 0]),
                    med([f.voiced_ratio for f in g]), med([f.flatness for f in g]), med([f.periodicity for f in g]))


@dataclass
class Result:
    emotion: str = "neutral"
    intensity: float = 0.0
    delivery_style: str = "plain"
    speaking_rate: float = 0.0          # so'z/s
    rate_ratio: float = 1.0             # spiker bazasiga nisbatan
    pitch_variation: float = 0.0        # yarim ton std
    confidence: float = 0.0             # dalil bali (0..1) — KALIBRLANMAGAN
    evidence: list = field(default_factory=list)
    baseline: bool = False
    calibrated: bool = False
    reason: str = ""

    def to_dict(self):
        d = asdict(self)
        d["confidence"], d["intensity"] = round(d["confidence"], 2), round(d["intensity"], 2)
        return d


def _nz(x, d=0.0):
    return d if x is None or (isinstance(x, float) and math.isnan(x)) else x


def classify(f: Feat, base: Baseline) -> Result:
    """Bitta segment xususiyati + spiker bazasi -> Result. Dalil yetarli bo'lmasa neutral; sifat past/qarama-qarshi bo'lsa uncertain."""
    res = Result(speaking_rate=round(f.rate, 2), pitch_variation=round(f.f0_std_st, 2))
    if not f.ok:
        res.emotion, res.reason, res.delivery_style = UNCERTAIN, "audio:" + (f.reason or "yaroqsiz"), STYLE[UNCERTAIN]
        return res
    tc = f.text_cues
    pts = {e: 0.0 for e in EMOTIONS if e != "neutral"}
    aud = {e: 0 for e in pts}
    ev: dict[str, list] = {e: [] for e in pts}

    def add(e, p, why, audio=True):
        pts[e] += p
        ev[e].append(why)
        if audio:
            aud[e] += 1
    # baseline-siz (mutlaq) belgilar: pichirlash — davriy ovoz yo'q (ovozlilik past / shovqinsimon F0 sakrashi / yassi spektr)
    if f.voiced_ratio <= 0.30:
        add("whispering", 2, f"voiced={f.voiced_ratio:.2f}")
    if f.f0_jump >= 2.5:
        add("whispering", 1, f"f0jump={f.f0_jump:.1f}st")
    if f.flatness >= 0.30:
        add("whispering", 1, f"flat={f.flatness:.2f}")
    have = base.usable()
    res.baseline = have
    dl = (f.level_db - base.level_db) if have else 0.0
    ds = (_nz(f.f0_st) - base.f0_st) if have and not math.isnan(f.f0_st) else 0.0
    vr = (f.f0_std_st / max(base.f0_std_st, 0.3)) if have and f.f0_std_st > 0 else 1.0
    rr = (f.rate / base.rate) if have and base.rate > 0 and f.rate > 0 else 1.0
    res.rate_ratio = round(rr, 2)
    if have:
        if dl <= -8:
            add("whispering", 1, f"level{dl:+.0f}dB")
        dper = base.periodicity - f.periodicity
        if dper >= 0.30:
            add("whispering", 2, f"periodicity-{dper:.2f}")
        elif dper >= 0.15:
            add("whispering", 1, f"periodicity-{dper:.2f}")
        if dl >= 7:
            add("shouting", 2, f"level{dl:+.0f}dB")
            if ds >= 2.0:
                add("shouting", 1, f"f0{ds:+.1f}st")
            if tc["caps"] or tc["excl"] >= 2:
                add("shouting", 1, "text:caps/!!", audio=False)
        elif dl >= 4:
            add("angry", 1, f"level{dl:+.0f}dB")
            if vr >= 1.2:
                add("angry", 1, f"f0var x{vr:.2f}")
            if rr >= 1.1:
                add("angry", 1, f"rate x{rr:.2f}")
            if tc["anger"] or tc["excl"]:
                add("angry", 1, "text:anger/!", audio=False)
        if ds >= 1.5 and vr >= 1.25 and -4 < dl < 4:            # dl>=4 — g'azab/baqirish ehtimoli: baland ovozni "xursand" demaymiz
            add("happy", 2, f"f0{ds:+.1f}st var x{vr:.2f}")
            if rr >= 1.0:
                add("happy", 1, f"rate x{rr:.2f}")
            if tc["laugh"]:
                add("happy", 1, "text:laugh", audio=False)
        if ds <= -1.5 and dl <= -2:
            add("sad", 2, f"f0{ds:+.1f}st level{dl:+.0f}dB")
            if vr <= 0.8:
                add("sad", 1, f"f0var x{vr:.2f}")
            if rr <= 0.85:
                add("sad", 1, f"rate x{rr:.2f}")
            if tc["ellipsis"]:
                add("sad", 1, "text:...", audio=False)
        if ds >= 2.5 and dl <= 4:
            add("fearful", 1, f"f0{ds:+.1f}st")
            if f.tremor >= TREMOR_MIN:
                add("fearful", 1, f"tremor={f.tremor:.1f}")
            if rr >= 1.12:
                add("fearful", 1, f"rate x{rr:.2f}")
            if tc["fear"]:
                add("fearful", 1, "text:fear", audio=False)
        if vr >= 1.5 and f.end_rise >= 2.0 and (tc["q"] or tc["excl"]):
            add("surprised", 2, f"rise{f.end_rise:+.1f}st var x{vr:.2f}")
            add("surprised", 1, "text:?/!", audio=False)
        if f.tremor >= TREMOR_MIN and tc["cry"]:
            add("crying", 2, f"tremor={f.tremor:.1f}")
            add("crying", 1, "text:cry", audio=False)
            if dl <= -1.5 and ds <= 0.5:
                add("crying", 1, f"level{dl:+.0f}dB")
    ranked = sorted(pts.items(), key=lambda kv: -kv[1])
    (e1, p1), (e2, p2) = ranked[0], ranked[1]
    if p1 >= MIN_POINTS and aud[e1] >= MIN_AUDIO_CUES:
        if p1 - p2 < MARGIN:
            res.emotion, res.reason, res.evidence = UNCERTAIN, f"conflict:{e1}/{e2}", ev[e1] + ev[e2]
            res.delivery_style = STYLE[UNCERTAIN]
            return res
        res.emotion, res.evidence = e1, ev[e1]
        res.confidence = min(p1 / 6.0, 1.0)
        mag = {"shouting": max(dl, 0) / 14.0, "whispering": max(-dl, 0) / 14.0 + (1 - f.voiced_ratio) * 0.5, "happy": ds / 4.0, "sad": -ds / 4.0,
               "angry": dl / 8.0, "fearful": ds / 5.0, "surprised": f.end_rise / 5.0, "crying": f.tremor / 0.8}.get(e1, 0.0)
        res.intensity = float(min(max(mag, 0.15), 1.0))
        res.delivery_style = STYLE[e1]
        return res
    if p1 >= 2 and not have:
        res.reason = "no_baseline"
    elif p1 >= 2:
        res.reason = f"weak:{e1}"
    res.emotion, res.delivery_style = "neutral", STYLE["neutral"]
    return res


def analyze(pcm, segments, texts, speakers, baselines: dict | None = None, sr: int = SR) -> tuple[list[Result], dict]:
    """Butun video: segment xususiyatlari -> har spiker bazasi -> Result ro'yxati. -> (natijalar, {spiker: Baseline})."""
    feats = [features(pcm, s, e, t, sr) for (s, e, *_), t in zip(segments, texts)]
    bases: dict[str, Baseline] = {}
    for sp in sorted(set(speakers)):
        if baselines and sp in baselines and baselines[sp].usable():
            bases[sp] = baselines[sp]
        else:
            bases[sp] = baseline_of([f for f, s in zip(feats, speakers) if s == sp])
    return [classify(f, bases[sp]) for f, sp in zip(feats, speakers)], bases


def summary(results: list[Result]) -> dict:
    from collections import Counter
    c = Counter(r.emotion for r in results)
    return {"counts": dict(c), "uncertain": c.get(UNCERTAIN, 0), "non_neutral": sum(v for k, v in c.items() if k not in ("neutral", UNCERTAIN)),
            "calibrated": CALIBRATED, "segments": len(results)}
