# Dubzo v6.5 — ONShort media havola aniqlash: test hisoboti

Sandbox: `python3 -m unittest discover -s tests -t .` → **343 test OK (18 skip)** (qaysi aniq skip'lar — `-v` bilan ko'ring); `node tests/sched.test.js` → 17 OK.
PASS = shu sandboxda haqiqatan bajarilgan. Haqiqiy onshort.net, Telegram, Android WebView, Railway — BLOCKED.

| # | Tekshiruv | Natija | Izoh |
|---|-----------|--------|------|
| 1 | Playwright (haqiqiy Chromium) sahifani ochadi, JavaScript bilan qo'shilgan `<video>`/rasmni ko'radi | PASS | lokal HTTP server bilan (tests/test_v6_5_medialinks.py `PlaywrightRenderTests`) |
| 2 | Pleyerning ticket/`/wp-json/` so'rovi brauzerda BEKOR qilinadi (serverga yetmaydi) | PASS | server logida yo'q |
| 3 | Haqiqiy onshort.net sahifasini Playwright bilan ochish | **BLOCKED** | sandboxda tashqi tarmoq cheklangan |
| 4 | `onshort.net/wp-content/...` havolalari (HTML, srcset, og:image, JSON ichidagi `\/`) aniqlanadi | PASS | |
| 5 | URL, kengaytma, Content-Type, hajm va fayl imzosi (magic bytes) tekshiriladi | PASS | `medialinks.judge/sniff` |
| 6 | `.mp4/.webm` video; `.webp/.jpg/.png` rasm sifatida ajratiladi | PASS | |
| 7 | WebP havola video deb QABUL QILINMAYDI (`ImageOnly`, `image_found`) | PASS | |
| 8 | `.mp4` nomli, lekin mazmuni rasm/HTML/bo'sh/noma'lum fayl rad etiladi | PASS | |
| 9 | Ochiq MP4 to'g'ri aniqlanadi; rasmiy `<a download>` ustun | PASS | |
| 10 | Token/ticket/imzo/`/relay/`/HLS havolalar "himoyalangan" deb belgilanadi, tekshirilmaydi va YUKLANMAYDI | PASS | 403 → "kirish cheklangan", aylanib o'tilmaydi |
| 11 | Yuklangandan keyin: hajm>0, fayl imzosi video, ffprobe davomiylik+video oqimi | PASS | rasm MP4 nomi bilan kelsa → failed |
| 12 | 50 qismli serial: 1..50 takrorsiz; har qism o'z holatida (2 uploaded, 1 image_found, 1 failed, 46 waiting_source) | PASS | |
| 13 | Qayta import: mavjud qismlar qayta yuklanmaydi/takrorlanmaydi | PASS | |
| 14 | Raqamsiz yagona video 50 qismli sahifada hech bir qismga taxmin bilan biriktirilmaydi | PASS | |
| 15 | Statuslar: scanning, image_found, video_found, downloading, downloaded, uploaded(=ichki `done`), waiting_source, failed | PASS | `/importstatus` |
| 16 | Soxta muvaffaqiyat yo'q (rasm → video emas; bo'sh → failed) | PASS | |
| 17 | Cover: faqat rasm topilsa va serialda poster bo'lmasa saqlanadi; video o'rniga ishlatilmaydi | PASS (mantiq, fake download) | real yuklash BLOCKED |
| 18 | Telegram kanalga yuborish / Mini App katalogi / backup kanal | **BLOCKED** | mavjud dublyaj→katalog oqimi orqali; real Telegram yo'q |
| 19 | `netsafe.probe` (Range 4 KB, DummyCookieJar, SSRF) haqiqiy HTTP | **BLOCKED** | aiohttp o'rnatilmagan; faqat boshqa funksiyalar bilan fake probe testlangan |
| 20 | Haqiqiy ONShort qismlari uchun video topilishi | **BLOCKED / kutilmaydi** | sahifa token/ticket oqimini ishlatadi; u olinmaydi |

## Cheklovlar (halol)
- ONShort'ning o'z pleyeri videoni sessiya `ticket`i bilan beradi. v6.5 uni **chetlab o'tmaydi**: Playwright ham pleyer endpointini bekor qiladi. Faqat sahifa ochiq beradigan statik `wp-content` video/rasm havolalari olinadi. Ko'p ehtimol skrinshotdagi `wp-content` havolalar rasmlardir; ular `image_found` bo'ladi, video emas.
- Qism tugmalarini bosib (har bir qism uchun alohida) ochish QILINMAYDI — bu ticket oqimini ishga tushiradi.
- Playwright ixtiyoriy: `requirements-playwright.txt` + `playwright install chromium` (Railway'da tizim kutubxonalari kerak bo'lishi mumkin). O'rnatilmasa yoki xato bersa, statik HTML skani ishlaydi va sabab `/importstatus`da ko'rinadi. O'chirish: `/set onshort_render 0`.
