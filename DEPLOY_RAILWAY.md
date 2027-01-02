# Railway'ga joylash (Dubzo + Multi-Provider TTS)

> Bu ko'rsatma yozilgan, lekin Railway'da men tomondan SINAB KO'RILMAGAN (bu muhitda Railway/internet yo'q). Birinchi deployda log'ni kuzating.

## 1. Tayyorgarlik
1. Kodni GitHub repoga yuklang. `.env` ni YUKLAMANG (`.gitignore` ga qo'shing).
2. Railway → **New Project → Deploy from GitHub repo**. `railway.json` (builder RAILPACK, healthcheck `/health`) va `railpack.json` (apt: ffmpeg) ffmpeg o'rnatadi; start: `python main.py`. Zaxira: Variables ga `RAILPACK_DEPLOY_APT_PACKAGES=ffmpeg`.
3. **Volume** qo'shing (Settings → Volumes), mount yo'li `/data`. Railway diski aks holda har deployda tozalanadi (baza, personaj ovozlari, kesh yo'qoladi).

## 2. Variables (Railway → Variables)
Majburiy: `BOT_TOKEN`, `ADMIN_IDS`, dublyaj uchun `GROQ_API_KEY`.

Doimiy saqlash:
```
DB_PATH=/data/dubzo.db
STORAGE_DIR=/data/storage
TTS_CACHE_DIR=/data/tts_cache
HF_HOME=/data/hf            # Gapiring modellari (faqat mahalliy Gapiring ishlatsangiz)
```
TTS (`.env.example` ning oxirgi bo'limiga qarang): `VOICELAB_API_KEY`, `GAPI_API_TOKEN`, `ELEVENLABS_API_KEY_1..5` + har akkaunt ovoz ID lari, ixtiyoriy `GAPIRING_*`.
Kalitlarni FAQAT shu yerda saqlang; Telegram orqali yubormang. (Eski `/set elevenlabs_api_key` buyrug'i bilan oldin yuborgan kalitlaringiz bo'lsa — chatdagi xabarni o'chiring va kalitni ElevenLabs'da yangilang.)

Bulut Gapi uchun qo'shimcha o'rnatish kerak emas. Faqat mahalliy Gapiring zaxirasi kerak bo'lsa: build'da `pip install -r requirements.txt -r requirements-gapiring.txt` (Settings → Build → Custom build command). Birinchi so'rovda model yuklanadi (edge ≈117 MB) — kichik rejada RAM/CPU yetishini tekshiring.

## 3. Domen va rejim
Settings → Networking → **Generate Domain**. `RAILWAY_PUBLIC_DOMAIN` avtomatik topiladi (webhook rejimi). `PORT` ni Railway beradi.

## 4. Tekshirish (deploydan keyin)
1. Telegram'da `/tts` → provayderlar holati; **🩺 API tekshirish** tugmasi.
2. **🔊 Sinov** yoki `/ttstest voicelab female` — kichik audio keladi (bir necha o'nlab belgi sarflanadi).
3. Mahalliy kompyuterda (kalitlar `.env` da): `python scripts/tts_check.py --voices --synth`.
4. Loglarda `tts ok provider=... chars=...` va `breaker OCHILDI ...` qatorlarini qidiring. Kalitlar loglarga yozilmaydi (avtomatik yashiriladi).

## 5. Muammolar
| Belgi | Sabab / yechim |
|---|---|
| `/tts` da "sozlanmagan" | Variable nomi xato yoki redeploy qilinmagan |
| ElevenLabs "ovoz ID kiritilmagan" | `ELEVENLABS_ACCOUNT_n_VOICES_*` to'ldiring (akkauntdagi My Voices ID lari; `scripts/tts_check.py --voices` ro'yxatni beradi) |
| VoiceLab 401/403 | Kalit noto'g'ri; **API tekshirish** muvaffaqiyatli bo'lsa provayder qayta yoqiladi |
| VoiceLab 402 / Gapi `insufficient_balance` | Balans tugagan: bot avtomatik keyingi provayderga o'tadi (Gapi beta balansi Toshkent yarim tunida to'ldiriladi) |
| Hamma TTS ishlamadi | Bot eski TTS yo'liga (Edge) qaytadi; `TTS_ENGINE=legacy` bilan butunlay eski rejim |

## Muhim: papka tuzilishi (v6.18)
Railway repo ILDIZIDAN quradi (Root Directory sozlanmagan). `dubzo/` ichki papka bo'lib qolsa, ildizdagi eski kod ishlaydi. Arxiv tarkibini repo ILDIZIGA ochib, eski `dubzo/` papkasini o'chiring. Tekshiruv: Railway logida `DUBZO v6.18 ishga tushdi`.

### v6.20
Zip ichidagi fayllarni repo ILDIZIGA chiqaring. Startup logida `DUBZO v6.20 ishga tushdi` ko'rinishi shart. Ovoz avatari: bitta videolar uchun spiker->ovoz bog'lamasi `avatar:default` doirasida saqlanadi (`/set voice_avatar_scope off` bilan o'chadi). Gemini jins chaqiruvi xato bersa 10 daqiqa o'tkazib yuboriladi (`gemini_gender_cooldown_s`).

### v6.21 (reklama + xavfsizlik)
Yangi sozlamalar (`/set` yoki Mini App admin): `bot_ads` (JSON; Mini App admin paneldagi "Bot reklamasi"), `bot_ads_on`, `bot_ad_cooldown_min` (30), `bot_ad_daily_cap` (6), `ad_domains` (ruxsat etilgan reklama domenlari, vergul bilan; bo'sh = barcha ommaviy https), `ad_block_words`, `ad_allow_http` (0), `ad_raw_html` (0 — xom HTML reklama o'chiq; `text`/`image` tarmog'idan foydalaning), `max_active_per_user` (3), `bot_rl_per_min` (25), `rl_user_per_min`, `rl_ip_per_min`, `admin_auth_max_age_s` (14400), `csp_mode` (enforce|report|off — Adsgram yoki boshqa reklama SDK buzilsa avval `report` ga o'tkazing).
Telegram'ning rasmiy reklamasi (Sponsored Messages) Bot API orqali boshqarilmaydi — u Telegram mijozlarida ko'rsatiladi; bu modul faqat o'z reklamalaringiz uchun.
Eslatma: avval `ad_slots` da `html` tarmog'i bilan saqlangan reklamalar endi tashlab yuboriladi (xavfsizlik); ularni `text`/`image` ga o'tkazing.
Rate limit xotirada (bitta replika uchun). Railway'da `public_url` https bo'lsa bot reklama bosishlari `/r/<token>` orqali sanaladi.

### v6.22 (gender izolyatsiyasi + asl ovozni almashtirish)
Zip ichidagi fayllarni repo ILDIZIGA chiqaring; startup logida `DUBZO v6.22 ishga tushdi` ko'rinishi shart.
Ovoz bog'lamalari (`voice_avatar_scope`) endi HAR VIDEO uchun alohida (`avatar:<video_id>`): bir videodagi `M_M1`/`F_F1` jinsi/ovozi boshqa videoga o'tmaydi. Admin jinsi eski avto-tasdiqlangan bog'lamadan USTUN.
Har dublyajda `<workdir>/voice_assignment.json` (character_id, gender+manba, dub_voice_id, provider, tts_config) yoziladi va validatsiya qilinadi (xato bo'lsa yakuniy tekshiruv "ovoz tayinlash xatolari" bilan yumshoq rad etadi).
Yangi sozlamalar: `speech_gate_hi_db` (-18; >4.2 kHz polosa), `speech_gate_refine` (1; STT chegarasini asl nutq faolligi bo'yicha kengaytirish), `orig_leak_max_db` (-18; yakuniy tekshiruvda asl nutq qoldig'i chegarasi).
Yakuniy tekshiruv endi asl nutq qoldig'ini HAQIQIY audio tahlili bilan o'lchaydi (`orig_leak`, `original_tilda_qolgan`); qoldiq topilsa bir marta chuqurroq (-45 dB, keng polosali) darvoza bilan qayta miks qilinadi (`ledger.meta.leak_remux`).
Aniqlik chegarasi: ~-14 dB va undan baland qoldiq ANIQLANADI; undan past qoldiq o'lchov shovqinidan ajralmaydi (status `NOT_MEASURABLE` yoki PASS aniqlik chegarasi ichida). demucs o'rnatilmagan bo'lsa fon "gate" usulida (nutq polosasi oynada pasaytiriladi).


### v6.23 (doimiy personaj ovozi + reklama v2 + xavfsizlik)
- **Baza/papkalar o'zi yaratiladi** (`datadir.py`): Railway (volume `RAILWAY_VOLUME_MOUNT_PATH` yoki `/data`), Render (`/var/data`), lokal. `DB_PATH`/`STORAGE_DIR`/`TTS_CACHE_DIR` berilgan bo'lsa o'zgarmaydi; berilmasa doimiy disk ichida belgilanadi; jadvallar `CREATE TABLE IF NOT EXISTS`; mavjud ma'lumot saqlanadi. Doimiy disk (volume) ulanmasa ma'lumot har deployda yo'qoladi.
- **Render**: `render.yaml` (Docker, disk `/var/data`, `/health`), `Dockerfile` (ffmpeg, tesseract). BOT_TOKEN/ADMIN_IDS panelda kiritiladi.
- Mini App reklama platformalari: Admin panel → «Mini App reklama platformalari (v2)». Eski reklama kodlari (Adsgram block ID, `ad_slots`, bot reklamasi) o'zgarmaydi; har o'zgarishdan oldin avtomatik zaxira (`ad_cfg_backups`), admin panelidan tiklash mumkin.
- Yangi jadvallar/ustunlar avtomatik: `mini_ad_seen`, `ad_cfg_backups`, `character_profile_events`, `characters.{voice_model,created_episode,last_verified_episode,identity_confidence,identity_state,speaker_id}`.
- Startup logida `DUBZO v6.23 ishga tushdi` ko'rinishi shart.
