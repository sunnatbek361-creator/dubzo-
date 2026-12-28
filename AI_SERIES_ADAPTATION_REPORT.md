# AI_SERIES_ADAPTATION_REPORT — v6.14

## Siyosat
- Original ovozning emotsional/tembr o'zgarishi personaj almashishi deb hisoblanmaydi: moslashtirish faqat ovoz o'xshashligiga emas, ovozdan mustaqil dalilga (dialog konteksti, tarix, epizod qo'shniligi) tayanadi (v6.11 `CHAR_MATCH_POLICY=evidence`).
- Original ovoz dub ovoziga tenglashtirilmaydi (dub ovozi registrdan olinadi).
- Yangi serial → yangi registry; yangi epizod → o'sha serialning tasdiqlangan registry'si; shubhali moslik → UNCERTAIN va admin tasdig'i (v6.13 admin oqimi). Ovoz siljigan holatda ishonchli yangi personaj ham, ishonchli eski personaj ham deb e'lon qilinmaydi: MATCH yoki UNCERTAIN (vaqtinchalik, `link_hint` bilan).

## Testlar — PASS (SYNTHETIC)
F3 (original ovoz siljiydi, kontekst bir xil → character_id va dub_voice_id saqlanadi), F5 (serial bo'yicha registry), shuningdek v6.11 cross-video testlari. Sintetik ovozlar sinfi AI-serial ovozlarining haqiqiy o'zgaruvchanligini ifodalamaydi.

## Real
6 ta real video bir-biriga bog'liq serial emas va yorliqsiz → AI-serial moslashtirish aniqligi **NOT VERIFIED**. Yuz embeddingi (attachment 1) **qo'shilmadi**: bu muhitda yuz modeli/o'rnatish yo'q; yuz+lab spetsifikatsiyasi va uning 6 hisoboti **BAJARILMADI**.
