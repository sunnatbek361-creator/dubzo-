"""v6.17 — yakuniy chiqish (final output) validatsiyasi va job natijasi (outcome).

Telegramga/Mini Appga faqat shu yerdan o'tgan fayl yuboriladi. Tekshiruvlar (haqiqiy ffprobe/ffmpeg bilan):
  fayl bor va hajmi yetarli; asl videoning o'zi EMAS (yo'l, hajm+SHA-256, audio to'lqin korrelyatsiyasi); video va audio oqimi bor;
  video va audio paketlarining oxirgi PTS farqi <= tol (standart 0.10 s); davomiylik asl video bilan mos (kesilmagan/cho'zilmagan);
  har dublyaj oynasida dublyaj energiyasi bor; ledger: hisobga olinmagan segment yo'q va kamida bitta dialog dublyaj qilingan.
Natija `workdir/outcome.json` ga yoziladi (done | partial | failed) — main.py yuborishdan oldin aynan shuni o'qiydi,
shuning uchun job holati va yuboriladigan fayl yo'li bir-biriga mos bo'ladi.
Chegaralar (ochiq): "asl audio bilan bir xil" chegarasi (korrelyatsiya 0.97) a-priori; haqiqiy AAC qayta kodlash ~1.0 beradi, dublyaj esa ancha past (testda o'lchangan).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

TOL = 0.10                    # A/V va davomiylik farqi chegarasi (soniya)
MIN_SIZE = 2048               # bundan kichik fayl video emas
SAME_AUDIO_RHO = 0.97       # dublyaj oynalarida asl audio bilan o'rtacha korrelyatsiya shundan yuqori bo'lsa — "asl audio o'zgarmagan"
MIN_CHECK_WIN = 0.6         # v6.19
EMPTY_TOL_PCT = 12.0        # v6.19: >=8 oynadan iborat videoda shu ulushgacha bo'sh oyna videoni to'xtatmaydi (ogohlantirish)
LEAK_MAX_DB = -18.0         # v6.22: dublyaj oynasida asl nutq darajasi (asl nutqqa nisbatan) shundan baland bo'lsa — "original tilda qolgan"
SIGMA = 3.0                 # v6.22: alpha - SIGMA*se > chegara bo'lsagina 'qolgan' deyiladi (empirik null bo'yicha)
LEAK_TAIL = 0.5             # v6.22: oyna oxiridan keyingi shuncha soniya ham tekshiriladi (STT so'z dumi, "TTS tugagach inglizcha qayta eshitiladi")
OUTCOME_FILE = "outcome.json"


@dataclass
class Result:
    ok: bool = True
    problems: list = field(default_factory=list)     # qattiq xatolar: chiqish yaroqsiz
    soft: list = field(default_factory=list)         # yumshoq (qisman natija): chiqish yaroqli, lekin to'liq emas
    metrics: dict = field(default_factory=dict)

    def fail(self, msg: str):
        self.ok = False
        self.problems.append(msg)

    def text(self) -> str:
        return "; ".join(self.problems + self.soft) or "OK"


def _run(cmd, timeout=300):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def stream_info(path: str) -> dict:
    """Paket darajasida: har oqimning birinchi/oxirgi PTS (oxirgi = pts+duration), davomiylik, start_time. Oqim yo'q bo'lsa None."""
    out: dict = {"v": None, "a": None}
    j = json.loads(_run(["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=index,codec_type,codec_name,start_time,duration",
                         "-of", "json", path], 60).stdout or "{}")
    fmt_dur = float((j.get("format") or {}).get("duration") or 0.0)
    out["size"] = int((j.get("format") or {}).get("size") or 0)
    out["format_duration"] = fmt_dur
    for k, sel in (("v", "video"), ("a", "audio")):
        s = next((x for x in j.get("streams", []) if x.get("codec_type") == sel), None)
        if not s:
            continue
        r = _run(["ffprobe", "-v", "error", "-select_streams", f"{k}:0", "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0", path], 120)
        first, end = None, 0.0
        for ln in r.stdout.splitlines():
            p = ln.split(",")
            try:
                t = float(p[0])
                d = float(p[1]) if len(p) > 1 and p[1] not in ("", "N/A") else 0.0
            except (ValueError, IndexError):
                continue
            first = t if first is None or t < first else first
            end = max(end, t + d)
        st = s.get("start_time")
        out[k] = {"codec": s.get("codec_name"), "start": float(st) if st not in (None, "N/A", "") else (first or 0.0),
                  "first_pkt": first if first is not None else 0.0, "end": end,
                  "dur": (end - (first or 0.0)) if first is not None else 0.0}
    return out


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _mono16k(path: str):
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vn", "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True, timeout=300)
    return np.frombuffer(r.stdout, dtype="<i2").astype("float32") / 32768.0


def window_correlation(x_src, x_out, a: float, b: float, sr: int = 16000, max_lag: float = 0.35) -> float | None:
    """[a,b] oynada asl va chiqish audiosining maksimal normallashtirilgan o'zaro korrelyatsiyasi (lag +-max_lag). Nutq yo'q bo'lsa None."""
    import numpy as np
    i, j = int(a * sr), int(b * sr)
    s, o = x_src[i:j], x_out[max(i - int(max_lag * sr), 0): j + int(max_lag * sr)]
    if len(s) < sr // 4 or len(o) < len(s):
        return None
    if float(np.sqrt(np.mean(s ** 2))) < 1e-3:
        return None                                   # asl oynada nutq yo'q — taqqoslash ma'nosiz
    n = len(o) + len(s)
    nf = 1 << (n - 1).bit_length()
    cc = np.fft.irfft(np.fft.rfft(o, nf) * np.conj(np.fft.rfft(s, nf)), nf)[: len(o) - len(s) + 1]
    # normallashtirish: har lag uchun chiqish bo'lagi energiyasi
    c2 = np.concatenate([[0.0], np.cumsum(o.astype("float64") ** 2)])
    e_o = c2[len(s):len(s) + len(cc)] - c2[:len(cc)]
    den = np.sqrt(np.maximum(e_o, 1e-12) * float((s.astype("float64") ** 2).sum()))
    return float(np.max(np.abs(cc) / den)) if len(cc) else None


# ---------------------------------------------------------------- v6.22: HAQIQIY AUDIO tahlili — asl nutq qoldig'i (leakage)
def _bandpass(x, sr: int = 16000, lo: float = 150.0, hi: float = 3800.0):
    import numpy as np
    if len(x) < 8:
        return np.zeros(len(x), dtype='float64')
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1.0 / sr)
    X[(f < lo) | (f > hi)] = 0.0
    return np.fft.irfft(X, len(x)).astype("float64")


def window_leak(x_src, x_out, a: float, b: float, sr: int = 16000, max_lag: float = 0.04, min_rms: float = 0.003, null_span: float = 1.0, null_excl: float = 0.10) -> dict | None:
    """[a,b] oynada chiqish audiosi ichida ASL audioning (150-3800 Hz) qancha qolganini o'lchaydi: chiqish ~ alpha*asl (+ dublyaj, boshqa signal).
    alpha=1 -> asl nutq o'zgarmagan; 0.03 (-30 dB) -> asl nutq deyarli yo'q. alpha = lag +-max_lag oralig'idagi eng katta o'zaro korrelyatsiya / <asl,asl>.
    ANIQLIK: ovozli (garmonik) signallar tasodifan ham korrelyatsiyalanadi, shuning uchun shovqin darajasi analitik emas, EMPIRIK: xuddi shu korrelyatsiya
    `null_excl`..`null_span` soniya narida (aslida mos kelmagan lag'larda) hisoblanadi — `se` = shu lag'lardagi standart og'ish (alpha birligida).
    Asl oynada energiya yo'q bo'lsa None."""
    import numpy as np
    i, j = int(a * sr), int(b * sr)
    L, NL = int(max_lag * sr), int(null_span * sr)
    if j - i < int(0.25 * sr) or j > len(x_src):
        return None
    o = _bandpass(x_src[i:j], sr)
    if float(np.sqrt(np.mean(o ** 2))) < min_rms:
        return None
    s0 = max(i - NL, 0)
    f = _bandpass(x_out[s0: j + NL], sr)
    if len(f) < len(o):
        return None
    n = len(f) + len(o)
    nf = 1 << (n - 1).bit_length()
    cc = np.fft.irfft(np.fft.rfft(f, nf) * np.conj(np.fft.rfft(o, nf)), nf)[: len(f) - len(o) + 1]
    k0 = i - s0                                                   # lag 0 indeksi
    lo, hi = max(k0 - L, 0), min(k0 + L + 1, len(cc))
    if hi <= lo:
        return None
    k = lo + int(np.argmax(np.abs(cc[lo:hi])))
    e_o = float((o ** 2).sum())
    alpha = float(cc[k] / e_o)
    ex = int(null_excl * sr)
    mask = np.ones(len(cc), dtype=bool)
    mask[max(k0 - ex, 0): k0 + ex + 1] = False
    nul = np.abs(cc[mask]) / e_o
    if nul.size >= 400:
        se = float(np.sqrt(np.mean(nul ** 2)))
        null_n = int(nul.size)
    else:                                                          # lag'lar yetmasa (video chetida): analitik, x4 kengaytirilgan
        res = f[k: k + len(o)] - alpha * o
        se, null_n = 4.0 * math.sqrt(float((res ** 2).mean()) / e_o), 0
    return {"alpha": abs(alpha), "se": se, "db": round(20 * math.log10(max(abs(alpha), 1e-6)), 1), "num": abs(float(cc[k])), "den": e_o, "n": len(o), "null_n": null_n}


def leak_report(x_src, x_out, windows: list, keep_spans: list | None = None, max_db: float = LEAK_MAX_DB, tail: float = LEAK_TAIL, sr: int = 16000,
                sub: float = 0.5, speech_rel_db: float = 8.0) -> dict:
    """Barcha dublyaj oynalari bo'yicha asl nutq qoldig'i. Har oyna `sub` soniyalik bo'laklarga bo'linadi (oyna boshi/oxiridagi qisqa qoldiq ham ushlanadi);
    asl nutq darajasi oyna medianidan `speech_rel_db` dan past bo'lgan bo'lak (musiqa/jimlik) hisobga olinmaydi.
    `keep_spans` — ATAYLAB dublyajsiz (asl ovozi qoldiriladigan) dialog oraliqlari: dum tekshiruvi ularga kirmaydi.
    original_tilda_qolgan = oyna ICHIDA asl nutq qolgan oynalar soni (qat'iy). `tail_*` — oyna oxiridan keyingi `tail` soniya (musiqa va nutqni ajratib bo'lmaydi:
    faqat axborot/ogohlantirish). status: PASS (o'lchangan, qolgan oyna 0) | FAIL | NOT_MEASURABLE (hech bir bo'lak o'lchanmadi / aniqlik yetmadi)."""
    import numpy as np
    thr = 10 ** (max_db / 20.0)
    if x_src is None or len(x_src) < sr // 4:
        return {"measured": 0, "unresolved": 0, "original_tilda_qolgan": 0, "max_db": max_db, "pooled_leak_db": None, "worst": [], "leaky": [], "tail_leaky": 0, "tail_worst": [], "status": "NOT_MEASURABLE"}
    ws = sorted((float(a), float(b)) for a, b in windows)
    ks = sorted((float(a), float(b)) for a, b in (keep_spans or []))

    def _chunks(a, b):
        n = max(int((b - a) / sub), 1)
        edges = [a + (b - a) * k / n for k in range(n + 1)]
        return list(zip(edges[:-1], edges[1:]))

    leaky, tail_leaky, per, per_leaky = [], [], [], []
    measured = unresolved = 0
    num = den = 0.0
    for a, b in ws:
        end = b + tail
        for ka, kb in ks:
            if ka >= b - 0.05 and ka < end:
                end = min(end, ka)
        ref = []
        for ca, cb in _chunks(a, b):
            seg = _bandpass(x_src[int(ca * sr): int(cb * sr)], sr)
            ref.append(float(np.sqrt(np.mean(seg ** 2))) if seg.size else 0.0)
        if not any(ref):
            continue                                              # asl audio yo'q/jim (masalan, audiosiz video): o'lchanmaydi
        med = float(np.median(ref)) if ref else 0.0
        bad_here = None
        for (ca, cb), rm in zip(_chunks(a, b), ref):
            if rm < max(med * 10 ** (-speech_rel_db / 20.0), 0.003):
                continue
            r = window_leak(x_src, x_out, ca, cb, sr)
            if r is None:
                continue
            if SIGMA * r["se"] >= thr:
                unresolved += 1
                continue
            measured += 1
            num += r["num"]
            den += r["den"]
            row = {"a": round(ca, 2), "b": round(cb, 2), "leak_db": r["db"], "se_db": round(20 * math.log10(max(SIGMA * r["se"], 1e-6)), 1)}
            per.append(row)
            if r["alpha"] - SIGMA * r["se"] > thr:
                per_leaky.append(row)
                if bad_here is None or row["leak_db"] > bad_here["leak_db"]:
                    bad_here = row
        if bad_here:
            leaky.append(bad_here)
        if end - b >= 0.25:
            rt = window_leak(x_src, x_out, b, end, sr)
            if rt is not None and SIGMA * rt["se"] < thr and rt["alpha"] - SIGMA * rt["se"] > thr:
                tail_leaky.append({"a": round(b, 2), "b": round(end, 2), "leak_db": rt["db"]})
    out = {"measured": measured, "unresolved": unresolved, "original_tilda_qolgan": len(leaky), "max_db": max_db,
           "pooled_leak_db": round(20 * math.log10(max(num / den, 1e-6)), 1) if den else None,
           "worst": sorted(per, key=lambda r: -r["leak_db"])[:5], "leaky": sorted(leaky, key=lambda r: -r["leak_db"])[:10],
           "tail_leaky": len(tail_leaky), "tail_worst": sorted(tail_leaky, key=lambda r: -r["leak_db"])[:3],
           "leaky_spans": [(r["a"], r["b"]) for r in per_leaky]}
    out["status"] = "FAIL" if leaky else ("PASS" if measured else "NOT_MEASURABLE")
    return out


def dialogue_integrity(ledger, placed_idx: set | None = None) -> dict:
    """Dialoglar yo'qolmaganmi / takrorlanmaganmi. lost: 'dubbed' deb belgilangan, lekin miksga joylashmagan segment. duplicates: bir xil manba matni
    va vaqti ustma-ust tushgan ikki dubbed segment (segmentatsiya takrori). unaccounted: hisobga olinmagan dialog."""
    import re
    d = [x for x in ledger.dialogs()]
    dub = [x for x in d if x.final == "dubbed"]
    lost = [x.idx for x in dub if placed_idx is not None and x.idx not in placed_idx]
    dup = []
    norm = lambda t: re.sub(r"\W+", " ", (t or "").lower()).strip()      # noqa: E731
    for k, a in enumerate(dub):
        na = norm(a.text)
        if len(na) < 12:
            continue
        for b in dub[k + 1:]:
            if b.start >= a.end:
                break
            ov = min(a.end, b.end) - max(a.start, b.start)
            if ov > 0.5 * min(a.end - a.start, b.end - b.start) and norm(b.text) == na:
                dup.append((a.idx, b.idx))
    return {"dialogs": len(d), "dubbed": len(dub), "lost": lost, "duplicates": dup, "unaccounted": sum(1 for x in d if x.final == "unaccounted")}



def _leak_thr() -> float:
    try:
        import db
        return float(db.get_setting("orig_leak_max_db") or LEAK_MAX_DB)
    except Exception:  # noqa: BLE001
        return LEAK_MAX_DB


def validate(src: str | None, out: str, *, tol: float = TOL, windows: list | None = None, summary: dict | None = None,
             check_audio_replaced: bool = True, mode: str = "dub", voice_report: dict | None = None, ledger=None,
             placed_idx: set | None = None, timing: dict | None = None, leak_max_db: float | None = None) -> Result:
    """Chiqish videoni yuborishdan oldin tekshiradi. src — asl video (taqqoslash uchun). summary — Ledger.summary()."""
    res = Result()
    try:
        if not out or not os.path.isfile(out):
            res.fail("final fayl mavjud emas")
            return res
        size = os.path.getsize(out)
        res.metrics["size"] = size
        if size < MIN_SIZE:
            res.fail(f"final fayl juda kichik ({size} bayt)")
            return res
        if src and os.path.exists(src) and os.path.realpath(src) == os.path.realpath(out):
            res.fail("final fayl yo'li asl video yo'li bilan bir xil (asl video dublyaj sifatida yuborilishi mumkin emas)")
            return res
        info = stream_info(out)
        if not info.get("v"):
            res.fail("video oqimi yo'q")
        if not info.get("a"):
            res.fail("audio oqimi yo'q")
        if not res.ok:
            return res
        v, a = info["v"], info["a"]
        res.metrics.update(v_dur=round(v["dur"], 3), a_dur=round(a["dur"], 3), v_end=round(v["end"], 3), a_end=round(a["end"], 3))
        end_diff = abs(a["end"] - v["end"])
        res.metrics["av_end_diff"] = round(end_diff, 3)
        if end_diff > tol:
            res.fail(f"A/V tugash farqi {end_diff:.3f} s > {tol:.2f} s")
        if src and os.path.exists(src):
            si = stream_info(src)
            if si.get("v"):
                res.metrics["src_v_dur"] = round(si["v"]["dur"], 3)
                dv = abs(v["dur"] - si["v"]["dur"])
                da = abs((a["end"] - v["first_pkt"]) - si["v"]["dur"])         # audio oxiri (video boshiga nisbatan) asl video davomiyligiga teng bo'lishi kerak
                res.metrics["video_dur_diff"], res.metrics["audio_vs_src_video_diff"] = round(dv, 3), round(da, 3)
                if dv > tol:
                    res.fail(f"video davomiyligi asl videodan {dv:.3f} s farq qiladi (kesilgan/cho'zilgan) > {tol:.2f} s")
                if da > tol:
                    res.fail(f"audio davomiyligi asl video davomiyligidan {da:.3f} s farq qiladi > {tol:.2f} s")
            if mode != "raw" and size == os.path.getsize(src) and _sha256(src) == _sha256(out):
                res.fail("final fayl asl videoning aynan o'zi (SHA-256 bir xil)")
        if summary is not None:
            if summary.get("unaccounted"):
                res.fail(f"{summary['unaccounted']} dialog segmenti hisobga olinmagan")
            dubbed = (summary.get("final_status") or {}).get("dubbed", 0)
            if summary.get("dialog_segments") and not dubbed:
                res.fail("birorta dialog dublyaj qilinmagan — chiqish asl audio bilan deyarli bir xil")
            res.metrics["dubbed_dialogs"] = dubbed
            if windows is not None and dubbed and len(windows) != dubbed:
                res.fail(f"dublyaj oynalari ({len(windows)}) dublyaj qilingan dialoglar ({dubbed}) soniga teng emas")
        if windows and not res.problems:
            import mixer
            x_out = _mono16k(out)
            # v6.19: juda qisqa/nol uzunlikdagi oyna (STT 'Oh' kabi bir so'z, b-a<0.5 s) energiya o'lchovi uchun kamida MIN_CHECK_WIN gacha kengaytiriladi
            # (ilgari <16 ms oyna avtomatik -120 dB bo'lib, mavjud dublyaj klipi bor bo'lsa ham "dublyaj ovozi yo'q" deb rad etilardi).
            empty = [(round(a_, 2), round(b_, 2)) for a_, b_ in windows if mixer.band_rms_db(x_out, a_, max(b_, a_ + MIN_CHECK_WIN)) < -50.0]
            res.metrics["checked_windows"] = len(windows)
            if empty:
                res.metrics["empty_windows"] = empty[:20]
                if 100.0 * len(empty) / max(len(windows), 1) <= EMPTY_TOL_PCT and len(windows) >= 8:
                    res.metrics["warnings"] = [f"{len(empty)} oynada dublyaj ovozi past/yo'q (ruxsat etilgan ulush ichida)"]   # video yuboriladi, hisobotda ko'rsatiladi
                else:
                    res.soft.append(f"{len(empty)} oynada dublyaj ovozi yo'q")
            if check_audio_replaced and src and os.path.exists(src):
                x_src = _mono16k(src)
                if mode != "raw":                      # v6.22: asl nutq qoldig'i (haqiqiy audio o'lchovi)
                    keep = [(x.start, x.end) for x in ledger.dialogs() if x.final != "dubbed"] if ledger is not None else []
                    lr = leak_report(x_src, x_out, windows, keep, leak_max_db if leak_max_db is not None else _leak_thr())
                    res.metrics["orig_leak"] = lr
                    res.metrics["original_tilda_qolgan"] = lr["original_tilda_qolgan"] if lr["status"] != "NOT_MEASURABLE" else None
                    if lr["status"] == "FAIL":
                        res.soft.append(f"original ovoz {lr['original_tilda_qolgan']} dublyaj oynasida qolgan (eng yomoni {lr['leaky'][0]['leak_db']} dB, chegara {lr['max_db']} dB)")
                rhos = [r for r in (window_correlation(x_src, x_out, a_, b_) for a_, b_ in windows) if r is not None]
                if rhos:
                    rhos.sort()
                    med = rhos[len(rhos) // 2]
                    res.metrics["orig_vs_out_corr_median"] = round(med, 3)
                    if med >= SAME_AUDIO_RHO:
                        res.fail(f"dublyaj oynalarida audio asl audio bilan deyarli bir xil (korrelyatsiya {med:.2f}) — dublyaj qo'shilmagan")
        if voice_report and not voice_report.get("ok", True):
            res.soft.append("ovoz tayinlash xatolari: " + "; ".join(voice_report.get("errors", [])[:3]))
        if voice_report:
            res.metrics["voice_assignment"] = {"ok": voice_report.get("ok"), "warnings": len(voice_report.get("warnings", []))}
        if ledger is not None:
            di = dialogue_integrity(ledger, placed_idx)
            res.metrics["dialogue_integrity"] = di
            if di["lost"]:
                res.soft.append(f"{len(di['lost'])} dublyaj qilingan dialog miksga joylashmagan (yo'qolgan): {di['lost'][:5]}")
            if di["duplicates"]:
                res.soft.append(f"{len(di['duplicates'])} dialog takrorlangan: {di['duplicates'][:3]}")
        if timing:
            res.metrics["tts_timing"] = timing
            if timing.get("overrun_over_1s"):
                res.metrics.setdefault("warnings", []).append(f"{timing['overrun_over_1s']} TTS klip asl oynadan >1 s oshib ketgan (max {timing.get('max_overrun')} s)")
    except Exception as e:  # noqa: BLE001
        res.fail("tekshirib bo'lmadi: " + type(e).__name__ + ": " + str(e)[:100])
    return res


# ---------------------------------------------------------------- job natijasi (outcome)
def write_outcome(wd, status: str, out_path: str, summary: dict | None, problems: list | None = None, metrics: dict | None = None) -> dict:
    """status: done | partial | failed. Faylning hajmi va SHA-256 ham yoziladi (yuborishdan oldin shu bilan solishtiriladi)."""
    d = {"status": status, "out": str(out_path), "problems": list(problems or []), "metrics": metrics or {}}
    if summary:
        fs = summary.get("final_status") or {}
        d.update(dialogs=summary.get("dialog_segments", 0), dubbed=fs.get("dubbed", 0), undubbed=summary.get("undubbed_dialogs", 0))
    try:
        if out_path and os.path.isfile(out_path):
            d["size"] = os.path.getsize(out_path)
            d["sha256"] = _sha256(out_path)
    except OSError:
        pass
    Path(wd).mkdir(parents=True, exist_ok=True)
    (Path(wd) / OUTCOME_FILE).write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    return d


def read_outcome(wd) -> dict | None:
    try:
        return json.loads((Path(wd) / OUTCOME_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def gate_for_send(src: str | None, out: str, wd) -> tuple[str, str, dict]:
    """main.py yuborishdan oldin: (holat, sabab, outcome). holat: done | partial | failed.
    Faqat outcome.json 'done'/'partial' deydi, yo'li va hajmi/SHA-256 hozirgi fayl bilan mos, va fayl asl video emas bo'lsa yuboriladi."""
    oc = read_outcome(wd)
    if not oc:
        return "failed", "natija (outcome) yozilmagan — dublyaj bosqichlari yakunlanmagan", {}
    if oc.get("status") not in ("done", "partial"):
        return "failed", "dublyaj muvaffaqiyatsiz: " + "; ".join(oc.get("problems") or ["noma'lum"]), oc
    if os.path.realpath(oc.get("out", "")) != os.path.realpath(out):
        return "failed", "job natijasidagi fayl yo'li yuboriladigan fayl bilan mos emas", oc
    if not os.path.isfile(out) or os.path.getsize(out) != oc.get("size", -1):
        return "failed", "final fayl yo'q yoki hajmi natijadagidan farq qiladi", oc
    if oc.get("sha256") and _sha256(out) != oc["sha256"]:
        return "failed", "final fayl yozilgandan keyin o'zgargan (SHA-256 mos emas)", oc
    if src and os.path.exists(src) and os.path.getsize(src) == os.path.getsize(out) and _sha256(src) == _sha256(out):
        return "failed", "final fayl asl videoning o'zi", oc
    return oc["status"], "", oc
