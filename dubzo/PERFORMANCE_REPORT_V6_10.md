# PERFORMANCE_REPORT_V6_10

Muhit: sandbox CPU (soni/chastotasi o'lchanmagan), numpy bor, torch yo'q. Raqamlar shu mashina uchun; boshqa muhitda farq qiladi.

## 1. v6.10 tahlil bosqichlari — HAQIQIY videolarda (6 fayl, 35–133 s)
`scripts/real_videos_v610.py` (STT o'rniga energiya-VAD segmentlari; STT/tarjima/TTS tarmoq bosqichlari o'lchanmadi). Xom: `reports_data/real_videos_v610.json`.

| Bosqich | Vaqt / video |
|---|---|
| Segment belgilari (`voicefeat` + `audioqual`) | 0.15–0.55 s |
| Klasterlash (`diarize`) | <0.01 s |
| Jins verdikti (`gendercls`) | 0.03–0.17 s |
| **Jami** | **0.2–0.7 s** |

v6.9 dagi audio bosqichlar (`extract_audio` 0.4–1.1 s, F0/formant/MFCC ≤0.6 s) bilan solishtirganda yangi, boyroq belgilar to'plami (spektral, jitter/shimmer/HNR, SNR) qo'shilgan bo'lsa ham jami tahlil videoga ~1 s dan kam. **Xulosa:** tahlil dublyaj vaqtida ahamiyatsiz; bottleneck tarmoq (STT/LLM/TTS) va ffmpeg mux. Keraksiz takroriy hisoblash: belgilar segment uchun **bir marta** (`voicefeat.extract`) hisoblanib, sifat darvozasi, jins va klasterlash shu natijadan foydalanadi — qo'shimcha optimallashtirish qilinmadi (foyda o'lchanmaydigan darajada).

## 2. Sintetik baholash vaqti
`eval_gender_v610.py`: 200 sintetik spiker (10 suite × 20) belgilari + 2 rejim baholash — 26.5 s (sintetik signal generatsiyasi bilan). Bu mahsulot tezligi emas.

## 3. Navbat benchmarki (1/5/10/50 job)
v6.9 dagi **SOXTA (sleep)** bosqichli benchmark (`scripts/bench_queue_v68.py`) mantiq jihatidan o'zgarmagan (v6.10 navbat/parallellik kodiga tegmadi); yangi raqam keltirilmadi, v6.9 jadvali (`PERFORMANCE_REPORT_V6_9.md` §4) amal qiladi. **Real video bilan 1/5/10/50 job: NOT MEASURED** (kalit/tarmoq yo'q). 50 qabul qilingan job 50 parallel ish degani emas.

## 4. Eslatma — qamrov va tezlik
Sifat darvozasi segmentlarning 33–81 % ini rad etadi (real yorliqsiz videolar) — bu hisoblash vaqtini kamaytiradi, lekin dublyaj sifatiga ta'siri (UNCERTAIN ko'payishi) `GENDER_CLASSIFICATION_REPORT.md` §5 da.

## 5. Testlar
To'liq to'plam vaqti ~135–150 s (v6.9 bilan bir xil tartibda).
