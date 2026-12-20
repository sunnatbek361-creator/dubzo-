# ADAPTIVE_VOICE_REPORT (v6.11) — ADAPTIVE MULTI-VIDEO VOICE INTELLIGENCE

## 0. Qisqacha va halol holat
Tizim endi har video uchun alohida audio profil quradi, personajni eski tarix bilan **ovoz + ovozdan mustaqil tasdiq** bilan solishtiradi (MATCH / NEW / UNCERTAIN) va **dublyaj ovozini (DUB VOICE ID) manba ovozidan ajratib** saqlaydi. **Barcha aniqlik raqamlari SINTETIK**; haqiqiy yorliqli audio, haqiqiy AI-TTS ovozlari, neyron embedding, vizual dalil, haqiqiy STT/TTS benchmark — **bajarilmagan** (§5). Testlar: **571 OK, 18 skip** (v6.10: 527; yangi 44).

## 1. Audit (v6.10) — topilmalar
| # | Topilma | Sabab / dalil | Tuzatish |
|---|---|---|---|
| 1 | Tasdiqlangan (`auto_verified`) ovoz bog'lamasi jins ziddiyatida **avtomatik almashtirilardi** | `tts/manager.plan`: shart `b.source != "admin"` | `voicepick.is_confirmed` (admin/auto_verified/locked) — endi hech biri avtomatik almashtirilmaydi; test `ConfirmedVoiceKept` |
| 2 | Personajni faqat ovoz yaqinligi birlashtirardi (`_tight`) | sintetik: strict rejimda 3 noto'g'ri birlashtirish (CROSS_VIDEO §5) | `crossid` ko'p-dalil, standart `char_match_policy=evidence` |
| 3 | Personaj profili bitta agregat (F0/DF/emb) — ovozi o'zgargan personaj qayta tanilmasdi | kod | `source_profile.variants` (≤8) + admin `/charmerge` varianti ko'chiradi |
| 4 | Jins ovoz tanlashni ham, personaj moslashtirishni ham boshqarardi | kod | `gender_status` (manba) dub ovoz jinsidan ALOHIDA |
| 5 | Har video uchun profil saqlanmasdi, tahlil keshlanmasdi | kod | `videoprofile` + `video_profiles` jadvali + disk kesh |

## 2. Yangi oqim (har video)
1. **Audio tahlil**: segmentlar bo'yicha F0/formant/embedding (`videoprofile.analyze_segments`, kesh, resurs nazorati).
2. Tarjima (`translate_with_speakers`) — **tahlildan keyin**, lekin spiker belgilashdan OLDIN (tarjimon dialog kontekstidan spiker ID/jinsni qaytaradi; `assign_speakers` ularga tayanadi — tartibni o'zgartirish mavjud funksiyani buzardi; shuning uchun tarjima ovoz biriktirishdan oldin, tahlil esa tarjimadan oldin).
3. Spiker belgilash → **jins verdikti** (`videoprofile.verdicts_for`, kesh) → **video profili** (`videoprofile.build`: audio SNR/shovqin/balandlik/kliplash + spiker profillari + dialog konteksti) → `video_profiles` jadvaliga.
4. **Personaj solishtirish** (`characters.resolve` → `crossid.decide`) → MATCH/NEW/UNCERTAIN.
5. **Ovoz biriktirish** (`tts.manager.plan`): tasdiqlangan dub ovoz saqlanadi; UNCERTAIN/yangi personaj eski ovozni olmaydi.
6. TTS. Tahlil/solishtirish tugamaguncha TTS boshlanmaydi (kod tartibi testlangan: `OrderTests`).

## 3. Talablar bo'yicha holat
| Talab | Holat |
|---|---|
| Har video uchun mustaqil audio profil | **PASS** (kod + sintetik testlar; real videolarda faqat ishlashi/vaqti o'lchandi) |
| Diarizatsiya, embedding, MALE/FEMALE/UNCERTAIN | mavjud v6.10 mantiq saqlandi; neyron embedding **NOT TESTED**; real aniqlik **NOT VERIFIED** |
| Source speaker ID vs Dub voice ID ajratish | **PASS** (sintetik/unit) |
| MATCH / NEW / UNCERTAIN, ovoz-yolg'iz birlashtirmaslik | **PASS (sintetik)**; real **NOT VERIFIED** |
| Ovoz o'zgargan personaj | aniqlanadi faqat "ehtimol bir xil" (UNCERTAIN+hint) va admin tasdig'ida o'rganiladi — avtomatik emas (ataylab) |
| Vizual dalil | kancha bor (`visual=`), pipeline'ga ulanmagan — **NOT DONE** |
| 6 maydon (character_id, source_speaker_profile, gender_status, dub_voice_id, voice_lock, voice_assignment_source) | **PASS** (`dubvoice.record`, `/charwhy`) |
| Tasdiqlangan dub ovoz original o'zgarsa ham saqlanadi | **PASS** (unit, soxta provayder) |
| Tahlil tugamaguncha dublyaj boshlanmasin | **PASS** (kod tartibi) |
| Parallel tahlil, kesh, CPU/RAM nazorat | kesh **PASS** (issiq 0.006 s vs 0.6 s/video); parallel mexanizm bor, lekin 2 yadroda **sekinroq** (standart 1); RAM/CPU nazorat testlangan (soxta resurs) |
| 1/5/10/50 real benchmark | tahlil bosqichi uchun **real audio**da bajarildi; to'liq pipeline (STT/TTS) **NOT DONE** |
| Testlar: bir personaj/turli ovoz; o'xshash ovoz; bir jins; noodatiy registr; AI-ovoz; turli til; shovqin/overlap; ko'p epizod | barchasi **SINTETIK**; "AI ovozlar" = tekis-F0 sintetik (haqiqiy AI-TTS EMAS) |
| Mavjud funksiyalar buzilmadi | 527 eski test o'tadi; **7 eski test** (v6.6–v6.10 ovoz-asosli moslik) endi aniq `char_match_policy=strict` o'rnatadi — standart xatti-harakat atayin o'zgardi |

## 4. Standart xatti-harakat o'zgarishi (e'tibor bering)
- `char_match_policy` standarti `strict` → **`evidence`**: ovozi o'xshash, lekin kontekst/tarix tasdig'i yo'q personaj **birlashtirilmaydi** (UNCERTAIN, vaqtinchalik). Natija: **bo'linish ko'payishi mumkin** (sintetik: 4 haqiqiy personajga 12–21 id). Eski xatti-harakat: `CHAR_MATCH_POLICY=strict`.
- Tasdiqlangan dub ovoz endi jins ziddiyatida ham o'zgarmaydi (xato tasniflangan bo'lsa admin `/charvoice`/`/charlock off` bilan tuzatadi).
- `profile_workers=1` (parallel o'lchovda sekinroq).

## 5. Bajarilmagan / tekshirilmagan
Real yorliqli audioda jins va identifikatsiya aniqligi; haqiqiy AI-TTS ovozlari; neyron speaker embedding (torch, og'irliklar litsenziyasi tekshirilmagan) va uni personaj masofasiga ulash; vizual (yuz/lab) dalil; kross-yozuv ismlarning transliteratsiyasi faqat oddiy kirill→lotin jadvali; STT/TTS bilan to'liq pipeline benchmark; haqiqiy >20 MB Telegram sinovi; PostgreSQL/alohida worker.
