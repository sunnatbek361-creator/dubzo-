# v6.11 qo'shimcha (ovoz barqarorligi)
**Muammo → sabab → dalil → tuzatish → test → natija → tekshirilmagan**
1. *Tasdiqlangan dub ovoz original ovoz o'zgarganda almashib ketardi.* Sabab: `plan` da `b.source != "admin"` sharti, `auto_verified` ham qayta bog'lanardi. Dalil: kod; v6.11 testi avval FAIL bo'ladigan holat. Tuzatish: `voicepick.is_confirmed` (admin/auto_verified/locked) hech qachon avtomatik almashtirilmaydi; tasdiqlanmagan `auto` oldingidek qayta bog'lanadi. Test: `ConfirmedVoiceKept` (4). Natija: PASS (soxta provayder). Tekshirilmagan: haqiqiy provayderlar.
2. *voice_lock.* `dubvoice.set_lock`/`/charlock`: bog'lama manbasi `locked`; ochilganda `auto`. Admin bog'lamasi pasaytirilmaydi. Test: `LockAndRecord` (5). PASS.
3. *Yangi/UNCERTAIN personaj eski ovozni olmaydi* (`cross_video_policy=strict`); ixtiyoriy `inherit_probable` faqat `provisional` (tasdiqlanmagan) ovoz beradi. PASS (unit).
4. *Ko'p epizodli barqarorlik (SINTETIK):* noto'g'ri birlashtirish 0 (v6.10: 3), lekin personajlar bo'linishi katta (4 haqiqiy → 12–21 id), shu sababli bir haqiqiy personaj turli epizodlarda **turli dub ovoz** olishi mumkin, admin `/charmerge` qilmaguncha. Tafsilot: `CROSS_VIDEO_IDENTITY_REPORT.md §5`. **Per-personaj ovoz barqarorligi haqiqiy epizodlarda O'LCHANMAGAN.**
5. 6 maydon (`character_id, source_speaker_profile, gender_status, dub_voice_id, voice_lock, voice_assignment_source`) `dubvoice.record` va `/charwhy` da.

---

# VOICE_CONSISTENCY_REPORT (v6.10)

**Eslatma:** barcha o'lchovlar SINTETIK va soxta provayder (`TTSManager.plan`, soxta ovoz ro'yxati) bilan; haqiqiy TTS chiqishi (Edge/ElevenLabs/VoiceLab/Gapi) bu muhitda sinalmagan. `reports_data/consistency_eval_v610.json`, `scripts/eval_consistency_v610.py` (6 qism, 6 sintetik personaj, shu jumladan o'xshash juftlik).

## 1. Ovoz tanlash alohida modul (`voicepick.py`)
Tasnif (`gendercls`) faqat verdict beradi; qaysi ovoz toifasi — `voicepick`: male/female → [shu jins, neytral], **qarama-qarshi jins hech qachon**; uncertain → faqat neytral (`tts_uncertain_policy=neutral_only`), neytral ovoz bo'lmasa qator dublyaj qilinmaydi va hisobotda "UNCERTAIN" yoziladi; admin bog'lamasi verdictdan ustun; tasdiqlangan bog'lama (`admin`, `auto_verified`) avtomatik almashtirilmaydi, zaxira faqat bir xil jinsda; `allow_any` — admin ixtiyoriy xavfi.

## 2. Muammo: vaqtinchalik personaj har qismda ovoz almashtirardi
1. **Sabab:** dalil kam (pending) personaj bog'lamasi saqlanmasdi → har qismda aylanma tanlov.
2. **Dalil:** sintetik o'lchov (tuzatishdan oldin): 16 idning 3 tasi bir necha ovozda (`edge:v_neutral0/1/2` almashgan).
3. **Tuzatish:** `tts/manager.plan` — pending personaj ham `provisional` bog'lama bilan saqlanadi (**tasdiqlanmagan**, `is_confirmed=False`); ishonchli verdict zid kelsa yoki tasdiqlansa qayta bog'lanadi.
4. **Test:** `test_v610_pipeline::test_pending_character_binding_is_provisional_never_confirmed`, `::test_pending_character_keeps_same_voice_next_episode`, mavjud bog'lama testlari (admin/tasdiqlangan/zaxira).
5. **Natija:** PASS; sintetikda `cids_with_more_than_one_voice = 0` (oldin 3), `cids_without_voice_in_some_episode = 0`.
6. **Tekshirilmagan:** real provayderlarda (akkaunt/limit holatida zaxiraga o'tish) xatti-harakat.

## 3. Personaj darajasidagi barqarorlik — TO'LIQ EMAS
Id bo'yicha ovoz barqaror (0/16 id ko'p ovozli), lekin **haqiqiy personaj bo'yicha** emas: tor birlashtirish tufayli bir haqiqiy personaj bir necha id olgan (6 personajdan faqat 1 tasi 6 qismda yagona id; masalan M1 → 3 id, ovozlari `male0`, `neutral0`, `neutral0`). Ya'ni "bir personaj = bir ovoz epizodlar bo'ylab" sharti sintetikda **faqat admin birlashtirgandan keyin** bajariladi. Sabab: neyron embedding yo'q + zero-guess (noto'g'ri birlashtirishdan ko'ra bo'lish). Real kinoda NOT MEASURED.

## 4. TTS natijasini tekshirish va oldingi ovoz bilan solishtirish (`voicecheck.py`)
Har personaj uchun TTS klipining F0/tembr/MFCC izi "etalon"ga (ovoz + personaj kaliti bo'yicha, DBda) solishtiriladi; jins mosligi (ovoz jinsi vs klip F0), ovoz almashgani va iz siljishi haqida **faqat ogohlantirish** (dublyajni to'xtatmaydi; `tts_verify=0` o'chiradi). Natija `last_tts_verify` sozlamasida. Sintetik: bir xil ovoz yolg'on ogohlantirish 1/9, boshqa ovoz aniqlandi 3/3 (kichik tanlama). Real TTS bilan NOT VERIFIED.

## 5. Aniq cheklovlar
- `provisional` → tasdiqlangan holatga o'tish avtomatik faqat ishonchli verdictli bo'lganda (test bilan qamrab olingan).
- Voice settings/clone tuzatishlari (ElevenLabs) o'zgarmagan.
