# TTS_COVERAGE_REPORT — v6.12 / v6.13

SINTETIK (soxta TTS; real provayder chaqirilmagan).

## Xulq
1. `tts_bridge.synthesize` har qator uchun yo'l (yoki `None`) qaytaradi; `PathList.retry(i, k)` bitta qatorni o'sha ovoz/personaj bilan qayta sintez qiladi (personaj qayta aniqlanmaydi).
2. `dubflow.recover_tts` har dialog uchun: yaroqlilik (`mixer.validate_clip`: mavjud, uzunlik ≥0.15 s, jim emas, qirqilish ≤1%) → retry (`tts_line_retries`, eksponensial kutish) → zaxira `_fb` (tasdiqlangan jins bo'yicha Edge; UNCERTAIN + `neutral_only` → siyosat bo'yicha o'tkazib yuboriladi, boshqa spiker ovozi MAJBURLANMAYDI).
3. Har dialog `tts_status`: ok | failed | skipped_policy; `tts_reason` sababi. Bitta spiker xatosi boshqalarning klipini yo'qotmaydi.
4. Moslashtirilgan klip (`fit_clip`) ham qayta tekshiriladi: jim/kesilgan/buzuq klip finalga KIRMAYDI.

## Testlar (SINTETIK, hammasi PASS)
- bitta spiker TTS xatosi → retry bilan tiklanadi, boshqalar tegilmaydi;
- retry ham ishlamasa → Edge zaxirasi (jinsi tasdiqlangan);
- hamma TTS o'lik → `QualityFailure` ("TTS xato 6"), tayyor video YARATILMAYDI;
- `qa_gate=warn` → muvaffaqiyatli spiker (3/6) saqlanadi, 3 tasi xato sifatida hisobotda.

## Real sinov
Real TTS provayderlari bilan yuklama/timeout/limit xulqi — NOT VERIFIED (sandboxda kalit/tarmoq yo'q). Provayder circuit breaker/rate-limit mantiqi mavjud testlar (`test_manager`, `test_v68_provmgr`) bilan sinalgan (soxta provayderlar).
