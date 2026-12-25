"""To'g'ridan-to'g'ri video havola (.mp4/.webm/.mov) — sahifa emas, fayl o'zi."""
from __future__ import annotations

from urllib.parse import urlparse

from . import Adapter, EpisodeRef, SourceError, SourceInfo, register
from .htmlparse import VIDEO_EXT


class DirectVideo(Adapter):
    name = "direct"

    def matches(self, url: str) -> bool:
        return urlparse(url).path.lower().endswith(VIDEO_EXT)

    async def load(self, url: str, fetch) -> SourceInfo:
        if not self.matches(url):
            raise SourceError("bu to'g'ridan-to'g'ri video havola emas")
        name = urlparse(url).path.rsplit("/", 1)[-1].rsplit(".", 1)[0] or "video"
        return SourceInfo(adapter=self.name, url=url, source_id=f"direct:{urlparse(url).netloc}{urlparse(url).path}",
                          title=name.replace("-", " ").replace("_", " ").strip().title(),
                          episodes=[EpisodeRef(number=1, title=name, video_url=url)],
                          notes=["To'g'ridan-to'g'ri fayl: 1 ta video. Qism raqamini belgilash: /import <havola> only <N> sid=<serial>."])


register(DirectVideo())
