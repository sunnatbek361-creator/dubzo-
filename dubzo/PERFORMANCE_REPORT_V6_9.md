# PERFORMANCE_REPORT_V6_9

Muhit: sandbox CPU (soni/chastotasi o'lchanmagan), numpy bor, torch yo'q. Raqamlar shu mashina uchun.

## 1. Audio bosqichlari — HAQIQIY videolarda (6 fayl, 35–133 s)
`scripts/profile_audio.py` (STT o'rniga energiya-VAD segmentlari; STT/TTS tarmoq bosqichlari o'lchanmadi). Xom: `reports_data/profile_audio.json`.

| Bosqich | Vaqt (6 video) | Izoh |
|---|---|---|
| `extract_audio` | 0.36–1.09 s / video | ffmpeg, video uzunligiga ~chiziqli |
| F0 (YIN) | 5.9–8.1 ms / segment | |
| Formant (LPC) | 13.5–29.2 ms / segment | eng og'ir tahlil bosqichi |
| MFCC iz | 1.1–7.7 ms / segment | |
| **Jami tahlil** | **0.16–0.60 s / video** | 8–16 segment |

**Xulosa:** tahlil bosqichlari video boshiga <0.6 s; dublyaj vaqti tarmoq (STT/tarjima/TTS) va ffmpeg mux bilan belgilanadi. "Keraksiz takroriy hisoblash" sezilarli emas (formant va MFCC bir xil pre-emphasis ni alohida hisoblaydi, ~ms) — **optimallashtirish qilinmadi** (foyda o'lchanmaydigan darajada). F0 hosildorligi (ishonchli F0 topilgan segmentlar ulushi): 0.89, 1.0, 0.91, **0.50**, 0.75, 0.88 — bitta videoda yarmida F0 topilmagan (sabab tekshirilmadi: fon musiqa/shovqin bo'lishi mumkin); bunda jins qarori matn/LLM + UNCERTAIN ga tayanadi.

Audio bosqichlari faqat F0 uchun yozilgan o'lchov; STT/TTS provayder vaqti NOT MEASURED.

## 2. Cache va checkpoint
v6.8 `stagecache` (STT/tarjima checkpointlari) va `trcache` testlari to'liq to'plamda PASS (485 test). Real STT/TTS bilan kesh urish ulushi o'lchanmagan.

## 3. CPU/RAM chegaralari
`capacity.allowed_workers` (cgroup→/proc, `min_free_mb`) v6.8 dan o'zgarmagan; benchmark qatorida resurs-gate ssenariysi (min_allowed=1) ishladi.

## 4. Navbat benchmarki — **SOXTA bosqichlar (sleep), video tezligi EMAS**
`scripts/bench_queue_v68.py` qayta ishga tushirildi (DB + asyncio haqiqiy; bosqichlar sleep). Bu faqat qabul qilish/navbat/parallellik mantig'ini o'lchaydi.

| Job | Worker | Jami s | Ideal s | Maks parallel | Done/Failed | Qabul ms (maks) |
|---|---|---|---|---|---|---|
| 1 | 3 | 0.41 | 0.40 | 1 | 1/0 | 0.85 |
| 5 | 3 | 0.81 | 0.80 | 3 | 5/0 | 0.16 |
| 10 | 3 | 1.62 | 1.60 | 3 | 10/0 | 0.10 |
| 50 | 3 | 6.89 | 6.80 | 3 | 50/0 | 0.08 |
| 50 (bir vaqtda) | 3 | 6.89 | 6.80 | 3 | 50/0 | 0.10 |
| 6 (resurs cheklangan) | 3→1 | 2.43 | 0.80 | 1 | 6/0 | 0.10 |

Real video bilan 1/5/10/50 job **o'lchanmadi (NOT MEASURED)**: STT/TTS kalitlari va tarmoq yo'q. 50 ta qabul qilingan job 50 ta parallel ish degani emas (worker soni va resurs-gate bilan cheklanadi).

## 5. Hisoblash qo'shimchalari (v6.9)
`_normalize_clip` (har klip uchun numpy, ms darajasi), `trqa.check` (µs–ms), `voicecls`/`diarize` (ahamiyatsiz). Qayta tarjima faqat belgilangan satrlarga (≤40 %) — qo'shimcha API chaqiruvi faqat sifat muammosida.
