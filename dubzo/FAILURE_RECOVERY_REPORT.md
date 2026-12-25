# FAILURE_RECOVERY_REPORT — v6.13

| Mexanizm | Holat | Dalil |
|---|---|---|
| Har job uchun unikal ID | bor (`dub_jobs.id`, `jkey` dublikat himoyasi) | `test_v6_jobqueue`, `test_v613_resilience` (PASS) |
| Idempotent segment ishlash | admin so'rovlari idempotent (`request_review`); `release` ikki marta bo'shatmaydi; tarjimada dedup; stagecache | testlar PASS |
| Retry + eksponensial kutish | LLM tarjima (`tr_llm_retries`, `tr_retry_backoff`), TTS qator (`tts_line_retries`, `dubflow.backoff`), STT (`stt_retries`), job (`dub_retries`) | `S6`, `S5`, `S8` (SINTETIK) |
| Provayder timeout / rate-limit / circuit breaker | `provmgr` (STT/LLM), `tts.manager` (TTS) | `test_v68_provmgr`, `test_manager` — SOXTA provayderlar bilan |
| Checkpoint + restartdan tiklash | `stagecache` (STT/tarjima), `jobqueue.restore` (running→queued, fayl yo'qolsa failed), WAITING_ADMIN_REVIEW restartdan keyin saqlanadi | `test_v6_jobqueue.test_restore_after_restart`, `test_v613_resilience` (PASS) |
| Bitta segment xatosi butun videoni buzmaydi | har segment holati alohida; muvaffaqiyatli segmentlar saqlanadi (`warn` yo'li) | `S5` PASS |
| Maxfiy kalitlar logga yozilmaydi | `tts.redact`, keystore | `test_keystore`, `test_providers` PASS |
| Bo'sh/noto'g'ri audio finalga kirmaydi | `mixer.validate_clip`, `final_qa` | PASS |
| Sandbox to'xtasa davom etish | `scripts/run_test_groups.py --resume` (test infratuzilmasi uchun) | qo'lda tekshirilgan (g3 qayta ishga tushirildi) |

## Bajarilmagan / real sinovdan o'tmagan
- Real jarayonni o'ldirib (kill -9) qayta ishga tushirish: sinalgan emas (restart simulyatsiyasi = yangi `JobQueue` obyekti + DB).
- Provayder API'lari haqiqiy 429/timeout bilan: NOT VERIFIED.
- Ko'p job bir vaqtda `dub()` (parallel): NOT VERIFIED.
