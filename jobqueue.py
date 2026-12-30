"""Doimiy (DBda saqlanadigan) dublyaj navbati — asyncio.Queue o'rnini bosadi (put/get/qsize/task_done).

- har bir job alohida ID oladi (dub_jobs jadvali); holat: queued | held | running | done | failed | cancelled;
- ustuvorlik (kichik raqam = oldin): standart 5; bir xil ustuvorlikda — kelish tartibida;
- bir xil faol job (serial+qism+til+rejim yoki bir xil fayl) ikkinchi marta qo'shilmaydi;
- Railway qayta ishga tushsa: queued/running joblar tiklanadi (restore());
- xatoda avtomatik qayta urinish (dub_retries, standart 2) — kechikish bilan;
- admin: pauza/davom (butun navbat), job bekor/ushlab turish/qayta urinish/ustuvorlik;
- bosqich vaqtlari (stages) saqlanadi -> /perf.
Cheklov: ISHLAYOTGAN jobning bosqichi (thread) o'rtasida to'xtatib bo'lmaydi — bekor qilish navbatdagilar uchun; ishlayotgani tugagach natija tashlanmaydi.
"""
from __future__ import annotations

import asyncio
import dataclasses
import heapq
import json
import logging
import os
import time

import config as cfg
import db

ACTIVE = ("queued", "held", "running")
SCHEMA = """CREATE TABLE IF NOT EXISTS dub_jobs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, jkey TEXT, status TEXT, priority INTEGER DEFAULT 5, attempts INTEGER DEFAULT 0,
  payload TEXT, error TEXT DEFAULT '', stages TEXT DEFAULT '', created INTEGER, started INTEGER DEFAULT 0, finished INTEGER DEFAULT 0,
  stage TEXT DEFAULT '', counts INTEGER DEFAULT 1);
CREATE INDEX IF NOT EXISTS dub_jobs_status ON dub_jobs(status, priority, id);"""
_ready = False


def _init():
    global _ready
    if _ready:
        return
    for stmt in SCHEMA.split(";"):
        if stmt.strip():
            db._x(stmt, (), "rowcount")
    for col in ("stage TEXT DEFAULT ''", "counts INTEGER DEFAULT 1"):       # v6.7 -> v6.8 migratsiya (eski baza saqlanadi)
        try:
            db._x(f"ALTER TABLE dub_jobs ADD COLUMN {col}", (), "rowcount")
        except Exception:  # noqa: BLE001  (ustun allaqachon bor)
            pass
    _ready = True


def job_key(job) -> str:
    if getattr(job, "series_id", 0):
        return f"s{job.series_id}:e{job.ep}:{job.target}:{job.mode}"
    return f"f:{getattr(job, 'uniq', '') or job.file_id or job.local_path}:{job.target}:{job.mode}"


class JobQueue:
    def __init__(self, job_cls=None):
        self._heap: list = []                    # (priority, id)
        self._jobs: dict[int, object] = {}       # id -> Job (xotirada)
        self._cv: asyncio.Condition | None = None
        self.job_cls = job_cls

    def _cond(self) -> asyncio.Condition:
        if self._cv is None:
            self._cv = asyncio.Condition()
        return self._cv

    # ---- asyncio.Queue bilan mos API ----
    def qsize(self) -> int:
        _init()
        r = db._x("SELECT COUNT(*) AS n FROM dub_jobs WHERE status='queued'", (), "one")
        return int(r["n"])

    def task_done(self):
        pass

    async def put(self, job, priority: int = 5, enforce_cap: bool = True) -> int:
        """Qo'shadi va job ID qaytaradi. Faol dublikat bo'lsa — mavjud ID (qayta qo'shilmaydi).
        Kunlik umumiy limit (capacity.check_accept, Asia/Tashkent) to'lgan bo'lsa capacity.DailyCapReached ko'tariladi.
        Job DARHOL bazaga yoziladi (qabul qilindi); bajarilishi worker bo'sh bo'lganda boshlanadi."""
        _init()
        key = job_key(job)
        dup = db._x("SELECT id FROM dub_jobs WHERE jkey=? AND status IN ('queued','held','running','waiting_admin_review')", (key,), "one")
        if dup:
            logging.info("job dublikat, qo'shilmadi: %s (id=%s)", key, dup["id"])
            return int(dup["id"])
        counts = 0 if getattr(job, "mode", "") == "raw" else 1          # xom (dublyajsiz) yuklash kunlik dublyaj limitiga kirmaydi
        if enforce_cap and counts:
            import capacity
            capacity.check_accept(getattr(job, "user_id", 0), user_cap=not getattr(job, "series_id", 0))      # v6.21: katalog (serial) yuklashlari foydalanuvchi chegarasiga kirmaydi
        jid = db._x("INSERT INTO dub_jobs(jkey,status,priority,payload,created,counts) VALUES(?,?,?,?,?,?)",
                    (key, "queued", int(priority), json.dumps(dataclasses.asdict(job)), int(time.time()), counts))
        job.jid = jid
        self._jobs[jid] = job
        async with self._cond():
            heapq.heappush(self._heap, (int(priority), jid))
            self._cond().notify_all()
        return jid

    async def get(self):
        _init()
        while True:
            async with self._cond():
                while True:
                    jid = self._pop_ready()
                    if jid:
                        break
                    try:
                        await asyncio.wait_for(self._cond().wait(), timeout=3)
                    except asyncio.TimeoutError:
                        pass
            row = db._x("SELECT * FROM dub_jobs WHERE id=?", (jid,), "one")
            if not row or row["status"] != "queued":        # bekor qilingan/ushlab turilgan
                self._jobs.pop(jid, None)
                continue
            db._x("UPDATE dub_jobs SET status='running', started=?, attempts=attempts+1 WHERE id=?", (int(time.time()), jid), "rowcount")
            job = self._jobs.get(jid) or self._rebuild(row)
            if job is None:
                db._x("UPDATE dub_jobs SET status='failed', error=?, finished=? WHERE id=?", ("job ma'lumoti buzilgan", int(time.time()), jid), "rowcount")
                continue
            job.jid = jid
            return job

    def _pop_ready(self):
        if self.paused():
            return 0
        while self._heap:
            _, jid = heapq.heappop(self._heap)
            return jid
        return 0

    def set_stage(self, jid: int, stage: str):
        """Progress: joriy bosqich bazada (qayta ishga tushganda qaysi bosqichda qolgani ko'rinadi)."""
        if jid:
            _init()
            db._x("UPDATE dub_jobs SET stage=? WHERE id=?", (stage[:30], jid), "rowcount")

    # ---- yakun ----
    async def finish(self, job, ok: bool, err: str = "", stages: dict | None = None, outcome: str = "done"):
        _init()
        jid = getattr(job, "jid", 0)
        if not jid:
            return
        row = db._x("SELECT * FROM dub_jobs WHERE id=?", (jid,), "one")
        if not row:
            return
        now = int(time.time())
        st = json.dumps(stages or {})
        if ok:
            # v6.17: QISMAN natija 'done' emas — alohida 'partial' holati (to'liq tayyor deb ko'rsatilmaydi)
            db._x("UPDATE dub_jobs SET status=?, error=?, stages=?, stage='done', finished=? WHERE id=?",
                  ("partial" if outcome == "partial" else "done", (err or "")[:300] if outcome == "partial" else "", st, now, jid), "rowcount")
            self._jobs.pop(jid, None)
            self._drop_source(job)
            return
        if err and "WaitingAdminReview" in err and row["status"] == "running":
            # v6.13: noaniq jins/til admin tasdig'ini kutmoqda — xato emas, qayta urinish hisoblanmaydi; manba saqlanadi; qaror kelgach release() navbatga qaytaradi
            db._x("UPDATE dub_jobs SET status='waiting_admin_review', error=?, stages=?, attempts=0 WHERE id=?", (err[:300], st, jid), "rowcount")
            return
        retries = cfg.get_int("dub_retries", 2)
        if err and row["status"] == "running" and row["attempts"] <= retries and not ("QualityFailure" in err and "Yakuniy tekshiruv" in err):      # v6.20: yakuniy tekshiruv xatosi deterministik (keshdan qayta ishlanadi) — bekor 3x qayta urinmaydi; TTS xatosi esa vaqtincha bo'lishi mumkin — qayta uriniladi
            delay = 20 * row["attempts"]
            db._x("UPDATE dub_jobs SET status='queued', error=?, stages=? WHERE id=?", (err[:300], st, jid), "rowcount")
            logging.warning("job %s qayta uriniladi (%s/%s) %ss dan keyin: %s", jid, row["attempts"], retries + 1, delay, err[:120])
            asyncio.get_running_loop().call_later(delay, lambda: asyncio.ensure_future(self._requeue(jid, row["priority"])))
            return
        status = "cancelled" if row["status"] == "cancelled" else ("quality_review" if "QualityFailure" in (err or "") else "failed")
        db._x("UPDATE dub_jobs SET status=?, error=?, stages=?, finished=? WHERE id=?", (status, (err or row["error"] or "")[:300], st, now, jid), "rowcount")
        self._jobs.pop(jid, None)
        if status != "quality_review":            # sifat tekshiruvida admin qayta urinishi uchun manba saqlanadi
            self._drop_source(job)

    @staticmethod
    def _drop_source(job):
        """Web orqali yuklangan manba fayl faqat job YAKUNLANGANDA o'chiriladi (qayta ishga tushsa/qayta urinsa kerak bo'ladi)."""
        lp = getattr(job, "local_path", "")
        if lp:
            try:
                os.unlink(lp)
            except OSError:
                pass

    async def release(self, jid: int) -> str:
        """v6.13: admin qarori(lar)i kelgach WAITING_ADMIN_REVIEW job'ni navbatga qaytaradi (STT/tarjima checkpointdan tiklanadi)."""
        _init()
        row = db._x("SELECT * FROM dub_jobs WHERE id=?", (int(jid),), "one")
        if not row or row["status"] != "waiting_admin_review":
            return "job admin tekshiruvini kutmayapti"
        job = self._jobs.get(jid) or self._rebuild(row)
        lp = getattr(job, "local_path", "") if job else ""
        if job is None or (not job.file_id and not (lp and os.path.exists(lp))):
            db._x("UPDATE dub_jobs SET status='failed', error=?, finished=? WHERE id=?", ("manba fayli yo'q — qismni qaytadan yuboring", int(time.time()), jid), "rowcount")
            return "manba fayli yo'q"
        db._x("UPDATE dub_jobs SET status='queued', error='', attempts=0, finished=0 WHERE id=?", (int(jid),), "rowcount")
        job.jid = jid
        self._jobs[jid] = job
        await self._requeue(jid, row["priority"])
        return "navbatga qaytarildi"

    async def _requeue(self, jid: int, priority: int):
        async with self._cond():
            heapq.heappush(self._heap, (int(priority), jid))
            self._cond().notify_all()

    # ---- tiklash ----
    async def restore(self) -> dict:
        """Qayta ishga tushgandan keyin: running -> queued (yarim qolgan), queued/held tiklanadi. Fayli yo'q joblar 'failed'."""
        _init()
        res = {"restored": 0, "failed": 0}
        db._x("UPDATE dub_jobs SET status='queued', error='qayta ishga tushish tufayli davom ettirildi' WHERE status='running'", (), "rowcount")
        for row in db._x("SELECT * FROM dub_jobs WHERE status='queued' ORDER BY priority, id", (), "all"):
            job = self._rebuild(row)
            lp = getattr(job, "local_path", "") if job else ""
            if job is None or (not job.file_id and not (lp and os.path.exists(lp))):
                db._x("UPDATE dub_jobs SET status='failed', error=?, finished=? WHERE id=?",
                      ("manba fayli yo'q (restartdan keyin yo'qolgan)", int(time.time()), row["id"]), "rowcount")
                res["failed"] += 1
                continue
            job.jid = row["id"]
            self._jobs[row["id"]] = job
            async with self._cond():
                heapq.heappush(self._heap, (row["priority"], row["id"]))
                self._cond().notify_all()
            res["restored"] += 1
        return res

    def _rebuild(self, row):
        try:
            data = json.loads(row["payload"])
            cls = self.job_cls
            if cls is None:
                import runner
                cls = runner.Job
            fields = {f.name for f in dataclasses.fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in fields})
        except Exception:
            logging.exception("job tiklanmadi id=%s", row["id"])
            return None

    # ---- admin boshqaruvi ----
    @staticmethod
    def paused() -> bool:
        return str(db.get_setting("queue_paused") or "0") == "1"

    async def pause(self):
        db.set_setting("queue_paused", "1")

    async def resume(self):
        db.set_setting("queue_paused", "0")
        async with self._cond():
            self._cond().notify_all()

    async def cancel(self, jid: int) -> str:
        _init()
        row = db._x("SELECT status FROM dub_jobs WHERE id=?", (jid,), "one")
        if not row:
            return "topilmadi"
        if row["status"] in ("queued", "held"):
            db._x("UPDATE dub_jobs SET status='cancelled', finished=? WHERE id=?", (int(time.time()), jid), "rowcount")
            self._jobs.pop(jid, None)
            return "bekor qilindi"
        if row["status"] == "running":
            db._x("UPDATE dub_jobs SET status='cancelled' WHERE id=?", (jid,), "rowcount")
            return "ishlayapti: joriy bosqichni to'xtatib bo'lmaydi; tugagach qayta urinilmaydi"
        return f"allaqachon {row['status']}"

    async def hold(self, jid: int, on: bool = True) -> str:
        _init()
        want, src = ("held", "queued") if on else ("queued", "held")
        n = db._x("UPDATE dub_jobs SET status=? WHERE id=? AND status=?", (want, jid, src), "rowcount")
        if n and not on:
            row = db._x("SELECT priority FROM dub_jobs WHERE id=?", (jid,), "one")
            await self._requeue(jid, row["priority"])
        return "ok" if n else "holat mos emas"

    async def retry(self, jid: int) -> str:
        _init()
        row = db._x("SELECT * FROM dub_jobs WHERE id=?", (jid,), "one")
        if not row or row["status"] not in ("failed", "cancelled"):
            return "faqat failed/cancelled job qayta ishga tushadi"
        job = self._rebuild(row)
        lp = getattr(job, "local_path", "") if job else ""
        if job is None or (not job.file_id and not (lp and os.path.exists(lp))):
            return "manba fayli yo'q — qismni qaytadan yuboring"
        db._x("UPDATE dub_jobs SET status='queued', error='', attempts=0, finished=0 WHERE id=?", (jid,), "rowcount")
        job.jid = jid
        self._jobs[jid] = job
        await self._requeue(jid, row["priority"])
        return "navbatga qaytarildi"

    async def set_priority(self, jid: int, prio: int) -> str:
        _init()
        n = db._x("UPDATE dub_jobs SET priority=? WHERE id=? AND status IN ('queued','held')", (int(prio), jid), "rowcount")
        if n:
            self._heap = [(p, j) for p, j in self._heap if j != jid]
            heapq.heapify(self._heap)
            await self._requeue(jid, prio)
        return "ok" if n else "faqat navbatdagi job"

    def list(self, limit: int = 30, statuses=None):
        _init()
        q = "SELECT id,jkey,status,priority,attempts,error,created,started,finished FROM dub_jobs"
        args: tuple = ()
        if statuses:
            q += " WHERE status IN (%s)" % ",".join("?" * len(statuses))
            args = tuple(statuses)
        q += " ORDER BY CASE status WHEN 'running' THEN 0 WHEN 'queued' THEN 1 WHEN 'held' THEN 2 ELSE 3 END, priority, id DESC LIMIT ?"
        return db._x(q, args + (limit,), "all")

    def perf(self, last: int = 200) -> dict:
        """Bosqichlar bo'yicha o'rtacha/maks. vaqt va muvaffaqiyat foizi (oxirgi `last` tugagan job)."""
        _init()
        rows = db._x("SELECT status, stages, created, started, finished FROM dub_jobs WHERE status IN ('done','failed') ORDER BY id DESC LIMIT ?", (last,), "all")
        waits = [r["started"] - r["created"] for r in rows if r["started"] and r["created"]]
        runs = [r["finished"] - r["started"] for r in rows if r["started"] and r["finished"] and r["status"] == "done"]
        acc: dict[str, list[float]] = {}
        done = failed = 0
        for r in rows:
            done += r["status"] == "done"
            failed += r["status"] == "failed"
            try:
                for k, v in json.loads(r["stages"] or "{}").items():
                    acc.setdefault(k, []).append(float(v))
            except Exception:
                pass
        stages = {k: {"n": len(v), "avg": round(sum(v) / len(v), 1), "max": round(max(v), 1), "total": round(sum(v), 1)} for k, v in acc.items()}
        real = {k: v for k, v in stages.items() if k != "total"}
        slowest = max(real, key=lambda k: real[k]["total"]) if real else ""
        return {"done": done, "failed": failed, "success_pct": round(100 * done / (done + failed), 1) if rows else 0.0,
                "stages": stages, "slowest": slowest,
                "wait_s": {"avg": round(sum(waits) / len(waits), 1), "max": max(waits)} if waits else {},
                "run_s": {"avg": round(sum(runs) / len(runs), 1), "max": max(runs)} if runs else {}}
