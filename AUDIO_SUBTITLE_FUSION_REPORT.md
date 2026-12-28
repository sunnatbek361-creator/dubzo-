# AUDIO_SUBTITLE_FUSION_REPORT — v6.16

## Ustuvorlik va qoidalar (`subfusion.py`; chegaralar a-priori, KALIBRLANMAGAN)
1. Ishonchli STT (ishonch ≥ 0.70; heuristika: uzunlik, belgi/soniya, takror, "thanks for watching" kabi hallutsinatsiya, harfsizlik).
2. Ichki subtitr (ishonch 0.95).
3. OCR subtitr (ishonch ≥ 0.55 va `plausible_ocr` filtridan o'tgan).
4. Hech biri ishonchli emas → segment `source_unreliable` (dublyaj QILINMAYDI, QA'da ko'rinadi).
Juftlash: vaqt kesishmasi ≥ 40 % (qisqaroq davomiylikdan). Bir juft = BITTA segment → dialog ikki marta tarjima qilinmaydi (testda tarjimaga ketgan matnlar = faqat asl dialoglar).
- Matn mos (o'xshashlik ≥ 0.55): tasdiqlangan, matn STT'niki. Til har xil: faqat vaqt bo'yicha tasdiq.
- Zid (STT ishonchli, ichki subtitr o'xshashligi < 0.25): `source_conflict` — majburan tanlanmaydi, `src_alt` da ikkinchi matn; dublyaj qilinmaydi.
- STT ishonchsiz, subtitr ishonchli: subtitr ishlatiladi. Ikkalasi ishonchsiz: xato.
- Juftlanmagan cue: yangi segment (ovoz topmagan dialog).
- Global vaqt siljishi (±3 s) STT bilan moslanadi, faqat aniq yaxshilansa (testda 1.2 s siljish tuzatildi).
- QA: `source_problem` segmentlar ulushi `qa_source_tol_pct` (standart 10 %) dan oshmasa video to'xtatilmaydi (segmentlar dublyajsiz, ro'yxatda va ogohlantirishda); oshsa — tayyor emas.

## Real tajribadan olingan tuzatishlar
1. `subocr.lines_in` tor polosada matn balandligini kadr balandligiga nisbatan chekladi → sintetik hardcoded videoda **0 cue**; tuzatildi.
2. Tesseract "I am" ni "| am" deb o'qib, so'zlar tushib qolardi → past ishonchli qisqa so'zlar saqlanadi, "|"→"I".
3. Qisqa OCR qatorlari ("Please!") "til aniqlanmagan" bo'lib admin kutardi, "ie Who's dumb enough" esa "uz" deb adashdi → subtitr/OCR tili maslahat sifatida beriladi (matn aniqlashi < 0.9 bo'lsa).
4. Bo'sh STT javobida 12 s ortiqcha kutish olib tashlandi (2 urinishdan keyin to'xtaydi).

## Sinov holati
Sintetik stsenariylar: yuqoridagi testlar (24 ta) o'tdi. Real videolarda: OCR+fusion (STT bo'sh modeli) 3/4 videoda to'liq natija. **Real STT bilan ovoz-subtitr TAQQOSLASH real videoda o'tkazilmadi** (STT yo'q): `agree/conflict` kalibrovkasi real juftliklarda tekshirilmagan.
