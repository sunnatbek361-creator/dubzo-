"""Mini app API: Telegram orqali kirish, katalog, himoyalangan video, premium, referal, webhook."""
import asyncio
import shutil
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import time
from datetime import timedelta
from contextlib import suppress
from pathlib import Path
from urllib.parse import parse_qsl

from aiogram.types import LabeledPrice, Update
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

import ads
import adplat
import botads
import secure
import jobs
import cloud_dub
import config as cfg
import library
import db
import pipeline
import runner
import sponsor
import webvideo
from i18n import t

TOKEN = cfg.TOKEN
SECRET = hashlib.sha256(("media:" + TOKEN).encode()).digest()
app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
secure.install(app)          # v6.21: rate limit, CSP/clickjacking sarlavhalari, Origin (CSRF), hajm, xavfsiz xato javoblari
_tasks: set = set()


def _parse_init(init_data: str, max_age: int) -> dict:
    """Telegram rasmiy algoritmi: HMAC-SHA256(WebAppData+bot token) bo'yicha imzo; faqat xom initData tekshiriladi (mijoz tomondagi "unsafe" obyekt ishonchsiz)."""
    if not init_data or len(init_data) > 4096:
        raise ValueError("empty")
    parsed = dict(parse_qsl(init_data, keep_blank_values=True))
    got = parsed.pop("hash")
    check = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    key = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    calc = hmac.new(key, check.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, got):
        raise ValueError("sig")
    age = time.time() - int(parsed["auth_date"])
    if age > max_age or age < -120:                       # eskirgan yoki kelajakdagi auth_date
        raise ValueError("stale")
    user = json.loads(parsed["user"])
    if not isinstance(user, dict) or not isinstance(user.get("id"), int) or user["id"] <= 0 or user.get("is_bot"):
        raise ValueError("user")
    return user


def auth(init_data: str, max_age: int | None = None) -> dict:
    """initData imzosi + yangilik + foydalanuvchi bo'yicha rate limit. Xato bo'lsa 401 (sababi ichki hodisa sifatida yoziladi, mijozga aytilmaydi)."""
    ip = secure.ctx().get("ip", "")
    try:
        u = _parse_init(init_data, int(max_age or secure.setting("auth_max_age_s")))
    except Exception as e:  # noqa: BLE001
        ok, _ = secure.hit("authfail", ip or "?", secure.setting("rl_fail_per_10min"), 600)
        secure.event("bad_initdata", detail=type(e).__name__ + (":" + str(e)[:20] if isinstance(e, ValueError) else ""), alert=not ok)
        raise HTTPException(401 if ok else 429, "auth")
    ok, ra = secure.hit("user", u["id"], secure.setting("rl_user_per_min"))
    if not ok:
        secure.event("rate_limit_user", actor=u["id"], detail=secure.ctx().get("path", ""))
        raise HTTPException(429, "limit")
    return u


def sign(uid: int, eid: int, exp: int, kind: str = "ep") -> str:
    p = f"{kind}.{uid}.{eid}.{exp}"
    return p + "." + hmac.new(SECRET, p.encode(), hashlib.sha256).hexdigest()[:32]


def verify(token: str, expected_kind: str = "ep"):
    try:
        parts = token.split(".")
        if len(parts) == 4:
            uid, eid, exp, sig = parts
            kind, payload = "ep", f"{uid}.{eid}.{exp}"
        else:
            kind, uid, eid, exp, sig = parts
            payload = f"{kind}.{uid}.{eid}.{exp}"
        good = hmac.new(SECRET, payload.encode(), hashlib.sha256).hexdigest()[:32]
        if kind != expected_kind or not hmac.compare_digest(good, sig) or int(exp) < time.time():
            raise ValueError
        return int(uid), int(eid)
    except Exception:
        raise HTTPException(403, "token")


# ---------- Telegram webhook ----------
@app.post("/tg/{secret}")
async def tg_hook(secret: str, request: Request, x_telegram_bot_api_secret_token: str = Header("")):
    want = runner.hook_secret()
    if not (hmac.compare_digest(secret, want) and hmac.compare_digest(x_telegram_bot_api_secret_token, want)):
        raise HTTPException(403)
    update = Update.model_validate(await request.json(), context={"bot": runner.bot})
    t = asyncio.create_task(runner.dp.feed_update(runner.bot, update))
    _tasks.add(t)
    t.add_done_callback(_tasks.discard)
    return {"ok": True}


# ---------- Mini app ----------
_T0 = time.time()
log = logging.getLogger("api")


@app.get("/health")
async def health():
    """Railway healthcheck: sir (kalit/token) qaytarmaydi. DB, disk, xotira, navbat."""
    out = {"ok": True, "uptime_s": int(time.time() - _T0)}
    try:
        db._x("SELECT 1 AS x", (), "one")
        out["db"] = "ok"
    except Exception as e:  # noqa: BLE001
        out["db"] = "xato"
        out["ok"] = False
        log.warning("health db: %s", type(e).__name__)
    try:
        d = os.path.dirname(os.path.abspath(cfg.get("storage_dir") or ".")) or "."
        u = shutil.disk_usage(d)
        out["disk_free_mb"] = u.free // 2**20
        out["disk_used_pct"] = round(100 * (u.total - u.free) / max(1, u.total), 1)
    except Exception:  # noqa: BLE001
        out["disk_free_mb"] = None
    try:
        import resource
        out["mem_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    except Exception:  # noqa: BLE001
        out["mem_mb"] = None
    import shutil as _sh
    out["ffmpeg"] = bool(_sh.which("ffmpeg") and _sh.which("ffprobe"))        # RAILPACK apt paketi o'rnatilganini ko'rsatadi
    try:
        out["queue"] = runner.queue.qsize()
    except Exception:  # noqa: BLE001
        out["queue"] = None
    try:                                   # v6.8: kunlik limit, resurs, provayder holati (kalit/token qiymatlarisiz)
        import capacity
        import provmgr
        out["daily"] = capacity.snapshot()
        r = capacity.resources()
        out["resources"] = {k: r[k] for k in ("mem_free_mb", "mem_used_pct", "load_per_core", "cpu_pct", "source")}
        out["allowed_workers"] = capacity.allowed_workers(jobs.worker_count(cfg.get("dub_workers")), r)
        out["providers"] = {n: provmgr.health(n)["state"] for n in provmgr.names()}
    except Exception:  # noqa: BLE001
        log.warning("health: kengaytirilgan ma'lumot olinmadi")
    return out


@app.get("/api/config")
async def config():
    return {"adsgram": cfg.get("adsgram_block_id") or "",
            "plans": {k: {"days": d, "stars": s} for k, (d, s) in cfg.plans().items()}}


@app.get("/api/card")
async def card(x_init_data: str = Header("")):
    """Karta orqali to'lov ma'lumoti (faqat kirgan foydalanuvchiga)."""
    auth(x_init_data)
    c = cfg.card_info()
    if not c:
        return {"enabled": False}
    bot_me = await runner.bot.me()
    pl = cfg.plans()
    return {"enabled": True, "number": cfg.fmt_card(c["number"]), "raw": c["number"], "holder": c["holder"],
            "bot": bot_me.username,
            "plans": {k: {"days": pl[k][0], "sum": v} for k, v in c["prices"].items()}}


async def _fsub_missing(uid: int, fresh: bool = False) -> list[dict]:
    """Majburiy obuna: a'zo bo'lmagan kanallar [{title, link}]. Admin tekshirilmaydi; xato/sozlama muammosi — ruxsat (fail-open)."""
    try:
        import forcesub
        if not runner.bot or cfg.is_admin(uid):
            return []
        return [{"title": c["title"], "link": c["link"]} for c in await forcesub.missing(runner.bot, uid, fresh=fresh)]
    except Exception:  # noqa: BLE001
        logging.getLogger("api").warning("majburiy obuna tekshiruvi xato — ruxsat berildi", exc_info=True)
        return []


@app.get("/api/sub")
async def sub_status(fresh: int = 0, x_init_data: str = Header("")):
    u = auth(x_init_data)
    return {"channels": await _fsub_missing(u["id"], bool(fresh))}


@app.get("/api/me")
async def me(x_init_data: str = Header("")):
    u = auth(x_init_data)
    until = db.premium_until(u["id"])
    return {"id": u["id"], "name": u.get("first_name", ""), "premium": until > time.time(),
            "until": until, "admin": cfg.is_admin(u["id"])}


@app.get("/api/ref")
async def ref(x_init_data: str = Header("")):
    u = auth(x_init_data)
    bot_me = await runner.bot.me()
    return {"link": f"https://t.me/{bot_me.username}?start=ref_{u['id']}",
            "count": db.ref_count(u["id"]), "days": cfg.get_int("ref_days", 1)}


def _remove_file(path: str | None):
    if path:
        with suppress(OSError):
            Path(path).unlink(missing_ok=True)


def _poster_url(s) -> str:
    p = s["poster"] if "poster" in s.keys() else ""
    return f"/poster/{s['id']}?v={int(Path(p).stat().st_mtime)}" if p and Path(p).is_file() else ""


@app.get("/api/categories")
async def categories_list(x_init_data: str = Header("")):
    auth(x_init_data)
    return [{"id": c["id"], "uz": c["name_uz"], "ru": c["name_ru"]} for c in db.list_categories()]


@app.get("/api/series")
async def series_list(x_init_data: str = Header("")):
    auth(x_init_data)
    return [
        {
            "id": s["id"], "uz": s["title_uz"], "ru": s["title_ru"],
            "genre": s["genre"], "category": s["category"] or "",
            "desc_uz": s["desc_uz"], "desc_ru": s["desc_ru"],
            "poster": _poster_url(s), "total": s["total_eps"], "cnt": s["cnt"],
        }
        for s in db.list_series()
    ]


@app.get("/api/series/{sid}")
async def series_one(sid: int, x_init_data: str = Header("")):
    auth(x_init_data)
    s = db.get_series(sid)
    if not s:
        raise HTTPException(404)
    eps: dict[int, list[str]] = {}
    vip: set[int] = set()
    for e in db.episodes_of(sid):
        eps.setdefault(e["ep"], []).append(e["lang"])
        if e["premium_only"]:
            vip.add(e["ep"])
    return {
        "id": sid, "uz": s["title_uz"], "ru": s["title_ru"],
        "genre": s["genre"], "category": s["category"] or "",
        "desc_uz": s["desc_uz"], "desc_ru": s["desc_ru"],
        "poster": _poster_url(s), "total": s["total_eps"],
        "episodes": [{"ep": n, "langs": l, "vip": n in vip} for n, l in sorted(eps.items())],
    }


@app.get("/poster/{sid}")
async def series_poster(sid: int):
    s = db.get_series(sid)
    p = s["poster"] if s and "poster" in s.keys() else ""
    if not p or not Path(p).is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=3600"})


_BOT_WM: str = ""


async def _bot_watermark() -> str:
    global _BOT_WM
    if _BOT_WM:
        return _BOT_WM
    if runner.bot:
        try:
            me = await runner.bot.me()
            _BOT_WM = f"@{me.username}" if me.username else (me.first_name or "Dubzo")
            return _BOT_WM
        except Exception:
            pass
    return "Dubzo"


_clog_hits: dict[int, list[float]] = {}


@app.post("/api/clog")
async def clog(body: dict, x_init_data: str = Header("")):
    """Mini App (Telegram WebView) xatolarini kuzatish: sponsor video xatolari va hokazo. Kalit/maxfiy ma'lumot qabul qilinmaydi,
    uzunlik cheklangan, foydalanuvchiga 1 daqiqada 20 tagacha."""
    uid = auth(x_init_data)["id"]
    now = time.time()
    hits = [t for t in _clog_hits.get(uid, []) if now - t < 60]
    if len(hits) >= 20:
        return {"ok": False}
    hits.append(now)
    _clog_hits[uid] = hits
    k = re.sub(r"[^\w.\-]", "_", str(body.get("k", ""))[:40])
    d = re.sub(r"[\r\n]+", " ", str(body.get("d", ""))[:300])
    logging.warning("[webview] uid=%s %s %s", uid, k, d)
    return {"ok": True}


_media_hits: dict[int, list[float]] = {}
MEDIA_FULL_PER_HOUR = 300      # soatiga "boshidan" so'rovlar (har qism 2-4 ta: pleyer + oldindan yuklash + qayta ochish). Avval 40 edi — ketma-ket tomoshada video yuklanmay "0:00" bo'lib qolardi


def _guard_media(request: Request, uid: int):
    """Mini App'dan tashqari to'g'ridan-to'g'ri yuklab olishni qiyinlashtiradi (admin istisno)."""
    if cfg.is_admin(uid):
        return
    dest = request.headers.get("sec-fetch-dest", "")
    if dest and dest not in ("video", "audio", "empty"):      # manzil qatoriga qo'yib ochish/yuklash: "document"
        raise HTTPException(403, "faqat Mini App")
    rng = request.headers.get("range", "")
    if rng in ("bytes=0-1", "bytes=0-0"):
        return                       # iOS "probe" so'rovi (2 bayt) — hisoblanmaydi
    if not rng or rng.startswith("bytes=0-"):
        now = time.time()
        hits = [x for x in _media_hits.get(uid, []) if now - x < 3600]
        if len(hits) >= MEDIA_FULL_PER_HOUR:
            raise HTTPException(429, "limit")
        hits.append(now)
        _media_hits[uid] = hits


def _media_response(path: str) -> FileResponse:
    return FileResponse(path, media_type="video/mp4", headers={
        "Cache-Control": "private, max-age=3600", "Content-Disposition": "inline",
        "X-Content-Type-Options": "nosniff", "Cross-Origin-Resource-Policy": "same-origin",
        "Referrer-Policy": "no-referrer"})


def _ad_dir() -> Path:
    return Path(cfg.get("storage_dir")) / "ads"


def _effective_slots() -> list[dict]:
    """Admin sozlagan slotlar; bo'sh bo'lsa eski xulq: umumiy Adsgram block_id bilan video oldidan reklama."""
    slots, _ = ads.parse_slots(cfg.get("ad_slots"))
    if not slots and cfg.get("adsgram_block_id"):
        slots, _ = ads.parse_slots([{"id": "default_pre", "position": "pre", "network": "adsgram",
                                      "block_id": cfg.get("adsgram_block_id")}])
    return slots


_ad_dur_cache: dict[str, float] = {}


def _ad_file_duration(file: str) -> float:
    if file not in _ad_dur_cache:
        p = _ad_dir() / f"{file}.mp4"
        try:
            _ad_dur_cache[file] = webvideo.probe(str(p))["duration"] if p.exists() else 0.0
        except Exception:
            _ad_dur_cache[file] = 0.0
    return _ad_dur_cache[file]


_bg_tasks: set = set()
_web_ready: dict[str, float] = {}          # yo'l -> tayyorlangan paytdagi mtime (qayta tekshirmaslik uchun)
_web_locks: dict[str, asyncio.Lock] = {}


async def _ensure_ready(path: str) -> float:
    """Berishdan OLDIN video brauzer uchun tayyorligini kafolatlaydi (moov boshida + brauzer kodeki).
    Eski/boshqa yo'l bilan kelgan fayllar ham "0:00 / 0:00" bo'lib qolmasin. Davomiylikni qaytaradi (0 = noma'lum)."""
    try:
        mt = os.path.getmtime(path)
    except OSError:
        return 0.0
    if _web_ready.get(path) == mt:
        return 0.0
    lock = _web_locks.setdefault(path, asyncio.Lock())
    async with lock:
        try:
            if _web_ready.get(path) == os.path.getmtime(path):
                return 0.0
            r = await asyncio.to_thread(webvideo.ensure_web_ready, path)
            _web_ready[path] = os.path.getmtime(path)
            return float(r["duration"])
        except Exception:
            logging.getLogger("api").warning("video tayyorlanmadi: %s", path, exc_info=True)
            return 0.0


async def _prep_ad(path: str):
    """Reklama videosi: avval brauzerga tayyorlash, so'ng (yoqilgan bo'lsa) joy tejash uchun siqish."""
    await _ensure_ready(path)
    if str(cfg.get("store_compress", "1")) == "1":
        try:
            r = await asyncio.to_thread(webvideo.compress_for_storage, path)
            if r["action"] == "compressed":
                _web_ready.pop(path, None)
        except Exception:
            logging.getLogger("api").warning("reklama siqilmadi: %s", path, exc_info=True)


async def _episode_duration(ep) -> float:
    fixed = await _ensure_ready(ep["path"])
    d = float(ep["duration"] or 0) if "duration" in ep.keys() else 0.0
    if fixed > 0 and abs(fixed - d) > 0.5:
        d = fixed
        db.set_episode_duration(ep["id"], d)
    if d > 0:
        return d
    try:
        d = (await asyncio.to_thread(webvideo.probe, ep["path"]))["duration"]
        db.set_episode_duration(ep["id"], d)
    except Exception:
        d = 0.0
    return d


def _sponsor_payload(uid: int, slot: dict) -> dict:
    dur = _ad_file_duration(slot["file"]) or slot.get("duration", 0)
    return {"id": slot["id"], "url": f"/s/{ads.make_media_token(SECRET, uid, slot['file'])}", "duration": dur,
            "skip_after": slot["skip_after"], "link": slot.get("link", "")}


async def _play_response(u: dict, eid: int, url: str, duration: float, extra_pass: str = "") -> dict:
    premium, admin = db.is_premium(u["id"]), cfg.is_admin(u["id"])
    plan = ads.plan_for(_effective_slots(), duration, premium, admin)
    for item in plan["slots"]:
        if item["network"] == "video":
            item["sponsor"] = _sponsor_payload(u["id"], item)
        fb = item.get("fallback_slot")
        if fb and fb["network"] == "video":
            fb["sponsor"] = _sponsor_payload(u["id"], fb)
    return {"url": url, "duration": duration, "ads": bool(plan["slots"]), "plan": plan,
            "watermark": await _bot_watermark()}


_sub_cache: dict[int, tuple[float, bool]] = {}


def _gate_on() -> bool:
    return str(cfg.get("gate_on", "0")).lower() in ("1", "on", "true")


async def _is_subscribed(uid: int) -> bool | None:
    """True/False; None = tekshirib bo'lmadi (kanal yo'q yoki bot kanalda admin emas) — shunda 'obuna' usuli o'chiriladi."""
    ch = runner.parse_chat_id(cfg.get("gate_channel"))
    if ch is None or not runner.bot:
        return None
    hit = _sub_cache.get(uid)
    if hit and time.time() - hit[0] < (120 if hit[1] else 8):
        return hit[1]
    try:
        m = await runner.bot.get_chat_member(ch, uid)
        ok = getattr(m, "status", "") in ("creator", "administrator", "member") or (
            getattr(m, "status", "") == "restricted" and getattr(m, "is_member", False))
    except Exception:
        logging.getLogger("api").warning("obunani tekshirib bo'lmadi (bot kanalda adminmi?)", exc_info=True)
        return None
    _sub_cache[uid] = (time.time(), ok)
    return ok


def _gate_ad_slot() -> dict | None:
    sl = _effective_slots()
    g = ads.gated_pre(sl)
    if g:
        return g
    return next((s for s in sl if s["enabled"] and s["network"] == "video" and s["position"] == "pre"), None) \
        or next((s for s in sl if s["enabled"] and s["network"] == "video"), None)


def _channel_link() -> str:
    ch = str(cfg.get("gate_channel") or "")
    return f"https://t.me/{ch[1:]}" if ch.startswith("@") else ""


async def _gate_check(u: dict, eid: int, pass_: str) -> dict | None:
    """Ko'rish eshigi. None = o'tkazish; dict = qulflangan javob (mijoz tanlov oynasini ko'rsatadi)."""
    if not _gate_on():
        return None
    uid = u["id"]
    if db.is_premium(uid) or cfg.is_admin(uid) or ads.check_pass(SECRET, pass_, uid, eid):
        return None
    methods = [x.strip() for x in str(cfg.get("gate_methods") or "pay,sub,ad").lower().split(",") if x.strip()]
    if "sub" in methods:
        sub = await _is_subscribed(uid)
        if sub:
            return None
        if sub is None or not _channel_link():
            methods.remove("sub")
    slot = _gate_ad_slot() if "ad" in methods else None
    if "ad" in methods and not slot:
        methods.remove("ad")
    if "pay" in methods and not cfg.plans():
        methods.remove("pay")
    if not methods:          # hech qanday usul yo'q: foydalanuvchini qulflab qo'ymaymiz
        return None
    out = {"locked": True, "gate": {"methods": methods, "channel": _channel_link()}}
    if slot:
        out["sponsor"] = _sponsor_payload(uid, slot)
        out["ad_token"] = ads.make_ad_token(SECRET, uid, eid, slot["id"])
    return out


@app.post("/api/play")
async def play(body: dict, x_init_data: str = Header("")):
    u = auth(x_init_data)
    if await _fsub_missing(u["id"]):
        raise HTTPException(403, "subscribe")          # majburiy obuna: video manzili BERILMAYDI (mijoz obuna oynasini ko'rsatadi)
    ep = db.get_episode(int(body["series"]), int(body["ep"]), body.get("lang", "uz"))
    if not ep:
        raise HTTPException(404)
    dur = await _episode_duration(ep)
    premium, admin = db.is_premium(u["id"]), cfg.is_admin(u["id"])
    if ep["premium_only"] and not (premium or admin):
        # Faqat Premium: obuna/reklama o'tkazmaydi — faqat to'lov (Stars yoki karta)
        return {"locked": True, "duration": dur, "gate": {"methods": ["pay"], "vip": True, "channel": ""}}
    locked = await _gate_check(u, ep["id"], str(body.get("pass") or ""))
    if locked:
        locked["duration"] = dur
        return locked
    gate = None if (premium or admin or _gate_on()) else ads.gated_pre(_effective_slots())
    if gate and not ads.check_pass(SECRET, str(body.get("pass") or ""), u["id"], ep["id"]):
        # Server majburlaydi: reklama ko'rilmaguncha video manzili BERILMAYDI
        return {"locked": True, "duration": dur, "sponsor": _sponsor_payload(u["id"], gate),
                "ad_token": ads.make_ad_token(SECRET, u["id"], ep["id"], gate["id"])}
    token = sign(u["id"], ep["id"], int(time.time()) + 7200)
    r = await _play_response(u, ep["id"], f"/media/{token}", dur)
    if _gate_on() and not (premium or admin):     # eshikdan o'tdi (obuna/reklama): pre-roll video qayta ko'rsatilmasin
        r["plan"]["slots"] = [x for x in r["plan"]["slots"] if not (x["position"] == "pre" and x["network"] == "video")]
    if gate:    # pre-roll allaqachon ko'rildi: mijoz uni qayta ko'rsatmasin
        r["plan"]["slots"] = [x for x in r["plan"]["slots"] if x["id"] != gate["id"]]
    return r


@app.post("/api/ad_done")
async def ad_done(body: dict, x_init_data: str = Header("")):
    """Sponsor videosi ko'rilganini tasdiqlash: token berilganidan beri yetarli vaqt o'tgan bo'lishi kerak."""
    u = auth(x_init_data)
    token = str(body.get("ad_token") or "")
    try:
        eid = int(token.split(".")[2])
        slot_id = token.split(".")[3]
    except (IndexError, ValueError):
        raise HTTPException(400, "token")
    slot = next((s for s in _effective_slots() if s["id"] == slot_id), None)
    if not slot or slot["network"] != "video":
        raise HTTPException(404)
    dur = _ad_file_duration(slot["file"]) or slot.get("duration", 0) or 5
    need = slot["skip_after"] if slot["skip_after"] else max(2.0, dur - 1.5)
    if not ads.redeem_ad_token(SECRET, token, u["id"], need):
        raise HTTPException(425, "hali ko'rilmadi")
    return {"pass": ads.make_pass(SECRET, u["id"], eid)}


@app.get("/media/{token}")
async def media(token: str, request: Request):
    uid, eid = verify(token, "ep")
    _guard_media(request, uid)
    ep = db.episode_by_id(eid)
    if not ep or not Path(ep["path"]).exists():
        raise HTTPException(404)
    return _media_response(ep["path"])


@app.get("/s/{token}")
async def sponsor_media(token: str, request: Request):
    """Sponsor video: neytral manzil (reklama bloklovchi ro'yxatlariga tushmasligi uchun 'ad' so'zi yo'q)."""
    file = ads.check_media_token(SECRET, token)
    p = _ad_dir() / f"{file}.mp4" if file else None
    if not p or not p.exists():
        raise HTTPException(404)
    await _ensure_ready(str(p))          # yuklashdan keyin fonda tayyorlanayotgan bo'lsa, tayyor bo'lguncha kutadi
    return _media_response(str(p))


@app.get("/api/dubs")
async def dubs_list(x_init_data: str = Header("")):
    u = auth(x_init_data)
    rows = db.list_dubs(u["id"])
    return [
        {"id": d["id"], "title": d["title"], "target": d["target"], "mode": d["mode"],
         "duration": d["duration"], "created": d["created"]}
        for d in rows if Path(d["path"]).exists()
    ]


@app.post("/api/play_dub")
async def play_dub(body: dict, x_init_data: str = Header("")):
    u = auth(x_init_data)
    if await _fsub_missing(u["id"]):
        raise HTTPException(403, "subscribe")
    try:
        did = int(body.get("id"))
    except (TypeError, ValueError):
        raise HTTPException(400, "id")
    d = db.get_dub(did)
    if not d or not Path(d["path"]).exists():
        raise HTTPException(404)
    if d["user_id"] != u["id"] and not cfg.is_admin(u["id"]):
        raise HTTPException(403)
    fixed = await _ensure_ready(d["path"])
    dur = float(d["duration"] or 0)
    if fixed > 0 and abs(fixed - dur) > 0.5:
        dur = fixed
        db.set_dub_duration(d["id"], dur)
    if dur <= 0:
        try:
            dur = (await asyncio.to_thread(webvideo.probe, d["path"]))["duration"]
            db.set_dub_duration(d["id"], dur)
        except Exception:
            dur = 0.0
    token = sign(u["id"], d["id"], int(time.time()) + 7200, kind="dub")
    return await _play_response(u, d["id"], f"/media_dub/{token}", dur)


@app.get("/media_dub/{token}")
async def media_dub(token: str, request: Request):
    uid, did = verify(token, "dub")
    _guard_media(request, uid)
    d = db.get_dub(did)
    if not d or not Path(d["path"]).exists():
        raise HTTPException(404)
    return _media_response(d["path"])


@app.post("/api/dubs/{did}/rename")
async def dub_rename(did: int, body: dict, x_init_data: str = Header("")):
    u = auth(x_init_data)
    d = db.get_dub(did)
    if not d:
        raise HTTPException(404)
    if d["user_id"] != u["id"] and not cfg.is_admin(u["id"]):
        raise HTTPException(403)
    title = str(body.get("title") or "").strip()[:80]
    if not title:
        raise HTTPException(400, "empty title")
    db.update_dub(did, title)
    return {"ok": True, "title": title}


@app.delete("/api/dubs/{did}")
async def dub_delete(did: int, x_init_data: str = Header("")):
    u = auth(x_init_data)
    d = db.get_dub(did)
    if not d:
        raise HTTPException(404)
    if d["user_id"] != u["id"] and not cfg.is_admin(u["id"]):
        raise HTTPException(403)
    path = db.delete_dub(did)
    _remove_file(path)
    return {"ok": True}


@app.post("/api/invoice")
async def invoice(body: dict, x_init_data: str = Header("")):
    u = auth(x_init_data)
    days, stars = cfg.plans().get(body.get("plan"), (None, None))
    if not days:
        raise HTTPException(400)
    link = await runner.bot.create_invoice_link(
        title="Dubzo Premium", description=f"{days} kun / дней — reklamasiz / без рекламы",
        payload=f"premium:{days}:{u['id']}", currency="XTR",
        prices=[LabeledPrice(label="Premium", amount=stars)])
    return {"link": link}


def admin_auth(init_data: str) -> dict:
    """Har bir admin API so'rovida SERVER tomonda: imzo + yangi initData (<= admin_auth_max_age_s) + admin huquqi + admin rate limit.
    Ruxsatsiz urinish xavfsizlik hodisasi (adminlarga ogohlantirish) va audit yozuvi sifatida qayd etiladi. Muvaffaqiyatli o'zgartiruvchi so'rovlar audit qilinadi."""
    u = auth(init_data)
    try:                                                   # admin uchun initData yangiroq bo'lishi shart (imzo auth() da allaqachon tekshirilgan)
        ad = int(dict(parse_qsl(init_data)).get("auth_date", ""))
        if time.time() - ad > int(secure.setting("admin_auth_max_age_s")):
            secure.event("admin_stale_auth", actor=u["id"], detail=secure.ctx().get("path", ""))
            raise HTTPException(401, "auth")
    except (ValueError, TypeError):
        pass
    c = secure.ctx()
    if not cfg.is_admin(u["id"]):
        secure.event("admin_denied", actor=u["id"], detail=f"{c.get('method','')} {c.get('path','')[:60]}", alert=True)
        secure.audit(u["id"], "admin_denied", c.get("path", ""), "", False)
        raise HTTPException(403, "admin")
    ok, _ = secure.hit("admin", u["id"], secure.setting("rl_admin_per_min"))
    if not ok:
        secure.event("rate_limit_admin", actor=u["id"], detail=c.get("path", ""))
        raise HTTPException(429, "limit")
    if c.get("method", "GET") not in ("GET", "HEAD", "OPTIONS"):
        secure.audit(u["id"], "admin_" + c.get("method", "").lower(), c.get("path", "")[:80])
    return u


@app.get("/api/admin/overview")
async def admin_overview(x_init_data: str = Header("")):
    admin_auth(x_init_data)
    settings = {k: cfg.mask_value(k, cfg.get(k)) if k in cfg.SECRETS else (cfg.get(k) or "")
                for k in sorted(cfg.EDITABLE)}
    series_rows = []
    for s in db.list_series():
        eps = [{"id": e["id"], "ep": e["ep"], "lang": e["lang"], "vip": bool(e["premium_only"])} for e in db.episodes_of(s["id"])]
        n_all, n_vip = db.premium_summary(s["id"])
        series_rows.append({
            "id": s["id"], "uz": s["title_uz"], "ru": s["title_ru"],
            "genre": s["genre"] or "", "category": s["category"] or "",
            "desc_uz": s["desc_uz"] or "", "desc_ru": s["desc_ru"] or "",
            "poster": _poster_url(s), "cnt": s["cnt"], "total": s["total_eps"],
            "episodes": eps, "vip_n": n_vip, "vip_total": n_all, "vipfrom": db.premium_rule(s["id"]),
        })
    return {
        "stats": {**db.stats(), "queue": runner.queue.qsize()},
        "backend": pipeline.select_backend(),
        "ready": pipeline.is_ready(),
        "settings": settings,
        "hook": await runner.hook_info(),
        "dub_langs": cfg.dub_langs(),
        "categories": [{"id": c["id"], "uz": c["name_uz"], "ru": c["name_ru"]} for c in db.list_categories()],
        "requests": [{"id": r["id"], "user_id": r["user_id"], "title": r["title"]} for r in db.open_requests()],
        "series": series_rows,
    }


@app.post("/api/admin/setting")
async def admin_setting(body: dict, x_init_data: str = Header("")):
    admin_u = admin_auth(x_init_data)
    k = str(body.get("key") or "").strip().lower()
    v = str(body.get("value") or "").strip()
    if k not in cfg.EDITABLE:
        raise HTTPException(400, "invalid key")
    secure.audit(admin_u["id"], "setting", k, "(secret)" if k in cfg.SECRETS else v[:60])
    if k == "dub_backend" and v.lower() not in ("auto", "cloud", "local"):
        raise HTTPException(400, "invalid dub_backend")
    if k in cfg.SECRETS:
        v = v.strip("'\"")
        if not v or "…" in v or v == "***":
            raise HTTPException(400, "invalid secret")
    cfg.put(k, v)
    resp = {"ok": True, "key": k, "value": cfg.mask_value(k, v)}
    if k == "elevenlabs_api_key":
        resp["elevenlabs"] = await cloud_dub.check_elevenlabs_key(v)
    return resp


@app.post("/api/admin/request_done")
async def admin_request_done(body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    r = db.close_request(int(body["id"]))
    if not r:
        raise HTTPException(404)
    if runner.bot:
        try:
            lang = db.get_lang(r["user_id"]) or "uz"
            await runner.bot.send_message(r["user_id"], t(lang, "req_done", title=r["title"]))
        except Exception:
            pass
    return {"ok": True}


@app.post("/api/admin/premium")
async def admin_premium(body: dict, x_init_data: str = Header("")):
    """Serial/qism Premium boshqaruvi (faqat admin; server tomonida tekshiriladi).
    mode: all (hammasi Premium, yangi qismlar ham) | free (hammasi bepul) | from (first_free gacha bepul, qolgani Premium) |
          eps (eps ro'yxatidagi qismlar uchun flag: true/false)."""
    admin_auth(x_init_data)
    try:
        sid = int(body.get("series"))
    except (TypeError, ValueError):
        raise HTTPException(400, "series")
    if not db.get_series(sid):
        raise HTTPException(404, "serial topilmadi")
    mode = str(body.get("mode") or "")
    if mode == "all":
        db.set_premium_from(sid, 0)
    elif mode == "free":
        db.set_premium_only(sid, None, False)
    elif mode == "from":
        try:
            n = int(body.get("first_free"))
        except (TypeError, ValueError):
            raise HTTPException(400, "first_free")
        if n < 0 or n > 5000:
            raise HTTPException(400, "first_free oralig'i")
        db.set_premium_from(sid, n)
    elif mode == "eps":
        eps = body.get("eps")
        if not isinstance(eps, list) or not eps or len(eps) > 500 or not all(isinstance(x, int) for x in eps):
            raise HTTPException(400, "eps")
        for x in eps:
            db.set_premium_only(sid, x, bool(body.get("flag")))
    else:
        raise HTTPException(400, "mode")
    n_all, n_vip = db.premium_summary(sid)
    return {"ok": True, "total": n_all, "vip": n_vip, "vipfrom": db.premium_rule(sid)}


@app.post("/api/admin/grant")
async def admin_grant(body: dict, x_init_data: str = Header("")):
    a = admin_auth(x_init_data)
    try:
        uid, days = int(body["user_id"]), int(body["days"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "user_id/days")
    if uid <= 0 or days < -1 or days > 3650:
        raise HTTPException(400, "oraliq")
    secure.audit(a["id"], "premium_grant", str(uid), f"days={days}")
    if days > 0:
        until = db.add_premium(uid, days)
    else:
        db.revoke_premium(uid)
        until = 0
    return {"ok": True, "until": until}


@app.post("/api/admin/series")
async def admin_series(body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    import textutil
    d_uz, d_ru = await textutil.fill_missing(str(body.get("desc_uz") or ""), str(body.get("desc_ru") or ""))
    sid = db.create_series(
        str(body["title_uz"]).strip(),
        str(body.get("title_ru") or body["title_uz"]).strip(),
        str(body.get("genre") or "").strip(),
        int(body.get("total_eps") or 0),
        category=str(body.get("category") or "").strip(),
        desc_uz=d_uz,
        desc_ru=d_ru,
    )
    library.schedule_series_backup(sid)
    return {"ok": True, "id": sid}


@app.post("/api/admin/series/{sid}/update")
async def admin_series_update(sid: int, body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    if not db.get_series(sid):
        raise HTTPException(404)
    db.update_series(
        sid,
        title_uz=str(body["title_uz"]).strip() if "title_uz" in body else None,
        title_ru=str(body["title_ru"]).strip() if "title_ru" in body else None,
        genre=str(body["genre"]).strip() if "genre" in body else None,
        category=str(body["category"]).strip() if "category" in body else None,
        desc_uz=str(body["desc_uz"]).strip() if "desc_uz" in body else None,
        desc_ru=str(body["desc_ru"]).strip() if "desc_ru" in body else None,
        total_eps=int(body["total_eps"]) if "total_eps" in body and str(body["total_eps"]).strip().isdigit() else None,
    )
    library.schedule_series_backup(sid)
    return {"ok": True}


@app.delete("/api/admin/series/{sid}")
async def admin_series_delete(sid: int, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    paths = db.delete_series(sid)
    if not paths and not db.get_series(sid):
        # bo'sh serial o'chirilgan bo'lsa ham ok qaytaramiz
        pass
    for p in paths:
        _remove_file(p)
    return {"ok": True}


@app.post("/api/admin/poster/{sid}")
async def admin_poster_upload(sid: int, body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    s = db.get_series(sid)
    if not s:
        raise HTTPException(404)
    raw = str(body.get("data") or "")
    ext = "jpg"
    if raw.startswith("data:image/"):
        head, _, raw = raw.partition(",")
        mime_ext = head.split(";")[0].split("/")[-1].lower()
        if mime_ext in ("jpeg", "jpg", "png", "webp"):
            ext = "jpg" if mime_ext == "jpeg" else mime_ext
    try:
        img_bytes = base64.b64decode(raw, validate=True)
    except Exception:
        raise HTTPException(400, "invalid image")
    if not img_bytes or len(img_bytes) > 10 * 1024 * 1024:
        raise HTTPException(400, "image size")
    dest = Path(cfg.get("storage_dir")) / "posters" / f"s{sid}.{ext}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if s["poster"] and s["poster"] != str(dest):
        _remove_file(s["poster"])
    dest.write_bytes(img_bytes)
    db.update_series(sid, poster=str(dest))
    library.schedule_series_backup(sid)
    return {"ok": True, "poster": f"/poster/{sid}?v={int(time.time())}"}


@app.delete("/api/admin/poster/{sid}")
async def admin_poster_delete(sid: int, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    s = db.get_series(sid)
    if not s:
        raise HTTPException(404)
    _remove_file(s["poster"])
    db.update_series(sid, poster="")
    return {"ok": True}


@app.delete("/api/admin/episode/{eid}")
async def admin_episode_delete(eid: int, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    path = db.delete_episode(eid)
    if path is None:
        raise HTTPException(404)
    _remove_file(path)
    return {"ok": True}


# ---------- Admin: bot rejimi (webhook / polling) ----------
@app.post("/api/admin/mode")
async def admin_mode(body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    try:
        msg = await runner.apply_mode(str(body.get("mode") or ""), str(body.get("url") or ""))
    except RuntimeError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(400, f"{type(e).__name__}: {e}")
    return {"ok": True, "message": msg, "hook": await runner.hook_info()}


# ---------- Admin: serialga katta video yuklash (bo'laklab, Telegram 20 MB chegarasiz) ----------


_UP_ID = re.compile(r"^[A-Za-z0-9_-]{8,48}$")
MAX_CHUNK = 16 * 1024 * 1024


def _part_path(uid: int, up_id: str) -> Path:
    if not _UP_ID.match(up_id or ""):
        raise HTTPException(400, "upload id")
    return Path(cfg.get("storage_dir")) / "uploads" / f"{uid}_{up_id}.part"


def _cleanup_old_parts():
    d = Path(cfg.get("storage_dir")) / "uploads"
    if not d.is_dir():
        return
    for f in d.glob("*.part"):
        with suppress(OSError):
            if time.time() - f.stat().st_mtime > 86400:
                f.unlink()


@app.post("/api/admin/upload/chunk")
async def admin_upload_chunk(request: Request, up: str, off: int, total: int, x_init_data: str = Header("")):
    """Bitta bo'lak (binary body). off hozirgi hajmga teng bo'lishi shart; aks holda server haqiqiy hajmni qaytaradi."""
    u = admin_auth(x_init_data)
    max_mb = cfg.get_int("max_upload_mb", 3000)
    if total <= 0 or total > max_mb * 1024 * 1024:
        raise HTTPException(413, f"max {max_mb} MB")
    part = _part_path(u["id"], up)
    part.parent.mkdir(parents=True, exist_ok=True)
    have_now = part.stat().st_size if (part.exists() and off > 0) else 0
    free = shutil.disk_usage(part.parent).free
    need = int((total - have_now) * 1.3) + 50 * 1024 * 1024           # video + qayta o'rash uchun zaxira
    if free < need:
        raise HTTPException(507, f"Diskda joy yetarli emas: bo'sh {free // 1048576} MB, kerak ~{need // 1048576} MB. "
                                 "Railway → Volume hajmini oshiring yoki eski qismlarni o'chiring")
    if off == 0:
        await asyncio.to_thread(_cleanup_old_parts)
        part.write_bytes(b"")
    have = part.stat().st_size if part.exists() else 0
    if off != have:
        raise HTTPException(409, str(have))
    got = 0
    with open(part, "ab") as f:
        async for chunk in request.stream():
            got += len(chunk)
            if got > MAX_CHUNK or have + got > total:
                raise HTTPException(413, "chunk too large")
            f.write(chunk)
    return {"ok": True, "size": have + got}


@app.get("/api/admin/upload/status")
async def admin_upload_status(up: str, x_init_data: str = Header("")):
    u = admin_auth(x_init_data)
    part = _part_path(u["id"], up)
    return {"size": part.stat().st_size if part.exists() else 0}


@app.post("/api/admin/upload/finish")
async def admin_upload_finish(body: dict, x_init_data: str = Header("")):
    u = admin_auth(x_init_data)
    part = _part_path(u["id"], str(body.get("up") or ""))
    if str(body.get("kind") or "") == "ad":      # sponsor (reklama) videosi: katalogga emas, storage/ads ga
        fid = str(body.get("file") or "")
        total = int(body.get("total") or 0)
        if not ads._ID.match(fid) or not part.exists() or part.stat().st_size != total or total <= 0:
            raise HTTPException(409, "fayl to'liq emas yoki id noto'g'ri")
        _ad_dir().mkdir(parents=True, exist_ok=True)
        dst = _ad_dir() / f"{fid}.mp4"
        bak = dst.with_suffix(".bak") if dst.exists() else None      # shu id bilan eski sponsor bo'lsa — almashtirish; xato bo'lsa qaytariladi
        if bak:
            await asyncio.to_thread(dst.replace, bak)
        await asyncio.to_thread(part.replace, dst)

        def _undo():
            dst.unlink(missing_ok=True)
            if bak and bak.exists():
                bak.replace(dst)
        try:
            info = await asyncio.to_thread(webvideo.probe, str(dst))        # tez: faqat o'qish
        except Exception:
            _undo()
            raise HTTPException(422, "video o'qilmadi (ffprobe)")
        try:      # takror video rad etiladi; yangi video "pre" slotga biriktiriladi (qo'lda JSON yozish shart emas)
            await asyncio.to_thread(sponsor.attach, fid)
        except ValueError as e:
            _undo()
            raise HTTPException(409, str(e))
        if bak:
            bak.unlink(missing_ok=True)
        # Og'ir qism (faststart/qayta kodlash) fonda: so'rov proksi vaqt chegarasiga (~5 daqiqa) tushib qolmasin
        task = asyncio.create_task(_prep_ad(str(dst)))
        _bg_tasks.add(task)
        task.add_done_callback(_bg_tasks.discard)
        _ad_dur_cache.pop(fid, None)
        return {"ok": True, "file": fid, "duration": info["duration"]}
    sid, ep = int(body.get("series") or 0), int(body.get("ep") or 0)
    lang = str(body.get("lang") or "uz")
    kind = str(body.get("kind") or "dub")
    total = int(body.get("total") or 0)
    if not db.get_series(sid):
        raise HTTPException(404, "serial topilmadi")
    if ep < 1 or lang not in ("uz", "ru") or kind not in ("raw", "dub", "dubonly"):
        raise HTTPException(400, "parametrlar")
    if not part.exists() or part.stat().st_size != total or total <= 0:
        raise HTTPException(409, "fayl to'liq emas")
    if kind != "raw" and not pipeline.is_ready():
        raise HTTPException(400, "Dublyaj tayyor emas (GROQ_API_KEY)")
    mode = {"raw": "raw", "dub": "bg", "dubonly": "only"}[kind]
    final = part.with_suffix(".mp4")
    await asyncio.to_thread(part.replace, final)
    import capacity
    try:
        await runner.queue.put(runner.Job(u["id"], u["id"], "uz", "", lang, mode, sid, ep, local_path=str(final)))
    except capacity.DailyCapReached as e:
        final.unlink(missing_ok=True)
        raise HTTPException(429, "daily_cap") from e
    return {"ok": True, "queued": runner.queue.qsize()}


@app.get("/api/banners")
async def banners(pos: str = "banner", x_init_data: str = Header("")):
    """Mini App bannerlari: banner (bosh sahifa tepasi), list (katalog orasida), detail (serial sahifasi).
    Premium/admin uchun bo'sh."""
    u = auth(x_init_data)
    if pos not in ads.BANNER_POSITIONS:
        pos = "banner"
    plan = ads.plan_for(_effective_slots(), 0, db.is_premium(u["id"]), cfg.is_admin(u["id"]))
    return [b for b in plan["banner"] if b["position"] == pos and b["network"] in ("image", "html", "text")]


@app.get("/api/ads/placements")
async def ads_placements(pl: str = "", x_init_data: str = Header("")):
    """v6.23: Mini App reklama joylari (bir sahifa uchun bir nechta). Premium/admin/xato -> bo'sh: Mini App har doim normal ishlaydi."""
    u = auth(x_init_data)
    try:
        names = [x for x in pl.split(",") if x][:10] or list(adplat.PLACEMENTS)
        premium, admin = db.is_premium(u["id"]), cfg.is_admin(u["id"])
        if premium or admin:
            return {"placements": {}}
        states = {n: dict(db.mini_ad_get(u["id"], n) or {}) for n in names if n in adplat.PLACEMENTS}
        res = adplat.select_many(adplat.load(), names, premium=False, admin=False, states=states, day=_today())
        for r in res.values():
            for it in r["items"] + list(r["fallback"].values()):
                if it.get("network") == "video" and it.get("file"):
                    it["video"] = f"/s/{ads.make_media_token(SECRET, u['id'], it['file'])}"
        return {"placements": res}
    except Exception:  # noqa: BLE001
        logging.getLogger("api").warning("reklama joylari olinmadi", exc_info=True)
        return {"placements": {}}


def _adplat_admin_view(days: int = 7) -> dict:
    cfgd = adplat.load()
    since = (datetime_now_tz() - timedelta(days=max(1, min(90, days)) - 1)).strftime("%Y-%m-%d")
    raw = [{"ad": r["ad_id"], "surface": r["surface"], "kind": r["kind"], "n": r["n"]} for r in db.ad_stats(since) if r["surface"].startswith("pl_")]
    rows = adplat.status_rows(cfgd, raw)
    per_pl: dict = {}
    for r in rows:
        for pn in str(r["placement"]).split(","):
            a = per_pl.setdefault(pn, {"view": 0, "click": 0, "error": 0})
            for k in ("view", "click", "error"):
                a[k] += r[k]
    for a in per_pl.values():
        a["ctr"] = round(100 * a["click"] / a["view"], 2) if a["view"] else 0.0
    return {"config": cfgd, "placements": [{"id": p, "label": adplat.PLACEMENT_LABEL[p]} for p in adplat.PLACEMENTS], "networks": list(adplat.NETWORKS),
            "legacy": adplat.legacy_view(), "backups": [dict(b) for b in db.ad_backup_list(15)], "stats": rows, "by_placement": per_pl, "since": since,
            "down": [p["id"] for p in cfgd["platforms"] if adplat.platform_down(p["id"])]}


@app.get("/api/admin/adplat")
async def admin_adplat_get(days: int = 7, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    adplat.ensure_baseline_backup()
    return _adplat_admin_view(days)


@app.post("/api/admin/adplat")
async def admin_adplat_set(body: dict, x_init_data: str = Header("")):
    a = admin_auth(x_init_data)
    cfgd, errors, bid = adplat.save(body.get("config") if body.get("config") is not None else body.get("raw") or {}, a["id"], "admin")
    for it in cfgd["items"]:
        if it["network"] == "video" and not (_ad_dir() / f"{it['file']}.mp4").exists():
            errors.append(f"{it['id']}: '{it['file']}' reklama fayli yuklanmagan")
    secure.audit(a["id"], "adplat_save", f"backup#{bid}", f"platforms={len(cfgd['platforms'])} items={len(cfgd['items'])} errors={len(errors)}")
    return {"ok": not errors, "errors": errors, "backup": bid, "config": cfgd}


@app.post("/api/admin/adplat/restore")
async def admin_adplat_restore(body: dict, x_init_data: str = Header("")):
    a = admin_auth(x_init_data)
    ok = adplat.restore(int(body.get("id") or 0), a["id"], str(body.get("scope") or "all"))
    secure.audit(a["id"], "adplat_restore", str(body.get("id")), str(body.get("scope") or "all"), ok)
    if not ok:
        raise HTTPException(404, "zaxira topilmadi")
    return {"ok": True}


@app.post("/api/admin/adplat/legacy")
async def admin_adplat_legacy(body: dict, x_init_data: str = Header("")):
    a = admin_auth(x_init_data)
    sid = str(body.get("id") or "")
    if not ads._ID.match(sid):
        raise HTTPException(400, "invalid")
    ok = adplat.legacy_toggle(sid, bool(body.get("enabled")), a["id"])
    secure.audit(a["id"], "adplat_legacy_toggle", sid, str(bool(body.get("enabled"))), ok)
    if not ok:
        raise HTTPException(404, "slot topilmadi")
    return {"ok": True}


@app.get("/api/admin/queue")
async def admin_queue(x_init_data: str = Header("")):
    admin_auth(x_init_data)
    snap = jobs.tracker.snapshot(runner.queue.qsize())
    snap["workers"] = jobs.worker_count(cfg.get("dub_workers"))
    return snap


@app.get("/api/admin/ads")
async def admin_ads_get(x_init_data: str = Header("")):
    admin_auth(x_init_data)
    files = []
    if _ad_dir().is_dir():
        for f in sorted(_ad_dir().glob("*.mp4")):
            files.append({"file": f.stem, "duration": round(_ad_file_duration(f.stem), 1), "mb": round(f.stat().st_size / 1048576, 1)})
    return {"raw": cfg.get("ad_slots") or "[]", "files": files, "positions": list(ads.POSITIONS), "networks": list(ads.NETWORKS)}


@app.post("/api/admin/ads")
async def admin_ads_set(body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    slots, errors = ads.parse_slots(str(body.get("raw") or "[]"))
    for sl in slots:
        if sl["network"] == "video" and not (_ad_dir() / f"{sl['file']}.mp4").exists():
            errors.append(f"{sl['id']}: '{sl['file']}' reklama fayli yuklanmagan")
    if errors and not body.get("force"):
        return {"ok": False, "errors": errors}
    db.set_setting("ad_slots", json.dumps(slots, ensure_ascii=False))
    return {"ok": True, "saved": len(slots), "errors": errors}


@app.delete("/api/admin/ads/file/{fid}")
async def admin_ads_file_delete(fid: str, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    if not ads._ID.match(fid):
        raise HTTPException(400)
    # slot + fayl + hash birga o'chadi (avval faqat fayl o'chib, slot "yuklanmagan fayl"ga ishora qilib qolardi)
    slots, _ = ads.parse_slots(cfg.get("ad_slots") or "[]")
    ids = {x["id"] for x in slots if x.get("file") == fid} | {fid}
    removed = False
    for sid_ in ids:
        removed = sponsor.delete(sid_) or removed
    (_ad_dir() / f"{fid}.mp4").unlink(missing_ok=True)
    _ad_dur_cache.pop(fid, None)
    return {"ok": True, "removed": removed}


@app.post("/api/admin/ads/preview")
async def admin_ads_preview(body: dict, x_init_data: str = Header("")):
    """Admin sponsor videoni o'zi ko'ra olsin (admin uchun oddiy rejada reklama ko'rsatilmaydi). Haqiqiy fayl va davomiylik qaytadi."""
    u = admin_auth(x_init_data)
    fid = str(body.get("file") or "")
    p = _ad_dir() / f"{fid}.mp4"
    if not ads._ID.match(fid) or not p.exists():
        raise HTTPException(404, "sponsor fayli topilmadi")
    await _ensure_ready(str(p))
    _ad_dur_cache.pop(fid, None)
    dur = _ad_file_duration(fid)
    sp = _sponsor_payload(u["id"], {"id": fid, "file": fid, "skip_after": 0, "link": "", "duration": dur})
    return {"sponsor": sp, "mb": round(p.stat().st_size / 1048576, 2), "duration": dur}


@app.post("/api/admin/category")
async def admin_category_add(body: dict, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    uz = str(body.get("name_uz") or "").strip()[:40]
    ru = str(body.get("name_ru") or uz).strip()[:40]
    if not uz:
        raise HTTPException(400, "empty category")
    cid = db.add_category(uz, ru)
    return {"ok": True, "id": cid}


@app.delete("/api/admin/category/{cid}")
async def admin_category_del(cid: int, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    db.delete_category(cid)
    return {"ok": True}


@app.post("/api/admin/backup")
async def admin_backup_now(x_init_data: str = Header("")):
    u = admin_auth(x_init_data)
    ok, msg = await runner.send_db_backup(runner.bot, extra_chat_id=u["id"])
    if not ok:
        raise HTTPException(500, msg)
    return {"ok": True}


# ---------- v6.21: reklama statistikasi, bot reklamasi, audit/xavfsizlik (admin) ----------
def _today() -> str:
    return botads.today()


@app.post("/api/ad_event")
async def ad_event(body: dict, x_init_data: str = Header("")):
    """Mini App reklama ko'rish/bosish hisobi. Faqat mavjud, yoqilgan slot; premium/admin hisobga olinmaydi; foydalanuvchi bo'yicha limit."""
    u = auth(x_init_data)
    ok, _ = secure.hit("adev", u["id"], secure.setting("rl_ad_event_per_min"))
    if not ok:
        return {"ok": False}
    sid, kind = str(body.get("slot") or ""), str(body.get("kind") or "")
    full_surface = str(body.get("surface") or "app")[:24]
    surface = full_surface[:12]                         # eski (v6.21) yo'l: 12 belgi
    if kind not in ("view", "click", "error") or not ads._ID.match(sid) or not re.match(r"^[a-z_]{1,20}$", full_surface):
        raise HTTPException(400, "invalid")
    if db.is_premium(u["id"]) or cfg.is_admin(u["id"]):
        return {"ok": True, "counted": False}
    if full_surface.startswith("pl_"):                  # v6.23: yangi (platforma/joy) reklamasi
        acfg = adplat.load()
        item = next((i for i in acfg["items"] if i["id"] == sid and i["enabled"]), None)
        place = full_surface[3:]
        if (not item or place not in item["placements"] or not acfg.get("enabled", True)
                or not (acfg["placements"].get(place) or {}).get("enabled")):
            return {"ok": True, "counted": False}
        surface = full_surface
        db.ad_stat_inc(_today(), sid, surface, kind)
        if kind == "error":
            adplat.report_error(item["platform"])
        elif kind == "view":
            db.mini_ad_mark(u["id"], place, _today(), int(time.time()))
        return {"ok": True, "counted": True}
    if not any(x["id"] == sid and x["enabled"] for x in _effective_slots()):
        return {"ok": True, "counted": False}
    db.ad_stat_inc(_today(), sid, "app_" + surface[:12], kind)
    return {"ok": True, "counted": True}


@app.get("/r/{token}")
async def bot_ad_redirect(token: str):
    """Bot reklamasi bosilishi: imzolangan token -> bazadagi tekshirilgan havola. Ixtiyoriy URL'ga yo'naltirmaydi (ochiq redirect yo'q)."""
    url = botads.resolve_click(token)
    if not url:
        raise HTTPException(404)
    return RedirectResponse(url, status_code=302, headers={"referrer-policy": "no-referrer"})


@app.get("/api/admin/adstats")
async def admin_adstats(days: int = 7, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    days = max(1, min(90, int(days)))
    since = (datetime_now_tz() - timedelta(days=days - 1)).strftime("%Y-%m-%d")
    rows = db.ad_stats(since)
    agg: dict = {}
    for r in rows:
        a = agg.setdefault((r["ad_id"], r["surface"]), {"ad": r["ad_id"], "surface": r["surface"], "view": 0, "click": 0})
        a[r["kind"]] = a.get(r["kind"], 0) + int(r["n"])
    out = sorted(agg.values(), key=lambda x: (-x["view"], x["ad"]))
    for a in out:
        a["ctr"] = round(100 * a["click"] / a["view"], 2) if a["view"] else 0.0
    return {"since": since, "rows": out}


def datetime_now_tz():
    from datetime import datetime
    return datetime.now(botads.TZ)


@app.get("/api/admin/botads")
async def admin_botads_get(x_init_data: str = Header("")):
    admin_auth(x_init_data)
    return {"raw": cfg.get("bot_ads") or "[]", "placements": list(botads.PLACEMENTS),
            "settings": {k: cfg.get(k) or "" for k in ("bot_ads_on", "bot_ad_cooldown_min", "bot_ad_daily_cap")}}


@app.post("/api/admin/botads")
async def admin_botads_set(body: dict, x_init_data: str = Header("")):
    u = admin_auth(x_init_data)
    lst, errors = botads.parse_ads(str(body.get("raw") or "[]"))
    if errors and not body.get("force"):
        return {"ok": False, "errors": errors}
    db.set_setting("bot_ads", json.dumps(lst, ensure_ascii=False))
    secure.audit(u["id"], "botads_set", "", f"{len(lst)} ta reklama")
    return {"ok": True, "saved": len(lst), "errors": errors}


@app.get("/api/admin/audit")
async def admin_audit(limit: int = 100, x_init_data: str = Header("")):
    admin_auth(x_init_data)
    return {"audit": [dict(r) for r in db.audit_list(limit)], "security": [dict(r) for r in db.sec_list(limit)]}


@app.get("/api/admin/user")
async def admin_user(id: int, x_init_data: str = Header("")):
    """Premium holati (faqat id, til, muddat — boshqa shaxsiy ma'lumot yo'q)."""
    admin_auth(x_init_data)
    if id <= 0:
        raise HTTPException(400)
    r = db.user_info(id)
    if not r:
        raise HTTPException(404)
    until = int(r["premium_until"] or 0)
    return {"id": r["id"], "lang": r["lang"], "premium_until": until, "premium": until > time.time(), "admin": cfg.is_admin(id)}


app.mount("/", StaticFiles(directory=Path(__file__).parent / "miniapp", html=True), name="static")
