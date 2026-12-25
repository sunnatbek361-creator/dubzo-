# CHANGED_FILES_V6_14 (v6.11 GitHub holatiga nisbatan: v6.12 + v6.13 + v6.14 birgalikda)

## Yangi kod
`dialogue.py` (Ledger/final_qa/robust_transcribe), `dubflow.py` (til/gender qarorlari, TTS tiklash), `mixer.py` (nutq darvozasi, track v2, verify_output), `langs.py`, `adminreview.py`, `adminreview_ui.py`, `adminreview_bot.py` (aiogram qatlami, bu muhitda ishga tushirilmagan), `emotion.py`, `emotion_tts.py`, `synthemotion.py` (faqat test uchun sintetik), `conftest.py`
`scripts/run_test_groups.py`, `scripts/bench_real_v614.py`, `scripts/eval_emotion_v614.py`, `.github/workflows/tests.yml`

## O'zgartirilgan kod
`cloud_dub.py` (LLM retry/backoff, emotsiya bloki, mux: `-shortest` o'rniga `-t`), `config.py` (yangi sozlamalar), `jobqueue.py` (waiting_admin_review), `main.py` (admin oqimi ulanishi), `pipeline.py`, `provmgr.py` (language faqat berilganda), `synthvoice.py`, `tts_bridge.py` (emotions=), `tts/manager.py`, `tts/providers/elevenlabs.py`

## Testlar
`tests/dubharness.py`, `test_v612_dialogue.py` (19), `test_v613_admin.py` (9), `test_v613_resilience.py` (4), `test_v614_emotion.py` (20)

## Hisobotlar
Yangi: ADMIN_REVIEW, MULTILINGUAL_TRANSLATION, DIALOGUE_COVERAGE, TRANSLATION_PIPELINE, TTS_COVERAGE, TTS_QUALITY, FINAL_AUDIO_QA, FAILURE_RECOVERY, PERFORMANCE_REPORT_V6_13, EMOTION_DETECTION, VOICE_IDENTITY_STABILITY, AI_SERIES_ADAPTATION, TTS_EMOTION_QUALITY, SANDBOX_SETUP, GITHUB_CONNECTION, AUTOMATED_TEST, REAL_VIDEO_BENCHMARK, RESOURCE_USAGE, CHANGED_FILES_V6_14 (hammasi `.md`). Ma'lumot: `reports_data/emotion_eval_v614.json`, `real_bench_v614.json`. Yangilangan: `RAILWAY_VARIABLES.md`.

## BAJARILMAGAN
Attachment 1 (yuz+ovoz+lab personaj aniqlash dvigateli) va uning 6 ta hisoboti (CHARACTER_RECOGNITION, FACE_MATCHING, SPEAKER_MATCHING, AUDIO_VIDEO_SYNC, RECOGNITION_SPEED_BENCHMARK, FAILURE_CASES): yuz modeli va o'rnatish imkoni yo'q, shuning uchun yaratilmadi. Mavjud ovoz asosidagi v6.10/6.11 personaj tizimi saqlangan.

## v6.15 qo'shimchalari (2026-12-25)
Yangi: `scripts/tts_bench_real.py` (real TTS o'lchash vositasi — serveringizda ishga tushiriladi), `tests/test_v615_ops.py` (4 test), `REAL_TEST_V6_15_REPORT.md`, `reports_data/*_3videos.json`.
O'zgargan: `dubflow.py` (`list_ledgers`, `ledger_report`), `admin.py` (`/dubqa`), `cloud_dub.py` (ixtiyoriy `stt_norm`), `config.py` (`stt_norm`, standart `0`), `scripts/run_test_groups.py` (g9), `RAILWAY_VARIABLES.md`, `AUTOMATED_TEST_REPORT.md`.
