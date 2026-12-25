# SPEAKER_DIARIZATION_REPORT (v6.10)

## 0. Holat
- **Neyron embedding YO'Q** (torch/speechbrain yo'q, tarmoq yopiq). Faol backend: `mfcc_stat` (numpy, MFCC mean+std — neyron EMAS). `embedder.backend_info()` har doim backend va sababini qaytaradi; hisobotlar va loglar "fallback" deb belgilaydi, jim almashtirish yo'q. Neyron yo'l (`speechbrain_ecapa`, `SPEAKER_MODEL_DIR`) **yozilgan, lekin NOT TESTED** (torch yo'q).
- **Real yorliqli diarizatsiya natijasi yo'q** — barcha raqamlar quyida SINTETIK (`synthvoice.similar_pairs`) yoki yorliqsiz real videolar (faqat qamrov/UNCERTAIN, aniqlik NOT VERIFIED).
- Bir xil jinsdagi o'xshash ovozlarni ishonchli ajratish **bu backend bilan ISBOTLANMAGAN**: sintetikda ham aralash/bo'lingan klasterlar bor.

## 1. Mantiq (`diarize.py`, `embedder.py`, `characters.py`)
- Segment darvozasi: < 1.0 s (qisqa gap), sifat (SNR/kliplash/nutq ulushi), overlap shubhasi, jarangli kadr kam → `UNCERTAIN`, klaster yaratmaydi va qo'shilmaydi.
- Birlashtirish: F0 yolg'iz yetmaydi — formant yoki MFCC izi ham mos bo'lishi shart; birortasi veto qilsa yo'q; ikki nomzod deyarli teng bo'lsa `UNCERTAIN`. F0 chegarasi 1.5 yarim ton (qat'iy: ortiqcha bo'lish noto'g'ri birlashtirishdan xavfsizroq).
- Klaster holati: `confirmed` (≥ 4 s nutq va ≥ 2 segment) yoki `tentative`; backend neyron bo'lmasa natija `separation_reliable=false`.
- Personaj (epizodlararo): `characters.resolve` — neyron backend yo'q bo'lganda **tor** chegarada (F0 ±5 %, formant ±2.5 %) gina avtomatik birlashtiriladi; o'xshash-lekin-tor-emas → yangi **vaqtinchalik** personaj + "ehtimol c<ID> bilan bir xil" izohi + `speaker_uncertain` (admin `/charmerge`). `char_match_policy=loose` — eski keng (±12 %) chegara, admin xavfi. Dalil kam (<3 s) → ham vaqtinchalik.

## 2. Muammo: o'xshash ovoz yolg'on birlashtirilardi
1. **Sabab:** bitta nomzod ±12 % F0 / ±5 % formantga tushsa, "ambiguity" tekshiruvi (2 nomzod kerak) ishlamasdi.
2. **Dalil:** SINTETIK epizodlararo o'lchov (`eval_consistency_v610.py`) tor qoidagacha: `wrong_merges = 1` (M1 va M2 bir id).
3. **Tuzatish:** tor birlashtirish (yuqorida).
4. **Test:** `test_v610_extra::StrictMatching` (3), `test_v69_identity` (6), `test_v610_pipeline::test_weak_profile_is_provisional_not_confirmed`.
5. **Natija:** PASS; sintetikda `wrong_merges = 0` (6 qism, 6 personaj).
6. **Narxi/tekshirilmagan:** ortiqcha bo'linish — 6 haqiqiy personajdan faqat 1 tasi 6 qism davomida bitta id saqladi (jami 16 id yaratildi, 17/29 ko'rinish vaqtinchalik). Real kinoda ko'rsatkich noma'lum.

## 3. SINTETIK diarizatsiya natijalari (REAL EMAS) — `reports_data/diarize_eval_v610.json`
Har tajriba 12 juft (2 spiker × 2 gap = 4 segment), backend `mfcc_stat`.

| Suite | toza ajratildi | ikkisi bitta klasterda | aralash klaster | bitta spiker bo'lindi | UNCERTAIN segment |
|---|---|---|---|---|---|
| Erkak, o'xshash (1.5 st, 3 %) | 6/12 | 1 | 3 | 4 | 1/48 |
| Erkak, kamroq o'xshash (4 st, 10 %) | 6/12 | 0 | 0 | 6 | 0/48 |
| Ayol, o'xshash | 1/12 | 0 | 2 | 6 | 11/48 |
| Ayol, kamroq o'xshash | 1/12 | 0 | 0 | 4 | 16/48 |

Xulosa: erkak juftlarining yarmi toza ajraladi, qolganlari bo'linadi (noto'g'ri birlashtirish emas), ayollarda ko'p segment UNCERTAIN (sintetik ayol ovozlarida F0 topish/formant ishonchsiz). O'xshash erkaklarda 3/12 aralash klaster — **hali ham noto'g'ri birlashtirish bor**.
- **Overlap** (20 sintetik ikki ovozli segment): 6 tasi aniqlandi (30 %); 20 yagona-ovozli segmentdan 0 tasi yolg'on overlap deb belgilandi. Overlap aniqlash zaif — o'tkazib yuborilgan overlap UNCERTAIN bo'lmaydi.
- **Qisqa gap:** 0.6/0.9/1.2 s → 0/10 qabul (rad), 2.0 s → 8/10 qabul.

## 4. Yorliqsiz REAL videolar (6 ta, 35–133 s) — faqat qamrov, aniqlik NOT VERIFIED
`scripts/real_videos_v610.py` (STT o'rniga energiya-VAD): 8–16 segment/video, **segmentlarning 33–81 % i sifat darvozasida rad etildi** (asosan overlap shubhasi, qisqa nutq, past SNR), klasterlar 2–6 (`separation_reliable=false`, hammasi asosan `tentative`). Klaster sonining haqiqiy spiker soniga mosligi noma'lum.

## 5. Bajarilmagan
Neyron diarizatsiya (NOT TESTED/NOT DONE), real ko'p-spikerli yorliqli baholash (DER/purity NOT MEASURED), faol gapiruvchi (lab/yuz) backend — v6.9 dagi `activespeaker.py` mantiqi o'zgarmagan, pipeline'ga ulanmagan (cv2/mediapipe yo'q).
