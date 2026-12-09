"""Gapiring adapteri — mahalliy, CPU'da ishlaydigan o'zbekcha TTS (API kalit kerak emas).

Manba: PyPI `gapiring` (gapi.uz). Hujjatdagi imkoniyatlar:
- Gapiring("edge" | "large", dictionary=..., normalize=...); tts.save(path, text, voice="f1"|"m1", role=..., manner=...)
- Ovozlar: f1 (ayol), m1 (erkak). Model fayllari birinchi ishlatishda yuklanadi (Hugging Face) va keshlanadi.
- Litsenziya: kod MIT; model/ovozlar CC BY 4.0 — "Gapiring by Gapi (Kyutai Pocket TTS asosida)" deb ko'rsatilishi kerak.

Hujjatda YO'Q/versiyalar farq qiladi: role/manner standartlari — shuning uchun faqat sozlangan bo'lsa uzatiladi.
Kutubxona bu muhitda sinovdan o'tkazilmagan (o'rnatib bo'lmadi) — adapter soxta modul bilan test qilingan.
"""
from __future__ import annotations

import asyncio
import importlib
import importlib.util
import threading
from pathlib import Path

from ..errors import InvalidRequestError, TransientError
from ..models import SynthOutput, TTSRequest, VoiceRef
from ..settings import GapiringCfg
from .base import TTSProvider

ATTRIBUTION = "Gapiring by Gapi (Kyutai Pocket TTS asosida), CC BY 4.0"


class GapiringProvider(TTSProvider):
    name = "gapiring"
    family = "gapiring"
    languages = {"uz"}
    timeout = 180.0       # birinchi chaqiruvda model yuklanadi

    def __init__(self, cfg: GapiringCfg, gate, module_name: str = "gapiring"):
        super().__init__(gate)
        self.cfg = cfg
        self._module_name = module_name
        self._tts = None
        self._lock = threading.Lock()      # model thread-xavfsizligi noma'lum: ketma-ket

    def configured(self) -> bool:
        try:
            return importlib.util.find_spec(self._module_name) is not None
        except (ImportError, ValueError):
            return False

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        if language != "uz":
            return []
        return [VoiceRef(self.name, "f1", "female", "Gapiring f1"), VoiceRef(self.name, "m1", "male", "Gapiring m1")]

    def cache_salt(self) -> str:
        c = self.cfg
        return f"{c.model}|{c.role}|{c.manner}|{c.normalize}|{int(c.dictionary)}"

    def _load(self):
        mod = importlib.import_module(self._module_name)
        cls = getattr(mod, "Gapiring")
        c = self.cfg
        kwargs = {"dictionary": c.dictionary, "normalize": c.normalize}
        args = [c.model] if c.model else []
        if c.path:
            kwargs["path"] = c.path
        for _ in range(3):
            try:
                return cls(*args, **kwargs)
            except TypeError:
                # kutubxona versiyasi bu argumentni bilmasa — olib tashlab qayta
                if "normalize" in kwargs:
                    kwargs.pop("normalize")
                elif "dictionary" in kwargs:
                    kwargs.pop("dictionary")
                else:
                    raise
        return cls(*args)

    def _synth_sync(self, text: str, voice_id: str, out: Path):
        with self._lock:
            if self._tts is None:
                self._tts = self._load()
            kw = {"voice": voice_id}
            if self.cfg.role:
                kw["role"] = self.cfg.role
            if self.cfg.manner:
                kw["manner"] = self.cfg.manner
            self._tts.save(str(out), text, **kw)

    async def synthesize(self, text, voice, req: TTSRequest, out_dir: Path, stem: str, transport) -> SynthOutput:
        out = out_dir / f"{stem}.wav"
        try:
            await asyncio.to_thread(self._synth_sync, text, voice.voice_id, out)
        except ImportError as e:
            raise TransientError("gapiring o'rnatilmagan yoki onnxruntime yo'q") from e
        except ValueError as e:
            raise InvalidRequestError(f"Gapiring: {e}") from e
        except Exception as e:                      # model yuklash/ONNX xatolari
            raise TransientError(f"Gapiring: {type(e).__name__}: {str(e)[:120]}") from e
        if not out.is_file() or out.stat().st_size == 0:
            raise TransientError("Gapiring: audio fayl yozilmadi")
        return SynthOutput(out, len(text), "wav")

    async def check(self, transport) -> dict:
        if not self.configured():
            return {"ok": False, "detail": "gapiring o'rnatilmagan (pip install gapiring)"}
        try:
            await asyncio.to_thread(self._ensure_loaded)
        except Exception as e:
            return {"ok": False, "detail": f"model yuklanmadi: {type(e).__name__}: {str(e)[:120]}"}
        return {"ok": True, "detail": f"model yuklandi ({self.cfg.model or 'default'})"}

    def _ensure_loaded(self):
        with self._lock:
            if self._tts is None:
                self._tts = self._load()
