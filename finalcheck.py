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


def validate(src: str | None, out: str, *, tol: float = TOL, windows: list | None = None, summary: dict | None = None,
             check_audio_replaced: bool = True, mode: str = "dub") -> Result:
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
                rhos = [r for r in (window_correlation(x_src, x_out, a_, b_) for a_, b_ in windows) if r is not None]
                if rhos:
                    rhos.sort()
                    med = rhos[len(rhos) // 2]
                    res.metrics["orig_vs_out_corr_median"] = round(med, 3)
                    if med >= SAME_AUDIO_RHO:
                        res.fail(f"dublyaj oynalarida audio asl audio bilan deyarli bir xil (korrelyatsiya {med:.2f}) — dublyaj qo'shilmagan")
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
