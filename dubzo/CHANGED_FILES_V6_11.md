# CHANGED_FILES_V6_11
Testlar: 571 OK, 18 skip (v6.10: 527; yangi 44: crossid 18, dubvoice 11, profile 15).

## Yangi
- `crossid.py` — MATCH/NEW/UNCERTAIN qarori, kontekst (ismlar/leksika/uslub/birga gaplashish), variantlar, gender_status.
- `videoprofile.py` — segment/verdikt tahlili (kesh + resurs nazoratli parallel), audio profil, `video_profiles` yozuvi.
- `dubvoice.py` — dub voice: 6 maydon, `set_lock`, `inherit_probable`, `source_voice_changed`.
- `synthscenes.py` (faqat test/baholash, SINTETIK).
- `scripts/eval_crossid_v611.py`, `scripts/eval_voice_scores_v611.py`, `scripts/bench_v611.py` (real videolarda tahlil benchmark).
- `tests/test_v611_crossid.py`, `test_v611_dubvoice.py`, `test_v611_profile.py`.
- `reports_data/crossid_eval_v611.json`, `voice_scores_v611.json`, `bench_v611.json`.
- Hisobotlar: `ADAPTIVE_VOICE_REPORT.md`, `CROSS_VIDEO_IDENTITY_REPORT.md`, `PERFORMANCE_REPORT_V6_11.md`.

## O'zgargan
- `characters.py` — yangi ustunlar (source_profile, gender_status, voice_lock, voice_assignment_source, link_hint, crossid_json; appearances: video_key/decision/evidence), `video_profiles` jadvali, `_resolve_evidence`, `merge` variant ko'chiradi, `lock` bog'lamani qulflaydi, `suggestions`, `sync_voice(source=)`.
- `cloud_dub.py` — audio tahlil `videoprofile` orqali (kesh/parallel), verdiktlar keshli, video profili qurish, `vprofile` TTSga uzatiladi.
- `tts_bridge.py` — profil/kontekst Profile ga, `_v611_voice_policy`, assignment source.
- `tts/manager.py`, `voicepick.py` — tasdiqlangan (admin/auto_verified/locked) dub ovoz avtomatik almashtirilmaydi.
- `tts_admin.py` — `/charwhy`, `/charsuggest`, `/characters` da yangi maydonlar.
- `config.py` — `char_match_policy` standarti `evidence`; `cross_video_policy`, `profile_cache`, `profile_workers` (standart 1).
- `synthvoice.py` — `flat` (tekis F0) rejimi (test-only).
- `GENDER_CLASSIFICATION_REPORT.md`, `VOICE_CONSISTENCY_REPORT.md` (v6.11 bo'limlari), `RAILWAY_VARIABLES.md`.
- Testlar: 5 eski test fayli (v6.6–v6.10 ovoz-asosli moslik) endi aniq `char_match_policy=strict` o'rnatadi.
