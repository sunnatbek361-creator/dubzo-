# ADMIN_REVIEW_REPORT — v6.13

SINTETIK testlar (haqiqiy `cloud_dub.dub` + `adminreview` + SQLite; STT/TTS soxta). **Telegram qatlami (`adminreview_bot.py`, aiogram) bu muhitda ISHGA TUSHIRILMAGAN** — aiogram o'rnatilmagan; tugma mantiqi `adminreview_ui.py` orqali aiogramsiz sinalgan.

## Oqim
1. Jins klassifikatori `UNCERTAIN` (zero-guess) → `dub()` shu spikerning audio parchalarini (`pick_samples`: overlapsiz, uzunroq) kesadi → `adminreview.request_review` (idempotent) → job `WAITING_ADMIN_REVIEW` (`WaitingAdminReview` → `jobqueue.finish`: xato EMAS, urinish hisoblanmaydi, manba saqlanadi).
2. **Boshqa spikerlar to'xtatilmaydi:** ularning TTS i yaratiladi (testda M1 3/3 dubbed, F1 3/3 `waiting_admin`); UNCERTAIN spiker TTS ga yuborilmaydi — erkak/ayol ovozi avtomatik tanlanmaydi.
3. Admin xabari: Loyiha · Video · Epizod · Spiker · Segment vaqti · matn; tugmalar: ♂ Erkak · ♀ Ayol · ⚪ Aniqlanmadi · 🔁 Qayta tinglash · ⏭ Keyingi parcha (`keyboard_spec`).
4. Qaror (`decide`) saqlanadi: project_id, video_id, episode_id, speaker_id, segment_id, gender, admin_id, decision_timestamp, voice_id (+ review_id, note, active/superseded_by). Hamma qarorlar jadvalda saqlanadi (audit).
5. Hamma tekshiruvlar hal bo'lgach `jobqueue.release` jobni navbatga qaytaradi (STT/tarjima checkpointdan). Til noaniq segmentlar (`UNCERTAIN_LANGUAGE`) uchun ham xuddi shunday (til tugmalari yoki "🚫 Dublyajsiz qoldir").

## Qarorni o'zgartirish / bekor qilish / boshqa personajga noto'g'ri qo'llamaslik
- `change` — yangi yozuv, eskisi tarixda (faol faqat bittasi); `revoke` — spiker yana UNCERTAIN, keyingi ishda qayta so'raladi.
- Qaror (video_id, spiker yorlig'i) bo'yicha; qaror qilingan segment hozir BOSHQA spikerga tegishli bo'lsa (yorliqlar siljigan) — qo'llanmaydi. Boshqa video / boshqa yorliqqa o'tmaydi.
- Personaj (c<id>) bo'yicha epizodlararo qo'llash (`gender_for_char`) faqat personaj tasdiqlangan bo'lganda.

## Javob bermasa
`admin_review_timeout_h` (24 s; 0 = cheksiz). Jins → `unknown` qarori (admin_id=0, note=timeout) = NEYTRAL ovoz siyosati (erkak/ayol tanlanmaydi); til → `expired`, job `quality_review`da qoladi (taxmin yo'q).

## Testlar (tests/test_v613_admin.py 9 ta + test_v613_resilience.py 4 ta; hammasi PASS, SINTETIK)
UNCERTAIN → kutadi, boshqalar bloklanmaydi, taxmin yo'q · tugmalar/caption/⏭ · qaror → davom → hammasi dubbed + maydonlar saqlangan · ⚪ qayta so'ralmaydi · xato qarorni o'zgartirish/bekor qilish (audit, qayta so'rash) · boshqa video/personajga qo'llanmaslik · timeout (neytral/cheksiz) · noaniq til → skip hisobga olinadi · ikki job mustaqil · WAITING job restartdan keyin ham saqlanadi va `release` idempotent · manba yo'qolsa aniq `failed`.

## Real sinovdan o'tmagan / bajarilmagan
- Telegram inline tugmalar va audio yuborish (aiogram) — NOT VERIFIED.
- Parallel (bir vaqtda) `dub()` — harness `mock.patch` jarayon bo'yicha umumiy, shu sabab ikki `dub()` ni bir vaqtda yurgizmadim; faqat ikki job holati mustaqilligi sinalgan.
- Personaj (c<id>) bo'yicha epizodlararo jins qarori — mantiq mavjud, v6.13 da alohida E2E testi yozilmagan.
