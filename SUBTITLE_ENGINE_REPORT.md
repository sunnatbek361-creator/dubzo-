# SUBTITLE_ENGINE_REPORT — v6.16

Belgilar: **REAL** = haqiqiy video/kod bilan o'lchandi; **SINTETIK** = o'zim yasagan test videosi; **BAJARILMADI/NOT VERIFIED**.

## Muammo (sizning shikoyatingiz)
Eski versiyada STT nutq topmasa `cloud_dub.dub` `RuntimeError("Nutq topilmadi")` bilan to'xtardi va video tarjimasiz qolardi. 3 yangi videoda aynan shu holat: STT bo'sh bo'lsa (past ovoz modeli) eski daraxt 4/4 real videoda "Nutq topilmadi" xatosini berdi (`reports_data/bench_v616_old_v615tree.json`).

## Nima qo'shildi (mavjud arxitekturaga, parallel tizimsiz)
| modul | vazifa |
|---|---|
| `subs.py` | ffprobe bilan subtitr oqimlari; SRT/SubRip, ASS, SSA, WebVTT, mov_text → SRT → `Cue`; "- ..." juft dialoglarni ajratish; dublikat cue; `v_start` ga siljitish; til aniqlash (offlayn `langs`); bir nechta oqimdan bittasini tanlash (sababi bilan). Bitmap subtitrlar (PGS/DVD) matn emas — ochiq `bitmap_unsupported` deb belgilanadi (o'qilmaydi). |
| `subocr.py` | Videoga yozilgan subtitr: Tesseract (Apache-2.0) + OpenCV (Apache-2.0), pullik API yo'q. Avval subtitr polosasi topiladi (topilmasa OCR QILINMAYDI), faqat polosa o'qiladi, kadrlar ovozi bilan ishonch. |
| `subfusion.py` | STT + ichki subtitr + OCR birlashtirish (sof Python). |
| `subflow.py` | dub() ga yelim: qachon ishga tushishi, OCR axlat filtri, til maslahati. |
| `dialogue.py` | Segmentga `src_by/src_status/src_note/src_alt`; yangi holat `source_conflict`/`source_unreliable`; QA'da hisobi. |
| `cloud_dub.py` | dub() ga ulanish; **ovozsiz videoni** jim audio trekli nusxa bilan davom ettirish (STT chaqirilmaydi); bosqich vaqtlari `ledger.meta.timings`. |

Rejim `sub_mode`: `off` | `fallback` (standart: faqat STT bo'sh / qoplami <50 % nutq vaqti / ishonchsiz bo'lsa) | `fuse`. Subtitr topilmasa natija eski xulq-atvorda qoladi (STT segmentlari o'zgarmaydi).

## Natijalar
### REAL videolar (STT soxta-bo'sh = past ovoz modeli; OCR/fusion/mux/ledger HAQIQIY)
| video | eski v6.15 | yangi v6.16 | manba | OCR vaqti | A/V farq |
|---|---|---|---|---|---|
| 092718 (91 s) | xato "Nutq topilmadi" | **25/25 dialog dublyaj, QA tayyor** | OCR | 35.2 s | 0.10 s |
| 2.mp4 (77 s) | xato | **27/27**, tayyor | OCR | 24.6 s | 0.10 s |
| 092659 (61 s) | xato | 10/10, tayyor | OCR | 11.7 s | 0.021 s |
| 092628 (31 s) | xato | **xato (halol): "Nutq ham, subtitr ham topilmadi"** — subtitr polosasi topilmadi | — | 1.3 s | — |
OCR matni sifati (qo'lda ko'rib baholandi, `reports_data/ocr_real_samples_v616.txt`): 092718 va 2.mp4 da haqiqiy subtitrlar deyarli so'zma-so'z o'qildi ("Don't kill me!", "I'll give you back everything!"). `092659` da bezakli, so'zma-so'z chiqadigan sarlavha ("YOUR … MOST … LEAST TRY") — bo'lak-bo'lak, tarjima sifati shubhali. 9 ta real videodan 4 tasida (VID…534, VID…920 va b.) OCR sahna yozuvini ("TOKEN2049") yoki axlatni o'qidi: shuning uchun `plausible_ocr` filtri qo'shildi (11 ta real axlat namunasi rad, 11 ta real subtitr qabul — namuna kichik, qoida a-priori, KALIBRLANMAGAN). Sahnadagi haqiqiy so'zli yozuv (masalan "WSJ Greater New York") subtitr deb o'tib ketishi mumkin.
"Ovoz past" bo'lishi (haqiqiy past ovoz) emas, **STT natijasi bo'sh** deb modellashtirildi: real STT bu muhitda yo'q. Real STT past ovozli videoda aslida nima qaytarishi NOT VERIFIED.
### SINTETIK (o'zim yasagan videolar, `tests/test_v616_subs.py`, 24 test)
ovoz baland+subtitr (STT ustun, ikki marta tarjima yo'q) · ovoz past+subtitr · ovoz yo'q+subtitr (A/V ≤0.10 s) · ovoz past+subtitr yo'q (xato, original qaytarilmaydi) · 3 ta subtitr oqimi (en/ru/ko → en tanlandi, boshqalari sababi bilan) · hardcoded OCR (4/4, vaqt ±0.35 s) · ko'p personaj (6 dialog, ≥3 spiker) · ru/ko subtitr tillari aniqlandi · ovoz-subtitr ZID (dublyaj qilinmadi; strict → to'xtadi) · global vaqt siljishi 1.2 s tuzatildi · qisman STT + yetishmagan dialog subtitrdan · uzun video (310 s, 60 dialog: 21 s) · parserlar: mov_text, ASS, SSA, WebVTT, SRT(mkv) · 5000 cue fusion <15 s.

## Cheklovlar (ochiq)
- OCR sekin: real videolarda ≈0.3–0.4× real vaqt (11–36 s), faqat zaxira kerak bo'lganda; `sub_ocr_budget_s` bilan cheklangan. UPSCALE 2 ga tushirish tezlatmadi (o'lchandi), 3 da qoldi.
- OCR faqat `sub_ocr_langs` (standart `eng`) tilidagi yozuvni o'qiydi; boshqa til uchun Tesseract til paketi kerak. Hozir faqat ingliz tili paketi o'rnatish rejalashtirilgan (`railpack.json`).
- Bitmap subtitrlar (PGS/DVD) o'qilmaydi. Maqsad tilidagi (o'zbekcha) subtitr oqimi ishlatilmaydi.
- Subtitr cue'lari uchun spiker/jins ovozdan aniqlanadi; ovoz past/shovqinli bo'lsa spiker ishonchsiz → v6.13 qoidalari (admin/neytral).
- `railpack.json`ga `tesseract-ocr` qo'shildi va `requirements*.txt`ga `opencv-python-headless`, `pytesseract`: **Railway'da qurish SINALMAGAN**. Muammo bo'lsa o'sha qatorlarni olib tashlang — OCR o'chadi, qolgan hammasi ishlayveradi.
- Jonli (real) STT, real tarjima API, real TTS bilan to'liq sinov: BAJARILMADI (kalit/tarmoq yo'q).
