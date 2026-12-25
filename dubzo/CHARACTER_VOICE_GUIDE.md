# CHARACTER_VOICE_GUIDE (v6.7)

Bir serialda har bir personaj doimiy `character_id` oladi; ovoz `tts_voice_map` da `c<ID>` kaliti bilan saqlanadi — keyingi qismlarda o'sha ovoz.
Moslash: jins mosligi + F0 (±12%) + formant dispersiyasi (±5%) + **MFCC ovoz izi** (masofa ≤ 1.5, aks holda boshqa personaj). Bir nechta teng nomzod yoki moslik yo'q → yangi personaj + `needs_review`; nutq < 2 s yoki ishonch < 0.35 → `speaker_uncertain`. Noto'g'ri birlashtirishdan ko'ra ajratib qo'yish afzal.
**Cheklov:** bu neyron embedding emas; ajratish zaif (TEST_REPORT_V6_7). Jins — ovoz xususiyatlariga asoslangan taxmin.
Admin buyruqlari: `/characters <serial>`, `/charname c<ID> Nom`, `/charvoice c<ID> provayder:ovoz` (admin tasdig'i, avtomatik o'zgarmaydi), `/charapprove`, `/charlock c<ID> [off]` (profil/ovoz qulfi), `/charmerge c<A> c<B>`, `/charsplit c<ID>`, `/charhist c<ID>` (ko'rinishlar va ovoz o'zgarishlari).
Jadvallar: `characters` (+ `speaker_embedding`, `admin_locked`, `speaker_uncertain`, `voice_settings`), `character_appearances`, `character_voice_history`.
Video qabul qilish: `/project <papka>` → videolarni ketma-ket yuboring (nom/izohdan qism aniqlanadi; aniqlanmasa ❓ `episode_unconfirmed`, `/epset <id> <qism>`; `/intake` ro'yxat; `/project off`). Keyin `/import inbox://<papka> sid=<serial>`. Fayl hajmi Telegram bot limiti: 20 MB; kattasini volume `inbox/<papka>/` ga qo'ying.
