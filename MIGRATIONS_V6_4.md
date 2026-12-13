# DB migratsiyalar (avtomatik, qo'lda ish shart emas)
Barchasi `CREATE TABLE IF NOT EXISTS` / `ALTER ... ADD COLUMN` (mavjud ma'lumotlar saqlanadi):
- `dub_jobs(id, jkey, status, priority, attempts, payload, error, stages, created, started, finished)` — **v6.4**, `jobqueue._init()` birinchi ishlatilganda.
- v6.0-v6.2: `source_series`, `source_items`, `backup_queue`, `backup_unknown`, `payments`; `episodes.premium_only`, `episodes.vhash`, `episodes.backup_ts`.
Orqaga qaytarish: yangi jadvallarni o'chirish mumkin, eski kod ularni ishlatmaydi.
