# REAL_VIDEO_BENCHMARK

## Nima o'lchandi
6 ta foydalanuvchi videosi (yorliqsiz). `scripts/bench_real_v614.py`: real audio → VAD oynalari → `mixer.make_gated_bg` → **sintetik 300 Hz ton** "dublyaj" (HAQIQIY TTS EMAS) → mux → `verify_output`. Real STT/tarjima/TTS aniqligi bu yerda O'LCHANMAGAN.

## Natijalar (2 vCPU, GPU yo'q) — `reports_data/real_bench_v614.json`
| video | davomiylik | nutq polosasi oynada ↓ (median dB) | oyna tashqarisi musiqa o'zgarishi (maks dB) | extract/gate/mux (s) | peak RSS MB | A/V farq (s) | verify |
|---|---|---|---|---|---|---|---|
| VID…534 | 35.4 s | 24.5 | 0.1 | 0.42/0.38/1.42 | 66 | 0.003 | OK |
| 2.mp4 | 77.1 s | 25.5 | 0.1 | 1.03/0.68/2.36 | 91 | 0.1 | OK |
| VID…920 | — | 24.0 | 0.3 | 0.65/0.63/2.11 | 96 | 0.1 | OK |
| I_Rule_the_Wasteland | — | 22.6 | 0.2 | 0.75/0.61/2.40 | 102 | 0.1 | OK |
| 3.mp4 | 133.5 s | 24.2 | 0.1 | 1.05/1.00/3.31 | 129 | 0.1 | OK |
| VID…598 | — | 25.1 | 0.1 | 0.57/0.61/1.83 | 129 | 0.009 | OK |

## Topilgan va tuzatilgan xato
Dastlabki yurishda `3.mp4` da A/V farq **0.433 s** (>0.30 chegara, verify NOT OK). Sabab: `cloud_dub.mux` dagi `-shortest` video oqimini ≈0.33 s kesib yuborardi (`-itsoffset` bilan birga). Tuzatish: `total_s` ma'lum bo'lsa `-shortest` o'rniga `-t video_oxiri`. Qayta o'lchov: 6/6 video OK, farq ≤0.10 s; `test_v6_sync` + `test_v612_dialogue` 26 test o'tdi.

## Emotsiya real videolarda
`reports_data/emotion_eval_v614.json`: ≈0.01 s/segment; taqsimot EMOTION_DETECTION_REPORT.md da. Aniqlik NOT VERIFIED.

## Bajarilmadi
Real STT, real tarjima, real TTS bilan to'liq end-to-end real videoda (kalitlar/tarmoq yo'q) — NOT DONE. Diarization/gender aniqligi: oldingi v6.10/6.11 hisobotlarida (yorliqsiz → ishonchlilik cheklangan).
