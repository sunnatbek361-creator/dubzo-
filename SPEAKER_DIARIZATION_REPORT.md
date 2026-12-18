# SPEAKER_DIARIZATION_REPORT (v6.9)

**Muhim cheklovlar.** torch/neyron model yo'q (tarmoq yopiq) → neyron diarizatsiya/embedding **NOT DONE**. Mavjud belgilar: YIN-F0, LPC formant masofasi, MFCC mean+std (`speaker_embed`, neyron emas). **Haqiqiy yorliqlangan audio yo'q** → real aniqlik **NOT VERIFIED**. Quyidagi raqamlar **SINTETIK** (`synthvoice.py`, manba-filtr generatori: erkak/ayol/bola, 15 spiker/sinf × 3 gap, 2 s, 2 seed) — bu mantiq tekshiruvi, kinodagi aniqlik emas. Generatordagi formant yo'nalishi xatosi tuzatildi (`fv/scale` → `fv*scale`); chegaralar sintetik natijaga moslab sozlanmadi.

## 1. Jins: bola ovozi erkak/ayol deb belgilanardi (F0 yolg'iz)
1. **Sabab:** `voice_gender` standart chegara 162 Hz: F0 ≥162 → "female", bola (~270–345 Hz) ham.
2. **Dalil (SINTETIK):** eski F0-chegara usuli: bola 15/15 → female; adult+bola jami to'g'rilik 63.4 %.
3. **Tuzatish:** `voicecls.py` — MALE/FEMALE/UNCERTAIN; F0 + formant (tembr) + prosodiya; bola tembri/F0≥255 Hz/F0 150–185 Hz zona/dalil kam → UNCERTAIN; F0 yolg'iz qaror chiqarmaydi (`allow_f0_only` faqat aniq zonada, ishonch ≤0.6); F0 noaniq zonada tembr ham yolg'iz hal qilmaydi. `tts/classify.build_speaker_infos` ga ulandi: faqat aniq ziddiyatda (bola/juda baland F0/F0–tembr ziddiyati, ishonch <0.6) ovoz "neytral"ga o'tadi; hukm `SpeakerInfo.verdict/reasons` da saqlanadi.
4. **Test:** `tests/test_v69_voice.py::VoiceClsTests` (9 ta: aniq erkak/ayol, F0-yolg'iz, bola, noaniq zona, ziddiyat, kam dalil, prosodiya, adapter).
5. **Natija (SINTETIK, seed 7 / 21):** bola → erkak/ayol: 2/15 va 0/15 (eski: 15/15). Lekin qamrov past: 22 % / 20 % (aniq qaror), aniqlik qaror berilganlarda 80 % / 100 % (n=10 va 9 — juda kichik). F0-yolg'iz taxminiy chiziq (`allow_f0_only`): qamrov 29–33 %, aniqlik 100 %, bola 0/15.
6. **Tekshirilmagan / halol izoh:** (a) sintetik LPC formant masofasi sinflarni yaxshi ajratmadi (erkak 443–542, ayol 475–522 Hz), shu sabab ayol F0 + "erkak" tembr ziddiyati ko'p UNCERTAIN beradi — real audioda tembr chegaralari (530/555/650 Hz) ham yorliqli to'plamda tekshirilmagan; (b) YIN sintetik past ovozlarning ~70 % da F0 topa olmadi (sintetik artefakt bo'lishi mumkin; real videolarda F0 hosildorligi 50–100 %, `PERFORMANCE_REPORT_V6_9.md`); (c) UNCERTAIN → neytral ovoz, admin `/charlock` bilan tuzatadi; (d) real aniqlik uchun `scripts/eval_gender.py --labels labels.csv` (wav,start,end,speaker,gender) — foydalanuvchi yorliqlari kerak.

## 2. Bir xil jinsdagi spikerlarni ajratish
1. **Sabab:** F0 + zaif MFCC izi bir xil jinsdagi spikerlarni kam ajratadi (MFCC kalibrovkasida qo'shni oynalar p90=1.44 ≈ veto chegarasi 1.5).
2. **Dalil (SINTETIK, 12–15 spiker/jins):** `diarize.cluster` — erkak: toza (purity) 0.57–0.63, ayol 0.39–0.43, aralash klasterlar 1–5, qamrov 16–58 %. F0 chegarasi 1.0–3.0 yarim ton oralig'ida (`reports_data/diar_sweep.json`) hech biri yaxshi ajratmaydi.
3. **Tuzatish:** `diarize.py` — F0 yolg'iz birlashtirmaydi (kamida bitta mustaqil belgi: formant yoki MFCC mos bo'lishi shart); belgilardan biri veto qilsa birlashtirilmaydi; ikki nomzod ~teng bo'lsa UNCERTAIN; dalil kam segment UNCERTAIN; qat'iy F0 chegarasi 1.5 yarim ton (ortiqcha bo'lish noto'g'ri birlashtirishdan xavfsizroq deb tanlandi — prinsip, sintetik natijaga moslash emas).
4. **Test:** `DiarizeTests` (7 ta).
5. **Natija:** mantiq testlari PASS; sintetikda ajratish **yetarli EMAS** (aralash klasterlar saqlanadi).
6. **Xulosa:** neyron embedding (masalan ECAPA/x-vector — litsenziyasi va og'irlik fayllari tekshirilib) bo'lmaguncha bir xil jinsdagi personajlarni ishonchli ajratib bo'lmaydi. Hozirgi tizim bunda matn/LLM spiker yorliqlari (`spk`) + admin ko'rigiga tayanadi; diarizatsiya natijasi **taklif**, qaror emas.

## 3. Personajni epizodlar bo'ylab qayta tanish va noto'g'ri birlashtirmaslik
1. **Sabab / audit:** `characters.resolve` (v6.7) doimiy `character_id`, F0 ±12 %, formant ±5 %, MFCC veto, ikki nomzod ≤0.35 farq → yangi personaj + `speaker_uncertain`. Kamchilik: `episode` `cloud_dub`→`tts_bridge`ga uzatilmay, har doim 0 yozilardi.
2. **Dalil:** kod auditi (`character_appearances.episode=0`).
3. **Tuzatish:** `main.py → pipeline.dub(episode=job.ep) → cloud_dub.dub(episode) → tts_bridge.synthesize(episode)`.
4. **Test:** `tests/test_v69_identity.py` (6): ep1→ep2 bir xil id, bir yorliq-bir personaj, yaqin ovozlar jim birlashtirilmaydi, jins/F0 farqi mos kelmaydi, admin-qulf profilni siljitmaydi (`qulflangan`), ovoz tarixi faqat o'zgarishni yozadi.
5. **Natija:** PASS (qo'lda berilgan profil qiymatlari bilan).
6. **Tekshirilmagan:** haqiqiy ko'p-epizodli kinoda qayta tanish aniqligi; ovoz kanali: `tts_voice_map` (haqiqat manbai) o'zgarmadi, v6.7 testlari PASS.

## 4. Faol gapiruvchi (active speaker) — `activespeaker.py`
1. **Sabab:** hozir yuz/lab bo'yicha hech narsa yo'q.
2. **Dalil:** cv2/mediapipe o'rnatilmagan, tarmoq yopiq → yuz/lab detektori **NOT DONE**.
3. **Tuzatish:** backend-mustaqil fuzion mantiq: audio nutq segmentlari + (ulanadigan) yuz treklari (og'iz faolligi, ko'rinish) → `ON_SCREEN(face)` / `OFF_SCREEN` / `NARRATION` / `UNCERTAIN`. Faqat yuz ko'rinishi gapiruvchini belgilamaydi (lab signali yo'q → UNCERTAIN); bir nechta yuzda ball farqi <0.15 → UNCERTAIN; off-screen faqat "yuz yo'q" degani, gapiruvchini tasdiqlamaydi; narratsiya chaqiruvchi belgisi bilan; `estimate_av_offset` audio-og'iz kechikishini kross-korrelyatsiya bilan baholaydi; `link_speakers` ≥3 izchil ovoz bo'lmasa UNCERTAIN.
4. **Test:** `ActiveSpeakerTests` (8): bir yuz, lab harakatsiz, lab signali yo'q, ikki yuz, o'xshash faollik, off-screen/narratsiya, A/V offset 0.3 s, link.
5. **Natija:** mantiq PASS (qo'lda berilgan treklar). **Pipeline'ga ulanmagan** (backend yo'q).
6. **Tekshirilmagan:** haqiqiy yuz/lab ajratish, ko'p yuzli kadrlar, tushuntirish: bu modul real videoda sinalmagan. Video-audio vaqt moslashtirish (`probe_media`, `test_v6_sync`) alohida mavjud va PASS.

## 5. Admin tuzatish / voice lock
Mavjud (v6.7): `/charlock`, `/charsplit`, `/charhist`, personaj qulfi profilni saqlaydi (`test_v69_identity::test_locked_character_profile_does_not_drift`). v6.9 qo'shgani: UNCERTAIN holat `verdict/reasons`.
