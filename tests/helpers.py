import copy
import io
import os
import sys
import tempfile
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
os.environ.setdefault("BOT_TOKEN", "123456:TESTTOKEN_TESTTOKEN_TESTTOKEN_12345")
os.environ.setdefault("DB_PATH", os.path.join(tempfile.gettempdir(), f"dubzo_test_{os.getpid()}.db"))

from tts.errors import TransientError, TTSError           # noqa: E402
from tts.gate import Gate                                  # noqa: E402
from tts.http import HttpResponse                          # noqa: E402
from tts.models import SynthOutput, VoiceRef               # noqa: E402
from tts.providers.base import TTSProvider                 # noqa: E402


def wav_bytes(frames=800, rate=16000) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * frames)
    return buf.getvalue()


class FakeTransport:
    """handler(method, url, headers, json, form) -> HttpResponse | Exception. Barcha so'rovlar self.calls da."""

    def __init__(self, handler):
        self.handler = handler
        self.calls = []
        self.closed = 0

    async def request(self, method, url, *, headers=None, json=None, form=None, timeout=60.0):
        self.calls.append({"method": method, "url": url, "headers": dict(headers or {}), "json": copy.deepcopy(json), "form": dict(form) if form else form})
        r = self.handler(method, url, headers or {}, json, form)
        if isinstance(r, Exception):
            raise r
        return r

    async def aclose(self):
        self.closed += 1


class FakeProvider(TTSProvider):
    """Skriptlangan provayder: outcomes — har chaqiruv uchun Exception yoki None (muvaffaqiyat)."""

    def __init__(self, name, family=None, voices=None, outcomes=None, languages=("uz",), cost=0.0, concurrency=4):
        super().__init__(Gate(concurrency))
        self.name = name
        self.family = family or name
        self.languages = set(languages)
        self.cost_per_1k = cost
        self._voices = voices if voices is not None else [VoiceRef(name, "m", "male"), VoiceRef(name, "f", "female")]
        self.outcomes = list(outcomes or [])
        self.default_outcome = None
        self.calls = []
        self.active = 0
        self.max_active = 0
        self._ok = True
        self.timeout = 5.0
        self.remaining_chars = -1
        self.delay = 0.0

    def configured(self):
        return self._ok

    def voices(self, language="uz"):
        return list(self._voices)

    def quota_blocker(self, est_chars):
        if self.remaining_chars >= 0 and est_chars > self.remaining_chars:
            return "limit yetarli emas"
        return ""

    async def synthesize(self, text, voice, req, out_dir, stem, transport):
        import asyncio
        self.calls.append((text, voice.ref, req.speed, dict(req.params)))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            if self.delay:
                await asyncio.sleep(self.delay)
            out = self.outcomes.pop(0) if self.outcomes else self.default_outcome
            if isinstance(out, Exception):
                raise out
            p = Path(out_dir) / f"{stem}.mp3"
            p.write_bytes(b"ID3" + text.encode("utf-8") + voice.ref.encode())
            return SynthOutput(p, len(text), "mp3")
        finally:
            self.active -= 1
