"""Kunlik umumiy limit (Asia/Tashkent) + resurs monitoringi + dinamik parallellik (v6.8).

* GLOBAL_DAILY_CAP (standart 50): kuniga qabul qilinadigan dublyaj joblari soni (hamma foydalanuvchilar uchun UMUMIY). Hisob kuni
  Asia/Tashkent 00:00 da yangilanadi. Qabul qilish ≠ parallel ishlash: 50 ta job navbatga yoziladi (dub_jobs), bir vaqtda ishlashi
  esa `dub_workers` (maks.) va resurs holati (RAM/CPU) bilan cheklanadi.
* Admin joblari standart bo'lmaydi (daily_cap_admin_exempt=1); qayta urinish/tiklash qayta hisoblanmaydi (bitta qator = bitta job).
* Resurs: cgroup (Railway konteyner) -> /proc -> (mavjud bo'lsa) psutil. Chegaralar evristik — real Railway yukida SOZLANMAGAN.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timedelta, timezone

import config as cfg
import db

try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Tashkent")
except Exception:  # noqa: BLE001  (tzdata yo'q bo'lsa: O'zbekistonda yozgi vaqt yo'q, UTC+5 doimiy)
    TZ = timezone(timedelta(hours=5))

_now = time.time


class DailyCapReached(Exception):
    def __init__(self, limit: int, used: int, resets_at: float):
        super().__init__(f"kunlik limit: {used}/{limit}")
        self.limit, self.used, self.resets_at = limit, used, resets_at


class UserBusy(DailyCapReached):
    """v6.21: bitta foydalanuvchining bir vaqtdagi faol joblari chegarasi (navbatni bir kishi to'ldirib yubormasligi uchun)."""
    busy = True


def active_jobs(user_id: int) -> int:
    try:
        r = db._x("SELECT COUNT(*) AS n FROM dub_jobs WHERE status IN ('queued','held','running','waiting_admin_review') "
                  "AND json_extract(payload,'$.user_id')=?", (int(user_id),), "one")
        return int(r["n"]) if r else 0
    except Exception:  # noqa: BLE001 — jadval/JSON1 yo'q bo'lsa tekshiruv o'tkazib yuboriladi (xavfsiz tomonga: bloklamaydi)
        return 0


def day_start(ts: float | None = None) -> float:
    d = datetime.fromtimestamp(ts if ts is not None else _now(), TZ)
    return d.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()


def next_reset(ts: float | None = None) -> float:
    d = datetime.fromtimestamp(ts if ts is not None else _now(), TZ).replace(hour=0, minute=0, second=0, microsecond=0)
    return (d + timedelta(days=1)).timestamp()


def day_label(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else _now(), TZ).strftime("%Y-%m-%d")


def accepted_today() -> int:
    import jobqueue
    jobqueue._init()                      # jadval/migratsiya hali yaratilmagan bo'lishi mumkin (masalan /health birinchi so'rov)
    r = db._x("SELECT COUNT(*) AS n FROM dub_jobs WHERE created>=? AND status!='cancelled' AND counts=1", (int(day_start()),), "one")
    return int(r["n"])


def cap() -> int:
    try:
        return max(0, int(cfg.get("global_daily_cap") or 50))
    except (TypeError, ValueError):
        return 50


def check_accept(user_id: int = 0, user_cap: bool = True) -> None:
    """Yangi job qabul qilishdan oldin. Limit to'lgan bo'lsa DailyCapReached."""
    if user_cap and user_id and not cfg.is_admin(user_id):
        try:
            mx = int(float(cfg.get("max_active_per_user") or 3))
        except (TypeError, ValueError):
            mx = 3
        if mx > 0 and active_jobs(user_id) >= mx:
            e = UserBusy(mx, active_jobs(user_id), next_reset())
            e.limit = mx
            raise e
    limit = cap()
    if not limit:
        return
    if user_id and str(cfg.get("daily_cap_admin_exempt") or "1") != "0" and cfg.is_admin(user_id):
        return
    used = accepted_today()
    if used >= limit:
        raise DailyCapReached(limit, used, next_reset())


def snapshot() -> dict:
    used, limit = accepted_today(), cap()
    return {"day": day_label(), "used": used, "limit": limit, "left": max(0, limit - used) if limit else None,
            "resets_in_s": int(next_reset() - _now()), "tz": "Asia/Tashkent"}


# ---------------- resurs monitoringi ----------------
_cpu_prev: tuple[float, float] | None = None


def _read(path: str) -> str:
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def _cgroup_mem() -> tuple[int, int] | None:
    """(limit, used) bayt — cgroup v2, so'ng v1. Cheklov yo'q bo'lsa None."""
    for lim_p, cur_p in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                         ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        lim, cur = _read(lim_p), _read(cur_p)
        if lim.isdigit() and cur.isdigit() and int(lim) < 1 << 50:
            return int(lim), int(cur)
    return None


def _cores() -> float:
    cm = _read("/sys/fs/cgroup/cpu.max").split()
    if len(cm) == 2 and cm[0].isdigit() and cm[1].isdigit() and int(cm[1]):
        return max(0.1, int(cm[0]) / int(cm[1]))
    return float(os.cpu_count() or 1)


def resources() -> dict:
    """{'mem_total_mb','mem_free_mb','mem_used_pct','load1','cores','load_per_core','cpu_pct','source'}"""
    global _cpu_prev
    out = {"source": "proc"}
    cg = _cgroup_mem()
    if cg:
        total, used = cg
        out.update(mem_total_mb=total // 2**20, mem_free_mb=(total - used) // 2**20, source="cgroup")
    else:
        mi = {}
        for ln in _read("/proc/meminfo").splitlines():
            k, _, v = ln.partition(":")
            if v.split():
                mi[k] = int(v.split()[0]) // 1024
        total = mi.get("MemTotal", 0)
        out.update(mem_total_mb=total, mem_free_mb=mi.get("MemAvailable", mi.get("MemFree", 0)))
    out["mem_used_pct"] = round(100 * (1 - out["mem_free_mb"] / out["mem_total_mb"]), 1) if out["mem_total_mb"] else 0.0
    la = _read("/proc/loadavg").split()
    out["load1"] = float(la[0]) if la else 0.0
    out["cores"] = _cores()
    out["load_per_core"] = round(out["load1"] / out["cores"], 2) if out["cores"] else 0.0
    st = _read("/proc/stat").splitlines()
    cpu_pct = 0.0
    if st and st[0].startswith("cpu "):
        v = [float(x) for x in st[0].split()[1:8]]
        idle, tot = v[3] + v[4], sum(v)
        if _cpu_prev and tot > _cpu_prev[1]:
            cpu_pct = round(100 * (1 - (idle - _cpu_prev[0]) / (tot - _cpu_prev[1])), 1)
        _cpu_prev = (idle, tot)
    out["cpu_pct"] = cpu_pct
    return out


def allowed_workers(max_workers: int, res: dict | None = None) -> int:
    """Hozirgi resurs holatiga ko'ra bir vaqtda nechta job ishlashi mumkin (1..max_workers). dyn_concurrency=0 bo'lsa — maksimum."""
    if str(cfg.get("dyn_concurrency") or "1") == "0":
        return max_workers
    r = res or resources()
    n = max_workers
    try:
        min_free = int(cfg.get("min_free_mb") or 600)
    except ValueError:
        min_free = 600
    if r["mem_free_mb"] < min_free:
        n = 1                                        # xotira tanqis: faqat bitta job (ffmpeg + TTS xotira talab qiladi)
    elif r["mem_free_mb"] < min_free * 2:
        n = min(n, max(1, max_workers // 2))
    if r["load_per_core"] > 2.0:
        n = min(n, 1)
    elif r["load_per_core"] > 1.25:
        n = min(n, max(1, max_workers // 2))
    return max(1, n)
