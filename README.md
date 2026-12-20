# Dubzo — dublyaj boti + mini app (uz / ru)

## Ishga tushirish
```
sudo apt install ffmpeg
pip install -r requirements.txt
cp .env.example .env   # to'ldiring
export $(grep -v '^#' .env | sed 's/ #.*//' | xargs) && python main.py
```
Mini app uchun HTTPS manzil kerak (`WEBAPP_URL`): Render/Fly/Cloudflare Tunnel va hokazo.
Bot ichidagi bitta jarayon: bot + API + mini app (PORT).

## Sozlamalar va rejimlar
- Faqat `BOT_TOKEN` va `ADMIN_IDS` majburiy. `.env` avtomatik o'qiladi; qolgan hamma narsa ixtiyoriy.
- Ustuvorlik: botda `/set` (baza) > muhit/.env > standart.
- Rejim avtomatik: ommaviy manzil topilsa (PUBLIC_URL, Render, Railway, Fly) — webhook, aks holda polling.
- **Webhook / Polling admin panelda:** `/admin` → 🌐 Webhook / Polling (yoki Mini App → 🛠 Admin → 🌐 Bot rejimi).
  📡 Polling (manzil kerak emas) · 🌐 Webhook (doimiy https manzil) · ♻️ Avto. Tanlov bazada saqlanadi, qayta ishga
  tushganda ham amal qiladi. Buyruqlar: `/mode polling|webhook [https://manzil]|auto`, `/webhook`.
  Manzil ishlamasa webhook o'rnatilmaydi (bot "o'chib" qolmasligi uchun). Avto-tunnel manzili vaqtinchalik —
  u bilan polling afzal; webhook uchun o'z domeningizni (Render/Railway/Fly) kiriting.

## Admin ishlashi
1. `/newseries Sarlavha | Заголовок | Janr | 50`
2. **Katta video (20 MB dan ortiq) — Mini App orqali:** 📱 Mini App → 🛠 Admin → 🎞 Seriallar → serial → «⬆️ Qism yuklash».
   Hajm cheklovisiz, 8 MB bo'laklab yuklanadi, internet uzilsa o'sha joydan davom etadi. Telegram bot esa
   20 MB dan kattasini yuklab bera olmaydi (shuning uchun avval qism qo'shilmas edi).
   Kichik video uchun botga yuborish ham ishlaydi, caption: `<serial_id> <qism> <uz|ru> <raw|dub|dubonly>`
   - raw: tayyor dublyajli video, shunchaki saqlanadi
   - dub: dublyaj + asl ovoz/musiqa past; dubonly: faqat dublyaj
3. Video: serverda `STORAGE_DIR` ga + backup kanalga (#s1 #e005 #uz teglari bilan) saqlanadi.
4. `/plan week 7 100`, `/plan month 30 300` — Premium narxi (Stars) va muddati; `/grant ID KUN`, `/revoke ID`.
5. Referal: `/set ref_days 2` (har bir yangi do'st uchun kun), `/set ref_max 50` (cheklov). `/admin` — barcha buyruqlar.
6. Baza har 6 soatda backup kanalga yuboriladi. `/series`, `/requests`, `/done <id>`.

## Foydalanuvchi
- Mini app: katalog, qismlar, ovoz tili (uz/ru), reklama (Adsgram), Premium (Telegram Stars) — reklamasiz.
- Botda: o'z videosini dublyaj qildirish, kino so'rash.

## Himoya (nimani qiladi / nimani QILOLMAYDI)
- Botdan yuborilgan videolar `protect_content` bilan: saqlash/forward yo'q.
- Mini app: yuklab olish tugmasi yo'q, imzolangan 2 soatlik havola (foydalanuvchiga bog'langan), 
  har bir kadrda harakatlanuvchi foydalanuvchi ID suv belgisi, ilova yopilganda pauza.
- Ekranni yozib olish yoki skrinshotni brauzer/web-view darajasida 100% to'sib bo'lmaydi;
  suv belgisi esa sizib chiqqan nusxani kim tarqatganini aniqlashga yordam beradi.
- DRM (Widevine) kerak bo'lsa, pullik video xizmat (Mux, Bunny Stream, Cloudflare Stream) ulanadi.

## Cheklovlar
- Telegram orqali yuklab olish: botning o'z 20 MB cheklovi v6.10 da olib tashlandi (fayl hajmi oldindan tekshirilmaydi). Telegramning bulutli Bot API serveri o'zi >20 MB ni bermaydi — bunday fayl uchun o'z Bot API serveri (`BOT_API_URL`) yoki Mini App «Qism yuklash» (hajm cheklovisiz).
- Bepul serverda disk kichik: video hajmi o'sganda Cloudflare R2/Backblaze ga o'tkazish kerak.
- Dublyaj tezligi va rejimlari:
  - **Bulut rejimi** (`cloud_dub.py`, Termux va kuchsiz serverlar uchun `requirements-light.txt`): Groq Whisper API (`GROQ_API_KEY`) + Azure/Google tarjima + `edge-tts` + sof Python F0 ovoz jinsi aniqlash (`numpy`/`librosa`/`pydub`/`faster-whisper` kerak emas). Botda `/set groq_api_key ...` yoki `.env` orqali yoqiladi.
  - **Lokal rejim** (`faster-whisper` + `librosa` + `pydub`): `DUB_BACKEND=local` yoki `GROQ_API_KEY` bo'lmaganda.
  - Eng katta tezlik — qismlarni oldindan dublyaj qilish: tomoshabin kutmaydi.
- Faqat sizda huquq bor yoki litsenziyalangan kontentni joylang.

## O'zbekcha dublyaj sifati va personajlar ovozi
- Dublyaj tili standart bo'yicha **faqat o'zbekcha** (`dub_langs=uz`; ruscha kerak bo'lsa `/set dub_langs uz,ru`).
- Har bir personaj alohida ovoz oladi (standart 6 tagacha, `/set max_speakers 4..8`). Mayda "tasodifiy" personajlar
  eng yaqin asosiy personajga qo'shiladi, shunda ovoz sakramaydi.
- **Tabiiy ovoz uchun ElevenLabs kerak** (o'zbekcha uchun v3 va undan yangi modellar). Bepul Edge-TTS da o'zbekcha
  faqat 2 ta ovoz bor (Sardor, Madina): 4+ personaj bo'lsa ular faqat balandlik/tempi bilan ajratiladi, bu robotroq.
  1. `/set elevenlabs_api_key KALIT`
  2. ElevenLabs Voice Library'dan o'zbekcha ovozlarni «My Voices»ga qo'shing va ID larini kiriting:
     `/set el_voices_male ID1,ID2,ID3`, `/set el_voices_female ID1,ID2` (🎙 Dublyaj & Tarjima → 👨/👩 tugmalari).
     Birinchi ovoz eng ko'p gapiradigan personajga beriladi.
  3. Ovozlar kiritilmasa va klonlash ON bo'lsa — har personajning asl ovozi klonlanadi (pullik tarif kerak).
- Tarjima: kontekstli (butun suhbat), `sen/siz` izchil, raqamlar so'z bilan, har bir qator uchun belgilar chegarasi.
  Joyiga sig'maydigan qatorlar ovozlashtirishdan oldin qisqartiriladi, shuning uchun nutq tezlatilmaydi (ko'pi bilan 1.3x).
- Model nomi `/set elevenlabs_model ...` orqali o'zgaradi (ElevenLabs'ning yangi o'zbekchani qo'llovchi modeli chiqsa).


## v6.2 yangiliklari (qisqacha)
- **Import:** `/import <havola> [auto|from N|only 3,5-7|redo 14] [sid=<id>]`, `/importstatus` — ONShort sahifasi yoki .mp4 havola.
  Mavjud qismlar qayta yuklanmaydi; ochiq video bo'lmasa qism «Video manbasi kutilmoqda» holatida qoladi. Himoya aylanib o'tilmaydi.
- **Zaxira kanal:** `/bkch` (holat, on/off, main/backup, retry, unknown, set). Yuborilmaganlar navbatda qoladi.
- **Sponsor:** `/sponsors`, `/sponsordel`, takror video rad etiladi.
- **Vaqt kodi:** har qism uchun `[sync]` logi; A/V siljish avtomatik tuzatiladi.
- **Mini App:** 🏠 tugmasi (sarlavha, serial, Premium, Admin, pleyer), so'rov vaqt chegarasi va takroriy bosishdan himoya.
- Test hisoboti: `TEST_REPORT_V6_2.md`. Statik jadval: `MINIAPP_BUTTONS.md`. O'zgarishlar: `CHANGES_V5.md`.
- DB migratsiyalari avtomatik va xavfsiz (CREATE IF NOT EXISTS / ALTER, eski ma'lumot saqlanadi).
- `.env` va kalitlar zipga/GitHub'ga kirmaydi; `.env.example` dan nusxa oling.


## v6.4 (qisqa)
- Doimiy dublyaj navbati (`dub_jobs`): `/jobs`, `/jobpause`, `/jobresume`, `/jobcancel`, `/jobhold`, `/jobunhold`, `/jobretry`, `/jobprio`, `/perf`. Restartdan so'ng tiklanadi. Sozlamalar: `dub_workers`, `dub_retries`, `queue_paused`.
- Parallel tarjima (`gemini_parallel`, default 3), kontekst: epizod "brief"i + atrofdagi asl qatorlar.
- 1 personaj = 1 ovoz (boshqa personajning ovozi olinmaydi, DB bog'lama saqlanadi, admin tanlovi ustun).
- Jins: F0 + formant (tembr) belgisi; bola/noaniq ovoz → neytral ovoz.
- `/health` (Railway healthcheck, `railway.json`). Hisobotlar: TEST_REPORT_V6_4.md, PERFORMANCE_REPORT_V6_4.md, UNRESOLVED_V6_4.md, MIGRATIONS_V6_4.md.
- API kalitlari: har xizmat uchun 10 tagacha akkaunt (`tts/keystore.py MAX_ACC=10`).


## v6.5 — ONShort media havolalari
`sources/medialinks.py` (tasniflash/tekshirish), `sources/render.py` (ixtiyoriy Playwright), `netsafe.probe`.
Rasm hech qachon video bo'lmaydi; faqat ochiq, tokensiz, haqiqiy video fayl (imzo + Content-Type + ffprobe) yuklanadi.
Statuslar: scanning → video_found → downloading → downloaded → uploaded(=`done`); image_found; waiting_source; failed.
Hisobot: TEST_REPORT_V6_5.md.


## v6.6
- **Doimiy personajlar** (`characters.py`): har bir serial uchun character_id; yorliq (S1/S2) har qismda o'zgarsa ham F0+tembr profili bo'yicha o'sha personajga bog'lanadi; ovoz `c<id>` kaliti bilan saqlanadi. Admin: `/characters <serial>`, `/charvoice c<ID> REF`, `/charname`, `/charapprove`, `/charmerge`.
- **inbox importi** (ONShort uchun ruxsatli muqobil): Telegramda admin videoni `inbox <papka> <qism>` caption bilan yuboradi (≤20 MB) yoki volume'dagi `inbox/<papka>/` ga qo'yadi; keyin `/import inbox://<papka> sid=<serial>`.
- Statuslar: scanning, video_found, downloading, validating, downloaded, uploaded(=done), waiting_source, failed, image_found. SHA-256, davomiylik va takroriy fayllar `/importstatus` da.
- Railway: `railway.json` (RAILPACK, /health), `railpack.json` (apt ffmpeg). Hisobot: TEST_REPORT_V6_6.md.

## v6.7 (qisqa)
Video qabul qilish (`/project`, `/intake`, `/epset`), avtomatik sifat nazorati (`qc.py`, `quality_review`), personaj ovoz izi/qulf/ajratish/tarix, provayder registry+router (`/providers`…), sponsor skip vaqti (`/sponsorskip`, `/set sponsor_skip_after`), OnShort `metadata_pending`, kalit limiti olib tashlandi. Hujjatlar: `TEST_REPORT_V6_7.md`, `API_PROVIDER_GUIDE.md`, `CHARACTER_VOICE_GUIDE.md`, `CHANGED_FILES_V6_7.md`. Qilinmagan narsalar (PostgreSQL, Redis, neyron diarization…) — TEST_REPORT_V6_7.md oxirida.
v6.7 qo'shimcha: ko'p kanalli majburiy obuna (`/fsub`), serial lug'ati (`/gloss`), Mini App obuna oynasi. Joylash: `DEPLOYMENT_GUIDE.md`.
