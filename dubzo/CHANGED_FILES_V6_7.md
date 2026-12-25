# CHANGED_FILES_V6_7
Yangi: `qc.py` (video/audio/tarjima sifat nazorati), `intake.py` (video qabul qilish, qism aniqlash), `speaker_embed.py` (MFCC ovoz izi), `providers.py` (registry + router), `.env.example`, testlar `tests/test_v7_fitclip.py test_v7_qc.py test_v67_intake.py test_v67_characters.py test_v67_providers.py test_v67_sponsor_cfg.py test_v67_metadata.py test_v67_migration.py test_v67_player_browser.py`, hujjatlar (`TEST_REPORT_V6_7.md API_PROVIDER_GUIDE.md CHARACTER_VOICE_GUIDE.md`).
O'zgargan: `cloud_dub.py` (chidamli `fit_clip`, ovoz izi, tarjima validatsiyasi), `main.py` (QC darvozasi), `jobqueue.py` (`quality_review` holati), `characters.py` (ovoz izi, qulf, ajratish, tarix), `tts_bridge.py`, `tts_admin.py` (/char*, /prov*), `tts/keystore.py` + `tts/settings.py` (kalit limiti olib tashlandi), `admin.py` (/project /intake /epset /sponsorskip, `/jobs` filtri), `filters.py`, `sponsor.py`, `config.py` (`sponsor_skip_after`, `qc_enabled`), `db.py` (`series.meta_status/meta_note`), `importer.py` (metadata_pending, poster rasm tekshiruvi), `requirements.txt` (`cryptography`), `tests/test_v5.py`, `tests/test_v6_import.py` (yangi xatti-harakatga moslangan).
Migratsiya: faqat SQLite `ALTER/CREATE IF NOT EXISTS` (idempotent, mavjud ma'lumot saqlanadi, test_v67_migration). PostgreSQL/Alembic — NOT DONE.

## 2-qo'shimcha
Yangi: `glossary.py`, `DEPLOYMENT_GUIDE.md`, `tests/test_v67_glossary.py`, `tests/test_v67_miniapp_browser.py` (+ avvalgi sessiyadan: `forcesub.py`, `forcesub_bot.py`, `tests/test_v67_forcesub.py`).
O'zgargan: `forcesub.py` (parse_chat xatosi), `api.py` (`/api/sub`, `/api/play*` da obuna tekshiruvi), `miniapp/index.html` (obuna oynasi, 403 `subscribe` ishlovi, uz/ru matnlar), `geminitr.py` + `cloud_dub.py` (serial lug'ati), `characters.py` (past ishonch → admin tasdig'i), `tts_admin.py` (`/gloss`), `tests/test_v67_characters.py`.


## 3-qo'shimcha — Cloudflare Workers AI
Yangi: `cfai.py`, `tests/test_cfai.py` (10 test, MOCK + lokal HTTP server).
O'zgargan: `cloud_dub.py` (`_cf_translate`, `translator_order` da `cloudflare`/`cloudflare_mt`, STT zaxirasi `_cf_transcribe`, `_groq_transcribe` ajratildi), `config.py` (`cloudflare_*` sozlamalari, `translator_order` standarti), `tts/keystore.py` (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `/setkey cloudflare ...`), `tts_admin.py` (`/cf`), `admin.py` (yordam matni), `.env.example`, `DEPLOYMENT_GUIDE.md`, `API_PROVIDER_GUIDE.md`.
