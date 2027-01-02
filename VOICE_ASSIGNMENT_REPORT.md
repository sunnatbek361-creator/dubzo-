# VOICE_ASSIGNMENT_REPORT (v6.23)

## Tayinlash tartibi
1. `characters.resolve` → personaj `c<id>` (yoki NEEDS_REVIEW/UNKNOWN: yangi vaqtinchalik personaj, **boshqa personaj ovozi berilmaydi**).
2. Birinchi marta: `TTSManager.plan` jinsga mos nomzod tanlaydi (barqaror hash: bir xil kalit → bir xil ovoz), band ovozlardan qochadi (`avoid`) — bir epizodda ikki personajga bir ovoz berilmaydi (test).
3. Bog'lama manbasi: `admin` > `locked` > `auto_verified` > `provisional`/`auto`. Tasdiqlanmagan (`pending`) personaj ham bir ovozda qoladi, lekin `provisional`.
4. Keyingi epizodlar: personaj MATCH bo'lsa — saqlangan ovoz qayta ishlatiladi; UNCERTAIN bo'lsa — yangi vaqtinchalik personaj (eski ovoz berilmaydi).
5. Serial bazalari ajratilgan: `series_id` + scope; bir xil ovoz/kontekst bo'lsa ham boshqa serial personajiga aralashmaydi (test).

## Jins qoidasi
Jins faqat birlashtirish uchun **dalil emas**: bir jinsdagi ikki personaj alohida qoladi; erkak/ayol ovozi aralashmaydi (gendered bog'lama uchun zaxira faqat shu jinsda). Admin jinsi eski avtomatik bog'lamadan ustun (v6.22), doimiy personajda faqat ochiq admin qarori ovozni almashtiradi.

## Hisobot/audit
`charprofile.profile(cid)['history']` va `voice_history`; admin `/characters` mavjud buyruqlari saqlandi (approve/merge/lock/split/rename).

## NOT VERIFIED
Haqiqiy audioda to'g'ri personajga tayinlash aniqligi; neyron embedding; yuz/lab-sinxron; real STT/TTS.
