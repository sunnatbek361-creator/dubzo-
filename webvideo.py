"""Mini App uchun video tayyorlash.

Muammo: moov atomi faylning OXIRIDA bo'lgan MP4 (kamera/telefon/ba'zi yuklashlar) brauzerda butun fayl yuklanmaguncha
davomiylikni bilmaydi -> "0:00 / 0:00" va sekin boshlanish. Yechim: har bir videoni `-movflags +faststart` bilan qayta
o'rash (sifat o'zgarmaydi, tezligi disk tezligida) va brauzer ochmaydigan kodeklarni (HEVC, AV1...) H.264/AAC ga o'tkazish.
"""
from __future__ import annotations

import json
import logging
import os
import struct
import subprocess
from pathlib import Path

log = logging.getLogger("webvideo")
WEB_VCODECS = {"h264"}
WEB_ACODECS = {"aac", "mp3", "opus"}


def moov_first(path: str) -> bool:
    """True: moov atomi mdat'dan oldin (tez boshlanadi). Faqat MP4/MOV atomlarini o'qiydi."""
    try:
        size = os.path.getsize(path)
        with open(path, "rb") as f:
            pos = 0
            while pos + 8 <= size:
                f.seek(pos)
                hdr = f.read(8)
                sz, typ = struct.unpack(">I4s", hdr)
                if typ == b"moov":
                    return True
                if typ == b"mdat":
                    return False
                if sz == 1:
                    sz = struct.unpack(">Q", f.read(8))[0]
                if sz < 8:
                    return False
                pos += sz
    except (OSError, struct.error):
        pass
    return False


def probe(path: str) -> dict:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,codec_name,pix_fmt",
         "-of", "json", path], check=True, capture_output=True, text=True, timeout=60).stdout
    d = json.loads(out)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    a = next((s for s in d.get("streams", []) if s.get("codec_type") == "audio"), {})
    return {"duration": float(d.get("format", {}).get("duration") or 0.0), "vcodec": v.get("codec_name", ""),
            "pix_fmt": v.get("pix_fmt", ""), "acodec": a.get("codec_name", "")}


def _frac(x: str) -> float:
    try:
        a, _, b = (x or "0/1").partition("/")
        return float(a) / float(b or 1) if float(b or 1) else 0.0
    except ValueError:
        return 0.0


def diagnose(path: str) -> dict:
    """Vaqt kodi diagnostikasi: davomiylik, video/audio start_time va davomiyligi, FPS, timebase, sample rate,
    A/V farqi (sekund) va o'zgaruvchan kadr tezligi (VFR) belgisi."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,start_time:stream=codec_type,start_time,duration,avg_frame_rate,r_frame_rate,time_base,sample_rate",
         "-of", "json", path], check=True, capture_output=True, text=True, timeout=60).stdout
    d = json.loads(out)
    st = d.get("streams", [])
    v = next((x for x in st if x.get("codec_type") == "video"), {})
    a = next((x for x in st if x.get("codec_type") == "audio"), {})
    fdur = float(d.get("format", {}).get("duration") or 0.0)

    def f(x, k):
        try:
            return float(x.get(k)) if x.get(k) not in (None, "N/A", "") else None
        except (TypeError, ValueError):
            return None
    vs, as_ = f(v, "start_time"), f(a, "start_time")
    vd, ad = f(v, "duration") or fdur, f(a, "duration") or fdur
    avg, real = _frac(v.get("avg_frame_rate")), _frac(v.get("r_frame_rate"))
    res = {"duration": fdur, "v_start": vs or 0.0, "a_start": as_ or 0.0, "v_dur": vd, "a_dur": ad,
           "fps": avg or real, "timebase": v.get("time_base", ""), "sample_rate": int(a.get("sample_rate") or 0),
           "has_audio": bool(a), "has_video": bool(v),
           "vfr": bool(avg and real and abs(avg - real) / max(real, 1e-6) > 0.02)}
    # A/V farqi: boshlanish siljishi va tugash farqidan kattasi
    res["start_diff"] = abs(res["a_start"] - res["v_start"]) if a and v else 0.0
    res["end_diff"] = abs((res["a_start"] + ad) - (res["v_start"] + vd)) if a and v else 0.0
    res["av_diff"] = max(res["start_diff"], res["end_diff"])
    return res


def sync_problems(d: dict, tol: float = 0.25) -> list[str]:
    """Diagnostikadan topilgan muammolar ro'yxati (bo'sh = hammasi joyida)."""
    out = []
    if not d.get("has_video"):
        out.append("video oqimi yo'q")
    if d.get("duration", 0) <= 0:
        out.append("davomiylik 0 (00:00 xatosi sababi)")
    if d.get("v_start", 0) < -0.001 or d.get("a_start", 0) < -0.001:
        out.append("manfiy start_time")
    if d.get("start_diff", 0) > tol:
        out.append(f"audio/video boshlanishi {d['start_diff']:.2f}s siljigan")
    if d.get("end_diff", 0) > max(tol, 0.01 * d.get("duration", 0)):
        out.append(f"audio/video davomiyligi {d['end_diff']:.2f}s farq qiladi")
    return out


def log_diagnosis(path: str, tag: str, original: float | None = None) -> dict:
    """Har bir qayta ishlangan video uchun majburiy log (original/final davomiylik, start_time, FPS, timebase, sample rate, A/V farqi)."""
    try:
        d = diagnose(path)
    except Exception as e:  # noqa: BLE001
        logging.warning("[sync] %s: ffprobe xatosi: %s", tag, e)
        return {}
    probs = sync_problems(d)
    logging.info("[sync] %s original=%s final=%.2fs v_start=%.3f a_start=%.3f fps=%.3f tb=%s sr=%s av_diff=%.3fs vfr=%s %s",
                 tag, f"{original:.2f}s" if original else "?", d["duration"], d["v_start"], d["a_start"], d["fps"],
                 d["timebase"], d["sample_rate"], d["av_diff"], d["vfr"], ("MUAMMO: " + "; ".join(probs)) if probs else "ok")
    return d



def needs_transcode(info: dict) -> bool:
    if info["vcodec"] not in WEB_VCODECS or (info["pix_fmt"] and info["pix_fmt"] not in ("yuv420p", "yuvj420p")):
        return True
    return bool(info["acodec"]) and info["acodec"] not in WEB_ACODECS


def _run(cmd: list[str]):
    subprocess.run(cmd, check=True, capture_output=True, timeout=1800)


def ensure_web_ready(path: str) -> dict:
    """Faylni joyida (atomik almashtirib) brauzer uchun tayyorlaydi + vaqt kodlarini tekshiradi/tuzatadi.
    Qaytaradi: {'duration': soniya, 'action': 'ok' | 'remux' | 'transcode' | 'syncfix'}"""
    info = probe(path)
    transcode = needs_transcode(info)
    try:
        problems = sync_problems(diagnose(path))
    except Exception:  # noqa: BLE001
        problems = []
    problems = [p for p in problems if "davomiylik 0" not in p]       # 0 davomiylik probe() da alohida tekshiriladi
    if not transcode and not problems and moov_first(path):
        return {"duration": info["duration"], "action": "ok"}
    tmp = str(Path(path).with_name(Path(path).stem + ".webtmp.mp4"))
    action = "transcode" if transcode else "remux"
    try:
        if problems:
            # audio/video siljishi: ikkala oqim nolga tekislanadi, audio video bilan bir xil uzunlikka keltiriladi
            action = "syncfix"
            vdur = diagnose(path)["v_dur"]            # v6.17: `-shortest` videoni (yoki audioni) kesib yuborardi — endi chiqish = video davomiyligi, audio apad bilan to'ldiriladi
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", "setpts=PTS-STARTPTS",
                   "-af", "asetpts=PTS-STARTPTS,aresample=async=1:first_pts=0,apad", "-c:v", "libx264", "-preset", "veryfast",
                   "-crf", "22", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-t", f"{vdur:.3f}",
                   "-movflags", "+faststart", tmp]
            logging.warning("[sync] %s: %s — tuzatilmoqda", Path(path).name, "; ".join(problems))
        elif transcode:
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
                   "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", tmp]
        else:
            cmd = ["ffmpeg", "-y", "-v", "error", "-i", path, "-c", "copy", "-avoid_negative_ts", "make_zero",
                   "-movflags", "+faststart", tmp]
        _run(cmd)
        new = probe(tmp)
        tol = max(1.0, info["duration"] * 0.02)
        if new["duration"] <= 0 or (abs(new["duration"] - info["duration"]) > tol and action != "syncfix"):
            raise RuntimeError("qayta o'rashdan keyin davomiylik mos kelmadi")
        os.replace(tmp, path)
        log_diagnosis(path, Path(path).name, original=info["duration"])
        return {"duration": new["duration"], "action": action}
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _bitrate_height(path: str) -> tuple[float, int, float]:
    """(umumiy bitrate kbit/s, video balandligi, davomiylik)"""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_type,height",
         "-of", "json", path], check=True, capture_output=True, text=True, timeout=60).stdout
    d = json.loads(out)
    v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
    dur = float(d.get("format", {}).get("duration") or 0.0)
    size = float(d.get("format", {}).get("size") or os.path.getsize(path))
    return (size * 8 / 1000 / dur if dur > 0 else 0.0), int(v.get("height") or 0), dur


def compress_for_storage(path: str, max_height: int = 720, crf: int = 27, min_gain: float = 0.15,
                         target_kbps: int = 1400) -> dict:
    """Saqlanadigan videoni kichraytiradi (Railway Volume ~500 MB). Faqat bitrate baland yoki balandligi
    max_height dan katta bo'lsa qayta kodlaydi; natija kamida min_gain (15%) kichik bo'lsagina almashtiradi.
    Qaytaradi: {'action': 'skip'|'compressed'|'kept', 'before': bayt, 'after': bayt}"""
    before = os.path.getsize(path)
    kbps, h, dur = _bitrate_height(path)
    if dur <= 0 or (kbps <= target_kbps and (h <= max_height or h == 0)):
        return {"action": "skip", "before": before, "after": before}
    tmp = str(Path(path).with_name(Path(path).stem + ".cmptmp.mp4"))
    try:
        vf = f"scale=-2:'min({max_height},ih)'"
        _run(["ffmpeg", "-y", "-v", "error", "-i", path, "-vf", vf, "-c:v", "libx264", "-preset", "veryfast",
              "-crf", str(crf), "-maxrate", f"{target_kbps}k", "-bufsize", f"{target_kbps * 2}k",
              "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", "-movflags", "+faststart", tmp])
        new = probe(tmp)
        after = os.path.getsize(tmp)
        if new["duration"] <= 0 or abs(new["duration"] - dur) > max(1.0, dur * 0.02):
            raise RuntimeError("siqishdan keyin davomiylik mos kelmadi")
        if after > before * (1 - min_gain):
            return {"action": "kept", "before": before, "after": before}
        os.replace(tmp, path)
        return {"action": "compressed", "before": before, "after": after}
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def disk_report(path: str) -> dict:
    """Papka joylashgan diskning umumiy/band/bo'sh hajmi (bayt) + papkadagi fayllar hajmi."""
    import shutil
    Path(path).mkdir(parents=True, exist_ok=True)
    u = shutil.disk_usage(path)
    lib = 0
    for root, _d, files in os.walk(path):
        for f in files:
            try:
                lib += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return {"total": u.total, "used": u.used, "free": u.free, "library": lib}


def fix_library(db_module, limit: int | None = None) -> dict:
    """Mavjud qismlar va dublyajlarni tuzatadi + davomiylikni bazaga yozadi. Ketma-ket (CPU'ni band qilmaydi)."""
    stats = {"checked": 0, "remux": 0, "transcode": 0, "ok": 0, "missing": 0, "failed": 0}
    rows = [("ep", r["id"], r["path"]) for r in db_module.all_episodes()]
    rows += [("dub", r["id"], r["path"]) for r in db_module.all_dubs()]
    for kind, rid, path in rows[:limit]:
        if not path or not os.path.exists(path):
            stats["missing"] += 1
            continue
        stats["checked"] += 1
        try:
            r = ensure_web_ready(path)
            stats[r["action"]] += 1
            (db_module.set_episode_duration if kind == "ep" else db_module.set_dub_duration)(rid, r["duration"])
        except Exception:
            stats["failed"] += 1
            log.exception("video tuzatilmadi: %s", path)
    return stats
