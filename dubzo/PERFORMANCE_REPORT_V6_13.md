# PERFORMANCE_REPORT_V6_13 (+ v6.14 qo'shimchalari)

Muhit: 2 vCPU, 8 GB, GPU yo'q. Hamma vaqtlar real o'lchov, lekin **sintetik STT/tarjima/TTS** bilan (jonli API yo'q).

- Real videolarda miks bosqichi (REAL_VIDEO_BENCHMARK.md): extract 0.4–1.1 s, gate 0.4–1.0 s, track ≈0.01 s, mux 1.4–3.3 s (35–133 s video uchun), peak RSS 66–129 MB.
- Emotsiya: ≈0.01 s/segment.
- To'liq `cloud_dub.dub` sintetik harness (real ffmpeg): g6 (19 test) ≈50 s, g7 (13 test, subprocess jobqueue) ≈40 s.
- Parallel ishchilar (v6.11 `PROFILE_WORKERS`): 2 yadroda thread-parallel sekinroq → standart 1 (oldingi o'lchov).
- NOT VERIFIED: real STT/TTS kechikishi, GPU, yuqori yuklama ostida navbat o'tkazuvchanligi.
Umumiy guruhli test vaqtlari: AUTOMATED_TEST_REPORT.md.
