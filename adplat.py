"""v6.23 — Mini App reklama PLATFORMALARI va JOYLARI (kengaytirilgan reklama tizimi).

ESKI reklama kodi SAQLANADI va o'zgarmaydi: `ad_slots` (Adsgram/video/html/image/text slotlari: pre/mid/post/pause/banner/list/detail),
`adsgram_block_id` (zone/block ID) va `bot_ads` (bot reklamasi — ALOHIDA boshqariladi) shu modul tomonidan O'CHIRILMAYDI, ALMASHTIRILMAYDI.
Bu modul ularning USTIGA qo'shiladi:
  * platforma (network) ro'yxati: har biri alohida yoqiladi/o'chiriladi, prioriteti va parametrlari (block_id / zone_id ...) bilan;
  * 10 ta Mini App joyi (PLACEMENTS): har biri uchun yoqish, soni, har N-kontentda, vaqt oralig'i, kunlik limit;
  * reklama elementlari (items): matn/rasm/video/havola/sana oralig'i/prioritet, platformaga bog'langan;
  * admin o'zgartirishdan OLDIN avtomatik zaxira (ad_cfg_backups): platformalar + eski ad_slots + adsgram_block_id + bot_ads; tiklash mumkin;
  * premium/admin uchun SERVER tomonida reklama yo'q; provayder xato bersa (circuit) keyingi faol platformaga fallback; bir sahifada takror yo'q.
Hech qanday foydalanuvchi ma'lumoti reklamaga uzatilmaydi (faqat element id va havola)."""
from __future__ import annotations

import json
import random
import re
import time
from collections import deque
from datetime import datetime, timedelta, timezone

import ads

TZ = timezone(timedelta(hours=5))                       # Asia/Tashkent
PLACEMENTS = ("home_top", "home_bottom", "list_between", "detail", "player", "below_desc", "search", "profile", "premium", "between_pages")
PLACEMENT_LABEL = {"home_top": "Bosh sahifa yuqori banneri", "home_bottom": "Bosh sahifa pastki banneri", "list_between": "Kino/serial ro'yxati orasida",
                   "detail": "Kino/serial tafsilotlari", "player": "Video player sahifasi (boshqaruvdan tashqarida)", "below_desc": "Video tavsifi ostida",
                   "search": "Qidiruv natijalari orasida", "profile": "Foydalanuvchi profili", "premium": "Premium sahifasi", "between_pages": "Sahifalar orasidagi blok"}
NETWORKS = ("image", "text", "html", "video", "adsgram")
ADSGRAM_PLACES = ("between_pages",)                     # Adsgram — butun ekran (interstitial) SDK: faqat sahifalar orasida
_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")
MAX_ITEMS = 100
MAX_PLATFORMS = 12
KEY = "ad_platforms"
_ERR: dict[str, deque] = {}                              # platforma -> xato vaqtlari (process ichida circuit uchun)
CIRCUIT_N, CIRCUIT_WIN, CIRCUIT_PAUSE = 5, 600.0, 600.0


def default_config() -> dict:
    pl = {p: {"enabled": True, "count": 1, "every_n": 0, "min_gap_s": 0, "user_cap_day": 0} for p in PLACEMENTS}
    pl["list_between"]["every_n"] = 6
    pl["search"]["every_n"] = 5
    pl["between_pages"].update(min_gap_s=120, user_cap_day=8)
    return {"v": 1, "enabled": True, "platforms": [], "placements": pl, "items": []}


def _num(v, d=0, lo=0, hi=10 ** 6) -> int:
    try:
        return max(lo, min(hi, int(float(v))))
    except (TypeError, ValueError):
        return d


def _dt(s) -> float | None:
    s = str(s or "").strip()
    if not s:
        return None
    for f in ("%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, f).replace(tzinfo=TZ).timestamp()
        except ValueError:
            continue
    raise ValueError(f"sana noto'g'ri: {s!r} (YYYY-MM-DD yoki YYYY-MM-DD HH:MM)")


def validate_item(d: dict, platforms: dict[str, dict]) -> dict:
    if not isinstance(d, dict):
        raise ValueError("element obyekt bo'lishi kerak")
    iid = str(d.get("id") or "")
    if not _ID.match(iid):
        raise ValueError(f"id noto'g'ri: {iid!r}")
    plat = platforms.get(str(d.get("platform") or ""))
    if not plat:
        raise ValueError(f"{iid}: platforma topilmadi: {d.get('platform')!r}")
    net = plat["network"]
    pls = d.get("placements") or []
    if not isinstance(pls, list) or not pls or any(p not in PLACEMENTS for p in pls):
        raise ValueError(f"{iid}: placements {list(PLACEMENTS)} dan bo'sh bo'lmagan ro'yxat bo'lishi kerak")
    if net == "adsgram" and any(p not in ADSGRAM_PLACES for p in pls):
        raise ValueError(f"{iid}: Adsgram (butun ekran) faqat {'/'.join(ADSGRAM_PLACES)} joyida ishlaydi")
    # URL/matn/HTML tekshiruvlari ESKI (v6.21) tekshiruvchi orqali: bitta qoida to'plami
    probe = {**d, "id": iid, "position": "banner", "network": net, "enabled": True}
    if net == "adsgram":
        probe["block_id"] = str(d.get("block_id") or plat["params"].get("block_id") or "")
    s = ads.validate_slot(probe)
    out = {"id": iid, "platform": plat["id"], "network": net, "placements": sorted(set(pls)), "enabled": bool(d.get("enabled", True)),
           "priority": _num(d.get("priority"), 50, 0, 1000), "weight": _num(d.get("weight"), 1, 1, 100),
           "start": str(d.get("start") or "").strip(), "end": str(d.get("end") or "").strip()}
    a, b = _dt(out["start"]), _dt(out["end"])
    if a and b and b <= a:
        raise ValueError(f"{iid}: tugash sanasi boshlanishdan keyin bo'lishi kerak")
    for k in ("title", "text", "cta", "src", "link", "html", "file", "block_id", "duration"):
        if k in s:
            out[k] = s[k]
    return out


def validate_config(raw) -> tuple[dict, list[str]]:
    """-> (normallashgan sozlama, xatolar). Xato bo'lgan platforma/element tashlanadi (qolganlari saqlanadi)."""
    errors: list[str] = []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or "{}")
        except ValueError:
            return default_config(), ["JSON noto'g'ri"]
    if not isinstance(raw, dict):
        return default_config(), ["sozlama obyekt bo'lishi kerak"]
    cfg = default_config()
    cfg["enabled"] = bool(raw.get("enabled", True))
    plats: dict[str, dict] = {}
    for p in (raw.get("platforms") or [])[:MAX_PLATFORMS]:
        try:
            pid = str(p.get("id") or "")
            if not _ID.match(pid):
                raise ValueError(f"platforma id noto'g'ri: {pid!r}")
            net = str(p.get("network") or "")
            if net not in NETWORKS:
                raise ValueError(f"{pid}: network {'/'.join(NETWORKS)} dan biri bo'lishi kerak")
            params = {str(k)[:24]: str(v)[:120] for k, v in (p.get("params") or {}).items() if re.match(r"^[A-Za-z0-9_]{1,24}$", str(k))}
            if net == "adsgram" and not params.get("block_id"):
                raise ValueError(f"{pid}: adsgram uchun params.block_id kerak")
            if pid in plats:
                raise ValueError(f"{pid}: platforma id takrorlangan")
            plats[pid] = {"id": pid, "network": net, "enabled": bool(p.get("enabled", True)), "priority": _num(p.get("priority"), 50, 0, 1000),
                          "label": str(p.get("label") or pid)[:40], "params": params}
        except (ValueError, AttributeError) as e:
            errors.append(str(e))
    cfg["platforms"] = list(plats.values())
    for name, v in (raw.get("placements") or {}).items():
        if name not in PLACEMENTS or not isinstance(v, dict):
            errors.append(f"noma'lum joy: {name!r}")
            continue
        cfg["placements"][name] = {"enabled": bool(v.get("enabled", True)), "count": _num(v.get("count"), 1, 0, 5), "every_n": _num(v.get("every_n"), 0, 0, 50),
                                   "min_gap_s": _num(v.get("min_gap_s"), 0, 0, 86400), "user_cap_day": _num(v.get("user_cap_day"), 0, 0, 200)}
    seen: set[str] = set()
    for it in (raw.get("items") or [])[:MAX_ITEMS]:
        try:
            x = validate_item(it, plats)
            if x["id"] in seen:
                raise ValueError(f"{x['id']}: element id takrorlangan")
            seen.add(x["id"])
            cfg["items"].append(x)
        except ValueError as e:
            errors.append(str(e))
    return cfg, errors


# ---------------------------------------------------------------- saqlash, zaxira, tiklash
def load() -> dict:
    import db
    raw = db.get_setting(KEY)
    if not raw:
        return default_config()
    cfg, _ = validate_config(raw)
    return cfg


def snapshot() -> dict:
    """Barcha reklama sozlamasi (eski kodlar ham): qaytarib tiklash uchun."""
    import db
    return {"platforms": db.get_setting(KEY) or "", "ad_slots": db.get_setting("ad_slots") or "", "adsgram_block_id": db.get_setting("adsgram_block_id") or "",
            "bot_ads": db.get_setting("bot_ads") or "", "bot_ads_on": db.get_setting("bot_ads_on") or ""}


def backup(actor: int, reason: str) -> int:
    import db
    return db.ad_backup_add(actor, reason, json.dumps(snapshot(), ensure_ascii=False))


def ensure_baseline_backup() -> int | None:
    """Birinchi ishga tushishda ESKI reklama kodlari/zone ID'lari (o'zgartirishdan oldin) zaxiralanadi."""
    import db
    if db.ad_backup_list(1):
        return None
    return backup(0, "baseline (o'zgartirishdan oldingi holat)")


def save(cfg_raw, actor: int = 0, reason: str = "admin") -> tuple[dict, list[str], int]:
    """Tekshirib saqlaydi; SAQLASHDAN OLDIN zaxira. -> (cfg, errors, backup_id)."""
    import db
    cfg, errors = validate_config(cfg_raw)
    ensure_baseline_backup()
    bid = backup(actor, reason)
    db.set_setting(KEY, json.dumps(cfg, ensure_ascii=False))
    return cfg, errors, bid


def restore(bid: int, actor: int = 0, scope: str = "all") -> bool:
    """Zaxirani tiklaydi (tiklashdan OLDIN joriy holat ham zaxiralanadi). scope: all | platforms | legacy | bot."""
    import db
    row = db.ad_backup_get(bid)
    if not row:
        return False
    snap = json.loads(row["snapshot"] or "{}")
    backup(actor, f"tiklashdan oldin (#{bid})")
    keys = {"all": ("platforms", "ad_slots", "adsgram_block_id", "bot_ads", "bot_ads_on"), "platforms": ("platforms",),
            "legacy": ("ad_slots", "adsgram_block_id"), "bot": ("bot_ads", "bot_ads_on")}.get(scope, ())
    for k in keys:
        db.set_setting(KEY if k == "platforms" else k, snap.get(k, ""))
    return True


def legacy_view() -> dict:
    """ESKI reklama kodlari (faqat o'qish uchun ko'rinish): hech narsa yo'qolmaganini admin ko'ra oladi."""
    import db
    slots, errs = ads.parse_slots(db.get_setting("ad_slots") or "[]")
    return {"adsgram_block_id": db.get_setting("adsgram_block_id") or "",
            "slots": [{"id": s["id"], "network": s["network"], "position": s["position"], "enabled": s["enabled"], "block_id": s.get("block_id", ""),
                       "file": s.get("file", "")} for s in slots], "slot_errors": errs,
            "bot_ads_on": (db.get_setting("bot_ads_on") or "") }


def legacy_toggle(slot_id: str, enabled: bool, actor: int = 0) -> bool:
    """Eski slotni faqat yoqadi/o'chiradi (boshqa hech narsa o'zgarmaydi; oldindan zaxira)."""
    import db
    raw = db.get_setting("ad_slots") or "[]"
    try:
        arr = json.loads(raw)
    except ValueError:
        return False
    hit = False
    for s in arr:
        if isinstance(s, dict) and s.get("id") == slot_id:
            s["enabled"] = bool(enabled)
            hit = True
    if not hit:
        return False
    ensure_baseline_backup()
    backup(actor, f"eski slot {slot_id} {'yoqildi' if enabled else 'o`chirildi'}")
    db.set_setting("ad_slots", json.dumps(arr, ensure_ascii=False))
    return True


# ---------------------------------------------------------------- tanlash
def report_error(platform: str, now: float | None = None):
    d = _ERR.setdefault(platform, deque(maxlen=50))
    d.append(now or time.time())


def platform_down(platform: str, now: float | None = None) -> bool:
    """Oxirgi CIRCUIT_WIN soniyada >= CIRCUIT_N xato bo'lsa platforma vaqtincha o'tkazib yuboriladi (keyingi faol platformaga fallback)."""
    now = now or time.time()
    d = _ERR.get(platform)
    if not d:
        return False
    recent = [t for t in d if now - t <= CIRCUIT_WIN]
    return len(recent) >= CIRCUIT_N


def _active(it: dict, now: float) -> bool:
    a, b = _dt(it.get("start")), _dt(it.get("end"))
    return (a is None or now >= a) and (b is None or now <= b)


def _client(it: dict) -> dict:
    """Mijozga faqat zarur (ichki sozlamasiz) maydonlar."""
    keys = ("id", "network", "title", "text", "cta", "src", "link", "html", "file", "block_id")
    out = {k: it[k] for k in keys if k in it and it[k] not in ("", None)}
    out["platform"] = it["platform"]
    return out


def select(cfg: dict, placement: str, *, premium: bool = False, admin: bool = False, user_state: dict | None = None, seen: set | None = None,
           now: float | None = None, rng=random, day: str = "") -> dict:
    """Bitta joy uchun reklama. -> {"items": [...], "every_n": N, "fallback": {item_id: item}}. Premium/admin/o'chirilgan/limit -> bo'sh."""
    now = now or time.time()
    empty = {"items": [], "every_n": 0, "fallback": {}}
    if placement not in PLACEMENTS or premium or admin or not cfg.get("enabled", True):
        return empty
    ps = cfg["placements"].get(placement) or {}
    if not ps.get("enabled") or int(ps.get("count", 0)) <= 0:
        return empty
    st = user_state or {}
    if ps.get("min_gap_s") and st.get("last_ts") and now - float(st["last_ts"]) < ps["min_gap_s"]:
        return empty
    if ps.get("user_cap_day") and st.get("day") == day and int(st.get("n_day", 0)) >= ps["user_cap_day"]:
        return empty
    plats = {p["id"]: p for p in cfg["platforms"] if p["enabled"] and not platform_down(p["id"], now)}
    seen = seen if seen is not None else set()
    cand = [i for i in cfg["items"] if i["enabled"] and placement in i["placements"] and i["platform"] in plats and _active(i, now)]
    cand.sort(key=lambda i: (plats[i["platform"]]["priority"], i["priority"]))
    picked: list[dict] = []
    groups: dict[tuple, list[dict]] = {}
    for i in cand:
        groups.setdefault((plats[i["platform"]]["priority"], i["priority"]), []).append(i)
    for key in sorted(groups):                         # bir xil ustuvorlikdagilar orasida og'irlik bo'yicha aylantirish
        g = [i for i in groups[key] if i["id"] not in seen]
        while g and len(picked) < int(ps["count"]):
            w = [i["weight"] for i in g]
            it = rng.choices(g, weights=w, k=1)[0]
            picked.append(it)
            seen.add(it["id"])
            g.remove(it)
    fb: dict[str, dict] = {}
    for it in picked:                                  # fallback: BOSHQA platformadan, hali ko'rsatilmagan element
        alt = next((j for j in cand if j["platform"] != it["platform"] and j["id"] not in seen and j["network"] != "adsgram"), None)
        if alt:
            fb[it["id"]] = _client(alt)
    return {"items": [_client(i) for i in picked], "every_n": int(ps.get("every_n", 0)), "fallback": fb}


def select_many(cfg: dict, placements: list[str], **kw) -> dict:
    """Bir sahifa uchun bir nechta joy: bitta `seen` — bir reklama ikki joyda/ikki marta chiqmaydi."""
    seen: set = set()
    states = kw.pop("states", {}) or {}
    out = {}
    for p in placements:
        if p in PLACEMENTS and p not in out:
            out[p] = select(cfg, p, seen=seen, user_state=states.get(p), **kw)
    return out


def status_rows(cfg: dict, stats: list[dict]) -> list[dict]:
    """Admin statistikasi: element bo'yicha ko'rish/bosish/xato/CTR va holati (faol | ishlamayapti | jim)."""
    by_item = {i["id"]: i for i in cfg["items"]}
    agg: dict = {}
    for r in stats:
        if r["ad"] not in by_item:
            continue
        a = agg.setdefault((r["ad"], r["surface"]), {"view": 0, "click": 0, "error": 0})
        a[r["kind"]] = a.get(r["kind"], 0) + int(r["n"])
    rows = []
    for (iid, surf), a in agg.items():
        it = by_item[iid]
        tot = a["view"] + a["error"]
        status = "ishlamayapti" if a["error"] >= 3 and a["error"] >= a["view"] else ("faol" if a["view"] else "jim")
        rows.append({"item": iid, "platform": it["platform"], "placement": surf[3:] if surf.startswith("pl_") else surf, **a,
                     "ctr": round(100 * a["click"] / a["view"], 2) if a["view"] else 0.0, "status": status, "error_rate": round(100 * a["error"] / tot, 1) if tot else 0.0})
    for it in cfg["items"]:
        if not any(r["item"] == it["id"] for r in rows):
            rows.append({"item": it["id"], "platform": it["platform"], "placement": ",".join(it["placements"]), "view": 0, "click": 0, "error": 0, "ctr": 0.0, "status": "jim", "error_rate": 0.0})
    return sorted(rows, key=lambda r: (-r["view"], r["item"]))
