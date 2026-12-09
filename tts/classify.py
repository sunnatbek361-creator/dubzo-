"""Personaj ovozining TEMBR toifasini taxminiy baholash.

Muhim: bu F0 (asosiy ton balandligi) va matn belgilariga asoslangan TAXMINIY tasnif.
U odamning biologik jinsini aniqlamaydi — faqat qaysi tayyor TTS ovozi (erkakcha/ayolcha/neytral) mos kelishini tanlaydi.
Ishonchlilik past bo'lsa neytral ovoz yoki admin tanlovi ishlatiladi.
"""
from __future__ import annotations

from .models import SpeakerInfo


def build_speaker_infos(speakers: list[str], genders: list[str], hints: list, durations: list[float]) -> dict[str, SpeakerInfo]:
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
        out[sp] = SpeakerInfo(gender=g if g in ("male", "female") else "neutral",
                              confidence=round(conf, 3),
                              seconds=sum(durations[i] for i in idxs))
    return out
