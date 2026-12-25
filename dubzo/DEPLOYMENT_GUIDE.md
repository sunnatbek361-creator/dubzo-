# DEPLOYMENT_GUIDE (v6.8) — Railway

> Bu ko'rsatma yozilgan, lekin **Railway'da bu sessiyada deploy qilinmagan** (muhitda Railway'ga chiqish yo'q). Birinchi deployda `/health` va loglarni kuzating. Umumiy qadamlar uchun `DEPLOY_RAILWAY.md` ham bor.

## 1. Tayyorgarlik
1. Zip ichidagini repoga qo'ying (`.env` ni YUBORMANG). Railway → Deploy from GitHub repo. `railway.json` (builder RAILPACK, healthcheck `/health`) va `railpack.json` (ffmpeg) tayyor.
2. **Volume** `/data` (Settings → Volumes) — busiz baza, personaj ovozlari, lug'at va kesh har deployda yo'qoladi.
3. Mavjud bazani saqlang: yangi versiya sxemani `ALTER/CREATE IF NOT EXISTS` bilan o'zi yangilaydi (eski ma'lumot saqlanadi, `tests/test_v67_migration.py`). PostgreSQL ga ko'chirish **qilinmagan** — SQLite `/data/dubzo.db`.

## 2. Variables (kalit qiymatlarini FAQAT shu yerda saqlang)
Majburiy: `BOT_TOKEN`, `ADMIN_IDS`. Doimiy saqlash: `DB_PATH=/data/dubzo.db`, `STORAGE_DIR=/data/storage`, `TTS_CACHE_DIR=/data/tts_cache`.
Tavsiya: `DUBZO_MASTER_KEY` (provayder kalitlarini shifrlash; bir marta o'rnating), ixtiyoriy `MAX_KEYS_PER_SERVICE` (standart 100).
Tashqi xizmat kalitlari (Gemini, Groq, VoiceLab, ElevenLabs, Gapi) botda `/importkeys` bilan kiritiladi; BOT_TOKEN va ADMIN_IDS chat orqali qabul qilinmaydi.

### Cloudflare Workers AI (ixtiyoriy)
Railway → Variables: `CLOUDFLARE_API_TOKEN` (Cloudflare > My Profile > API Tokens > "Workers AI" shabloni), `CLOUDFLARE_ACCOUNT_ID` (32 hex), ixtiyoriy `CLOUDFLARE_AI_MODEL` (standart `@cf/meta/llama-3.3-70b-instruct-fp8-fast`). Token chatga yuborilmaydi. Kiritilmasa provider `DISABLED` (xato emas). Tekshirish: botda `/cf` (holat), `/cf test` (kichik haqiqiy so'rov va diagnostika), `/cf model llm|stt|mt <@cf/...>`, `/cf on|off`.
Cloudflare Workers AI — AI **API provayderi** (matn, zaxira tarjima, Whisper STT); CPU/GPU worker server emas. Bepul kunlik limit 10 000 neuron (00:00 UTC da tiklanadi); ba'zi modellar Workers Paid talab qiladi (5035 xatosi aniq ko'rsatiladi).

## 3. Majburiy obuna (bir nechta kanal)
**Telegram sozlamasi:** botni HAR BIR majburiy kanalga **administrator** qiling (kamida "a'zolarni ko'rish" imkoniyati bo'lishi uchun admin huquqi; kanalga xabar yuborish huquqi shart emas). Admin bo'lmasa `getChatMember` ishlamaydi.
Admin buyruqlari (faqat ADMIN_IDS):
- `/fsub add <@kanal|-100ID> [https://t.me/havola] [Nom]` — qo'shish (bot admin ekanini avtomatik tekshiradi). Yopiq kanalda havola (yoki bot `export_chat_invite_link` huquqi) kerak.
- `/fsub del <id>`, `/fsub pause|resume <id>`, `/fsub on|off` (butun tizimni yoqish/o'chirish), `/fsub check` (har bir kanalda bot holati va oxirgi xatolar).
Ishlashi: foydalanuvchi BARCHA yoqilgan kanallarga a'zo bo'lishi shart; bo'lmasa kanal tugmalari va «✅ Obunani tekshirish» ko'rsatiladi; tasdiqlangach avtomatik ruxsat. A'zolik natijasi 5 daqiqa keshlanadi, kanallar parallel tekshiriladi (5 kanal ≈ 1 ta Telegram so'rovi kechikishi). Telegram xatosi/sozlama muammosi (bot admin emas, kanal topilmadi, flood, timeout) foydalanuvchini **bloklamaydi** (fail-open), xato `/fsub check` da ko'rinadi. Mini App ham tekshiradi: `/api/sub` va `/api/play`, `/api/play_dub` a'zo bo'lmaganga 403 `subscribe` qaytaradi, mijoz obuna oynasini ko'rsatadi.
(Eski bitta-kanalli "ko'rish eshigi" (`gate_*`) alohida va o'zgarmagan.)

## 4. Tekshirish (deploydan keyin)
`/health` (ffmpeg, baza) · `/fsub check` · `/providers` · `/tts` · `/jobs` · `/project <papka>` va 1 ta video yuborib `/intake` · `/characters <serial>`.

## 5. Ma'lum cheklovlar
Ushbu muhitda sinalmagan: haqiqiy Railway, Telegram Android WebView, serverdagi `Range/206`, haqiqiy Gemini/Groq/TTS chaqiruvlari. Batafsil: `TEST_REPORT_V6_7.md`.


## 6. v6.8 deploy qadamlari
1. ZIP ichidagi `dubzo/` papka TARKIBINI repo ildiziga ko'chiring, `git status` bilan o'zgarishlarni ko'ring, commit + push (`.env`/`*.db` yo'q — ZIP tozalangan).
2. Railway → Variables: `RAILWAY_VARIABLES.md` jadvali bo'yicha (majburiylar: BOT_TOKEN, ADMIN_IDS, DB_PATH, STORAGE_DIR, TTS_CACHE_DIR; Volume `/data`).
3. Deploy. Healthcheck `/health` (kalit qaytarmaydi): `db`, `queue`, `daily` (bugungi qabul/limit, Asia/Tashkent), `resources`, `allowed_workers`, `providers` (faqat holat nomlari).
4. Migratsiya avtomatik: `dub_jobs` ga `stage`, `counts` ustunlari `ALTER ... ADD COLUMN` bilan qo'shiladi (eski ma'lumot saqlanadi; `tests/test_v68_capacity.py::test_old_v67_database_migrates`). Yangi jadval: `prov_usage`.
5. Botda tekshiring: `/prov` (provayderlar), `/prov test groq|gemini|cloudflare`, `/cf test`, `/cap` (limit/resurs), `/perf`.
6. Qayta ishga tushish: `restore()` yarim qolgan joblarni navbatga qaytaradi; STT va tarjima natijalari `STORAGE_DIR/checkpoints` dan tiklanadi (API qayta chaqirilmaydi), TTS bo'laklari `TTS_CACHE_DIR` dan.
7. Loglar: Railway Logs; kalitlar `tts.redact` orqali yashiriladi. Kuzatish: `/health`, `/cap`, `/jobs`, `/perf`, `/prov`.

### Cheklovlar (halol)
- Bot va worker bitta jarayonda (og'ir bosqichlar `asyncio.to_thread` orqali alohida threadlarda, lekin alohida servis emas). Alohida servis = PostgreSQL kerak → NOT DONE.
- Diarization: neyron emas (`speaker_embed` MFCC, ajratish kuchi QUYI); jins aniqligi yorliqlangan audio bilan o'lchanmagan.
