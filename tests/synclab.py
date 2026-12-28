"""v6.17 — klik testi (SINTETIK video, HAQIQIY ffmpeg): videodagi chaqnash (flash) PTS'i bilan chiqishdagi audio klik PTS'ini solishtiradi.
Siljish (v_start/a_start), FPS va VFR berilishi mumkin. Aniqlash: konteyner PTS'ida (-copyts); audio boshlanishi silencedetect (bandpass) bilan.
Xato = (chiqish audio hodisasi - asl hodisa) - (chiqish video chaqnashi - asl chaqnash): ya'ni video surilishiga nisbatan. Aniqlash aniqligi ~0.005-0.03 s."""
import json, os, re, subprocess, sys, tempfile
from pathlib import Path
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.dubharness import *  # noqa: E402,F401,F403  (muhit/stub o'rnatadi)
import cloud_dub, mixer  # noqa: E402


def sh(cmd):
    return subprocess.run(cmd, check=True, capture_output=True, text=True)


def make_video(path, dur=10.0, v_start=0.0, a_start=0.0, fps=30, vfr=False, flash_t=3.0, beep_t=3.0, with_audio=True):
    """Qora video + flash_t da oq chaqnash (0.2 s), audio: beep_t da 1000 Hz (0.2 s). v_start/a_start: -itsoffset bilan boshlanish siljishi."""
    d = Path(path).parent
    vf = "drawbox=x=0:y=0:w=160:h=120:color=white:t=fill:enable='between(t,%.3f,%.3f)'" % (flash_t, flash_t + 0.2)
    if vfr:                                     # o'zgaruvchan kadr tezligi: ba'zi kadrlar tashlanadi (PTS oraliqlari teng emas)
        vf += ",select='not(between(mod(n,7),3,4))'"
    sh(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=black:s=160x120:r={fps}:d={dur}", "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-preset", "veryfast"] + (["-fps_mode", "vfr"] if vfr else []) + [str(d / "v.mp4")])
    cmd = ["ffmpeg", "-y"] + (["-itsoffset", str(v_start)] if v_start else []) + ["-i", str(d / "v.mp4")]
    if with_audio:
        sh(["ffmpeg", "-y", "-f", "lavfi", "-i", f"sine=f=1000:r=44100:d={dur}", "-af", f"volume='if(between(t,{beep_t},{beep_t + 0.2}),1,0)':eval=frame",
            "-ac", "2", "-c:a", "aac", "-b:a", "64k", str(d / "a.m4a")])
        cmd += (["-itsoffset", str(a_start)] if a_start else []) + ["-i", str(d / "a.m4a"), "-map", "0:v", "-map", "1:a"]
    else:
        cmd += ["-map", "0:v"]
    sh(cmd + ["-c", "copy", path])


def flash_pts(path):
    """Birinchi yorqin kadrning konteyner PTS'i (-copyts, passthrough: kadr takrorlanmaydi)."""
    log = subprocess.run(["ffmpeg", "-v", "info", "-copyts", "-i", path, "-vf", "scale=4:4,format=gray,showinfo", "-fps_mode", "passthrough", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    pts = [float(m.group(1)) for m in re.finditer(r"pts_time:([0-9.\-]+)", log)]
    raw = subprocess.run(["ffmpeg", "-v", "error", "-copyts", "-i", path, "-vf", "scale=4:4,format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"],
                         capture_output=True).stdout
    fr = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 16).mean(axis=1)
    for i in range(min(len(pts), len(fr))):
        if fr[i] > 128:
            return pts[i]
    return None


def audio_pts(path, freq):
    """Berilgan chastotadagi birinchi tovush boshlanishi, konteyner PTS'ida (silencedetect silence_end)."""
    w = max(freq * 0.1, 40)
    r = subprocess.run(["ffmpeg", "-v", "info", "-copyts", "-i", path, "-vn", "-af", f"bandpass=f={freq}:width_type=h:w={w},silencedetect=n=-38dB:d=0.3",
                        "-f", "null", "-"], capture_output=True, text=True).stderr
    ends = [float(m.group(1)) for m in re.finditer(r"silence_end: ([0-9.\-]+)", r) if float(m.group(1)) > 1.0]
    return ends[0] if ends else None


def run_case(v_start, a_start, fps=30, vfr=False, mode="only", dur=10.0, click=3.0, track_delta=0.0, mux_fn=None):
    """Sintetik video -> dublyaj klik treki (STT shu beepni ko'rgan T-vaqtda) -> cloud_dub.mux -> o'lchov.
    track_delta: dublyaj treki uzunligi = video + track_delta (davomiylik mos kelmasligi)."""
    wd = Path(tempfile.mkdtemp(prefix="sl_"))
    src = str(wd / "src.mp4")
    make_video(src, dur, v_start, a_start, fps, vfr, click, click)
    m = cloud_dub.probe_media(src)
    tot = m["dur"]
    sb, sf = audio_pts(src, 1000), flash_pts(src)
    tc = sb - m["v_start"]                                     # T=0 — birinchi kadr; STT shu beepni shu T da ko'rardi
    sr = 16000
    x = np.zeros(max(int(sr * (tot + track_delta)), sr), dtype=np.float32)
    i = int(round(tc * sr))
    t = np.arange(int(0.2 * sr)) / sr
    x[i:i + len(t)] = 0.5 * np.sin(2 * np.pi * 400 * t)
    trk = str(wd / "dub.wav")
    mixer.write_wav(trk, x, sr)
    out = str(wd / "out.mp4")
    kw = dict(orig_audio=m["has_a"], v_start=m["v_start"], a_start=m["a_start"], has_stereo_side=m["channels"] >= 2, wd=wd, gate_windows=None, total_s=tot)
    (mux_fn or cloud_dub.mux)(src, trk, out, mode, **kw)
    fo = flash_pts(out)
    vshift = fo - sf
    res = {"probe": m, "out": out, "src": src, "video_shift": round(vshift, 3)}
    res["sync_dub"] = round((audio_pts(out, 400) - sb) - vshift, 3)
    res["sync_orig"] = round((audio_pts(out, 1000) - sb) - vshift, 3) if mode == "bg" else None
    return res
