"""Admin tomonidan berilgan (ruxsatli) video fayllarni avtomatik kataloglash — v6.6, variant D.

Fayllar `<storage_dir>/inbox/<papka>/` ichida turadi (Railway volume) yoki admin ularni Telegram orqali yuboradi
(caption: `inbox <papka> <qism>`). Qism raqami fayl nomidan olinadi: Episode 1, EP 1, 1 Episode, 1-qism, E01, 01.mp4.
Havola: `/import inbox://<papka> sid=<serial>` — qolgani oddiy import (validating, SHA-256, takroriy, dublyaj navbati).
Tarmoq ishlatilmaydi; hech qanday sayt/himoya bilan aloqasi yo'q.
"""
from __future__ import annotations

import re
from pathlib import Path

import config as cfg
from . import Adapter, EpisodeRef, NoOpenSource, SourceError, SourceInfo, register
from .htmlparse import episode_number

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
SAFE = re.compile(r"^[A-Za-z0-9._-]{1,60}$")


def root() -> Path:
    return Path(cfg.get("storage_dir")) / "inbox"


def folder_of(url: str) -> str:
    name = url[len("inbox://"):].strip("/") or "main"
    if not SAFE.match(name) or name in (".", ".."):
        raise SourceError("papka nomi noto'g'ri (faqat harf, raqam, . _ -)")
    return name


class Inbox(Adapter):
    name = "inbox"

    def matches(self, url: str) -> bool:
        return url.lower().startswith("inbox://")

    async def load(self, url: str, fetch) -> SourceInfo:
        name = folder_of(url)
        d = root() / name
        if not d.is_dir():
            raise SourceError(f"inbox/{name} papkasi topilmadi. Fayllarni yuboring: Telegram caption `inbox {name} <qism>` yoki volume'ga qo'ying.")
        eps: dict[int, EpisodeRef] = {}
        skipped = []
        for f in sorted(d.iterdir()):
            if not f.is_file() or f.suffix.lower() not in VIDEO_EXT:
                continue
            n = episode_number(f.stem)
            if not n or n in eps:
                skipped.append(f.name)
                continue
            eps[n] = EpisodeRef(number=n, title=f"Episode {n}", video_url=f"inbox://{name}/{f.name}")
        if not eps:
            raise NoOpenSource(f"inbox/{name} da video fayl yo'q")
        info = SourceInfo(adapter=self.name, url=url, source_id=f"inbox:{name}", title=name,
                          episodes=[eps[k] for k in sorted(eps)])
        if skipped:
            info.notes.append("raqami aniqlanmagan yoki takroriy nomli fayllar o'tkazib yuborildi: " + ", ".join(skipped[:10]))
        return info

    async def find_video(self, ep: EpisodeRef, fetch) -> str:
        if ep.video_url:
            return ep.video_url
        raise NoOpenSource("inbox: bu qism uchun fayl yo'q")


register(Inbox())
