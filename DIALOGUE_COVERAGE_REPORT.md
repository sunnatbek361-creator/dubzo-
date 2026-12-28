# DIALOGUE_COVERAGE_REPORT — v6.12 / v6.13

**Muammo:** videoda bitta personaj o'zbekcha gapiradi, qolganlarining dialogi inglizcha qoladi.
**Usul:** v6.11 kodini audit qilish → sababni modul bo'yicha topish → har segment uchun hisob daftari (`dialogue.Ledger`) → yakuniy QA.
**Muhim:** quyidagi testlarning HAMMASI SINTETIK (haqiqiy ffmpeg + haqiqiy `cloud_dub.dub` oqimi, lekin STT/tarjima/TTS provayderlari SOXTA, nutq — sof tonlar). Bu real video yoki real API natijasi EMAS.

## 1. Sabablar (audit) — qaysi modul nima uchun xato qilgan

| # | Modul | Nuqson | Oqibat | Tuzatish (v6.12/6.13) |
|---|---|---|---|---|
| 1 | `cloud_dub.translate` / `translate_with_speakers` / `_groq_translate` | zaxira yo'llarda `r or t` / `out.append(t)`: tarjima bo'sh/xato bo'lsa ASL (inglizcha) matn jimgina qaytadi | inglizcha matn o'zbekcha TTS ga ketadi yoki tarjima "muvaffaqiyatli" hisoblanadi | `dialogue.is_translated` (bo'sh / asl bilan bir xil / maqsad tili ingliz-rus / noto'g'ri yozuv = YAROQSIZ); `fix_translations` faqat yaroqsiz segmentlarni qayta tarjima qiladi; stagecache `tr` faqat to'liq yaroqli natijani qabul qiladi |
| 2 | `cloud_dub.dub` (TTS zaxirasi) | ElevenLabs/Edge zaxirasi faqat `mp3s is None` bo'lganda; bitta spikerning TTS xatosi (`None` yozuv) qayta urinilmaydi | `fit_clip` 0.12 s jimlik yozadi — dialog "ovozsiz" qoladi, hech kim sanamaydi | `dubflow.recover_tts`: har qator uchun retry → zaxira (tasdiqlangan jins bo'yicha), yaroqlilik tekshiruvi (`mixer.validate_clip`) |
| 3 | `pipeline.build_vocal_remove_filter` ("keep") | asl nutq (inglizcha) 0.6 balandlikda saqlanadi | tarjima qilingan personajlar ostidan ham inglizcha eshitiladi | `mixer.make_gated_bg`: asl nutq polosasi FAQAT dublyaj qilingan segment oynalarida −30 dB; musiqa/effekt oynadan tashqarida saqlanadi |
| 4 | `cloud_dub.build_track` | uzun/ustma-ust klip keyingisini kechiktiradi (kumulyativ siljish) | keyingi gaplar surilib ketadi | `mixer.build_track_v2`: har klip o'z vaqt kodiga, boshqa spiker bilan ustma-ust — aralashtiriladi; bir spiker kechikishi cheklangan |
| 5 | `cloud_dub.transcribe` / `_groq_transcribe` / `provmgr` STT | til butun fayl uchun avtomatik, qayta urinish yo'q, o'tkazib yuborilgan nutq sohalari tekshirilmaydi | qisqa/jim sohadagi gaplar tushib qoladi | `dialogue.robust_transcribe`: bo'sh/xato natijada retry, VAD bo'yicha qoplanmagan oraliqlarni qayta transkripsiya, original transkript saqlanadi (`dubflow.save_transcript`) |
| 6 | `main.py` qc | faqat konteyner darajasida | dialog qamrovi tekshirilmagan | `dialogue.final_qa` (qa_gate=strict) + `mixer.verify_output` |

## 2. Yakuniy QA hisoblagichlari (har job uchun `coverage.json`, `/dubqa`)
aniqlangan nutq segmentlari · dialog / dialog emas · tarjima qilingan · tarjima muvaffaqiyatsiz · TTS yaratilgan · TTS muvaffaqiyatsiz · siyosat bo'yicha o'tkazilgan · admin kutayotgan · noaniq til · dublyajsiz dialoglar · **asl tilda qolgan dialoglar** · hisobga olinmagan. Video "tayyor" faqat hammasi hisobga olinganda (`qa_gate=strict`, standart). `warn` — TTS xatosi/siyosat bo'yicha dublyajsizlar bilan tayyor, lekin hisobga olinmagan/admin kutayotgan/til noaniq segmentlarni baribir o'tkazmaydi.

## 3. Regressiya testlari (tests/test_v612_dialogue.py, 19 ta — hammasi o'tdi, SINTETIK)

| Talab | Test | Natija |
|---|---|---|
| 1) 2 personaj ingliz tilida | `S1_TwoCharacters` (3 test: hammasi dublyaj, asl nutq oynada ≥18 dB bostirilgan va musiqa saqlangan, dublyaj boshlanishi segment boshiga mos) | PASS (SINTETIK) |
| 2) 5 personaj navbat bilan | `S2_FiveCharacters` | PASS (SINTETIK) |
| 3) bittasi ko'p, qolganlari qisqa | `S3_DominantSpeaker` (qisqa gaplar tushmaydi) | PASS (SINTETIK) |
| 4) bir-birini bo'ladi | `S4_Interruptions` (ustma-ust, kumulyativ siljish yo'q) | PASS (SINTETIK) |
| 5) bir spikerda TTS xatosi | `S5_TTSFailure` (retry tiklaydi; Edge zaxirasi; hammasi o'lik → TAYYOR EMAS; `warn`da muvaffaqiyatli spiker yo'qolmaydi) | PASS (SINTETIK) |
| 6) tarjima API vaqtincha o'chiq | `S6_TranslationDown` (faqat-birinchi-personaj xatosi tuzaladi; 429 → eksponensial kutish bilan qayta urinish, 5 personaj saqlanadi; qayta urinishlardan keyin segment bo'yicha tuzatish; butunlay o'chiq → TAYYOR EMAS, asl tilda qolgan = 6, inglizcha matn TTS ga yuborilmaydi) | PASS (SINTETIK) |
| 7) ingliz + boshqa tillar | `S7_MixedLanguages` (en/ru/ko/zh, tillar segment bo'yicha) | PASS (SINTETIK) |
| STT mustahkamligi | `S8_SttRobustness` (birinchi chaqiruv xatosi, tushib qolgan segmentni VAD oralig'i bilan tiklash, asl transkript saqlanishi) | PASS (SINTETIK) |

Har senariy `assert_all_dubbed` bilan BARCHA personajlar dialogi dublyaj qilinganini (faqat bittasi emas), `undubbed_dialogs == 0`, `original_language_remaining == 0`, `tts_created == dialog_segments` ni tekshiradi.

## 4. Test paytida topilgan va tuzatilgan xatolar (halollik uchun)
- `mixer.make_gated_bg`: nutq darvozasi maskasi mono 16 kHz fayl edi → ffmpeg uni stereo ga "upmix" qilib −3 dB ga tushirgan, shu sabab musiqa oynadan TASHQARIDA ham ~3 dB pasaygan. Maska endi 2 kanalli. (Test buni ushladi.)
- STT adapterlariga `language` uzatish eski test imzosini (`groq_fail(mp3, key)`) buzgan → `language` faqat berilganda uzatiladi.
- Test izolyatsiyasi: `qa_gate=warn` kabi sozlamalar keyingi testga o'tib ketgan (harness endi har ishda standartga qaytaradi).

## 5. Bajarilmagan / real sinovdan o'tmagan
- **Real STT (Whisper) va real tarjima (LLM) bilan to'liq dublyaj** — sandboxda tarmoq/kalit yo'q: NOT VERIFIED.
- **Real TTS provayderlari** (VoiceLab/Gapi/ElevenLabs/Edge) bilan sinov — NOT VERIFIED.
- Real videolarda faqat miks bosqichi o'lchandi (REAL_VIDEO_BENCHMARK.md), nutq aniqligi o'lchanmagan.
- Bir xil jinsdagi o'xshash ovozlarni ajratish neyron embeddingsiz ishonchsiz (mfcc_stat) — noaniq holat UNCERTAIN bo'ladi.
