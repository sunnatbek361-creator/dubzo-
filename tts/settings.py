"""TTS sozlamalari: kalitlar FAQAT muhit (.env / Railway Variables) dan; yoqish/o'chirish va rejim — admin (baza) dan."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Callable

from .redact import Secret

from .keystore import MAX_ACC as MAX_EL_ACCOUNTS  # *_API_KEY_1 ... _N (standart 100; MAX_KEYS_PER_SERVICE bilan o'zgaradi)


class Env:
    """get(): admin (baza) > muhit > standart. secret(): faqat muhit."""

    def __init__(self, env: dict | None = None, override: Callable[[str], str | None] | None = None,
                 secrets: Callable[[str], str | None] | None = None):
        self.env = os.environ if env is None else env
        self.override = override
        self.secrets = secrets          # admin bot orqali kiritgan kalitlar (muhitdan ustun)

    def get(self, key: str, default: str = "") -> str:
        k = key.lower()
        if self.override:
            try:
                v = self.override(k)
            except Exception:
                v = None
            if v not in (None, ""):
                return str(v)
        v = self.env.get(k.upper())
        return default if v in (None, "") else str(v).strip()

    def raw_env(self, key: str, default: str = "") -> str:
        v = self.env.get(key.upper())
        return default if v in (None, "") else str(v).strip()

    def secret(self, key: str) -> Secret:
        v = ""
        if self.secrets:
            try:
                v = self.secrets(key) or ""
            except Exception:
                v = ""
        return Secret(v or self.raw_env(key))

    def flag(self, key: str, default: bool = True) -> bool:
        v = self.get(key, "1" if default else "0").lower()
        return v not in ("0", "off", "false", "no", "")

    def int(self, key: str, default: int) -> int:
        try:
            return int(float(self.get(key, str(default))))
        except ValueError:
            return default

    def float(self, key: str, default: float) -> float:
        try:
            return float(self.get(key, str(default)))
        except ValueError:
            return default

    def csv(self, key: str) -> list[str]:
        raw = self.get(key).replace(";", ",").replace("\n", ",").replace(" ", ",")
        seen, out = set(), []
        for x in raw.split(","):
            x = x.strip()
            if x and x not in seen:
                seen.add(x)
                out.append(x)
        return out


@dataclass
class ElevenAccountCfg:
    index: int
    key: Secret
    label: str
    voices_male: list = field(default_factory=list)
    voices_female: list = field(default_factory=list)
    voices_neutral: list = field(default_factory=list)
    max_concurrency: int = 2
    min_reserve_chars: int = 500
    daily_char_limit: int = 0     # 0 = mahalliy limit yo'q (API'dagi limit ishlaydi)

    @property
    def name(self) -> str:
        return f"elevenlabs_{self.index}"


def load_elevenlabs_accounts(e: Env) -> list[ElevenAccountCfg]:
    accounts: list[ElevenAccountCfg] = []
    seen_keys: set[str] = set()
    for n in range(1, MAX_EL_ACCOUNTS + 1):
        key = e.secret(f"ELEVENLABS_API_KEY_{n}")
        if not key or key.reveal() in seen_keys:
            continue
        seen_keys.add(key.reveal())
        accounts.append(ElevenAccountCfg(
            index=n, key=key,
            label=e.raw_env(f"ELEVENLABS_ACCOUNT_{n}_LABEL", f"account {n}"),
            voices_male=e.csv(f"ELEVENLABS_ACCOUNT_{n}_VOICES_MALE"),
            voices_female=e.csv(f"ELEVENLABS_ACCOUNT_{n}_VOICES_FEMALE"),
            voices_neutral=e.csv(f"ELEVENLABS_ACCOUNT_{n}_VOICES_NEUTRAL"),
            max_concurrency=max(1, e.int(f"ELEVENLABS_ACCOUNT_{n}_MAX_CONCURRENCY", 2)),
            min_reserve_chars=max(0, e.int(f"ELEVENLABS_ACCOUNT_{n}_MIN_RESERVE", 500)),
            daily_char_limit=max(0, e.int(f"ELEVENLABS_ACCOUNT_{n}_DAILY_CHAR_LIMIT", 0)),
        ))
    # Eski bitta-kalitli sozlama (ELEVENLABS_API_KEY yoki /set elevenlabs_api_key): faqat raqamli kalitlar bo'lmasa
    if not accounts:
        legacy = Secret(e.raw_env("ELEVENLABS_API_KEY") or (e.override("elevenlabs_api_key") if e.override else "") or "")
        if legacy:
            accounts.append(ElevenAccountCfg(
                index=0, key=legacy, label="legacy",
                voices_male=e.csv("el_voices_male"), voices_female=e.csv("el_voices_female"),
                max_concurrency=max(1, e.int("ELEVENLABS_ACCOUNT_0_MAX_CONCURRENCY", 2)),
            ))
    return accounts


@dataclass
class VoiceLabCfg:
    key: Secret
    index: int = 0              # 0 = eski bitta kalit (nomi "voicelab"); 1..N = "voicelab_N"
    label: str = ""
    base_url: str = "https://back.aisha.group"   # rasmiy hujjat: Base URL
    voice_male: str = ""        # tayyor (READY) custom voice_id — butun son
    voice_female: str = ""
    voice_neutral: str = ""
    builtin_gender: str = "neutral"   # hujjat Gulnoza jinsini aytmaydi: admin belgilaydi
    mood: str = "Neutral"
    max_chars: int = 1000       # hujjat: API kalit bilan 1000 belgi
    max_concurrency: int = 2
    cost_per_1k: float = 0.0
    daily_char_limit: int = 0


@dataclass
class GapiringCfg:
    model: str = "edge"         # edge (117 MB) | large (346 MB)
    path: str = ""
    role: str = ""
    manner: str = ""
    normalize: str = "literary"
    dictionary: bool = False
    max_concurrency: int = 1


def _name(prefix: str, index: int) -> str:
    return prefix if index == 0 else f"{prefix}_{index}"


def load_voicelab_accounts(e: Env) -> list[VoiceLabCfg]:
    """VOICELAB_API_KEY_1..9 (har biri alohida akkaunt); raqamli kalit bo'lmasa — eski VOICELAB_API_KEY (nomi 'voicelab')."""
    bg = e.raw_env("VOICELAB_BUILTIN_GENDER", "neutral").lower()
    out, seen = [], set()

    def make(index: int, key: Secret) -> VoiceLabCfg:
        pre = f"VOICELAB_ACCOUNT_{index}_" if index else "VOICELAB_"
        return VoiceLabCfg(
            key=key, index=index, label=e.raw_env(f"VOICELAB_ACCOUNT_{index}_LABEL", f"akkaunt {index}") if index else "asosiy",
            base_url=e.raw_env("VOICELAB_BASE_URL", "https://back.aisha.group").rstrip("/"),
            voice_male=e.raw_env(pre + "VOICE_MALE"), voice_female=e.raw_env(pre + "VOICE_FEMALE"),
            voice_neutral=e.raw_env(pre + "VOICE_NEUTRAL"),
            builtin_gender=bg if bg in ("male", "female", "neutral") else "neutral",
            mood=e.raw_env("VOICELAB_MOOD", "Neutral"),
            max_chars=max(50, e.int("VOICELAB_MAX_CHARS", 1000)),
            max_concurrency=max(1, e.int(f"VOICELAB_ACCOUNT_{index}_MAX_CONCURRENCY" if index else "VOICELAB_MAX_CONCURRENCY",
                                         e.int("VOICELAB_MAX_CONCURRENCY", 2))),
            cost_per_1k=e.float("VOICELAB_COST_PER_1K", 0.0),
            daily_char_limit=max(0, e.int(f"VOICELAB_ACCOUNT_{index}_DAILY_CHAR_LIMIT" if index else "VOICELAB_DAILY_CHAR_LIMIT",
                                          e.int("VOICELAB_DAILY_CHAR_LIMIT", 0))))

    for n in range(1, MAX_EL_ACCOUNTS + 1):
        key = e.secret(f"VOICELAB_API_KEY_{n}")
        if key and key.reveal() not in seen:
            seen.add(key.reveal())
            out.append(make(n, key))
    if not out:
        key = e.secret("VOICELAB_API_KEY")
        if key:
            out.append(make(0, key))
    return out


def load_voicelab(e: Env) -> VoiceLabCfg:
    """Moslik uchun: birinchi akkaunt (yoki kalitsiz bo'sh sozlama)."""
    accs = load_voicelab_accounts(e)
    return accs[0] if accs else VoiceLabCfg(key=Secret(""))


def load_gapiring(e: Env) -> GapiringCfg:
    return GapiringCfg(
        model=e.raw_env("GAPIRING_MODEL", "edge"), path=e.raw_env("GAPIRING_PATH"),
        role=e.raw_env("GAPIRING_ROLE"), manner=e.raw_env("GAPIRING_MANNER"),
        normalize=e.raw_env("GAPIRING_NORMALIZE", "literary"),
        dictionary=e.raw_env("GAPIRING_DICTIONARY", "0").lower() in ("1", "true", "yes", "on"),
        max_concurrency=1,
    )


@dataclass
class GapiCfg:
    """Gapi bulut API (rasmiy hujjat: https://console.gapi.uz/docs/tts.html)."""
    token: Secret
    index: int = 0              # 0 = eski bitta token (nomi "gapi"); 1..N = "gapi_N"
    label: str = ""
    base_url: str = "https://console.gapi.uz"
    role: str = "operator"        # operator | assistant
    style: str = "neutral"        # neutral | warm | cheerful | calm | empathetic
    format: str = "mp3"           # mp3 | wav | ogg
    dialect: str = ""             # bo'sh = API standarti (hujjat: false bo'lmasa yoqilgan); true/false
    hesitations: str = ""         # bo'sh = API standarti (o'chiq)
    agent_voices: bool = False    # charos/sarvar: Click orqali birinchi to'ldirishdan keyin ochiladi
    max_chars: int = 4000
    max_concurrency: int = 2
    cost_per_1k: float = 0.0
    daily_char_limit: int = 0
    g_per_1k: float = 3.2         # hujjat: 1000 belgi = 3,2 g


def load_gapi_accounts(e: Env) -> list[GapiCfg]:
    """GAPI_API_TOKEN_1..9 (har biri alohida akkaunt); raqamli token bo'lmasa — eski GAPI_API_TOKEN (nomi 'gapi')."""
    def tri(key):
        v = e.raw_env(key).lower()
        return v if v in ("true", "false") else ("true" if v in ("1", "yes", "on") else ("false" if v in ("0", "no", "off") else ""))

    def make(index: int, tok: Secret) -> GapiCfg:
        sfx = f"GAPI_ACCOUNT_{index}_" if index else "GAPI_"
        return GapiCfg(
            token=tok, index=index, label=e.raw_env(f"GAPI_ACCOUNT_{index}_LABEL", f"akkaunt {index}") if index else "asosiy",
            base_url=e.raw_env("GAPI_BASE_URL", "https://console.gapi.uz").rstrip("/"),
            role=e.raw_env("GAPI_ROLE", "operator"), style=e.raw_env("GAPI_STYLE", "neutral"),
            format=e.raw_env("GAPI_FORMAT", "mp3").lower(),
            dialect=tri("GAPI_DIALECT"), hesitations=tri("GAPI_HESITATIONS"),
            agent_voices=e.raw_env("GAPI_AGENT_VOICES", "0").lower() in ("1", "true", "yes", "on"),
            max_concurrency=max(1, e.int(sfx + "MAX_CONCURRENCY", e.int("GAPI_MAX_CONCURRENCY", 2))),
            cost_per_1k=e.float("GAPI_COST_PER_1K", 0.0),
            daily_char_limit=max(0, e.int(sfx + "DAILY_CHAR_LIMIT", e.int("GAPI_DAILY_CHAR_LIMIT", 0))))

    out, seen = [], set()
    for n in range(1, MAX_EL_ACCOUNTS + 1):
        tok = e.secret(f"GAPI_API_TOKEN_{n}")
        if tok and tok.reveal() not in seen:
            seen.add(tok.reveal())
            out.append(make(n, tok))
    if not out:
        tok = e.secret("GAPI_API_TOKEN")
        if tok:
            out.append(make(0, tok))
    return out


def load_gapi(e: Env) -> GapiCfg:
    accs = load_gapi_accounts(e)
    return accs[0] if accs else GapiCfg(token=Secret(""))
