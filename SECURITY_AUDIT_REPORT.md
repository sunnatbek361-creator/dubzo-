# SECURITY_AUDIT_REPORT (v6.23)

Usul: (1) `api.py` dagi barcha 58 marshrut AST bilan avtomatik skanerlandi (`tests/test_v623_security.py::RouteScan`); (2) har bir `/admin` marshruti oddiy foydalanuvchi, premium, bo'sh/buzilgan/soxta-admin-ID initData bilan chaqirildi; (3) xavfli fayl/URL matritsasi; (4) qo'lda kod ko'rib chiqish. Hammasi **lokal** (xotiradagi DB, stub fastapi). Haqiqiy HTTP qatlami, haqiqiy Telegram, haqiqiy DNS-rebinding/yt-dlp/ffmpeg hujumlari **TEKSHIRILMAGAN**.

## Topilmalar va tuzatishlar
| # | Topilma | Daraja | Holat |
|---|---|---|---|
| 1 | `secure.safe_filename("--exec=x")` nomni `-` bilan boshlab qoldirardi (buyruq opsiyasi sifatida talqin qilinishi mumkin) | O'rta | **Tuzatildi** (`lstrip("-. ")`), test bor |
| 2 | Xom reklama HTML (`ad_raw_html=1` admin opt-in) serverda sanitizatsiyasiz saqlanardi (`<script>`, `onerror`) | O'rta (faqat admin yoqsa) | **Tuzatildi**: `ads.sanitize_html` oq ro'yxat (faqat xavfsiz teglar, https havola/rasm), mijozda skriptsiz `sandbox=""` iframe ikkinchi qatlam |
| 3 | `ad_event` sirt nomini 12 belgiga kesardi → yangi joy statistikasi (`pl_home_bottom` …) buzilardi | Past (funksional) | **Tuzatildi**; o'chiq joy/global o'chirilgan bo'lsa hisoblanmaydi |
| 4 | `play_dub` `body["id"]` yo'q/noto'g'ri bo'lsa 500 | Past | **Tuzatildi** (400) |
| 5 | `GET /api/config` autentifikatsiyasiz (Adsgram block ID, plan narxlari) | Past | Ataylab ommaviy (Mini App obunadan oldin ham kerak); sirlar yo'q — test bor |

Kritik/yuqori xavfli ochiq muammo **topilmadi** (shu skaner va testlar doirasida).

## Tekshirilgan nazorat
- **initData HMAC** serverda (`api.auth`), `initDataUnsafe` faqat Mini App interfeys tili uchun (autentifikatsiyada emas; server kodida umuman yo'q). Eskirgan/kelajak/bot/soxta hash rad (v6.21 testlari ham).
- **Admin** har `/admin` marshrutida `admin_auth` **birinchi** chaqiruv; 25+ marshrut × 5 kirish turi rad etildi; admin amallari `audit_log` ga yoziladi.
- **IDOR**: `dub_rename/delete/play_dub` faqat egasi yoki admin; boshqa foydalanuvchi 403/404, ma'lumot o'zgarmaydi. Premium faqat serverdan (`db.is_premium`), mijoz bayrog'iga ishonilmaydi.
- **Auth-siz marshrutlar** faqat 8 ta (webhook — maxfiy yo'l + secret header `compare_digest`; imzolangan token marshrutlari; health; config; poster) — ro'yxat testda qotirilgan, yangi ochiq marshrut qo'shilsa test yiqiladi.
- **SSRF/URL**: `netsafe.check_url` (ichki IP, sonli/hex IP, IPv6, userinfo, port, redirect zanjiri) 25 ta hujum varianti rad etildi. **YouTube/yt-dlp**: faqat 11 belgili ID'dan qayta qurilgan kanonik URL, `noplaylist`, `ignoreconfig`, cookie/proksi/geo-bypass yo'q; `--exec=` kabi kiritmalar ID'ga aylanmaydi.
- **Fayl yuklash**: haqiqiy bayt imzosi (`sniff_media`): exe/elf/html/php/zip/pdf/sh/svg/gz "video.mp4" sifatida rad; MIME mos kelmasa rad.
- **Buyruq in'ektsiyasi**: butun kod bazasida `shell=True`/`os.system`/`os.popen` yo'q (test); subprocess argv ro'yxati bilan.
- **XSS**: reklama matn/sarlavha `esc()`, html reklama sandbox iframe + server sanitizer; brauzer testida `<img onerror>`/`<script>` bajarilmadi; `javascript:` havola ochilmadi.
- **SQLi**: parametrli so'rovlar; reklama/ID maydonlari regex bilan cheklangan (test: `'; DROP TABLE` id rad).
- **CSRF**: Mini App `X-Init-Data` sarlavhasi (cookie emas) — brauzer avtomatik jo'natmaydi.
- **Limitlar**: `secure.limiter`, ad_event/clog tezlik chegarasi, navbat ish dublikati (`jobqueue` jkey), ishchilar soni chegaralangan.
- **Sirlar**: kalit faqat env/`keystore` (shifrlangan), loglarda `redact`; zip skaneri (regex) toza.
- **Zaxira/tiklash**: `db.restore_from`, `/backup`, `main.backup_db_loop`; reklama sozlamalari uchun alohida `ad_cfg_backups` (o'zgartirishdan oldin avtomatik). Vaqtinchalik fayllar: `ytdl.cleanup_stale`, `_cleanup_old_parts` (test: faqat eskirganlar o'chadi).

## Qolgan cheklovlar (HALOL)
- Haqiqiy tarmoq/HTTP qatlami va Telegram bilan end-to-end pentest o'tkazilmagan.
- Telegram `initData` `auth_date` oynasi sozlamaga bog'liq (replay oynasi mavjud, v6.21 da cheklangan).
- Reklama provayderlari (Adsgram SDK) uchinchi tomon JS: CSP orqali cheklangan, lekin ularning ichki xulqi audit qilinmagan.

**Xulosa:** bu audit doirasida kritik ochiq zaiflik yo'q; ammo yuqoridagi "tekshirilmagan" qismlar sababli mutlaq kafolat berilmaydi.
