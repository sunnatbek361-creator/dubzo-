# CHARACTER_IDENTITY_REPORT (v6.23)

## Xulosa
Personaj shaxsiyati (kim gapiryapti) v6.11 dan beri **nol-taxmin** qoidasi bilan aniqlanadi (`crossid.decide` → MATCH | NEW | UNCERTAIN). v6.23 unga **doimiy profil qatlami** (`charprofile.py`) va qat'iy holatlar qo'shdi. Ovoz izi (embedding) + diarizatsiya **asosiy** dalil, dialog konteksti (ism/leksika/uslub/birga gapirish/epizod qo'shniligi) **yordamchi, lekin ovozdan mustaqil** tasdiq sifatida talab qilinadi. Faqat ovoz yoki faqat jins bo'yicha birlashtirish **yo'q**.

## Holatlar (`characters.identity_state`)
| Holat | Ma'no |
|---|---|
| CONFIRMED | admin tasdiqlagan (yoki qulflagan) — ovoz va shaxsiyat doimiy |
| MATCHED | avtomatik MATCH (ovoz + mustaqil tasdiq), admin tasdiqlamagan |
| NEW | yetarli dalil bilan yaratilgan yangi personaj (≥3 s nutq, ishonch ≥0.35) |
| NEEDS_REVIEW | UNCERTAIN (noaniq/teng nomzodlar/past sifat/qisqa nutq/ovoz o'zgargan) — hech bir mavjud personajga majburan bog'lanmaydi, "ehtimol c<ID>" izohi |
| UNKNOWN | dalil yetarli emas |

`identity_confidence` hech qachon 1.00 emas (yuqori chegara 0.99). Tasdiqlanmagan **kuchsiz** avtomatik moslik (score < `PROFILE_UPDATE_SCORE`=0.70) doimiy profil markaziga (F0/df/embedding) **yozilmaydi** (faqat ko'rinish qayd etiladi).

## Profil maydonlari (11 ta) — `charprofile.profile(cid)`
character_id, speaker_id (oxirgi diarizatsiya yorlig'i), voice_embedding, dub_voice_id, gender, voice_provider, voice_model, voice_settings, identity_confidence, created_episode, last_verified_episode (+ identity_state, needs_review, tarix).

## Sinovlar (tests/test_v623_identity.py — 26 test)
1-sinov (5 epizod bir ovoz), 2 (ikki erkak aralashmaydi; diarizatsiya yorlig'i har qismda almashsa ham), 3 (erkak/ayol aralashmaydi; F0 yaqin bo'lsa ham), 4 (emotsiya), 5 (yomon audio → taxmin yo'q, profil o'zgarmaydi), 6 (yangi personaj eskisiga biriktirilmaydi; kuchsiz moslik markazni yozmaydi), 10 (6 serial parallel — ma'lumot aralashmaydi).

## HALOL QAYDLAR (muhim)
- **Bu sinovlar SINTETIK** (qo'lda berilgan F0/formant/kontekst profillari; soxta TTS provayder). Ular mantiq va izolyatsiya to'g'riligini isbotlaydi, **haqiqiy audiodagi aniqlikni EMAS**. Haqiqiy belgilangan audio bu muhitda yo'q → speaker/gender/emotion aniqligi **O'LCHANMAGAN (NOT VERIFIED)**.
- **Chegaralar KALIBRLANMAGAN**: `crossid` (V_MATCH_CLASSIC 0.70, NV_MIN 0.50, MARGIN 0.12), `EMB_MAX`, `PROFILE_UPDATE_SCORE` haqiqiy belgilangan ma'lumotda sozlanmagan. Kalibrlash vositasi tayyor: `scripts/calibrate_identity.py --manifest labels.jsonl` (EER, FAR/FRR, tavsiya). `--selftest` sintetik ovozlarda ishlaydi: ovoz izining o'zi bilan joriy `EMB_MAX` da FAR≈22% chiqdi (sintetik) — bu "faqat ovoz bo'yicha birlashtirma" qoidasi to'g'riligini ko'rsatadi, lekin haqiqiy raqam emas.
- **Emotsiya**: ovoz darvozalari tor (F0 ≈ ±4%). Kuchli emotsiya (masalan +13% F0) avtomatik moslanmaydi → NEEDS_REVIEW + "ehtimol A" izohi, admin `/charmerge` bilan birlashtiradi. Ya'ni emotsiya personajni **boshqasiga biriktirmaydi**, lekin ba'zan **bo'lib yuboradi** (xavfsizroq xato). TTS emotsiya parametrlari (stability/rate/pitch) `voice_id` ni o'zgartirmaydi (test).
- **Yuz / lab-sinxron identifikatsiya ULANMAGAN**: `crossid` da `visual` ilgagi va `activespeaker.py` bor, lekin pipeline'ga haqiqiy yuz-embedding manbai yo'q. Bu imkoniyat **tayyor deb e'lon qilinmaydi**.
- Neyron embedding (`SPEAKER_MODEL_DIR`) o'rnatilmagan: `mfcc_stat` backend; bir jinsdagi yaqin ovozlarni ajratish ishonchsiz → ko'p hollarda NEEDS_REVIEW.
