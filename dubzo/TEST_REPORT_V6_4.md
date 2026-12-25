# Dubzo v6.4 — test hisoboti

Muhit: sandbox (Python 3.13, ffmpeg bor; aiogram/fastapi/aiohttp YO'Q, tarmoq cheklangan). Buyruq:
`timeout 175 python3 -m unittest discover -s tests -t .` → **318 test OK (17 skip)**; `node tests/sched.test.js` → 17 OK.
Quyidagi PASS = shu sandboxda haqiqatan bajarilgan test. Haqiqiy Telegram/Railway/provayder bilan tekshirilmaganlar BLOCKED.

| # | Tekshiruv | Natija | Izoh |
|---|-----------|--------|------|
| 1 | Doimiy navbat: job ID, DBda saqlanish | PASS | tests/test_v6_jobqueue.py |
| 2 | Bir xil faol videoni qayta navbatga qo'shmaslik | PASS | |
| 3 | Ustuvorlik (1-9), FIFO | PASS | |
| 4 | Pauza / davom / bekor / ushlab turish | PASS | ishlayotgan bosqichni to'xtatib bo'lmaydi (cheklov) |
| 5 | Xatoda avtomatik retry, limitdan keyin failed | PASS | `dub_retries` (2), kechikish qisqartirilgan |
| 6 | Restartdan tiklash (running→queued, fayl yo'q→failed) | PASS | jarayon "restart" subprocess/yangi obyekt bilan modellangan; REAL Railway restart BLOCKED |
| 7 | Bosqich vaqtlari + `perf()` (o'rtacha/maks/jami, muvaffaqiyat %) | PASS | `/perf` admin buyrug'i; admin buyruqlari aiogram'siz faqat py_compile |
| 8 | Bir vaqtda joblar soni sozlanadi | PASS (kod) | `dub_workers` (1-8), mavjud `jobs.worker_count` testi |
| 9 | ONShort: 50 qism aniqlanishi (haqiqiy HTML bilan) | PASS | 1..50 |
| 10 | ONShort: video manbasi topish | **FAIL (qasddan)** | sahifada ochiq video yo'q; player sessiyaga bog'liq `ticket` bilan beradi — bu oqim olinmaydi (README/UNRESOLVED) |
| 11 | Ochiq `data-src/.mp4` manbadan yuklash zanjiri | PASS | fixture bilan |
| 12 | Takroriy import — qism takrorlanmaydi | PASS | |
| 13 | `/importstatus` qism bo'yicha, sabablar guruhlangan | PASS | |
| 14 | Sponsor WebView kodi (playsinline, bitta ended, xato→davom, 15 s guard, tap tugma) | PASS (statik) | |
| 15 | Haqiqiy Android Telegram WebView | **BLOCKED** | qurilma yo'q |
| 16 | HTTP Range/206 (starlette FileResponse) | **BLOCKED** | fastapi o'rnatilmagan |
| 17 | Premium (butun serial/qism), oddiy foydalanuvchi huquqi, sponsor zanjiri, initData | PASS | soxta fastapi bilan API mantiqi |
| 18 | `/health` (sir qaytarmaydi) | PASS | funksiya darajasida; real HTTP BLOCKED |
| 19 | Bitta personaj = bitta ovoz; yangi personaj boshqaning ovozini olmaydi | PASS | tests/test_manager.py `OneVoicePerCharacterTests` |
| 20 | Ovoz keyingi qismlarda o'zgarmaydi (DB bog'lama), admin tanlovi saqlanadi | PASS | mavjud + yangi testlar |
| 21 | Tembr (formant) belgisi: erkak/baland erkak/ayol — sintetik | PASS | **faqat sintetik signal**; bola F0≥270 uchun F0 qoidasi |
| 22 | Haqiqiy nutqda jins aniqligi (%) | **BLOCKED** | belgilangan haqiqiy audio to'plam yo'q |
| 23 | Parallel tarjima: tartib saqlanadi, haqiqiy parallellik | PASS | soxta mijoz |
| 24 | Tarjima benchmark Groq vs Gemini | **BLOCKED** | Gemini kvotasi tugagan, tarmoq yo'q |
| 25 | Gemini/Groq/ElevenLabs/VoiceLab real chaqiruv | **BLOCKED** | VoiceLab kalitlari noto'g'ri formatda, ElevenLabs 401 |
| 26 | Backup/restore mantiqi | PASS (lokal) | haqiqiy Telegram backup kanal BLOCKED |
| 27 | A/V sinxron (tests/test_v6_sync.py, ffmpeg) | PASS | |
| 28 | Railway deploy | **BLOCKED** | kod GitHub'ga itarilmagan (foydalanuvchi qiladi) |
| 29 | PostgreSQL | **NOT DONE** | SQLite + Railway volume (/data) |
| 30 | `fit_clip` chidamliligi; Gemini 2-kalit zaxirasi | **NOT DONE** | tizim xavfsizlik tekshiruvi ikki marta rad etdi |
