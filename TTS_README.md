# Multi-Provider TTS — qanday ishlaydi

## Tuzilma
```
tts/
  manager.py      TTSManager: tanlash, retry/timeout/rate-limit, fallback, kesh, ovoz doimiyligi
  providers/      elevenlabs.py (1 akkaunt = 1 adapter), voicelab.py, gapi.py (bulut), gapiring.py (mahalliy), edge.py  (yagona TTSProvider interfeysi)
  health.py       circuit breaker, xatolar jurnali, sarf statistikasi (baza: tts_usage)
  cache.py        disk keshi (TTL + hajm chegarasi), yarim qolgan fayllarni tozalash
  classify.py     personaj ovozi TEMBR toifasi + ishonchlilik (taxminiy, biologik jins emas)
  voices.py       doimiy personaj->ovoz bog'lamalari (baza: tts_voice_map), admin tembr belgilari
  redact.py       kalitlarni loglardan/xatolardan yashirish
  admin_logic.py  admin panel matnlari
tts_bridge.py     cloud_dub.py <-> TTSManager ko'prigi
tts_admin.py      Telegram: /tts, /ttsvoices, /ttsvoice, /ttsbind, /ttstest, /ttsstats
scripts/tts_check.py   jonli API tekshiruvi
tests/            96 ta avtomatik test
```
Eslatma: yuborilgan loyihada `bot.py`, `dubbing/`, `audio/`, `renderer/` papkalari yo'q edi; haqiqiy tuzilma `main.py`, `cloud_dub.py`, `pipeline.py`, `voice_gender.py`, `admin.py`. Integratsiya shularga qilindi.

## Provayder tanlash
1. Til qo'llab-quvvatlanadimi, sozlanganmi, admin yoqqanmi, breaker ochiq emasmi, limit (ElevenLabs qolgan belgi, kunlik mahalliy limit) yetarlimi.
2. Tartib: `TTS_PRIORITY=voicelab|gapi,elevenlabs,gapiring,edge` (talab bo'yicha: avval VoiceLab yoki Gapi, keyin ElevenLabs, keyin Edge). `TTS_COST_AWARE=1` bo'lsa bir daraja ichida arzonrog'i oldin.
3. Ovoz: avval tembri mos ovoz (hamma provayderlar bo'yicha), topilmasa neytral. Ishonchlilik `TTS_GENDER_MIN_CONF` dan past bo'lsa — avval neytral ovoz.
4. Admin rejimi: `manual` — tanlangan provayder birinchi (zaxira bilan; `TTS_MANUAL_STRICT=1` bo'lsa zaxirasiz).

## Ovoz doimiyligi
- Bir personajning barcha qatorlari BITTA ovozda. Provayder o'rtada yiqilsa — personajning hamma qatorlari keyingi provayderda qayta sintez qilinadi (kesh takrorlarni tejaydi).
- `series:<id>` doirasida tanlangan ovoz bazada saqlanadi va keyingi qismlarda qayta ishlatiladi. Vaqtinchalik uzilishda zaxira ovoz ishlatiladi, lekin bog'lama O'ZGARMAYDI. Admin `/ttsbind` bilan qo'lda belgilasa — avtomatik hech qachon ustidan yozilmaydi.
- Cheklov: personaj ID lari ("M1", "F2" yoki LLM bergan nom) qismlar orasida barqaror bo'lmasligi mumkin; bunda `/ttsbind` bilan to'g'rilang.

## ElevenLabs akkauntlari
- Har akkaunt alohida adapter (`elevenlabs_1..`), alohida breaker, parallellik chegarasi va qoldiq-limit tekshiruvi.
- Limit tugasa yoki xato bo'lsa bot BOSHQA ELEVENLABS AKKAUNTIGA O'TMAYDI (limitni aylanib o'tish bo'lardi); boshqa provayderga fallback qiladi.
- Ovoz tanlash limitga emas, tartibga bog'liq.
- Har bir akkauntning joriy shartlari ko'p akkaunt/avtomatlashtirilgan foydalanishga ruxsat berishini O'ZINGIZ tasdiqlang (men buni tasdiqlay olmadim — qarang: yakuniy hisobot).

## Ovoz klonlash
Yangi tizim personaj ovozini klonlamaydi (faqat sozlangan tayyor ovozlar). Eski klonlash `TTS_ENGINE=legacy` da saqlanib qoladi. Klonlash uchun ovoz egasining roziligi bo'lishi shart.

## Gapi
- **Bulut `gapi`** (asosiy): `POST /v1/tts`, ovozlar zebo/malika (ayol), doston/jahongir (erkak); charos/sarvar faqat `GAPI_AGENT_VOICES=1` va Click orqali birinchi to'ldirishdan keyin. Narx 1000 belgi = 3,2 g; balans `GET /v1/usage` dan olinadi, yetmasa provayder o'tkazib yuboriladi, `insufficient_balance` bo'lsa Toshkent yarim tunigacha o'chiriladi.
- **`gapiring`** (zaxira): mahalliy CPU kutubxonasi, tokensiz. Litsenziya CC BY 4.0: "Gapiring by Gapi (Kyutai Pocket TTS asosida)" kreditini ilova/kanal tavsifida ko'rsating.
- Gapi API'da tezlik parametri yo'q, shuning uchun tezlik maslahati unga yuborilmaydi (vaqtga moslash `fit_clip` da qoladi).
