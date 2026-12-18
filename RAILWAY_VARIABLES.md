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
