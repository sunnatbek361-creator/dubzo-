"""Umumiy aiogram filtrlari."""
from __future__ import annotations

from aiogram.filters import Filter
from aiogram.types import Message

import config as cfg
import runner


def is_admin_media_command(m: Message) -> bool:
    """Admin yuborgan video: izohi /sponsor bilan boshlansa yoki zaxira kanaldan forward qilingan bo'lsa — bu dublyaj uchun EMAS."""
    if not (m.from_user and cfg.is_admin(m.from_user.id)):
        return False
    cap = (m.caption or "").lstrip().lower()
    if cap.startswith("/sponsor") or cap.startswith("inbox "):      # inbox <papka> <qism>: fayl katalogga, dublyajga emas
        return True
    try:
        import intake
        if intake.get_project(m.from_user.id):                 # /project faol: video loyihaga qabul qilinadi, dublyajga emas
            return True
    except Exception:  # noqa: BLE001
        pass
    chat = getattr(getattr(m, "forward_origin", None), "chat", None)
    backup = runner.parse_chat_id(cfg.get("backup_channel_id"))
    return bool(chat) and backup is not None and chat.id == backup


class IsDubMedia(Filter):
    """Oddiy dublyaj uchun video (admin buyruqlari/zaxira forwardlari chiqarib tashlanadi)."""

    async def __call__(self, m: Message) -> bool:
        return not is_admin_media_command(m)
