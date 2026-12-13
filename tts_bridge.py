"""Dublyaj konveyeri (cloud_dub) va TTSManager o'rtasidagi ko'prik.

engine_active() False bo'lsa (yangi kalitlar sozlanmagan yoki TTS_ENGINE=legacy) None qaytaradi —
cloud_dub eski yo'l bilan ishlayveradi. Hech qanday kalit bu yerda ko'rsatilmaydi.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import db
import tts
from pipeline import normalize_tts_text
from tts.classify import build_speaker_infos

log = logging.getLogger("tts.bridge")
LAST_REPORT = {"text": ""}      # faqat /tts paneli uchun (oxirgisi); ishning o'z hisoboti workdir/tts_report.txt da
REPORT_FILE = "tts_report.txt"


def read_report(workdir) -> str:
    """Ish (job) ning o'z hisoboti: parallel ishlar aralashib ketmasligi uchun faylda saqlanadi."""
    try:
        return (Path(workdir) / REPORT_FILE).read_text(encoding="utf-8")
    except OSError:
        return ""


def _write_report(wd, text: str):
    LAST_REPORT["text"] = text
    try:
        Path(wd).mkdir(parents=True, exist_ok=True)
        (Path(wd) / REPORT_FILE).write_text(text, encoding="utf-8")
    except OSError:
        pass
_G = {"male": "erkakcha", "female": "ayolcha", "neutral": "neytral"}


def build_report(lines, infos, plan, res, translator: str = "") -> str:
    """Admin uchun qisqa hisobot. Kalitlar yo'q; faqat provayder va ovoz nomlari."""
    from collections import Counter
    per = Counter()
    for l in lines:
        v = plan.get(l.speaker)
        per[v.provider if v else "ovozsiz"] += 1
    rows = ["🔊 Ovoz hisoboti (qaysi API gapirtirdi)"]
    for sp, v in plan.items():
        i = infos.get(sp)
        conf = f", ishonch {i.confidence:.2f}" if i else ""
        low = " ⚠️ taxminiy" if i and i.confidence < 0.6 else ""
        rows.append(f"• {sp} ({_G.get(i.gender, '?') if i else '?'}{conf}){low} → {v.provider} · {v.label or v.voice_id}")
    missing = [sp for sp in {l.speaker for l in lines} if sp not in plan]
    for sp in missing:
        rows.append(f"• {sp} → ovoz topilmadi")
    rows.append("Qatorlar: " + ", ".join(f"{p} {n}" for p, n in per.most_common()))
    if res.fallbacks or res.failed:
        rows.append(f"Zaxiraga o'tildi: {res.fallbacks} · muvaffaqiyatsiz qator: {res.failed}")
    if translator:
        rows.append(f"Tarjima: {translator}")
    return "\n".join(rows)


def synthesize(texts, genders, speakers, spk_hz, hints, speech_durs, target, wd: Path, scope: str = "", timbres=None):
    """Qatorlar bo'yicha audio yo'llari ro'yxati (None = ovoz yo'q) yoki None (eski yo'l ishlatilsin)."""
    if not tts.engine_active(db):
        _write_report(wd, "🔊 Ovoz: eski TTS yo'li (ElevenLabs/Edge) — yangi provayderlar sozlanmagan yoki TTS_ENGINE=legacy")
        return None
    import cloud_dub                                   # kech import: aylanma bog'liqlikdan qochish

    mgr = tts.get_manager()
    clean = [normalize_tts_text(t, target) for t in texts]
    pitch_map = cloud_dub._speaker_pitch_map(speakers, genders, spk_hz)
    rate_offs = cloud_dub._speaker_rate_offsets(speakers, genders)
    lines = []
    for i, (txt, sp) in enumerate(zip(clean, speakers)):
        if not any(ch.isalnum() for ch in txt):
            continue
        rate = cloud_dub._combine_rate(cloud_dub._adaptive_rate(txt, speech_durs[i]), rate_offs[sp])
        lines.append(tts.ScriptLine(i, txt, sp, speech_durs[i], {"rate": rate}))
    infos = build_speaker_infos(speakers, genders, hints, speech_durs, timbres)
    for sp, info in infos.items():
        info.params = {"pitch": pitch_map.get(sp, "+0Hz")}

    res = asyncio.run(mgr.synthesize_script(lines, infos, scope, Path(wd) / "tts", target))
    paths = [None] * len(texts)
    for l in lines:
        if l.index < len(res.paths):
            paths[l.index] = res.paths[l.index]
    import cloud_dub
    _write_report(wd, build_report(lines, infos, res.plan, res, cloud_dub.current_translator()))
    try:
        db.set_setting("last_tts_report", LAST_REPORT["text"])
    except Exception:
        pass
    log.info("TTS reja: %s | fallback=%d xato=%d/%d", {s: v.ref for s, v in res.plan.items()},
             res.fallbacks, res.failed, len(lines))
    for n in res.notes:
        log.info("TTS: %s", n)
    if lines and all(paths[l.index] is None for l in lines):
        raise RuntimeError("Barcha TTS provayderlari ishlamadi")
    return paths
