# TEST_REPORT_V6_7

Holatlar: **PASS** — haqiqatan sinalgan · **PASS (MOCK)** — soxta provayder/stub bilan · **BLOCKED** — shu muhitda sinab bo'lmaydi · **NOT DONE** — qilinmagan.
Umumiy: `python -m unittest discover -s tests -t .` → **394 test OK, 18 tasi o'tkazib yuborilgan** (o'tkazilganlar: aiohttp/fastapi/PostgreSQL/haqiqiy tarmoq kerak bo'lganlar). `node tests/sched.test.js` → 17 OK.

## Real fayl / real vosita bilan (PASS)
| Tekshiruv | Qanday | Natija |
|---|---|---|
| `fit_clip` buzilgan/bo'sh/yo'q audio bilan yiqilmaydi | haqiqiy ffmpeg, 4 holat | PASS |
| QC: jim audio, audio yo'q, qora video, qisqa davomiylik, noto'g'ri kodek, kesilgan nisbat, kesilgan fayl, 0 bayt, axlat | ffmpeg bilan yaratilgan fayllar | PASS |
| QC foydalanuvchining 6 haqiqiy videosida | sizning fayllaringiz | 3 ta yangi VID_ klip QC OK; 3 ta eski qism faqat "faststart yo'q" (haqiqiy topilma: xom manbada moov oxirida; katalogga `ensure_web_ready` qo'shadi) |
| Qism raqamini aniqlash (Episode 1, EP02, S01E03, 3-qism, 04, Part 5, izoh > fayl nomi) | sof mantiq, 12 nom | PASS |
| 3 ta haqiqiy VID_… klip `episode_unconfirmed` bo'ladi, SHA-256 turlicha | haqiqiy fayllar nusxasi | PASS |
| Takroriy fayl rad, buzilgan/HTML fayl `invalid`, bir qismga ikki fayl aralashmaydi, `/epset` tasdiqlash | ffmpeg fayllar | PASS |
| Sponsor skip vaqti (1 s va 3 s) o'zgarganda asosiy `<video>` elementi, src, currentTime, volume, playbackRate o'zgarmaydi | **haqiqiy Chromium** (Playwright), Telegram WebApp va /api — STUB | PASS |
| Eski (v6.6) SQLite fayl bazasi yangilanadi, eski personaj/serial ma'lumoti saqlanadi | haqiqiy fayl baza | PASS |
| MFCC ovoz izi haqiqiy audioda hisoblanadi | 6 haqiqiy video, 223 oyna | PASS (hisoblash); **aniqlik o'lchanmagan** |

## MOCK bilan (PASS (MOCK))
- Provayder router (12 test): priority, 5xx fallback, 429 backoff (soxta soat), kvota tugashi → keyingi provayder, rate limit/daqiqa, bir kalitga bir vaqtda 1 so'rov, 401 → kalit o'chadi, circuit breaker ochiladi/tiklanadi, 30 ta kalit (limit yo'q), kalit bazada shifrlangan va ro'yxatda ko'rinmaydi. **Haqiqiy tashqi API chaqirilmagan.**
- OnShort metadata: noto'g'ri poster (HTML) bog'lanmaydi, to'liq bo'lmasa `metadata_pending`, mavjud serial posteri almashmaydi. Tarmoq/tarjima soxta.
- Personaj: ovoz izi bo'yicha bir xil F0 + boshqa tembr = boshqa personaj (sintetik signal), qulflash, ajratish, birlashtirish, ovoz tarixi, ko'rinishlar jadvali, `speaker_uncertain`.
- Tarjima validatori (`qc.check_translation`): bo'sh/qilinmagan/takroriy/qator soni mos emas.

## Haqiqiy audio tajribasi (aniqlik emas)
MFCC (mean+std, 19+19) ovoz izi. Haqiqiy epizod audiosi oynalarida: bir xil oyna (ovoz balandligi/filtr o'zgargan) masofa p50=0.08, p99=0.41; **qo'shni oynalar** (turli gapiruvchi bo'lishi mumkin) p50=0.91, p90=1.44; **±20% pitch/formant siljitilgan** ("boshqa odam" proksisi) p10=1.29, p50=1.78. Ya'ni ajratish **ZAIF**: siljitilgan ovoz o'z nusxasidan uzoq, lekin qo'shni oynalardan farqi kichik. Shu sabab ovoz izi faqat **veto** (masofa > 1.5 → boshqa personaj) va ikkilamchi baho sifatida ishlatiladi. Ground-truth speaker yorliqlari yo'q → erkak/ayol va "bir odam = bir ovoz" aniqligi **o'lchanmagan**. Speaker aniqlash to'liq ishlaydi deb **aytilmaydi**.

## BLOCKED / NOT DONE (halol ro'yxat)
- **PostgreSQL + Alembic migratsiyasi — NOT DONE.** Muhitda PostgreSQL server ham, psycopg/alembic ham yo'q. Loyiha SQLite'da qoladi (Railway volume `/data`); sxema o'zgarishlari idempotent `ALTER/CREATE IF NOT EXISTS` bilan, mavjud baza saqlanadi.
- **Redis navbat, alohida worker jarayoni — NOT DONE.** Doimiy DB-navbat (`jobqueue`, v6.4) ishlaydi.
- **Neyron diarization / x-vector/ECAPA embedding — NOT DONE** (torch yo'q). Jonli yo'lda hamon segment-darajali F0/formant/Gemini ovozlari ishlaydi; MFCC iz faqat yordamchi.
- **Real Gemini/Groq/VoiceLab/ElevenLabs/Gapi chaqiruvlari — BLOCKED** (tarmoq yo'q, kvota/kalitlar). Tarjima sifati va TTS ovozi real API bilan shu sessiyada sinalmagan.
- **Telegram Android WebView — BLOCKED.** Faqat Chromium bilan sinaldi. **HTTP Range/206 serverda — BLOCKED** (fastapi o'rnatilmagan; Chromium testidagi server — test stub).
- **Real Railway deploy — BLOCKED/NOT DONE** (sessiyada deploy qilinmadi).
- **HLS yuklash, OnShort himoyalangan oqim — NOT DONE (ataylab):** ticket/token oqimi chetlab o'tilmaydi. Videolar Telegram orqali yoki volume `inbox/` orqali.
- Provayder router **mavjud Gemini/Groq/TTS chaqiruvlariga ulanmagan** (ular o'z kalit-halqasi/fallback'ida ishlaydi) — yangi provayderlar uchun tayyor qatlam.
- Jonli yo'lda `character_appearances.episode` hozircha 0 (qism raqami `cloud_dub` ga uzatilmaydi).
- `geminitr.segment_gender_run` Gemini 2-kalit fallback tahriri qilinmagan. Groq fallback tarjima yo'li hamon ketma-ket.
- Tarjima konteksti/lug'at/pronunciation matni v6.7 da yangilanmagan: avvalgi `geminitr` (parallel bo'laklar, oldingi/keyingi qator konteksti) o'zgarishsiz.
- 14 majburiy testdan to'liq real bajarilmaganlari: 4 (tarjima real API), 5 (parallel tarjima — real API yo'q), 6–8 (real speaker aniqligi), 9–10 (real API fallback/quota — faqat MOCK), 12 (WebView), 13 (audio/video sync: faqat `fit_clip` va QC davomiylik tekshiruvi, haqiqiy dublyaj bilan emas), 14 (Mini App tugmalari: faqat statik tekshiruv).
