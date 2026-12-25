# TRANSLATION_QUALITY_REPORT (v6.9)

**Chegara.** Gemini/Groq/Cloudflare uchun kalit yo'q (offlayn) → **uchta provayderni bir xil namunada haqiqiy solishtirish bajarilmadi (NOT VERIFIED)**. Tayyor qilingan: namunalar `tests/data/tr_samples.json` (12 qatorli dialog, ismlar bilan), harness `scripts/eval_translation.py` (provmgr adapterlari orqali; kalit yo'q provayderni "skipped" deb belgilaydi, soxta natija CHIQARMAYDI) va avtomatik QA `trqa.py`. Kalitlar bilan ishga tushirish: `python3 scripts/eval_translation.py tests/data/tr_samples.json`. Tabiiylikni faqat o'zbek tilini biladigan odam baholay oladi — `trqa` buni **baholamaydi**.

## Audit (mavjud kod)
- Gemini yo'li (`geminitr.run`): oldingi 4 / keyingi 2 ASL satr + butun epizod "brief" (ismlar, sen/siz, glossariy) ✔.
- Groq yo'li: tarjima chunk 25 satr; `prev` sifatida allaqachon tarjima qilingan o'zbekcha matn berilardi, `next` yo'q ✘ (prompt "ASL satrlar" deydi).
- Indeks `i` bo'yicha moslashtirish, yo'qolgan satr bo'lsa chunk rad etiladi ✔ (tartib saqlanadi); takrorlangan/tarjima qilinmagan satr tekshirilmasdi ✘.

## 1. Groq konteksti noto'g'ri edi
1. **Sabab:** `ctx = [o[0] for o in out[-4:]]` (tarjima), `next` uzatilmagan.
2. **Dalil:** kod (`cloud_dub._groq_translate`), prompt matni bilan ziddiyat.
3. **Tuzatish:** `prev = texts[start-4:start]` (asl), `next = texts[end:end+2]`; `_groq_llm_chunk(..., following=)`.
4. **Test:** `test_v69_trqa::PipelineHooks::test_groq_gets_original_prev_and_next`; `tests/test_integration.py` dagi soxta funksiya imzosi `following=None` ga moslandi (interfeys kengaydi).
5. **Natija:** PASS.
6. **Tekshirilmagan:** tarjima sifatiga ta'siri (real Groq kerak).

## 2. Tushib qolgan / takrorlangan / tarjima qilinmagan satrlar
1. **Sabab:** LLM ba'zan satrni bo'sh qoldiradi, qo'shni satrni nusxalaydi yoki asl matnni qaytaradi; Groq/Gemini faqat "bo'sh" holatni rad etardi.
2. **Dalil:** kod auditi (yuqorida); `trqa` testlari bunday holatlarni aniqlashini ko'rsatadi.
3. **Tuzatish:** `trqa.check` (dropped, count_mismatch, untranslated, english_residue, script_mismatch, digits, too_short, over_budget, duplicated, name_inconsistent) va `cloud_dub._qa_fix`: faqat belgilangan satrlarni (≤40 % bo'lsa) **bir marta** qayta tarjima qiladi; yangi natija QA'dan o'tsagina almashtiriladi, jins/spiker belgisi birinchi (kontekstli) natijadan saqlanadi; xatoda asl natija. `/set tr_qa 0` o'chiradi.
4. **Test:** `TrqaTests` (8) va `PipelineHooks` (3: qayta urinish faqat belgilanganlarga, xatoda asl saqlanadi, o'chirish).
5. **Natija:** PASS (soxta `_llm_translate`).
6. **Tekshirilmagan:** real LLM'da yolg'on-musbat darajasi (qisqa/takroriy iboralar), qayta urinish konteksti kam (faqat shu satrlar), ismlar lug'ati (`names`) `_qa_fix` ga hali uzatilmaydi — `trqa.check(names=...)` harness orqali ishlaydi.

## 3. Tartib saqlanishi
`trqa.order_ok` (takror/yo'qotish/almashishni aniqlaydi). Mavjud yo'lda `i` indeksi bo'yicha qayta yig'ish tartibni kafolatlaydi; PASS (`test_compare_and_order`).

## 4. Namuna uchun ishlatilmagan / NOT DONE
- Gemini vs Groq vs Cloudflare haqiqiy taqqoslash: **NOT VERIFIED**.
- Personaj nutq uslubi (sen/siz): Gemini "brief" orqali bor; Groq yo'lida brief yo'q (nomuvofiqlik saqlanadi, hujjatlashtirildi).
- "Tabiiy o'zbekcha" sifati: odam bahosi kerak; avtomatik metrika (BLEU va h.k.) etalon tarjimasiz ma'nosiz, qo'shilmadi.
