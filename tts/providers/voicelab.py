"""VoiceLab / Aisha TTS adapteri.

Manba (rasmiy hujjat): https://aisha.group/en/api-documentation/text-to-speech
- POST {base}/api/v1/tts/post/  (form: transcript, language, model, mood, speed, voice_id), sarlavha X-Api-Key
- 201 -> {"audio_path": "/media/tts_audios/<id>.wav"}; 400 noto'g'ri; 401 custom ovoz uchun auth; 402 balans yetarli emas; 503 vaqtincha yo'q
- Limit: API kalit bilan 1000 belgi; speed 0 yoki 0.5-2.0; ichki ovoz: Gulnoza (faqat uz); voice_id — foydalanuvchining READY custom ovozi

HUJJATDA YO'Q (jonli testda tasdiqlang): audio_path ni yuklab olish URL'i. Kutilgan: {base}{audio_path}.
Hujjatda ovozlar ro'yxati endpointi va Gulnoza jinsi ko'rsatilmagan — shuning uchun jins admin sozlamasidan olinadi.
"""
from __future__ import annotations

import io
import wave
from pathlib import Path
from urllib.parse import urlparse

from ..errors import (AuthError, InvalidRequestError, QuotaExceededError, RateLimitError, TransientError)
from ..models import SynthOutput, TTSRequest, VoiceRef
from ..settings import VoiceLabCfg
from .base import TTSProvider, split_text

BUILTIN = "gulnoza"


def key_problem(k: str) -> str:
    """Kalit matnida ko'zga tashlanadigan nuqson bo'lsa sababini qaytaradi (qiymatning o'zini emas)."""
    if not k:
        return "bo'sh"
    if "..." in k or "…" in k:
        return "ichida '...' bor (shablon/qisqartirilgan qiymat saqlangan)"
    if any(ch.isspace() for ch in k):
        return "ichida bo'sh joy/yangi qator bor"
    if k[0] in "\"'`" or k[-1] in "\"'`":
        return "tirnoq belgisi bilan saqlangan"
    if len(k) < 16:
        return f"juda qisqa ({len(k)} belgi)"
    if not k.isascii():
        return "ASCII bo'lmagan belgilar bor"
    return ""


class VoiceLabProvider(TTSProvider):
    name = "voicelab"
    family = "voicelab"
    languages = {"uz", "ru", "en"}
    timeout = 120.0

    def __init__(self, cfg: VoiceLabCfg, gate):
        super().__init__(gate)
        self.cfg = cfg
        self.name = "voicelab" if cfg.index == 0 else f"voicelab_{cfg.index}"
        self.cost_per_1k = cfg.cost_per_1k
        self.daily_char_limit = cfg.daily_char_limit

    def configured(self) -> bool:
        return bool(self.cfg.key)

    def voices(self, language: str = "uz") -> list[VoiceRef]:
        c = self.cfg
        out = []
        for gender, vid in (("male", c.voice_male), ("female", c.voice_female), ("neutral", c.voice_neutral)):
            if vid and vid.isdigit():
                out.append(VoiceRef(self.name, vid, gender, f"custom #{vid}"))
        if language == "uz":
            out.append(VoiceRef(self.name, BUILTIN, c.builtin_gender, "Gulnoza (ichki)"))
        else:
            # hujjat: en/ru uchun model/mood/speed yuborilmaydi — provayderning standart ovozi
            out.append(VoiceRef(self.name, "default", "neutral", f"standart ({language})"))
        return out

    def cache_salt(self) -> str:
        return self.cfg.mood

    def _headers(self) -> dict:
        return {"X-Api-Key": self.cfg.key.reveal(), "Accept-Language": "uz"}

    def _form(self, chunk: str, voice: VoiceRef, req: TTSRequest) -> dict:
        f = {"transcript": chunk, "language": req.language}
        if req.language == "uz":
            speed = req.speed if 0.5 <= req.speed <= 2.0 else 1.0
            f["speed"] = f"{speed:.2f}"
            if voice.voice_id.isdigit():
                f["voice_id"] = voice.voice_id          # custom ovoz: mood yuborilmaydi
            else:
                f["model"] = "Gulnoza"
                f["mood"] = self.cfg.mood
        elif voice.voice_id.isdigit():
            f["voice_id"] = voice.voice_id
        return f

    def _classify(self, status: int, r) -> Exception:
        if status == 402:
            return QuotaExceededError("VoiceLab: balans yetarli emas (402)", 1800.0)
        if status in (401, 403):
            return AuthError(f"VoiceLab ruxsat xatosi (HTTP {status})")
        if status == 400:
            return InvalidRequestError(f"VoiceLab 400: {r.text(150)}")
        if status == 429:
            return RateLimitError("VoiceLab 429", r.retry_after() or 3.0)
        if status >= 500:
            return TransientError(f"VoiceLab HTTP {status}")
        return InvalidRequestError(f"VoiceLab HTTP {status}: {r.text(120)}")

    def _audio_url(self, path: str) -> tuple[str, dict]:
        if path.startswith(("http://", "https://")):
            same = urlparse(path).netloc == urlparse(self.cfg.base_url).netloc
            return path, ({"X-Api-Key": self.cfg.key.reveal()} if same else {})
        return f"{self.cfg.base_url}{path if path.startswith('/') else '/' + path}", {"X-Api-Key": self.cfg.key.reveal()}

    async def _one(self, chunk, voice, req, transport) -> bytes:
        r = await transport.request("POST", f"{self.cfg.base_url}/api/v1/tts/post/", headers=self._headers(),
                                    form=self._form(chunk, voice, req), timeout=self.timeout)
        if r.status != 201 and r.status != 200:
            raise self._classify(r.status, r)
        try:
            path = r.json()["audio_path"]
        except Exception as e:
            raise TransientError("VoiceLab: javobda audio_path yo'q") from e
        url, hdr = self._audio_url(path)
        a = await transport.request("GET", url, headers=hdr, timeout=self.timeout)
        if a.status != 200 or not a.body:
            raise TransientError(f"VoiceLab: audio yuklanmadi (HTTP {a.status})")
        return a.body

    async def synthesize(self, text, voice, req, out_dir: Path, stem: str, transport) -> SynthOutput:
        chunks = split_text(text, self.cfg.max_chars)
        blobs = [await self._one(c, voice, req, transport) for c in chunks]
        out = out_dir / f"{stem}.wav"
        out.write_bytes(blobs[0] if len(blobs) == 1 else concat_wavs(blobs))
        return SynthOutput(out, len(text), "wav")

    async def check(self, transport) -> dict:
        """Haqiqiy tekshiruv (5 belgilik "Salom" — deyarli bepul): kalit + balans + tarmoq + audio yuklab olish,
        har bosqich alohida aytiladi (shunda "aloqa yo'q" sababi aniq ko'rinadi)."""
        host = urlparse(self.cfg.base_url).netloc or self.cfg.base_url
        bad = key_problem(self.cfg.key.reveal())
        if bad:      # serverga yubormasdan, kalit matnining o'zi buzuqligini aniq aytamiz (kalit ko'rsatilmaydi)
            return {"ok": False, "detail": f"saqlangan kalit matni noto'g'ri: {bad}. Panel (space.aisha.group → API keys) dan "
                                           "kalitni to'liq nusxalab /importkeys bilan qayta kiriting"}
        form = {"transcript": "Salom", "language": "uz", "speed": "1.00", "model": "Gulnoza", "mood": self.cfg.mood}
        try:
            r = await transport.request("POST", f"{self.cfg.base_url}/api/v1/tts/post/", headers=self._headers(),
                                        form=form, timeout=45)
        except Exception as e:
            return {"ok": False, "detail": f"{host} ga ulanib bo'lmadi (internet/DNS/proxy): {str(e)[:140]}"}
        hints = {401: "kalit noto'g'ri yoki o'chirilgan", 403: "kalit noto'g'ri yoki ruxsat yo'q",
                 402: "balans yetarli emas — aisha.group da hisobni to'ldiring", 503: "xizmat vaqtincha ishlamayapti, keyinroq urinib ko'ring",
                 400: "so'rov rad etildi (VOICELAB_MOOD/til sozlamasini tekshiring)", 404: "manzil noto'g'ri — VOICELAB_BASE_URL ni tekshiring"}
        if r.status not in (200, 201):
            return {"ok": False, "detail": f"POST /api/v1/tts/post → HTTP {r.status} ({hints.get(r.status, 'noma`lum xato')}): {r.text(100)}"}
        try:
            path = r.json()["audio_path"]
        except Exception:
            return {"ok": False, "detail": f"POST {r.status} bo'ldi, lekin javobda audio_path yo'q: {r.text(100)}"}
        url, hdr = self._audio_url(path)
        try:
            a = await transport.request("GET", url, headers=hdr, timeout=45)
        except Exception as e:
            return {"ok": False, "detail": f"Ovoz yaratildi, lekin faylni yuklab bo'lmadi ({urlparse(url).netloc}): {str(e)[:120]}"}
        if a.status != 200 or not a.body:
            return {"ok": False, "detail": f"Ovoz yaratildi, fayl yuklanmadi: GET {url[:80]} → HTTP {a.status}"}
        return {"ok": True, "detail": f"to'liq ishlaydi: POST {r.status} ✓, audio {len(a.body) // 1024} KB ✓ ({host})"}


def concat_wavs(blobs: list[bytes]) -> bytes:
    """Bir xil parametrli WAV'larni ketma-ket ulaydi (faqat stdlib)."""
    frames, params = [], None
    for b in blobs:
        with wave.open(io.BytesIO(b), "rb") as w:
            p = w.getparams()[:3]
            if params is None:
                params = w.getparams()
            elif p != params[:3]:
                raise TransientError("VoiceLab: WAV bo'laklari parametrlari mos emas")
            frames.append(w.readframes(w.getnframes()))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as o:
        o.setnchannels(params.nchannels)
        o.setsampwidth(params.sampwidth)
        o.setframerate(params.framerate)
        for f in frames:
            o.writeframes(f)
    return buf.getvalue()
