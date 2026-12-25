# PERFORMANCE_REPORT_V6_8

## Nimani o'lchadik va nimani O'LCHAMADIK
- **O'lchandi (haqiqiy DB + asyncio, soxta bosqichlar):** job qabul qilish tezligi, navbat, bir vaqtda ishlovchi jobning yuqori chegarasi, resurs-gate, tiklash mantig'i. Skript: `scripts/bench_queue_v68.py` (3 worker, har job 0,4 s ≈ 4 soxta bosqich).
- **O'LCHANMADI:** haqiqiy video pipeline vaqti (STT/tarjima/TTS/render), haqiqiy provayder kvota sarfi, haqiqiy Railway CPU/RAM. Sababi: sandboxda Gemini/Groq/TTS/Cloudflare kalitlari va tarmog'i yo'q. Quyidagi raqamlar **video dublyaj tezligi emas**.
- CPU/RAM ustunlari soxta bosqichlar (sleep) tufayli ma'noli emas (RAM ≈ sandbox bandligi; CPU namunasi shovqin). Haqiqiy yuk bilan Railway `/health` va `/cap` dan o'qing.

## Natijalar (sandbox: 2 yadro, 8 GB; max parallel = 3)
| Job | Bir vaqtda kelganmi | Hammasi qabul (s) | Qabul p50/maks (ms) | Jami (s) | Ideal (s) | Maks parallel | Done/Failed | Kutish maks (s, 1 s aniqlik) |
|---|---|---|---|---|---|---|---|---|
| 1 | yo'q | 0.0 | 0.12/0.12 | 0.40 | 0.40 | 1 | 1/0 | 0 |
| 5 | yo'q | 0.0 | 0.03/0.08 | 0.81 | 0.80 | 3 | 5/0 | 1 |
| 10 | yo'q | 0.0 | 0.02/0.17 | 1.61 | 1.60 | 3 | 10/0 | 1 |
| 50 | yo'q | 0.001 | 0.02/0.07 | 6.86 | 6.80 | 3 | 50/0 | 6 |
| 50 | **ha (gather)** | 0.002 | 0.02/0.07 | 6.86 | 6.80 | 3 | 50/0 | 6 |
| 6 (RAM tanqisligi simulyatsiyasi) | ha | 0.0 | 0.02/0.06 | 2.43 | 0.80 | **1** | 6/0 | 2 |

**Xulosa (dalil bilan):**
1. 50 ta job ~2 ms ichida **qabul qilinib bazaga yozildi** (darhol ro'yxatga olish), lekin **bir vaqtda ishlagani eng ko'pi 3** (worker soni). 50 ta qabul = 50 ta parallel ishlash EMAS.
2. Jami vaqt ideal formula `ceil(N / workers) × job_vaqti` ga mos (6,86 s vs 6,80 s) — ya'ni tezlik faqat worker soniga va bitta job davomiyligiga bog'liq.
3. RAM tanqis bo'lganda (bo'sh < `min_free_mb`) dinamik parallellik 3 → 1 ga tushdi, barcha joblar baribir tugadi (jami vaqt ortdi: 2,43 s).

## Haqiqiy sig'im prognozi (formula, o'lchov EMAS)
Kuniga 50 job uchun kerakli vaqt ≈ `50 × T_job / W`. `T_job` (haqiqiy video uchun) hozircha noma'lum — Railway'da bir nechta real video bilan `/perf` dan o'qing (v6.4 dan bosqich vaqtlari saqlanadi; endi `wait_s`/`run_s` ham chiqadi). `W` — `dub_workers` (maks. 8) va resurs holati. Bepul/arzon Railway rejasida CPU/RAM cheklangan; 50 ta videoni bir kunda tugatish, cheksiz GPU bor deb taxmin qilinmaydi (TTS/STT/LLM tashqi API'larda, ffmpeg esa Railway CPU'sida).

## Provayder kvotalari (hujjatdan, o'lchov emas)
- Cloudflare Workers AI: bepul kunlik 10 000 neuron (3036 xatosi 00:00 UTC da tiklanadi); matn 300/min, ASR 720/min; ba'zi modellar Workers Paid talab qiladi. Real sarf `/prov` da "bugun: so'rov/xato/kvota urilishi" sifatida hisoblanadi (neuron emas — Cloudflare javobida neuron yo'q).
- Gemini/Groq limitlari tarifga bog'liq — kodda taxmin qilinmagan; 429 va kvota xatolari avtomatik fallback'ga olib boradi.
