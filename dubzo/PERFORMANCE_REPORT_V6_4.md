# Performance hisobot (v6.4)

**Muhim:** bu sandboxda haqiqiy video/API bilan profil yoki benchmark O'TKAZILMAGAN (Gemini kvotasi tugagan, tarmoq yo'q).
Quyida nima o'zgargani va nima o'lchanishi — raqamlar uydirilmagan.

## Nima qo'shildi
- **Tarjima parallel**: 40 qatorli bo'laklar endi `gemini_parallel` (default 3, 1-8) bo'yicha bir vaqtda ketadi; natija asl tartibda
  birlashadi. Muharrir (2-kalit) ham har bo'lak ichida ishlaydi. Oldingi tarjima tarixi o'rniga kontekst ASL matndan olinadi
  (`prev` = oldingi 4 qator, `next` = keyingi 2 qator) + butun epizod "brief"i (ismlar, sen/siz, atamalar) — shuning uchun parallel
  bo'laklar orasida ham ism/uslub izchil. Nazariy tezlanish: N bo'lak uchun ~N/parallel baravar (API limitiga bog'liq;
  `gemini_max_concurrency` Gate bilan cheklanadi).
- **Bosqich vaqtlari**: `Tracker.finish()` har bosqichga ketgan soniyalarni qaytaradi → `dub_jobs.stages`; admin `/perf`:
  bosqich bo'yicha o'rtacha/maks/jami, muvaffaqiyat %, eng sekin bosqich.
- `info` ichida tarjima uchun: bo'laklar soni, parallellik, soniyalar.
## O'lchash tartibi (Railway'da)
1. Bir nechta serial qismini dublyajga qo'ying. 2. `/perf` — eng sekin bosqichni ko'ring. 3. `/set gemini_parallel 1` va `3`
bilan bir xil videoni solishtiring.
## Provayder taqqoslash (taxminiy, o'lchanmagan)
Groq tez, lekin tarjima sifati va Uzbek tabiiyligi Gemini'dan past bo'lishi mumkin; Gemini sifatli, lekin kvota tez tugaydi.
Groq yo'li (zaxira) hozir ketma-ket — parallel emas.
