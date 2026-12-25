"""Personaj ovozining TEMBR toifasini taxminiy baholash.

Muhim: bu F0 (asosiy ton balandligi) va matn belgilariga asoslangan TAXMINIY tasnif.
U odamning biologik jinsini aniqlamaydi — faqat qaysi tayyor TTS ovozi (erkakcha/ayolcha/neytral) mos kelishini tanlaydi.
Ishonchlilik past bo'lsa neytral ovoz yoki admin tanlovi ishlatiladi.
"""
from __future__ import annotations

from .models import SpeakerInfo


def build_speaker_infos(speakers: list[str], genders: list[str], hints: list, durations: list[float],
                        timbres: list | None = None, verdicts: dict | None = None) -> dict[str, SpeakerInfo]:
    """speakers/genders/hints/durations — satrlar bo'yicha parallel ro'yxatlar.
    hints[i] = (gender|None, f0_hz|None, confident:bool, rms)  (voice_gender.analyze_speaker natijasi)."""
    from voice_gender import _acoustic, adaptive_threshold      # loyihadagi mavjud F0 mantig'i

    T = adaptive_threshold([h[1] for h in hints if h[1] and h[2]])
    by: dict[str, list[int]] = {}
    for i, s in enumerate(speakers):
        by.setdefault(s, []).append(i)
    out: dict[str, SpeakerInfo] = {}
    for sp, idxs in by.items():
        g = genders[idxs[0]]
        agree = total = 0
        for i in idxs:
            ag, strength = _acoustic(hints[i][1], hints[i][2], T)
            if ag:
                total += strength
                if ag == g:
                    agree += strength
        # akustik dalil yo'q (faqat matn/LLM) -> past ishonch; kam dalil -> kamaytirilgan ishonch
        conf = 0.25 if total == 0 else (agree / total) * min(1.0, total / 6.0)
        g, conf = refine_by_timbre(g, conf, [hints[i][1] for i in idxs], [timbres[i] for i in idxs] if timbres else [])
        verdict, reasons = "", ()
        try:                                  # v6.9: MALE/FEMALE/UNCERTAIN hukmi (F0+tembr+prosodiya); yorliqni faqat aniq ziddiyatda neytrallaydi
            import voicecls
            v = voicecls.classify_hints([hints[i] for i in idxs], [timbres[i] for i in idxs] if timbres else None,
                                        [durations[i] for i in idxs])
            reasons = tuple(v.reasons)         # v6.9 annotatsiya; `verdict` maydoni faqat v6.10 gendercls natijasidan to'ldiriladi
            if v.label == voicecls.UNCERTAIN and g in ("male", "female") and conf < 0.6 and \
                    {"timbre_child", "very_high_f0_child_or_falsetto", "f0_timbre_conflict"} & set(v.reasons):
                g, conf = "neutral", min(conf, 0.35)
        except Exception:  # noqa: BLE001  (yangi tasnif xato bersa eski natija saqlanadi)
            pass
        vd = (verdicts or {}).get(sp)
        pending = False
        if vd is not None:
            # v6.10 ZERO-GUESS: jins faqat gendercls verdicti (yoki admin) dan. Taxminiy (F0/LLM/matn) jins ovozga o'tmaydi.
            verdict = vd.label
            g = vd.label if vd.label in ("male", "female") else "neutral"
            conf = float(vd.confidence) if vd.confidence is not None else (0.5 if g != "neutral" else 0.0)
            reasons = tuple(vd.reasons) + ((f"mode:{vd.mode}",) if vd.mode else ())
            pending = vd.label == "uncertain" and any("insufficient" in r or "no_segments" in r for r in vd.reasons)
        out[sp] = SpeakerInfo(gender=g if g in ("male", "female") else "neutral",
                              confidence=round(conf, 3),
                              seconds=sum(durations[i] for i in idxs), verdict=verdict, reasons=reasons, pending=False)
    return out


def refine_by_timbre(g: str, conf: float, f0s: list, dfs: list) -> tuple[str, float]:
    """Spektral tembr (formant masofasi) bilan F0 qarorini tuzatish. Qoidalar (konservativ):
    - tembr bola ovozini ko'rsatsa -> neytral ovoz (bolani erkak/ayol deb belgilamaymiz);
    - F0 noaniq zonada (150-215 Hz yoki >=250 Hz) tembr F0 bilan QARAMA-QARSHI bo'lsa -> neytral, past ishonch;
    - tembr F0 bilan mos bo'lsa -> ishonch biroz oshadi (baland erkak ovozi to'g'ri qoladi)."""
    from voice_gender import timbre_label
    labs = [timbre_label(d) for d in dfs if d]
    labs = [x for x in labs if x]
    hz = sorted(h for h in f0s if h)
    if g not in ("male", "female") or not any(dfs):
        return g, conf
    # Juda baland F0 (>=270 Hz) da LPC formantlari uyg'unlikka (garmonikaga) ilashadi — tembr ishonchsiz; tembr erkak
    # demasa bu bola/juda baland ovoz: neytral ovoz tanlanadi.
    if hz and hz[len(hz) // 2] >= 270.0 and "male" not in labs:
        return "neutral", min(conf, 0.35)
    if not labs:
        return g, conf
    top = max(set(labs), key=labs.count)
    share = labs.count(top) / len(labs)
    if len(labs) < 2 or share < 0.6:
        return g, conf
    med = hz[len(hz) // 2] if hz else 0.0
    ambiguous = 150.0 <= med <= 215.0 or med >= 250.0
    if top == "child":
        return "neutral", min(conf, 0.35)
    if top == g:
        return g, round(min(1.0, conf + 0.15), 3)
    if ambiguous:
        return "neutral", min(conf, 0.35)
    return g, round(conf * 0.8, 3)
