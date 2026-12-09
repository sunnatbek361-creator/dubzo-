"""Doimiy personaj->ovoz bog'lamalari va ovoz tembri toifasi (admin qo'lda o'zgartirishi mumkin)."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass


@dataclass
class Binding:
    scope: str
    speaker: str
    voice_ref: str
    gender: str = "neutral"
    confidence: float = 0.0
    source: str = "auto"      # auto | admin


class MemoryBindings:
    def __init__(self):
        self._lock = threading.Lock()
        self._d: dict[tuple[str, str], Binding] = {}

    def get(self, scope: str, speaker: str) -> Binding | None:
        with self._lock:
            return self._d.get((scope, speaker))

    def set(self, b: Binding):
        with self._lock:
            self._d[(b.scope, b.speaker)] = b

    def delete(self, scope: str, speaker: str):
        with self._lock:
            self._d.pop((scope, speaker), None)

    def list(self, scope: str) -> list[Binding]:
        with self._lock:
            return [b for (s, _), b in self._d.items() if s == scope]


class DbBindings:
    """db.py dagi tts_voice_map jadvali bilan (qayta ishga tushganda saqlanadi)."""

    def __init__(self, db_module):
        self.db = db_module

    def get(self, scope: str, speaker: str) -> Binding | None:
        r = self.db.tts_binding_get(scope, speaker)
        return Binding(**r) if r else None

    def set(self, b: Binding):
        self.db.tts_binding_set(b.scope, b.speaker, b.voice_ref, b.gender, b.confidence, b.source, int(time.time()))

    def delete(self, scope: str, speaker: str):
        self.db.tts_binding_delete(scope, speaker)

    def list(self, scope: str) -> list[Binding]:
        return [Binding(**r) for r in self.db.tts_binding_list(scope)]


class VoiceOverrides:
    """Admin belgilagan ovoz toifalari: {voice_ref: male|female|neutral}. Sozlama (baza) ichida JSON."""
    KEY = "tts_voice_gender"

    def __init__(self, getter, putter):
        self._get, self._put = getter, putter

    def all(self) -> dict:
        try:
            d = json.loads(self._get(self.KEY) or "{}")
            return d if isinstance(d, dict) else {}
        except (ValueError, TypeError):
            return {}

    def set(self, ref: str, gender: str):
        d = self.all()
        if gender == "auto":
            d.pop(ref, None)
        else:
            d[ref] = gender
        self._put(self.KEY, json.dumps(d, ensure_ascii=False))
