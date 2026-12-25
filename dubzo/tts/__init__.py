"""Multi-provider TTS: ElevenLabs (bir nechta akkaunt), VoiceLab, Gapi, Edge-TTS."""
from __future__ import annotations

import os
import threading
from pathlib import Path

from . import redact
from .cache import AudioCache
from .gate import Gate
from .health import DbUsage, MemoryUsage, Stats
from .http import AiohttpTransport
from .manager import TTSManager
from .models import ScriptLine, ScriptResult, SpeakerInfo, VoiceRef
from .providers import EdgeProvider, ElevenLabsProvider, GapiProvider, GapiringProvider, VoiceLabProvider
from .settings import Env, load_elevenlabs_accounts, load_gapi_accounts, load_gapiring, load_voicelab_accounts
from .voices import DbBindings, MemoryBindings

__all__ = ["TTSManager", "ScriptLine", "ScriptResult", "SpeakerInfo", "VoiceRef", "build_manager",
           "get_manager", "engine_active", "reset_manager", "VERSION"]

_lock = threading.Lock()
_manager: TTSManager | None = None


VERSION = "2026-12-08 · ko'p akkaunt + bot orqali kalit"


def _env(db_module=None) -> Env:
    from . import keystore
    return Env(override=db_module.get_setting if db_module else None,
               secrets=keystore.apply_for_env(Env, db_module) if db_module else None)


def build_manager(env: Env | None = None, db_module=None, transport=None, edge_voices: dict | None = None) -> TTSManager:
    redact.install_log_redaction()
    env = env or _env(db_module)
    for k in ("BOT_TOKEN", "GROQ_API_KEY", "AZURE_TRANSLATOR_KEY"):
        redact.register(env.raw_env(k))
    providers = []
    for vl in load_voicelab_accounts(env):
        redact.register(vl.key.reveal())
        providers.append(VoiceLabProvider(vl, Gate(vl.max_concurrency, 0.05)))
    if not providers:                       # sozlanmagan bo'lsa ham admin panelda ko'rinadi
        from .settings import VoiceLabCfg
        from .redact import Secret
        providers.append(VoiceLabProvider(VoiceLabCfg(key=Secret("")), Gate(1)))
    gapis = load_gapi_accounts(env)
    for g in gapis:
        redact.register(g.token.reveal())
        providers.append(GapiProvider(g, Gate(g.max_concurrency, 0.05)))
    if not gapis:
        from .settings import GapiCfg
        from .redact import Secret
        providers.append(GapiProvider(GapiCfg(token=Secret("")), Gate(1)))
    providers.append(GapiringProvider(load_gapiring(env), Gate(1)))
    model = env.get("elevenlabs_model", "eleven_v3")
    for acc in load_elevenlabs_accounts(env):
        providers.append(ElevenLabsProvider(acc, Gate(acc.max_concurrency, 0.1), model,
                                            env.float("ELEVENLABS_COST_PER_1K", 0.0)))
    providers.append(EdgeProvider(Gate(8), edge_voices))
    cache = AudioCache(env.raw_env("TTS_CACHE_DIR", "tts_cache"),
                       ttl_days=env.float("TTS_CACHE_TTL_DAYS", 14), max_mb=env.float("TTS_CACHE_MAX_MB", 300))
    if db_module:
        bindings, usage = DbBindings(db_module), DbUsage(db_module)
    else:
        bindings, usage = MemoryBindings(), MemoryUsage()
    return TTSManager(providers, env, transport or AiohttpTransport(), cache=cache, bindings=bindings,
                      usage=usage, stats=Stats(usage), put_setting=db_module.set_setting if db_module else None)


def get_manager() -> TTSManager:
    global _manager
    with _lock:
        if _manager is None:
            import db
            try:
                import pipeline
                edge_voices = pipeline.VOICES
            except Exception:
                edge_voices = None
            _manager = build_manager(db_module=db, edge_voices=edge_voices)
        return _manager


def reset_manager():
    global _manager
    with _lock:
        _manager = None


def engine_active(db_module=None) -> bool:
    """TTS_ENGINE=legacy -> eski yo'l; manager -> yangi; auto -> yangi kalit/provayder sozlangan bo'lsa yangi."""
    env = _env(db_module)
    mode = env.get("tts_engine", "auto").lower()
    if mode == "legacy":
        return False
    if mode == "manager":
        return True
    if load_voicelab_accounts(env):
        return True
    if any(a.index >= 1 for a in load_elevenlabs_accounts(env)):
        return True
    if load_gapi_accounts(env):
        return True
    return GapiringProvider(load_gapiring(env), Gate(1)).configured()
