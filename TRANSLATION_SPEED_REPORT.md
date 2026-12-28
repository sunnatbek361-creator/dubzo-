# TRANSLATION_SPEED_REPORT — v6.16

**Muhim:** haqiqiy tarjima API (Groq/Gemini/Azure/Google) bu muhitda ISHLATILMADI (kalit va tarmoq yo'q). Pastdagi tezlik jadvali **SIMULATED** (har chunk uchun 0.5 s kechikish modeli) — real API tezligi emas. Real o'lchov **NOT DONE**.

## Nima o'zgardi (`cloud_dub.py`)
- Groq tarjima bo'laklari parallel (`asyncio.gather` + `Semaphore(tr_parallel)`, standart 3, 1–6). Natija asl vaqt tartibida yig'iladi.
- Kontekst saqlanadi: har bo'lakka oldingi 4 va keyingi 2 dialog beriladi.
- Bo'lak: ≤25 qator VA ≤6000 belgi (`_tr_spans`); juda uzun matn bo'linadi.
- 429/500/502/503/504: 2 marta qayta urinish, `Retry-After` (≤8 s). Model zaxirasi (fallback) o'zgarmagan; xato bo'lsa Azure → Google.
- Azure/Google zaxirasi: bir xil matnlar bir marta tarjima qilinadi (dedup), bo'laklar parallel oqimlarda. Gemini yo'li avvaldan parallel+keshli edi.
- Subtitr/OCR matni ham aynan shu yo'ldan o'tadi; bitta dialog ikki marta tarjima qilinmaydi (fusion).
- Parallellik limit: `tr_parallel` (API limitiga hurmat).

## SIMULATED jadval (0.5 s/chunk modeli)
| qatorlar | par=1 | par=3 | par=4 | par=6 |
|---|---|---|---|---|
| 100 | 2.0 s | 1.0 s | 0.5 s | — |
| 300 | 6.0 s | 2.0 s | 1.5 s | 1.0 s |
| 600 | 12.0 s | 4.0 s | 3.0 s | 2.0 s |
Bu faqat parallellik mantig'ining to'g'riligini ko'rsatadi (tartib saqlanadi, kontekst bor, testlarda tekshirilgan). Real API da tezlik provayder limitiga bog'liq.

## STT-OK yo'lida regressiya yo'qligi (SINTETIK video, soxta provayderlar, 3 ta median)
| video | v6.15 | v6.16 |
|---|---|---|
| 3 dialog / 10 s | 1.25 s | 1.15 s |
| 60 dialog / 310 s | 19.29 s | 19.45 s |
Farq o'lcham xatosi doirasida: sekinlashuv yo'q.

## Halol cheklov
Tarjimani TTS bilan bir vaqtda (overlap) bajarib bo'lmaydi: spiker/jins aniqlash tarjima natijasiga bog'liq (zero-guess qoidasi). Shuning uchun tezlashuv faqat tarjima bosqichining o'zida.
Real chunk kechikishi, 429 chastotasi, Gemini kesh urilishi: NOT VERIFIED.
Bosqich vaqtlari endi `ledger.meta.timings` (stt, subs, translation, tts, mux, total) ga yoziladi — serverda real raqamni shu yerdan olasiz.
