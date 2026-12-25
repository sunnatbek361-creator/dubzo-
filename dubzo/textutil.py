"""Poster tavsifi / sarlavhani avtomatik tarjima: Gemini (kalit bo'lsa), bo'lmasa Google (zaxira)."""
from __future__ import annotations

import asyncio
import logging

import config as cfg

_NAMES = {"uz": "Uzbek (Latin script, natural, simple spoken style)", "ru": "Russian"}
SYSTEM = ("You translate short drama/movie titles and descriptions. Keep names of people unchanged (transliterated if needed), "
          "keep meaning and tone, no commentary. Return JSON {\"t\": \"<translation>\"}.")


async def translate(text: str, target: str = "uz") -> str:
    """text ni target ('uz'|'ru') ga o'giradi. Hech narsa ishlamasa asl matn qaytadi (xato bermaydi)."""
    text = (text or "").strip()
    if not text:
        return ""
    key = cfg.secret("GEMINI_API_KEY_1")
    if key:
        try:
            import geminitr
            from tts.http import AiohttpTransport
            from tts.redact import Secret
            tr = AiohttpTransport()
            try:
                models = [m.strip() for m in (cfg.get("gemini_models") or "").split(",") if m.strip()] or None
                c = geminitr.GeminiClient(Secret(key), models or list(geminitr.DEFAULT_MODELS), tr, timeout=60.0)
                out = await c.generate_json(SYSTEM, f"Translate into {_NAMES.get(target, target)}:\n{text}", temperature=0.2)
                t = str(out.get("t") or "").strip() if isinstance(out, dict) else ""
                if t:
                    return t
            finally:
                await tr.aclose()
        except Exception as e:  # noqa: BLE001
            logging.warning("Gemini tarjimasi ishlamadi (%s), Google'ga o'tildi", str(e)[:120])
    try:
        import cloud_dub
        return await asyncio.to_thread(cloud_dub._google_gtx, text, target)
    except Exception as e:  # noqa: BLE001
        logging.warning("Google tarjima ham ishlamadi: %s", str(e)[:120])
        return text


async def fill_missing(uz: str, ru: str) -> tuple[str, str]:
    """Bittasi bo'sh bo'lsa, ikkinchisidan tarjima qilib to'ldiradi (RU→UZ yoki UZ→RU)."""
    uz, ru = (uz or "").strip(), (ru or "").strip()
    if ru and not uz:
        uz = await translate(ru, "uz")
    elif uz and not ru:
        ru = await translate(uz, "ru")
    return uz, ru
