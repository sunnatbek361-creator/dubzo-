"""Edge-TTS adapteri: bepul zaxira (loyihadagi mavjud usul). O'zbekchada faqat Sardor (erkak) va Madina (ayol)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from ..errors import InvalidRequestError, TransientError
from ..models import SynthOutput, TTSRequest, VoiceRef
from .base import TTSProvider

DEFAULT_VOICES = {
    "uz": {"male": "uz-UZ-SardorNeural", "female": "uz-UZ-MadinaNeural"},
    "ru": {"male": "ru-RU-DmitryNeural", "female": "ru-RU-SvetlanaNeural"},
}


class EdgeProvider(TTSProvider):
    name = "edge"
    family = "edge"
    languages = {"uz", "ru"}
    timeout = 45.0

    def __init__(self, gate, voices: dict | None = None):
        super().__init__(gate)
        self._voices = voices or DEFAULT_VOICES

    def configured(self) -> bool:
        return importlib.util.find_spec("edge_tts") is not None

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        v = self._voices.get(language) or {}
        return [VoiceRef(self.name, vid, g, vid) for g, vid in v.items()]

    async def synthesize(self, text, voice, req: TTSRequest, out_dir: Path, stem: str, transport) -> SynthOutput:
        import edge_tts
        out = out_dir / f"{stem}.mp3"
        rate = req.params.get("rate", "+0%")
        pitch = req.params.get("pitch", "+0Hz")
        try:
            await edge_tts.Communicate(text, voice.voice_id, rate=rate, pitch=pitch).save(str(out))
        except Exception as e:
            if type(e).__name__ == "NoAudioReceived":
                raise InvalidRequestError("Edge-TTS: audio qaytmadi") from e
            raise TransientError(f"Edge-TTS: {type(e).__name__}") from e
        return SynthOutput(out, len(text), "mp3")

    async def check(self, transport) -> dict:
        return {"ok": self.configured(), "detail": "edge-tts o'rnatilgan" if self.configured() else "edge-tts yo'q"}
