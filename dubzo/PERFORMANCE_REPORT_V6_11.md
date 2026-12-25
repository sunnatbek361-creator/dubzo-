# PERFORMANCE_REPORT_V6_11

## 0. Nima o'lchandi
**HAQIQIY audio** (foydalanuvchining 6 ta videosi, 35–133 s, yorliqsiz), faqat **audio-tahlil bosqichi** (VAD → segment F0/formant/embedding → spiker belgilash → jins verdikti → video profili). **STT, tarjima, TTS, tarmoq QO'SHILMAGAN** (kalit va tarmoq yo'q) — shuning uchun bu butun dublyaj vaqti EMAS. 10 va 50 videoli partiyalar shu 6 faylni **aylantirib** tuzilgan (kontent takrorlanadi; kesh o'chiq). Mashina: 2 yadro, 8 GB. Skript: `scripts/bench_v611.py`, xom natija: `reports_data/bench_v611.json`. Soxta/mock benchmark ishlatilmagan.

## 1. Natijalar (kesh o'chiq, sovuq)
| Videolar | Rejim | Devor vaqti | video/daq | s/video | CPU s | Maks RSS |
|---|---|---|---|---|---|---|
| 1 | ketma-ket (1 ishchi) | 0.49 s | 123 | 0.49 | 0.48 | 59 MB |
| 1 | thread-parallel | 0.67 s | 90 | 0.67 | 0.73 | 68 MB |
| 5 | ketma-ket | 3.64 s | 83 | 0.73 | 3.63 | 71 MB |
| 5 | thread-parallel | 5.85 s | 51 | 1.17 | 6.33 | 83 MB |
| 5 | 2 video bir vaqtda | 5.59 s | 54 | 1.12 | 6.07 | 91 MB |
| 10 | ketma-ket | 6.40 s | 94 | 0.64 | 6.38 | 71 MB |
| 10 | thread-parallel | 12.74 s | 47 | 1.27 | 13.82 | 83 MB |
| 10 | 2 video bir vaqtda | 12.64 s | 48 | 1.26 | 13.80 | 91 MB |
| 50 | ketma-ket | 31.04 s | 97 | 0.62 | 30.99 | 71 MB |
| 50 | thread-parallel | 53.36 s | 56 | 1.07 | 57.87 | 83 MB |
| 50 | 2 video bir vaqtda | 54.83 s | 55 | 1.10 | 60.44 | 98 MB |
(50 video ≈ 62.7 daqiqa audio.)

## 2. Kesh (10 video, bir xil audio qayta ishlanganda)
Sovuq 1.09 s/video → **issiq 0.006 s/video** (0.06 s / 10 video), barcha so'rov kesh urishi (`hit/hit`). Foyda: qayta urinish, boshqa TTS bilan qayta dublyaj, xatodan keyin tiklash. Yangi video uchun kesh yordam bermaydi.

## 3. Halol xulosalar
1. **Parallel tezlashtirmadi — SEKINLASHTIRDI** (thread-parallel 1.4–2.0× sekin, CPU 1.5–2.2× ko'p). Sabab (taxmin, profil bilan to'liq tasdiqlanmagan): segment tahlili ko'p kichik Python/numpy amallari, GIL va thread yuklamasi ustun. Shu sababli **standart `profile_workers=1`**; mexanizm (resurs nazorati bilan: yadro soni, bo'sh xotira, neyron backend → 1 ishchi) saqlangan va natijasi ketma-ket bilan bir xilligi testlangan. Ko'p yadroli mashinada/jarayon-parallelda **sinalmagan**.
2. **Tahlil arzon** (~0.6 s/video ≈ 1 daqiqa audioga 0.1 s) — STT/TTS yonida ahamiyatsiz; asosiy foyda tezlikdan emas, TO'G'RILIKdan (ovoz tahlili TTSdan oldin tugaydi).
3. Xotira: <100 MB (mfcc_stat). **Neyron backend xotira/vaqti O'LCHANMAGAN** (torch yo'q).
4. Haqiqiy STT/TTS bilan to'liq 1/5/10/50 video benchmark — **NOT DONE** (kalit va tarmoq yo'q). Mavjud v6.10 `PERFORMANCE_REPORT_V6_10.md` ham shu cheklovni saqlaydi.
5. ffmpeg audio ajratish (alohida o'lchandi): 0.4–1.4 s/fayl (35–133 s videolar).
