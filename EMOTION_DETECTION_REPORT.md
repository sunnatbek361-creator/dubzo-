# EMOTION_DETECTION_REPORT — v6.14

Holat belgilari: **PASS (SYNTHETIC)** = faqat sintetik signalda o'tdi; **REAL: NOT VERIFIED** = yorliqli real audio yo'q, aniqlik o'lchanmagan.

## Nima qilindi
- `emotion.py`: har segmentga `emotion`, `intensity`, `delivery_style`, `speaking_rate`, `pitch_variation`, `confidence` (+ `character_id`, `dub_voice_id` alohida maydonlar sifatida qoladi — emotsiya identifikatsiyaga aralashmaydi). Emotsiyalar: neutral, happy, sad, angry, fearful, surprised, whispering, shouting, crying; dalil yetarli bo'lmasa `neutral`, audio sifati yomon/dalillar to'qnashsa `uncertain`.
- Usul: har spiker o'z **baseline**'iga nisbatan (daraja dB, F0 yarim ton, F0 o'zgaruvchanligi, so'z/s, ovozli ulush, davriylik, F0 sakrash, tekislik, 5–12 Hz F0 titrash, gap oxiri ko'tarilishi) + matn belgilari. Qaror: kamida 2 ta mustaqil audio dalil, ball ≥3, ikkinchi nomzoddan farq ≥1; aks holda neutral/uncertain.
- Texnologiya: faqat numpy/scipy (o'z DSP kodi, qo'shimcha model yo'q) → litsenziya muammosi va pullik API yo'q. Neyron SER modeli **qo'shilmadi** (torch/speechbrain bu muhitda yo'q, o'rnatib bo'lmaydi).
- Rejim: `emotion_mode` = `off | detect (standart: faqat yozib boradi) | apply (TTS parametrlariga qo'llaydi)`.
- Xato bo'lsa dublyaj buzilmaydi (try/except, testlangan).

## Chegaralar KALIBRLANMAGAN
`CALIBRATED = False`. Chegaralar a-priori belgilangan, keyin sintetik signalda sozlangan. **Sintetik muvaffaqiyat real aniqlikning dalili emas.** Yorliqli real emotsional audio (masalan, ruxsati/litsenziyasi aniq korpus) bo'lmaguncha `apply` rejimini standart qilish tavsiya etilmaydi.

## A) SINTETIK natijalar (`synthemotion.py`, nazorat ostidagi signal) — PASS (SYNTHETIC)
happy, angry, sad, whispering, shouting, fearful aniqlandi; neutral neutral qoldi; yomon audio → uncertain; baseline yo'q → faqat baseline'siz belgilar; jim spiker pichirlovchi deb belgilanmadi. Crying faqat matn belgisi ("boo hoo") bilan. `tests/test_v614_emotion.py` — 20 test, hammasi o'tdi.

## B) REAL videolarda (6 ta, yorliqsiz) — faqat taqsimot va tezlik
| video | segment | neutral | boshqa |
|---|---|---|---|
| VID…534 | 9 | 8 | 1 uncertain (qisqa nutq) |
| 2.mp4 | 15 | 12 | 2 sad, 1 fearful |
| VID…920 | 11 | 10 | 1 happy |
| I_Rule_the_Wasteland | 16 | 13 | 2 uncertain, 1 sad |
| 3.mp4 | 16 | 14 | 2 uncertain |
| VID…598 | 8 | 8 | — |
Tezlik: ≈0.007–0.011 s/segment (2 vCPU, GPU yo'q). **Aniqlik: NOT VERIFIED** (yorliq yo'q).

## C) Real nutqning fizik buzilgan nusxalari (sezgirlik testi; HAQIQIY EMOTSIYA EMAS)
- Jarangsiz shovqin bilan almashtirish → whispering 73–100 % (nazorat nusxalarida whispering/shouting 0).
- +12 dB: asosan neutral/uncertain, shouting 1–4/12. Faqat balandlik o'zgarishi shouting deb atalmaydi (loyihalash bo'yicha: real baqirish F0 bilan tasdiqlanishi kerak) — bu **cheklov**, real baqirishni qanchalik tutishi noma'lum.
- Pitch ±4 st → fearful/neutral aralash.

## Bajarilmadi / cheklovlar
- Real yorliqli emotsiya testi: **BAJARILMADI**. Crying va surprised real ishonchliligi past bo'lishi kutiladi.
- Kuchli neyron SER modeli: BAJARILMADI (muhit cheklovi).
- Ma'no (kontekst) bo'yicha emotsiya faqat oddiy matn belgilari (!, ?, kalit so'zlar).
