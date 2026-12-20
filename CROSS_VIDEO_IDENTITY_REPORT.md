# CROSS_VIDEO_IDENTITY_REPORT (v6.11) — SOURCE SPEAKER ID

## 0. Eng muhim ogohlantirish
**Barcha son quyida SINTETIK** (`synthvoice.py` audio + `synthscenes.py` shablon dialog). Haqiqiy serial/AI-video, yorliqli ovoz yoki haqiqiy dialog bilan identifikatsiya aniqligi **O'LCHANMAGAN (NOT VERIFIED)**. Dialog shablonda personajga xos so'zlar/ismlar bila turib qo'yilgan — kontekst dalilining real dunyodagi foydasi noma'lum. Faol embedding — `mfcc_stat` (neyron EMAS); neyron yo'l (`speechbrain_ecapa`) yozilgan, lekin torch yo'qligi sababli **NOT TESTED** va personaj moslashtirishga (masofa funksiyasi) ulanmagan (**NOT DONE**).

## 1. Ikki identifikator
| | Nima | Qayerda |
|---|---|---|
| A. SOURCE SPEAKER ID | original videoda kim gapiradi: `character_id` + har video uchun variant (F0, formant, embedding, jins verdikti, kontekst) | `characters.source_profile` (JSON), `character_appearances` (video_key, decision, evidence) |
| B. DUB VOICE ID | o'zbek dublyajida shu personajga berilgan ovoz | `tts_voice_map` bog'lamasi + `characters.voice_id/provider`, `voice_lock`, `voice_assignment_source` (`dubvoice.py`) |
Original ovoz o'zgarsa A yangilanadi/yangi variant bo'ladi, B **o'zgarmaydi** (tasdiqlangan bo'lsa). Test: `tests/test_v611_dubvoice.py`.

## 2. Qaror qoidasi (`crossid.decide`)
Natija **MATCH | NEW | UNCERTAIN**.
- **MATCH** uchun hammasi shart: (a) ovoz darvozalari (F0 ±12 %, formant ±5 %, embedding ≤ chegara) va ovoz bali ≥ 0.70 (neyron backend: 0.55); (b) ovozdan **mustaqil** tasdiq ≥ 0.5: dialog konteksti (murojaat ismlari, leksika, birga gaplashuvchilar, vizual id — ulangan bo'lsa) YOKI personaj tarixi (≥2 tasdiqlangan ko'rinish) × epizod qo'shniligi; (c) nutq ≥ 3 s va audio sifati yetarli; (d) ikkinchi nomzoddan ≥ 0.12 ball ustun; (e) faqat tarix tasdiqlasa va ovozi o'xshash boshqa personaj ham bo'lsa — birlashtirilmaydi.
- Kontekst dalili **farqlovchi** bo'lishi shart (`_discriminate`): hamma nomzodga teng o'xshash dalil tasdiq emas. Leksika shovqinli deb qattiqroq (≥40 so'z, farq ≥0.35). Turli yozuvda (lotin/kirill) leksika solishtirilmaydi; ismlar kirilldan lotinga normallanadi.
- **UNCERTAIN**: dalil kam/sifat past; faqat ovoz o'xshash; ovoz mos emas-u kontekst kuchli ("ovoz o'zgargan bo'lishi mumkin"); teng nomzodlar. Vaqtinchalik personaj yaratiladi (`speaker_uncertain=1`, `link_hint` = ehtimol bir xil personaj). **Eski dub ovozi berilmaydi** (`cross_video_policy=strict`).
- **NEW**: yetarli dalil bor va hech bir personaj ovoz ham, kontekst ham bo'yicha mos emas.
- Jins verdikti nomuvofiqligi (erkak personaj ayol registrida) rad sababi **emas**.
- Admin `/charsuggest <serial>` juftliklarni ko'rsatadi; `/charmerge` tasdiqlaganda manba personajning ovoz varianti va konteksti maqsadga o'tadi — ovozi o'zgargan personaj keyingi videoda taniladi (test: `AdminFlowTests`). `/charwhy c<ID>` dalillarni ko'rsatadi.

## 3. Ovoz bali taqsimoti (SINTETIK, mfcc_stat, n=14 juftlik/jins) — `reports_data/voice_scores_v611.json`
| | bir xil aktyor (boshqa sahna) | boshqa aktyor, bir jins | o'xshash aktyor (1.5 yarim ton, 3 %) |
|---|---|---|---|
| erkak, o'rtacha ball | 0.80 | 0.55 | 0.56 |
| ayol, o'rtacha ball | 0.74 | 0.30 | 0.43 |
| erkak, chegara 0.70 dan o'tish | 79 % | 7 % | 7 % |
| ayol, chegara 0.70 dan o'tish | 50 % | 7 % | 0 % |
| erkak, chegara 0.50 dan o'tish | 86 % | 29 % | 50 % |
**Xulosa:** ovoz YOLG'IZ ishonchli ajratmaydi (0.50 da o'xshash ovozning yarmi o'tadi) — shu sabab mustaqil tasdiq talab qilinadi. 0.70 chegarada bir xil aktyorning 21–50 % i ovoz bosqichida o'tmaydi (UNCERTAIN). n kichik — ishonch oralig'i keng.

## 4. Stsenariylar (SINTETIK) — `reports_data/crossid_eval_v611.json`, seed 5000, har stsenariy 10 juftlik
Har juftlik = 1-video (personajlar yaratiladi) + 2-video. Son = personaj ko'rinishlari.
| Stsenariy | MATCH to'g'ri | MATCH NOTO'G'RI | UNCERTAIN (hint to'g'ri) | UNCERTAIN (hint boshqa/yo'q) | NEW |
|---|---|---|---|---|---|
| A. Bir personaj, boshqa aktyor ovozi (±5 yarim ton) | 0 | **0** | 29 | 1 | 0 |
| B. Boshqa personaj, o'xshash ovoz (X yo'q, o'xshash Y bor) | 7 (ayol, to'g'ri) | **0** (Y→X birlashmadi) | 3 + 8 (Y "ehtimol X" deb belgilandi, birlashtirilmadi) | 2 | 0 |
| C. Bir jinsli 3 erkak personaj | 25/30 | **0** | 4 | 1 | 0 |
| D. Noodatiy registr (erkak F0 150–175, ayol 165–185) | 25/30 | **0** | 5 | 0 | 0 |
| E. "AI-o'xshash" tekis F0 ovozlar (sintetik, haqiqiy AI-TTS EMAS) | 24/30 | **0** | 6 | 0 | 0 |
| F1. Til uz→en (bir yozuv) | 18/30 | **0** | 12 | 0 | 0 |
| F2. Til uz→ru (lotin→kirill) | 18/30 | **0** | 12 | 0 | 0 |
| G1. 2-video juda shovqinli | 0/30 | **0** | 28 | 2 | 0 |
| G2. Overlap (ikki ovoz qo'shilgan) | 11/30 | **0** | 19 | 0 | 0 |
| I. Dialog konteksti YO'Q | 0/30 | **0** | 29 | 1 | 0 |
**Noto'g'ri MATCH: 0 / 290 ko'rinish** (10 stsenariy × 10 juftlik). Muhim: 2-video noto'g'ri-MATCH ni topgan avvalgi seed (1004, stsenariy I) asosida leksika dalili qattiqlashtirildi; shu seedlar bo'yicha qayta o'lchandi (N=20, 0/60), seed 5000 esa **sozlashda ishlatilmagan** (held-out), lekin u ham sintetik.

## 5. Ko'p epizodli tarix (4 haqiqiy personaj, 6 epizod, 5 juftlik) — SINTETIK
| Siyosat | 2–6-epizodda to'g'ri id | noto'g'ri birlashtirish | boshqa (yangi) id | yaratilgan personajlar (haqiqiy=4) |
|---|---|---|---|---|
| `evidence` (v6.11) | 32/100 | **0** | 68 | 21, 12, 20, 19, 15 |
| `strict` (v6.10) | 37/100 | **3** | 60 | 13, 17, 15, 15, 15 |
**Halol xulosa:** v6.11 noto'g'ri birlashtirishni yo'q qiladi (0 vs 3), lekin **personajlar bo'linib ketishi** (4 o'rniga 12–21 id) ikkala siyosatda katta; v6.11 to'g'ri-id ulushini oshirmadi (32 % vs 37 %). Bu "birlashtirma, agar ishonching komil bo'lmasa" tamoyilining narxi. Kamaytirish yo'llari: admin `/charsuggest`+`/charmerge`; neyron embedding (**NOT TESTED/NOT DONE**); haqiqiy uzun dialog kontekstida natija boshqacha bo'lishi mumkin (o'lchanmagan). Vaqtincha ovoz barqarorligi uchun ixtiyoriy `cross_video_policy=inherit_probable` (tasdiqlanmagan ovoz meros).

## 6. Muammo/dalil/tuzatish/test/natija/tekshirilmagan
1. **Faqat ovoz bilan birlashtirish.** Sabab: v6.10 `_tight` ovoz-only. Dalil: §3 (o'xshash ovoz 0.50 da 50 % o'tadi), §5 (3 noto'g'ri birlashtirish). Tuzatish: `crossid` ko'p-dalil. Test: `test_v611_crossid.py` (18). Natija: PASS (sintetik). Tekshirilmagan: real ma'lumot.
2. **Ovozi o'zgargan personaj.** Tuzatish: variantlar tarixi + `link_hint` + admin tasdig'i. Test: `test_merge_adds_variant...`, A stsenariy. Natija: PASS (sintetik); avtomatik tanib olish YO'Q (bu ataylab: UNCERTAIN).
3. **Vizual dalil:** `crossid.decide(visual=...)` kancasi + test yo'q-real; pipeline'ga ULANMAGAN (`activespeaker`, cv2/mediapipe yo'q) — **NOT DONE**.
4. **Real yorliqli ma'lumot, neyron diarizatsiya, real AI-TTS ovozlari bilan test** — **NOT DONE / NOT VERIFIED**.
