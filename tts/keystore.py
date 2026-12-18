"""Kalitlarni admin buyrug'i bilan kiritish (bazada saqlanadi). Qiymatlar HECH QACHON qaytarib ko'rsatilmaydi.

Muhit (.env / Railway) o'zgaruvchisidan USTUN turadi: admin kiritgan kalit muhitdagisini bekor qiladi; /delkey — muhitga qaytaradi.
Baza ochiq matnli SQLite — xuddi mavjud /set groq_api_key kabi. Telegram xabari bot tomonidan o'chiriladi, lekin
BotFather'da tokenni yangilash va kalitlarni vaqti-vaqti bilan almashtirish tavsiya etiladi.
"""
from __future__ import annotations

import os
import re

from .redact import register

def _max_acc() -> int:
    """Har bir xizmat uchun kalit raqami yuqori chegarasi. Kod ichida 5/10 kabi qattiq limit YO'Q:
    standart 100, MAX_KEYS_PER_SERVICE muhit o'zgaruvchisi bilan oshiriladi (faqat nomlar jadvali hajmini cheklaydi)."""
    try:
        return max(5, min(int(os.environ.get("MAX_KEYS_PER_SERVICE", "100")), 1000))
    except ValueError:
        return 100


MAX_ACC = _max_acc()
PREFIX = "sec_"
FIXED = ["GROQ_API_KEY", "GEMINI_API_KEY_1", "GEMINI_API_KEY_2", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"]
FAMILIES = {"gapi": "GAPI_API_TOKEN_{n}", "voicelab": "VOICELAB_API_KEY_{n}", "elevenlabs": "ELEVENLABS_API_KEY_{n}",
            "gemini": "GEMINI_API_KEY_{n}"}


def allowed_names() -> list[str]:
    names = list(FIXED)
    for fam in ("gapi", "voicelab", "elevenlabs"):
        names += [FAMILIES[fam].format(n=i) for i in range(1, MAX_ACC + 1)]
    return sorted(set(names))


ALLOWED = set(allowed_names())


def env_name(service: str, n: str | int = "") -> str:
    """('gapi', 2) -> GAPI_API_TOKEN_2;  ('groq') -> GROQ_API_KEY;  to'g'ridan-to'g'ri ENV nomi ham qabul qilinadi."""
    s = str(service).strip()
    if s.upper() in ALLOWED:
        return s.upper()
    s = s.lower()
    if s == "groq":
        return "GROQ_API_KEY"
    if s in ("cloudflare", "cf"):
        return "CLOUDFLARE_API_TOKEN"
    if s in FAMILIES:
        try:
            i = int(n)
        except (TypeError, ValueError):
            raise ValueError("akkaunt raqami kerak: masalan /setkey gapi 2 KALIT")
        if s == "gemini" and i not in (1, 2):
            raise ValueError("gemini uchun 1 (tarjimon) yoki 2 (muharrir)")
        if not 1 <= i <= MAX_ACC:
            raise ValueError(f"akkaunt raqami 1-{MAX_ACC}")
        return FAMILIES[s].format(n=i)
    raise ValueError("noma'lum xizmat: gapi | voicelab | elevenlabs | gemini | groq")


def valid_value(v: str) -> bool:
    return 12 <= len(v) <= 300 and not re.search(r"\s", v)


def parse_env_block(text: str) -> tuple[dict[str, str], list[str]]:
    """'NOM=qiymat' qatorlari (to'liq .env nusxasi ham bo'ladi). Faqat ruxsat etilgan kalit nomlari olinadi.
    Qaytaradi: ({nom: qiymat}, [e'tiborsiz qoldirilgan nomlar])."""
    found: dict[str, str] = {}
    skipped: list[str] = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip().upper(), v.strip().strip("'\"")
        if k in ALLOWED:
            if valid_value(v):
                found[k] = v
            else:
                skipped.append(k)
        elif k.endswith(("_KEY", "_TOKEN")) or "API_KEY" in k or "API_TOKEN" in k:
            skipped.append(k)
    return found, skipped


def set_key(db, name: str, value: str):
    if name not in ALLOWED:
        raise ValueError("bu nomni bot orqali kiritib bo'lmaydi")
    if not valid_value(value):
        raise ValueError("kalit juda qisqa/uzun yoki bo'shliq bor")
    db.set_setting(PREFIX + name.lower(), value)
    if name == "GROQ_API_KEY":                      # mavjud kod groq kalitini shu sozlamadan o'qiydi
        db.set_setting("groq_api_key", value)
    register(value)


def del_key(db, name: str):
    if name not in ALLOWED:
        raise ValueError("noma'lum nom")
    db.set_setting(PREFIX + name.lower(), "")
    if name == "GROQ_API_KEY":
        db.set_setting("groq_api_key", "")


def from_db(db, name: str) -> str:
    return db.get_setting(PREFIX + name.lower()) or ""


def status(db, environ: dict) -> list[tuple[str, str]]:
    """[(NOM, 'bot' | 'env' | '—')]  — qiymatlarsiz. Faqat kamida bittasi bor yoki 1-akkaunt bo'lgan qatorlar."""
    rows = []
    for name in allowed_names():
        src = "bot" if from_db(db, name) else ("env" if environ.get(name) else "—")
        m = re.search(r"_(\d+)$", name)
        if src != "—" or name in FIXED or (m and int(m.group(1)) <= 5):
            rows.append((name, src))
    return rows


def apply_for_env(env_cls, db):
    """Env uchun secret getter."""
    return lambda k: from_db(db, k.upper())


# ---------- buyruq mantig'i (aiogram'siz, testlanadi). Javoblarda kalit qiymati YO'Q ----------
def cmd_setkey(db, args: str) -> str:
    t = (args or "").split()
    if len(t) < 2:
        return ("Foydalanish:\n/setkey gapi 1 KALIT\n/setkey voicelab 3 KALIT\n/setkey elevenlabs 2 KALIT\n"
                "/setkey gemini 1 KALIT  (1=tarjimon, 2=muharrir)\n/setkey groq KALIT\nYoki hammasini birdan: /importkeys")
    key = t[-1]
    try:
        name = env_name(t[0], t[1] if len(t) > 2 else "")
        set_key(db, name, key)
    except ValueError as e:
        return f"❌ {e}"
    return f"✅ {name} saqlandi (xabaringiz o'chirildi). Tekshirish: /tts → API tekshirish"


def cmd_delkey(db, args: str) -> str:
    t = (args or "").split()
    if not t:
        return "Foydalanish: /delkey gapi 1  — bot orqali kiritilgan kalitni o'chiradi (muhitdagisi qoladi)"
    try:
        name = env_name(t[0], t[1] if len(t) > 1 else "")
        del_key(db, name)
    except ValueError as e:
        return f"❌ {e}"
    return f"✅ {name}: bot orqali kiritilgani o'chirildi"


def cmd_import_ex(db, text: str) -> tuple[str, dict[str, str]]:
    """Chatdan .env qatorlarini qabul qiladi: kalitlar (maxfiy) + oddiy sozlamalar (WEBAPP_URL, BG_LEVEL ...).
    BOT_TOKEN va ADMIN_IDS hech qachon qabul qilinmaydi. Qaytaradi: (javob matni, saqlangan sozlamalar)."""
    if not (text or "").strip():
        return ("Foydalanish: /importkeys va ostiga .env qatorlarini qo'ying:\n"
                "GAPI_API_TOKEN_1=...\nVOICELAB_API_KEY_1=...\nWEBAPP_URL=https://...\nBG_LEVEL=0.6\n"
                "(kalitlar va sozlamalar qabul qilinadi; BOT_TOKEN va ADMIN_IDS qabul qilinmaydi)"), {}
    import config as cfg
    found, skipped = parse_env_block(text)
    for k, v in found.items():
        set_key(db, k, v)
    settings, bad = cfg.parse_chat_settings(text)
    for k, v in settings.items():
        db.set_setting(k, v)
    parts = []
    if found:
        parts.append(f"✅ {len(found)} ta kalit saqlandi: " + ", ".join(sorted(found)))
    if settings:
        parts.append(f"✅ {len(settings)} ta sozlama saqlandi: " + ", ".join(sorted(settings)))
    msg = "\n".join(parts) if parts else "❌ Hech narsa saqlanmadi"
    if skipped:
        msg += f"\n⚠️ e'tiborsiz: {', '.join(sorted(set(skipped)))} (qiymat noto'g'ri)"
    for name, why in bad.items():
        msg += f"\n⚠️ {name}: {why}"
    if re.search(r"(?im)^\s*(BOT_TOKEN|ADMIN_IDS)\s*=", text):
        msg += "\nℹ️ BOT_TOKEN/ADMIN_IDS chat orqali qabul qilinmaydi (ularni .env/Variables yoki run.sh so'raganda kiriting)."
    return msg + "\n(xabaringiz o'chirildi) Tekshirish: /tts → API tekshirish, /settings", settings


def cmd_import(db, text: str) -> str:
    return cmd_import_ex(db, text)[0]


def cmd_keys(db, environ: dict) -> str:
    icon = {"bot": "🤖 bot", "env": "📄 env", "—": "—"}
    return "🔑 Kalitlar (qiymatlar ko'rsatilmaydi)\n" + "\n".join(f"{n}: {icon[src]}" for n, src in status(db, environ))
