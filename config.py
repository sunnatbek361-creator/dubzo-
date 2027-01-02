"""Sozlamalar: .env -> muhit o'zgaruvchilari -> admin (bazadagi) qiymatlari.

Ustuvorlik: bazadagi (admin /set orqali) > muhit/.env > standart qiymat.
Platforma manzillarini (Render, Railway, Fly) avtomatik topadi.
"""
import json
import os
import re
from pathlib import Path

VERSION = "6.23"      # Railway loglarida qaysi kod daraxti ishlayotganini ko'rsatadi (repo ildizi/ostki papka adashishini aniqlash uchun)


def _load_env():
    for p in (Path(".env"), Path(__file__).parent / ".env"):
        if not p.is_file():
            continue
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.split(" #")[0].strip().strip("'\"")
            os.environ.setdefault(k.strip(), v)


_load_env()

TOKEN = os.environ.get("BOT_TOKEN") or ""
if not TOKEN:
    raise SystemExit("BOT_TOKEN topilmadi: .env yoki muhit o'zgaruvchisiga yozing")

DEFAULTS = {
    "mode": "auto", "port": "8000", "ref_days": "1", "ref_max": "50",
    "daily_limit": "5", "max_minutes": "10", "whisper_model": "base",
    "dub_backend": "auto", "groq_api_key": "", "groq_model": "whisper-large-v3-turbo",
    "groq_llm_model": "openai/gpt-oss-120b",
    "elevenlabs_api_key": "", "elevenlabs_model": "eleven_v3",
    "azure_translator_key": "", "azure_translator_region": "",
    "welcome_uz": "", "welcome_ru": "",
    "storage_dir": "storage", "adsgram_block_id": "", "backup_channel_id": "",
    "webapp_url": "", "public_url": "", "bot_api_url": "", "auto_tunnel": "1",
    "dub_langs": "uz",            # foydalanuvchiga ko'rsatiladigan dublyaj tillari (faqat o'zbekcha)
    "max_speakers": "6",          # bitta videodagi alohida ovozlar soni (4+ personaj)
    "el_clone": "1",              # 1 = personaj ovozini klonlash, 0 = faqat tayyor ovozlar (cast)
    "el_voices_male": "", "el_voices_female": "",   # ElevenLabs voice_id lar (vergul bilan): personajlar ovozi
    "max_upload_mb": "3000",
    "gender_policy": "zero_guess",   # v6.10: zero_guess = jins faqat gendercls verdicti (yoki admin) dan; legacy = v6.9 (F0/LLM/matn) xatti-harakati
    "tts_uncertain_policy": "neutral_only",  # UNCERTAIN spiker: neutral_only = faqat neytral ovoz (yo'q bo'lsa dublyaj qilinmaydi) | allow_any (xavf)
    "char_match_policy": "evidence",  # v6.11: evidence = ovoz + ovozdan MUSTAQIL tasdiq (kontekst/tarix) | strict = v6.10 (faqat tor ovoz moslik) | loose = v6.9 (admin xavfi)
    "cross_video_policy": "strict",   # v6.11: strict = UNCERTAIN personaj eski ovozni OLMAYDI | inherit_probable = ehtimol bir xil personajning ovozi vaqtincha (tasdiqlanmagan) beriladi
    "qa_gate": "strict",              # v6.12: strict = barcha dialoglar hisobga olinmaguncha video TAYYOR emas | warn = TTS xatosi/siyosat bo'yicha dublyajsizlar bilan ham tayyor (hisobotda). Hisobga olinmagan/admin kutayotgan/til noaniq — warn'da ham o'tmaydi
    "tr_llm_retries": "3", "tr_retry_backoff": "0.5",   # v6.13: LLM tarjima vaqtincha xatosida eksponensial kutish bilan qayta urinish
    "emotion_mode": "detect", "emotion_max_rate": "12", "emotion_max_pitch": "8",   # v6.14: off | detect | apply
    "speech_gate": "1", "speech_gate_db": "-30", "speech_gate_hi_db": "-18", "speech_gate_refine": "1", "orig_leak_max_db": "-18",   # v6.12: asl nutq FAQAT dublyaj qilingan segment oynalarida bostiriladi (musiqa/effekt oyna tashqarisida saqlanadi)
    "mixer_v2": "1",                  # v6.12: har klip o'z vaqt kodida (kumulyativ siljishsiz), overlap aralashtiriladi
    "qa_source_tol_pct": "10",        # v6.16: ovoz/subtitr zid yoki ishonchsiz segmentlar ulushi shundan oshmasa video to'xtatilmaydi (ular dublyajsiz, hisobotda); 0 = har biri to'xtatadi
    "tr_parallel": "3",               # v6.16: bir vaqtda parallel tarjima chunklari (1 = eski ketma-ket; Groq limitiga qarab)
    "sub_mode": "fallback", "sub_ocr": "auto", "sub_ocr_langs": "eng", "sub_ocr_budget_s": "90",   # v6.16: subtitr zaxirasi (off|fallback|fuse); OCR faqat zaxira kerak bo'lganda
    "stt_robust": "1", "stt_norm": "0",                # v6.12: STT qayta urinish + tushib qolgan nutq oraliqlarini qayta transkripsiya
    "admin_review": "1",              # v6.13: UNCERTAIN jins/til admin tasdig'isiz ovozga o'tmaydi (job WAITING_ADMIN_REVIEW); 0 = neytral ovoz siyosati darhol
    "admin_review_timeout_h": "24",   # v6.13: admin javob bermasa (0 = cheksiz kutish): jins -> neytral ovoz, til -> quality_review
    "src_langs": "auto",              # v6.13: ruxsat etilgan manba tillar (vergul bilan, masalan en,ru,ko) yoki auto = barchasi
    "profile_cache": "1",             # v6.11: audio profil keshi (takroriy tahlil yo'q)
    "profile_workers": "1",           # v6.11: parallel audio tahlil ishchilari. Standart 1: 2 yadroli o'lchovda (PERFORMANCE_REPORT_V6_11) thread-parallel SEKINROQ chiqdi; yadro ko'p mashinada sinab oshiring
    "bot_ads_on": "1", "bot_ads": "[]", "bot_ad_cooldown_min": "30", "bot_ad_daily_cap": "6",
    "ad_allow_http": "0", "ad_raw_html": "0", "ad_domains": "", "ad_block_words": "",
    "max_active_per_user": "3", "csp_mode": "enforce", "bot_rl_per_min": "25", "rl_user_per_min": "150", "rl_ip_per_min": "400",
    "auth_max_age_s": "86400", "admin_auth_max_age_s": "14400",
    "voice_avatar_scope": "avatar:default",  # v6.20: serialga kirmagan videolar uchun ham ovoz avatari (spiker->ovoz bog'lamasi) saqlanadi; off = o'chirish
    "gemini_gender_cooldown_s": "600",
    "tts_verify": "1",           # 1 = TTS chiqishini tekshirish (F0/tembr/iz bo'yicha oldingi ovoz bilan solishtirish; faqat ogohlantiradi)
    "tr_qa": "1",                # 1 = v6.9 tarjima QA (tushib qolgan/takror/tarjima qilinmagan satrlarni bir marta qayta tarjima qilish)
    "clip_norm": "1",            # 1 = v6.9 har TTS klipining nutq balandligini bir xillashtirish (-21 dBFS)
    "tr_cache": "1",             # 1 = tarjima keshi (bir xil bo'lak qayta tarjima qilinmaydi, xatodan keyin davom etadi)
    "qc_enabled": "1",           # 1 = tayyor dublyaj/tarjima avtomatik sifat nazoratidan o'tadi (qc.py); 0 = o'chiq
    "sponsor_skip_after": "5",   # sponsor videoni necha soniyadan keyin o'tkazib yuborish mumkin (0-120); yangi sponsor slotlari uchun
    "gate_on": "0", "gate_channel": "", "gate_methods": "pay,sub,ad",   # ko'rish eshigi: Premium | kanalga obuna | reklama
    "backup_enabled": "1",     # 0 = zaxira kanalga yuborish o'chiq
    "backup_protect": "0",        # 1 = zaxira kanaldagi videolar ko'chirib/forward qilib bo'lmaydi (qayta indekslashga xalaqit beradi)
    "store_compress": "1",        # 1 = saqlanadigan videolar 720p/CRF27 ga siqiladi (joy tejash)
    "video_delivery": "app",      # app = oddiy foydalanuvchiga video FAQAT Mini App'da; both = chatga ham yuboriladi (admin doim ikkalasini oladi)
    "dub_workers": "3",                  # bir vaqtda nechta video ishlanadi (1-8)
    "translator_order": "gemini,groq,cloudflare", "cloudflare_enabled": "1", "stage_checkpoints": "1", "global_daily_cap": "50", "daily_cap_admin_exempt": "1", "dyn_concurrency": "1", "min_free_mb": "600", "cloudflare_stt_chunk": "60", "stt_order": "groq,cloudflare", "bg_level": "0.6", "gemini_gender": "1", "bg_method": "keep",   # LLM tarjimon tartibi
    "gemini_models": "gemini-flash-latest,gemini-2.5-flash,gemini-3.5-flash,gemini-pro-latest,gemini-2.5-pro", "gemini_review": "1", "gemini_max_concurrency": "3", "gemini_deadline_s": "150", "gemini_timeout_s": "60", "gemini_voice_deadline_s": "30", "gemini_voice_timeout_s": "25", "gender_parallel": "1", "yt_enabled": "1", "stt_workers": "4",
    "ad_slots": "[]",             # reklama joylari (JSON) — Mini App > Admin > Reklama
}
# admin /set orqali o'zgartira oladigan kalitlar (BOT_TOKEN hech qachon)
EDITABLE = {"mode", "ref_days", "ref_max", "daily_limit", "max_minutes", "whisper_model",
            "dub_backend", "groq_api_key", "groq_model", "groq_llm_model",
            "elevenlabs_api_key", "elevenlabs_model",
            "dub_langs", "max_speakers", "el_clone", "el_voices_male", "el_voices_female",
            "azure_translator_key", "azure_translator_region",
            "welcome_uz", "welcome_ru",
            "adsgram_block_id", "backup_channel_id", "backup_enabled", "webapp_url", "public_url", "auto_tunnel",
            "video_delivery", "store_compress", "backup_protect", "gate_on", "gate_channel", "gate_methods", "sponsor_skip_after", "qc_enabled", "tr_cache", "tr_qa", "clip_norm", "gender_policy", "char_match_policy", "cross_video_policy", "profile_cache", "profile_workers", "qa_gate", "emotion_mode", "emotion_max_rate", "emotion_max_pitch", "tr_llm_retries", "tr_retry_backoff", "speech_gate", "speech_gate_db", "speech_gate_hi_db", "speech_gate_refine", "orig_leak_max_db", "mixer_v2", "stt_robust", "stt_norm", "qa_source_tol_pct", "tr_parallel", "sub_mode", "sub_ocr", "sub_ocr_langs", "sub_ocr_budget_s", "admin_review", "admin_review_timeout_h", "src_langs", "tts_uncertain_policy", "tts_verify", "voice_avatar_scope", "gemini_gender_cooldown_s", "bot_ads_on", "bot_ads", "bot_ad_cooldown_min", "bot_ad_daily_cap", "ad_allow_http", "ad_raw_html", "ad_domains", "ad_block_words", "max_active_per_user", "csp_mode", "bot_rl_per_min", "rl_user_per_min", "rl_ip_per_min", "auth_max_age_s", "admin_auth_max_age_s", "dub_workers", "translator_order", "dub_access", "bg_level", "bg_method", "gemini_gender", "gemini_models", "gemini_review", "gemini_deadline_s", "gemini_timeout_s", "gemini_brief_min_lines", "gemini_voice_deadline_s", "gemini_voice_timeout_s", "gender_parallel", "yt_enabled", "stt_workers",
            "stt_order", "stage_checkpoints", "global_daily_cap", "daily_cap_admin_exempt", "dyn_concurrency", "min_free_mb", "cloudflare_enabled", "cloudflare_ai_model", "cloudflare_stt_model", "cloudflare_mt_model", "cloudflare_stt_chunk"}
SECRETS = {"groq_api_key", "elevenlabs_api_key", "azure_translator_key"}


def mask_value(key: str, value: str | None) -> str:
    """Maxfiy kalitlarni (/settings va javoblarda) yashirib ko'rsatadi."""
    if not value:
        return "—"
    if key.lower() in SECRETS:
        return f"{value[:4]}…{value[-4:]}" if len(value) > 8 else "***"
    return value


def get(key: str, default=None):
    import db
    k = key.lower()
    v = db.get_setting(k)
    if v is not None:
        return v
    v = os.getenv(k.upper())
    if v not in (None, ""):
        return v
    return DEFAULTS.get(k, default)


def dub_langs() -> list[str]:
    """Dublyaj uchun yoqilgan tillar (standart: faqat o'zbekcha)."""
    raw = [x.strip().lower() for x in (get("dub_langs") or "uz").replace(";", ",").split(",")]
    out = [x for x in raw if x in ("uz", "ru")]
    return out or ["uz"]


def voice_ids(key: str) -> list[str]:
    """el_voices_male / el_voices_female ro'yxati (vergul yoki bo'shliq bilan ajratilgan)."""
    raw = (get(key) or "").replace(";", ",").replace("\n", ",").replace(" ", ",")
    seen, out = set(), []
    for x in raw.split(","):
        x = x.strip()
        if x and x not in seen:
            seen.add(x)
            out.append(x)
    return out


def get_int(key: str, default: int = 0) -> int:
    try:
        return int(get(key, default))
    except (TypeError, ValueError):
        return default


def put(key: str, value: str):
    import db
    db.set_setting(key.lower(), value)


def secret(name: str) -> str:
    """Kalit: avval admin bot orqali kiritgan (baza), keyin muhit (.env/Railway)."""
    import db
    return db.get_setting("sec_" + name.lower()) or os.getenv(name.upper(), "")


# ---------- adminlar ----------
def admins() -> set[int]:
    import db
    raw = ",".join([os.getenv("ADMIN_IDS", ""), db.get_setting("admins") or ""])
    return {int(x) for x in raw.split(",") if x.strip().isdigit()}


def is_admin(uid: int) -> bool:
    return uid in admins()


def add_admin(uid: int):
    import db
    cur = {int(x) for x in (db.get_setting("admins") or "").split(",") if x.strip().isdigit()}
    cur.add(uid)
    db.set_setting("admins", ",".join(map(str, sorted(cur))))


def del_admin(uid: int):
    import db
    cur = {int(x) for x in (db.get_setting("admins") or "").split(",") if x.strip().isdigit()}
    cur.discard(uid)
    db.set_setting("admins", ",".join(map(str, sorted(cur))))


# ---------- tariflar ----------
def plans() -> dict[str, tuple[int, int]]:
    """{nom: (kun, Stars narxi)} — admin /plan bilan o'zgartiradi."""
    import db
    raw = db.get_setting("plans")
    if raw:
        try:
            return {k: (int(v[0]), int(v[1])) for k, v in json.loads(raw).items()}
        except Exception:
            pass
    return {"week": (int(os.getenv("DAYS_WEEK", 7)), int(os.getenv("STARS_WEEK", 100))),
            "month": (int(os.getenv("DAYS_MONTH", 30)), int(os.getenv("STARS_MONTH", 300)))}


def card_info() -> dict | None:
    """Karta orqali to'lov: {'number','holder','prices':{plan: so'm}} yoki None (sozlanmagan)."""
    import db
    num = re.sub(r"\D", "", db.get_setting("card_number") or "")
    if len(num) < 12:
        return None
    try:
        prices = {k: int(v) for k, v in json.loads(db.get_setting("card_prices") or "{}").items() if int(v) > 0}
    except Exception:
        prices = {}
    pl = plans()
    prices = {k: v for k, v in prices.items() if k in pl}
    if not prices:
        return None
    return {"number": num, "holder": (db.get_setting("card_holder") or "").strip()[:60], "prices": prices}


def fmt_card(num: str) -> str:
    return " ".join(num[i:i + 4] for i in range(0, len(num), 4))


def save_plans(p: dict[str, tuple[int, int]]):
    import db
    db.set_setting("plans", json.dumps({k: [d, s] for k, (d, s) in p.items()}))


# ---------- ommaviy manzil (webhook / mini app) ----------
def normalize_url(v: str) -> str:
    """Manzilni tozalaydi: bo'shliq/oxirgi '/' olinadi, sxema bo'lmasa https:// qo'shiladi, http:// → https://
    (Telegram Mini App faqat HTTPS qabul qiladi). Noto'g'ri bo'lsa '' qaytaradi."""
    v = (v or "").strip().strip("'\"").rstrip("/")
    if not v or " " in v:
        return ""
    if v.lower().startswith("http://"):
        v = "https://" + v[7:]
    elif not v.lower().startswith("https://"):
        v = "https://" + v
    host = v[8:].split("/", 1)[0].split("?", 1)[0]
    if "." not in host or host.startswith(".") or host.endswith("."):
        return ""
    return v


# Platformalar bergan ochiq manzil o'zgaruvchilari (tartib bo'yicha tekshiriladi).
_PLATFORM_URL_ENVS = ("RENDER_EXTERNAL_URL", "RAILWAY_PUBLIC_DOMAIN", "RAILWAY_STATIC_URL",
                      "KOYEB_PUBLIC_DOMAIN", "SPACE_HOST")


def dub_allowed(uid: int) -> bool:
    """Dublyaj bo'limi: standart — faqat admin. /set dub_access all — hamma uchun ochiladi."""
    return is_admin(uid) or (get("dub_access") or "admin").lower() == "all"


def public_url() -> str:
    """Webhook/Mini App uchun asosiy manzil. Platforma o'zgaruvchilaridan avtomatik topiladi."""
    for key in ("public_url", "webhook_url"):
        v = normalize_url(get(key) or "")
        if v:
            return v
    for key in _PLATFORM_URL_ENVS:
        v = normalize_url(os.getenv(key, ""))
        if v:
            return v
    if os.getenv("FLY_APP_NAME"):
        return f"https://{os.environ['FLY_APP_NAME']}.fly.dev"
    return ""


_auto_webapp_url = ""


def set_auto_webapp_url(url: str):
    """Avto-tunnel topgan vaqtinchalik HTTPS Mini App manzilini saqlaydi."""
    global _auto_webapp_url
    _auto_webapp_url = (url or "").strip().rstrip("/")


def auto_webapp_url() -> str:
    return _auto_webapp_url


def manual_webapp_url() -> str:
    """Foydalanuvchi/platforma tomonidan kiritilgan doimiy Mini App manzili."""
    return normalize_url(get("webapp_url") or "") or public_url()


def webapp_url() -> str:
    return manual_webapp_url() or _auto_webapp_url.rstrip("/")


# ---------- sozlamalarni tekshirish (/set, admin tahriri va chatdan import uchun bitta joy) ----------
# Chat orqali (/importkeys) berib bo'lmaydiganlar: yon ta'sirli (rejim/tunnel) yoki ko'p qatorli matnlar.
CHAT_EXCLUDED = {"mode", "auto_tunnel", "welcome_uz", "welcome_ru"}
CHAT_SETTINGS = (EDITABLE - SECRETS) - CHAT_EXCLUDED
SETTING_ALIASES = {"MINI_APP_URL": "webapp_url", "MINIAPP_URL": "webapp_url", "WEBHOOK_URL": "public_url"}
# TTS sozlamalari tts/ paketi tomonidan o'qiladi (baza > muhit)
TTS_CHAT_SETTINGS = {"tts_priority", "tts_mode"}


def clean_setting(key: str, value: str) -> str:
    """Qiymatni tekshiradi va tozalab qaytaradi; xato bo'lsa ValueError (xabari foydalanuvchiga ko'rsatiladi)."""
    k, v = key.lower(), (value or "").strip()
    if k in SECRETS:
        v = v.strip("'\"")
    if k == "dub_backend" and v.lower() not in ("auto", "cloud", "local"):
        raise ValueError("dub_backend uchun qiymatlar: auto | cloud | local")
    if k == "mode" and v.lower() not in ("auto", "polling", "webhook"):
        raise ValueError("mode uchun qiymatlar: auto | polling | webhook")
    if k == "max_speakers" and not (v.isdigit() and 1 <= int(v) <= 12):
        raise ValueError("max_speakers: 1 dan 12 gacha son")
    if k == "dub_langs" and not all(x.strip() in ("uz", "ru") for x in v.split(",")):
        raise ValueError("dub_langs: uz yoki uz,ru")
    if k in ("webapp_url", "public_url"):
        u = normalize_url(v)
        if not u:
            raise ValueError(f"{k}: to'g'ri https://... manzil kiriting")
        return u
    if k == "dub_access" and v.lower() not in ("admin", "all"):
        raise ValueError("dub_access: admin (faqat admin) yoki all (hamma)")
    if k == "bg_level":
        try:
            f = float(v.replace(",", "."))
        except ValueError:
            raise ValueError("bg_level: 0.1 dan 1.5 gacha son (masalan 0.6)") from None
        if not 0.1 <= f <= 1.5:
            raise ValueError("bg_level: 0.1 dan 1.5 gacha son (masalan 0.6)")
        return str(f)
    if k == "bg_method" and v.lower() not in ("keep", "vocalcut"):
        raise ValueError("bg_method: keep | vocalcut")
    if k == "gender_policy" and v.lower() not in ("zero_guess", "legacy"):
        raise ValueError("gender_policy: zero_guess | legacy")
    if k == "char_match_policy" and v.lower() not in ("evidence", "strict", "loose"):
        raise ValueError("char_match_policy: evidence | strict | loose")
    if k == "cross_video_policy" and v.lower() not in ("strict", "inherit_probable"):
        raise ValueError("cross_video_policy: strict | inherit_probable")
    if k == "emotion_mode" and v.lower() not in ("off", "detect", "apply"):
        raise ValueError("emotion_mode: off | detect | apply")
    if k in ("emotion_max_rate", "emotion_max_pitch"):
        try:
            if not 0 <= float(v) <= (30 if k.endswith("rate") else 20):
                raise ValueError
        except ValueError:
            raise ValueError(f"{k}: 0 dan {30 if k.endswith('rate') else 20} gacha son") from None
    if k == "qa_source_tol_pct" and not (v.isdigit() and 0 <= int(v) <= 100):
        raise ValueError("qa_source_tol_pct: 0-100")
    if k == "tr_parallel" and not (v.isdigit() and 1 <= int(v) <= 6):
        raise ValueError("tr_parallel: 1-6")
    if k == "sub_mode" and v.lower() not in ("off", "fallback", "fuse"):
        raise ValueError("sub_mode: off | fallback | fuse")
    if k == "sub_ocr" and v.lower() not in ("auto", "off"):
        raise ValueError("sub_ocr: auto | off")
    if k == "sub_ocr_budget_s" and not (v.isdigit() and 5 <= int(v) <= 600):
        raise ValueError("sub_ocr_budget_s: 5-600")
    if k == "qa_gate" and v.lower() not in ("strict", "warn"):
        raise ValueError("qa_gate: strict | warn")
    if k in ("speech_gate", "mixer_v2", "stt_robust", "stt_norm", "admin_review") and v not in ("0", "1"):
        raise ValueError(f"{k}: 0 | 1")
    if k in ("speech_gate_hi_db", "orig_leak_max_db"):
        try:
            if not -60.0 <= float(v) <= -3.0:
                raise ValueError
        except ValueError:
            raise ValueError(f"{k}: -60 dan -3 gacha (dB)") from None
    if k == "speech_gate_refine" and v not in ("0", "1"):
        raise ValueError("speech_gate_refine: 0 | 1")
    if k == "speech_gate_db":
        try:
            if not -60.0 <= float(v) <= -6.0:
                raise ValueError
        except ValueError:
            raise ValueError("speech_gate_db: -60 dan -6 gacha (dB), standart -30") from None
    if k == "admin_review_timeout_h":
        try:
            if not 0.0 <= float(v) <= 720.0:
                raise ValueError
        except ValueError:
            raise ValueError("admin_review_timeout_h: 0 (cheksiz) dan 720 gacha (soat)") from None
    if k == "profile_cache" and v not in ("0", "1"):
        raise ValueError("profile_cache: 0 | 1")
    if k == "profile_workers" and not (v.isdigit() and 1 <= int(v) <= 8):
        raise ValueError("profile_workers: 1..8")
    if k == "tts_uncertain_policy" and v.lower() not in ("neutral_only", "allow_any"):
        raise ValueError("tts_uncertain_policy: neutral_only | allow_any")
    if k in ("gate_on", "store_compress", "qc_enabled", "tr_cache", "tr_qa", "clip_norm", "tts_verify") and v.lower() not in ("0", "1", "on", "off", "true", "false"):
        raise ValueError(f"{k}: 0 yoki 1")
    if k == "sponsor_skip_after":
        if not v.isdigit() or not 0 <= int(v) <= 120:
            raise ValueError("sponsor_skip_after: 0 dan 120 gacha butun son (soniya)")
        return v
    if k == "gate_methods" and not set(x.strip() for x in v.lower().split(",")) <= {"pay", "sub", "ad"}:
        raise ValueError("gate_methods: pay,sub,ad dan (vergul bilan)")
    if k == "gate_channel":
        m = re.fullmatch(r"(?:https?://)?(?:t\.me/)?@?([A-Za-z][A-Za-z0-9_]{3,31})", v)
        if m:
            return "@" + m.group(1)
        if not re.fullmatch(r"-100\d{5,}", v):
            raise ValueError("gate_channel: @kanalnom yoki -100... ID (bot kanalda admin bo'lishi shart)")
        return v
    if k in ("gemini_gender", "gemini_review", "el_clone") and v.lower() not in ("0", "1", "on", "off", "true", "false"):
        raise ValueError(f"{k}: 0 yoki 1")
    if k in ("stage_checkpoints", "daily_cap_admin_exempt", "dyn_concurrency") and v.lower() not in ("0", "1", "on", "off", "true", "false"):
        raise ValueError(f"{k}: 0 yoki 1")
    if k == "global_daily_cap" and (not v.isdigit() or int(v) > 100000):
        raise ValueError("global_daily_cap: butun son (0 = cheklovsiz)")
    if k == "min_free_mb" and (not v.isdigit() or not 100 <= int(v) <= 64000):
        raise ValueError("min_free_mb: 100 dan 64000 gacha (MB)")
    if k == "stt_order" and not re.fullmatch(r"[a-z0-9_,\s]{1,80}", v.lower()):
        raise ValueError("stt_order: masalan groq,cloudflare")
    if k == "translator_order" and not re.fullmatch(r"[a-z0-9_,\s]{1,80}", v.lower()):
        raise ValueError("translator_order: masalan gemini,azure,groq")
    if k in ("cloudflare_ai_model", "cloudflare_stt_model", "cloudflare_mt_model") and not re.fullmatch(r"@(?:cf|hf)/(?!.*\.\.)[A-Za-z0-9._\-]+/[A-Za-z0-9._\-]+", v):
        raise ValueError(f"{k}: masalan @cf/meta/llama-3.3-70b-instruct-fp8-fast")
    if k == "cloudflare_enabled" and v.lower() not in ("0", "1", "on", "off", "true", "false"):
        raise ValueError("cloudflare_enabled: 0 yoki 1")
    if k == "cloudflare_stt_chunk":
        if not v.isdigit() or not 15 <= int(v) <= 300:
            raise ValueError("cloudflare_stt_chunk: 15 dan 300 gacha (soniya)")
        return v
    if k == "gemini_models" and not re.fullmatch(r"[A-Za-z0-9._,\-\s]{1,200}", v):
        raise ValueError("gemini_models: model nomlari vergul bilan")
    if k in ("tts_priority", "tts_mode") and not re.fullmatch(r"[A-Za-z0-9_,\-\s]{1,80}", v):
        raise ValueError(f"{k}: harf/raqam va vergul")
    if k in ("daily_limit", "ref_days", "ref_max", "max_minutes", "dub_workers") and not v.isdigit():
        raise ValueError(f"{k}: butun son")
    if not v:
        raise ValueError(f"{k}: bo'sh qiymat")
    return v


def parse_chat_settings(text: str) -> tuple[dict[str, str], dict[str, str]]:
    """Chatdagi 'NOM=qiymat' qatorlaridan sozlamalarni ajratadi (kalitlar keystore'da).
    Qaytaradi: ({kalit: tozalangan qiymat}, {nom: xato sababi}). BOT_TOKEN/ADMIN_IDS hech qachon qabul qilinmaydi."""
    ok: dict[str, str] = {}
    bad: dict[str, str] = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, val = line.split("=", 1)
        name = name.strip().upper()
        key = SETTING_ALIASES.get(name, name.lower())
        if key not in CHAT_SETTINGS and key not in TTS_CHAT_SETTINGS:
            continue
        try:
            ok[key] = clean_setting(key, val.strip().strip("'\""))
        except ValueError as e:
            bad[name] = str(e)
    return ok, bad
