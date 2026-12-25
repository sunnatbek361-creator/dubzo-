# v6.11 qo'shimcha (jins tasnifi)
**Tasnif mantig'i (`gendercls`) v6.11 da O'ZGARMAGAN** — quyidagi v6.10 jadvallari (SINTETIK, REAL EMAS) amalda. Real yorliqli audioda aniqlik hamon **O'LCHANMAGAN**; model kalibrlanmagan bo'lsa UNCERTAIN/`confidence=None` qoidasi saqlanadi, 100 % da'vo yo'q.
**Yangi:**
1. Verdikt har video uchun alohida hisoblanadi va diskka keshlanadi (`videoprofile.verdicts_for`, kalit: audio xeshi + spiker oraliqlari + model barmoq izi); kesh natijasi keshsizga bir xil (test `test_verdict_cache_roundtrip`).
2. Verdikt **manba ovozi holati** (`characters.gender_status`: male | female | conflict | uncertain, videolar bo'yicha) sifatida saqlanadi va **dublyaj ovozi jinsini o'zgartirmaydi**: erkak personaj boshqa videoda ayol registrida gapirsa, tasdiqlangan erkak dub ovozi qoladi, hisobotga "manba ovozi o'zgargan" ogohlantirishi yoziladi, Edge pitch siljishi 0 ga tushadi (`tts_bridge._v611_voice_policy`). Testlar: `test_v611_dubvoice.py`, `test_v611_crossid.py::test_unusual_register_does_not_block_match` (SINTETIK profil).
3. Sifat/overlap: shovqinli (SNR poor) videoda personaj MATCH/NEW qilinmaydi; overlapli sintetik sahnada hech bir spiker noto'g'ri ishonchli jins olmadi (`test_overlap_never_gives_wrong_confident_gender`, SINTETIK).
4. Noodatiy registr (erkak F0 150–175 / ayol 165–185) sintetik sahnalarda: bu stsenariyda verdikt taqsimoti alohida o'lchanmadi; personaj identifikatsiyasi 25/30 to'g'ri MATCH (jins ziddiyati rad sababi emas). Real ma'lumotda sinalmagan.

---

# GENDER_CLASSIFICATION_REPORT (v6.10) — ZERO-GUESS

## 0. Eng muhim ogohlantirish
**Haqiqiy yorliqlangan audioda erkak/ayol aniqligi O'LCHANMAGAN (NOT VERIFIED).** Sandboxda yorliqli real audio yo'q (6 ta foydalanuvchi videosi yorliqsiz), tarmoq yopiq. Quyidagi jadvallar **SINTETIK** (`synthvoice.py`, manba-filtr generatori) va faqat mantiq/mexanika tekshiruvidir; ularni real natija deb o'qimang. Qabul mezoni "real yorliqli natijalar" **BAJARILMAGAN**. Real o'lchov uchun asboblar tayyor (4-bo'lim).

## 1. Arxitektura (kod: `gendercls.py`, `voicefeat.py`, `audioqual.py`)
Natija faqat `male | female | uncertain`. Tartib:
1. **Audio sifat darvozasi** (`audioqual.py`): taxminiy SNR < 12 dB, kliplash > 1 %, nutq < 1 s / < 25 % kadr, jim → segment rad.
2. **Belgilar** (`voicefeat.py`): F0 statistikasi va vaqt bo'yicha o'zgarishi (yarim ton std, IQR), formant dispersiyasi, spektral (centroid, rolloff85, tilt), ovoz sifati (HNR, jitter/shimmer), prosodiya, overlap shubhasi. Jarangli kadr < 30 yoki overlap > 0.20 → segment rad.
3. **Yetarli sifatli nutq:** jami < 3 s → UNCERTAIN.
4. **Model:**
   - *Kalibrlangan model bor* (`gender_model.json`, `scripts/calibrate_gender.py` bilan REAL yorliqli audioda): Gauss naive-Bayes + temperature (val NLL) + chegara (val'da precision ≥ 0.98). `confidence` = model ehtimoli, hech qachon 1.0 emas (≤0.99). Bola sinfi, chegaradan past ehtimol yoki taqsimotdan tashqari (|z|>4) → UNCERTAIN.
   - *Model kalibrlanmagan* (`calibrated:false`): yorliq beriladi, lekin **confidence = None** (son ko'rsatilmaydi), rejim `nb_uncalibrated`.
   - *Model yo'q* (hozirgi standart): qat'iy qoidalar (F0 aniq zonada **va** formant tembri mos **va** F0 barqaror) → yorliq, `confidence=None`, rejim `rules_uncalibrated`; boshqa hamma holat UNCERTAIN.
   - Istisno/xato → UNCERTAIN (jim taxmin yo'q).
Ovoz tanlash alohida modulda (`voicepick.py`). Admin hisobotida ishonch soni to'qilmaydi ("jins noaniq" / "kalibrlanmagan" / "0.93 (kalibrlangan)").

## 2. Muammo: eski yo'l taxmin qilardi
1. **Sabab:** F0 chegarasi (162 Hz) + LLM/matn jinsi to'g'ridan-to'g'ri ovozga o'tardi; bola "ayol" bo'lardi (v6.9 sintetikda 15/15).
2. **Dalil:** kod auditi (`cloud_dub`, `tts/classify`), v6.9 sintetik o'lchovi.
3. **Tuzatish:** `gender_policy=zero_guess` (standart): jins faqat `gendercls` verdicti yoki admin; pitch/tezlik siljishlari ham faqat verdict jinsiga bog'liq. `gender_policy=legacy` — admin ixtiyoriy xavfi.
4. **Test:** `tests/test_v610_gender.py` (13), `test_v610_pipeline.py`, `test_v610_extra.py` (kalibrlanmagan confidence=None va boshqalar).
5. **Natija:** PASS. Majburiy UNCERTAIN holatlari testlangan: shovqin, qisqa nutq, overlap, bola, F0-yolg'iz, formantsiz, axlat kirish.
6. **Tekshirilmagan:** real audioda ham xuddi shunday xatti-harakat; chegaralar (`audioqual`, qoida F0 zonalari) real ma'lumotda kalibrlanmagan.

## 3. SINTETIK natijalar (REAL EMAS) — `reports_data/gender_eval_v610.json`
Har suite 20 sintetik spiker (2×4 s gap), `n=20`. Qoida rejimi (`rules`) va sintetik-o'qitilgan NB (`nb`, 111 sintetik spikerda, T=1.6; o'qitish va baholash seed'lari boshqa, lekin bir xil generator — optimistik). cov = coverage, abst = abstention.

| Suite (haqiqiy yorliq) | rejim | cov | abst | xato qarorlar | izoh |
|---|---|---|---|---|---|
| Erkak | rules / nb | 0.90 / 0.95 | 0.10 / 0.05 | 0 / 0 | |
| Ayol | rules / nb | **0.00** / 0.50 | 1.00 / 0.50 | 0 / 1 | qoida rejimi ayolni hech qachon tasdiqlamaydi |
| Bola | rules / nb | 0 / 0 | 1.00 / 1.00 | 0 / 0 | 20/20 UNCERTAIN |
| Past registr erkak | rules / nb | 0.95 / 1.00 | | 0 / 0 | |
| Baland registr erkak | rules / nb | 0.00 / 0.25 | | 0 / 0 | |
| Past registr ayol | rules / nb | 0.00 / 0.30 | | 0 / **2** | NB ayolni erkak deb xato qildi |
| Baland registr ayol | rules / nb | 0.00 / 0.00 | | 0 / 0 | |
| Shovqinli (erkak/ayol/bola) | rules / nb | 0 / 0 | 1.00 | 0 / 0 | sifat darvozasi hammasini rad etdi |

**Jamlangan (shovqinsiz 7 suite, n=140)** — confusion (qator = haqiqiy, ustun = bashorat):

| rules | male | female | uncertain |
|---|---|---|---|
| male (60) | 37 | 0 | 23 |
| female (60) | 0 | 0 | 60 |
| child (20) | 0 | 0 | 20 |

Male: P=1.00 R=0.62 F1=0.76 · Female: P=n/a R=0.00 · coverage 0.264, abstention 0.736, bola→katta 0/20.

| nb (sintetik o'qitilgan) | male | female | uncertain |
|---|---|---|---|
| male (60) | 44 | 0 | 16 |
| female (60) | **3** | 13 | 44 |
| child (20) | 0 | 0 | 20 |

Male: P=0.936 R=0.733 F1=0.822 · Female: P=1.00 R=0.217 F1=0.356 · coverage 0.429, abstention 0.571, qaror berilganlarda xato 5 %, ECE (sintetik) 0.073 (n=110).

**Xulosa (sintetik):** tizim ko'p hollarda UNCERTAIN beradi (qoida rejimida 74 %), bola va shovqinli audio hech qachon erkak/ayolga aylanmadi, lekin NB rejimida ayol→erkak xatolari bor (3/140) — nolga teng emas. Qoida rejimining ayollar uchun qamrovi 0: bu sintetik formant/F0 taqsimotiga bog'liq bo'lishi mumkin, real audioda boshqacha chiqishi mumkin (tekshirilmagan).

## 4. REAL yorliqli o'lchov — tayyor asboblar (foydalanuvchi bajaradi)
1. `python3 scripts/make_label_template.py out/ video1.mp4 …` → segment klip wavlari + `labels_template.csv`.
2. Klipni tinglab `speaker` (bir odam = bir nom) va `gender` (male|female|child) to'ldiring (ishonchsiz qatorni o'chiring).
3. `python3 scripts/calibrate_gender.py --labels out/labels_template.csv --out model_dir` — spiker bo'yicha ajratilgan 60/20/20 bo'linish, temperature va chegara val'da, yakuniy confusion/P/R/F1/coverage/abstention/ECE + Wilson 95 % oraliqlar test'da. Har male/female sinfida < 10 sifatli spiker bo'lsa **model yozilmaydi** (chiqish kodi 2); `calibrated:true` faqat bola ≥3 spiker va val/test'da ≥20 tadan katta spiker bo'lsa (≈100+ spiker); aks holda `calibrated:false` (confidence ko'rsatilmaydi).
4. `gender_model.json` ni `STORAGE_DIR/` ga qo'ying yoki `GENDER_MODEL_PATH`.
Skript mexanikasi sintetik wavlarda sinab ko'rildi (REFUSED yo'li — `test_v610_extra`; to'liq oqim qo'lda, natija ahamiyatsiz — 5 spikerli test bo'lagi). **Real kalibrovka NOT DONE.**

## 5. Amaliy oqibat (muhim)
Model yo'q + `zero_guess` bo'lsa ko'p spiker (ayniqsa ayollar) UNCERTAIN bo'ladi → faqat neytral ovoz; neytral ovoz yo'q bo'lsa (Edge: faqat erkak/ayol) o'sha qatorlar **dublyaj qilinmaydi**. Yechimlar: (a) admin `/charvoice` bilan personajga ovoz biriktiradi (admin bog'lamasi verdictdan ustun); (b) yuqoridagi kalibrovka; (c) `gender_policy=legacy` yoki `tts_uncertain_policy=allow_any` — xavfni admin o'z zimmasiga oladi.

## 6. Litsenziyalar
Faqat numpy (BSD-3), stdlib va loyiha kodi ishlatilgan — qo'shimcha pullik/yopiq komponent yo'q. Neyron variant (`embedder.py`): speechbrain kodi Apache-2.0; **og'irlik fayllari va ular o'qitilgan ma'lumot litsenziyasi ishlatishdan oldin foydalanuvchi tomonidan tekshirilishi kerak** (men tekshira olmadim, tarmoq yo'q).
