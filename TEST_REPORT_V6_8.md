# TEST_REPORT_V6_8

**Regressiya:** `python -m unittest discover -s tests -t .` → `Ran 436 tests, OK (skipped=18)` (v6.7+Cloudflare: 424). `node tests/sched.test.js` OK (v6.7 holati; Mini App JS bu versiyada o'zgarmagan).
Belgilar: **PASS** = haqiqiy tekshirilgan; **PASS (MOCK)** = soxta transport/adapter/bosqich bilan; **NOT VERIFIED** = tekshirilmagan; **NOT DONE** = qilinmagan.

## 1. Cloudflare audit (`CLOUDFLARE_AUDIT_V6_8.md`)
| Tekshiruv | Natija |
|---|---|
| Endpoint/header/javob konverti hujjatga mosligi | PASS (hujjat bilan solishtirildi) |
| Haqiqiy Cloudflare API chaqiruvi | **NOT VERIFIED** — token yo'q; real API ishladi deb aytilmaydi |
| `/cf test`: token verify (account + user endpoint) + haqiqiy model so'rovi; `real` bayrog'i faqat standart transportda | PASS (MOCK + lokal HTTP server) |
| Noto'g'ri token: 401/403, tushuntirish, qayta urinishsiz, yangi token bilan tiklanish; expired holat | PASS (MOCK) |
| Retry 429/3040/5xx/timeout, 5035/5007/5004 qayta urinilmaydi, kvota 3036 cooldown | PASS (MOCK) |
| Whisper `vtt`/`text` zaxirasi, buzuq segmentlar | PASS (MOCK, VTT parser) |
| Token loglarda/status/xato matnida/Mini App'da yo'q | PASS |

## 2. Provider Manager (`tests/test_v68_provmgr.py`, 4 test)
PASS (MOCK adapterlar): plagin ro'yxatga olish va `PROVIDER_PLUGINS`; fallback tartibi; yoqish/o'chirish; prioritet; kalitsiz o'tkazib yuborish; breaker (3 xato → ochiladi → 30 s dan keyin tiklanadi); kvota cooldown; auth to'xtash/reset; mijoz rate limit; kunlik hisob; health tarmoqsiz; `test()` (soxta GET, kalit URL'da emas); sirlar sizmasligi. Gemini/Groq/Cloudflare haqiqiy API bilan **NOT VERIFIED**.

## 3. 50 video/kun va navbat (`tests/test_v68_capacity.py`, 7 test)
| Talab | Natija |
|---|---|
| Asia/Tashkent kun chegarasi (23:59:59 → 00:00:00) | PASS |
| 50 ta qabul, 51-chisi rad; dublikat mavjud ID qaytaradi; admin/raw hisobga kirmaydi; bekor qilish limitni bo'shatadi; 00:00 dan keyin yangilanish; 0 = cheklovsiz | PASS |
| Job darhol bazaga yoziladi; worker band bo'lsa navbatda; bir vaqtda ishlash ≤ worker soni | PASS (soxta bosqichlar) |
| Dinamik parallellik (RAM/CPU chegaralari), resurs o'quvchi (cgroup→/proc) | PASS (mantiq) — Railway'da chegaralar **sozlanmagan** |
| Crash recovery: running→queued, manba fayl saqlanadi, retry'da o'chmaydi, yakunda o'chadi, manba yo'q → failed, `stage` saqlanadi | PASS |
| v6.7 bazasi migratsiyasi (`stage`, `counts`) | PASS |
| STT/tarjima checkpoint (hit/miss, buzuq fayl, TTL tozalash, past sifatli zaxira tarjima keshlanmaydi) | PASS |
| 1 / 5 / 10 / 50 / 50-bir-vaqtda job | PASS (soxta bosqichlar; natijalar `PERFORMANCE_REPORT_V6_8.md`) |
| Worker crash haqiqiy jarayonni o'ldirib sinash | **NOT DONE** (restore mantiqi sinalgan, `kill -9` emas) |

## 4. Dublyaj sifati
| Talab | Holat |
|---|---|
| Pitch yolg'iz ishlatilmaydi (F0 + Gemini + formant + MFCC embedding), doimiy character_id/voice_id, ishonchsiz speaker avtomatik birlashtirilmaydi | v6.7 da bor, regressiya PASS. Jins/speaker **aniqligi o'lchanmagan** (yorliqlangan audio yo'q); F0 va timbre yorliqlari real audioda 59% mos edi |
| Kontekstli tarjima, tartib saqlanadi, lug'at | PASS (MOCK Gemini) |
| TTS sifat nazorati / sinxronlik tekshiruvi | `qc.py` (v6.7) PASS; TTS titrash **sababi** audit qilinmagan — NOT DONE |
| Neyron diarization (pyannote/ECAPA) | NOT DONE (torch yo'q) |

## 5. Deploy
`railway.json` healthcheck `/health` (kengaytirildi, kalitsiz); migratsiya PASS; persistent queue PASS; worker restart — mantiq PASS, haqiqiy Railway restart NOT VERIFIED; log monitoring: redact PASS. Real Railway deploy **NOT VERIFIED**.

## 6. Topilgan va tuzatilgan xatolar
- `api.py::health` da `log` aniqlanmagan edi (DB xatosida NameError) → tuzatildi.
- `/health` kengaytmasi `dub_jobs` jadvali yaratilmasdan ishlasa yiqilardi → `accepted_today` jadvalni tayyorlaydi.
- Provider menejeri kalitsiz provayderni o'tkazib yuboradi → eski testlar (`test_gemini`) kalit muhitini o'rnatadigan qilindi.

## 7. Ataylab QILINMAGAN
- Bir provayderning kalitlarini aylantirib kvotani aylanib o'tish (Gemini 2-kalit zaxirasi) — talabingiz bo'yicha.
- Ushbu sessiyada TTS provayderlarini `provmgr`ga ko'chirish, alohida worker servisi (PostgreSQL kerak), GPU/neyron diarization.
