# VOICE_PERSISTENCE_REPORT (v6.23)

## Qoida: bitta personaj = bitta doimiy dub ovozi
Serial doirasida (`scope = series:<id>`, kalit `c<id>`) ovoz bog'lamasi (`tts_voice_map`) **qayta tanlanmaydi**. `TTSManager.plan` → `_permanent()`:

| Vaziyat | v6.22 gacha | v6.23 |
|---|---|---|
| Provayder/ovoz yo'qoldi, bog'lama `auto`/`provisional` | bog'lama o'chirilib, yangi ovoz tanlanardi | bog'lama **saqlanadi**; shu ishga faqat **bir jinsdagi** vaqtincha zaxira; voqea `provider_unavailable` → tarixga `provider_changed_kept` |
| Bir jinsdagi zaxira yo'q | — | ovoz berilmaydi (bo'sh reja → subtitr zaxirasi); qarama-qarshi jins ovozi **berilmaydi** |
| Jins dalili bog'lamaga zid (admin emas) | qayta tanlanardi | ovoz **saqlanadi**, `needs_review` + identity_state=NEEDS_REVIEW |
| Admin jinsni aniq belgilaydi | qayta tanlanadi | qayta tanlanadi (ochiq admin qarori), `admin_change` tarixda |
| Emotsiya/qichqiriq/pichirlash | — | `voice_id` o'zgarmaydi (test) |
| Provayder tiklandi | — | avvalgi doimiy ovoz qaytadi (test) |

Serialdan tashqari (avatar/yagona video) doirada eski xulq saqlandi (bir video ichida).

## Saqlanadigan ma'lumot
`characters`: voice_id, voice_provider, voice_gender, **voice_model** (provayder `cache_salt()`: model/versiya), voice_settings, identity_confidence, created_episode, last_verified_episode, identity_state, speaker_id. Tarix: `character_voice_history` (ovoz almashuvi) + `character_profile_events` (selected, admin_change, voice_changed, model_changed, provider_changed_kept, needs_review, admin_confirm). Bridge (`tts_bridge._sync_characters`) endi zaxira ovozni emas, **bog'langan doimiy ovozni** yozadi.

## Provayder/model barqarorligi
Bir xil `dub_voice_id` turli provayderda bir xil eshitilmaydi, shuning uchun bog'lama (provider:voice_id) birga saqlanadi; provayder o'zgarishi faqat vaqtinchalik zaxira va tarix yozuvi — yangi doimiy ovoz berilmaydi, faqat admin o'zgartirsa.

## Sinov natijalari
tests/test_v623_identity.py: T1, T7 (provayder uzilishi: unconfirmed va confirmed bog'lama; provayder butunlay yo'q; bir jinsli zaxira yo'q; admin o'zgartirishi tarixda). Eski test `test_unconfirmed_auto_binding_is_still_rebound_on_conflict` **ataylab** yangilandi (serial doirasida endi ovoz saqlanadi; avatar doirada eski xulq testi qoldi).

## NOT VERIFIED
Haqiqiy ElevenLabs/VoiceLab/Gapi/Edge ovozlari bilan uzilish sinovi (faqat soxta provayder). Haqiqiy ovoz klon/model versiyasi almashuvida eshitiladigan farq.
