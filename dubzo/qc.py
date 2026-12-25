"""Tayyor dublyaj qismining avtomatik sifat nazorati (v7.0). Haqiqiy ffprobe/ffmpeg bilan tekshiradi.

Nashr qilishdan oldin: video ochiladimi (to'liq dekodlash), audio bormi va jim emasmi, davomiylik manbaga mosmi, A/V farqi,
kodek (H.264/AAC), nisbat (crop yo'q), qora video emas, faststart. Sifatsiz natija katalogga qo'yilmaydi.
Tarjima tekshiruvi (`check_translation`) alohida funksiya. Ovoz-personajga moslik va talaffuz sifati bu yerda TEKSHIRILMAYDI.
"""
from __future__ import annotations

import json
import re
import struct
import subprocess
from dataclasses import dataclass, field


class QualityFailure(Exception):
    """Sifat nazoratidan o'tmadi (nashr qilinmaydi)."""


@dataclass
class QCReport:
    ok: bool = True
    failures: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    def fail(self, msg: str):
        self.ok = False
        self.failures.append(msg)

    def text(self) -> str:
        return ("OK" if self.ok else "QC: " + "; ".join(self.failures)) + (" | ogohlantirish: " + "; ".join(self.warnings) if self.warnings else "")


def _run(cmd: list[str], timeout: int = 300) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def probe(path: str) -> dict:
    r = _run(["ffprobe", "-v", "error", "-show_entries",
              "format=duration,size:stream=codec_type,codec_name,width,height,pix_fmt,start_time,duration,sample_rate,channels",
              "-of", "json", path], 60)
    if r.returncode != 0:
        raise QualityFailure("ffprobe videoni ocha olmadi: " + r.stderr.strip()[:120])
    d = json.loads(r.stdout or "{}")
    st = d.get("streams", [])
    v = next((s for s in st if s.get("codec_type") == "video"), None)
    a = next((s for s in st if s.get("codec_type") == "audio"), None)
    return {"duration": float(d.get("format", {}).get("duration") or 0.0), "size": int(d.get("format", {}).get("size") or 0), "v": v, "a": a}


def faststart(path: str) -> bool:
    """moov atomi mdat'dan oldin turadimi (brauzerda tez boshlanishi uchun)."""
    try:
        with open(path, "rb") as f:
            pos = 0
            for _ in range(32):
                f.seek(pos)
                h = f.read(8)
                if len(h) < 8:
                    return False
                size, typ = struct.unpack(">I4s", h)
                if typ == b"moov":
                    return True
                if typ == b"mdat":
                    return False
                if size == 1:
                    size = struct.unpack(">Q", f.read(8))[0]
                if size < 8:
                    return False
                pos += size
    except OSError:
        return False
    return False


def _audio_levels(path: str) -> tuple[float | None, float | None, float]:
    """(mean_volume dB, max_volume dB, jim ulushi 0..1)."""
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vn", "-af", "volumedetect,silencedetect=n=-50dB:d=0.5", "-f", "null", "-"], 300)
    log = r.stderr
    mean = re.search(r"mean_volume:\s*(-?[\d.]+) dB", log)
    mx = re.search(r"max_volume:\s*(-?[\d.]+) dB", log)
    sil = sum(float(x) for x in re.findall(r"silence_duration:\s*([\d.]+)", log))
    dur = re.search(r"time=(\d+):(\d+):([\d.]+)", log.rsplit("size=", 1)[-1]) if "size=" in log else None
    total = float(dur.group(1)) * 3600 + float(dur.group(2)) * 60 + float(dur.group(3)) if dur else 0.0
    return (float(mean.group(1)) if mean else None, float(mx.group(1)) if mx else None, (sil / total) if total > 0 else 0.0)


def _black_ratio(path: str, duration: float) -> float:
    r = _run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-an", "-vf", "scale=64:-2,blackdetect=d=0.4:pic_th=0.97", "-f", "null", "-"], 300)
    black = sum(float(x) for x in re.findall(r"black_duration:([\d.]+)", r.stderr))
    return black / duration if duration > 0 else 0.0


def check(src: str | None, out: str, *, dur_tol_s: float = 1.5, min_audio_db: float = -55.0, max_silence: float = 0.9,
          max_black: float = 0.6, require_faststart: bool = True, check_decode: bool = True) -> QCReport:
    """src — asl video (davomiylik/nisbat/qora tekshiruvi uchun taqqoslash); None bo'lsa taqqoslashsiz."""
    rep = QCReport()
    try:
        o = probe(out)
    except QualityFailure as e:
        rep.fail(str(e))
        return rep
    except Exception as e:  # noqa: BLE001
        rep.fail(f"tekshirib bo'lmadi: {type(e).__name__}")
        return rep
    rep.metrics.update(duration=round(o["duration"], 2), size=o["size"])
    if o["size"] <= 0 or o["duration"] < 1.0:
        rep.fail(f"davomiylik/hajm noto'g'ri ({o['duration']:.2f}s, {o['size']} bayt) — 00:00 holati")
        return rep
    if not o["v"]:
        rep.fail("video oqimi yo'q")
        return rep
    if not o["a"]:
        rep.fail("audio oqimi yo'q (ovoz yo'q)")
    if o["v"].get("codec_name") != "h264":
        rep.fail(f"video kodeki {o['v'].get('codec_name')} (H.264 kerak)")
    if o["a"] and o["a"].get("codec_name") != "aac":
        rep.fail(f"audio kodeki {o['a'].get('codec_name')} (AAC kerak)")
    if o["v"].get("pix_fmt") not in ("yuv420p", "yuvj420p"):
        rep.warnings.append(f"pix_fmt {o['v'].get('pix_fmt')} (brauzerlarda ishlamasligi mumkin)")
    rep.metrics.update(width=o["v"].get("width"), height=o["v"].get("height"))
    if require_faststart and not faststart(out):
        rep.fail("MP4 faststart emas (moov oxirida) — Mini App'da sekin boshlanadi")
    if o["a"]:
        try:
            ad, vd = float(o["a"].get("duration") or 0), float(o["v"].get("duration") or 0)
            if ad and vd and abs(ad - vd) > 0.6:
                rep.fail(f"audio ({ad:.2f}s) va video ({vd:.2f}s) davomiyligi farq qiladi — sinxronlik buzilgan")
        except (TypeError, ValueError):
            pass
    sp = None
    if src:
        try:
            sp = probe(src)
        except Exception:  # noqa: BLE001
            sp = None
    if sp:
        tol = max(dur_tol_s, 0.03 * sp["duration"])
        if abs(o["duration"] - sp["duration"]) > tol:
            rep.fail(f"davomiylik manbaga mos emas: {o['duration']:.1f}s ≠ {sp['duration']:.1f}s (ruxsat ±{tol:.1f}s)")
        sv = sp["v"] or {}
        if sv.get("width") and o["v"].get("width"):
            a1, a2 = sv["width"] / sv["height"], o["v"]["width"] / o["v"]["height"]
            if abs(a1 - a2) / a1 > 0.01:
                rep.fail(f"tasvir nisbati o'zgargan ({a1:.3f} → {a2:.3f}): crop/cho'zilish")
            elif (sv["width"], sv["height"]) != (o["v"]["width"], o["v"]["height"]):
                rep.warnings.append(f"o'lcham o'zgargan: {sv['width']}x{sv['height']} → {o['v']['width']}x{o['v']['height']}")
    if check_decode:
        r = _run(["ffmpeg", "-v", "error", "-i", out, "-f", "null", "-"], 600)
        if r.returncode != 0 or r.stderr.strip():
            rep.fail("to'liq dekodlashda xato: " + (r.stderr.strip().splitlines() or ["noma'lum"])[0][:100])
    if o["a"]:
        mean, mx, sil = _audio_levels(out)
        rep.metrics.update(mean_db=mean, max_db=mx, silence_ratio=round(sil, 3))
        if mean is None or mean < min_audio_db:
            rep.fail(f"audio deyarli jim (o'rtacha {mean} dB)")
        elif sil > max_silence:
            rep.fail(f"audioning {sil:.0%} qismi jim")
        if mx is not None and mx > -0.1:
            rep.warnings.append("audio kliplanishi mumkin (max ≈ 0 dB)")
    black = _black_ratio(out, o["duration"])
    rep.metrics["black_ratio"] = round(black, 3)
    if black > max_black:
        src_black = _black_ratio(src, sp["duration"]) if sp else 0.0
        if src_black <= max_black:                       # manba qora bo'lmasa — dublyaj buzgan
            rep.fail(f"video {black:.0%} qora (manba {src_black:.0%})")
    return rep


def check_translation(src_texts: list[str], out_texts: list[str], *, max_empty: float = 0.15, max_dup: float = 0.25) -> QCReport:
    """Tarjima bo'sh yoki takroriy emasligini tekshiradi (mazmun sifatini EMAS)."""
    rep = QCReport()
    n = len(src_texts)
    if n == 0:
        return rep
    if len(out_texts) != n:
        rep.fail(f"tarjima qatorlari soni mos emas ({len(out_texts)} ≠ {n})")
        return rep
    pairs = [(s.strip(), o.strip()) for s, o in zip(src_texts, out_texts) if any(c.isalnum() for c in s)]
    if not pairs:
        return rep
    empty = sum(1 for _, o in pairs if not any(c.isalnum() for c in o))
    same = sum(1 for s, o in pairs if len(s) > 12 and s.lower() == o.lower())           # tarjima qilinmagan (nusxa)
    from collections import Counter
    cnt = Counter(o.lower() for _, o in pairs if len(o) > 12)
    dup_lines = sum(c for c in cnt.values() if c >= 3)
    rep.metrics.update(empty=empty, untranslated=same, repeated=dup_lines, lines=len(pairs))
    if empty / len(pairs) > max_empty:
        rep.fail(f"tarjimaning {empty}/{len(pairs)} qatori bo'sh")
    if same / len(pairs) > 0.5:
        rep.fail("tarjima asosan qilinmagan (matn manbaga teng)")
    if dup_lines / len(pairs) > max_dup:
        rep.fail(f"tarjimada bir xil uzun qatorlar takrorlanyapti ({dup_lines}/{len(pairs)})")
    return rep
