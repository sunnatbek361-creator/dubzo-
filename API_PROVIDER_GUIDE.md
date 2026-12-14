# API_PROVIDER_GUIDE (v6.7)

Ikki qatlam bor — farqiga e'tibor bering.

## 1. Mavjud kalit-halqalar (jonli yo'l, o'zgarmagan)
Gemini (1=tarjimon, 2=muharrir), Groq, VoiceLab, ElevenLabs, Gapi kalitlari `/importkeys` yoki `/setkey` bilan kiritiladi (xabar bot tomonidan o'chiriladi).
**Kalit soniga sun'iy limit yo'q:** har bir xizmat uchun standart 100 tagacha (`GAPI_API_TOKEN_1..100`, …); oshirish uchun Railway o'zgaruvchisi `MAX_KEYS_PER_SERVICE` (5–1000). Eski chegara 10 edi.

## 2. Provayder registry + router (yangi, `providers.py`)
Yangi provayderlar (transcription / translation / tts / speaker / metadata) uchun. Hozircha mavjud chaqiruvlarga **ulanmagan**.
Admin buyruqlari:
- `/provadd <tur> <nom> [https-endpoint] [priority] [kvota/kun] [rate/min] [parallel]`
- `/provkey <nom> <KALIT> [yorliq]` — xabar o'chiriladi, kalit **Fernet bilan shifrlanib** saqlanadi
- `/providers` — holat (kalit qiymati ko'rsatilmaydi)
- `/provon|/provoff <nom yoki kalit_id>`, `/provprio <nom> <son>`, `/provdel <nom>`, `/provtest <nom>` (endpoint ochiqligi, kalitsiz, SSRF himoyali)
Router qoidalari: priority → kvota/rate/parallel tekshiruvi → 429: kutib qayta urinish, so'ng keyingi kalit/provayder → 5xx/timeout: fallback va 3 ketma-ket xatodan keyin circuit breaker (30 s, ikki baravar oshib 15 daqiqagacha) → 401/403: kalit avtomatik o'chadi.
Shifrlash kaliti: `DUBZO_MASTER_KEY` (tavsiya) yoki `BOT_TOKEN`. **BOT_TOKEN almashsa va DUBZO_MASTER_KEY o'rnatilmagan bo'lsa, saqlangan provayder kalitlari ochilmaydi** — shuning uchun `DUBZO_MASTER_KEY` ni bir marta o'rnating.
Haqiqiy parallel tezlik har bir xizmatning o'z limitlariga bog'liq: ko'p kalit tezlikni kafolatlamaydi.
