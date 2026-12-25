# GITHUB_CONNECTION_REPORT

- Repo: https://github.com/sunnatbek361-creator/dubzo- — **public**.
- Ulanish: anonim `git clone` (faqat o'qish; agent proxy GitHub o'qishga ruxsat beradi). Token so'ralmadi, chatga yozilmadi.
- Branch `main`, HEAD `aff585d "Upload Dubzo v6.11"`.
- **PUSH QILINMADI** (push uchun repo biriktirilmagan va ruxsat berilmagan; mavjud branchga push/force-push qilinmadi). Yangilanishlar zip orqali beriladi — o'zingiz push qilasiz.
- Maxfiylik skani (klon): faqat testlardagi soxta qiymatlar (`vlk_cccc…`, `gsk_dddd…`, `123456789:AAAA…`) mos keldi; `.env`, `.db`, `.mp4`, `.pyc` kuzatilmaydi.
- Klon (v6.11, 571 test) guruhli ishga tushirish: g1 186, g2 155, g4 62, g5 135 o'tdi; g3 pytest yig'ishda xato berdi: `conftest.py` yo'q → `config` import qilinganda `BOT_TOKEN` yo'qligidan SystemExit (`unittest discover` da yashirin). `BOT_TOKEN=1:x` bilan g3 33 test o'tdi. **Haqiqiy kamchilik topildi → v6.14 da `conftest.py` qo'shildi.**
- GitHub Actions: `.github/workflows/tests.yml` yozildi (py3.11/3.12 matritsa, ffmpeg, guruhli runner, JUnit artefakt, sirlarsiz). **Jonli ishga tushishi NOT VERIFIED** (push qilinmagan; Actions bu yerda ishlamaydi). YAML faqat mahalliy ko'zdan kechirilgan.
