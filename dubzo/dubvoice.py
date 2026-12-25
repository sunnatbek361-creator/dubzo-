"""v6.11 — DUB VOICE ID: o'zbek dublyajida personajga berilgan ovoz (source speaker identifikatsiyasidan ALOHIDA).

Personaj yozuvi to'rt narsani alohida saqlaydi:
  source_speaker_profile — original videolardagi ovoz variantlari va dialog konteksti (characters.source_profile, crossid);
  gender_status          — MANBA ovozi bo'yicha jins holati (male|female|conflict|uncertain); dublyaj ovozi jinsini O'ZGARTIRMAYDI;
  dub_voice_id           — tts_voice_map bog'lamasi (provayder:ovoz), characters.voice_provider/voice_id da aks ettiriladi;
  voice_lock + voice_assignment_source — qulf va ovoz qanday tanlangani (admin | auto_verified | locked | provisional | auto | neutral_policy | inherited_probable).
QOIDA: tasdiqlangan (admin/auto_verified/locked) dub ovoz original ovoz o'zgarganda ham AVTOMATIK almashtirilmaydi; faqat admin (/charvoice, /charlock off).
Yangi video + UNCERTAIN/NEW personaj eski ovozni olmaydi (cross_video_policy=strict). inherit_probable — admin ixtiyoriy xavfi."""
from __future__ import annotations

import time

import characters
import crossid
import db
import voicepick

SOURCES = ("admin", "auto_verified", "locked", "provisional", "auto", "neutral_policy", "inherited_probable")


def record(cid: int) -> dict | None:
    """Foydalanuvchi so'ragan 6 maydon (hisobot/admin ko'rinishi uchun)."""
    r = characters.get(cid)
    if not r:
        return None
    sp = characters.source_profile(r)
    return {"character_id": cid,
            "source_speaker_profile": {"variants": len(sp.get("variants") or []), "videos": [v.get("video") for v in sp.get("variants") or []],
                                       "n_confirmed": sp.get("n_confirmed", 0), "last_episode": sp.get("last_episode"),
                                       "backend": [v.get("backend") for v in sp.get("variants") or []][-1:] or [""]},
            "gender_status": r.get("gender_status") or "uncertain",
            "dub_voice_id": f"{r['voice_provider']}:{r['voice_id']}" if r.get("voice_id") else "",
            "voice_lock": bool(r.get("voice_lock") or r.get("admin_locked")),
            "voice_assignment_source": r.get("voice_assignment_source") or ""}


def set_lock(cid: int, on: bool = True) -> bool:
    """Dub ovozni qulflaydi/ochadi. Bog'lama manbasi 'locked' bo'ladi (tts.manager uni almashtirmaydi); ochilganda 'auto' (qayta baholanadi)."""
    r = characters.get(cid)
    if not r:
        return False
    scope, k = f"series:{r['series_id']}", characters.key(cid)
    b = db.tts_binding_get(scope, k)
    db._x("UPDATE characters SET voice_lock=? WHERE character_id=?", (int(on), cid))
    if b:
        if on and b["source"] != "admin":
            db.tts_binding_set(scope, k, b["voice_ref"], b["gender"], b["confidence"], "locked", int(time.time()))
            db._x("UPDATE characters SET voice_assignment_source='locked' WHERE character_id=?", (cid,))
        elif not on and b["source"] == "locked":
            db.tts_binding_set(scope, k, b["voice_ref"], b["gender"], b["confidence"], "auto", int(time.time()))
            db._x("UPDATE characters SET voice_assignment_source='auto' WHERE character_id=?", (cid,))
    return True


def assignment_label(binding_source: str, info_verdict: str, voice_gender: str) -> str:
    """tts_voice_map manbasidan foydalanuvchiga ko'rinadigan voice_assignment_source."""
    if binding_source in ("admin", "locked", "auto_verified", "provisional"):
        return binding_source
    if info_verdict == "uncertain" and voice_gender == "neutral":
        return "neutral_policy"
    return binding_source or "auto"


def source_voice_changed(info_verdict: str, binding_gender: str, character_gender_status: str) -> str:
    """Manba ovozi dub ovozi jinsiga zid kelsa ogohlantirish matni (ovoz O'ZGARTIRILMAYDI), aks holda ''."""
    if info_verdict in ("male", "female") and binding_gender in ("male", "female") and info_verdict != binding_gender:
        return f"manba ovozi {info_verdict}, dublyaj ovozi {binding_gender} — ovoz saqlandi (admin o'zgartiradi)"
    return ""


def inherit_probable(scope: str, alias: dict, mgr) -> list[str]:
    """cross_video_policy=inherit_probable: UNCERTAIN personaj (link_hint) ota-personajning tasdiqlangan ovozini VAQTINCHA (provisional) oladi.
    Standart (strict) holatda chaqirilmaydi. Qaytaradi: bajarilgan ko'chirishlar ro'yxati (hisobot uchun)."""
    done = []
    for lab, k in alias.items():
        if not (k.startswith("c") and k[1:].isdigit()):
            continue
        r = characters.get(int(k[1:]))
        if not r or not r.get("link_hint") or mgr.bindings.get(scope, k) is not None:
            continue
        pb = mgr.bindings.get(scope, characters.key(r["link_hint"]))
        if pb is None:
            continue
        from tts.voices import Binding
        mgr.bindings.set(Binding(scope, k, pb.voice_ref, pb.gender, 0.0, "provisional"))
        db._x("UPDATE characters SET voice_assignment_source='inherited_probable' WHERE character_id=?", (int(k[1:]),))
        done.append(f"{k}←c{r['link_hint']}")
    return done
