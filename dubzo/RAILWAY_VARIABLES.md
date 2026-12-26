# Railway Variables (v6.8) — qiymatlarni FAQAT Railway'da kiriting; GitHub/ZIP/chatga yozmang

| Nom | Majburiy | Izoh |
|---|---|---|
| `BOT_TOKEN` | ha | Telegram bot tokeni (chatga yubormang) |
| `ADMIN_IDS` | ha | Admin Telegram ID lari, vergul bilan |
| `PUBLIC_URL` | tavsiya | `https://<domen>.up.railway.app` (webhook/Mini App) |
| `DB_PATH` | ha | `/data/dubzo.db` (Volume `/data`) |
| `STORAGE_DIR` | ha | `/data/storage` (videolar + `checkpoints/`) |
| `TTS_CACHE_DIR` | ha | `/data/tts_cache` |
| `DUBZO_MASTER_KEY` | tavsiya | Provayder kalitlarini shifrlash (bir marta o'rnating, o'zgartirmang) |
| `GROQ_API_KEY` | STT/tarjima uchun | yoki botda `/setkey groq ...` |
| `GEMINI_API_KEY_1` | tarjimon uchun | `GEMINI_API_KEY_2` — muharrir roli (limit zaxirasi EMAS) |
| `CLOUDFLARE_API_TOKEN` | ixtiyoriy | "Workers AI" shabloni; bo'sh bo'lsa provayder DISABLED |
| `CLOUDFLARE_ACCOUNT_ID` | ixtiyoriy | 32 hex |
| `CLOUDFLARE_AI_MODEL` | ixtiyoriy | standart `@cf/meta/llama-3.3-70b-instruct-fp8-fast` |
| `VOICELAB_API_KEY_n`, `GAPI_API_TOKEN_n`, `ELEVENLABS_API_KEY_n` | TTS | faqat xizmat qoidasi ruxsat bergan akkauntlar |
| `MAX_KEYS_PER_SERVICE` | yo'q | standart 100 |
| `PROVIDER_PLUGINS` | yo'q | yangi provayder modullari (vergul bilan), `provmgr.register(...)` chaqiradi |
| `GLOBAL_DAILY_CAP` | yo'q | standart 50 (0 = cheklovsiz); botda `/cap set N` |
| `DAILY_CAP_ADMIN_EXEMPT` | yo'q | standart 1 |
| `DYN_CONCURRENCY`, `MIN_FREE_MB`, `DUB_WORKERS` | yo'q | standart 1, 600, 3 (maks. 8) |
| `STAGE_CHECKPOINTS` | yo'q | standart 1 |
| `TRANSLATOR_ORDER`, `STT_ORDER` | yo'q | standart `gemini,groq,cloudflare` / `groq,cloudflare` (botda `/prov prio`) |
| `CLOUDFLARE_ENABLED`, `CLOUDFLARE_STT_MODEL`, `CLOUDFLARE_MT_MODEL`, `CLOUDFLARE_STT_CHUNK` | yo'q | 1, whisper-large-v3-turbo, m2m100-1.2b, 60 |

**Eslatma:** Railway Volume `/data` bitta servisga ulanadi. Shu sababli bot va og'ir worker hozircha BIR servisda (bir jarayon). Alohida worker servisi PostgreSQL ko'chishini talab qiladi (NOT DONE).

## v6.10 (ixtiyoriy)
| O'zgaruvchi | Standart | Izoh |
|---|---|---|
| `GENDER_POLICY` | `zero_guess` | `zero_guess`: jins faqat `gendercls` verdikti yoki admin; `legacy`: v6.9 xatti-harakati (taxmin xavfi) |
| `TTS_UNCERTAIN_POLICY` | `neutral_only` | UNCERTAIN spiker faqat neytral ovoz; `allow_any` — noto'g'ri jinsli ovoz xavfi |
| `TTS_VERIFY` | `1` | TTS chiqishini oldingi ovoz bilan solishtirish (faqat ogohlantiradi) |
| `CHAR_MATCH_POLICY` | `strict` | neyron embedding yo'q bo'lsa tor birlashtirish; `loose` — v6.9 keng chegara |
| `GENDER_MODEL_PATH` | — | `calibrate_gender.py` natijasi (`gender_model.json`) yo'li; yo'q bo'lsa qoida rejimi |
| `SPEAKER_MODEL_DIR` | — | neyron spiker embedding og'irliklari papkasi (torch+speechbrain kerak; hozirgi muhitda NOT TESTED) |
Telegram 20 MB: botning o'z cheklovi yo'q; bulutli Bot API serveri >20 MB ni bermaydi — `BOT_API_URL` (o'z telegram-bot-api serveri) yoki Mini App yuklash.

## v6.11 — ko'p-videoli ovoz identifikatsiyasi (Railway Variables yoki /set orqali; hech biri maxfiy emas)

| O'zgaruvchi | Standart | Ma'nosi |
|---|---|---|
| `CHAR_MATCH_POLICY` | `evidence` | `evidence` = personaj faqat ovoz VA ovozdan mustaqil tasdiq (dialog konteksti / tarix+epizod qo'shniligi) bilan birlashtiriladi; aks holda UNCERTAIN. `strict` = v6.10 (tor ovoz moslik), `loose` = v6.9 (admin xavfi). |
| `CROSS_VIDEO_POLICY` | `strict` | `strict` = UNCERTAIN personaj eski dub ovozini OLMAYDI. `inherit_probable` = ehtimol-bir-xil personajning ovozi VAQTINCHA (tasdiqlanmagan) beriladi (admin ixtiyoriy xavfi). |
| `PROFILE_CACHE` | `1` | Audio profil keshi (STORAGE_DIR/vprofile, 3 kun). `0` = o'chirish. |
| `PROFILE_WORKERS` | `1` | Parallel audio tahlil ishchilari (yadro soni va bo'sh xotiraga ko'ra kamayadi; neyron embedding bo'lsa 1). 2 yadroda thread-parallel SEKINROQ o'lchandi, shuning uchun standart 1. |

Admin buyruqlari: `/charwhy c<ID>` (qaror dalillari + 6 maydon), `/charsuggest <serial_id>` ("ehtimol bir xil" juftliklar), `/charmerge` (tasdiqlash; ovoz varianti saqlanadi), `/charlock c<ID>` (dub ovozni qulflash).

## v6.12–v6.14 — yangi sozlamalar (Railway Variables yoki /set; hech biri maxfiy emas)

| O'zgaruvchi | Standart | Ma'nosi |
|---|---|---|
| `QA_GATE` | `strict` | `strict` = barcha dialog hisobga olinmaguncha video "tayyor" emas; `warn` = TTS xatosi/siyosat bo'yicha dublyajsiz qolganlar bilan ham tayyor (hisobotda); hisobga olinmagan/admin kutayotgan/til noaniq qismlar `warn`da ham o'tmaydi |
| `SPEECH_GATE` / `SPEECH_GATE_DB` | `1` / `-30` | Original nutqni faqat nutq oynalarida pasaytirish; musiqa/effekt qoladi |
| `MIXER_V2` | `1` | Har klip o'z vaqt kodida (kumulyativ siljishsiz), overlap aralashtiriladi |
| `STT_ROBUST` | `1` | STT qayta urinish + tushib qolgan nutq oraliqlarini qayta transkripsiya |
| `TR_LLM_RETRIES` / `TR_RETRY_BACKOFF` | `3` / `0.5` | Tarjima LLM qayta urinishi va eksponensial kutish (s) |
| `SRC_LANGS` | `auto` | Ruxsat etilgan manba tillar (`en,ru,ko`) yoki `auto` = barchasi |
| `ADMIN_REVIEW` / `ADMIN_REVIEW_TIMEOUT_H` | `1` / `24` | UNCERTAIN jins/til admin tasdig'isiz ovozga o'tmaydi; admin javob bermasa (0 = cheksiz): jins → neytral ovoz, til → quality_review |
| `EMOTION_MODE` | `detect` | `off` \| `detect` (faqat yozadi) \| `apply` (TTS parametrlariga qo'llaydi) |
| `EMOTION_MAX_RATE` / `EMOTION_MAX_PITCH` | `12` / `8` | Emotsiya tufayli tezlik (%) va pitch (Hz) maksimal siljishi |
| `STT_NORM` | `0` | v6.15: `1` = STT MP3 ga `dynaudnorm` (past ovoz). 3 real videoda daraja o'zgarishi ≈ −2…+1 dB; STT aniqligiga ta'siri o'lchanmagan — A/B sinovsiz yoqmang |

## v6.16 — subtitr zaxirasi va tez tarjima (hech biri maxfiy emas)

| O'zgaruvchi | Standart | Ma'nosi |
|---|---|---|
| `SUB_MODE` | `fallback` | `off` = o'chiq; `fallback` = ichki subtitr/OCR faqat STT bo'sh, qoplami past (<50 % nutq vaqti) yoki ishonchsiz bo'lsa; `fuse` = har doim ichki subtitr bilan birlashtiradi (ovoz va subtitr zid bo'lsa segment dublyaj qilinmaydi) |
| `SUB_OCR` | `auto` | `auto` = ichki subtitr yo'q VA zaxira kerak bo'lsa videoga yozilgan subtitrni OCR (Tesseract) bilan o'qiydi; `off` = hech qachon |
| `SUB_OCR_LANGS` | `eng` | Tesseract tillari (`eng`, `eng+rus`…); o'rnatilgan tillar ichidan |
| `SUB_OCR_BUDGET_S` | `90` | OCR vaqt byudjeti (5–600 s); real videolarda 77–91 s videoga ≈25–37 s ketdi |
| `QA_SOURCE_TOL_PCT` | `10` | Ovoz/subtitr zid yoki ishonchsiz segmentlar ulushi shundan oshmasa video to'xtatilmaydi (ular dublyajsiz, hisobotda); `0` = har biri to'xtatadi |
| `TR_PARALLEL` | `3` | Bir vaqtda parallel tarjima chunklari (1–6; `1` = eski ketma-ket). Groq limiti (429) bo'lsa kamaytiring |
Tesseract tizim paketi kerak (`tesseract-ocr` + til paketlari) va `opencv-python-headless`, `pytesseract` (requirements ga qarang). Ular yo'q bo'lsa OCR "mavjud emas" deb hisobotda ko'rsatiladi va STT/ichki subtitr yo'li ishlayveradi.
