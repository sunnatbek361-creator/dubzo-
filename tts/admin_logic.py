"""Admin panel matnlari va amallari (aiogram'ga bog'liq emas — testlanadi). Kalitlar hech qachon ko'rsatilmaydi."""
from __future__ import annotations

import html
import time

from .redact import scrub

_ICON = {"ok": "✅", "open": "⛔", "exhausted": "📉"}


def _e(x) -> str:
    return html.escape(scrub(x))


def render_status(st: dict, translator: str = "") -> str:
    from . import VERSION
    lines = ["🔊 <b>TTS boshqaruvi</b> <i>v" + _e(VERSION) + "</i>",
             f"Rejim: <b>{_e(st['mode'])}</b>" + (f" → <code>{_e(st['manual'])}</code>" if st["mode"] == "manual" else ""),
             "Tartib: " + " → ".join(_e(f) for f in st["order"]), ""]
    for p in st["providers"]:
        if not p["configured"]:
            lines.append(f"▫️ <b>{_e(p['name'])}</b>: kalit yo'q → /setkey yoki /importkeys")
            continue
        icon = "⏸" if not p["enabled"] else ("✅" if p["state"] == "ok" else "⚠️")
        row = f"{icon} <b>{_e(p['name'])}</b>"
        if p.get("label"):
            row += f" ({_e(p['label'])})"
        row += f" · ovoz: {p['voices']}"
        if p["family"] == "elevenlabs":
            rem = p.get("remaining", -1)
            row += f" · qoldi: {rem if rem >= 0 else '?'}"
            if p.get("tier"):
                row += f" · {_e(p['tier'])}"
        if p["family"] == "gapi" and p.get("balance_g", -1) >= 0:
            row += f" · balans: {p['balance_g']:.1f} g"
        if p["state"] != "ok" and p["enabled"]:
            row += f"\n    ↳ {_e(p['state'])}"
        lines.append(row)
    if translator:
        lines.append(f"\n📝 Oxirgi tarjima: <b>{_e(translator)}</b>")
    c = st.get("cache") or {}
    if c:
        lines.append(f"\n🗂 Kesh: {c.get('files', 0)} fayl, {c.get('mb', 0)} MB")
    return "\n".join(lines)


def render_stats(st: dict, usage_rows: list) -> str:
    lines = ["📊 <b>TTS statistika</b> (joriy ishga tushishdan)"]
    for p in st["providers"]:
        s = p.get("stats") or {}
        if not s:
            continue
        lines.append(f"<b>{_e(p['name'])}</b>: ok {s['ok']} · xato {s['fail']} · kesh {s['cached']} · "
                     f"{s['chars']} belgi · ~{s['avg_ms']} ms")
        if s.get("last_error"):
            lines.append(f"   oxirgi xato: {_e(s['last_error'])}")
    if usage_rows:
        lines.append("\n📅 <b>Kunlik sarf</b> (baza)")
        for day, prov, ok, fail, chars in usage_rows[:14]:
            lines.append(f"{day} · {_e(prov)}: ok {ok}, xato {fail}, {chars} belgi")
    return "\n".join(lines)


def render_check(results: dict) -> str:
    lines = ["🩺 <b>API tekshiruvi</b>"]
    for name, r in sorted(results.items()):
        extra = ""
        if r.get("remaining", -1) is not None and r.get("remaining", -1) >= 0:
            extra = f" · qoldi {r['remaining']}"
        lines.append(f"{'✅' if r.get('ok') else '❌'} <b>{_e(name)}</b>: {_e(r.get('detail', ''))}{extra}")
    return "\n".join(lines)


def render_voices(voices: list, bindings: list | None = None) -> str:
    lines = ["🎤 <b>Ovozlar</b> (tembr toifasi taxminiy; qo'lda o'zgartirish: /ttsvoice REF male|female|neutral|auto)"]
    gi = {"male": "👨 erkakcha", "female": "👩 ayolcha", "neutral": "⚪ neytral"}
    for v in voices:
        lines.append(f"{gi.get(v.gender, v.gender)} · <code>{_e(v.ref)}</code> {_e(v.label)}")
    if not voices:
        lines.append("Sozlangan ovoz yo'q.")
    if bindings:
        lines.append("\n📌 <b>Personaj ovozlari</b>")
        for b in bindings:
            lines.append(f"{_e(b.speaker)} → <code>{_e(b.voice_ref)}</code> ({b.source}, ishonch {b.confidence:.2f})")
    return "\n".join(lines)


def usage_rows(mgr, days: int = 7) -> list:
    try:
        return mgr.usage.summary(days)
    except Exception:
        return []


TEST_TEXT = "Assalomu alaykum! Bu ovoz sinovi."
