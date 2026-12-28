# RESOURCE_USAGE_REPORT

Muhit: 2 vCPU, 8 GB RAM, GPU YO'Q.

- Guruhli pytest to'plami: ≈260 s umumiy (guruhlar ketma-ket), eng og'ir g2 (peak children RSS ≈504 MB) va g6 (≈49 s). Checkpoint'dagi `peak_children_rss_mb` kumulyativ maksimum (guruhdan guruhga kamaymaydi), shuning uchun g3–g8 qiymatlari alohida guruh sarfi emas — umumiy tepa ≈504 MB.
- Real videolarda miks (35–133 s): peak RSS 66–129 MB; vaqt REAL_VIDEO_BENCHMARK.md da.
- Emotsiya tahlili: ≈0.01 s/segment, ahamiyatsiz xotira.
- GPU: yo'q — GPU natijalari o'lchanmagan (NOT MEASURED). CPU foizi alohida o'lchanmadi (faqat vaqt va RSS).
- Disk: ish davomida vaqtinchalik fayllar /tmp ga; 58 GB bo'sh.
- Tarmoq: GitHub o'qish va paket menejerlari ruxsat etilgan; boshqa domenlar rad etildi (Telegram/reklama chaqiruvlari 403).
- Railway tomonda sarf bu hisobotda o'lchanmagan.
