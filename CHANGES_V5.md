# O'zgarishlar (v5)
- **Orqa fon ovozi**: eski filtr mono manbada fonni ~12 dB pasaytirib yuborardi (EQ + kuchli sidechain + amix 2 marta kamaytirishi).
  Endi `BG_LEVEL` (standart 0.6) va yumshoq ducking; `amix normalize=0`. Mono sinov signalida o'lchandi (tests/test_v5.py).
- **Gemini bilan ovoz toifasi (taxminiy)**: har personajning 3 ta eng uzun bo'lagi audio sifatida Gemini'ga yuboriladi
  (GEMINI_API_KEY_1). Akustika noaniq bo'lsa Gemini hukmi olinadi; aniq akustika (F0 chegaradan >=18% uzoq) saqlanadi.
  `GEMINI_GENDER=0` bilan o'chadi. Xatoda mavjud natija o'zgarmaydi.
- **Seriyaga qo'shish**: Admin panel boshida «⚡ Tayyor videoni serialga qo'shish» (qayta dublyaj YO'Q, qism raqami avtomatik,
  bir nechta fayl). Oddiy yuklashda ham standart tur endi «raw».
- **Telegramdan yuklab olish**: TimeoutError tuzatildi (15 daqiqa, 3 urinish); Bot sessiyasi timeouti 300 s.
- **VoiceLab**: so'rov endi hujjatdagidek multipart/form-data; tarmoq xatolarida sabab matni ko'rinadi (DNS/SSL/ulanish).
- Har bir xizmat uchun 10 tagacha akkaunt kaliti.
- `.env` zipdan chiqarildi (ichida haqiqiy kalitlar bor edi!).

## v5.1 — qo'shimchalar (2026-12-08 kechqurun)

- **`.env` avto-yaratilmaydi.** `run.sh` endi `.env.example` ni nusxalamaydi. BOT_TOKEN env/`.env` da bo'lmasa, ishga tushirishda so'raydi (faqat shu jarayon uchun, faylga yozilmaydi).
- **Chatdan sozlama:** `/importkeys` (yoki `/importenv`) ostiga `.env` qatorlarini qo'ying — kalitlar (`GAPI_API_TOKEN_1=...`) va oddiy sozlamalar (`WEBAPP_URL`, `PUBLIC_URL`, `BG_LEVEL`, `BG_METHOD`, `GEMINI_GENDER`, `GEMINI_MODELS`, `TRANSLATOR_ORDER`, `TTS_PRIORITY`, `TTS_MODE` ...). Qiymatlar tekshiriladi, xabar o'chiriladi. `BOT_TOKEN`, `ADMIN_IDS`, `MODE` chatdan qabul qilinmaydi.
- **Mini App URL avto-ulanish:** `normalize_url` (sxemasiz → https, http → https); Railway (`RAILWAY_PUBLIC_DOMAIN`/`RAILWAY_STATIC_URL`), Render, Fly, Koyeb, HF Space manzillari avtomatik; hech narsa bo'lmasa avto-tunnel. `/set webapp_url|public_url`, admin tahriri va `/importkeys` menyu tugmasini darhol yangilaydi.
- **Tarjima "Pro":** modellar zanjiri Pro → Flash (bir kalitda, kvota tugasa keyingi modelga), butun epizod bo'yicha "hikoya xulosasi" (personajlar, sen/siz, atamalar) har bo'lakka beriladi, muharrir (2-kalit) o'sha xulosa bilan tekshiradi. Xulosa ishlamasa tarjima to'xtamaydi.
- **Jins aniqlash:** akustika (F0) + Gemini audio (har personajdan 4 ta kesma) birlashtiriladi; aniq akustika saqlanadi, noaniq oraliqda Gemini hal qiladi.
- **Yagona sozlama tekshiruvi:** `config.clean_setting` — `/set`, admin tahriri va chatdan import bir xil qoidalar.
- Testlar: `tests/test_v6.py`.

**Sinalmagan:** haqiqiy Gemini/VoiceLab/Gapi/ElevenLabs chaqiruvlari, Telegram Mini App ichidagi ko'rinish, Railway deploy, to'liq `dub()` oqimi (faqat soxta transport bilan sinalgan).

## v5.2 — 2026-12-09

- **Dublyaj bo'limi endi faqat admin uchun** (`/set dub_access admin|all`, standart `admin`). Oddiy foydalanuvchida menyudan dublyaj tugmasi yashiriladi, video yuborsa "bo'lim yopiq" deydi.
- **Botda serialga qo'shish (admin):** botga video yuboring → «➕ Serialga qo'shish» → serial → qism raqami (➖/➕, avtomatik keyingisi) → Tayyor video / Dublyaj + fon / Faqat dublyaj. GROQ kaliti bo'lmasa ham tayyor videoni qo'shish mumkin; adminga davomiylik chegarasi yo'q.
- **Pleyer qayta yozildi:** o'z boshqaruvi (play/pauza, surish chizig'i, vaqt) — vaqt har doim serverdagi davomiylikdan ham olinadi ("00:00 / 00:00" bo'lmaydi); **ReelShort kabi avto-keyingi qism** (3 soniya hisoblagich, «Hozir»/«Bekor»), tepaga surish = keyingi, pastga = oldingi qism; keyingi qism 60% da oldindan yuklanadi.
- **00:00 / sekinlik sabablari tuzatildi:** (1) har bir video berilishidan OLDIN moov/kodek tekshiriladi va kerak bo'lsa joyida tuzatiladi (eski fayllar ham); (2) ketma-ket tomoshada soatiga 40 ta "boshidan so'rov" limiti videoni to'sib qo'yishi mumkin edi — 300 ga ko'tarildi, iOS 2-baytlik so'rovi sanalmaydi; (3) `no-store` o'rniga `max-age=3600`.
- **Reklama joylari:** yangi `list` (katalog orasida, 4- va 10-kartadan keyin) va `detail` (serial sahifasi) banner pozitsiyalari; Admin → Reklama JSON'ida misollar bor.
- **VoiceLab tekshiruvi** endi haqiqiy (5 belgilik «Salom»): bosqichlar alohida aytiladi — ulanish (DNS/proxy), kalit (401/403), balans (402), xizmat (503), audio yuklab olish. «Aloqa yo'q» sababi aniq ko'rinadi.
- **Jins aniqlash (kuchaytirildi):** Gemini AUDIO endi HAR BIR bo'lakni alohida tinglaydi (100 tagacha, arzon Flash modellar birinchi) + F0 akustikasi + tarjimon matni → personaj bo'yicha ballar. Bitta personaj ichida ikkala jins eshitilsa — alohida personajga ajratiladi. Tekshiruv `limit_speakers` dan OLDIN. Sozlama: `GEMINI_GENDER=0` o'chiradi, `GEMINI_VOICE_MODELS` modellarni almashtiradi.
- Testlar: 211 ta (`tests/test_v6.py` yangilari: fuzziya, bo'lak tasnifi, VoiceLab bosqichlari, kirish/banner, haqiqiy ffmpeg bilan moov-oxirida → tuzatish).

**Sinalmagan (haqiqiy muhitsiz):** Gemini audio/VoiceLab/Gapi/ElevenLabs jonli javoblari, pleyerning Telegram WebView'dagi (iOS/Android) ishlashi, avto-keyingi qism va surish, botdagi tugmalar oqimi (aiogram bu muhitda o'rnatilmagan — faqat sintaksis/nomlar tekshirilgan).

## v5.3 — zaxiradan tiklash

- `/restore` — zaxira `.db` faylini botga yuboring va izohiga `/restore` yozing (yoki faylga javob sifatida). Baza tekshiriladi (butunlik, Dubzo jadvallari) va joriy bazaga to'liq tiklanadi: sozlamalar, saqlangan kalitlar, foydalanuvchilar/premium, seriallar, qismlar, ovoz xaritasi. Eski tunnel manzili platforma manzili bilan almashtiriladi, video yo'llari `STORAGE_DIR` ga moslanadi.
- `/restorevideos` — zaxira kanalidagi `file_id` orqali yo'qolgan videolarni qayta yuklaydi (Bot API chegarasi: 20 MB gacha).
- Baza faylida videolarning o'zi YO'Q — faqat yozuvlar.

## v5.4
- Reply-klaviaturadagi "📱 Dubzo ilovasi" tugmasi olib tashlandi (ilova menyu tugmasi va xush kelibsiz xabaridagi inline tugma orqali ochiladi).
- Groq JSON xatosi (400 "Failed to validate JSON") bardoshli qilindi: `reasoning_effort=low`, `failed_generation` dan JSON olish, `response_format`siz qayta urinish; bo'lak 40→25. Qisqartirish ishlagani uchun dublyaj ovozi oldin/keyin kelishi kamayadi.
- Gemini: `AQ.` kalit — Google'ning yangi rasmiy formati (to'g'ri). Barcha sozlangan modellar 404 bersa, `ListModels` orqali kalit ko'ra oladigan modellar avtomatik topiladi va ishlatiladi; 404 matni xabarga qo'shiladi. Yangi `/gemini` buyrug'i kalitlarni tekshiradi (kalit ko'rsatilmaydi).
- Sponsor video yuklash: disk joyi tekshiruvi (507 + aniq xabar), og'ir tayyorlash fonda, Adsgram 90 s timeout.
- Mini ilova: tez bosishda/yopishda eski `play` zanjiri pleyerni qayta ochmaydi (qism tanlash tugmalari "qotib qolishi" tuzatildi).
- Joy tejash: yangi qism/dublyaj/reklama videolari 720p CRF27 gacha siqiladi (`store_compress`, standart yoqilgan); `/compress` (mavjudlarini fonda siqish), `/disk` (Volume holati).
- Dublyaj ovozi: rubberband (formant saqlanadi) bo'lsa — titrash kamayadi, bo'lmasa atempo; klip boshida fade-in; `FIT_OVERRUN` 0.30.
- Zaxira kanaldan avtomatik tiklash (`library.restore_missing`): ishga tushganda va `/restorevideos`. Adashmaslik: bir xil file_id takrorlansa o'tkaziladi, davomiylik mos kelmasa o'chiriladi. Kanaldagi har xabar `🆔 DZ-s<serial>-e<qism>-<til>` yorlig'iga ega.
- 👑 Faqat-Premium qismlar: `/vip <serial> <qism|all> <on|off>`; Mini ilovada 👑 belgisi; server obuna/reklama bilan o'tkazmaydi.
- Karta orqali to'lov: `/card <raqam> | <ega>`, `/cardprice <reja> <so'm>`; mini ilova → Premium → 💳; foydalanuvchi chekni botga yuboradi, adminlarga ✅/❌ tugmali xabar boradi (bir marta hal qilinadi), tasdiqlansa Premium yoqiladi. `/payments` — kutilayotganlar.
- VoiceLab tekshiruvi: saqlangan kalit matnidagi nuqsonlar ('...', bo'sh joy, tirnoq, qisqa) serverga yuborishdan oldin aniq aytiladi.
- /gemini kalitlarni bazadan (/importkeys) ham o'qiydi (avval faqat muhitdan o'qib 'kiritilmagan' deb xato aytardi).
- /gemini endi har bir modelni alohida sinaydi (✅ vaqt / ❌ sabab) va ishlaganlarini /set gemini_models uchun tavsiya qiladi.

## v5.9
- Keyingi qism avtomatik o'tishi: tugash zanjiri (post-reklama) xatoga tushsa ham hisoblagich chiqadi; WebView `ended` bermasa, oxiriga yetish o'zimiz aniqlanadi.
- `/vip` — tugmali menyu: kinoni tanlab "hammasi 👑", "hammasi bepul", "1–3/1–5/1–10 bepul, qolgani 👑". `/vip <id> from <N> on` — N-qismdan boshlab Premium; qoida keyin yuklangan yangi qismlarga ham qo'llanadi.
- `/sponsor` — sponsor videoni bot orqali qo'shish (video + izoh yoki mp4 havola): brauzerga tayyorlaydi, siqadi, "video oldidan majburiy" slotni o'zi yaratadi.
- Tavsif tarjimasi: bitta tilda kiritilgan tavsif ikkinchi tilga avtomatik tarjima qilinadi (Gemini → Google zaxira); `/trdesc <serial>` qayta tarjima.
- Gemini: topilgan ishlaydigan modellar xotirada saqlanadi (har ishda 404 modellarda vaqt ketmaydi).

## v5.10
- Zaxira kanal: izohdan (🆔 DZ-s…-e…-uz, #s #e #uz yoki «Serial nomi — 14-qism») qismni aniqlab bog'lash; adashmaslik: aniq yorliq ishonchli, taxminiy (nom bo'yicha) faqat davomiylik mos kelsa, bir file_id ikki qismga bog'lanmaydi.
- Bot kanalda admin bo'lsa, kanalga tashlangan video avtomatik indekslanadi (`channel_post`); zaxira kanaldan forward qilingan videolar `/reindex` bilan bog'lanadi va yo'qolgan fayllar tiklanadi.
- `/lib` — qismlar holati (✅ fayl · ☁️ faqat zaxirada · ❌ yo'q · 👑); `/fixlayout` — fayllarni s<serial>/e<qism>_<til>.mp4 tartibiga keltiradi.
- `backup_protect` (standart 0): zaxira videolari forward qilinadigan bo'ladi (qayta indekslash uchun).
- `/sponsor` yoki zaxira forward izohli video endi dublyaj sifatida qabul qilinmaydi (IsDubMedia filtri).

## v6.0 (Upgrade Dubzo to v6.0 - Premium, Auto Episodes, AI Dubbing and Source Integration)

**Yangi:**
- `netsafe.py` — SSRF himoyasi (private/loopback/link-local IP, localhost, `.internal`, port, credentials, redirect qayta tekshiruvi), xavfsiz yuklash (hajm chegarasi; 401/402/403 = himoyalangan, aylanib o'tilmaydi).
- `sources/` — manba adapterlari (`onshort`, `direct` .mp4). **ONShort adapteri haqiqiy saytda SINALMAGAN** (sandbox ruxsat bermadi); testlar HTML fixture bilan.
- `importer.py` + `/import`, `/importstatus` — qaysi qismdan davom etish: `auto` (mavjud bo'lmaganlar), `from N`, `only 3,5-7`, `redo 14`, `sid=`; mavjud qismlar qayta yuklanmaydi, takror qism yaratilmaydi; sha1 cache; har qism alohida holat (`source_items`); xato faqat shu qismni yiqitadi; restartdan keyin tugamagan qismlar tiklanadi. Boshlashdan oldin huquq tasdig'i.
- Admin tashlagan qo'llab-quvvatlanadigan havola avtomatik `/import` rejasiga yo'naltiriladi.
- Sponsor: sha1 bo'yicha takror rad etish, `/sponsors`, `/sponsordel`, yuklash SSRF himoyali.
- Zaxira kanal: `/bkch` (holat+tekshirish, on/off, main/backup ID, retry, unknown, set); `backup_queue` (yuborilmaganlar qayta uriniladi, startda ham), `backup_unknown` (raqami noaniq — admin tasdig'i), qism hash (`vhash`) va oxirgi muvaffaqiyatli zaxira vaqti.
- Vaqt kodi: `webvideo.diagnose/sync_problems/log_diagnosis`; A/V siljish yoki uzunlik farqi bo'lsa `ensure_web_ready` avtomatik tuzatadi (`syncfix`); har qism uchun `[sync]` log.
- Mini App: `api()` vaqt chegarasi + takroriy so'rovni bloklash; `MINIAPP_BUTTONS.md` (statik jadval).

**Testlar:** tests/test_v6_import.py, test_v6_sync.py, test_v6_backup.py, test_v6_miniapp_static.py.

**Bajarilmadi / sinalmagan:** haqiqiy ONShort, Telegram WebView/Android, Telegramga yuborilgan video davomiyligi, haqiqiy Telegram zaxira yuborish/tiklash, diarizatsiya embedding (jins ajratish F0 + Gemini bilan qoldi), `fit_clip` chidamlilik tuzatishi va Gemini 2-kalit zaxirasi (xavfsizlik tekshiruvi bloklagan).

## v6.1 + v6.2
- ONShort: «1», «E01», «Episode N», «N-qism», diapazon («Episodes 1–50»), HTML ichidagi JSON ro'yxat; havolasiz qismlar `waiting_source` («Video manbasi kutilmoqda»).
- Sponsor: bir soniyada ikki yuklash fayl nomi to'qnashuvi tuzatildi.
- Mini App: Premium va Admin sahifalarida 🏠 tugmasi.
- Testlar: test_v6_apilogic.py (auth/Premium/play/sponsor zanjiri), test_v6_migration.py, buyruq himoyasi (statik).
- `TEST_REPORT_V6_2.md` — PASS/FAIL/BLOCKED jadvali.


## v6.3 + v6.4
See CHANGED_FILES_V6_4.md, TEST_REPORT_V6_4.md, UNRESOLVED_V6_4.md.
