# TRANSLATION_PIPELINE_REPORT — v6.12 / v6.13

Barcha natijalar SINTETIK (soxta tarjimon, haqiqiy `cloud_dub.dub` oqimi). Real LLM/API bilan sinov: NOT VERIFIED.

## Oqim
STT → til aniqlash (segment bo'yicha, `langs.classify`) → `translate_with_speakers` (LLM zanjiri gemini→groq→cloudflare) → `dialogue.Ledger.apply_translations` (har dialog `is_translated` bilan tekshiriladi) → `fix_translations` (faqat yaroqsizlar) → TTS.

## Yaroqlilik qoidasi (`dialogue.is_translated`)
Tarjima YAROQSIZ: bo'sh · asl matn bilan bir xil (`same_as_source`) · maqsad tili o'rnida ingliz/rus (`target_is_english/russian`) · noto'g'ri yozuv. Istisno: allaqachon maqsad tilida yoki ≤2 so'zli ism/undov (passthrough).

## Qayta urinish va zaxira
| Qatlam | Xulq |
|---|---|
| LLM chaqiruvi | `tr_llm_retries` (3) marta, eksponensial kutish (`tr_retry_backoff` 0.5 s, 8 s gacha). Vaqtincha 429 da personaj/jins belgilari saqlanadi (testda isbotlangan: 2 ta 429 dan keyin 5 personaj) |
| LLM butunlay ishlamasa | Azure/Google zaxira tarjimon (personaj belgilarisiz — audio klasterlash) |
| Yaroqsiz segmentlar | `fix_translations`: partiya → yagona segment tarjimasi; bir xil matn qayta tarjima qilinmaydi (dedup); urinishlar chegaralangan; `tr_attempts` hisoblanadi |
| Hali ham yaroqsiz | segment "asl tilda qoldi" deb sanaladi, TTS ga YUBORILMAYDI, video TAYYOR EMAS (strict) |
| Checkpoint | stagecache `tr` faqat to'liq yaroqli natijani saqlaydi (qisman tarjima keshlanmaydi) |

## Original matn
STT natijasi (asl matn, til, vaqt) `dubflow.save_transcript` bilan saqlanadi (workdir + STORAGE_DIR, 30 kun).

## Test natijasi (SINTETIK)
`S6_TranslationDown`: 4 test PASS; `S7_MixedLanguages`: 2 test PASS. Qo'shimcha: `test_v69_trqa`, `test_v67_trcache` (eski) PASS.

## Cheklovlar
- Terminlar/ismlar izchilligi mavjud glossary orqali; v6.12–6.14 da yangi o'lchov qo'shilmagan.
- "Tabiiy o'zbekcha" sifati o'lchanmagan (faqat mavjud `TRANSLATION_QUALITY_REPORT.md` metodikasi).
