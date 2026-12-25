# AUDIO_QUALITY_REPORT (v6.9)

**Usul.** Provayderga (Edge/ElevenLabs/VoiceLab/Gapi) tarmoq yo'q, shuning uchun TTS chiqishining o'zi **tekshirilmadi**. Buning o'rniga 6 ta haqiqiy foydalanuvchi videosidan olingan 10 ta *haqiqiy nutq* klipi (TTS o'rnida) loyihaning HAQIQIY funksiyalaridan (`_fit_clip_impl`, `mux` filtrlari, `build_track`) o'tkazildi: `scripts/audio_audit.py`, o'lchovlar `audiodiag.py` (flutter 10–30 Hz, jitter, click, RMS, F0). Xom natijalar: `reports_data/audit_v69.json` (oldin) va `audit_v69_after.json` (keyin). n=10 klip — kichik tanlama.

Filtrlar "ko'r-ko'rona" qo'shilmadi: faqat o'lchov bilan tasdiqlangan sabablar tuzatildi.

## 1. Limiter cho'qqini kesmaydi (qattiq clipping)
1. **Sabab:** ffmpeg `alimiter` standart `level=1` bo'lganda `limit=0.95` ni e'tiborsiz qoldirib, chiqishni normallashtiradi.
2. **Dalil:** `volume=1.25` dan keyin 0.95 dan oshadigan kirishlarda chiqish cho'qqisi 1.0 (namunalarning 0.08–0.25 %i >0.95); `level=0` bilan cho'qqi aynan 0.95. Flutter nisbati o'zgarmadi (~1.0) — ya'ni limiter titrashning sababi emas, lekin AAC'da "xirillash/chiyillash" beradigan to'liq-shkala kesilishni keltirib chiqargan.
3. **Tuzatish:** barcha `alimiter=limit=0.95` → `alimiter=limit=0.95:level=0` (`cloud_dub.py`, `pipeline.py` — barcha alimiter chaqiruvlari).
4. **Test:** `tests/test_v69_audio.py::test_all_limiters_use_level0`, `::test_limiter_peak_respects_limit`.
5. **Natija:** PASS (haqiqiy ffmpeg, sintetik sinus + real audio audit).
6. **Tekshirilmagan:** haqiqiy TTS chiqishida hodisa chastotasi; boshqa ffmpeg versiyalarida `level` xatti-harakati.

## 2. Nutqning oxiri kesilishi ("uzilish")
1. **Sabab:** klip slotdan uzun bo'lsa tezlatish 1.55× da to'xtab, qolgan nutq `-t` bilan kesilardi.
2. **Dalil (real nutq):** kerakli tezlik 1.8× → 1.5 % kesilgan, 2.2× → 17.2 %, 3.0× → 36 %.
3. **Tuzatish:** kesish o'rniga slotdan oshishga ruxsat (`FIT_OVERRUN_HARD=1.2 s`, keyingi klip `build_track` da siljiydi); faqat undan ham uzun bo'lsa kesiladi, 120 ms yumshoq so'ndirish bilan; `FIT_LOG`/`fit_report()` diagnostika.
4. **Test:** `test_no_truncation_when_overrun_fits`, `test_truncation_only_beyond_hard_overrun`; `tests.test_v7_fitclip` (4).
5. **Natija:** kerakli tezlik 3.0× gacha kesilish 0 %, slotdan oshish ≤1.17 s. PASS.
6. **Tekshirilmagan:** oshish keyingi dialogga qanchalik to'g'ri keladi (real kinoda bir-birini bosish eshitilishi); `build_track` siljishi: k=1.5 da 82 segmentdan 1 tasi >0.3 s (maks 0.39 s), k≤1.3 da 0.

## 3. Klipdan klipga balandlik farqi
1. **Sabab:** har TTS klipi turli ovoz balandligida keladi (turli ovoz/provayder/qator).
2. **Dalil:** faol nutq RMS tarqalishi 4.05 dB (10 klip, ±6 dB ofset simulyatsiyasi bilan).
3. **Tuzatish:** `_normalize_clip` — faol nutq RMS → −21 dBFS (±6 dB, cho'qqi ≤0.89), sozlama `clip_norm` (standart 1, `/set clip_norm 0` o'chiradi).
4. **Test:** `test_normalize_raises_quiet_and_lowers_loud`, `test_normalize_spread_shrinks`, `test_clip_norm_off`, `test_normalize_survives_garbage`.
5. **Natija:** tarqalish 4.05 → 1.48 dB, cho'qqi ≤0.828. PASS.
6. **Tekshirilmagan:** −21 dBFS maqsadi tinglash orqali tasdiqlanmagan (taxminiy).

## 4. Rad etilgan (o'lchov bilan sabab EMAS) gipotezalar
| Gipoteza | Dalil | Xulosa |
|---|---|---|
| `silenceremove −45 dB` nutq boshini yeydi | yumshoq 150 ms boshlanishda ≤17.5 ms yo'qotish | sabab emas |
| 1.0–1.5× tezlatish titratadi (atempo/rubberband) | median flutter nisbati ≈1.0, jitter ≈1.0 (yakka klipda 1.5–1.8×/3–4× chiqishlar bor, n=10 — xulosasiz) | **isbotlanmadi**; rubberband afzalligi ham o'lchanmadi (kod izohi tuzatildi) |
| Klip chegarasida click | click delta 0 | sabab emas |
| F0 siljishi | 0 % | sabab emas |
| `build_track` siljishi videodan uzoqlashtiradi | yuqoridagi drift jadvali | ahamiyatsiz |
| Resampling (24k→48k) | aresample bitta joyda, kaskad yo'q (kod auditi) | sabab emas deb baholandi |
| A/V sinxron | `tests/test_v6_sync.py` (kechikkan audio / uzun audio; haqiqiy ffmpeg) PASS | mavjud mexanizm ishlaydi |

## 5. Hali tekshirilmagan — titrashning eng ehtimoliy nomzodi
**Provayder chiqishi va Edge'ning per-speaker pitch (±18 Hz) / per-qator rate siljishi** offlayn tekshirib bo'lmadi: *NOT VERIFIED*. Tavsiya: bir xil matnni (a) pitch/rate siljishisiz, (b) joriy sozlamada sintez qilib A/B tinglash; `/tts` diagnostikasi orqali. Haqiqiy audio sifati bu hisobotda **tasdiqlangan emas**.

---
# v6.10 qo'shimchasi — kirish audiosi sifat darvozasi va TTS tekshiruvi
(v6.9 bo'limlari yuqorida o'zgarishsiz qoladi; v6.10 da TTS ovoz/limiter kodi o'zgarmadi.)

## 7. Past sifatli kirish audiosi jins/spiker qarorini buzardi
1. **Sabab:** shovqin, kliplash, qisqa nutq, overlap bo'lgan segmentlardan ham F0/formant olinib qaror chiqarilardi.
2. **Dalil:** kod auditi (`voice_gender.analyze_speaker` faqat rms≥90 va kadr soni tekshirardi); real videolarda segmentlarning katta qismi sifatsiz (quyida).
3. **Tuzatish:** `audioqual.assess` (SNR ≥ 12 dB — nutq p90 va shovqin p10 energiyasi farqi, kliplash ≤ 1 %, faol nutq ≥ 1 s va ≥ 25 % kadr), `voicefeat` jarangli kadr ≥ 30 va overlap ≤ 0.20; sifatsiz segment → rad, yetarli sifatli nutq < 3 s → UNCERTAIN.
4. **Test:** `test_v610_gender::AudioQualityTests`, `::test_noisy_audio_is_uncertain`, `::test_insufficient_speech_is_uncertain`, `::test_overlap_or_bad_segments_rejected`.
5. **Natija:** PASS. Sintetik shovqinli suite'lar (−8 dB shovqin; erkak/ayol/bola, har biri 20): 60/60 UNCERTAIN, 0 xato qaror. Real yorliqsiz 6 video: segmentlarning 33–81 % i rad etildi (sabablar: overlap shubhasi, qisqa nutq, past nutq ulushi, past SNR); 5/6 videoda yakuniy jins UNCERTAIN, 1/6 "male" (qoida rejimi, kalibrlanmagan, yorliq yo'q → **NOT VERIFIED**).
6. **Tekshirilmagan:** chegaralar (12 dB SNR, 1 % kliplash, 0.20 overlap, 3 s) taxminiy, real yorliqli audioda kalibrlanmagan; SNR bahosi oddiy energiya taxmini, fon musiqa bilan aralashgan nutqda noto'g'ri bo'lishi mumkin (shu sababli ko'p segment rad etilishi mumkin — "yolg'on rad").

## 8. TTS chiqishini tekshirish
Bo'lim `VOICE_CONSISTENCY_REPORT.md` §4. Provayder chiqishining o'zi (titrash/uzilish sababi) v6.9 dagi kabi **NOT VERIFIED** (kalit/tarmoq yo'q); v6.9 nomzodi (Edge pitch ±18 Hz va qator tezligi siljishi) endi `zero_guess` rejimida UNCERTAIN/neytral spikerlar uchun **siljishsiz** qo'llanadi (siljish faqat verdict male/female bo'lganda).

## 9. Fayl hajmi (20 MB)
Botning o'z 20 MB oldindan tekshiruvlari olib tashlandi (`main.py`, `admin.py`: inbox, intake, restore, sponsor). Yuklab olish urinib ko'riladi; Telegram bulutli Bot API serveri >20 MB faylni botga bermasa (bu **Telegram serveri cheklovi**, kodimiz emas) aniq xabar chiqadi. Kattasi uchun: Mini App → «Qism yuklash» (hajm cheklovisiz, bo'laklab) yoki o'z Bot API serveri (`BOT_API_URL`, telegram-bot-api — Boost Software License 1.0). `importer.py` dagi havola orqali yuklash chegarasi (400 MB) va zaxira nusxani siqish (library.py) o'zgarmadi. Real >20 MB fayl bilan Telegramda sinov **o'tkazilmagan** (tarmoq yo'q); kod yo'li testlar bilan (`test_v610_extra::NoBotSizeLimit`) tekshirilgan.
