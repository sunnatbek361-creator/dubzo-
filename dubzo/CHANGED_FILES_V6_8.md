# CHANGED_FILES_V6_8 (v6.7 + Cloudflare dan farq)
**Yangi:** `provmgr.py`, `capacity.py`, `stagecache.py`, `scripts/bench_queue_v68.py`, `tests/test_v68_provmgr.py`, `tests/test_v68_capacity.py`, `CLOUDFLARE_AUDIT_V6_8.md`, `TEST_REPORT_V6_8.md`, `PERFORMANCE_REPORT_V6_8.md`, `RAILWAY_VARIABLES.md`, `CHANGED_FILES_V6_8.md`.
**O'zgargan:**
- `cfai.py` — `verify_token()`, yangi `self_test()` (`real` bayrog'i), `retry_at`, VTT/segment zaxirasi, model regex.
- `cloud_dub.py` — tarjima va STT `provmgr` orqali; STT/tarjima checkpoint (`stagecache`); `_groq_transcribe` ajratildi.
- `jobqueue.py` — kunlik limit tekshiruvi, `stage`/`counts` ustunlari + migratsiya, `set_stage`, manba faylni yakunda o'chirish, `perf` da `wait_s`/`run_s`, `uniq` bo'yicha dublikat.
- `runner.py` (`Job.uniq`), `main.py` (dinamik parallellik darvozasi, manbani ko'chirmasdan nusxalash, stage saqlash, limit xabarlari, `file_unique_id`), `api.py` (`/health` kengaytmasi, `log` tuzatildi, web yuklashda 429 `daily_cap`), `i18n.py` (`cap_full`).
- `config.py` (`global_daily_cap`, `daily_cap_admin_exempt`, `dyn_concurrency`, `min_free_mb`, `stage_checkpoints`, `stt_order`, tekshiruvlar), `tts_admin.py` (`/prov`, `/cap`, `/cf test` yangilandi), `tts/keystore.py` (oldingi bosqich).
- Testlar: `tests/test_cfai.py`, `tests/test_gemini.py` (kalit muhiti).
- Hujjatlar: `DEPLOYMENT_GUIDE.md`, `API_PROVIDER_GUIDE.md`, `.env.example`.
