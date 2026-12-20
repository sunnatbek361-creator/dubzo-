"""v6.10 — OVOZ TANLASH SIYOSATI (tasniflashdan ALOHIDA modul). Tasnif (gendercls) faqat verdict beradi; qaysi ovoz toifasi mos
kelishini shu yerda hal qilinadi.
Qoidalar:
  * verdict male/female  -> [shu jins, neytral]; QARAMA-QARSHI jins HECH QACHON.
  * verdict uncertain    -> faqat [neytral] (tts_uncertain_policy=neutral_only, standart). Neytral ovoz yo'q bo'lsa spiker dublyaj
                            QILINMAYDI va hisobotda sababi yoziladi (noto'g'ri jinsli ovoz tanlanmaydi). allow_any — admin ixtiyoriy xavfi.
  * verdict '' (hisoblanmagan; eski yo'l/legacy) -> v6.9 xatti-harakati (orqaga moslik).
  * Tasdiqlangan bog'lama (source admin|auto_verified|locked) avtomatik almashtirilmaydi — manba ovozi o'zgarsa ham (v6.11); zaxira faqat bir xil jinsda."""
from __future__ import annotations

NEUTRAL_ONLY, ALLOW_ANY = "neutral_only", "allow_any"
CONFIRMED_SOURCES = ("admin", "auto_verified", "locked")
OPPOSITE = {"male": "female", "female": "male"}


def preferences(info, min_conf: float, neutral_first: bool, uncertain_policy: str = NEUTRAL_ONLY) -> list[str]:
    v = getattr(info, "verdict", "") or ""
    if v == "male" or v == "female":
        return [v, "neutral"]
    if v == "uncertain":
        return ["neutral", "male", "female"] if uncertain_policy == ALLOW_ANY else ["neutral"]
    # legacy (v6.9)
    g = info.gender if info.gender in ("male", "female") else None
    if g and (info.confidence >= min_conf or not neutral_first):
        return [g, "neutral"]
    if g:
        return ["neutral", g]
    return ["neutral", "male", "female"]


def is_confirmed(binding) -> bool:
    return bool(binding and getattr(binding, "source", "") in CONFIRMED_SOURCES)


def fallback_ok(voice_gender: str, bound_gender: str | None, info) -> bool:
    """Tasdiqlangan ovoz mavjud bo'lmaganda zaxira ovoz mosligi: bog'langan ovoz jinsi (gendered bo'lsa) bilan bir xil bo'lishi shart."""
    if bound_gender in ("male", "female"):
        return voice_gender == bound_gender
    v = getattr(info, "verdict", "") or ""
    if v in ("male", "female"):
        return voice_gender != OPPOSITE[v]
    if v == "uncertain":
        return voice_gender == "neutral"
    return True


def binding_source(info, voice_gender: str) -> str:
    """Yangi avtomatik bog'lama manbasi: ishonchli verdict (male/female) va ovoz shu jinsda -> 'auto_verified', aks holda 'auto'."""
    v = getattr(info, "verdict", "") or ""
    return "auto_verified" if v in ("male", "female") and voice_gender == v else "auto"


def gender_conflict(info, voice_gender: str) -> bool:
    v = getattr(info, "verdict", "") or ""
    return v in ("male", "female") and voice_gender == OPPOSITE[v]
