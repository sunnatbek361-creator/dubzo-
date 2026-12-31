"""v6.22 — GENDER IZOLYATSIYASI va OVOZ TAYINLASH VALIDATSIYASI.
Har bir personaj/spiker uchun ALOHIDA yozuv: character_id (`<video_id>:<spiker>`), gender (+ manba: admin|auto|uncertain), dub_voice_id, provider, TTS parametrlari.
Tekshiruvlar (sof funksiyalar, tarmoqsiz):
  * male/female hukmli spikerga QARAMA-QARSHI jinsli ovoz berilmagan (XATO);
  * admin tasdiqlagan jins ovoz jinsiga mos (XATO; neytral ovoz = ogohlantirish);
  * turli jinsli (male vs female) spikerlar BIR XIL ovozni ulashmagan (XATO);
  * bir xil jinsli spikerlar bitta ovozni ulashsa — ogohlantirish (ovoz puli yetmaganda);
  * UNCERTAIN spikerga jinsli ovoz berilgan bo'lsa — ogohlantirish;
  * dublyaj qilinadigan har bir spikerda ovoz bor (yo'q bo'lsa — ogohlantirish, sababi bilan).
Natija `<workdir>/voice_assignment.json` ga yoziladi (kalitlar/tokenlar YO'Q)."""
from __future__ import annotations

import json
from pathlib import Path

FILE = "voice_assignment.json"


def _vgender(v) -> str:
    return (getattr(v, "gender", "") or "neutral") if v is not None else ""


def build_records(video_id: str, infos: dict, plan: dict, lines=None, alias: dict | None = None, admin_applied: dict | None = None) -> dict:
    """infos: speaker->SpeakerInfo, plan: speaker->VoiceRef (haqiqiy tanlangan). -> {character_id: yozuv}"""
    rev = {v: k for k, v in (alias or {}).items()}
    per_sp_lines: dict[str, int] = {}
    for l in (lines or []):
        per_sp_lines[l.speaker] = per_sp_lines.get(l.speaker, 0) + 1
    out = {}
    for sp, info in infos.items():
        voice = (plan or {}).get(sp)
        label = rev.get(sp, sp)
        reasons = tuple(getattr(info, "reasons", ()) or ())
        verdict = getattr(info, "verdict", "") or ""
        admin = "mode:admin" in reasons or bool((admin_applied or {}).get(label) and (admin_applied or {}).get(label, {}).get("gender") in ("male", "female"))
        src = "admin" if admin else ("uncertain" if verdict in ("uncertain", "") and getattr(info, "gender", "neutral") == "neutral" else "auto")
        cid = f"{video_id or 'video'}:{sp}"
        out[cid] = {
            "character_id": cid, "speaker_id": label, "character_key": sp,
            "gender": verdict if verdict in ("male", "female") else (info.gender if info.gender in ("male", "female") and not verdict else "uncertain"),
            "gender_source": src, "gender_confidence": float(getattr(info, "confidence", 0.0) or 0.0),
            "dub_voice_id": getattr(voice, "voice_id", "") if voice is not None else "",
            "provider": getattr(voice, "provider", "") if voice is not None else "",
            "voice_gender": _vgender(voice),
            "tts_config": {k: str(v) for k, v in (getattr(info, "params", {}) or {}).items()},
            "lines": per_sp_lines.get(sp, 0), "seconds": round(float(getattr(info, "seconds", 0.0) or 0.0), 2),
        }
    return out


def validate(records: dict) -> dict:
    errors: list[str] = []
    warns: list[str] = []
    by_voice: dict[tuple, list[str]] = {}
    for cid, r in records.items():
        g, vg, vid = r["gender"], r["voice_gender"], r["dub_voice_id"]
        if r["lines"] and not vid:
            warns.append(f"{cid}: ovoz tayinlanmagan (dublyaj qilinmaydi)")
            continue
        if not vid:
            continue
        by_voice.setdefault((r["provider"], vid), []).append(cid)
        if g in ("male", "female"):
            opp = "female" if g == "male" else "male"
            if vg == opp:
                errors.append(f"{cid}: jins {g}, lekin ovoz {vg} ({r['provider']}:{vid})" + (" [ADMIN qarori buzildi]" if r["gender_source"] == "admin" else ""))
            elif vg == "neutral" and r["gender_source"] == "admin":
                warns.append(f"{cid}: admin jinsi {g}, ovoz neytral")
        elif g == "uncertain" and vg in ("male", "female"):
            warns.append(f"{cid}: jins aniqlanmagan, lekin ovoz {vg}")
    for (prov, vid), cids in by_voice.items():
        if len(cids) < 2:
            continue
        gs = {records[c]["gender"] for c in cids if records[c]["gender"] in ("male", "female")}
        if len(gs) > 1:
            errors.append(f"turli jinsli personajlar bir xil ovozda: {', '.join(cids)} ({prov}:{vid})")
        else:
            warns.append(f"bir xil jinsli personajlar bitta ovozni ulashgan: {', '.join(cids)}")
    if len(records) >= 2 and len({(r['provider'], r['dub_voice_id']) for r in records.values() if r["dub_voice_id"]}) == 1 \
            and len([1 for r in records.values() if r["dub_voice_id"]]) == len(records) \
            and len({r["gender"] for r in records.values() if r["gender"] in ("male", "female")}) >= 2:
        errors.append("barcha personajlarga BITTA ovoz tayinlangan")
    return {"ok": not errors, "errors": errors, "warnings": warns, "characters": len(records)}


def run(video_id: str, infos: dict, plan: dict, lines=None, alias=None, admin_applied=None, wd=None) -> dict:
    recs = build_records(video_id, infos, plan, lines, alias, admin_applied)
    rep = validate(recs)
    rep["records"] = recs
    if wd:
        try:
            (Path(wd) / FILE).write_text(json.dumps(rep, ensure_ascii=False, indent=1))
        except Exception:  # noqa: BLE001
            pass
    return rep
