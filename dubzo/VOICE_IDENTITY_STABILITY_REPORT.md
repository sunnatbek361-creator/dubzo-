# VOICE_IDENTITY_STABILITY_REPORT — v6.14

## Qoida (kodda)
`dub_voice_id` — personajning doimiy maydoni (registry). Emotsiya faqat **qator parametrlari**ni (rate/pitch yoki ElevenLabs stability/style) cheklangan miqdorda siljitadi; `voice_id` hech qachon o'zgarmaydi. Chegaralar: tezlik ±12 %, pitch ±8 Hz (`emotion_max_rate`, `emotion_max_pitch`; 0–30 / 0–20 oralig'ida tekshiriladi), ishonch ≥0.5 bo'lmasa emotsiya qo'llanmaydi, ElevenLabs stability 0.25–0.75, style 0–0.6.

## Testlar (tests/test_v614_emotion.py) — PASS (SYNTHETIC/MOCK)
- F1 xursand + jahldor: bir `voice_id`, har xil bounded parametrlar.
- F2 pichirlash + baqirish: yangi voice_id yaratilmaydi.
- F4 bir jinsli ikki personaj: ikki xil dub ovozi saqlanadi, har birining o'z baseline'i/emotsiyasi.
- F5 turli seriallarda o'xshash ovozlar: registry serial bo'yicha ajratilgan, o'zaro bog'lanish yo'q.
- F6 10 epizod: `dub_voice_id` emotsiya o'zgarishiga qaramay barqaror (registry testi; real TTS emas).
- Chegaralar har emotsiya uchun bazaviy offset bilan ham buzilmaydi; ElevenLabs sukut qiymatlari emotsiyasiz oldingidek.

## Real sinov
Real TTS bilan **tinglash testi O'TKAZILMAGAN** (pullik/maxfiy kalitlar ishlatilmadi; Edge/ElevenLabs bu muhitda tarmoq cheklovi tufayli jonli chaqirilmadi). Shuning uchun "ovoz xarakteri saqlanadi" — faqat identifikator darajasida isbotlangan; eshitiladigan ovoz sifati NOT VERIFIED.
Muhim: bitta voice_id har safar bir xil eshitilishini provayder kafolatlamaydi (ayniqsa generativ modellarda).
