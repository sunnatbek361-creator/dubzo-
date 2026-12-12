# Mini App tugmalari — STATIK tekshiruv jadvali (v6.0)

Tekshirilgan: har bir onclick/onchange ishlovchisi `index.html` da aniqlangan; har bir `api()` chaqiruvi `api.py` da mavjud endpointga mos (tests/test_v6_miniapp_static.py).

**Tekshirilmagan (qo'lda sinash kerak):** Android Chrome va Telegram WebView'da haqiqiy bosish, video player boshqaruvlari, to'liq ekran, reklama (Adsgram). Bu jadvaldagi «Test statusi» faqat statik tekshiruvni bildiradi.

| Tugma/ishlovchi | Kutilgan natija | Backend endpoint | Statik tekshiruv | Haqiqiy qurilmada |
|---|---|---|---|---|
| `$()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `addCat()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/category | ✅ o'tdi | ❓ sinalmagan |
| `addSer()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/series | ✅ o'tdi | ❓ sinalmagan |
| `admin()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `applyMode()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/mode | ✅ o'tdi | ❓ sinalmagan |
| `buy()` | ishlovchi chaqiriladi, xatoda xabar | /api/invoice, /api/me | ✅ o'tdi | ❓ sinalmagan |
| `cardPay()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `closePl()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `delAdFile()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/ads/file/ | ✅ o'tdi | ❓ sinalmagan |
| `delCat()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/category/{id} | ✅ o'tdi | ❓ sinalmagan |
| `delDub()` | ishlovchi chaqiriladi, xatoda xabar | /api/dubs/{id} | ✅ o'tdi | ❓ sinalmagan |
| `delEp()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/episode/{id} | ✅ o'tdi | ❓ sinalmagan |
| `delPoster()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/poster/{id} | ✅ o'tdi | ❓ sinalmagan |
| `delSer()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/series/{id} | ✅ o'tdi | ❓ sinalmagan |
| `doneReq()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/request_done, /api/config, /api/me | ✅ o'tdi | ❓ sinalmagan |
| `grantAdm()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/grant | ✅ o'tdi | ❓ sinalmagan |
| `home()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `nextEp()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `open_()` | ishlovchi chaqiriladi, xatoda xabar | /api/banners?pos=detail, /api/series/ | ✅ o'tdi | ❓ sinalmagan |
| `play()` | ishlovchi chaqiriladi, xatoda xabar | /api/ad_done, /api/play | ✅ o'tdi | ❓ sinalmagan |
| `playDub()` | ishlovchi chaqiriladi, xatoda xabar | /api/play_dub | ✅ o'tdi | ❓ sinalmagan |
| `premium()` | ishlovchi chaqiriladi, xatoda xabar | /api/card, /api/me, /api/ref | ✅ o'tdi | ❓ sinalmagan |
| `qaSync()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `quickAdd()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `renameDub()` | ishlovchi chaqiriladi, xatoda xabar | /api/dubs/{id}/rename | ✅ o'tdi | ❓ sinalmagan |
| `runBackup()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/backup | ✅ o'tdi | ❓ sinalmagan |
| `saveAdm()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/setting | ✅ o'tdi | ❓ sinalmagan |
| `saveAds()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/ads | ✅ o'tdi | ❓ sinalmagan |
| `saveBackupCh()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/setting | ✅ o'tdi | ❓ sinalmagan |
| `saveSer()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/series/{id}/update | ✅ o'tdi | ❓ sinalmagan |
| `seekBy()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `toggleSerEdit()` | ishlovchi chaqiriladi, xatoda xabar | — (faqat frontend) | ✅ o'tdi | ❓ sinalmagan |
| `uploadAdVideo()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/upload/finish | ✅ o'tdi | ❓ sinalmagan |
| `uploadMany()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/upload/finish | ✅ o'tdi | ❓ sinalmagan |
| `uploadPoster()` | ishlovchi chaqiriladi, xatoda xabar | /api/admin/poster/{id} | ✅ o'tdi | ❓ sinalmagan |

v6.0 da qo'shildi: `api()` da 30 s (admin 90 s) vaqt chegarasi (cheksiz loading yo'q) va bir xil POST/DELETE so'rovning tez-tez bosilganda takrorlanmasligi.
