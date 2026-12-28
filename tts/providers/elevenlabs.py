"""ElevenLabs adapteri: BITTA akkaunt = BITTA adapter (elevenlabs_1 ... elevenlabs_N).

Qoidalar:
- Kalit boshqa akkauntga "almashtirilmaydi": limit tugasa bu akkaunt shu holatda belgilanadi va
  TTSManager boshqa PROVAYDERga (VoiceLab/Gapi/Edge) o'tadi — boshqa ElevenLabs akkauntiga emas.
- Ovoz o'z akkauntiga tegishli (voice_id -> akkaunt), shuning uchun tanlash ovozga qarab, limitga qarab emas.
"""
from __future__ import annotations

import time
from pathlib import Path

from ..errors import (AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError)
from ..models import SynthOutput, TTSRequest, VoiceRef
from ..settings import ElevenAccountCfg
from .base import TTSProvider

BASE = "https://api.elevenlabs.io/v1"


def _eleven_settings(params, is_v3):
    """v6.14: emotsiya siljishi (el_*_d) bo'lmasa — avvalgi standart sozlamalar AYNAN saqlanadi."""
    if not params or not (params.get('el_stability_d') or params.get('el_style_d')):
        return {"stability": 0.5 if is_v3 else 0.45, "similarity_boost": 0.8, "style": 0.2, "use_speaker_boost": True}
    import emotion_tts
    return emotion_tts.eleven_settings(params, is_v3)


class ElevenLabsProvider(TTSProvider):
    family = "elevenlabs"
    languages = {"uz", "ru", "en"}
    timeout = 90.0

    def __init__(self, cfg: ElevenAccountCfg, gate, model_id: str = "eleven_v3", cost_per_1k: float = 0.0):
        super().__init__(gate)
        self.cfg = cfg
        self.name = cfg.name
        self.model_id = model_id
        self.cost_per_1k = cost_per_1k
        self.daily_char_limit = cfg.daily_char_limit
        self.remaining = -1          # -1 = noma'lum
        self.limit = 0
        self.tier = ""
        self.reset_ts = 0
        self._fetched = 0.0

    def configured(self) -> bool:
        return bool(self.cfg.key)

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        out = [VoiceRef(self.name, v, "male", f"{self.cfg.label}") for v in self.cfg.voices_male]
        out += [VoiceRef(self.name, v, "female", f"{self.cfg.label}") for v in self.cfg.voices_female]
        out += [VoiceRef(self.name, v, "neutral", f"{self.cfg.label}") for v in self.cfg.voices_neutral]
        return out

    def cache_salt(self) -> str:
        return self.model_id

    def _headers(self) -> dict:
        return {"xi-api-key": self.cfg.key.reveal(), "Accept": "audio/mpeg"}

    def quota_blocker(self, est_chars: int) -> str:
        if self.remaining >= 0 and self.remaining < est_chars + self.cfg.min_reserve_chars:
            return f"limit yetarli emas (qoldi {self.remaining}, kerak ~{est_chars})"
        return ""

    async def refresh(self, transport, max_age: float = 600.0) -> None:
        if time.time() - self._fetched < max_age:
            return
        r = await transport.request("GET", f"{BASE}/user/subscription",
                                    headers={"xi-api-key": self.cfg.key.reveal()}, timeout=15)
        self._fetched = time.time()
        if r.status == 200:
            d = r.json()
            self.limit = int(d.get("character_limit") or 0)
            self.remaining = max(0, self.limit - int(d.get("character_count") or 0))
            self.tier = str(d.get("tier") or "")
            self.reset_ts = int(d.get("next_character_count_reset_unix") or 0)
        elif r.status in (401, 403):
            # scoped kalitda user_read bo'lmasligi mumkin: limit noma'lum, bu xato emas
            self.remaining = -1
            raise AuthError(f"subscription HTTP {r.status}: {r.text(120)}")

    def _quota_retry_after(self) -> float:
        if self.reset_ts:
            return max(60.0, self.reset_ts - time.time())
        return 3600.0

    async def synthesize(self, text, voice, req: TTSRequest, out_dir: Path, stem: str, transport) -> SynthOutput:
        is_v3 = "v3" in self.model_id.lower()
        payload = {
            "text": text,
            "model_id": self.model_id,
            "voice_settings": _eleven_settings(req.params, is_v3),
        }
        if is_v3 or req.language != "uz":
            payload["language_code"] = req.language
        url = f"{BASE}/text-to-speech/{voice.voice_id}"
        for attempt in range(2):
            r = await transport.request("POST", url, headers=self._headers(), json=payload, timeout=self.timeout)
            if r.status == 200 and r.body:
                out = out_dir / f"{stem}.mp3"
                out.write_bytes(r.body)
                self.remaining = max(-1, self.remaining - len(text)) if self.remaining >= 0 else -1
                return SynthOutput(out, len(text), "mp3")
            body = r.text(300)
            low = body.lower()
            if r.status in (400, 422) and "language_code" in payload and "language" in low and attempt == 0:
                payload.pop("language_code")      # model til kodini qo'llamasa: kodsiz bir marta qayta
                continue
            raise self._classify(r.status, low, r)
        raise InvalidRequestError("ElevenLabs: so'rov rad etildi")

    def _classify(self, status: int, low: str, r):
        if status in (401, 402, 403) and any(w in low for w in ("quota", "credit", "character limit", "exceeded", "subscription")):
            return QuotaExceededError(f"ElevenLabs limit tugadi (HTTP {status})", self._quota_retry_after())
        if status == 402:
            return QuotaExceededError("ElevenLabs: to'lov/limit talab qilinadi (402)", self._quota_retry_after())
        if status in (401, 403):
            return AuthError(f"ElevenLabs ruxsat xatosi (HTTP {status})")
        if status == 429:
            return RateLimitError("ElevenLabs 429", r.retry_after() or (2.0 if "concurrent" in low else 5.0))
        if status >= 500:
            return TransientError(f"ElevenLabs HTTP {status}")
        return InvalidRequestError(f"ElevenLabs HTTP {status}: {low[:120]}")

    async def check(self, transport) -> dict:
        try:
            self._fetched = 0.0
            await self.refresh(transport, max_age=0)
        except AuthError as e:
            # user_read yo'q bo'lsa ham kalit TTS uchun ishlashi mumkin: /voices bilan tekshiramiz
            r = await transport.request("GET", f"{BASE}/voices", headers={"xi-api-key": self.cfg.key.reveal()}, timeout=15)
            if r.status == 200:
                return {"ok": True, "detail": "kalit ishlaydi (limit ma'lumoti yo'q: user_read ruxsati kerak)", "remaining": -1}
            return {"ok": False, "detail": f"kalit rad etildi (HTTP {r.status})"}
        return {"ok": True, "detail": f"tarif={self.tier or '?'}", "remaining": self.remaining, "limit": self.limit}

    async def fetch_voices(self, transport) -> list[dict]:
        """Akkauntdagi ovozlar (admin/test skripti uchun): [{'id','name','gender'}]"""
        r = await transport.request("GET", f"{BASE}/voices", headers={"xi-api-key": self.cfg.key.reveal()}, timeout=20)
        if r.status != 200:
            raise self._classify(r.status, r.text(200).lower(), r)
        return [{"id": v.get("voice_id"), "name": v.get("name"),
                 "gender": (v.get("labels") or {}).get("gender") or "?"} for v in (r.json().get("voices") or [])]
