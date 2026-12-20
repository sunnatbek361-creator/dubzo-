"""v6.9 — spiker klasterlash (diarizatsiya) mantiqi: bir nechta mustaqil belgi (F0 + formant + MFCC izi) birgalikda.

Bu NEYRON diarizatsiya emas (torch yo'q). Segment -> spiker yorlig'i (0,1,2,...) yoki "UNCERTAIN".
Qoidalar:
  * F0 yolg'iz birlashtirmaydi: birlashtirish uchun F0 dan tashqari kamida bitta mustaqil belgi (formant yoki MFCC izi) MOS bo'lishi shart;
    mavjud belgilardan birortasi veto qilsa (chegaradan katta farq) birlashtirilmaydi.
  * Bir nechta klaster deyarli teng nomzod bo'lsa (margin kichik) segment UNCERTAIN — o'zboshimchalik bilan birlashtirilmaydi.
  * Dalil yetarli bo'lmagan segment (F0 yo'q / juda qisqa) UNCERTAIN, klaster yaratmaydi va klasterga qo'shilmaydi.
Chegaralar sintetik va real-audio tajribalardan konservativ tanlangan; real kino aniqligi O'LCHANMAGAN (scripts/eval_gender.py shu uchun).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

UNCERTAIN = "UNCERTAIN"
F0_ST_MAX = 1.5        # bir spiker segment medianalari orasidagi maks. farq (yarim ton). Qat'iy: noto'g'ri birlashtirishdan ko'ra ortiqcha bo'lish xavfsizroq (admin personajlarni qo'lda birlashtiradi)
DF_LOG_MAX = 0.07      # formant masofasi nisbiy farqi (log)
EMB_MAX = 1.5          # speaker_embed.EMB_MAX bilan bir xil (veto)
MARGIN = 0.20          # ikkinchi nomzod bilan farq shundan kichik bo'lsa -> UNCERTAIN
MIN_SEC = 1.0          # v6.10: qisqa gaplar (<1.0 s) rad etiladi (ishonchli iz yo'q)
CONFIRM_SEC = 4.0      # klaster 'confirmed' bo'lishi uchun jami nutq (s) va >=2 segment


@dataclass
class Seg:
    f0: float | None
    sec: float
    df: float | None = None
    emb: object = None
    ok: bool = True               # v6.10: sifat/overlap/qisqalik darvozasidan o'tdimi (False -> UNCERTAIN)
    reason: str = ""


@dataclass
class _Cl:
    f0: float
    sec: float
    df: float | None
    emb: object
    members: list = field(default_factory=list)


def _agg_emb(a, wa, b, wb):
    if a is None or b is None:
        return a if a is not None else b
    import speaker_embed
    return speaker_embed.aggregate([a, b], [wa, wb])


def pair_cost(s: Seg, c: _Cl) -> tuple[float | None, list]:
    """(xarajat 0..1+ yoki None=veto/mos emas, ishlatilgan belgilar). Xarajat — mavjud belgilar bo'yicha o'rtacha d/chegara."""
    import speaker_embed
    used, parts = [], []
    d0 = abs(12.0 * math.log2(s.f0 / c.f0))
    if d0 > F0_ST_MAX:
        return None, used
    used.append("f0")
    parts.append(d0 / F0_ST_MAX)
    indep = 0
    if s.df and c.df:
        d1 = abs(math.log(s.df / c.df))
        if d1 > DF_LOG_MAX:
            return None, used
        used.append("df")
        parts.append(d1 / DF_LOG_MAX)
        indep += 1
    ed = speaker_embed.distance(s.emb, c.emb) if (s.emb is not None and c.emb is not None) else None
    if ed is not None:
        if ed > EMB_MAX:
            return None, used
        used.append("emb")
        parts.append(ed / EMB_MAX)
        indep += 1
    if indep == 0:
        return None, used                       # faqat F0 — birlashtirmaymiz
    return sum(parts) / len(parts), used


def cluster(segs: list[Seg]) -> dict:
    """-> {"labels": [int|"UNCERTAIN"], "n": klasterlar soni, "log": [...]}. Vaqt tartibida onlayn tayinlash."""
    labels: list = []
    cls: list[_Cl] = []
    log: list = []
    for i, s in enumerate(segs):
        if not s.ok:
            labels.append(UNCERTAIN)
            log.append((i, "rejected:" + (s.reason or "quality")))
            continue
        if not s.f0 or s.sec < MIN_SEC:
            labels.append(UNCERTAIN)
            log.append((i, "weak_evidence"))
            continue
        cands = []
        for ci, c in enumerate(cls):
            cost, used = pair_cost(s, c)
            if cost is not None:
                cands.append((cost, ci))
        cands.sort()
        if not cands:
            # mos klaster yo'q. Lekin F0-yaqin klaster mavjud bo'lib, faqat belgi yetishmasligi tufayli rad etilgan bo'lsa,
            # yangi spiker ochish ham xavfli (ortiqcha bo'linish) — bu holda ham yangi klaster ochamiz, ammo admin ko'rib chiqishi uchun log.
            cls.append(_Cl(s.f0, s.sec, s.df, s.emb, [i]))
            labels.append(len(cls) - 1)
            log.append((i, "new"))
            continue
        if len(cands) > 1 and cands[1][0] - cands[0][0] < MARGIN:
            labels.append(UNCERTAIN)
            log.append((i, f"ambiguous:{cands[0][1]}~{cands[1][1]}"))
            continue
        ci = cands[0][1]
        c = cls[ci]
        tot = c.sec + s.sec
        c.f0 = math.exp((math.log(c.f0) * c.sec + math.log(s.f0) * s.sec) / tot)
        if s.df and c.df:
            c.df = (c.df * c.sec + s.df * s.sec) / tot
        elif s.df:
            c.df = s.df
        c.emb = _agg_emb(c.emb, c.sec, s.emb, s.sec)
        c.sec = tot
        c.members.append(i)
        labels.append(ci)
        log.append((i, f"join:{ci}"))
    try:
        import embedder
        be = embedder.backend_info()
    except Exception:  # noqa: BLE001
        be = {"name": "mfcc_stat", "neural": False, "status": "fallback", "reason": "embedder yo'q"}
    status = ["confirmed" if (c.sec >= CONFIRM_SEC and len(c.members) >= 2) else "tentative" for c in cls]
    return {"labels": labels, "n": len(cls), "log": log, "backend": be["name"], "neural": bool(be["neural"]),
            # neyron embeddingsiz bir xil jinsdagi spikerlarni ajratish ISHONCHSIZ: klasterlar faqat taklif (separation_reliable=False)
            "separation_reliable": bool(be["neural"]), "cluster_status": status,
            "warning": "" if be["neural"] else "neyron embedding yo'q: bir xil jinsdagi spikerlarni ajratish ishonchsiz (fallback mfcc_stat)"}


def score(truth: list, labels: list) -> dict:
    """Haqiqiy spiker id lari bilan solishtirish: qamrov (UNCERTAIN bo'lmagan ulush), toza (purity), ortiqcha birlashtirish
    (bir klasterda >1 haqiqiy spiker) va ortiqcha bo'linish (bir spiker >1 klaster)."""
    dec = [(t, l) for t, l in zip(truth, labels) if l != UNCERTAIN]
    cov = len(dec) / max(1, len(labels))
    by_cl: dict = {}
    by_sp: dict = {}
    for t, l in dec:
        by_cl.setdefault(l, []).append(t)
        by_sp.setdefault(t, set()).add(l)
    pure = sum(max(v.count(x) for x in set(v)) for v in by_cl.values()) / max(1, len(dec))
    merged = sum(1 for v in by_cl.values() if len(set(v)) > 1)
    split = sum(1 for v in by_sp.values() if len(v) > 1)
    return {"coverage": round(cov, 3), "purity": round(pure, 3), "clusters": len(by_cl), "true_speakers": len(set(truth)),
            "mixed_clusters": merged, "split_speakers": split}


def seg_from_pcm(pcm, start: float, end: float) -> Seg:
    """pcm (8 kHz int16) segmentidan diarizatsiya belgisi: sifat darvozasi (SNR/clipping/overlap/qisqa) + F0 + formant + embedding.
    Darvozadan o'tmasa Seg.ok=False (UNCERTAIN)."""
    import embedder
    import gendercls
    f, q, why = gendercls.segment_features(pcm, start, end)
    sec = end - start
    if f is None:
        return Seg(None, sec, None, None, ok=False, reason=",".join(why))
    emb, _ = embedder.embed(pcm, start, end)
    return Seg(f.get("f0_med"), sec, f.get("df"), emb, ok=not why, reason=",".join(why))
