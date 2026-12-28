# REAL_TEST_V6_15_REPORT — 3 ta yangi real video (2026-12-25)

Videolar: `092718` (91 s, 540x960), `092659` (60.8 s, 576x576), `092628` (31 s, 720x720; **ikkita bir xil audio oqim**, pipeline birinchisini oladi). Siz "1 AI, 2 oddiy, 3 past ovoz" dedingiz; fayl↔tur moslashuvini men bilmayman. O'lchov bo'yicha eng past nutq darajasi `092718` da (kadrlar medianasi −34 dBFS; boshqalarda ≈ −20 dBFS) — ehtimol shu "past ovoz".

## Muhim cheklov
Bu muhitda TTS/STT API kaliti yo'q, tarmoq yopiq, mahalliy STT/TTS modeli yo'q. Shuning uchun **real STT (ingliz dialoglar topilishi), real tarjima va real TTS bu videolarda O'LCHANMADI.** Quyida faqat real VIDEO/AUDIO ustida o'lchanganlar va sintetik testlar alohida ko'rsatilgan.

## A) REAL video o'lchovlari (STT/TTS'siz) — `reports_data/*_3videos.json`
| video | VAD oynalari | nutq polosasi oynada ↓ (median/min dB) | oyna tashqarisi musiqa o'zgarishi (maks dB) | extract/gate/mux (s) | A/V farq | verify | peak RSS |
|---|---|---|---|---|---|---|---|
| 092718 | 11 | 24.3 / 17.2 | 0.1 | 0.95/0.89/3.68 | 0.10 s | OK | 104 MB |
| 092659 | 6 | 21.3 / 19.4 | 0.0 | 0.64/0.66/2.55 | 0.021 s | OK | 118 MB |
| 092628 | 1 (8 s: 15–23 s) | o'lchanmadi (VAD <2 oyna) | — | — | — | — | — |
Natija: miks va sinxronlash ikki videoda ishlaydi. `092628` da energiya-VAD faqat bitta nutq oynasi topdi — bu STT yo'q holatdagi taxminiy VAD; real nutq miqdori noma'lum.

## B) Spiker/jins (real audio, yorliqsiz, `mfcc_stat` — neyron embedding yo'q)
Uchala videoda ham segmentlarning katta qismi sifat darvozasidan o'tmadi (low_snr, overlap_suspected, short_speech): `092718` 11 dan 9 rad, 2 klaster ("tentative"), jins hukmi UNCERTAIN; `092659` 6 dan 6 rad, klaster 0; `092628` 1 dan 1 rad. **Tizim majburlamadi:** hammasi UNCERTAIN → v6.13 oqimida admin tasdig'i (WAITING_ADMIN_REVIEW). Bu "noaniq personajni majburan biriktirmaslik" talabining real audio'dagi tasdig'i (xulq-atvor), aniqlik emas. Amaliy oqibat: bu turdagi videolarda (musiqa/shovqin ustida nutq) admin ko'p savol oladi. Aniqlik: NOT VERIFIED (yorliq yo'q).

## C) Emotsiya (real, yorliqsiz)
092718: 11 segmentdan 8 neutral, 1 happy, 1 fearful, 1 uncertain; 092659: 6 dan 2 neutral, 2 uncertain, 1 happy, 1 angry. ≈0.01 s/segment. Aniqlik NOT VERIFIED.

## D) Past ovoz uchun yangi `stt_norm` (ixtiyoriy, standart O'CHIQ)
STT MP3 ga `dynaudnorm`. Real o'lchov (STT MP3 o'rtacha daraja, `stt_norm` 0 → 1): 092718: −19.8 → −18.8 dB (+1), 092659: −8.2 → −11.6, 092628: −10.5 → −12.4 dB. Ya'ni real videolarda foyda **kichik** (hamma videoda cho'qqi 0 dBFS — ovoz pastligi sathdan ko'ra shovqin/musiqa ostidagi nutqdan). STT aniqligiga ta'siri O'LCHANMAGAN, shuning uchun yoqish tavsiya etilmaydi — faqat A/B sinovdan keyin.

## E) Talablar holati
| talab | holat |
|---|---|
| Hech bir inglizcha dialog jim/tarjimasiz qolmasligi | Mexanizm: `qa_gate=strict` — barcha dialog hisobga olinmaguncha video "tayyor" emas (v6.12; 19 sintetik regressiya testi o'tdi). **Real videolarda tasdiqlanmadi** (STT yo'q). |
| character_id / dub_voice_id qismlar orasida saqlanishi | v6.10–v6.14: 10 epizod, emotsiya, AI-serial sintetik testlari o'tdi. **Real**: NOT VERIFIED (bu videolar bir serial emas, STT/embedding yo'q). |
| Noaniq personaj majburan biriktirilmasligi | Real audio'da UNCERTAIN/abstain xulqi ko'rildi (B bo'lim); aniqlik NOT VERIFIED. |
| Real TTS bilan ovoz sifati/sinxron/tezlik | **BAJARILMADI** (kalit/tarmoq yo'q). Tayyor vosita: `scripts/tts_bench_real.py` (sintetik/fake provayder bilan mantig'i sinalgan; real ishga tushirilmagan). Ovoz tabiiyligi faqat tinglash bilan. |
| Har xato uchun log + qayta ishlash | Bor: job `error`/`stages` (DB), segment darajasida `ledgers/<video_id>.json` (bosqich+sabab, kalitsiz), TTS retry→fallback→policy, LLM retry/backoff, `/jobretry`, restartdan tiklash. **Yangi:** `/dubqa` va `/dubqa <video_id>` — segment xatolarini ko'rsatadi (testlangan: faqat funksiya darajasida; aiogram handleri bu yerda ishga tushirilmagan). |

## Serveringizda real TTS ni o'lchash (sizning kalitlaringiz bilan)
```
python scripts/tts_bench_real.py                      # Edge (bepul), 6 gap x 2 jins x 2 takror
python scripts/tts_bench_real.py --provider elevenlabs --yes   # belgi sarflaydi
```
Natija `tts_bench_out/tts_bench.json`: kechikish, davomiylik, belgi/s, clipping, bosh/oxirgi jimlik, bir `voice_id` takrorida F0/yorqinlik farqi, xatolar (kalit tozalangan). Natijani yuborsangiz, hisobotga qo'shaman.
