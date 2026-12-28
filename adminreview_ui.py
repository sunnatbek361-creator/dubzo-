"""v6.13 — admin tekshiruvi: tugmalar va tugma bosilganda mantiq (aiogramsiz, testlanadi). Telegram qatlami: adminreview_bot.py."""
from __future__ import annotations

import adminreview

CB = "ar:"        # callback_data: ar:<amal>:<review_id>[:<qiymat>]  (<=64 bayt)
LANG_BUTTONS = ("en", "ru", "ko", "zh", "tr", "ar")


def keyboard_spec(rid: int, kind: str, guess: str = "") -> list[list[tuple[str, str]]]:
    """[[(matn, callback_data)]]. Jins: ♂ Erkak | ♀ Ayol | ⚪ Aniqlanmadi / 🔁 Qayta tinglash | ⏭ Keyingi parcha."""
    if kind == "gender":
        return [[("♂ Erkak", f"{CB}g:{rid}:male"), ("♀ Ayol", f"{CB}g:{rid}:female"), ("⚪ Aniqlanmadi", f"{CB}g:{rid}:unknown")],
                [("🔁 Qayta tinglash", f"{CB}r:{rid}"), ("⏭ Keyingi parcha", f"{CB}n:{rid}")]]
    langs = [guess] if guess and guess not in ("", "und") else []
    langs += [x for x in LANG_BUTTONS if x not in langs]
    row = [(adminreview_name(x), f"{CB}l:{rid}:{x}") for x in langs[:4]]
    return [row, [("🚫 Dublyajsiz qoldir", f"{CB}l:{rid}:skip"), ("🔁 Qayta tinglash", f"{CB}r:{rid}")]]


def adminreview_name(code: str) -> str:
    try:
        import langs
        return langs.NAMES.get(code, code)
    except Exception:  # noqa: BLE001
        return code


def parse(data: str) -> tuple[str, int, str] | None:
    p = (data or "").split(":")
    if len(p) < 3 or p[0] != "ar":
        return None
    try:
        return p[1], int(p[2]), (p[3] if len(p) > 3 else "")
    except ValueError:
        return None


def handle(data: str, admin_id: int) -> dict:
    """Tugma bosildi -> {ok, text (caption/xabar), audio (yo'l|None), keyboard, released_job (job_id|0), done}. Faqat admin chaqiradi (bot qatlamida filtr)."""
    pr = parse(data)
    if not pr:
        return {"ok": False, "text": "noto'g'ri tugma", "audio": None, "keyboard": [], "released_job": 0, "done": False}
    act, rid, val = pr
    r = adminreview.get_review(rid)
    if not r:
        return {"ok": False, "text": "so'rov topilmadi", "audio": None, "keyboard": [], "released_job": 0, "done": False}
    if r["status"] != "pending" and act in ("g", "l", "n", "r"):
        return {"ok": False, "text": f"#{rid} allaqachon hal qilingan ({r['status']}). O'zgartirish: /reviewchange", "audio": None, "keyboard": [], "released_job": 0, "done": True}
    if act in ("g", "l"):
        res = adminreview.decide(rid, val, admin_id)
        if not res.get("ok"):
            return {"ok": False, "text": res.get("error", "xato"), "audio": None, "keyboard": keyboard_spec(rid, r["kind"], r["meta"].get("guess", "")), "released_job": 0, "done": False}
        what = {"male": "♂ Erkak", "female": "♀ Ayol", "unknown": "⚪ Aniqlanmadi (neytral ovoz)", "skip": "🚫 dublyajsiz"}.get(val, adminreview_name(val))
        return {"ok": True, "text": f"✅ #{rid}: {what} saqlandi" + (" — video davom etmoqda" if res.get("released") else ""), "audio": None, "keyboard": [],
                "released_job": r["job_id"] if res.get("released") else 0, "done": True}
    if act == "n":
        s = adminreview.next_sample(rid)
    else:
        s = adminreview.current_sample(rid)
    return {"ok": True, "text": adminreview.caption(rid), "audio": (s or {}).get("path"), "keyboard": keyboard_spec(rid, r["kind"], r["meta"].get("guess", "")),
            "released_job": 0, "done": False}


async def sweep(release) -> dict:
    """Davriy: (1) taymaut o'tgan so'rovlarni hal qiladi (jins -> neytral siyosat); (2) barcha tekshiruvi hal bo'lgan WAITING job'larni release(jid) bilan navbatga qaytaradi
    (restartdan keyin ham, tugma bosilgan paytda job hali 'running' bo'lgan poyga holatida ham ishlaydi). release: async (jid)->str."""
    import db
    out = {"expired": [], "released": []}
    try:
        out["expired"] = adminreview.expire_due()
    except Exception:  # noqa: BLE001
        pass
    for row in db._x("SELECT id FROM dub_jobs WHERE status='waiting_admin_review'", (), "all"):
        jid = int(row["id"])
        if adminreview.job_ready(jid):
            msg = await release(jid)
            out["released"].append((jid, msg))
    return out
