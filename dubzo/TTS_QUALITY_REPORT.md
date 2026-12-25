# TTS_QUALITY_REPORT — v6.13 (+v6.14 eslatma)

SINTETIK (soxta TTS). Subyektiv ovoz sifati va real provayder xulqi o'lchanmagan.

## Himoyalar (kodda, testlangan)
| Talab | Holat |
|---|---|
| Har personajga alohida dub_voice_id | `characters`/`dubvoice`/`tts.voices` bog'lamalari (v6.10–6.11); bir spikerning ovozi boshqasiga majburlanmaydi (testlar PASS) |
| Admin tasdiqlagan jins → mos ovoz | `apply_video_gender_decisions` verdictni `admin_confirmed` qiladi; ⚪ → neytral siyosat |
| Epizodlar orasida ovoz o'zgarmaydi | tasdiqlangan/qulflangan bog'lama avtomatik almashtirilmaydi (`test_v611_dubvoice`, `test_v614_emotion.F6` 10 epizod) |
| TTS xatosida retry + zaxira | TTS_COVERAGE_REPORT.md |
| Kesilgan/jim/qirqilgan klip | `mixer.validate_clip` (uzunlik, RMS, qirqilish ≤1%) — finalga kirmaydi |
| UNCERTAIN | admin tasdig'i yoki neytral ovoz; hech qachon taxmin qilingan jins |
| Sinxronlik | `build_track_v2` (kumulyativ siljish yo'q), `verify_output` |

## Bajarilmagan
- "Titrash" (jitter) va subyektiv tabiiylik avtomatik o'lchanmagan.
- Real TTS bilan klip sifati: NOT VERIFIED.
