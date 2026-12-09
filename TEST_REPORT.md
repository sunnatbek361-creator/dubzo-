# Test hisoboti (yangilangan)

## Ishga tushirilgan va O'TGAN
- `python -m unittest discover -s tests -t .` → **96 test, hammasi OK** (stdlib `unittest`; pytest/aiohttp/aiogram bu muhitda o'rnatib bo'lmadi — tarmoq yopiq).
- `py_compile` — barcha `.py` fayllar sintaksisi OK (tts_admin.py, admin.py, main.py ham).
- Mutatsiya tekshiruvi: manager kodini ataylab buzdim (limit tekshiruvini o'chirish, fatal-xatoni e'tiborsiz qoldirish, keshni o'chirish) — testlar yiqildi. Breaker tekshiruvi o'chirilganda testlar o'tib ketayotgan edi → qo'shimcha test yozildi.
- `fit_clip` (mavjud kod) VoiceLab `.wav` va mp3 chiqishlari bilan real ffmpeg'da ishladi.
- `scripts/tts_check.py` kalitsiz ishga tushirildi: xatosiz, "sozlanmagan" deb chiqdi (exit 2).

## Testlar nimani qamraydi (soxta HTTP/soxta provayderlar bilan)
Provayder so'rovlari hujjatga mosligi (VoiceLab maydonlari/sarlavhalar/kod xaritasi, ElevenLabs), xato tasnifi, retry/backoff, timeout, rate-limit, circuit breaker, fallback, ElevenLabs akkauntiga O'TMASLIK, kunlik limit, kesh va takroriy matnlarni birlashtirish, parallellik chegarasi, ovoz doimiyligi (o'rtada yiqilganda qayta sintez), doimiy bog'lama (SQLite), admin tembr belgisi, tasnif ishonchliligi, kalitlar loglar/admin matnlarida ko'rinmasligi, kesh TTL/hajm/tmp tozalash, ko'prik (tts_bridge) va eski yo'lga qaytish.

## SINALMAGAN (ishlaydi deb aytmayman)
1. **Haqiqiy API chaqiruvlari** — VoiceLab, ElevenLabs, Gapi bilan: kalitlar va internet yo'q. `python scripts/tts_check.py --voices --synth` ni o'zingiz ishga tushiring.
2. `tts/http.py` dagi **aiohttp transporti** (aiohttp yo'q edi).
3. **Telegram qismi**: `tts_admin.py`, `admin.py` dagi tugma, `main.py` dagi ulanish — aiogram yo'q, faqat sintaksis.
4. **Haqiqiy `gapiring`** (mahalliy zaxira) kutubxonasi: o'rnatib bo'lmadi; adapter soxta modul bilan sinalgan. `role/manner` standartlari va versiyalar farqi tasdiqlanmagan.
5. To'liq `dub()` oqimi (Groq kerak), Railway deploy, `nixpacks.toml`.

## Hujjatdan tasdiqlanMAGAN taxminlar
- VoiceLab `audio_path` ni yuklab olish URL'i hujjatda yo'q: `{base}{audio_path}` deb olindi.
- Bazaviy URL: hujjatda `https://back.aisha.group`; VoiceLab MCP paketi `api.voicelab.uz` ni ko'rsatadi. Standart — hujjatdagisi; `VOICELAB_BASE_URL` bilan o'zgartiriladi.
- Hujjat Gulnoza jinsini aytmaydi → `VOICELAB_BUILTIN_GENDER` (standart neytral). REST'da ovozlar ro'yxati endpointi yo'q.
- Gapi bulut API (`console.gapi.uz/v1/tts`) rasmiy hujjatdan yozildi (so'rov maydonlari, ovozlar, xato kodlari, narx). Hujjatda aniq YO'Q: `/v1/tts/voices` javob shakli (faqat status tekshiriladi) va 202 holatida natijaning aniq javob shakli (audio `Content-Type` bo'yicha aniqlanadi). 202 → `result_url` ni so'rash va `/v1/usage` dagi `available_g` maydoni hujjatdan olingan, jonli tekshirilmagan.
- ElevenLabs xato kodlari (quota → 401/402 matn bo'yicha) mavjud kod va umumiy tajribaga tayanadi; rasmiy sahifada tekshirilmadi.
- ElevenLabs shartlarining ko'p akkaunt bandini topa olmadim — tasdiqlash sizda.


## Yangilanish: Mini App, reklama, parallel ishlar, Gemini, ko'p akkaunt
Ishga tushirilgan va o'tgan: `python -m unittest discover -s tests -t .` (Python, jumladan **haqiqiy Chromium** da Mini App testlari)
va `node tests/sched.test.js` (17 test).
- **00:00 va sekin yuklanish sababi topildi**: sizning 3 ta videoda `moov` atomi faylning OXIRIDA. `webvideo.py` ularni 0.2 s da
  faststart qiladi (video oqimi bit-bit bir xil). Davomiylik bazaga yoziladi va serverdan keladi.
- **Seriyaga qo'shish** (yuklash → navbat → saqlash → davomiylik → ijro), uzilgan yuklashni davom ettirish, qayta yuklash,
  bir nechta fayl (ommaviy) — sizning haqiqiy videolaringiz bilan sinalgan.
- Parallel ishchilar (`DUB_WORKERS`), navbat monitori, per-job hisobot, Gemini umumiy cheklov — sinalgan (soxta API bilan).
- api.py ni tahrirlashda 30 ga yaqin endpoint tasodifan o'chib qolgan edi: tiklandi va `RouteRegressionTests` qo'shildi.

SINALMAGAN: haqiqiy Gemini/Gapi/VoiceLab/ElevenLabs chaqiruvlari; Telegram ichidagi Mini App (iOS/Android WebView);
H.264 ijrosi brauzerda (WebM bilan sinaldi); Railway'da to'liq `dub()` oqimi; ekran yozish/skrinshotni to'xtatish
(texnik jihatdan mumkin emas — faqat qiyinlashtiriladi).
