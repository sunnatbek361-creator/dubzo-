"""v6.16 — videoga YOZIB QO'YILGAN (hardcoded) subtitrlarni OCR bilan o'qish. Bepul: Tesseract (Apache-2.0) + OpenCV (Apache-2.0); pullik API yo'q.

Usul (arzon -> qimmat):
 1) detect_band: videodan ≤120 kadr namuna olinadi, "ingichka yorqin" (top-hat) matn maskasidan gorizontal matn chiziqlari topiladi; kadrlarning kamida ~6 %
    ida markazga yaqin uchraydigan, lekin deyarli doim turadigan (suv belgisi) bo'lmagan polosa = subtitr polosasi. Polosa topilmasa OCR QILINMAYDI.
 2) Faqat polosa kesimi `ocr_fps` (standart 6) da o'qiladi; kadr maskasi imzosi o'zgarganda yangi "run" boshlanadi; har run uchun ko'pi bilan 3 kadr OCR qilinadi.
 3) Run matni kadrlar ovozi (voting) bilan; ishonch = Tesseract ishonchi x kelishuv. Ishonchsiz run (conf < min_conf) cue QILINMAYDI (rad etilgan hisoblanadi).
 4) So'zma-so'z chiqadigan (karaoke/"pop") subtitrlar: qisqa ketma-ket runlar bitta jumlaga birlashtiriladi.
CHEKLOVLAR (ochiq): kichik/yorqin bo'lmagan/rangli-ko'lankali matn, polosa joyi videoda o'zgarsa, animatsiyali harflar — noto'g'ri yoki bo'sh natija berishi mumkin;
yozuv tili `ocr_langs` (standart eng) bilan cheklangan; vaqt aniqligi ≈ 1/ocr_fps. Aniqlik faqat real yorliqsiz videolarda qo'lda ko'rib baholangan (REAL_VIDEO_TEST_REPORT.md)."""
from __future__ import annotations

import collections
import logging
import re
import subprocess
import time
from dataclasses import dataclass, field

import numpy as np

import subs

log = logging.getLogger("subocr")
UPSCALE = 3          # Tesseract uchun kattalashtirish (2 tezroq, aniqligi real videoda o'lchanadi)

try:  # ixtiyoriy: o'rnatilmagan bo'lsa OCR "mavjud emas" deb ochiq xabar beradi
    import cv2
    import pytesseract
    _OK = True
except Exception:  # noqa: BLE001
    cv2 = pytesseract = None
    _OK = False


def available() -> tuple[bool, str]:
    if not _OK:
        return False, "opencv yoki pytesseract o'rnatilmagan"
    try:
        pytesseract.get_tesseract_version()
    except Exception:  # noqa: BLE001
        return False, "tesseract dasturi topilmadi"
    return True, ""


def installed_langs() -> set[str]:
    try:
        return set(pytesseract.get_languages(config=""))
    except Exception:  # noqa: BLE001
        return {"eng"}


@dataclass
class Band:
    y0: int                # polosa (sampl kadr kengligi W bo'yicha px)
    y1: int
    W: int
    H: int
    frames: int            # nechta namuna kadrda uchradi
    samples: int
    note: str = ""


# ------------------------------------------------------------------ video o'qish
def probe_video(video: str) -> dict:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,start_time:format=duration", "-of", "default=nw=1", video],
                       capture_output=True, text=True, timeout=30)
    d = dict(ln.split("=", 1) for ln in r.stdout.split() if "=" in ln)
    return {"w": int(d.get("width", 0)), "h": int(d.get("height", 0)), "dur": float(d.get("duration", 0) or 0), "v_start": float(d.get("start_time", 0) or 0)}


def _frames(video: str, fps: float, width: int, vf_extra: str = "", t0: float = 0.0, dur: float | None = None, height: int | None = None):
    """Gray kadrlar generatori: (vaqt, ndarray). Vaqt = video boshiga nisbatan (birinchi kadr = 0)."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{t0:.3f}", "-i", video]
    if dur:
        cmd += ["-t", f"{dur:.3f}"]
    vf = f"fps={fps:.4f},scale={width}:-2" + (("," + vf_extra) if vf_extra else "") + ",format=gray"
    cmd += ["-vf", vf, "-f", "rawvideo", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        info = probe_video(video)
        h = height or int(round(info["h"] * width / max(info["w"], 1) / 2) * 2)
        n = width * h
        k = 0
        while True:
            buf = p.stdout.read(n)
            if len(buf) < n:
                break
            yield t0 + k / fps, np.frombuffer(buf, np.uint8).reshape(h, width)
            k += 1
    finally:
        p.kill()
        p.wait()


# ------------------------------------------------------------------ maska va matn chiziqlari
def text_mask(g: np.ndarray) -> np.ndarray:
    """Yorqin ingichka tuzilmalar (oq matn) — keng yorqin fonlarda ham (top-hat)."""
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15))
    th = cv2.morphologyEx(g, cv2.MORPH_TOPHAT, k)
    _, m = cv2.threshold(th, 60, 255, cv2.THRESH_BINARY)
    m &= (g > 170).astype(np.uint8) * 255
    return m


def lines_in(m: np.ndarray, min_w_frac: float = 0.08) -> list[tuple[int, int, int, int]]:
    d = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_RECT, (21, 3)))
    n, _, st, _ = cv2.connectedComponentsWithStats(d)
    H, W = m.shape
    out = []
    for i in range(1, n):
        x, y, w, h, _a = (int(v) for v in st[i])
        if w >= min_w_frac * W and 8 <= h <= max(0.16 * H, 0.10 * W) and w / max(h, 1) >= 2.0:     # v6.16: tor polosa kesimida (H kichik) matn balandligi kenglikka nisbatan baholanadi
            out.append((x, y, w, h))
    return sorted(out, key=lambda b: b[1])


def detect_band(video: str, info: dict | None = None, max_samples: int = 120, width: int = 540) -> Band | None:
    info = info or probe_video(video)
    dur = max(info["dur"], 0.1)
    n = int(min(max_samples, max(20, dur)))
    fps = n / dur
    per_frame: list[list[tuple[int, int, int, int]]] = []
    H = W = 0
    for _t, g in _frames(video, fps, width):
        H, W = g.shape
        per_frame.append(lines_in(text_mask(g)))
    if not per_frame:
        return None
    S = len(per_frame)
    # chiziqlarni y bo'yicha guruhlash (markazga yaqin, keng)
    pts = []
    for fi, ls in enumerate(per_frame):
        for (x, y, w, h) in ls:
            if abs((x + w / 2) - W / 2) <= 0.25 * W:
                pts.append((fi, y + h / 2, h, x, w))
    if not pts:
        return None
    bins = collections.defaultdict(set)
    tol = 0.03 * H
    for fi, yc, h, x, w in pts:
        bins[int(yc // tol)].add(fi)
    # qo'shni bin'larni birlashtirib, eng ko'p kadrda uchraganini tanlash
    best, best_score = None, 0.0
    for b in sorted(bins):
        fr = set().union(*(bins.get(k, set()) for k in (b - 1, b, b + 1)))
        score = len(fr)
        if score > best_score:
            best, best_score = b, score
    fr_in = {fi for fi, yc, *_ in pts if abs(yc - (best + 0.5) * tol) <= 1.6 * tol}
    if len(fr_in) < max(3, 0.06 * S):
        return Band(0, 0, W, H, len(fr_in), S, "subtitr polosasi topilmadi (matn kam uchradi)")
    if len(fr_in) > 0.85 * S:
        return Band(0, 0, W, H, len(fr_in), S, "polosa deyarli doim turadi (suv belgisi/statik yozuv) — subtitr emas")
    sel = [(yc, h) for fi, yc, h, x, w in pts if fi in fr_in and abs(yc - (best + 0.5) * tol) <= 1.6 * tol]
    ys = [yc - h / 2 for yc, h in sel] + [yc + h / 2 for yc, h in sel]
    med_h = float(np.median([h for _, h in sel]))
    # ko'p qatorli subtitr: yuqori/pastki qo'shni qatorlarni ham qo'shamiz (qator balandligining ~2 baravari ichida)
    y0 = max(0, int(np.percentile(ys, 3) - 2.2 * med_h))
    y1 = min(H, int(np.percentile(ys, 97) + 2.2 * med_h))
    return Band(y0, y1, W, H, len(fr_in), S, "ok")


# ------------------------------------------------------------------ OCR
def _trim_edges(words: list) -> list:
    """Chetlardagi harfsiz tokenlar (>, —, 7, \\) va yolg'iz kichik harflar (I/A dan boshqa) olib tashlanadi."""
    def junk(w: str) -> bool:
        letters = [ch for ch in w if ch.isalpha()]
        return not letters or (len(letters) == 1 and len(w.strip(".,!?'\"")) == 1 and w.strip(".,!?'\"") not in ("I", "A", "a", "I'm"))
    i, j = 0, len(words)
    while i < j and junk(words[i][0]):
        i += 1
    while j > i and junk(words[j - 1][0]):
        j -= 1
    return words[i:j]


_WEAK = re.compile(r"^(\||[A-Za-z']{1,4})$")


def _weak_ok(w: str, raw_w: list, k: int) -> bool:
    """Past ishonchli, qisqa, harfli (yoki '|') token — agar yonida ishonchli (>=45) so'z bo'lsa."""
    if not _WEAK.match(w):
        return False
    return any(c >= 45 for _, c in raw_w[max(0, k - 1):k + 2] if _ is not None)


def _fix_weak(w: str) -> str:
    return {"|": "I", "lam": "I am", "lm": "I'm", "l'm": "I'm"}.get(w, w)


def _ocr_line(crop: np.ndarray, langs: str) -> tuple[str, float]:
    """Bitta matn chizig'i. 1-variant (teskari kulrang) yetarlicha ishonchli bo'lsa (>=0.85) to'xtaydi, aks holda 2-variant (yorqinlik chegarasi 200)."""
    best = ("", 0.0)
    up = cv2.resize(crop, None, fx=UPSCALE, fy=UPSCALE, interpolation=cv2.INTER_CUBIC)
    for mk in (lambda: 255 - up, lambda: 255 - cv2.threshold(up, 200, 255, cv2.THRESH_BINARY)[1]):
        try:
            d = pytesseract.image_to_data(mk(), lang=langs, config="--psm 7", output_type=pytesseract.Output.DICT)
        except Exception:  # noqa: BLE001
            continue
        raw_w = [(w.strip(), float(c)) for w, c in zip(d["text"], d["conf"]) if w.strip() and float(c) >= 0]
        words = []
        for k, (w, c) in enumerate(raw_w):
            if c >= 45:
                words.append((w, c))
            elif _weak_ok(w, raw_w, k):                      # v6.16: qisqa past ishonchli so'z ("I am" -> "| am") yo'qolmasin; ishonch hisobiga kirmaydi
                words.append((_fix_weak(w), -1.0))
        words = _trim_edges(words)
        strong = [c for _, c in words if c >= 0]
        if not strong:
            continue
        txt = " ".join(w for w, _ in words)
        conf = sum(strong) / len(strong) / 100.0
        if conf > best[1]:
            best = (txt, conf)
        if best[1] >= 0.85:
            break
    return best


def read_frame(g: np.ndarray, langs: str) -> tuple[str, float]:
    """Polosa kesimidagi bir kadr: barcha matn chiziqlari yuqoridan pastga; qaytaradi (matn, ishonch)."""
    m = text_mask(g)
    ls = lines_in(m, 0.05)
    if not ls:
        return "", 0.0
    parts, confs = [], []
    for (x, y, w, h) in ls[:3]:
        pad = 8
        crop = g[max(0, y - pad):y + h + pad, max(0, x - pad):x + w + pad]
        t, c = _ocr_line(crop, langs)
        if t:
            parts.append(t)
            confs.append(c)
    if not parts:
        return "", 0.0
    return " ".join(parts), float(np.mean(confs))


def _norm(t: str) -> str:
    return re.sub(r"[^\w]+", " ", t.casefold()).strip()


def _good_text(t: str) -> bool:
    a = sum(ch.isalnum() for ch in t)
    return a >= 3 and a / max(len(t.replace(" ", "")), 1) >= 0.7


@dataclass
class OCRResult:
    cues: list = field(default_factory=list)
    band: Band | None = None
    runs: int = 0
    rejected: int = 0
    seconds: dict = field(default_factory=dict)
    note: str = ""
    frames_read: int = 0
    ocr_calls: int = 0


def read_video(video: str, langs: str = "eng", fps: float = 6.0, min_conf: float = 0.55, budget_s: float = 180.0, max_runs: int = 600) -> OCRResult:
    """Hardcoded subtitrlarni o'qiydi. Qaytaradi OCRResult (cues: subs.Cue(source='ocr', conf=...)). Vaqtlar video boshiga nisbatan."""
    res = OCRResult()
    ok, why = available()
    if not ok:
        res.note = "OCR mavjud emas: " + why
        return res
    avail = installed_langs()
    use = "+".join(x for x in langs.split("+") if x in avail) or "eng"
    t_all = time.perf_counter()
    info = probe_video(video)
    t0 = time.perf_counter()
    band = detect_band(video, info)
    res.seconds["band"] = round(time.perf_counter() - t0, 2)
    res.band = band
    if band is None or band.note != "ok":
        res.note = (band.note if band else "kadr o'qilmadi")
        return res
    W0 = 720
    # polosa koordinatalari (540 kenglikdagi namuna) -> W0 kenglikdagi crop
    sc = W0 / band.W
    cy0, ch = int(band.y0 * sc) // 2 * 2, max(int((band.y1 - band.y0) * sc) // 2 * 2, 16)
    t1 = time.perf_counter()
    runs: list[dict] = []
    cur = None
    prev_sig = None
    miss = 0
    for t, g in _frames(video, fps, W0, vf_extra=f"crop={W0}:{ch}:0:{cy0}", height=ch):
        res.frames_read += 1
        m = text_mask(g)
        present = bool(lines_in(m, 0.05))
        sig = cv2.resize(m, (48, 8), interpolation=cv2.INTER_AREA) > 40
        same = prev_sig is not None and (np.logical_and(sig, prev_sig).sum() / max(np.logical_or(sig, prev_sig).sum(), 1)) >= 0.45
        if present and cur is not None and same:
            cur["end"] = t + 1.0 / fps
            cur["frames"].append((t, g))
            miss = 0
        elif present:
            if cur is not None:
                runs.append(cur)
            cur = {"start": t, "end": t + 1.0 / fps, "frames": [(t, g)]}
            miss = 0
        else:
            miss += 1
            if cur is not None and miss >= 2:
                runs.append(cur)
                cur = None
        prev_sig = sig if present else None
    if cur is not None:
        runs.append(cur)
    res.seconds["scan"] = round(time.perf_counter() - t1, 2)
    res.runs = len(runs)
    t2 = time.perf_counter()
    raw: list[subs.Cue] = []
    import os
    from concurrent.futures import ThreadPoolExecutor
    os.environ.setdefault("OMP_THREAD_LIMIT", "1")          # tesseract ichki ko'p oqimi bilan raqobatlashmasin: parallellik runlar bo'yicha

    def _do(r):
        fr = r["frames"]
        pick = sorted({0, len(fr) // 2, len(fr) - 1}) if len(fr) >= 3 else list(range(len(fr)))
        votes = []
        calls = 0
        for k in pick:
            if time.perf_counter() - t_all > budget_s:
                return "budget", None, calls
            calls += 1
            txt, conf = read_frame(fr[k][1], use)
            if txt and _good_text(txt):
                votes.append((txt, conf))
            if len(votes) >= 2 and _norm(votes[0][0]) == _norm(votes[1][0]):
                break                                        # ikki kadr kelishdi — yetarli
        if not votes:
            return "rej", None, calls
        cnt = collections.Counter(_norm(v[0]) for v in votes)
        top, n_top = cnt.most_common(1)[0]
        txt, conf = max((v for v in votes if _norm(v[0]) == top), key=lambda v: v[1])
        agree = n_top / len(votes) if len(votes) > 1 else 0.85
        conf = float(conf) * (0.6 + 0.4 * agree)
        if conf < min_conf:
            return "rej", None, calls
        return "ok", subs.Cue(r["start"], r["end"], txt.strip(), "ocr", round(conf, 3)), calls

    todo = runs[:max_runs]
    with ThreadPoolExecutor(max_workers=max(1, min(2, os.cpu_count() or 1))) as ex:
        outs = list(ex.map(_do, todo))                       # tartib saqlanadi (map)
    for st, cue, calls in outs:
        res.ocr_calls += calls
        if st == "ok":
            raw.append(cue)
        elif st == "rej":
            res.rejected += 1
        else:
            res.note = f"OCR vaqt byudjeti ({budget_s:.0f}s) tugadi"
    if len(runs) > max_runs:
        res.note = (res.note + "; " if res.note else "") + f"{len(runs) - max_runs} run max_runs tufayli o'qilmadi"
    res.seconds["ocr"] = round(time.perf_counter() - t2, 2)
    raw = _merge_partial(_merge_wordpop(raw))
    cues, removed = subs.dedupe(raw, tol=0.5)
    res.cues = cues
    res.seconds["total"] = round(time.perf_counter() - t_all, 2)
    return res


def _merge_wordpop(cues: list) -> list:
    """So'zma-so'z chiqadigan subtitrlar: qisqa (≤0.9 s) ketma-ket (bo'shliq ≤0.35 s) bir-ikki so'zli runlar -> bitta jumla (pauza yoki .?! da to'xtaydi)."""
    out: list = []
    cur = None
    for c in cues:
        short = c.dur() <= 0.95 and len(c.text.split()) <= 2
        if short and cur is not None and c.start - cur.end <= 0.35 and len(cur.text.split()) < 14 and not re.search(r"[.!?…]$", cur.text):
            if _norm(c.text) != _norm(cur.text.split()[-1]):
                cur.text += " " + c.text
            cur.end = c.end
            cur.conf = min(cur.conf, c.conf)
            continue
        if cur is not None:
            out.append(cur)
        cur = subs.Cue(c.start, c.end, c.text, c.source, c.conf) if short else None
        if not short:
            out.append(c)
    if cur is not None:
        out.append(cur)
    return out


def _merge_partial(cues: list) -> list:
    """Yaqin (bo'shliq <=0.35 s) cue'lardan biri ikkinchisining qismi bo'lsa (matn paydo bo'lish/so'nish kadri) — uzunrog'iga qo'shiladi."""
    import difflib
    out: list = []
    for c in cues:
        if out and c.start - out[-1].end <= 0.35:
            a, b = _norm(out[-1].text), _norm(c.text)
            if a and b and (a in b or b in a or difflib.SequenceMatcher(None, a, b).ratio() >= 0.8):
                keep = out[-1] if (len(a) > len(b) or (len(a) == len(b) and out[-1].conf >= c.conf)) else c
                keep = subs.Cue(out[-1].start, max(out[-1].end, c.end), keep.text, "ocr", max(out[-1].conf, c.conf) if keep is c else keep.conf)
                out[-1] = keep
                continue
        out.append(c)
    return out
