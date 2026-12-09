"""HTTP qatlami: provayderlar shu kichik interfeys orqali ishlaydi (testda almashtiriladi)."""
from __future__ import annotations

import asyncio
import json as _json
from dataclasses import dataclass, field
from typing import Protocol

from .errors import TransientError
from .redact import scrub


@dataclass
class HttpResponse:
    status: int
    body: bytes = b""
    headers: dict = field(default_factory=dict)

    def text(self, limit: int = 400) -> str:
        return scrub(self.body[:limit * 4].decode("utf-8", "replace"))[:limit]

    def json(self):
        return _json.loads(self.body.decode("utf-8"))

    def retry_after(self) -> float | None:
        v = {k.lower(): x for k, x in self.headers.items()}.get("retry-after")
        try:
            return max(0.0, float(v)) if v is not None else None
        except ValueError:
            return None


class Transport(Protocol):
    async def request(self, method: str, url: str, *, headers: dict | None = None,
                      json: dict | None = None, form: dict | None = None,
                      timeout: float = 60.0) -> HttpResponse: ...

    async def aclose(self) -> None: ...


class AiohttpTransport:
    """aiohttp bilan. Har bir event loop uchun alohida sessiya (bot har ish uchun asyncio.run ishlatadi)."""

    def __init__(self):
        self._sessions: dict[int, object] = {}

    async def _session(self):
        import aiohttp
        loop_id = id(asyncio.get_running_loop())
        s = self._sessions.get(loop_id)
        if s is None or s.closed:
            s = aiohttp.ClientSession(trust_env=True)
            self._sessions[loop_id] = s
        return s

    async def request(self, method, url, *, headers=None, json=None, form=None, timeout=60.0) -> HttpResponse:
        import aiohttp
        session = await self._session()
        data = None
        if form is not None:
            # hujjatlar --form (multipart/form-data) ishlatadi; faqat matnli maydonlarda aiohttp urlencoded yuborardi
            try:
                data = aiohttp.FormData(default_to_multipart=True)
                multipart_ok = True
            except TypeError:          # eski aiohttp: content_type berilgan maydon multipart'ga majbur qiladi
                data = aiohttp.FormData()
                multipart_ok = False
            for k, v in form.items():
                if multipart_ok:
                    data.add_field(k, str(v))
                else:
                    data.add_field(k, str(v), content_type="text/plain; charset=utf-8")
        try:
            async with session.request(
                method, url, headers=headers, json=json, data=data,
                timeout=aiohttp.ClientTimeout(total=timeout),
            ) as r:
                body = await r.read()
                return HttpResponse(r.status, body, dict(r.headers))
        except asyncio.TimeoutError as e:
            raise TransientError("HTTP timeout") from e
        except aiohttp.ClientError as e:
            raise TransientError(f"HTTP xato: {type(e).__name__}: {str(e)[:120]}") from e

    async def aclose(self) -> None:
        s = self._sessions.pop(id(asyncio.get_running_loop()), None)
        if s is not None and not s.closed:
            await s.close()
