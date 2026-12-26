"""v6.16 — STT (ovoz) + ichki subtitr + OCR subtitr birlashtirish (fusion). Faqat sof Python (testlanadigan), tarmoq/kalit yo'q.

USTUVORLIK: 1) ISHONCHLI STT  2) ichki (embedded) subtitr  3) OCR subtitr  4) hech biri ishonchli emas -> segment XATO deb belgilanadi (dublyaj qilinmaydi, QA to'xtatadi).
QOIDALAR
 * Subtitr cue'lari bo'lmasa fusion = IDENTIK (STT segmentlari o'zgarmaydi) — eski xulq-atvor buzilmaydi.
 * Vaqt bo'yicha mos kelgan (kesishma >= 40 % qisqaroq davomiylikdan) juftlar: bir xil dialog IKKI marta tarjima qilinmaydi (cue "iste'mol qilinadi").
 * Til bir xil (STT va cue): matn o'xshashligi >= SIM_OK -> tasdiqlangan (matn STT'niki). Past bo'lsa: STT ishonchli (>= REL_OK) bo'lsa STT, lekin o'xshashlik < SIM_CONFLICT va cue ichki subtitr bo'lsa
   ikki ishonchli manba zid -> 'conflict' (majburan tanlanmaydi, xato deb belgilanadi). STT ishonchsiz bo'lsa — cue (ichki yoki ishonchli OCR).
 * Tillar har xil: matnlarni solishtirib bo'lmaydi — faqat vaqt bo'yicha tasdiq; matn STT'niki.
 * Juftlanmagan cue: yangi segment. OCR cue ishonchi < OCR_MIN bo'lsa: shu vaqtda nutq (VAD) bor bo'lsa 'unreliable' (xato), bo'lmasa shovqin sifatida tashlanadi (hisobotda sanaladi).
 * Ichki subtitr vaqtlari STT bilan global siljish (±3 s) bo'yicha moslanadi, faqat aniq yaxshilanish bo'lsa.
Chegaralar a-priori (KALIBRLANMAGAN): REL_OK, SIM_OK, SIM_CONFLICT, OCR_MIN."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

REL_OK = 0.70
SIM_OK = 0.55
SIM_CONFLICT = 0.25
OCR_MIN = 0.70
EMBEDDED_CONF = 0.95
MATCH_FRAC = 0.40

_HALLU = re.compile(r"\b(thanks? for watching|subscribe|subtitles? by|amara\.org|please like|like and subscribe|translated by|www\.|\.com)\b", re.I)


@dataclass
class Fused:
    start: float
    end: float
    text: str
    source: str = "stt"            # stt | sub | ocr | stt+sub | stt+ocr
    conf: float = 0.0
    status: str = "ok"             # ok | conflict | unreliable
    note: str = ""
    alt: str = ""                  # zid bo'lsa ikkinchi manba matni (admin ko'rishi uchun)
    lang: str = ""


@dataclass
class FusionResult:
    segs: list = field(default_factory=list)
    report: dict = field(default_factory=dict)


def _norm(t: str) -> str:
    return re.sub(r"[\W_]+", " ", (t or "").casefold()).strip()


def similarity(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    ta, tb = set(a.split()), set(b.split())
    j = len(ta & tb) / max(len(ta | tb), 1)
    return max(r, j)


def stt_reliability(text: str, dur: float, lang: str = "") -> float:
    """STT matni ishonchliligi (0..1) — evristika (KALIBRLANMAGAN): uzunlik, belgi/soniya, takror, hallutsinatsiya iboralari, harfsizlik, til."""
    t = (text or "").strip()
    a = sum(ch.isalnum() for ch in t)
    if a < 2:
        return 0.1
    r = 0.85
    cps = a / max(dur, 0.2)
    if cps < 1.5 or cps > 30:
        r -= 0.3
    toks = _norm(t).split()
    if len(toks) >= 4 and len(set(toks)) <= max(1, len(toks) // 4):
        r -= 0.5                                       # "no no no no no" / takroriy hallutsinatsiya
    if _HALLU.search(t):
        r -= 0.5
    if a / max(len(t.replace(" ", "")), 1) < 0.6:
        r -= 0.3
    if lang == "und":
        r -= 0.2
    return max(0.0, min(1.0, r))


def _ov(a0, a1, b0, b1) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def estimate_offset(stt: list, cues: list, span: float = 3.0, step: float = 0.1) -> tuple[float, dict]:
    """Subtitr vaqtlarini STT bilan solishtirib global siljishni topadi. Faqat aniq yaxshilanishda (>=25 %) va yetarli ma'lumotda qo'llanadi."""
    if len(stt) < 3 or len(cues) < 3:
        return 0.0, {"applied": False, "why": "ma'lumot kam"}

    def score(off: float) -> float:
        tot = 0.0
        for s in stt:
            for c in cues:
                tot += _ov(s[0], s[1], c.start + off, c.end + off)
        return tot
    base = score(0.0)
    best_off, best = 0.0, base
    k = int(span / step)
    for i in range(-k, k + 1):
        off = round(i * step, 3)
        v = score(off)
        if v > best:
            best, best_off = v, off
    ok = best_off != 0.0 and best >= 1.25 * max(base, 0.05) and best >= 1.0
    return (best_off if ok else 0.0), {"applied": ok, "offset": best_off if ok else 0.0, "overlap_before": round(base, 2), "overlap_best": round(best, 2)}


def fuse(stt: list, cues: list, vad: list | None = None, *, ocr_min: float = OCR_MIN, lang_of=None, align: bool = True) -> FusionResult:
    """stt: [(start, end, text)]; cues: [subs.Cue] (source embedded|ocr; conf; lang); vad: [(s, e)] nutq oynalari (ixtiyoriy).
    lang_of(text)->kod (STT segment tili). Qaytaradi FusionResult(segs=[Fused] vaqt bo'yicha tartibda, report)."""
    lang_of = lang_of or (lambda t: "")
    rep = {"stt_in": len(stt), "cues_in": len(cues), "paired": 0, "agree": 0, "conflict": 0, "stt_kept_over_sub": 0, "sub_replaced_stt": 0, "cross_lang_confirmed": 0,
           "new_from_sub": 0, "new_from_ocr": 0, "ocr_rejected_noise": 0, "unreliable": 0, "stt_unreliable_flagged": 0, "offset": {"applied": False}}
    if not cues:
        segs = [Fused(float(a), float(b), str(t), "stt", stt_reliability(t, b - a), "ok") for a, b, t in stt]
        rep["identity"] = True
        return FusionResult(segs, rep)
    emb = [c for c in cues if c.source == "embedded"]
    if align and emb:
        off, info = estimate_offset(stt, emb)
        rep["offset"] = info
        if off:
            for c in emb:
                c.start, c.end = max(c.start + off, 0.0), max(c.end + off, 0.05)
    used: set[int] = set()
    out: list[Fused] = []
    S = [(float(a), float(b), str(t)) for a, b, t in stt]
    # juftlash: kesishma bo'yicha ochko'z (katta kesishma birinchi)
    pairs = []
    for i, (a, b, _t) in enumerate(S):
        for j, c in enumerate(cues):
            o = _ov(a, b, c.start, c.end)
            if o > 0 and o / max(min(b - a, c.end - c.start), 0.05) >= MATCH_FRAC:
                pairs.append((o, i, j))
    pairs.sort(reverse=True)
    stt_cue: dict[int, int] = {}
    for o, i, j in pairs:
        if i in stt_cue or j in used:
            continue
        stt_cue[i] = j
        used.add(j)
    for i, (a, b, t) in enumerate(S):
        rel = stt_reliability(t, b - a, lang_of(t))
        j = stt_cue.get(i)
        if j is None:
            f = Fused(a, b, t, "stt", rel, "ok")
            if rel < 0.3:
                f.status, f.note = "unreliable", "STT ishonchsiz (hallutsinatsiya/axlat belgilari), tasdiqlovchi subtitr yo'q"
                rep["stt_unreliable_flagged"] += 1
            out.append(f)
            continue
        c = cues[j]
        rep["paired"] += 1
        cl = (c.lang or "").lower()
        sl = (lang_of(t) or "").lower()
        cue_rel = EMBEDDED_CONF if c.source == "embedded" else min(c.conf, 0.95)
        if cl and sl and cl != "und" and sl != "und" and cl != sl:
            rep["cross_lang_confirmed"] += 1
            out.append(Fused(a, b, t, "stt+" + ("sub" if c.source == "embedded" else "ocr"), max(rel, cue_rel), "ok", f"til farqi ({sl}/{cl}): vaqt bo'yicha tasdiq, matn STT'niki"))
            continue
        sim = similarity(t, c.text)
        if sim >= SIM_OK:
            rep["agree"] += 1
            out.append(Fused(a, b, t, "stt+" + ("sub" if c.source == "embedded" else "ocr"), max(rel, cue_rel), "ok", f"tasdiqlandi (o'xshashlik {sim:.2f})"))
        elif rel >= REL_OK:
            if sim < SIM_CONFLICT and c.source == "embedded":
                rep["conflict"] += 1
                out.append(Fused(a, b, t, "stt", rel, "conflict", f"ovoz va ichki subtitr zid (o'xshashlik {sim:.2f}); majburan tanlanmadi", alt=c.text))
            else:
                rep["stt_kept_over_sub"] += 1
                out.append(Fused(a, b, t, "stt", rel, "ok", f"STT ishonchli, subtitr boshqacha (o'xshashlik {sim:.2f}) — STT saqlandi", alt=c.text))
        elif cue_rel >= REL_OK and (c.source == "embedded" or c.conf >= ocr_min):
            rep["sub_replaced_stt"] += 1
            out.append(Fused(c.start, c.end, c.text, "sub" if c.source == "embedded" else "ocr", cue_rel, "ok", f"STT ishonchsiz ({rel:.2f}) — subtitr ishlatildi", alt=t, lang=cl))
        else:
            rep["unreliable"] += 1
            out.append(Fused(a, b, t, "stt", max(rel, c.conf), "unreliable", f"STT ham ({rel:.2f}), subtitr ham ({cue_rel:.2f}) ishonchsiz", alt=c.text))
    # juftlanmagan cue'lar
    def speech_at(x0, x1) -> bool:
        return bool(vad) and any(_ov(x0, x1, v0, v1) > 0.2 for v0, v1 in vad)
    for j, c in enumerate(cues):
        if j in used:
            continue
        if c.source == "embedded":
            rep["new_from_sub"] += 1
            out.append(Fused(c.start, c.end, c.text, "sub", EMBEDDED_CONF, "ok", "ovoz topilmadi — ichki subtitr", lang=c.lang))
        elif c.conf >= ocr_min:
            rep["new_from_ocr"] += 1
            out.append(Fused(c.start, c.end, c.text, "ocr", c.conf, "ok", "ovoz topilmadi — OCR subtitr", lang=c.lang))
        elif speech_at(c.start, c.end):
            rep["unreliable"] += 1
            out.append(Fused(c.start, c.end, c.text, "ocr", c.conf, "unreliable", f"nutq bor, lekin OCR ishonchi past ({c.conf:.2f}) va STT matni yo'q"))
        else:
            rep["ocr_rejected_noise"] += 1
    out.sort(key=lambda f: (f.start, f.end))
    # takroriy (bir xil matn, ustma-ust) — bitta
    res: list[Fused] = []
    dup = 0
    for f in out:
        p = next((x for x in reversed(res[-5:]) if _norm(x.text) == _norm(f.text) and _ov(x.start, x.end, f.start, f.end) > 0), None)
        if p is not None:
            p.end = max(p.end, f.end)
            dup += 1
        else:
            res.append(f)
    rep["duplicates_merged"] = dup
    rep["segments_out"] = len(res)
    return FusionResult(res, rep)


def stt_coverage(stt: list, vad: list, pad: float = 0.3) -> float:
    """VAD nutq vaqtining qancha qismi STT segmentlari bilan qoplangan (0..1). VAD bo'sh bo'lsa 1.0 (nutq yo'q = qoplam to'liq)."""
    tot = sum(max(v1 - v0, 0.0) for v0, v1 in vad)
    if tot <= 0:
        return 1.0
    cov = 0.0
    for v0, v1 in vad:
        cov += min(max(v1 - v0, 0.0), sum(_ov(v0, v1, a - pad, b + pad) for a, b, _t in stt))
    return min(1.0, cov / tot)
