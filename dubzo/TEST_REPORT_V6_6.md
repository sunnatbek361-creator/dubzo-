# Dubzo v6.6 — test hisoboti

Sandbox: `python3 -m unittest discover -s tests -t .` → **346 test OK (18 skip)**; `node tests/sched.test.js` → 17 OK.
PASS = shu sandboxda haqiqatan bajarilgan. Mock bilan bajarilganlar "(mock)" deb belgilangan va real import deb hisoblanmaydi.

## ONShort avtomatik yuklash — halol xulosa
**ONShort uchun ruxsatli avtomatik yuklash usuli TOPILMADI va yaratilmadi.** Sabablar (haqiqiy sahifa HTML'i tekshirilgan):
- Sahifada rasmiy "download" tugmasi/havolasi yo'q; `<video>` elementlarida `src` yo'q; qism tugmalari faqat `data-episode`.
- Pleyer videoni sessiyaga bog'liq, muddati tugaydigan `ticket` bilan (`/wp-json/onshort-player/v1/episode`, HLS relay) oladi, kontent "ReelShort'dan".
- Aloha Browser'dagi "3 soniyadan keyin MP4 yuklash" — bu brauzerning o'z qurilmangizdagi media-ushlagichi (pleyer oqimini ushlaydi). Railway serveri bu muhitni takrorlay olmaydi; buni serverda qilish = ticket/token oqimini ushlash, ya'ni sessiya himoyasini aylanib o'tish. Qilinmadi.
- Playwright (v6.5) faqat ochiq `wp-content` havolalarini ko'radi; ticket endpointini bekor qiladi.

**Ishlaydigan muqobil yo'l (variant D, real testlangan):** videoni o'z telefoningizda Aloha bilan yuklab oling → botga yuboring.
1. Telegramda videoni admin sifatida yuboring, caption: `inbox wasteland 7` (papka, qism). Bot 20 MB gacha yuklab oladi (namuna 11.43 MB — sig'adi); kattasini Railway volume'dagi `inbox/<papka>/` ga qo'ying.
2. `/import inbox://wasteland sid=<serial>` — barcha fayllar (Episode 1, EP 2, 3-qism, E04, 05.mp4…) avtomatik kataloglanadi: validating → SHA-256 → takroriy → dublyaj navbati → uploaded.

| # | Tekshiruv | Natija | Izoh |
|---|-----------|--------|------|
| 1 | inbox: 3 ta HAQIQIY mp4 (ffmpeg bilan yaratilgan) → haqiqiy ffprobe, davomiylik, SHA-256 (64 belgi), to'g'ri qismga biriktirish | PASS | tests/test_v6_6_inbox.py; dublyaj navbati soxta (mock), dublyajning o'zi sinalmagan |
| 2 | takroriy fayl (4-qism = 2-qism nusxasi) qayta dublyaj qilinmaydi, `dup_of` saqlanadi | PASS | |
| 3 | bo'sh fayl va HTML-"mp4" → failed, navbat to'xtamaydi, keyingi qismlar davom etadi | PASS | |
| 4 | rasm/.txt inbox'da kataloglanmaydi | PASS | |
| 5 | path traversal (`inbox://../../etc/passwd`) rad etiladi | PASS | |
| 6 | `/importstatus`: aniqlangan, yuklangan, kutayotgan, xatolar, takroriy fayllar, har qism davomiyligi | PASS | |
| 7 | Statuslar scanning/video_found/downloading/validating/downloaded/uploaded(=`done`)/waiting_source/failed | PASS | |
| 8 | ONShort 50 qism tartibi 1..50 (haqiqiy HTML + fixture) | PASS | |
| 9 | ONShort: video manbasi avtomatik topish | **FAIL (qasddan, yuqoriga qarang)** | `waiting_source`, aniq sabab bilan; yashirilmaydi |
| 10 | MP4 imzo/ffprobe validatsiyasi, HLS (m3u8) ni MP4 dan ajratish | PASS | `medialinks.sniff`, playlist yuklanmaydi |
| 11 | Personaj ID: 3 qismda yorliqlar almashsa ham bir xil personaj → bir xil voice_id | PASS | tests/test_v6_6_characters.py (sintetik profillar, FakeProvider) |
| 12 | Turli personajlar (ikki erkak, bir ayol) → turli voice_id | PASS | |
| 13 | Admin tanlagan ovoz keyingi qismda o'zgarmaydi; boshqa personaj uni olmaydi | PASS | |
| 14 | Noaniq moslik → yangi personaj + `needs_review` (noto'g'ri birlashtirish yo'q); `/charmerge` | PASS | |
| 15 | Personajlar jadvali: character_id, series_id, character_name, voice_id, voice_provider, voice_gender, confidence, approved_by_admin | PASS (SQLite) | PostgreSQL emas — pastga qarang |
| 16 | Haqiqiy kino audiosida personaj moslash aniqligi | **BLOCKED** | haqiqiy belgilangan audio yo'q; moslik F0+formant evristikasi (embedding diarization YO'Q) |
| 17 | Restart recovery (navbat) | PASS | v6.4 test_v6_jobqueue (running→queued) |
| 18 | `/health` (db, disk, xotira, ffmpeg, navbat) | PASS (funksiya) | real HTTP BLOCKED |
| 19 | Railway: RAILPACK builder, `railpack.json` (apt ffmpeg), `python main.py`, healthcheck | **BLOCKED** | fayllar yozildi, haqiqiy deploy qilinmadi; nixpacks.toml o'chirildi (konflikt) |
| 20 | Mini App: Range/206, fullscreen, auto-next, resume, aspect, tugmalar | PASS (statik) / **BLOCKED** (real WebView, Range) | `object-fit:contain` (540×960 vertikal), localStorage resume, ended→keyingi qism |
| 21 | Parallel tarjima, dialog tartibi saqlanadi (natija tartibda birlashadi) | PASS (mock mijoz) | real API tezligi o'lchanmagan |
| 22 | Real dublyaj (Gemini/TTS) | **BLOCKED** | Gemini kvotasi tugagan; VoiceLab/ElevenLabs kalitlari yaroqsiz |

## Bajarilmagan (NOT DONE)
- **PostgreSQL:** `db.py` butunlay SQLite (~1000 qator, SQLite-ga xos SQL). Ko'chirish alohida katta ish; hozir Railway volume (`/data`) + DB backup. Jadval maydonlari PostgreSQL'ga ko'chirishga tayyor nomlar bilan yozilgan.
- Neural diarization (pyannote/embedding): qo'shilmadi; moslik F0+formant.
- Yuqoridagi ikki xavfsizlik tekshiruvi rad etgan tahrir (`fit_clip`, Gemini 2-kalit zaxirasi).
