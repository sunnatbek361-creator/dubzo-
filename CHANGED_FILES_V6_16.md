# CHANGED_FILES_V6_16

## Yangi
- `subflow.py` — subtitr/OCR/fusion yelimi: `need_fallback`, `plausible_ocr`, `run`, `lang_hints`, `apply_to_ledger`
- `tests/test_v616_subs.py` — 24 test (9 stsenariy, parserlar, tarjima tezligi, masshtab, OCR filtr)
- `scripts/bench_v616.py` — eski/yangi daraxt taqqoslash (real videolarda; STT/tarjima/TTS FAKE; `--sim` SIMULATED)
- `scripts/bench_sttok_v616.py` — STT-OK yo'lida regressiya (SINTETIK)
- `SUBTITLE_ENGINE_REPORT.md`, `TRANSLATION_SPEED_REPORT.md`, `AUDIO_SUBTITLE_FUSION_REPORT.md`, `REAL_VIDEO_TEST_REPORT.md`, `CHANGED_FILES_V6_16.md`
- `reports_data/`: `bench_v616_old_v615tree.json`, `bench_v616_new.json`, `bench_v616_translation_SIMULATED.json`, `bench_v616_stt_ok_synthetic.json`, `ocr_real_samples_v616.txt`

## O'zgargan
- `cloud_dub.py` — dub() ga subtitr zaxirasi; ovozsiz video; bosqich vaqtlari; parallel Groq bo'laklar (`_tr_spans`), 429/5xx retry, Azure/Google dedup+parallel
- `dialogue.py` — Seg `src_by/src_status/src_note/src_alt`; `source_conflict/unreliable`; `QAReport.warnings`, `source_tol_pct`; bo'sh STT'da ortiqcha 12 s kutish olib tashlandi
- `config.py` — `sub_mode`, `sub_ocr`, `sub_ocr_langs`, `sub_ocr_budget_s`, `tr_parallel`, `qa_source_tol_pct`
- `subs.py`, `subocr.py`, `subfusion.py` — avval yozilgan, endi ulangan; OCR tuzatishlari (`lines_in` balandlik chegarasi, "I am" qisqa so'zlari, UPSCALE=3)
- `tests/dubharness.py`, `scripts/run_test_groups.py` (g10_subs_v616)
- `railpack.json` — `tesseract-ocr`, `tesseract-ocr-eng` (Railway'da SINALMAGAN; kerak bo'lmasa olib tashlang)
- `requirements.txt`, `requirements-light.txt` — `opencv-python-headless`, `pytesseract` (ixtiyoriy; yo'q bo'lsa OCR o'chadi)
- `RAILWAY_VARIABLES.md`, `AUTOMATED_TEST_REPORT.md`

## O'chirilgan
- `subtitles.py` (`subs.py` ning ortiqcha nusxasi)

## Yangi sozlamalar (Railway Variables yoki /settings)
`SUB_MODE` (off|fallback|fuse, std fallback), `SUB_OCR` (auto|off), `SUB_OCR_LANGS` (eng), `SUB_OCR_BUDGET_S` (90), `TR_PARALLEL` (3), `QA_SOURCE_TOL_PCT` (10)

## Xavfsizlik
Kalit, `.env`, DB, video zipga kirmaydi. Hech narsa GitHub'ga push qilinmagan.
