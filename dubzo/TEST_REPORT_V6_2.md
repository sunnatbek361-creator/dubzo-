# Dubzo v6.2 — test hisoboti

Umumiy: `python3 -m unittest discover -s tests -t .` → 294 test, OK (17 tasi muhit yo'qligi uchun SKIPPED: ffmpeg/aiogram/namuna video). `node tests/sched.test.js` → 17 OK.
Premium va sponsor API mantiqi qo'shimcha ravishda tests/test_v6_premium.py va tests/test_v6_sponsor.py da ham sinalgan (16 test).

Belgilar: **PASS** — sandboxda haqiqiy kod bajarilib tekshirildi · **FAIL** — xato bor · **BLOCKED** — tashqi API/token/Telegram/qurilma kerak, tekshirilmagan.
Soxta PASS yozilmagan: «PASS (mantiq)» = api.py funksiyalari soxta fastapi bilan to'g'ridan-to'g'ri chaqirilgan, HTTP qatlamisiz.

| Bo'lim | Natija | Qanday tekshirildi |
|---|---|---|
| Premium: serial/qism/from N/hammasi/bepul (backend) | PASS (mantiq) | tests/test_v6_apilogic.py — admin_premium |
| Premium: oddiy foydalanuvchi o'zgartira olmaydi (403) | PASS (mantiq) | shu test |
| Premium qism videosi premium bo'lmaganga berilmaydi | PASS (mantiq) | `/api/play` locked, `url` yo'q |
| Keyin yuklangan qismga "N dan keyin Premium" qoidasi | PASS | db testlari + apilogic |
| Premium DBda saqlanadi | PASS | DB testlari (restartga mos: SQLite fayl) |
| Premium UI (Mini App admin) | BLOCKED | Kod bor, brauzerda bosib ko'rilmagan |
| initData imzosi (soxta/eskirgan → 401) | PASS | apilogic |
| Admin endpoint himoyasi (403) | PASS (mantiq) | apilogic |
| Sponsor: yuklash → slot → pre-roll → ad_done → asosiy video | PASS (mantiq) | apilogic, haqiqiy ffmpeg video |
| Sponsor: takror rad etish, ro'yxat, o'chirish | PASS | apilogic |
| Sponsor: HTTP Range (boshi/o'rtasi/oxiri) | BLOCKED | starlette FileResponse'ga tayanadi; fastapi sandboxda yo'q |
| Sponsor: pleyerda haqiqiy ijro, xatoda kutmaslik | BLOCKED | WebView/brauzer kerak |
| 00:00 / A-V sinxron (ffmpeg) | PASS | tests/test_v6_sync.py |
| Telegramga yuborilgan video davomiyligi | BLOCKED | Telegram kerak |
| Backup: 14 tartibsiz qism → 1..14 xaritasi, takror/conflict | PASS | tests/test_v6_backup.py |
| Backup: qayta urinish navbati, o'chirish/yoqish | PASS (soxta bot) | test_v6_backup.py |
| Backup: haqiqiy kanalga yuborish/tiklash | BLOCKED | Telegram kerak |
| ONShort: Episode N / EP N / N-qism / "1" / E01 | PASS (fixture) | tests/test_v6_import.py |
| ONShort: diapazon, HTML ichidagi JSON | PASS (fixture) | shu test |
| ONShort: JavaScript bilan keyin yuklanadigan ro'yxat | BLOCKED (cheklov) | JavaScript bajarilmaydi — sababi foydalanuvchiga aytiladi |
| ONShort: haqiqiy sayt | BLOCKED | sandbox saytga kira olmadi |
| Import: 14-dan davom, takror yo'q, xato izolyatsiyasi, sha1 cache | PASS | test_v6_import.py |
| SSRF (netsafe) | PASS | test_v6_import.py |
| Buyruqlar mavjudligi va admin filtri | PASS (statik) | tests/test_v6_miniapp_static.py |
| Buyruqlarning haqiqiy bot ichida ishlashi | BLOCKED | aiogram/Telegram kerak |
| Mini App: handlerlar aniqlangan, endpointlar mavjud | PASS (statik) | test_v6_miniapp_static.py |
| Mini App: Android WebView/Chrome'da bosish | BLOCKED | qurilma kerak |
| Avto-keyingi qism, resume, to'liq ekran, 1x/2x | BLOCKED | brauzer kerak (sched.js mantiq testi 17 ta PASS) |
| Ovoz jinsi: F0+Gemini fusion, bo'lib ajratish | PASS (sintetik) | mavjud testlar |
| Ovoz jinsi: haqiqiy audio, Gemini | BLOCKED | Gemini kvotasi tugagan |
| Diarizatsiya embedding (spektral/timbr) | **BAJARILMAGAN** | faqat F0 + Gemini + matn |
| Personaj→ovoz doimiy bog'lama, qo'lda belgilangan o'zgarmaydi | PASS (soxta provayder) | tests/test_manager.py |
| TTS fallback/retry/breaker | PASS (soxta provayder) | tests/test_manager.py, test_providers.py |
| TTS: VoiceLab, ElevenLabs haqiqiy | BLOCKED/FAIL (kalit) | VoiceLab kalit formati noto'g'ri; ElevenLabs 401 |
| DB migratsiya (eski baza ma'lumotsiz yo'qotmay) | PASS | tests/test_v6_migration.py |
| Railway ishga tushishi | BLOCKED | GitHub'ga push va deploy kerak (nixpacks/requirements ko'zdan kechirildi) |

## Hali tuzatilmagan / ma'lum cheklovlar
- `cloud_dub.fit_clip` bitta buzuq TTS faylda butun dublyajni yiqitishi mumkin (ishlab chiqarish logida ko'ringan). Tuzatish xavfsizlik tekshiruvi tomonidan bloklangan.
- Gemini 2-kalit zaxirasi (jins tekshiruvi) bloklangan.
- Gemini kunlik kvotasi tugasa jins tekshiruvi ishlamaydi (faqat F0 + matn qoladi).
