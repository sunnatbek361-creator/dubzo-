from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

GENDERS = ("male", "female", "neutral")


@dataclass(frozen=True)
class VoiceRef:
    """Provayder ovozi. `gender` — bu ovozning TEMBR toifasi (taxminiy/admin belgilagan), biologik jins emas."""
    provider: str            # elevenlabs_1 | voicelab | gapi | edge
    voice_id: str
    gender: str = "neutral"  # male | female | neutral
    label: str = ""

    @property
    def ref(self) -> str:
        return f"{self.provider}:{self.voice_id}"

    @staticmethod
    def parse_ref(ref: str) -> tuple[str, str]:
        prov, _, vid = (ref or "").partition(":")
        return prov, vid


@dataclass
class SpeakerInfo:
    gender: str = "neutral"       # taxminiy tembr toifasi
    confidence: float = 0.0       # 0..1
    seconds: float = 0.0          # umumiy gapirish vaqti (tartiblash uchun)
    params: dict = field(default_factory=dict)  # Edge uchun pitch/rate kabi provayderga xos qo'shimchalar
    verdict: str = ""             # v6.9 voicecls: male|female|uncertain (bo'sh = hisoblanmagan)
    reasons: tuple = ()           # v6.9 voicecls sabablari
    pending: bool = False         # v6.10: personaj hali tasdiqlanmagan (dalil kam) -> ovoz bog'lamasi SAQLANMAYDI


@dataclass
class ScriptLine:
    index: int
    text: str
    speaker: str
    duration: float = 0.0         # asl nutq davomiyligi (tezlik maslahati uchun)
    params: dict = field(default_factory=dict)  # satrga xos (Edge rate kabi)


@dataclass
class TTSRequest:
    text: str
    language: str = "uz"
    speed: float = 1.0
    params: dict = field(default_factory=dict)


@dataclass
class SynthOutput:
    path: Path
    chars: int
    fmt: str                      # mp3 | wav
    duration: float | None = None


@dataclass
class ScriptResult:
    paths: list
    plan: dict                    # speaker -> VoiceRef
    fallbacks: int = 0
    failed: int = 0
    notes: list = field(default_factory=list)
    events: list = field(default_factory=list)   # v6.23: doimiy ovoz voqealari (selected/provider_unavailable/needs_review/admin_change)
