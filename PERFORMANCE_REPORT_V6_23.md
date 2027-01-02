# PERFORMANCE_REPORT_V6_23

Muhit: 2 vCPU, GPU yo'q. **Barcha raqamlar SINTETIK/SIMULATSIYA** (soxta provayder kechikishi 50 ms, sintetik profillar): `scripts/bench_v623.py`. Haqiqiy STT / tarjima / TTS kechikishi va GPU — **O'LCHANMAGAN (NOT VERIFIED)**.

## O'lchangan (sintetik)
| Mexanizm | Natija |
|---|---|
| Chegaralangan parallel TTS (32 satr, 50 ms/chaqiruv, 4 spiker) | gate=1: 1.75 s · gate=2: 0.88 s · gate=4: 0.46 s (≈3.8× tez; `max_parallel` provayder limitidan oshmadi) |
| Personaj aniqlash `characters.resolve` (8 personaj) | 1-epizod ≈ 64–127 ms (jadval yaratilishi + birinchi yozuv), keyingilari ≈ 2–3 ms |
| Profil ko'rinishi `charprofile.series_profiles` | ≈ 0.3–0.5 ms |
| Reklama tanlash (60 element, 10 joy) `select_many` | ≈ 0.5–0.6 ms (p95 <0.8 ms) |
| Reklama sozlamasini tekshirish (60 element) | ≈ 2.6 ms |
| MFCC ovoz izi (8 s segment, mfcc_stat) | ≈ 2.9 ms/segment (10 daqiqalik audio ≈ 60 segment ≈ 0.2 s) |

## Mavjud tezlik/ishonchlilik mexanizmlari (tekshirildi, testlar bor)
- **Bosqich vaqtlari**: `perf.py` (har ish `perf.json`, `ledger.meta["timings"]`) — har bosqich davomiyligi, API kutish, CPU/RAM.
- **Keshlar**: tarjima (`trcache`, bazada), STT/tarjima checkpoint (`stagecache`, audio SHA-256), TTS bo'laklari (`TTS_CACHE_DIR`) — bir xil kirish qayta hisoblanmaydi.
- **Bir xil so'rovni takrorlamaslik**: `jobqueue` ish kaliti (jkey), Telegram `file_unique_id`.
- **Ish tiklash**: `jobqueue.restore` (qayta ishga tushganda navbat tiklanadi).
- **Provayder timeout/retry/fallback + limitlarga rioya**: `TTSManager` (circuit breaker, gate, kvota tekshiruvi), bir jinsdagi zaxira.
- **Parallellik**: ishchilar soni (`dub_workers`), TTS gate; 2 yadroda profil tahlili parallel sekinroq → `profile_workers=1` (v6.11 o'lchovi).
- VAD/nutq oynalari: nutqsiz qismlar STT/diarizatsiyadan oldin kesiladi (mavjud).

## Embedding keshi
Ovoz izi 2–3 ms/segment, shuning uchun **alohida embedding keshi qo'shilmadi** (foyda yo'q). Neyron backend yoqilsa (`SPEAKER_MODEL_DIR`) keshlash kerak bo'ladi — **amalga oshirilmagan**, NOT IMPLEMENTED.

## Tezlik vs aniqlik/xavfsizlik
v6.23 o'zgarishlari (profil yozuvi, reklama tanlash, audit) ish yo'lida millisekundlar qo'shadi; aniqlik/xavfsizlik uchun tezlik qurbon qilinmadi. Reklama tanlash `/api/ads/placements` da xato bo'lsa bo'sh javob qaytaradi (Mini App ishlashda davom etadi).

## NOT VERIFIED
Real video bo'yicha umumiy dublyaj vaqti, real provayder limitlari ostida o'tkazuvchanlik, yuqori yuklama.
