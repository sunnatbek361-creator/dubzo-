"""v6.16 — videodagi ICHKI subtitr streamlarini topish, ajratib olish va vaqt belgilari bilan o'qish (past/shovqinli ovoz uchun zaxira).

ffprobe/ffmpeg orqali: SRT/SubRip, ASS/SSA, WebVTT, mov_text va boshqa MATN subtitrlari -> SRT -> `Cue(start, end, text)`.
BITMAP subtitrlar (hdmv_pgs, dvd/dvb subtitle, xsub) matn emas: bu modul ularni o'qimaydi (OCR bilan o'qish ALOHIDA va hozircha amalga oshirilmagan) —
ro'yxatda `bitmap=True` deb ko'rsatiladi va tanlanmaydi.

Vaqt: subtitr vaqtlari konteyner boshiga nisbatan; pipeline "video vaqti"da ishlaydi -> `shift(cues, -v_start)`.
Hech narsa taxmin qilinmaydi: o'qib bo'lmagan stream sababi bilan qaytariladi (jim tashlanmaydi). Kalit/tarmoq ishlatilmaydi.
"""
from __future__ import annotations

import html
import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

log = logging.getLogger("subs")

BITMAP_CODECS = {"hdmv_pgs_subtitle", "dvd_subtitle", "dvb_subtitle", "xsub", "pgssub", "dvdsub", "dvb_teletext"}
TEXT_CODECS = {"subrip", "srt", "ass", "ssa", "webvtt", "mov_text", "text", "microdvd", "subviewer", "subviewer1", "jacosub", "sami", "realtext", "stl", "mpl2", "vplayer", "pjs", "ttml"}
MAX_CUES = 5000
MAX_TEXT = 600


@dataclass
class Cue:
    start: float
    end: float
    text: str
    source: str = "embedded"       # embedded | ocr
    conf: float = 1.0
    lang: str = ""
    stream: int = -1

    def dur(self) -> float:
        return self.end - self.start


@dataclass
class StreamInfo:
    sub_idx: int                   # subtitr streamlari ichidagi tartib (-map 0:s:N)
    index: int                     # umumiy stream indeksi
    codec: str
    lang_tag: str = ""
    title: str = ""
    forced: bool = False
    hearing_impaired: bool = False
    default: bool = False
    bitmap: bool = False
    status: str = "pending"        # pending | ok | empty | bitmap_unsupported | extract_failed | parse_failed | unknown_codec
    reason: str = ""
    n_cues: int = 0
    lang: str = ""
    lang_conf: float = 0.0
    seconds: float = 0.0


# ------------------------------------------------------------------ ffprobe
def probe_streams(video: str, timeout: int = 30) -> list[StreamInfo]:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "s", "-show_entries",
                        "stream=index,codec_name:stream_tags=language,title:stream_disposition=default,forced,hearing_impaired",
                        "-of", "json", video], capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("ffprobe subtitr streamlarini o'qiy olmadi: " + (r.stderr or "")[-160:])
    out: list[StreamInfo] = []
    for n, s in enumerate(json.loads(r.stdout or "{}").get("streams", [])):
        codec = str(s.get("codec_name") or "").lower()
        tags, disp = s.get("tags") or {}, s.get("disposition") or {}
        si = StreamInfo(n, int(s.get("index", n)), codec, str(tags.get("language") or tags.get("LANGUAGE") or "").lower(), str(tags.get("title") or tags.get("TITLE") or ""),
                        bool(disp.get("forced")), bool(disp.get("hearing_impaired")), bool(disp.get("default")))
        if codec in BITMAP_CODECS:
            si.bitmap, si.status, si.reason = True, "bitmap_unsupported", "bitmap subtitr (matn emas); OCR bilan o'qish amalga oshirilmagan"
        elif codec and codec not in TEXT_CODECS:
            si.status, si.reason = "unknown_codec", f"noma'lum codec: {codec}"
        out.append(si)
    return out


# ------------------------------------------------------------------ matn tozalash va parser
_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})\s*-->\s*(?:(\d+):)?(\d{1,2}):(\d{2})[,.](\d{1,3})")
_TAG = re.compile(r"<[^>]{1,80}>|\{\\[^}]{0,120}\}|\{[^}]{0,60}\}")
_MUSIC = re.compile(r"[♪♫♬#]+")


def _t(h, m, s, ms) -> float:
    return int(h or 0) * 3600 + int(m) * 60 + int(s) + int((ms + "00")[:3]) / 1000.0


def clean_text(t: str) -> str:
    t = html.unescape(t or "")
    t = t.replace("\\N", "\n").replace("\\n", "\n").replace("\\h", " ")
    t = _TAG.sub("", t)
    t = _MUSIC.sub(" ", t) if re.fullmatch(r"[\s♪♫♬#]*", t) is None else ""
    lines = [re.sub(r"\s+", " ", ln).strip() for ln in t.split("\n")]
    return "\n".join(ln for ln in lines if ln)[:MAX_TEXT]


def parse_srt(data: str) -> list[Cue]:
    """SRT / WebVTT matnini o'qiydi (BOM, CRLF, nuqta/vergul, soatsiz VTT vaqtlari, teglar, ASS qoldiqlari). Buzilgan blok tashlanadi (hisoblanadi)."""
    data = (data or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    cues: list[Cue] = []
    for block in re.split(r"\n\s*\n", data):
        lines = [ln for ln in block.split("\n")]
        k = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if k is None:
            continue
        m = _TS.search(lines[k])
        if not m:
            continue
        a = _t(m.group(1), m.group(2), m.group(3), m.group(4))
        b = _t(m.group(5), m.group(6), m.group(7), m.group(8))
        text = clean_text("\n".join(lines[k + 1:]))
        if not text or b <= a:
            continue
        cues.append(Cue(a, b, text))
        if len(cues) >= MAX_CUES:
            break
    cues.sort(key=lambda c: (c.start, c.end))
    return cues


_DASH = re.compile(r"^\s*[-–—]\s*")


def split_dash_dialog(cues: list[Cue]) -> list[Cue]:
    """'- Salom.\\n- Qalaysan?' -> ikki personaj = ikki cue (davomiylik matn uzunligiga proporsional)."""
    out: list[Cue] = []
    for c in cues:
        lines = c.text.split("\n")
        if len(lines) >= 2 and sum(1 for ln in lines if _DASH.match(ln)) >= 2:
            parts = [_DASH.sub("", ln).strip() for ln in lines if _DASH.match(ln)]
            tot = sum(len(p) for p in parts) or 1
            t = c.start
            for p in parts:
                d = c.dur() * len(p) / tot
                out.append(Cue(t, t + d, p, c.source, c.conf, c.lang, c.stream))
                t += d
        else:
            out.append(Cue(c.start, c.end, re.sub(r"\s*\n\s*", " ", _DASH.sub("", c.text)).strip(), c.source, c.conf, c.lang, c.stream))
    return out


def _norm(t: str) -> str:
    return re.sub(r"\W+", " ", t.casefold()).strip()


def dedupe(cues: list[Cue], tol: float = 0.35) -> tuple[list[Cue], int]:
    """Bir xil matnli va deyarli bir xil vaqtli (yoki ustma-ust tushgan) cue'larni birlashtiradi. Qaytaradi: (cue'lar, olib tashlangan soni)."""
    out: list[Cue] = []
    removed = 0
    for c in sorted(cues, key=lambda x: (x.start, x.end)):
        prev = next((p for p in reversed(out[-6:]) if _norm(p.text) == _norm(c.text) and c.start <= p.end + tol), None)
        if prev is not None:
            prev.end = max(prev.end, c.end)
            prev.conf = max(prev.conf, c.conf)
            removed += 1
        else:
            out.append(c)
    return out, removed


def shift(cues: list[Cue], delta: float) -> list[Cue]:
    out = []
    for c in cues:
        a, b = c.start + delta, c.end + delta
        if b <= 0:
            continue
        out.append(Cue(max(a, 0.0), b, c.text, c.source, c.conf, c.lang, c.stream))
    return out


# ------------------------------------------------------------------ ajratib olish
def extract_stream(video: str, sub_idx: int, out_srt: str, timeout: int = 120) -> str:
    """ffmpeg: -map 0:s:N -c:s srt (SRT/ASS/SSA/VTT/mov_text hammasi SRT'ga). Qaytaradi: SRT matni; xatoda RuntimeError (sabab bilan)."""
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-map", f"0:s:{sub_idx}", "-c:s", "srt", "-f", "srt", out_srt],
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0 or not Path(out_srt).exists():
        raise RuntimeError("ffmpeg subtitrni ajrata olmadi: " + (r.stderr or "")[-200:])
    return Path(out_srt).read_text(encoding="utf-8", errors="replace")


def load_file(path: str, workdir: str | None = None) -> list[Cue]:
    """Tashqi subtitr fayli (.srt/.vtt/.ass/.ssa/...) — SRT/VTT to'g'ridan-to'g'ri, qolganlari ffmpeg orqali SRT'ga."""
    p = Path(path)
    if p.suffix.lower() in (".srt", ".vtt"):
        return parse_srt(p.read_text(encoding="utf-8", errors="replace"))
    out = Path(workdir or p.parent) / (p.stem + ".conv.srt")
    r = subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(p), "-f", "srt", str(out)], capture_output=True, text=True, timeout=120)
    if r.returncode != 0:
        raise RuntimeError("subtitr faylini o'qib bo'lmadi: " + (r.stderr or "")[-160:])
    return parse_srt(out.read_text(encoding="utf-8", errors="replace"))


def detect_lang(cues: list[Cue], tag: str = "") -> tuple[str, float]:
    """Subtitr tili: matndan (langs.detect, offlayn). Matn ishonchsiz bo'lsa stream tegiga (ISO-639-2 -> 1) tayaniladi, ammo ishonch past qo'yiladi."""
    try:
        import langs
        sample = " ".join(c.text for c in cues[:80])[:2500]
        r = langs.detect(sample)
        if r.code != "und" and r.conf >= 0.5:
            return r.code, float(r.conf)
    except Exception:  # noqa: BLE001
        log.warning("subtitr tilini aniqlashda xato", exc_info=True)
    t = _iso1(tag)
    return (t, 0.4) if t else ("und", 0.0)


_ISO3 = {"eng": "en", "rus": "ru", "kor": "ko", "zho": "zh", "chi": "zh", "jpn": "ja", "tur": "tr", "ara": "ar", "spa": "es", "fra": "fr", "fre": "fr", "deu": "de", "ger": "de",
         "ita": "it", "por": "pt", "hin": "hi", "ind": "id", "ukr": "uk", "uzb": "uz", "kaz": "kk", "fas": "fa", "per": "fa", "nld": "nl", "dut": "nl", "pol": "pl", "tha": "th", "vie": "vi"}


def _iso1(tag: str) -> str:
    t = (tag or "").lower().split("-")[0]
    return _ISO3.get(t, t if len(t) == 2 else "")


def read_all(video: str, workdir: str, v_start: float = 0.0, timeout: int = 120) -> dict:
    """Barcha MATN subtitr streamlarini ajratib, o'qib, tilini aniqlab qaytaradi.
    {'streams': [StreamInfo], 'cues': {sub_idx: [Cue]}, 'seconds': float}. Har bir streamning holati va sababi `StreamInfo.status/reason` da."""
    t0 = time.perf_counter()
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    infos = probe_streams(video)
    cues_by: dict[int, list[Cue]] = {}
    for si in infos:
        if si.status != "pending":
            continue
        t1 = time.perf_counter()
        try:
            raw = extract_stream(video, si.sub_idx, str(wd / f"sub{si.sub_idx}.srt"), timeout=timeout)
            cues = parse_srt(raw)
        except Exception as e:  # noqa: BLE001
            si.status, si.reason = "extract_failed", str(e)[:200]
            log.warning("subtitr stream %d ajratilmadi: %s", si.sub_idx, si.reason)
            continue
        finally:
            si.seconds = round(time.perf_counter() - t1, 3)
        cues = split_dash_dialog(cues)
        cues, _ = dedupe(cues)
        if not cues:
            si.status, si.reason = "empty", "subtitr streamida matn yo'q"
            continue
        cues = shift(cues, -float(v_start or 0.0))
        si.lang, si.lang_conf = detect_lang(cues, si.lang_tag)
        for c in cues:
            c.lang, c.stream = si.lang, si.sub_idx
        si.status, si.n_cues = "ok", len(cues)
        cues_by[si.sub_idx] = cues
    return {"streams": infos, "cues": cues_by, "seconds": round(time.perf_counter() - t0, 3)}


def choose_stream(infos: list[StreamInfo], cues_by: dict, target: str = "uz", prefer: tuple = ("en",)) -> tuple[int | None, dict]:
    """Bir videoda bir nechta streamdan BITTA asosiy dialog streamini tanlaydi va har birining sababini qaytaradi.
    Qoidalar: faqat 'ok'; maqsad tilidagi stream bo'lsa — o'sha (tarjima shart emas); aks holda majburiy (forced) va karlar-uchun (SDH) streamlar
    to'liq streamdan keyin; til afzalligi (prefer); eng ko'p cue. Bir xil tildagi takror streamlar 'duplicate' deb belgilanadi."""
    why: dict = {}
    ok = [s for s in infos if s.status == "ok"]
    for s in infos:
        if s.status != "ok":
            why[s.sub_idx] = s.status + (": " + s.reason if s.reason else "")
    if not ok:
        return None, why

    def score(s: StreamInfo) -> tuple:
        return (1 if s.lang == target else 0, 0 if s.forced else 1, 0 if s.hearing_impaired else 1,
                1 if s.lang in prefer else 0, s.n_cues, int(s.lang_conf * 10))
    ranked = sorted(ok, key=score, reverse=True)
    best = ranked[0]
    for s in ranked:
        if s is best:
            why[s.sub_idx] = "tanlandi"
        elif s.lang == best.lang:
            why[s.sub_idx] = "duplicate (bir xil til, kamroq cue/sifat)"
        else:
            why[s.sub_idx] = f"boshqa til ({s.lang}); asosiy: {best.lang}"
    return best.sub_idx, why
