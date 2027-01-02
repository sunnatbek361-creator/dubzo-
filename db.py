import os
import sqlite3
import threading
import time

try:
    import datadir
    datadir.setup()          # v6.23: baza/storage papkalari Railway/Render/lokalda avtomatik yaratiladi
except Exception:  # noqa: BLE001
    pass

_lock = threading.Lock()
DB_PATH = os.getenv("DB_PATH", "dubzo.db")
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, lang TEXT, premium_until INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS requests(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT,
  status TEXT DEFAULT 'open', created INTEGER);
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, created INTEGER);
CREATE TABLE IF NOT EXISTS series(
  id INTEGER PRIMARY KEY AUTOINCREMENT, title_uz TEXT, title_ru TEXT, genre TEXT,
  category TEXT DEFAULT '', desc_uz TEXT DEFAULT '', desc_ru TEXT DEFAULT '',
  poster TEXT DEFAULT '', total_eps INTEGER DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY AUTOINCREMENT, name_uz TEXT, name_ru TEXT, created INTEGER);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS referrals(invitee INTEGER PRIMARY KEY, inviter INTEGER, created INTEGER);
CREATE TABLE IF NOT EXISTS episodes(
  id INTEGER PRIMARY KEY AUTOINCREMENT, series_id INTEGER, ep INTEGER, lang TEXT,
  path TEXT, backup_msg INTEGER, file_id TEXT, created INTEGER,
  UNIQUE(series_id, ep, lang));
CREATE TABLE IF NOT EXISTS dubs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, title TEXT,
  target TEXT, mode TEXT, path TEXT, duration REAL DEFAULT 0, created INTEGER);
CREATE TABLE IF NOT EXISTS source_series(
  id INTEGER PRIMARY KEY AUTOINCREMENT, source_id TEXT UNIQUE, adapter TEXT, url TEXT, series_id INTEGER, created INTEGER);
CREATE TABLE IF NOT EXISTS source_items(
  source_series_id INTEGER, episode_number INTEGER, page_url TEXT DEFAULT '', video_url TEXT DEFAULT '',
  status TEXT DEFAULT 'pending', error TEXT DEFAULT '', attempts INTEGER DEFAULT 0, sha1 TEXT DEFAULT '',
  chat_id INTEGER DEFAULT 0, updated INTEGER DEFAULT 0, PRIMARY KEY(source_series_id, episode_number));
CREATE TABLE IF NOT EXISTS backup_queue(
  series_id INTEGER, ep INTEGER, lang TEXT, attempts INTEGER DEFAULT 0, error TEXT DEFAULT '', created INTEGER,
  PRIMARY KEY(series_id, ep, lang));
CREATE TABLE IF NOT EXISTS backup_unknown(
  msg_id INTEGER PRIMARY KEY, file_id TEXT, duration REAL DEFAULT 0, caption TEXT DEFAULT '', note TEXT DEFAULT '',
  created INTEGER, resolved INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS payments(
  id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, plan TEXT, days INTEGER, amount INTEGER,
  status TEXT DEFAULT 'wait', file_id TEXT DEFAULT '', created INTEGER, decided INTEGER DEFAULT 0, admin_id INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS tts_voice_map(
  scope TEXT, speaker TEXT, voice_ref TEXT, gender TEXT, confidence REAL DEFAULT 0,
  source TEXT DEFAULT 'auto', updated INTEGER, PRIMARY KEY(scope, speaker));
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, actor INTEGER, action TEXT, target TEXT DEFAULT '', detail TEXT DEFAULT '',
  ip TEXT DEFAULT '', ok INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS security_events(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, kind TEXT, actor INTEGER DEFAULT 0, ip TEXT DEFAULT '', detail TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS ad_stats(
  day TEXT, ad_id TEXT, surface TEXT, kind TEXT, n INTEGER DEFAULT 0, PRIMARY KEY(day, ad_id, surface, kind));
CREATE TABLE IF NOT EXISTS bot_ad_seen(
  uid INTEGER, placement TEXT, last_ts INTEGER DEFAULT 0, day TEXT DEFAULT '', n_day INTEGER DEFAULT 0, last_ad TEXT DEFAULT '',
  PRIMARY KEY(uid, placement));
CREATE TABLE IF NOT EXISTS mini_ad_seen(
  uid INTEGER, placement TEXT, last_ts INTEGER DEFAULT 0, day TEXT DEFAULT '', n_day INTEGER DEFAULT 0, PRIMARY KEY(uid, placement));
CREATE TABLE IF NOT EXISTS ad_cfg_backups(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, actor INTEGER DEFAULT 0, reason TEXT DEFAULT '', snapshot TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS pay_seen(charge_id TEXT PRIMARY KEY, uid INTEGER, days INTEGER, amount INTEGER, ts INTEGER);
CREATE TABLE IF NOT EXISTS tts_usage(
  day TEXT, provider TEXT, ok INTEGER DEFAULT 0, fail INTEGER DEFAULT 0, chars INTEGER DEFAULT 0,
  PRIMARY KEY(day, provider));
"""
_MIGRATIONS = (
    "ALTER TABLE users ADD COLUMN premium_until INTEGER DEFAULT 0",
    "ALTER TABLE series ADD COLUMN category TEXT DEFAULT ''",
    "ALTER TABLE series ADD COLUMN poster TEXT DEFAULT ''",
    "ALTER TABLE episodes ADD COLUMN duration REAL DEFAULT 0",
    "ALTER TABLE episodes ADD COLUMN vhash TEXT DEFAULT ''",
    "ALTER TABLE episodes ADD COLUMN backup_ts INTEGER DEFAULT 0",
    "ALTER TABLE source_items ADD COLUMN duration REAL DEFAULT 0",
    "ALTER TABLE source_items ADD COLUMN dup_of INTEGER DEFAULT 0",
    "ALTER TABLE series ADD COLUMN poster_fid TEXT DEFAULT ''",
    "ALTER TABLE series ADD COLUMN meta_sig TEXT DEFAULT ''",
    "ALTER TABLE episodes ADD COLUMN premium_only INTEGER DEFAULT 0",
    "ALTER TABLE series ADD COLUMN meta_status TEXT DEFAULT ''",
    "ALTER TABLE series ADD COLUMN meta_note TEXT DEFAULT ''",
)


def _migrate():
    """Jadvallarni yaratadi va eski bazalarni yangilaydi (qayta chaqirish xavfsiz)."""
    _conn.executescript(_SCHEMA)
    for sql in _MIGRATIONS:
        try:  # eski bazalar uchun
            _conn.execute(sql)
        except sqlite3.OperationalError:
            pass
    _conn.commit()


_migrate()


def _x(sql, args=(), mode=None):
    with _lock:
        cur = _conn.execute(sql, args)
        r = (cur.fetchone() if mode == "one" else cur.fetchall() if mode == "all"
             else cur.rowcount if mode == "rowcount" else cur.lastrowid)
        _conn.commit()
        return r


# --- foydalanuvchilar ---
def get_lang(uid):
    r = _x("SELECT lang FROM users WHERE id=?", (uid,), "one")
    return r["lang"] if r else None


def set_lang(uid, lang):
    _x("INSERT INTO users(id,lang) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET lang=?", (uid, lang, lang))


def premium_until(uid) -> int:
    r = _x("SELECT premium_until FROM users WHERE id=?", (uid,), "one")
    return int(r["premium_until"] or 0) if r else 0


def is_premium(uid) -> bool:
    return premium_until(uid) > time.time()


def add_premium(uid, days):
    base = max(premium_until(uid), int(time.time()))
    until = base + days * 86400
    _x("INSERT INTO users(id,premium_until) VALUES(?,?) ON CONFLICT(id) DO UPDATE SET premium_until=?",
       (uid, until, until))
    return until


# --- so'rovlar ---
def add_request(uid, title):
    return _x("INSERT INTO requests(user_id,title,created) VALUES(?,?,?)", (uid, title, int(time.time())))


def open_requests():
    return _x("SELECT * FROM requests WHERE status='open' ORDER BY id", mode="all")


def close_request(rid):
    r = _x("SELECT * FROM requests WHERE id=? AND status='open'", (rid,), "one")
    if r:
        _x("UPDATE requests SET status='done' WHERE id=?", (rid,))
    return r


# --- limit ---
def jobs_today(uid) -> int:
    return _x("SELECT COUNT(*) c FROM jobs WHERE user_id=? AND created>?", (uid, int(time.time()) - 86400), "one")["c"]


def log_job(uid):
    _x("INSERT INTO jobs(user_id,created) VALUES(?,?)", (uid, int(time.time())))


# --- kategoriyalar ---
def list_categories():
    rows = _x("SELECT * FROM categories ORDER BY id", mode="all")
    if not rows and not get_setting("categories_seeded"):
        now = int(time.time())
        for uz, ru in (("Serial", "Сериал"), ("Kino", "Фильм"), ("Anime", "Аниме"), ("Multfilm", "Мультфильм")):
            _x("INSERT INTO categories(name_uz,name_ru,created) VALUES(?,?,?)", (uz, ru, now))
        set_setting("categories_seeded", "1")
        rows = _x("SELECT * FROM categories ORDER BY id", mode="all")
    return rows


def add_category(name_uz: str, name_ru: str = "") -> int:
    return _x(
        "INSERT INTO categories(name_uz,name_ru,created) VALUES(?,?,?)",
        (name_uz.strip(), (name_ru or name_uz).strip(), int(time.time())),
    )


def delete_category(cid: int):
    _x("DELETE FROM categories WHERE id=?", (cid,))


# --- katalog ---
def create_series(title_uz, title_ru, genre, total, category="", desc_uz="", desc_ru="", poster=""):
    return _x(
        "INSERT INTO series(title_uz,title_ru,genre,category,desc_uz,desc_ru,poster,total_eps,created) VALUES(?,?,?,?,?,?,?,?,?)",
        (title_uz, title_ru, genre, category, desc_uz, desc_ru, poster, total, int(time.time())),
    )


def set_series_meta(sid: int, status: str, note: str = "") -> None:
    """Metadata holati: 'ok' | 'metadata_pending' (nom/tavsif/poster to'liq emas — noto'g'ri narsa bog'lanmaydi, admin keyin to'ldiradi)."""
    _x("UPDATE series SET meta_status=?, meta_note=? WHERE id=?", (status, note[:300], sid))


def update_series(
    sid: int,
    title_uz: str | None = None,
    title_ru: str | None = None,
    genre: str | None = None,
    category: str | None = None,
    desc_uz: str | None = None,
    desc_ru: str | None = None,
    total_eps: int | None = None,
    poster: str | None = None,
) -> bool:
    fields, vals = [], []
    for col, val in (
        ("title_uz", title_uz),
        ("title_ru", title_ru),
        ("genre", genre),
        ("category", category),
        ("desc_uz", desc_uz),
        ("desc_ru", desc_ru),
        ("total_eps", total_eps),
        ("poster", poster),
    ):
        if val is not None:
            fields.append(f"{col}=?")
            vals.append(val)
    if not fields:
        return False
    vals.append(sid)
    _x(f"UPDATE series SET {', '.join(fields)} WHERE id=?", tuple(vals))
    return True


def delete_series(sid: int) -> list[str]:
    s = get_series(sid)
    if not s:
        return []
    eps = _x("SELECT path FROM episodes WHERE series_id=?", (sid,), "all")
    paths = [e["path"] for e in eps if e["path"]]
    if s["poster"]:
        paths.append(s["poster"])
    _x("DELETE FROM episodes WHERE series_id=?", (sid,))
    _x("DELETE FROM series WHERE id=?", (sid,))
    return paths


def list_series():
    return _x("""SELECT s.*, (SELECT COUNT(DISTINCT ep) FROM episodes e WHERE e.series_id=s.id) AS cnt
                 FROM series s ORDER BY s.id DESC""", mode="all")


def set_series_backup(sid, poster_fid: str, sig: str):
    _x("UPDATE series SET poster_fid=?, meta_sig=? WHERE id=?", (poster_fid, sig, sid))


def get_series(sid):
    return _x("SELECT * FROM series WHERE id=?", (sid,), "one")


def upsert_episode(sid, ep, lang, path, backup_msg, file_id, duration=0.0):
    _x("""INSERT INTO episodes(series_id,ep,lang,path,backup_msg,file_id,created,duration) VALUES(?,?,?,?,?,?,?,?)
          ON CONFLICT(series_id,ep,lang) DO UPDATE SET path=?,backup_msg=?,file_id=?,duration=?""",
       (sid, ep, lang, path, backup_msg, file_id, int(time.time()), float(duration),
        path, backup_msg, file_id, float(duration)))
    # "N-qismdan boshlab Premium" qoidasi yangi yuklangan qismlarga ham qo'llanadi
    try:
        vf = get_setting(f"vipfrom_{sid}")
        if vf and vf.isdigit() and int(ep) > int(vf):
            _x("UPDATE episodes SET premium_only=1 WHERE series_id=? AND ep=?", (sid, ep))
    except Exception:
        pass


def all_episodes():
    return _x("SELECT id,series_id,ep,lang,path,duration FROM episodes ORDER BY id", (), "all")


def set_episode_duration(eid, duration):
    _x("UPDATE episodes SET duration=? WHERE id=?", (float(duration), eid))


def all_dubs():
    return _x("SELECT id,path,duration FROM dubs ORDER BY id", (), "all")


def set_dub_duration(did, duration):
    _x("UPDATE dubs SET duration=? WHERE id=?", (float(duration), did))


def episodes_of(sid):
    return _x("SELECT id,ep,lang,premium_only FROM episodes WHERE series_id=? ORDER BY ep", (sid,), "all")


def get_episode(sid, ep, lang):
    return _x("SELECT * FROM episodes WHERE series_id=? AND ep=? AND lang=?", (sid, ep, lang), "one")


def episode_by_id(eid):
    return _x("SELECT * FROM episodes WHERE id=?", (eid,), "one")


def delete_episode(eid: int) -> str | None:
    ep = episode_by_id(eid)
    if not ep:
        return None
    _x("DELETE FROM episodes WHERE id=?", (eid,))
    return ep["path"]


# --- foydalanuvchi dublyajlari (Mini App uchun) ---
def add_dub(uid: int, title: str, target: str, mode: str, path: str, duration: float = 0.0) -> int:
    return _x(
        "INSERT INTO dubs(user_id,title,target,mode,path,duration,created) VALUES(?,?,?,?,?,?,?)",
        (uid, title, target, mode, path, float(duration), int(time.time())),
    )


def list_dubs(uid: int, limit: int = 30):
    return _x("SELECT * FROM dubs WHERE user_id=? ORDER BY id DESC LIMIT ?", (uid, limit), "all")


def get_dub(did: int):
    return _x("SELECT * FROM dubs WHERE id=?", (did,), "one")


def update_dub(did: int, title: str):
    _x("UPDATE dubs SET title=? WHERE id=?", (title.strip()[:80], did))


def delete_dub(did: int) -> str | None:
    d = get_dub(did)
    if not d:
        return None
    _x("DELETE FROM dubs WHERE id=?", (did,))
    return d["path"]


def snapshot(path):
    """Ishlayotgan bazaning xavfsiz nusxasi (backup uchun)."""
    with _lock:
        dst = sqlite3.connect(path)
        _conn.backup(dst)
        dst.close()


# --- sozlamalar (admin o'zgartiradi) ---
def get_setting(key):
    r = _x("SELECT value FROM settings WHERE key=?", (key,), "one")
    return r["value"] if r else None


def set_setting(key, value):
    _x("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=?", (key, value, value))


def del_setting(key):
    _x("DELETE FROM settings WHERE key=?", (key,))


def all_settings():
    return {r["key"]: r["value"] for r in _x("SELECT * FROM settings", mode="all")}


# --- referal ---
def ensure_user(uid) -> bool:
    """Yangi foydalanuvchi bo'lsa True."""
    with _lock:
        cur = _conn.execute("INSERT OR IGNORE INTO users(id) VALUES(?)", (uid,))
        _conn.commit()
        return cur.rowcount == 1


def user_exists(uid) -> bool:
    return _x("SELECT 1 FROM users WHERE id=?", (uid,), "one") is not None


def add_referral(inviter, invitee) -> bool:
    with _lock:
        cur = _conn.execute("INSERT OR IGNORE INTO referrals(invitee,inviter,created) VALUES(?,?,?)",
                            (invitee, inviter, int(time.time())))
        _conn.commit()
        return cur.rowcount == 1


def ref_count(inviter) -> int:
    return _x("SELECT COUNT(*) c FROM referrals WHERE inviter=?", (inviter,), "one")["c"]


def revoke_premium(uid):
    _x("UPDATE users SET premium_until=0 WHERE id=?", (uid,))


def stats():
    q = lambda sql, a=(): _x(sql, a, "one")[0]
    now = int(time.time())
    return {"users": q("SELECT COUNT(*) FROM users"),
            "premium": q("SELECT COUNT(*) FROM users WHERE premium_until>?", (now,)),
            "referrals": q("SELECT COUNT(*) FROM referrals"),
            "jobs_today": q("SELECT COUNT(*) FROM jobs WHERE created>?", (now - 86400,)),
            "series": q("SELECT COUNT(*) FROM series"),
            "episodes": q("SELECT COUNT(*) FROM episodes"),
            "dubs": q("SELECT COUNT(*) FROM dubs"),
            "open_requests": q("SELECT COUNT(*) FROM requests WHERE status='open'")}


# --- TTS: personaj ovozlari va sarf statistikasi ---
def tts_binding_get(scope, speaker):
    r = _x("SELECT scope,speaker,voice_ref,gender,confidence,source FROM tts_voice_map WHERE scope=? AND speaker=?",
           (scope, speaker), "one")
    return dict(r) if r else None


def tts_binding_set(scope, speaker, voice_ref, gender, confidence, source, updated):
    _x("INSERT INTO tts_voice_map(scope,speaker,voice_ref,gender,confidence,source,updated) VALUES(?,?,?,?,?,?,?) "
       "ON CONFLICT(scope,speaker) DO UPDATE SET voice_ref=excluded.voice_ref, gender=excluded.gender, "
       "confidence=excluded.confidence, source=excluded.source, updated=excluded.updated",
       (scope, speaker, voice_ref, gender, confidence, source, updated))


def tts_binding_delete(scope, speaker):
    _x("DELETE FROM tts_voice_map WHERE scope=? AND speaker=?", (scope, speaker))


def tts_binding_list(scope):
    rows = _x("SELECT scope,speaker,voice_ref,gender,confidence,source FROM tts_voice_map WHERE scope=? ORDER BY speaker",
              (scope,), "all")
    return [dict(r) for r in rows]


def tts_usage_add(provider, ok, fail, chars):
    day = time.strftime("%Y-%m-%d", time.gmtime())
    _x("INSERT INTO tts_usage(day,provider,ok,fail,chars) VALUES(?,?,?,?,?) "
       "ON CONFLICT(day,provider) DO UPDATE SET ok=ok+excluded.ok, fail=fail+excluded.fail, chars=chars+excluded.chars",
       (day, provider, ok, fail, chars))


def tts_usage_chars_today(provider):
    day = time.strftime("%Y-%m-%d", time.gmtime())
    r = _x("SELECT chars FROM tts_usage WHERE day=? AND provider=?", (day, provider), "one")
    return int(r["chars"]) if r else 0


def tts_usage_summary(days=7):
    rows = _x("SELECT day,provider,ok,fail,chars FROM tts_usage ORDER BY day DESC, provider LIMIT ?", (days * 12,), "all")
    return [(r["day"], r["provider"], r["ok"], r["fail"], r["chars"]) for r in rows]


# --- zaxira nusxadan tiklash ---
def delete_setting(key):
    _x("DELETE FROM settings WHERE key=?", (key,))


def set_episode_backup(eid, msg_id, file_id):
    _x("UPDATE episodes SET backup_msg=?,file_id=? WHERE id=?", (msg_id, file_id, eid))


def episode_by_file_id(file_id):
    return _x("SELECT * FROM episodes WHERE file_id=?", (file_id,), "all")


def set_episode_path(eid, path):
    _x("UPDATE episodes SET path=? WHERE id=?", (path, eid))


def restore_from(path: str) -> dict:
    """Dubzo zaxira bazasini (SQLite) joriy bazaga to'liq tiklaydi. Avval tekshiradi: butunlik + kerakli jadvallar.
    Joriy ulanish ichiga yoziladi (fayl almashtirilmaydi), shuning uchun bot to'xtamaydi."""
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        try:
            ok = src.execute("PRAGMA integrity_check").fetchone()[0]
            tabs = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        except sqlite3.DatabaseError:
            raise ValueError("bu SQLite fayli emas yoki buzilgan") from None
        if ok != "ok":
            raise ValueError("baza buzilgan (integrity_check)")
        if not {"settings", "series", "episodes"} <= tabs:
            raise ValueError("bu Dubzo bazasi emas")
        with _lock:
            src.backup(_conn)
            _migrate()
        return {t: _x(f"SELECT COUNT(*) c FROM {t}", (), "one")["c"]
                for t in ("users", "series", "episodes", "settings") if t in tabs}
    finally:
        src.close()


# ---------- faqat-premium qismlar ----------
def set_premium_only(sid: int, ep: int | None, flag: bool) -> int:
    """ep=None: serialning hamma qismlari. Qaytaradi: o'zgargan qatorlar soni."""
    if ep is None:
        if not flag:
            delete_setting(f"vipfrom_{sid}")
        return _x("UPDATE episodes SET premium_only=? WHERE series_id=?", (1 if flag else 0, sid), "rowcount")
    return _x("UPDATE episodes SET premium_only=? WHERE series_id=? AND ep=?", (1 if flag else 0, sid, ep), "rowcount")


def set_premium_from(sid: int, first_free: int) -> int:
    """Birinchi `first_free` qism bepul, qolgani 👑 Premium (first_free=0 → hammasi Premium)."""
    _x("UPDATE episodes SET premium_only=0 WHERE series_id=? AND ep<=?", (sid, first_free), "rowcount")
    set_setting(f"vipfrom_{sid}", str(first_free))
    return _x("UPDATE episodes SET premium_only=1 WHERE series_id=? AND ep>?", (sid, first_free), "rowcount")


def premium_rule(sid: int):
    """'N-qismdan keyingilari Premium' qoidasi (yangi yuklangan qismlarga ham qo'llanadi) yoki None."""
    v = get_setting(f"vipfrom_{sid}")
    return int(v) if v and v.isdigit() else None


def premium_summary(sid: int) -> tuple[int, int]:
    """(jami qism, 👑 qismlar soni) — bir xil qism turli tillarda bir marta sanaladi."""
    r = _x("SELECT COUNT(DISTINCT ep) AS n, COUNT(DISTINCT CASE WHEN premium_only=1 THEN ep END) AS v FROM episodes WHERE series_id=?",
           (sid,), "one")
    return int(r["n"] or 0), int(r["v"] or 0)


# ---------- karta orqali to'lov (chek -> admin tasdiqlaydi) ----------
def add_payment(uid: int, plan: str, days: int, amount: int, file_id: str = "") -> int:
    return _x("INSERT INTO payments(user_id,plan,days,amount,file_id,created) VALUES(?,?,?,?,?,?)",
              (uid, plan, int(days), int(amount), file_id, int(time.time())), "lastrowid")


def get_payment(pid: int):
    return _x("SELECT * FROM payments WHERE id=?", (pid,), "one")


def pending_payments(uid: int | None = None):
    if uid is None:
        return _x("SELECT * FROM payments WHERE status='wait' ORDER BY id", (), "all")
    return _x("SELECT * FROM payments WHERE status='wait' AND user_id=? ORDER BY id", (uid,), "all")


def decide_payment(pid: int, status: str, admin_id: int) -> bool:
    """Atomik: faqat 'wait' holatidagi to'lov bir marta hal qilinadi (ikki admin bir vaqtda bossa ham)."""
    n = _x("UPDATE payments SET status=?,decided=?,admin_id=? WHERE id=? AND status='wait'",
           (status, int(time.time()), admin_id, pid), "rowcount")
    return bool(n)


# ---------- manba (source) importi: qaysi qism qaysi holatda ----------
def source_series_get(source_id: str):
    return _x("SELECT * FROM source_series WHERE source_id=?", (source_id,), "one")


def source_series_link(source_id: str, adapter: str, url: str, series_id: int) -> int:
    _x("INSERT INTO source_series(source_id,adapter,url,series_id,created) VALUES(?,?,?,?,?) "
       "ON CONFLICT(source_id) DO UPDATE SET url=excluded.url, series_id=excluded.series_id",
       (source_id, adapter, url, series_id, int(time.time())))
    return source_series_get(source_id)["id"]


def source_item_set(ssid: int, ep: int, **kw):
    """Qismni yaratadi/yangilaydi (bir (serial, qism) uchun faqat bitta yozuv: takror yaratilmaydi)."""
    cols = {"page_url", "video_url", "status", "error", "attempts", "sha1", "chat_id", "duration", "dup_of"}
    bad = set(kw) - cols
    if bad:
        raise ValueError(f"noma'lum ustun: {bad}")
    _x("INSERT OR IGNORE INTO source_items(source_series_id,episode_number,updated) VALUES(?,?,?)", (ssid, ep, int(time.time())))
    if kw:
        sets = ",".join(f"{k}=?" for k in kw)
        _x(f"UPDATE source_items SET {sets},updated=? WHERE source_series_id=? AND episode_number=?",
           (*kw.values(), int(time.time()), ssid, ep))


def source_items(ssid: int):
    return _x("SELECT * FROM source_items WHERE source_series_id=? ORDER BY episode_number", (ssid,), "all")


def source_item_by_sha(sha1: str, exclude_ssid: int = 0, exclude_ep: int = 0):
    return _x("SELECT * FROM source_items WHERE sha1=? AND status='done' AND NOT (source_series_id=? AND episode_number=?) LIMIT 1",
              (sha1, exclude_ssid, exclude_ep), "one")


def source_unfinished():
    """Qayta ishga tushganda tiklash uchun: tugamagan qismlar (pending/downloading/dubbing)."""
    return _x("SELECT i.*, s.adapter, s.series_id, s.url AS surl FROM source_items i JOIN source_series s ON s.id=i.source_series_id "
              "WHERE i.status IN ('pending','scanning','video_found','downloading','validating','downloaded','dubbing') ORDER BY i.source_series_id, i.episode_number", (), "all")


# ---- zaxira kanal: qayta urinish navbati, raqami aniqlanmagan videolar, qism hash/vaqti ----
def backup_queue_add(sid: int, ep: int, lang: str, error: str = ""):
    _x("INSERT INTO backup_queue(series_id,ep,lang,attempts,error,created) VALUES(?,?,?,1,?,?) "
       "ON CONFLICT(series_id,ep,lang) DO UPDATE SET attempts=attempts+1, error=excluded.error",
       (sid, ep, lang, error[:300], int(time.time())))


def backup_queue_del(sid: int, ep: int, lang: str):
    _x("DELETE FROM backup_queue WHERE series_id=? AND ep=? AND lang=?", (sid, ep, lang))


def backup_queue_list():
    return _x("SELECT * FROM backup_queue ORDER BY created", (), "all")


def backup_unknown_add(msg_id: int, file_id: str, duration: float, caption: str, note: str):
    _x("INSERT OR IGNORE INTO backup_unknown(msg_id,file_id,duration,caption,note,created) VALUES(?,?,?,?,?,?)",
       (msg_id, file_id, float(duration or 0), (caption or "")[:300], note[:200], int(time.time())))


def backup_unknown_list(open_only: bool = True):
    q = "SELECT * FROM backup_unknown" + (" WHERE resolved=0" if open_only else "") + " ORDER BY msg_id"
    return _x(q, (), "all")


def backup_unknown_get(msg_id: int):
    return _x("SELECT * FROM backup_unknown WHERE msg_id=?", (msg_id,), "one")


def backup_unknown_resolve(msg_id: int):
    _x("UPDATE backup_unknown SET resolved=1 WHERE msg_id=?", (msg_id,))


def set_episode_vhash(eid: int, vhash: str):
    _x("UPDATE episodes SET vhash=? WHERE id=?", (vhash, eid))


def mark_backup_ok(eid: int):
    _x("UPDATE episodes SET backup_ts=? WHERE id=?", (int(time.time()), eid))
    set_setting("backup_last_ok", str(int(time.time())))


def backup_stats() -> dict:
    r = _x("SELECT COUNT(*) AS n, SUM(CASE WHEN file_id!='' THEN 1 ELSE 0 END) AS withfid, "
           "SUM(CASE WHEN backup_msg>0 THEN 1 ELSE 0 END) AS withmsg FROM episodes", (), "one")
    return {"episodes": r["n"] or 0, "with_file_id": r["withfid"] or 0, "with_msg": r["withmsg"] or 0,
            "queued": len(backup_queue_list()), "unknown": len(backup_unknown_list()),
            "last_ok": int(get_setting("backup_last_ok") or 0)}


def episodes_by_vhash(vhash: str):
    if not vhash:
        return []
    return _x("SELECT series_id,ep,lang FROM episodes WHERE vhash=?", (vhash,), "all")


# --- v6.21: audit, xavfsizlik hodisalari, reklama statistikasi (faqat agregat sonlar; foydalanuvchi ma'lumotlari minimal) ---
def audit_add(actor: int, action: str, target: str = "", detail: str = "", ip: str = "", ok: bool = True):
    _x("INSERT INTO audit_log(ts,actor,action,target,detail,ip,ok) VALUES(?,?,?,?,?,?,?)",
       (int(time.time()), int(actor or 0), action[:60], str(target)[:80], str(detail)[:300], ip[:16], 1 if ok else 0))


def audit_list(limit: int = 100, since: int = 0):
    return _x("SELECT ts,actor,action,target,detail,ip,ok FROM audit_log WHERE ts>=? ORDER BY id DESC LIMIT ?", (since, max(1, min(500, int(limit)))), "all")


def sec_add(kind: str, actor: int = 0, ip: str = "", detail: str = ""):
    _x("INSERT INTO security_events(ts,kind,actor,ip,detail) VALUES(?,?,?,?,?)", (int(time.time()), kind[:40], int(actor or 0), ip[:16], str(detail)[:300]))
    _x("DELETE FROM security_events WHERE id < (SELECT MAX(id) FROM security_events) - 5000")          # cheksiz o'smasin


def sec_list(limit: int = 100, since: int = 0):
    return _x("SELECT ts,kind,actor,ip,detail FROM security_events WHERE ts>=? ORDER BY id DESC LIMIT ?", (since, max(1, min(500, int(limit)))), "all")


def ad_stat_inc(day: str, ad_id: str, surface: str, kind: str):
    _x("INSERT INTO ad_stats(day,ad_id,surface,kind,n) VALUES(?,?,?,?,1) ON CONFLICT(day,ad_id,surface,kind) DO UPDATE SET n=n+1",
       (day, ad_id[:40], surface[:20], kind[:10]))


def ad_stats(since_day: str):
    return _x("SELECT day,ad_id,surface,kind,n FROM ad_stats WHERE day>=? ORDER BY day DESC, ad_id", (since_day,), "all")


def bot_ad_get(uid: int, placement: str):
    return _x("SELECT last_ts,day,n_day,last_ad FROM bot_ad_seen WHERE uid=? AND placement=?", (uid, placement), "one")


def bot_ad_day_total(uid: int, day: str) -> int:
    r = _x("SELECT COALESCE(SUM(n_day),0) AS n FROM bot_ad_seen WHERE uid=? AND day=?", (uid, day), "one")
    return int(r["n"] or 0) if r else 0


def bot_ad_mark(uid: int, placement: str, day: str, ad_id: str):
    r = bot_ad_get(uid, placement)
    n = (int(r["n_day"]) + 1) if r and r["day"] == day else 1
    _x("INSERT INTO bot_ad_seen(uid,placement,last_ts,day,n_day,last_ad) VALUES(?,?,?,?,?,?) "
       "ON CONFLICT(uid,placement) DO UPDATE SET last_ts=?, day=?, n_day=?, last_ad=?",
       (uid, placement, int(time.time()), day, n, ad_id, int(time.time()), day, n, ad_id))


def pay_claim(charge_id: str, uid: int, days: int, amount: int) -> bool:
    """To'lov (charge_id) faqat BIR marta hisobga olinadi (takroriy yetkazib berishdan premium ko'paymaydi)."""
    try:
        _x("INSERT INTO pay_seen(charge_id,uid,days,amount,ts) VALUES(?,?,?,?,?)", (charge_id, uid, days, amount, int(time.time())))
        return True
    except Exception:  # noqa: BLE001  (UNIQUE buzilishi)
        return False


def user_info(uid: int):
    r = _x("SELECT id,lang,premium_until FROM users WHERE id=?", (uid,), "one")
    return dict(r) if r else None


# ---- v6.23: Mini App reklama (adplat): foydalanuvchi chastotasi + sozlama zaxirasi ----
def mini_ad_get(uid: int, placement: str):
    return _x("SELECT last_ts,day,n_day FROM mini_ad_seen WHERE uid=? AND placement=?", (uid, placement), "one")


def mini_ad_mark(uid: int, placement: str, day: str, now: int):
    r = mini_ad_get(uid, placement)
    n = (int(r["n_day"]) + 1) if (r and r["day"] == day) else 1
    _x("INSERT INTO mini_ad_seen(uid,placement,last_ts,day,n_day) VALUES(?,?,?,?,?) ON CONFLICT(uid,placement) DO UPDATE SET last_ts=?, day=?, n_day=?",
       (uid, placement[:24], now, day, n, now, day, n))


def ad_backup_add(actor: int, reason: str, snapshot: str) -> int:
    _x("INSERT INTO ad_cfg_backups(ts,actor,reason,snapshot) VALUES(?,?,?,?)", (int(time.time()), int(actor or 0), reason[:80], snapshot))
    r = _x("SELECT MAX(id) AS i FROM ad_cfg_backups", (), "one")
    _x("DELETE FROM ad_cfg_backups WHERE id NOT IN (SELECT id FROM ad_cfg_backups ORDER BY id DESC LIMIT 50)")
    return int(r["i"])


def ad_backup_list(limit: int = 20):
    return _x("SELECT id,ts,actor,reason,length(snapshot) AS size FROM ad_cfg_backups ORDER BY id DESC LIMIT ?", (int(limit),), "all")


def ad_backup_get(bid: int):
    return _x("SELECT id,ts,actor,reason,snapshot FROM ad_cfg_backups WHERE id=?", (int(bid),), "one")
