# MULTILINGUAL_TRANSLATION_REPORT — v6.13

Barcha natijalar SINTETIK (soxta STT/tarjimon). Real Whisper/LLM bilan ko'p tilli sinov: NOT VERIFIED.

## Nima bor
- `langs.py`: qo'llab-quvvatlanadigan manba tillar ro'yxati (`SUPPORTED`: en ru uk ko zh ja tr ar fa es fr de it pt hi id kk ky nl pl th vi he el uz) — bu SIYOSAT ro'yxati, sifat o'lchovi emas.
- Til har SEGMENT bo'yicha aniqlanadi (`langs.classify`: yozuv tizimi + so'z ro'yxati + STT maslahati) → `src_lang`, `lang_conf`, `lang_status` (ok | uncertain_language | unsupported_language | admin).
- Aniqlanmagan/qo'llab-quvvatlanmagan til → `UNCERTAIN_LANGUAGE` → admin ko'rib chiqishi (til tugmalari yoki dublyajsiz qoldirish); taxmin qilinmaydi, tasdiqlanmagan segment TTS ga yuborilmaydi, video TAYYOR EMAS (`warn` da ham).
- STT `language` parametri (`provmgr` adapterlari): qisqa bo'lakni qayta transkripsiya qilganda tilni aniq berish; yo'q bo'lsa Whisper o'zi aniqlaydi. Original matn saqlanadi.
- Provayder javobi bo'sh/buzilgan → segment muvaffaqiyatli hisoblanmaydi (TRANSLATION_PIPELINE_REPORT.md).

## Testlar (SINTETIK, PASS)
- ingliz + rus + koreys + xitoy bitta videoda: `source_languages == {en:2, ru:1, ko:1, zh:1}`, hammasi dublyaj;
- 3 personaj 3 tilda — hammasi qamrab olingan;
- tili noaniq segment ("Xqzv blorp ...") → `uncertain_language=1`, admin kutadi; admin "skip" → hisobga olinadi, dublyaj qilinmaydi, qolgan 2 dialog dubbed.

## Bajarilmagan / cheklov
- Tillar bo'yicha tarjima SIFATI o'lchanmagan (faqat ro'yxat; Gemini/Groq/Cloudflare LLM ko'p tilli deb taxmin qilinadi — jonli tekshirilmagan).
- Bir segment ichida aralash til (code-switching) — segment bitta til deb olinadi.
- `langs.classify` aniqligi yorliqli real tillar bo'yicha kalibrlanmagan.
