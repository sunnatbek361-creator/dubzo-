# API_PROVIDER_GUIDE (v6.7)

Ikki qatlam bor — farqiga e'tibor bering.

## 1. Mavjud kalit-halqalar (jonli yo'l, o'zgarmagan)
Gemini (1=tarjimon, 2=muharrir), Groq, VoiceLab, ElevenLabs, Gapi kalitlari `/importkeys` yoki `/setkey` bilan kiritiladi (xabar bot tomonidan o'chiriladi).
**Kalit soniga sun'iy limit yo'q:** har bir xizmat uchun standart 100 tagacha (`GAPI_API_TOKEN_1..100`, …); oshirish uchun Railway o'zgaruvchisi `MAX_KEYS_PER_SERVICE` (5–1000). Eski chegara 10 edi.

## 2. Provayder registry + router (yangi, `providers.py`)
Yangi provayderlar (transcription / translation / tts / speaker / metadata) uchun. Hozircha mavjud chaqiruvlarga **ulanmagan**.
Admin buyruqlari:
- `/provadd <tur> <nom> [https-endpoint] [priority] [kvota/kun] [rate/min] [parallel]`
- `/provkey <nom> <KALIT> [yorliq]` — xabar o'chiriladi, kalit **Fernet bilan shifrlanib** saqlanadi
- `/providers` — holat (kalit qiymati ko'rsatilmaydi)
- `/provon|/provoff <nom yoki kalit_id>`, `/provprio <nom> <son>`, `/provdel <nom>`, `/provtest <nom>` (endpoint ochiqligi, kalitsiz, SSRF himoyali)
Router qoidalari: priority → kvota/rate/parallel tekshiruvi → 429: kutib qayta urinish, so'ng keyingi kalit/provayder → 5xx/timeout: fallback va 3 ketma-ket xatodan keyin circuit breaker (30 s, ikki baravar oshib 15 daqiqagacha) → 401/403: kalit avtomatik o'chadi.
Shifrlash kaliti: `DUBZO_MASTER_KEY` (tavsiya) yoki `BOT_TOKEN`. **BOT_TOKEN almashsa va DUBZO_MASTER_KEY o'rnatilmagan bo'lsa, saqlangan provayder kalitlari ochilmaydi** — shuning uchun `DUBZO_MASTER_KEY` ni bir marta o'rnating.
Haqiqiy parallel tezlik har bir xizmatning o'z limitlariga bog'liq: ko'p kalit tezlikni kafolatlamaydi.


## 3. Cloudflare Workers AI (`cfai.py`) — alohida adapter
- **Vazifalar:** (1) zaxira LLM tarjima (`translator_order` oxirgi qatori `cloudflare`, standart `gemini,groq,cloudflare`; token yo'q bo'lsa jimgina o'tkaziladi); (2) zaxira STT: Groq kalit yo'q yoki Groq xato bersa `@cf/openai/whisper-large-v3-turbo` (base64 audio, 60 s bo'laklar, vaqt siljishi bilan); (3) ixtiyoriy oxirgi chora `cloudflare_mt` (`@cf/meta/m2m100-1.2b`, kontekstsiz, jins/personaj yo'q — standart tartibda YO'Q).
- **Sozlamalar:** `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` (faqat Railway Variables yoki `/importkeys`; `/set` orqali ochiq matnda kiritilmaydi), `CLOUDFLARE_AI_MODEL`, `cloudflare_stt_model`, `cloudflare_mt_model`, `cloudflare_enabled`, `cloudflare_stt_chunk`.
- **Xato tasnifi:** `config` (token/account yo'q → DISABLED) · `auth` 401/403 (token almashtirilguncha o'chadi, qayta urinish yo'q) · `quota` 3036 (00:00 UTC gacha cooldown, boshqa providerga o'tadi) · `rate` 429 / `capacity` 3040 (1 s, 2 s backoff, 2 marta) · `plan` 5035 · `model` 5007 · `input` 5004/400 · `server` 5xx · `timeout` · `network`.
- **Kesh:** xotirada LRU (chat/m2m), tarjima bo'laklari uchun `trcache.DbCache`. **Limit:** mijoz tomonida daqiqada ~270 (LLM) / ~640 (ASR) so'rov.
- **Xavfsizlik:** token `tts.redact` ga ro'yxatdan o'tadi; xato matnlari tozalanadi; `/cf` va `status()` token/account qiymatini ko'rsatmaydi; `api.py` va Mini App'da Cloudflare kaliti yo'q.
- **Cheklov (halol):** haqiqiy Cloudflare chaqiruvi QILINMAGAN (token yo'q). Javob shakllari rasmiy hujjatdan; haqiqiy moslik `/cf test` bilan token kiritilgach tekshiriladi. Whisper segmentlari vaqti bo'lakka nisbatan deb taxmin qilingan.


## 4. Provider Manager (`provmgr.py`, v6.8) — yagona tizim
- **Adapter:** `provmgr.Adapter` (nom, turlar `translate|stt`, `key_names`, `model_setting`, `rate_per_min`, `configured()`, `translate()`, `transcribe()`, `test()`). Ichki: `gemini`, `groq`, `cloudflare`, `cloudflare_mt` (opt-in).
- **Yangi provayder:** modul yozing, `provmgr.register(MyAdapter())`; Railway'da `PROVIDER_PLUGINS=modul`. Mavjud kod o'zgarmaydi; standart tartib oxiriga qo'shiladi.
- **Boshqaruv:** `/prov` (holat + bugungi hisob), `/prov test <nom>` (tarmoq), `/prov on|off <nom>`, `/prov prio translate|stt a,b,c`, `/prov reset <nom>`.
- **Mantiq:** tartib bo'yicha fallback; 3 ketma-ket xato → circuit breaker (30 s, 2x gacha 15 daqiqa); kvota xatosi → `retry_at` gacha cooldown (Cloudflare: 00:00 UTC); 401/403 → uzoq to'xtash (`/prov reset` yoki kalit almashtirilgach); mijoz tomonida rate limit (kutish >5 s bo'lsa keyingi provayderga); `prov_usage` jadvalida kunlik so'rov/OK/xato/kvota urilishi.
- **Kalitlar:** `cfg.secret` (baza yoki Railway Variables); status/hisobotda qiymat yo'q; `test()` kalitni sarlavhada yuboradi (URL'ga qo'ymaydi).
- **Ko'p akkaunt qoidasi:** manager kalitlarni aylantirib limitni aylanib o'tmaydi. Gemini 1/2-kalit — tarjimon/muharrir rollari. Bir xizmatning bir nechta akkauntini faqat xizmat shartlari ruxsat bersa qo'shing.
- `providers.py` (v6.7) — umumiy HTTP-provayder registry'si — alohida qoladi; jonli tarjima/STT yo'li endi `provmgr` orqali ishlaydi. TTS provayderlari hali o'z `TTSManager`ida (ko'chirilmagan).
