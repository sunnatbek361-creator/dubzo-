"""fastapi/aiogram/og'ir modullar o'rniga yengil soxta modullar: api.py FUNKSIYALARINI (auth, premium, play) to'g'ridan-to'g'ri chaqirib
mantiqni sinash uchun. HTTP qatlami (Range, starlette FileResponse) bu yerda TEKSHIRILMAYDI."""
import sys
import types


class _HTTPException(Exception):
    def __init__(self, status_code=500, detail=""):
        super().__init__(f"{status_code} {detail}")
        self.status_code, self.detail = status_code, detail


class _FastAPI:
    def __init__(self, *a, **k):
        pass

    def _dec(self, *a, **k):
        return lambda f: f
    get = post = put = delete = middleware = on_event = exception_handler = _dec

    def add_middleware(self, *a, **k):
        pass

    def add_exception_handler(self, *a, **k):
        pass

    def mount(self, *a, **k):
        pass


class _FileResponse:
    def __init__(self, path, media_type=None, headers=None, **k):
        self.path, self.media_type, self.headers = path, media_type, headers or {}


def install():
    def mod(name, **attrs):
        m = types.ModuleType(name)
        m.__dict__.update(attrs)
        sys.modules[name] = m
        return m
    mod("aiogram", Bot=object, Dispatcher=object, Router=object, F=object())
    mod("aiogram.types", LabeledPrice=lambda **k: k, Update=object)
    mod("fastapi", FastAPI=_FastAPI, Header=lambda *a, **k: "", HTTPException=_HTTPException, Request=object)
    mod("fastapi.responses", FileResponse=_FileResponse, RedirectResponse=object, JSONResponse=object)
    mod("fastapi.exceptions", RequestValidationError=type("RequestValidationError", (Exception,), {}))
    mod("fastapi.staticfiles", StaticFiles=lambda **k: None)
    mod("runner", Job=object, bot=None, queue=None, parse_chat_id=lambda x: None)
    mod("pipeline", probe_duration=lambda p: 0.0, shrink=lambda p, mb: p)
    mod("cloud_dub", dub=None)
    mod("library", store_episode=None, store_dub=None, schedule_series_backup=lambda sid: None)
    mod("jobs", tracker=types.SimpleNamespace())
