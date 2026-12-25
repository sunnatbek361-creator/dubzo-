"""Gapi (gapi.uz) BULUT TTS adapteri.

Manba (rasmiy hujjat): https://console.gapi.uz/docs/tts.html va https://console.gapi.uz/docs/api.html
- POST {base}/v1/tts, sarlavha `Authorization: Bearer <token>`, JSON: text (<=4000), voice, role, style, format, sample_rate, dialect, hesitations, no_wait
- 200 -> audio fayl (X-Job-Id, X-Voice, X-Audio-Seconds, X-Cost-G); 202 -> {id, result_url} (2 daqiqada ulgurmasa), GET orqali olinadi
- Ovozlar: zebo(ayol, standart), doston(erkak), malika(ayol), jahongir(erkak); charos/sarvar — Click orqali birinchi to'ldirishdan keyin
- Narx: 1000 belgi = 3,2 g (bo'shliqlar bilan). Xatolar: {"error": kod, "hint": ...}; 429 insufficient_balance / rate_limited / too_many_active_jobs
- GET /v1/usage -> balance_g, available_g; GET /v1/tts/voices -> ovozlar ro'yxati (javob shakli hujjatda batafsil emas)

Hujjatda YO'Q: TTS uchun 429 Retry-After faqat umumiy limitlar bo'limida eslatilgan; /v1/tts/voices javob maydonlari.
"""
from __future__ import annotations

import asyncio
import datetime as dt
from pathlib import Path

from ..errors import (AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError)
from ..models import SynthOutput, TTSRequest, VoiceRef
from ..settings import GapiCfg
from .base import TTSProvider, split_text
from .voicelab import concat_wavs

FORMATS = {"mp3", "wav", "ogg"}
_TASHKENT = dt.timezone(dt.timedelta(hours=5))


def seconds_to_tashkent_midnight(now: dt.datetime | None = None) -> float:
    """Beta davrida balans har yarim tunda (Asia/Tashkent, UTC+5) to'ldiriladi."""
    now = (now or dt.datetime.now(dt.timezone.utc)).astimezone(_TASHKENT)
    nxt = (now + dt.timedelta(days=1)).replace(hour=0, minute=0, second=5, microsecond=0)
    return max(300.0, (nxt - now).total_seconds())


class GapiProvider(TTSProvider):
    name = "gapi"
    family = "gapi"
    languages = {"uz"}
    timeout = 130.0          # hujjat: so'rov audioni 2 daqiqagacha kutadi

    def __init__(self, cfg: GapiCfg, gate):
        super().__init__(gate)
        self.cfg = cfg
        self.name = "gapi" if cfg.index == 0 else f"gapi_{cfg.index}"
        self.cost_per_1k = cfg.cost_per_1k
        self.daily_char_limit = cfg.daily_char_limit
        self.available_g = -1.0       # -1 = noma'lum
        self._fetched = 0.0
        self._poll_interval = 2.0

    def configured(self) -> bool:
        return bool(self.cfg.token)

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        if language != "uz":
            return []
        v = [VoiceRef(self.name, "zebo", "female", "Zebo"), VoiceRef(self.name, "doston", "male", "Doston"),
             VoiceRef(self.name, "malika", "female", "Malika"), VoiceRef(self.name, "jahongir", "male", "Jahongir")]
        if self.cfg.agent_voices:
            v += [VoiceRef(self.name, "charos", "female", "Charos (agent)"), VoiceRef(self.name, "sarvar", "male", "Sarvar (agent)")]
        return v

    def cache_salt(self) -> str:
        c = self.cfg
        return f"{c.role}|{c.style}|{c.format}|{c.dialect}|{c.hesitations}"

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.cfg.token.reveal()}"}

    # ---- limit: g hisobida ----
    def quota_blocker(self, est_chars: int) -> str:
        need = est_chars / 1000.0 * self.cfg.g_per_1k
        if self.available_g >= 0 and self.available_g < need:
            return f"balans yetarli emas (bor {self.available_g:.1f} g, kerak ~{need:.1f} g)"
        return ""

    async def refresh(self, transport, max_age: float = 300.0) -> None:
        import time
        if time.time() - self._fetched < max_age:
            return
        r = await transport.request("GET", f"{self.cfg.base_url}/v1/usage", headers=self._headers(), timeout=15)
        self._fetched = time.time()
        if r.status == 200:
            d = r.json()
            val = d.get("available_g", d.get("balance_g"))
            self.available_g = float(val) if val is not None else -1.0
        elif r.status in (401, 403):
            raise AuthError(f"Gapi usage HTTP {r.status}")

    # ---- xatolar ----
    @staticmethod
    def _code(r) -> str:
        try:
            return str(r.json().get("error") or "")
        except Exception:
            return ""

    def _classify(self, r) -> Exception:
        st, code = r.status, self._code(r)
        if st == 429:
            if code == "insufficient_balance":
                return QuotaExceededError("Gapi: balans yetarli emas", seconds_to_tashkent_midnight())
            return RateLimitError(f"Gapi 429 {code}", r.retry_after() or (5.0 if code == "too_many_active_jobs" else 3.0))
        if st in (401, 403):
            return AuthError(f"Gapi ruxsat xatosi (HTTP {st} {code})")
        if st == 400:
            return InvalidRequestError(f"Gapi 400 {code}: {r.text(120)}")
        if st >= 500:      # jumladan 503 tts_voice_unavailable / no_runner_for_tts
            return TransientError(f"Gapi HTTP {st} {code}")
        return InvalidRequestError(f"Gapi HTTP {st} {code}")

    def _payload(self, text: str, voice: VoiceRef, fmt: str) -> dict:
        c = self.cfg
        p = {"text": text, "voice": voice.voice_id, "role": c.role, "style": c.style, "format": fmt}
        if c.dialect:
            p["dialect"] = c.dialect == "true"
        if c.hesitations:
            p["hesitations"] = c.hesitations == "true"
        return p

    @staticmethod
    def _is_audio(r) -> bool:
        ct = {k.lower(): v for k, v in r.headers.items()}.get("content-type", "")
        return ct.startswith("audio/") or (not ct and r.body[:1] not in (b"{", b"["))

    async def _one(self, text, voice, fmt, transport) -> bytes:
        r = await transport.request("POST", f"{self.cfg.base_url}/v1/tts", headers=self._headers(),
                                    json=self._payload(text, voice, fmt), timeout=self.timeout)
        if r.status == 200 and r.body and self._is_audio(r):
            return r.body
        if r.status == 202:
            return await self._poll(r, transport)
        if r.status == 200:
            raise TransientError("Gapi: 200 javobda audio yo'q")
        raise self._classify(r)

    async def _poll(self, accepted, transport) -> bytes:
        """202: audio hali tayyor emas. Hujjat: faylni result_url (yoki GET /v1/tts/{id}) dan olinadi."""
        d = accepted.json()
        url = d.get("result_url") or f"{self.cfg.base_url}/v1/tts/{d.get('id')}"
        for _ in range(30):
            await asyncio.sleep(self._poll_interval)
            r = await transport.request("GET", url, headers=self._headers(), timeout=30)
            if r.status == 200 and r.body and self._is_audio(r):
                return r.body
            if r.status == 200:
                st = (r.json() or {}).get("state")
                if st in ("queued", "running", None):
                    continue
                raise TransientError(f"Gapi: vazifa holati {st}")
            if r.status == 410:
                raise TransientError("Gapi: natija muddati o'tdi")
            raise self._classify(r)
        raise TransientError("Gapi: audio kutish vaqti tugadi")

    async def synthesize(self, text, voice, req: TTSRequest, out_dir: Path, stem: str, transport) -> SynthOutput:
        fmt = self.cfg.format if self.cfg.format in FORMATS else "mp3"
        chunks = split_text(text, self.cfg.max_chars)
        if len(chunks) > 1:
            fmt = "wav"          # bo'laklarni stdlib bilan ulash uchun
        blobs = [await self._one(c, voice, fmt, transport) for c in chunks]
        out = out_dir / f"{stem}.{fmt}"
        out.write_bytes(blobs[0] if len(blobs) == 1 else concat_wavs(blobs))
        return SynthOutput(out, len(text), fmt)

    async def check(self, transport) -> dict:
        r = await transport.request("GET", f"{self.cfg.base_url}/v1/tts/voices", headers=self._headers(), timeout=15)
        if r.status != 200:
            return {"ok": False, "detail": f"HTTP {r.status} {self._code(r)}"}
        self._fetched = 0.0
        try:
            await self.refresh(transport, max_age=0)
        except Exception:
            pass
        det = "token ishlaydi" + (f", balans {self.available_g:.1f} g" if self.available_g >= 0 else "")
        return {"ok": True, "detail": det, "remaining_g": self.available_g}
