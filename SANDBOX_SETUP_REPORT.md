# SANDBOX_SETUP_REPORT

Barcha o'lchovlar shu Claude agent sessiyasining Linux muhitida olingan (haqiqiy Linux, kod haqiqatan ishga tushirilgan).

| parametr | qiymat |
|---|---|
| OS / yadro | Ubuntu 24.04.5, 6.18.44-fc |
| CPU | 2 vCPU Intel Xeon @2.30 GHz (yadroga 1 thread) |
| RAM | 8 GB (≈7.6 GB bo'sh) |
| Disk | 252 GB (≈58 GB bo'sh) |
| **GPU** | **YO'Q** (`nvidia-smi` mavjud emas; torch yo'q) |
| Python / ffmpeg | 3.13.18 / 6.1.1 |
| Kutubxonalar | numpy 2.5.3, scipy 1.18.1, pytest 9.1.1, cryptography 50.0.1 |
| Ochiq fayllar limiti | 20000 |

## Cheklovlar (haqiqiy)
- pip/npm o'rnatish **rad etiladi** (tarmoq allowlist). Shuning uchun o'rnatilmadi: aiogram, aiohttp, fastapi, torch, speechbrain, librosa, opencv. Testlar `tests/stubs.py` (aiogram/aiohttp stub) bilan ishlaydi → **aiogram qatlami (`adminreview_bot.py`, `main.py` handlerlari) bu yerda ISHGA TUSHIRILMAGAN**.
- telegram.org va tashqi reklama domenlari bloklangan: jonli Telegram/TTS/STT API chaqiruvlari **o'tkazilmadi**.
- Bash chaqiruvi ≈2 daqiqa limitli: uzun ishlar fonda (`nohup`) + polling bilan bajarildi.

## Vercel Sandbox
**YARATILMADI.** Vercel MCP orqali sandbox mavjud, lekin bu hisob/billing bo'yicha pullik bo'lishi mumkin; foydalanuvchi "ruxsatisiz pullik resurs ishga tushirma" degan. Joriy Linux muhit (ffmpeg, Python, real videolar bor) talabni qondirdi. Xohlasangiz ruxsat bering — o'sha sandboxda ham takrorlash mumkin.

## Zararli buyruq bloklanishi
Kuzatuv tizimi loyiha nusxasida `rm -rf` buyrug'ini blokladi; qayta urinilmadi. Zip `zip -x` istisnolari bilan, hech narsa o'chirmasdan yig'ildi.

## Tiklash
Uzoq testlar `scripts/run_test_groups.py` checkpoint.json orqali davom ettiriladi (`--resume`).
