# CLOUDFLARE_AUDIT_V6_8 — cfai.py auditi

**Asosiy xulosa:** haqiqiy Cloudflare token berilmagan, shuning uchun **bu sessiyada Cloudflare'ga hech qanday haqiqiy model so'rovi yuborilmagan.**
Quyidagi solishtirish rasmiy hujjatlarga (developers.cloudflare.com, 2026-12 holatida o'qilgan) asoslangan; adapter MOCK transport va lokal HTTP server bilan sinalgan.
Haqiqiy tekshiruv: tokenni Railway Variables'ga qo'ygach botda `/cf test` (quyida).

## 1. Hujjat bilan solishtirish
| Masala | Hujjat | cfai.py | Holat |
|---|---|---|---|
| Run endpoint | `POST https://api.cloudflare.com/client/v4/accounts/{ACCOUNT_ID}/ai/run/{model}` | shu format | mos |
| Autentifikatsiya | `Authorization: Bearer <token>` | shu | mos |
| Javob konverti | `{result, success, errors[], messages[]}` | `result` ishlatiladi; `success:false` bilan 200 ham xato deb tasniflanadi | mos |
| Matn modeli kirishi | model sahifasi: `messages` (chat modellari); tezkor start sahifasi faqat `prompt` ko'rsatadi | `messages` + `temperature`, `max_tokens` | model sahifasiga tayangan; REST start sahifasida tasdiqlanmagan — `/cf test` tasdiqlaydi |
| Whisper turbo kirishi | `audio` (majburiy), `language`, `task`, `vad_filter`, `initial_prompt`, ... (turi hujjatda "one of", aniq yozilmagan) | `audio` = base64 matn, `language` | base64 matn avvalgi qidiruvda tasdiqlangan; sahifa o'zi turini aytmaydi → **NOT VERIFIED** |
| Whisper chiqishi | `text`, `word_count`, `segments[]` (maydonlari yozilmagan), `vtt`, `transcription_info` | segment `start/end/text`; **yangi:** segment maydonlari yo'q/buzuq bo'lsa `vtt` parse qilinadi, so'ng `text` | tuzatildi |
| Token tekshiruvi | `GET /accounts/{id}/tokens/verify` (account-owned) va `GET /user/tokens/verify` (user token); `result.status` = active/disabled/expired | **yangi:** `verify_token()` ikkala endpointni sinaydi | qo'shildi |
| Limitlar | matn generatsiyasi 300/min (Workers Paid modellari 20/min), ASR 720/min, tarjima 720/min | mijoz tomonida 270/min (LLM), 640/min (ASR) | mos (Paid modellar 429 bilan boshqariladi) |
| Xato kodlari | 3036 (kunlik bepul 10 000 neuron tugadi), 3040 (sig'im), 5035 (Paid kerak), 5007 (model yo'q), 5004 (kirish xato) | tasniflangan; 3036 → 00:00 UTC gacha cooldown | mos |
| Account ID tekshiruvi | hujjatda alohida endpoint yo'q; 32 belgi | 32 hex formati tekshiriladi, server tomonida `verify` account endpointi orqali ham | mos |
| Token ruxsati | "Workers AI – Read" va "Edit" yoki "Workers AI" shabloni | `/cf test` 401/403 da shuni tushuntiradi | mos |

## 2. Topilgan kamchiliklar va tuzatishlar
1. **`/cf test` faqat model so'rovi qilar edi** → endi avval tokenni Cloudflare'da tekshiradi (ikkala endpoint), so'ng kichik haqiqiy model so'rovi; natijada `real` bayrog'i faqat standart HTTP transport ishlatilganda `true` (soxta transportda hech qachon "haqiqiy" deb aytilmaydi).
2. **Whisper chiqishi taxminiy edi** → hujjatda segment maydonlari yozilmagani uchun `vtt` va `text` zaxirasi qo'shildi, buzuq segmentlar jimgina tashlanadi.
3. **Quota cooldown provayder menejeriga uzatilmas edi** → `CFError.retry_at` (keyingi 00:00 UTC) menejerga beriladi; kvota tugagach boshqa provayderga o'tiladi.
4. **Model nomi inyeksiyasi** (`../`) → regex `..` ni rad etadi (adapterda ham, `config.clean_setting` da ham).
5. **Rad etilgan token bilan qayta-qayta so'rov** → 401/403 da token barmoq izi saqlanadi va token almashtirilguncha so'rov yuborilmaydi.

## 3. Hali tekshirilmagan (haqiqiy token kerak)
- `messages` formatining REST'da qabul qilinishi, `response` maydoni shakli (hujjat: `result.response`).
- Whisper `audio` base64 qabul qilinishi, segment vaqtlari bo'lakka nisbatan ekani, bo'lak hajmi chegarasi (hujjatda yo'q; standart 60 s mp3 48 kbps ≈ 0,4 MB).
- Kunlik 10 000 neuron limiti real sarfi (har so'rov uchun neuron hisobi javobda yo'q; `usage.total_tokens` faqat tokenlarni beradi).
- O'zbek tilida tarjima/STT sifati.

## 4. Tekshirish tartibi (token kiritilgach)
1. Cloudflare → My Profile → API Tokens → "Workers AI" shabloni → token; Account ID — dashboard o'ng paneli (32 hex).
2. Railway Variables: `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` → redeploy.
3. Botda `/cf test` → "Token: faol (account|user)" va "haqiqiy javob berdi" qatorlari chiqishi kerak. 401/403 bo'lsa bot sababini ko'rsatadi.
4. `/prov test cloudflare`, so'ng 1 ta kichik video bilan `translator_order=cloudflare` qilib sifatni ko'zdan kechiring (so'ng tartibni qaytaring).
