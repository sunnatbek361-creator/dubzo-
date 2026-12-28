# FINAL_AUDIO_QA_REPORT — v6.12 / v6.13

SINTETIK o'lchovlar (sof ton "nutq" + ton "musiqa"; real nutq EMAS) va alohida REAL video o'lchovi (REAL_VIDEO_BENCHMARK.md).

## Tartib (cloud_dub.dub)
`final_qa` MIKSDAN OLDIN (asl nutq hali o'chirilmagan) → hammasi hisobga olingan bo'lsagina `build_track_v2` + `mux` → `mixer.verify_output` (audio bor, A/V davomiylik farqi ≤0.30 s, har dublyaj oynasida energiya).

## Miks
- `build_track_v2`: klip o'z vaqt kodiga; ustma-ust (boshqa spiker) — qo'shiladi; bir spiker kechikishi cheklangan; yumshoq limiter.
- Nutq darvozasi (`speech_gate`, `speech_gate_db` −30): faqat dublyaj qilingan segmentlar oynasida asl nutq polosasi (100–4200 Hz) bostiriladi; past/yuqori polosa (musiqa) qisman saqlanadi; ±fade.
- Demucs (`USE_DEMUCS`) bo'lsa — eski yo'l ustuvor (o'zgarmagan).

## O'lchovlar (SINTETIK, tests/test_v612_dialogue.py)
| Ko'rsatkich | Natija |
|---|---|
| Asl nutq toni dublyaj oynasida | ≥18 dB bostirilgan (assert) |
| Dublyaj oynada eshitiladi | 300 Hz polosa > −40 dB (assert) |
| Musiqa (60 Hz, 6 kHz) oynadan tashqarida | faqat kutilgan o'zgarish (mono→stereo −3.01 dB + fon darajasi −1.51 dB; ±1 dB) |
| Dublyaj boshlanishi vs segment boshi | ±40 ms ichida (assert) |
| A/V davomiylik farqi | <0.1 s (assert) |
| Kumulyativ siljish (ustma-ust gaplar) | yo'q (assert) |

## REAL video (6 ta yorliqsiz namuna) — REAL_VIDEO_BENCHMARK.md ga qarang
Faqat darvoza va miks o'lchandi; dublyaj — sintetik ton.

## Bajarilmagan / cheklov
- Nutq chastotalari musiqa/effekt bilan ustma-ust bo'lsa darvoza ularni ham oynada bostiradi (polosa asosida, manba ajratish emas) — Demucs o'rnatilmagan.
- Subyektiv eshitish sifati o'lchanmagan. Clipping/titrash tekshiruvi — faqat qirqilish ulushi va jimlik (`validate_clip`).
