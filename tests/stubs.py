"""fastapi/aiogram/aiohttp yo'q muhitda api.py ni import qilish uchun yengil soxta modullar (faqat testlar uchun)."""
import sys
import types
from unittest.mock import MagicMock


class HTTPException(Exception):
    def __init__(self, status_code, detail=None):
        super().__init__(f"{status_code} {detail}")
        self.status_code, self.detail = status_code, detail


class FakeRequest:
    def __init__(self, body: bytes = b"", headers: dict | None = None):
        self._body, self.headers = body, {k.lower(): v for k, v in (headers or {}).items()}

    async def stream(self):
        for i in range(0, len(self._body), 1 << 20):
            yield self._body[i:i + (1 << 20)]


class FileResponse:
    def __init__(self, path, media_type=None, headers=None, **kw):
        self.path, self.media_type, self.headers = str(path), media_type, dict(headers or {})


def install():
    if "aiohttp" not in sys.modules:
        try:
            import aiohttp  # noqa
        except ImportError:
            m = types.ModuleType("aiohttp")
            for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
                setattr(m, n, type(n, (Exception,), {}))
            sys.modules["aiohttp"] = m
    try:
        import fastapi  # noqa
    except ImportError:
        fa = types.ModuleType("fastapi")

        class FastAPI:
            def __init__(self, *a, **k):
                pass

            def _dec(self, *a, **k):
                return lambda f: f
            get = post = delete = put = _dec

            def add_middleware(self, *a, **k):
                pass

            def add_exception_handler(self, *a, **k):
                pass

            def mount(self, *a, **k):
                pass
        fa.FastAPI, fa.HTTPException, fa.Request = FastAPI, HTTPException, FakeRequest
        fa.Header = lambda default="": default
        resp = types.ModuleType("fastapi.responses")
        resp.FileResponse = FileResponse
        resp.RedirectResponse = type("RedirectResponse", (), {"__init__": lambda self, url, status_code=302, headers=None: setattr(self, "url", url) or setattr(self, "status_code", status_code)})
        resp.JSONResponse = type("JSONResponse", (), {"__init__": lambda self, c, status_code=200, **k: setattr(self, "content", c) or setattr(self, "status_code", status_code)})
        exc = types.ModuleType("fastapi.exceptions")
        exc.RequestValidationError = type("RequestValidationError", (Exception,), {})
        sys.modules["fastapi.exceptions"] = exc
        static = types.ModuleType("fastapi.staticfiles")
        static.StaticFiles = lambda *a, **k: None
        sys.modules.update({"fastapi": fa, "fastapi.responses": resp, "fastapi.staticfiles": static})
    try:
        import aiogram  # noqa
    except ImportError:
        for name in ("aiogram", "aiogram.types", "aiogram.fsm", "aiogram.fsm.storage", "aiogram.fsm.storage.memory",
                     "aiogram.client", "aiogram.client.session", "aiogram.client.session.aiohttp",
                     "aiogram.client.telegram", "aiogram.exceptions", "aiogram.filters", "aiogram.fsm.context",
                     "aiogram.fsm.state"):
            sys.modules[name] = MagicMock()
