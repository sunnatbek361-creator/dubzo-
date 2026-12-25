# TTS_EMOTION_QUALITY_REPORT — v6.14

## Provayder imkoniyatlari (kodda `emotion_tts.CAPS`)
| provayder | emotsiya boshqaruvi | holat |
|---|---|---|
| Edge | qator rate + pitch | qo'llanadi (mock bilan sinalgan) |
| ElevenLabs | voice_settings stability/style | qo'llanadi (mock HTTP bilan sinalgan, jonli emas) |
| VoiceLab | faqat speed (sig'dirish uchun) | emotsiya QO'LLANMAYDI |
| Gapi | uslub akkaunt darajasida | emotsiya QO'LLANMAYDI |
Pauza/urg'u: matn o'zgartirilmaydi, mavjud tinish belgilari saqlanadi; alohida pauza/urg'u boshqaruvi YO'Q. SSML uslubi (Edge) qo'llanmaydi.

## Sinov
Parametr ko'rsatish/chegaralar testlari o'tdi (PASS MOCK). **Jonli TTS chaqiruvi va tinglash NOT VERIFIED** — emotsiyali ovoz tabiiy eshitilishi, chegaralar (±12 %, ±8 Hz, stability/style deltalari) taxminiy va kalibrlanmagan. Bitta voice_id har doim bir xil sifat kafolatlamaydi.
Standart `emotion_mode=detect` — TTS ga ta'sir qilmaydi; `apply` ni admin yoqadi.
