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


def _character_aliases(scope, speakers, infos, spk_hz, timbres, embeds=None, durs=None, episode=0) -> dict:
    """Serial doirasida (series:<id>) har bir yorliqni doimiy personajga bog'laydi. Xato bo'lsa dublyaj to'xtamaydi."""
    if not scope.startswith("series:") or not scope[7:].isdigit():
        return {}
    try:
        import statistics
        import characters
        dfs: dict[str, list] = {}
        for sp, df in zip(speakers, timbres or []):
            if df:
                dfs.setdefault(sp, []).append(df)
        embs: dict[str, tuple[list, list]] = {}
        for i, (sp, em) in enumerate(zip(speakers, embeds or [])):
            if em is not None:
                embs.setdefault(sp, ([], []))[0].append(em)
                embs[sp][1].append((durs[i] if durs and i < len(durs) else 1.0))
        import speaker_embed
        prof = {sp: characters.Profile(info.gender, info.confidence, float(spk_hz.get(sp) or 0.0),
                                       float(statistics.median(dfs[sp])) if dfs.get(sp) else 0.0, info.seconds,
                                       speaker_embed.aggregate(*embs[sp]) if sp in embs else None)
                for sp, info in infos.items()}
        ids = characters.resolve(int(scope[7:]), prof, episode)
        return {sp: characters.key(cid) for sp, cid in ids.items()}
    except Exception as e:  # noqa: BLE001
        log.warning("personaj moslash ishlamadi (yorliqlar bilan davom): %s", type(e).__name__)
        return {}


def _sync_characters(scope, alias, plan):
    if not alias:
        return
    try:
        import characters
        mgr = tts.get_manager()
        for k, voice in plan.items():
            if not (k.startswith("c") and k[1:].isdigit()):
                continue
            b = mgr.bindings.get(scope, k)
            characters.sync_voice(int(k[1:]), voice.ref, b.gender if b else "neutral", b.confidence if b else 0.0,
                                  bool(b and b.source == "admin"))
    except Exception as e:  # noqa: BLE001
        log.warning("personaj ovozini yozib bo'lmadi: %s", type(e).__name__)


def synthesize(texts, genders, speakers, spk_hz, hints, speech_durs, target, wd: Path, scope: str = "", timbres=None, embeds=None, episode=0):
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
    alias = _character_aliases(scope, speakers, infos, spk_hz, timbres, embeds, speech_durs, episode)      # yorliq -> doimiy personaj kaliti (c<id>)
    if alias:
        lines = [tts.ScriptLine(l.index, l.text, alias.get(l.speaker, l.speaker), l.duration, l.params) for l in lines]
        infos = {alias.get(sp, sp): info for sp, info in infos.items()}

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
    _sync_characters(scope, alias, res.plan)
    log.info("TTS reja: %s | fallback=%d xato=%d/%d", {s: v.ref for s, v in res.plan.items()},
             res.fallbacks, res.failed, len(lines))
    for n in res.notes:
        log.info("TTS: %s", n)
    if lines and all(paths[l.index] is None for l in lines):
        raise RuntimeError("Barcha TTS provayderlari ishlamadi")
    return paths
