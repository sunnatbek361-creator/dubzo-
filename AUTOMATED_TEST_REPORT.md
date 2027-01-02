# AUTOMATED_TEST_REPORT

Ishga tushirish: `python3 scripts/run_test_groups.py --out /tmp/test_out_614b --timeout 540` (pytest, har guruh alohida jarayon, JUnit XML + log, guruh timeouti, checkpoint/`--resume`; bir guruh xatosi qolganlarni to'xtatmaydi). Mux tuzatishidan KEYIN olingan yakuniy natija:

| guruh | holat | testlar | xato | o'tkazilgan | vaqt (s) |
|---|---|---|---|---|---|
| g1_core | passed | 186 | 0 | 16 | 43.4 |
| g2_v5_v7 | passed | 155 | 0 | 1 | 53.9 |
| g3_v6_queue_chars | passed | 33 | 0 | 1 | 6.2 |
| g4_v67_v68 | passed | 62 | 0 | 0 | 44.8 |
| g5_audio_voice | passed | 135 | 0 | 0 | 12.4 |
| g6_dialogue_v612 | passed | 19 | 0 | 0 | 48.8 |
| g7_admin_resilience_v613 | passed | 13 | 0 | 0 | 39.0 |
| g8_emotion_v614 | passed | 20 | 0 | 0 | 11.9 |
| **jami** | | **623** | **0** | **18** | ≈260 |

Artefaktlar: `junit_*.xml`, `g*.log`, `summary.md`, `checkpoint.json`.

## O'tkazib yuborilgan 18 test (BAJARILMAGAN — muvaffaqiyat deb hisoblanmaydi)
- 16 ta: "namuna videolar yo'q" (repo ichidagi namuna video testlari; real videolar alohida skriptlar bilan o'lchandi — REAL_VIDEO_BENCHMARK.md).
- 1 ta: Playwright o'rnatilgan deb kutilgan holat; 1 ta: haqiqiy aiohttp (`default_to_multipart`) yo'q.

## Qamrov va cheklovlar
- Sintetik: v6.12–v6.14 testlari real ffmpeg + real `cloud_dub.dub` ustida, lekin STT/tarjima/TTS soxta (SYNTHETIC).
- Real API (Telegram, TTS, STT, LLM): **o'tkazilmadi** (tarmoq cheklovi, kalit yo'q).
- aiogram/aiohttp/fastapi stub bilan — Telegram handlerlari (`adminreview_bot.py`) real aiogramda NOT VERIFIED.
- Yuz tanish, neyron diarization testlari: modellar o'rnatilmagan → NOT DONE.
- Dependency tekshiruvi: o'rnatilmagan paketlar aniqlandi (SANDBOX_SETUP_REPORT.md), o'rnatib bo'lmadi.

## Topilgan va tuzatilgan xatolar (v6.14 sessiyasi)
1. `test_cfai`: adapterlar `language` ni doim uzatardi → faqat berilganda.
2. Gate maskasi mono→stereo −3 dB (musiqa o'zgargan) → 2 kanalli maska.
3. LLM tarjima vaqtincha xatosida spiker yorliqlari yo'qolardi → retry + backoff.
4. Real `3.mp4` da A/V farq 0.433 s (`-shortest` video kesgan) → `-t`; endi 6/6 video ≤0.10 s.
5. Repo klonida `conftest.py` yo'qligi (pytest `BOT_TOKEN` siz yig'ilmaydi) → qo'shildi.
6. Testlar o'rtasida DB sozlamalari/admin qarorlari aralashib ketishi → harness qayta o'rnatadi.

## GitHub Actions
`.github/workflows/tests.yml` yozildi; jonli ishga tushishi NOT VERIFIED.

## v6.15 yangilanishi (2026-12-25)
Qayta ishga tushirish (`/tmp/test_out_615`): 9 guruh, **627 test, 0 xato, 18 o'tkazib yuborilgan** (yangi g9_ops_v615: 4 test — `/dubqa` asosi `ledger_report`, `stt_norm`, `tts_bench_real` mantig'i SOXTA provayder bilan). O'tkazib yuborilganlar oldingidek (16 namuna video, 1 Playwright, 1 aiohttp). Real TTS/STT bilan test: o'tkazilmadi.

## v6.16 (yakuniy kod bilan qayta ishga tushirildi)
10 guruh, **651 test, 0 xato, 18 skipped** (16 namunaviy video, 1 Playwright, 1 aiohttp).
g1 186 · g2 155 · g3 33 · g4 62 · g5 135 · g6 19 · g7 13 · g8 20 · g9 4 · g10 (subtitr, yangi) 24.
Eslatma: testlar `tests/stubs.py` (aiogram/aiohttp soxta) bilan; real STT/TTS/tarjima API'siz. "PASS" = shu soxta muhitda o'tdi, real serverda emas.

## v6.17 (A/V mux + original-video guard)
Yangi guruh g11_pipeline_v617 (`tests/test_v617_pipeline.py`, 32 test: dublyaj muvaffaqiyati, STT/TTS/mux xatosi, final fayl yo'q, asl video nusxasi/qayta o'ralgani, yuborish darvozasi, klik-sinxron, FPS/VFR, davomiylik mos kelmasligi). SINTETIK: haqiqiy ffmpeg/ffprobe, soxta STT/tarjima/TTS. Jami: 11 guruh, 683 test, 0 xato, 18 skipped (16 namunaviy video, 1 Playwright, 1 aiohttp).

## v6.18
- 699 test (12 guruh) / 0 xato / 18 skip (16 namunaviy video, 1 Playwright, 1 aiohttp). Barchasi SINTETIK (soxta STT/tarjima/TTS/provayder, YouTube oEmbed soxta); real API/tarmoq bilan tekshirilmagan.
- Tuzatish: `cloud_dub._speaker_rate_offsets` 'neutral' jinsda KeyError berardi (prod logida aniqlangan) -> TTSManager yiqilib, jinsi noaniq spikerlar dublyajsiz qolardi.
- `youtube.py`: havola tanish, id tekshiruvi, oEmbed metadata, aniq sabab; videoni yuklab OLMAYDI.
- Joylash: arxiv fayllari ildizda. Repo ildizida eski v6.11 qolsa Railway uni ishga tushiradi; startda logda `DUBZO v6.18 ishga tushdi` chiqishi kerak.
- Qo'shildi: `linkdub.py` + `/dublink <to'g'ridan-to'g'ri .mp4 havola>` (va dublyaj ruxsati bor oddiy foydalanuvchi uchun havola yuborish). YouTube/TikTok/Instagram havolalari yuklanmaydi. Yuklash/ffprobe/navbat testlarda SOXTA.

## v6.19 (tezlik + yt-dlp)
- 716 test (13 guruh), 18 skip. To'liq yurgizishda 2 test (brief xulosa standarti o'zgargani uchun eski kutish) yiqildi -> testlar yangi standartga moslandi, tegishli fayllar qayta o'tdi (62 + 228 test); butun to'plam bu tuzatishdan keyin QAYTA yurgizilmagan.
- Sabab (real Railway loglari, 2026-12-28): tarjima ~868 s, jins tekshiruvi ~250 s: Gemini modellar ro'yxati Pro (thinking) modellardan boshlanardi, har chaqiruvda 90 s timeout x 3 urinish x 5 model, urinishlar loglanmasdi.
- O'zgarish: Flash-first, vaqt byudjeti (`gemini_deadline_s` 150, `gemini_timeout_s` 60), oxirgi ishlagan model birinchi / yaroqsiz model 10 daqiqa o'tkaziladi, 1 bo'lakli videoda brief o'tkaziladi (serialda qoladi), jins tekshiruvi tarjima bilan parallel (`gender_parallel`), STT bo'laklari parallel (`stt_workers` 4), `perf.py` (log `PERF ...` va `<workdir>/perf.json`).
- Benchmark (SIMULATED API kechikishi: STT 5 s, tarjima 8 s, jins 6 s; real fayllar, haqiqiy ffmpeg): scripts/bench_v619.py. Retry-storm modeli: 15 chaqiruv/15 s -> 5 chaqiruv/5 s (byudjet 5 s).
- yt-dlp: `ytdl.py` + `/ytdub <havola> [own] [only]`; huquq darvozasi (Creative Commons yoki admin `own`); real YouTube/yt-dlp bilan TEKSHIRILMAGAN.

## v6.20 — bo'sh oyna xatosi, ustma-ust ovoz, ovoz avatari, jins kutishi

SINTETIK testlar (`tests/test_v620.py`, 12 ta): sinus klip bilan `mixer.build_track_v2` (bir spiker o'ziga ustma-ust tushmaydi, kesim silliq/klik yo'q, turli spikerlar navbat bilan, asl ustma-ust gaplashuvda saqlanadi, kechikish MAX_DELAY bilan cheklangan, clipping yo'q), yakuniy tekshiruv minimal oyna/tolerantlik konstantalari, QualityFailure qayta urinilmasligi, `voice_avatar_scope` (default/off/custom), Gemini jins circuit breaker holati.
HAQIQIY TTS/STT/ovoz sifati bu testlarda O'LCHANMAGAN. Foydalanuvchining aynan o'sha videosida yakuniy tekshiruv NOT VERIFIED (fayl sandboxda yo'q); sabab gipotezasi: juda qisqa/nol uzunlikdagi dialog oynalari.
Yangi sozlamalar: `voice_avatar_scope` (default `avatar:default`, `off` = o'chirish), `gemini_gender_cooldown_s` (600).

## v6.21 — reklama tizimi va xavfsizlik

`tests/test_v621_security.py` (67 ta) — LOKAL, nazorat qilinadigan muhit: xotiradagi DB, soxta bot/transport, sintetik fayllar; production serverga so'rov yuborilmaydi.
Qamrab olingan: noto'g'ri/eskirgan/kelajak/bot initData, soxta admin so'rovi, oddiy foydalanuvchining admin API'ga kirishi (har `/api/admin/*` marshruti `admin_auth` ni chaqirishi AST orqali tekshiriladi), IDOR (dub egasi), SQL injection (parametrlar + f-string SQL skaneri), XSS (reklama matni/HTML, mijoz kodi), CSRF (Origin + cookie yo'q), SSRF (ichki/metadata/decimal IP/rebind/redirect-param), zararli reklama URL (javascript:, data:, http, IP, qisqartirgich, punycode), soxta premium (payload/uid/valyuta/summa/takroriy charge), rate limit (IP/foydalanuvchi/admin/auth-xato), zararli media (MZ/ELF/HTML/ZIP/PDF/skript/tasodifiy) va MIME mosligi, buyruq inyeksiyasi (shell=True yo'qligi, fayl nomi tozalash, ffmpeg/ffprobe timeout), log maskalash, kalitlarning manba kodida yo'qligi, foydalanuvchi bo'yicha faol job chegarasi.
NOT VERIFIED: haqiqiy Telegram WebView'da CSP ta'siri va uchinchi tomon reklama SDK (Adsgram) ishlashi; haqiqiy Telegram to'lovi (Stars); bot reklamasining haqiqiy Telegram'ga yuborilishi (soxta bot bilan tekshirilgan); ko'p replikali rate limit.

## v6.22 — gender izolyatsiyasi, asl ovozni almashtirish, haqiqiy audio o'lchovi

`tests/test_v622.py` (37 ta). Belgilash:
- Gender/ovoz tayinlash (haqiqiy `TTSManager.plan`, `tts_bridge.synthesize`, `adminreview`, `dubflow`; provayderlar SOXTA — real API EMAS): erkak+ayol, ko'p personaj, admin qo'lda jins, admin > eski avto-bog'lama, videolar aro bog'lama oqmasligi, validatsiya xatolari.
- Audio: SINTETIK sahna (glottal+formant "nutq" + musiqa) va foydalanuvchining HAQIQIY videosi (fayl bo'lmasa SKIP) ASL audio sifatida; dublyaj SINTETIK ovoz (haqiqiy TTS EMAS); oynalar energiya VAD (haqiqiy STT EMAS). Miks (`cloud_dub.mux`, ffmpeg, AAC) va o'lchov (`finalcheck.leak_report`) HAQIQIY.
- O'lchov asbobi kalibrlangan: null nazorat (asl yo'q) -> qolgan oyna 0 (yolg'on signal yo'q); musbat nazorat (-9/-12/-14 dB) -> ANIQLANDI; <= -20 dB qoldiq o'lchov shovqinidan ajralmaydi (aniqlik chegarasi ~ -15 dB).
- Haqiqiy videoda (30.4 s, 6 nutq bloki; STT chegarasi sun'iy 0.15/0.25 s kesilgan): v6.21 darvozasi oyna chetlarida asl nutqni -4...-14 dB da qoldirardi; v6.22 ko'p chetni -28...-31 dB ga tushiradi (2 ta dum -5/-13 dB da qoladi: nutq so'nayotgan joy). Oyna o'zagi -30 dB.
- Ochiq (NOT VERIFIED): haqiqiy STT vaqt belgilari, haqiqiy TTS ovozi, haqiqiy nutqda gender/diarizatsiya aniqligi, demucs bilan stem ajratish (sandboxda yo'q). Dublyaj sintetik bo'lgani uchun yakuniy "original_tilda_qolgan=0" faqat shu o'lchov sharoitida (aniqlik chegarasigacha) tasdiqlangan.
- Boshqa haqiqiy videolar (`scripts/real_leak_v622.py`; ASL audio haqiqiy, dublyaj SINTETIK, oynalar energiya VAD, STT chegarasi QATTIQ sun'iy kesilgan 0.30/0.50 s — eng yomon holat): `plain.mp4` (133 s, 34 oyna) qolgan oyna: v6.21=12, v6.22=6, o'z-o'zini tuzatish (qolgan bo'laklarni darvozaga qo'shib chuqur qayta miks)=1, darvozasiz 'keep'=17. `in.mp4` (61 s): 1 -> 1 -> 0. Ya'ni qattiq kesilgan chegarada ham 100% emas: 1 oyna qoladi (hisobotda FAIL ko'rinadi, PASS deb ko'rsatilmaydi).


## v6.23 (g17_identity_security_ads_v623)
tests/test_v623_ads.py (reklama v2 + eski reklamalarni saqlash + haqiqiy Chromium), test_v623_identity.py (doimiy ovoz, 1–7 va 10-sinov, kalibrlash skripti), test_v623_security.py (marshrut skaneri, 8–9-sinov), test_v623_perf.py, test_v623_datadir.py (Railway/Render/lokal avtomatik papka). Natijalar: quyida/yakuniy xabarda. SINTETIK testlar haqiqiy aniqlik emas.
