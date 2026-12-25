"""Manba adapterlari: sahifa havolasidan serial ma'lumoti + qismlar ro'yxati + (OCHIQ bo'lsa) video manbasi.

Qoidalar (adapterlar buzmasligi shart):
- faqat ommaviy sahifalar o'qiladi; login, to'lov, CAPTCHA, DRM yoki boshqa himoya aylanib o'tilmaydi;
- video faqat sahifa o'zi ochiq beradigan to'g'ridan-to'g'ri fayl (mp4/webm/mov) bo'lsa olinadi;
- topilmasa — sababi aniq aytiladi (SourceError), soxta muvaffaqiyat yo'q;
- barcha so'rovlar netsafe orqali (SSRF himoyasi).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Awaitable, Callable

Fetch = Callable[..., Awaitable[tuple[str, bytes, str]]]


class SourceError(Exception):
    """Foydalanuvchiga ko'rsatiladigan aniq sabab."""


class NoOpenSource(SourceError):
    """Qism bor, lekin sahifa ochiq (login/token/DRM'siz) video fayl bermaydi — «Video manbasi kutilmoqda»."""


class ImageOnly(NoOpenSource):
    """Sahifada faqat RASM topildi (video emas). Rasm cover bo'lishi mumkin, lekin video o'rnida ishlatilmaydi."""

    def __init__(self, msg: str, image_url: str = ""):
        super().__init__(msg)
        self.image_url = image_url


@dataclass
class EpisodeRef:
    number: int
    title: str = ""
    page_url: str = ""
    video_url: str = ""          # bo'sh = ochiq video manbasi topilmadi


@dataclass
class SourceInfo:
    adapter: str
    url: str
    source_id: str               # barqaror identifikator (adapter:slug)
    title: str = ""
    description: str = ""
    poster_url: str = ""
    genres: list[str] = field(default_factory=list)
    episodes: list[EpisodeRef] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


class Adapter:
    name = "base"

    def matches(self, url: str) -> bool:
        raise NotImplementedError

    async def load(self, url: str, fetch: Fetch) -> SourceInfo:
        raise NotImplementedError

    async def find_video(self, ep: EpisodeRef, fetch: Fetch) -> str:
        """Qism sahifasidan ochiq video URL ni topadi (topilmasa bo'sh qator)."""
        return ep.video_url


_REGISTRY: list[Adapter] = []


def register(a: Adapter) -> Adapter:
    _REGISTRY.append(a)
    return a


def find_adapter(url: str) -> Adapter | None:
    for a in _REGISTRY:
        try:
            if a.matches(url):
                return a
        except Exception:
            continue
    return None


def supported(url: str) -> bool:
    return find_adapter(url) is not None


from . import direct, inbox, onshort  # noqa: E402,F401  (adapterlarni ro'yxatga oladi)
