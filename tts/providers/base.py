from __future__ import annotations

import re
from pathlib import Path

from ..errors import ProviderUnavailable
from ..gate import Gate
from ..models import SynthOutput, TTSRequest, VoiceRef


class TTSProvider:
    """Yagona interfeys. Har bir provayder uchun alohida adapter shu sinfni to'ldiradi."""
    name = "base"            # noyob (masalan elevenlabs_2)
    family = "base"          # ustuvorlik ro'yxatida ishlatiladigan guruh nomi (elevenlabs, voicelab, gapi, edge)
    languages: set = {"uz"}
    cost_per_1k = 0.0        # 1000 belgi narxi (admin kiritadi; faqat tartiblash uchun)
    daily_char_limit = 0     # 0 = mahalliy limit yo'q
    timeout = 60.0
    max_retries = 2

    def __init__(self, gate: Gate):
        self.gate = gate

    # ---- sozlanganlik va ovozlar ----
    def configured(self) -> bool:
        raise NotImplementedError

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        raise NotImplementedError

    def supports(self, language: str) -> bool:
        return language in self.languages

    def cache_salt(self) -> str:
        """Natijaga ta'sir qiluvchi sozlamalar (model, kayfiyat...) — kesh kalitiga qo'shiladi."""
        return ""

    # ---- limit (provayderga xos, ixtiyoriy) ----
    def quota_blocker(self, est_chars: int) -> str:
        """Bo'sh satr = muammo yo'q; aks holda sabab (masalan: limit yetarli emas)."""
        return ""

    async def refresh(self, transport) -> None:
        """Qolgan limitni yangilash (agar provayder buni bersa)."""
        return None

    # ---- sintez ----
    async def synthesize(self, text: str, voice: VoiceRef, req: TTSRequest,
                         out_dir: Path, stem: str, transport) -> SynthOutput:
        raise NotImplementedError

    async def check(self, transport) -> dict:
        """Jonli tekshiruv (kalit, limit). {'ok': bool, 'detail': str, ...}"""
        raise ProviderUnavailable("check() amalga oshirilmagan")


_SENT = re.compile(r"(?<=[.!?…])\s+")


def split_text(text: str, max_chars: int) -> list[str]:
    """Matnni gap chegarasida max_chars dan oshmaydigan bo'laklarga ajratadi."""
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    chunks, cur = [], ""
    for sent in _SENT.split(text):
        while len(sent) > max_chars:             # juda uzun gap: so'z chegarasida
            cut = sent.rfind(" ", 0, max_chars)
            cut = cut if cut > 0 else max_chars
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(sent[:cut].strip())
            sent = sent[cut:].strip()
        if not sent:
            continue
        if cur and len(cur) + 1 + len(sent) > max_chars:
            chunks.append(cur)
            cur = sent
        else:
            cur = f"{cur} {sent}".strip()
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c]
