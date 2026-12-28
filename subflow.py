"""v6.16 — subtitr zaxirasini dublyaj konveyeriga ulash (yupqa yelim; mantiq subs.py / subocr.py / subfusion.py da).

Rejim (`sub_mode`): off | fallback (STANDART: subtitr faqat STT bo'sh/qoplami past/ishonchsiz bo'lsa ishlatiladi) | fuse (har doim ichki subtitr bilan birlashtiradi).
OCR (`sub_ocr`=auto|off) FAQAT ichki subtitr topilmaganda VA ovoz yetarli emasligi sababli zaxira kerak bo'lganda ishga tushadi; `sub_ocr_budget_s` bilan chegaralangan.
Subtitr topilmasa natija = STT segmentlari O'ZGARMAGAN (eski xulq-atvor). Kalit/tarmoq ishlatilmaydi.
"""
from __future__ import annotations

import logging
import time

import subfusion

log = logging.getLogger("subflow")

MIN_COVERAGE = 0.5        # STT VAD nutqining kamida shu qismini qoplamasa — zaxira (a-priori, kalibrlanmagan)
MIN_RELIABILITY = 0.3
MIN_VAD_SPEECH_S = 3.0


_VOW = set("aeiouyAEIOUY")


def plausible_ocr(text: str, conf: float) -> bool:
    """OCR axlatini (sahnadagi yozuv/shovqin: "ben f ha", "ows", "LZ at") subtitr deb qabul qilmaslik. Faqat lotin harfli matnga qo'llanadi.
    Qoida (a-priori, 5 real videoda qo'lda baholangan; KALIBRLANMAGAN): 1 harfli tokenlar e'tiborga olinmaydi; 'so'z' = >=3 harf + unli;
    >=2 so'z va ularning ulushi >= 60 %, yoki yagona so'z (>=4 harf yoki ishonch >= 0.90)."""
    letters = [ch for ch in text if ch.isalpha()]
    if not letters or sum(1 for ch in letters if ch.isascii()) / len(letters) < 0.8:
        return True
    toks = [t for t in ("".join(ch for ch in w if ch.isalnum() or ch == "'") for w in text.split()) if len(t) >= 2]
    if not toks:
        return False
    words = [t for t in toks if t.isalpha() or t.replace("'", "").isalpha()]
    good = [t for t in words if len(t.replace("'", "")) >= 3 and any(c in _VOW for c in t)]
    if len(good) >= 2:
        return len(good) / len(toks) >= 0.6
    if len(good) == 1 and len(toks) == 1:
        return len(good[0]) >= 4 or conf >= 0.90
    return False


def need_fallback(stt: list, vad: list) -> tuple[bool, str]:
    """STT yetarlimi? (True, sabab) = zaxira kerak."""
    if not stt:
        return True, "STT nutq topmadi"
    speech = sum(max(b - a, 0.0) for a, b in (vad or []))
    cov = subfusion.stt_coverage(stt, vad or [])
    if speech >= MIN_VAD_SPEECH_S and cov < MIN_COVERAGE:
        return True, f"STT qoplami past ({cov:.0%} nutq vaqti)"
    rel = [subfusion.stt_reliability(t, max(b - a, 0.2)) for a, b, t in stt]
    if rel and sum(rel) / len(rel) < MIN_RELIABILITY:
        return True, "STT matni ishonchsiz (o'rtacha ishonch past)"
    return False, ""


def run(video: str, wd, v_start: float, stt: list, vad: list, target: str, get, *, lang_of=None, no_audio: bool = False) -> tuple[list, list | None, dict]:
    """Qaytaradi (segmentlar [(s,e,text)], fused ro'yxati yoki None, meta). `get(key, default)` — sozlama o'quvchi.
    Subtitr topilmasa yoki kerak bo'lmasa: (stt, None, meta) — STT segmentlari o'zgarmaydi."""
    meta = {"mode": str(get("sub_mode", "fallback") or "fallback").lower(), "engaged": False, "seconds": {}}
    mode = meta["mode"]
    if mode == "off":
        return stt, None, meta
    fb, why = (True, "videoda ovoz treki yo'q") if no_audio else need_fallback(stt, vad)
    meta["stt_insufficient"], meta["reason"] = fb, why
    if not fb and mode != "fuse":
        return stt, None, meta
    import subs
    cues: list = []
    t0 = time.perf_counter()
    try:
        rd = subs.read_all(video, str(wd), v_start=v_start)
        sel, reasons = subs.choose_stream(rd["streams"], rd["cues"], target=target, prefer=("en",))
        meta["streams"] = [{"idx": s.sub_idx, "codec": s.codec, "lang": s.lang, "status": s.status, "cues": s.n_cues, "why": reasons.get(s.sub_idx, "")} for s in rd["streams"]]
        if sel is not None:
            cues = list(rd["cues"][sel])
            meta["selected_stream"] = sel
            if cues and cues[0].lang == target:           # maqsad tilida subtitr: tarjima kerak emas, bu yerda foydalanilmaydi (ochiq qayd)
                meta["note_target_lang_stream"] = True
                cues = []
    except Exception:  # noqa: BLE001
        log.warning("ichki subtitr o'qilmadi", exc_info=True)
        meta["streams_error"] = True
    meta["seconds"]["embedded"] = round(time.perf_counter() - t0, 3)
    if not cues and fb and str(get("sub_ocr", "auto")).lower() != "off":
        try:
            import subocr
            t1 = time.perf_counter()
            r = subocr.read_video(video, langs=str(get("sub_ocr_langs", "eng") or "eng"), budget_s=float(get("sub_ocr_budget_s", 90) or 90))
            meta["seconds"]["ocr"] = round(time.perf_counter() - t1, 3)
            meta["ocr"] = {"cues": len(r.cues), "rejected": r.rejected, "runs": r.runs, "note": r.note, "ocr_calls": r.ocr_calls}
            _all = list(r.cues)
            cues = [c for c in _all if plausible_ocr(c.text, c.conf)]
            meta["ocr"]["filtered_implausible"] = len(_all) - len(cues)
        except Exception:  # noqa: BLE001
            log.warning("OCR ishlamadi", exc_info=True)
            meta["ocr"] = {"error": True}
    if not cues:
        meta["result"] = "subtitr topilmadi — STT natijasi o'zgarmadi"
        return stt, None, meta
    t2 = time.perf_counter()
    # OCR cue'lari yuqorida so'z-o'xshashlik filtridan o'tgan (plausible_ocr) -> ishonch chegarasi 0.55 (subocr.min_conf) gacha tushiriladi; axlat filtrda to'xtaydi
    fr = subfusion.fuse(stt, cues, vad, lang_of=lang_of, ocr_min=0.55)
    meta["seconds"]["fuse"] = round(time.perf_counter() - t2, 3)
    meta["engaged"], meta["fusion"] = True, fr.report
    meta["result"] = "birlashtirildi"
    segs = [(f.start, f.end, f.text) for f in fr.segs]
    return segs, fr.segs, meta


def apply_to_ledger(ledger, fused: list | None, hints: dict | None = None, allowed: str = ""):
    """Har segmentga manba/holatni yozadi (ledger tartibi = fused tartibi). Zid/ishonchsiz segmentlar dublyaj qilinmaydi.
    Subtitrdan olingan segmentning tili subtitr oqimi/OCR tili bilan ma'lum: matndan aniqlash ishonchsiz (< 0.9) bo'lsa shu til qo'yiladi
    (qisqa/shovqinli OCR matni "uz"/"und" deb adashishi mumkin)."""
    if not fused:
        return
    import langs
    for i, (seg, f) in enumerate(zip(ledger.segs, fused)):
        seg.src_by, seg.src_status, seg.src_note, seg.src_alt = f.source, f.status, f.note, f.alt
        h = (hints or {}).get(i)
        if h and seg.kind == "dialog" and seg.src_lang != h and seg.lang_conf < 0.9 and langs.is_supported(h, allowed):
            seg.notes.append(f"lang:{seg.src_lang or 'und'}->{h} (subtitr/OCR tili)")
            seg.src_lang, seg.lang_status = h, "ok"


def lang_hints(fused: list | None, get) -> dict:
    """Subtitrdan olingan qisqa qatorlar ("Please!", "You two.") tilini matndan aniqlab bo'lmaydi -> UNCERTAIN_LANGUAGE bo'lib qolardi.
    Ularga subtitr oqimining tili (ichki) yoki OCR tili (sub_ocr_langs birinchisi) maslahat sifatida beriladi. Ledger baribir matnni o'zi tekshiradi."""
    if not fused:
        return {}
    import subs
    ocr_l = subs._iso1(str(get("sub_ocr_langs", "eng") or "eng").split("+")[0])
    out = {}
    for i, f in enumerate(fused):
        if "sub" in f.source or "ocr" in f.source:
            l = (f.lang or "") if "sub" in f.source else ocr_l
            if "+" not in f.source and l and l != "und":
                out[i] = l
    return out
