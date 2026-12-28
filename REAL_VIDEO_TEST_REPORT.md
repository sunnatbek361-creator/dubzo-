# REAL_VIDEO_TEST_REPORT — v6.16

**REAL** = haqiqiy kod, haqiqiy video. **FAKE** = soxta: STT (bo'sh = "past ovoz" modeli), tarjima, TTS. Real STT/tarjima/TTS: BAJARILMADI (kalit/tarmoq yo'q).

## 3 video (2026-12-25): fayl ↔ tur moslashuvi NOMA'LUM (AI / oddiy / past ovoz)
Eng past nutq darajasi: `092718` (median −34 dBFS) — ehtimol "past ovoz".

## Eski (v6.15) va yangi (v6.16), STT bo'sh, `qa_gate=warn`
| video | eski | yangi | dub/jami | jami vaqt | OCR | mux | A/V farq |
|---|---|---|---|---|---|---|---|
| 092718 (91 s) | xato "Nutq topilmadi" 12–13 s | tayyor | 25/25 | 42.8 s | 35.7 s (subs) | 2.7 s | 0.10 s |
| 2.mp4 (77 s) | xato | tayyor | 27/27 | 31.3 s | 24.6 s | — | 0.10 s |
| 092659 (61 s) | xato | tayyor | 10/10 | 16.7 s | 12.7 s | — | 0.021 s |
| 092628 (31 s) | xato | xato (halol) "Nutq ham, subtitr ham topilmadi" | 0 | 1.3 s | — | — | — |
`mixer.verify_output` har tayyor videoda OK. Tarjima/TTS bosqichlari FAKE bo'lgani uchun ularning vaqtlari jadvalga kiritilmagan (taqqoslash adolatsiz bo'lardi).
Ichki subtitr oqimi: 9 ta real videoning 0 tasida (ffprobe 0.04–0.84 s). OCR polosasi 9/9 da aniqlandi, lekin VID…534, VID…920 da axlat chiqdi (filtr bilan kesildi), 092659 da bezakli so'z-so'z sarlavha (matn bo'lak-bo'lak).
OCR matni sifati — qo'lda tekshirilgan (`reports_data/ocr_real_samples_v616.txt`); so'zma-so'z aniqlik o'lchovi (WER) YO'Q, chunki haqiqiy subtitr matni etalon sifatida berilmagan.

## Talab qilingan 9 stsenariy
| stsenariy | holat |
|---|---|
| ovoz baland + subtitr | SINTETIK test (o'tdi) |
| ovoz past + subtitr | SINTETIK test + REAL OCR (STT bo'sh modeli) |
| ovoz yo'q + subtitr | SINTETIK test (A/V ≤0.10) |
| ovoz past + subtitr yo'q | SINTETIK + REAL 092628: halol xato |
| bir nechta subtitr oqimi | SINTETIK (en/ru/ko) |
| hardcoded subtitr (OCR) | SINTETIK + REAL (3 video) |
| ko'p personaj dialog | SINTETIK |
| turli til subtitrlar | SINTETIK (en, ru, ko) |
| uzun video | SINTETIK 310 s/60 dialog (21 s); REAL eng uzun 91 s |

## QC
- Yo'qolgan segment: testlarda yo'q (ledger: har bir dialog yoki dublyaj, yoki sababli `skipped/error`).
- Dublikat dialog: testlarda tarjimaga ketgan matnlar = unikal.
- Vaqt: siljish tuzatilgan; kesilgan joylar `-t` bilan, A/V farq ≤0.10 s real videolarda.
- Tarjima qilinmagan segment: `final_qa` aniqlaydi (v6.15 `/dubqa`).
- Asl ovoz/subtitr qoldig'i: QA tekshiruvi mavjud (v6.12+). Real videoda tarjima/TTS soxta bo'lgani uchun qoldiq tekshiruvi real TTS bilan o'tkazilmagan.

## BAJARILMADI
Real STT, real tarjima, real TTS; past ovozli videoning real STT natijasi; fusion kalibrovkasi; Railway'da tesseract qurilishi; aiogram qatlami; oldingi ilovadagi yuz+ovoz+lab dvigatel (model/o'rnatish imkoni yo'q).
