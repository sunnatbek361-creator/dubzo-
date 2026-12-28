"""v6.14 — emotsiyani TTS boshqaruviga aylantirish. OVOZ IDENTIFIKATORI (voice_id) HECH QACHON o'zgarmaydi: emotsiya faqat qator parametrlarini
(Edge: rate/pitch; ElevenLabs: stability/style) CHEGARALANGAN miqdorda siljitadi. Provayder qo'llamasa — qo'llanmaydi va hisobotda ochiq ko'rsatiladi.

Imkoniyatlar (kodda tekshirilgan; real jonli sinov YO'Q):
  edge        rate, pitch (SSML uslub/volume YO'Q — edge-tts shuni qo'llamaydi)       -> qo'llaniladi
  elevenlabs  voice_settings.stability/style (provayder parametri el_*)               -> qo'llaniladi (mock HTTP bilan sinalgan, jonli emas)
  voicelab    faqat speed (u tezlikni sig'dirish uchun ishlatiladi)                    -> emotsiya QO'LLANMAYDI
  gapi        uslub akkaunt darajasida (qator darajasida emas)                         -> emotsiya QO'LLANMAYDI
Pauza/urg'u: matn o'zgartirilmaydi (mavjud tinish belgilari saqlanadi) — alohida pauza boshqaruvi YO'Q.
Chegaralar TAXMINIY, tinglash orqali kalibrlanmagan."""
from __future__ import annotations

import re

CAPS = {
    "edge": {"rate": True, "pitch": True, "style": False, "note": "rate/pitch qo'llanadi"},
    "elevenlabs": {"stability": True, "style": True, "note": "voice_settings.stability/style qo'llanadi"},
    "voicelab": {"note": "emotsiya boshqaruvi yo'q (faqat speed — tezlikni moslash uchun)"},
    "gapi": {"note": "uslub akkaunt darajasida; qator darajasida emotsiya yo'q"},
}
# emotsiya -> (rate %, pitch Hz, stability delta, style delta) intensivlik 1.0 da
TABLE = {
    "neutral": (0, 0, 0.0, 0.0), "happy": (6, 4, -0.08, 0.15), "sad": (-8, -3, 0.05, 0.10), "angry": (6, 1, -0.10, 0.20),
    "fearful": (8, 5, -0.10, 0.15), "surprised": (2, 5, -0.08, 0.15), "whispering": (-6, -2, 0.10, 0.0),
    "shouting": (2, 3, -0.10, 0.25), "crying": (-10, -2, -0.12, 0.20),
}
MAX_RATE_PCT = 12            # xavfsizlik chegarasi: personaj ovoz xarakteri saqlansin (admin: /set emotion_max_rate)
MAX_PITCH_HZ = 8
MIN_CONF = 0.5               # dalil bali shundan past bo'lsa — emotsiya qo'llanmaydi
_RATE = re.compile(r"^([+-]?\d+)%$")
_HZ = re.compile(r"^([+-]?\d+)Hz$")


def _int(s, rx, d=0):
    m = rx.match(str(s or "").strip())
    return int(m.group(1)) if m else d


def family_caps(family: str) -> dict:
    return CAPS.get(family, {"note": "noma'lum provayder: emotsiya qo'llanmaydi"})


def applies(res: dict | object, min_conf: float = MIN_CONF) -> bool:
    e = getattr(res, "emotion", None) if not isinstance(res, dict) else res.get("emotion")
    c = getattr(res, "confidence", 0.0) if not isinstance(res, dict) else res.get("confidence", 0.0)
    return e in TABLE and e != "neutral" and c >= min_conf


def deltas(res, max_rate: int = MAX_RATE_PCT, max_pitch: int = MAX_PITCH_HZ) -> dict:
    """{'rate': %, 'pitch': Hz, 'stability': d, 'style': d} — intensivlikka proporsional, chegaralangan."""
    if not applies(res):
        return {"rate": 0, "pitch": 0, "stability": 0.0, "style": 0.0}
    e = res.emotion
    k = max(0.3, min(float(res.intensity), 1.0))
    r, p, st, sy = TABLE[e]
    return {"rate": int(max(-max_rate, min(max_rate, round(r * k)))), "pitch": int(max(-max_pitch, min(max_pitch, round(p * k)))),
            "stability": round(st * k, 3), "style": round(sy * k, 3)}


def line_params(res, base_rate: str = "+0%", base_pitch: str = "+0Hz", max_rate: int = MAX_RATE_PCT, max_pitch: int = MAX_PITCH_HZ) -> dict:
    """Edge qatori uchun {'rate','pitch'} (+ El*). Bazaviy (tezlikni moslash/personaj balandligi) ustiga FAQAT chegaralangan siljish qo'shiladi."""
    d = deltas(res, max_rate, max_pitch)
    if not any((d["rate"], d["pitch"], d["stability"], d["style"])):
        return {}
    rate = max(-50, min(100, _int(base_rate, _RATE) + d["rate"]))
    pitch = max(-50, min(50, _int(base_pitch, _HZ) + d["pitch"]))
    return {"rate": f"{rate:+d}%", "pitch": f"{pitch:+d}Hz", "el_stability_d": d["stability"], "el_style_d": d["style"]}


def eleven_settings(params: dict, is_v3: bool) -> dict:
    """ElevenLabs voice_settings: standart (0.5/0.45, style 0.2) + emotsiya siljishi, [0.25..0.75] / [0..0.6] ga qisilgan."""
    st = (0.5 if is_v3 else 0.45) + float(params.get("el_stability_d", 0) or 0)
    sy = 0.2 + float(params.get("el_style_d", 0) or 0)
    return {"stability": round(max(0.25, min(0.75, st)), 3), "similarity_boost": 0.8, "style": round(max(0.0, min(0.6, sy)), 3), "use_speaker_boost": True}


def report_lines(results: list, speakers: list[str], families: set[str]) -> list[str]:
    """Admin hisoboti: nima aniqlandi, qaysi provayderda qo'llanishi mumkin/mumkin emas."""
    from collections import Counter
    c = Counter(r.emotion for r in results)
    out = ["🎭 Emotsiya: " + (", ".join(f"{k}={v}" for k, v in sorted(c.items())) or "—") + " (chegaralar kalibrlanmagan)"]
    for fam in sorted(families):
        out.append(f"  {fam}: {family_caps(fam)['note']}")
    return out
