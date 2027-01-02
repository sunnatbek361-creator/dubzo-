"""Reklama joylari (boshida / o'rtasida / oxirida / pauza / banner) va server tomondan tekshiriladigan kirish.

Halol cheklov: brauzer ichidagi (client) reklamani 100% bloklab bo'lmaydigan qilib bo'lmaydi. Mana nima qilinadi:
- `video` tarmog'i: sponsor videosi O'ZINGIZNING domeningizdan, neytral manzildan (/s/...) beriladi — reklama bloklovchi
  ro'yxatlari uchun uchinchi tomon domeni yo'q. `required` bo'lsa, asosiy video manzili reklama ko'rilganini server
  tasdiqlamaguncha BERILMAYDI (fail-closed): JS ni bloklash yordam bermaydi.
- `adsgram`/`html`/`image` (uchinchi tomon kodlari): faqat mijoz tomonda; `required` bo'lsa SDK bloklanganda video
  ijro etilmaydi (yoki `fallback` sponsor video ko'rsatiladi).
- O'rta (mid) va oxirgi (post) reklamalar mijoz tomonida — server ularni majburlay olmaydi (progressiv MP4).
  Haqiqiy majburlash uchun HLS + server tomonda reklama kiritish (SSAI) kerak: bu alohida katta ish.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time

BANNER_POSITIONS = ("banner", "list", "detail")      # banner: bosh sahifa tepasi, list: katalog orasida, detail: serial sahifasi
POSITIONS = ("pre", "mid", "post", "pause") + BANNER_POSITIONS
NETWORKS = ("adsgram", "video", "html", "image", "text")
MAX_SLOTS = 20
_ID = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


# ---------- v6.21: reklama URL / kontent xavfsizligi ----------
_SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "goo.gl", "cutt.ly", "rebrand.ly", "is.gd", "ow.ly", "buff.ly", "shorturl.at", "tiny.cc", "rb.gy", "lnkd.in"}
_BAD_HOST_SUFFIX = (".internal", ".local", ".localhost", ".lan", ".intranet", ".onion", ".zip", ".mov")
_DEFAULT_BLOCK_WORDS = ("18+", "porn", "porno", "xxx", "sex", "erotic", "intim", "escort", "casino", "kazino", "1xbet", "betting", "stavka", "ставк",
                        "казино", "порно", "эротик", "интим", "наркот", "narkotik", "viagra", "kredit tez", "zaym", "займ")


def _policy(key: str, default: str = "") -> str:
    try:
        import config as cfg
        v = cfg.get(key)
        return default if v is None else str(v)
    except Exception:  # noqa: BLE001
        return default


def check_ad_url(url: str, *, allow_tme: bool = True) -> str:
    """Reklama havolasi/rasmi uchun xavfsizlik: faqat https (ad_allow_http=1 bo'lsa http ham), login/parol yo'q, IP-manzil/ichki domen yo'q,
    qisqartirgich/yo'naltirgich yo'q, ruxsat ro'yxati (ad_domains) bo'lsa faqat o'sha domenlar. javascript:/data: va boshqa sxemalar rad etiladi.
    DNS so'ralmaydi (saqlashda sekinlik/SSRF yo'q). Tozalangan URL qaytadi, aks holda ValueError."""
    import ipaddress
    from urllib.parse import urlparse
    u = (url or "").strip()
    if not u or len(u) > 1000 or any(c in u for c in "\r\n\t\x00 <>\"'`\\"):
        raise ValueError("havola bo'sh, juda uzun yoki taqiqlangan belgilarni o'z ichiga oladi")
    p = urlparse(u)
    allow_http = _policy("ad_allow_http", "0") in ("1", "true", "on")
    if p.scheme == "http" and not allow_http:
        raise ValueError("faqat https:// havola ruxsat etiladi")
    if p.scheme not in ("https", "http"):
        raise ValueError("havola https:// bilan boshlanishi kerak (javascript:/data: va boshqalar taqiqlangan)")
    if p.username or p.password:
        raise ValueError("havolada login/parol bo'lishi mumkin emas")
    host = (p.hostname or "").lower().rstrip(".")
    if not host or "." not in host:
        raise ValueError("havolada to'g'ri domen yo'q")
    try:
        ipaddress.ip_address(host)
        raise ValueError("IP-manzilli reklama havolasi taqiqlangan")
    except ValueError as e:
        if "taqiqlangan" in str(e):
            raise
    if host in ("localhost",) or host.endswith(_BAD_HOST_SUFFIX):
        raise ValueError("ichki/shubhali domen")
    if p.port not in (None, 443, 80):
        raise ValueError("bu port ruxsat etilmagan")
    if any(lbl.startswith("xn--") for lbl in host.split(".")):
        raise ValueError("punycode (xn--) domen shubhali: soxta domen ko'rinishi mumkin")
    if host in _SHORTENERS:
        raise ValueError("qisqartirilgan havola (yo'naltirgich) ruxsat etilmaydi")
    low = (p.path + "?" + p.query).lower()
    if re.search(r"[?&](url|redirect|redir|next|goto|dest|target)=https?(%3a|:)", low):
        raise ValueError("havolada ochiq yo'naltirish (redirect) parametri bor")
    dom = [d.strip().lower().lstrip(".") for d in _policy("ad_domains", "").split(",") if d.strip()]
    if dom and not any(host == d or host.endswith("." + d) for d in dom):
        raise ValueError(f"domen ruxsat etilgan ro'yxatda emas ({host})")
    return u


def check_ad_text(*parts: str) -> None:
    """Yoshga mos bo'lmagan/nomaqbul reklama so'zlari (kalit so'zlar bo'yicha — mukammal emas, oddiy filtr). ad_block_words bilan kengaytiriladi."""
    text = " ".join(str(p or "") for p in parts).lower()
    extra = tuple(w.strip().lower() for w in _policy("ad_block_words", "").split(",") if w.strip())
    for w in _DEFAULT_BLOCK_WORDS + extra:
        if w in text:
            raise ValueError(f"nomaqbul/yoshga mos bo'lmagan reklama so'zi: {w!r}")


_HTML_OK = {"b": (), "i": (), "u": (), "em": (), "strong": (), "br": (), "p": (), "div": (), "span": (), "small": (), "h1": (), "h2": (), "h3": (), "h4": (),
            "ul": (), "ol": (), "li": (), "a": ("href",), "img": ("src", "alt", "width", "height")}
_HTML_DROP_CONTENT = {"script", "style", "iframe", "object", "embed", "svg", "math", "template", "noscript", "form", "textarea", "select", "button", "title", "head", "audio", "video"}


def sanitize_html(html: str) -> str:
    """v6.23: xom reklama HTML ni OQ RO'YXAT bo'yicha qayta quradi: skript/iframe/form/style/on* atributlari/javascript: havolalari YO'Q bo'ladi,
    faqat https havola va rasm qoladi. (Mijozda ham skriptsiz sandbox iframe bor — bu ikkinchi himoya qatlami.)"""
    from html import escape
    from html.parser import HTMLParser

    out: list[str] = []

    class P(HTMLParser):
        skip = 0

        def handle_starttag(self, tag, attrs):
            if tag in _HTML_DROP_CONTENT:
                self.skip += 1
                return
            if self.skip or tag not in _HTML_OK:
                return
            keep = []
            for k, v in attrs:
                if k not in _HTML_OK[tag]:
                    continue
                v = (v or "").strip()
                if k in ("href", "src"):
                    try:
                        v = check_ad_url(v)
                    except ValueError:
                        continue                      # yaroqsiz havola/rasm manzili tashlanadi (teg o'zi xavfsiz qoladi)
                keep.append(f' {k}="{escape(v, quote=True)}"')
            if tag == "a":
                keep.append(' rel="noopener noreferrer nofollow" target="_blank"')
            if tag == "img" and not any(x.startswith(" src=") for x in keep):
                return
            out.append(f"<{tag}{''.join(keep)}>")

        def handle_endtag(self, tag):
            if tag in _HTML_DROP_CONTENT:
                self.skip = max(0, self.skip - 1)
            elif not self.skip and tag in _HTML_OK and tag not in ("br", "img"):
                out.append(f"</{tag}>")

        def handle_data(self, data):
            if not self.skip:
                out.append(escape(data))

    p = P(convert_charrefs=True)
    p.feed(html)
    p.close()
    return "".join(out).strip()


def raw_html_allowed() -> bool:
    return _policy("ad_raw_html", "0") in ("1", "true", "on")


def _num(v, default=0.0, lo=0.0, hi=86400.0) -> float:
    try:
        return min(hi, max(lo, float(v)))
    except (TypeError, ValueError):
        return default


def validate_slot(d: dict) -> dict:
    """Bitta slotni tekshirib, normallashtiradi. Xato bo'lsa ValueError (xabar o'zbekcha)."""
    if not isinstance(d, dict):
        raise ValueError("slot obyekt bo'lishi kerak")
    sid = str(d.get("id") or "")
    if not _ID.match(sid):
        raise ValueError(f"id noto'g'ri: {sid!r} (lotin harf, raqam, _ - ; 1-32 belgi)")
    pos, net = str(d.get("position") or ""), str(d.get("network") or "")
    if pos not in POSITIONS:
        raise ValueError(f"{sid}: position {'/'.join(POSITIONS)} dan biri bo'lishi kerak")
    if net not in NETWORKS:
        raise ValueError(f"{sid}: network {'/'.join(NETWORKS)} dan biri bo'lishi kerak")
    s = {"id": sid, "position": pos, "network": net, "enabled": bool(d.get("enabled", True)),
         "required": bool(d.get("required", False)), "strict": bool(d.get("strict", False)), "skip_after": _num(d.get("skip_after"), 0, 0, 120),
         "title": str(d.get("title") or "")[:60], "fallback": str(d.get("fallback") or "")}
    if net == "adsgram":
        bid = str(d.get("block_id") or "").strip()
        if not bid:
            raise ValueError(f"{sid}: adsgram uchun block_id kerak")
        s["block_id"] = bid
    elif net == "video":
        f = str(d.get("file") or "")
        if not _ID.match(f):
            raise ValueError(f"{sid}: video uchun yuklangan reklama fayli (file) kerak")
        s["file"] = f
        link = str(d.get("link") or "")
        if link:
            try:
                link = check_ad_url(link)
            except ValueError as e:
                raise ValueError(f"{sid}: link: {e}")
        s["link"] = link
        s["duration"] = _num(d.get("duration"), 0, 0, 600)
    elif net == "html":
        if not raw_html_allowed():           # v6.21: foydalanuvchi/admin kiritgan xom HTML odatda taqiqlangan (XSS/soxta tugma); 'text' tarmog'idan foydalaning
            raise ValueError(f"{sid}: xom HTML reklama o'chirilgan (xavfsizlik). 'text' yoki 'image' tarmog'ini ishlating (yoki ad_raw_html=1)")
        html = str(d.get("html") or "")
        if not html.strip() or len(html) > 20000:
            raise ValueError(f"{sid}: html bo'sh yoki 20000 belgidan uzun")
        check_ad_text(html)
        html = sanitize_html(html)            # v6.23: oq ro'yxat bo'yicha tozalash (skript/iframe/on*/javascript: olib tashlanadi)
        if not html:
            raise ValueError(f"{sid}: html sanitizatsiyadan keyin bo'sh qoldi")
        s["html"] = html
    elif net == "text":
        title, body, cta = str(d.get("title") or "")[:60], str(d.get("text") or "")[:300], str(d.get("cta") or "")[:24]
        if not (title.strip() or body.strip()):
            raise ValueError(f"{sid}: text reklama uchun title yoki text kerak")
        try:
            check_ad_text(title, body, cta)
        except ValueError as e:
            raise ValueError(f"{sid}: {e}")
        src, link = str(d.get("src") or ""), str(d.get("link") or "")
        try:
            src = check_ad_url(src) if src else ""
            link = check_ad_url(link) if link else ""
        except ValueError as e:
            raise ValueError(f"{sid}: {e}")
        if src.startswith("http://"):
            raise ValueError(f"{sid}: rasm https:// bo'lishi kerak")
        s.update(title=title, text=body, cta=cta, src=src, link=link)
    else:  # image
        src, link = str(d.get("src") or ""), str(d.get("link") or "")
        try:
            src = check_ad_url(src)
            link = check_ad_url(link) if link else ""
        except ValueError as e:
            raise ValueError(f"{sid}: {e}")
        if not src.startswith("https://"):
            raise ValueError(f"{sid}: image src https:// bilan boshlanishi kerak")
        s["src"], s["link"] = src, link
    if pos == "mid":
        at = d.get("at_sec") or []
        if not isinstance(at, list):
            raise ValueError(f"{sid}: at_sec ro'yxat bo'lishi kerak, masalan [120, 300]")
        s["at_sec"] = sorted({int(_num(x, 0, 1, 86400)) for x in at})[:10]
        s["every_sec"] = int(_num(d.get("every_sec"), 0, 0, 86400))
        if not s["at_sec"] and s["every_sec"] < 30:
            raise ValueError(f"{sid}: mid uchun at_sec yoki every_sec (>=30) kerak")
    if pos == "pause":
        s["after_sec"] = int(_num(d.get("after_sec"), 5, 1, 600))
    return s


def parse_slots(raw: str | list | None) -> tuple[list[dict], list[str]]:
    """(to'g'ri slotlar, xatolar). Noto'g'ri slotlar tashlab yuboriladi (butun tizim buzilmaydi)."""
    if isinstance(raw, str):
        try:
            data = json.loads(raw or "[]")
        except ValueError:
            return [], ["JSON noto'g'ri"]
    else:
        data = raw or []
    if not isinstance(data, list):
        return [], ["slotlar ro'yxat bo'lishi kerak: [ {...}, {...} ]"]
    slots, errors, seen = [], [], set()
    for d in data[:MAX_SLOTS]:
        try:
            s = validate_slot(d)
        except ValueError as e:
            errors.append(str(e))
            continue
        if s["id"] in seen:
            errors.append(f"{s['id']}: id takrorlangan")
            continue
        seen.add(s["id"])
        slots.append(s)
    if len(data) > MAX_SLOTS:
        errors.append(f"faqat birinchi {MAX_SLOTS} ta slot olindi")
    return slots, errors


def mid_marks(slot: dict, duration: float) -> list[int]:
    """O'rta reklama vaqtlari (soniya). Oxirgi 20 soniyada yoki boshidan 30 soniya ichida reklama qo'yilmaydi."""
    marks = set(slot.get("at_sec") or [])
    ev = slot.get("every_sec") or 0
    if ev >= 30 and duration > 0:
        marks |= set(range(ev, int(duration), ev))
    lo, hi = 30, (duration - 20) if duration else 10 ** 9
    return sorted(m for m in marks if lo <= m <= hi)


def plan_for(slots: list[dict], duration: float, premium: bool, is_admin: bool = False) -> dict:
    """Foydalanuvchi uchun reja. Premium va admin uchun reklama yo'q."""
    if premium or is_admin:
        return {"slots": [], "banner": []}
    out, banner = [], []
    by_id = {s["id"]: s for s in slots}
    for s in slots:
        if not s["enabled"]:
            continue
        item = dict(s)
        if s["position"] == "mid":
            item["marks"] = mid_marks(s, duration)
            if not item["marks"]:
                continue
        if s["fallback"] and s["fallback"] in by_id and by_id[s["fallback"]]["enabled"]:
            item["fallback_slot"] = by_id[s["fallback"]]
        (banner if s["position"] in BANNER_POSITIONS else out).append(item)
    return {"slots": out, "banner": banner}


def gated_pre(slots: list[dict]) -> dict | None:
    """Server majburlaydigan reklama: `required` bo'lgan, `video` tarmog'idagi birinchi pre-roll."""
    for s in slots:
        if s["enabled"] and s["position"] == "pre" and s["network"] == "video" and s["required"]:
            return s
    return None


# ---------- imzolangan tokenlar (holatsiz) ----------
def _sig(secret: bytes, payload: str) -> str:
    return hmac.new(secret, payload.encode(), hashlib.sha256).hexdigest()[:32]


def make_ad_token(secret: bytes, uid: int, eid: int, slot_id: str, now: float | None = None) -> str:
    p = f"adt.{uid}.{eid}.{slot_id}.{int(now if now is not None else time.time())}"
    return p + "." + _sig(secret, p)


def redeem_ad_token(secret: bytes, token: str, uid: int, min_seconds: float, now: float | None = None,
                    max_age: float = 900.0) -> tuple[int, str] | None:
    """Reklama haqiqatan ko'rilgan bo'lishi mumkinmi: token berilganidan beri kamida min_seconds o'tgan bo'lishi kerak.
    To'g'ri bo'lsa (eid, slot_id) qaytaradi."""
    try:
        kind, tuid, eid, slot_id, ts, sig = token.split(".")
        p = f"{kind}.{tuid}.{eid}.{slot_id}.{ts}"
        now = now if now is not None else time.time()
        if kind != "adt" or int(tuid) != uid or not hmac.compare_digest(_sig(secret, p), sig):
            return None
        if now - int(ts) < min_seconds or now - int(ts) > max_age:
            return None
        return int(eid), slot_id
    except (ValueError, TypeError):
        return None


def make_pass(secret: bytes, uid: int, eid: int, now: float | None = None, ttl: int = 600) -> str:
    p = f"pas.{uid}.{eid}.{int((now if now is not None else time.time()) + ttl)}"
    return p + "." + _sig(secret, p)


def check_pass(secret: bytes, token: str, uid: int, eid: int, now: float | None = None) -> bool:
    try:
        kind, tuid, teid, exp, sig = token.split(".")
        p = f"{kind}.{tuid}.{teid}.{exp}"
        return (kind == "pas" and int(tuid) == uid and int(teid) == eid and int(exp) >= (now if now is not None else time.time())
                and hmac.compare_digest(_sig(secret, p), sig))
    except (ValueError, TypeError, AttributeError):
        return False


def make_media_token(secret: bytes, uid: int, file: str, ttl: int = 1800, now: float | None = None) -> str:
    p = f"spn.{uid}.{file}.{int((now if now is not None else time.time()) + ttl)}"
    return p + "." + _sig(secret, p)


def check_media_token(secret: bytes, token: str, now: float | None = None) -> str | None:
    """To'g'ri bo'lsa sponsor fayl id sini qaytaradi."""
    try:
        kind, uid, file, exp, sig = token.split(".")
        p = f"{kind}.{uid}.{file}.{exp}"
        if kind != "spn" or int(exp) < (now if now is not None else time.time()) or not hmac.compare_digest(_sig(secret, p), sig):
            return None
        return file if _ID.match(file) else None
    except (ValueError, TypeError):
        return None
