"""v6.12/v6.13 test harness — SINTETIK (real video/API EMAS). Haqiqiy ffmpeg + haqiqiy cloud_dub.dub oqimi; STT/tarjima/TTS provayderlari SOXTA.
Audio: har personaj o'z tonida 'gapiradi' + doimiy musiqa toni; dublyaj (soxta TTS) 300 Hz ton. Shu orqali miks (asl nutq bostirilishi, musiqa saqlanishi,
sinxron) o'lchanadi. Bu REAL nutq emas: haqiqiy nutq aniqligi bu testlarda tasdiqlanmaydi."""
import asyncio
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("BOT_TOKEN", "1:x")
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="dubzo_st_")
import numpy as np  # noqa: E402

from tests import stubs  # noqa: E402
stubs.install()
import db  # noqa: E402
import cloud_dub  # noqa: E402
import dialogue  # noqa: E402
import dubflow  # noqa: E402
import gendercls  # noqa: E402
import mixer  # noqa: E402
import tts_bridge  # noqa: E402
import videoprofile  # noqa: E402

SR = 16000
TONE = {"M1": 520, "F1": 780, "M2": 640, "F2": 910, "M3": 580, "U1": 700, "M4": 560, "F3": 840}     # har personaj asl nutq toni (Hz)
DUB_HZ = 300
MUSIC_HZ = (60, 6000)


def base(sp: str) -> str:
    """Diarizatsiya yorlig'i ('F_M1' ...) -> sinov personaj nomi ('M1')."""
    return sp.split("_")[-1]


def uz_text(i: int) -> str:
    return f"Bu {i + 1}-gap, men hozir uyga ketaman va sen ham kel"


class Line:
    def __init__(self, start, end, char, text, lang="en"):
        self.start, self.end, self.char, self.text, self.lang = start, end, char, text, lang


def make_video(path: str, lines: list[Line], total: float, music: bool = True):
    t = np.arange(int(total * SR)) / SR
    x = np.zeros_like(t, dtype=np.float32)
    if music:
        for f in MUSIC_HZ:
            x += 0.05 * np.sin(2 * np.pi * f * t).astype(np.float32)
    rng = np.random.default_rng(7)
    x += rng.normal(0, 0.002, size=x.shape).astype(np.float32)
    for ln in lines:
        a, b = int(ln.start * SR), int(ln.end * SR)
        seg = t[a:b]
        env = (0.6 + 0.4 * np.sin(2 * np.pi * 4 * seg)) * np.minimum(1, np.minimum(seg - seg[0], seg[-1] - seg) / 0.03)
        f = TONE.get(ln.char, 600)
        x[a:b] += (0.35 * env * (np.sin(2 * np.pi * f * seg) + 0.4 * np.sin(2 * np.pi * 2 * f * seg))).astype(np.float32)
    wav = path + ".wav"
    mixer.write_wav(wav, x, SR)
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", f"color=c=blue:s=160x120:r=25:d={total}", "-i", wav, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-preset", "ultrafast", "-c:a", "aac", "-b:a", "96k", "-shortest", path], check=True, capture_output=True)
    return path


def tone_wav(path, dur, hz=DUB_HZ, amp=0.4):
    n = int(dur * SR)
    t = np.arange(n) / SR
    y = amp * np.sin(2 * np.pi * hz * t) * np.minimum(1, np.minimum(t, dur - t) / 0.02)
    mixer.write_wav(path, y.astype(np.float32), SR)


def dominant_hz(path) -> float:
    x = mixer.decode_mono(str(path), SR)
    if x.size < 400:
        return 0.0
    sp = np.abs(np.fft.rfft(x * np.hanning(len(x))))
    f = np.fft.rfftfreq(len(x), 1 / SR)
    m = (f > 100) & (f < 3000)
    return float(f[m][np.argmax(sp[m])])


class World:
    """Bir senariy uchun soxta provayderlar. Variantlar (atributlar): stt_fail_first, stt_drop (idx), tr_mode (ok|down|down_then_ok|first_only), tts_fail (speaker to'plami),
    tts_retry_ok (retryda tuzaladi), edge_ok, uncertain (spiker to'plami)."""

    def __init__(self, lines: list[Line], total: float, **kw):
        self.lines, self.total = lines, total
        self.stt_fail_first = kw.get("stt_fail_first", 0)
        self.stt_drop = set(kw.get("stt_drop", ()))
        self.tr_mode = kw.get("tr_mode", "ok")
        self.tr_down_calls = kw.get("tr_down_calls", 1)
        self.tts_fail = set(kw.get("tts_fail", ()))
        self.tts_retry_ok = kw.get("tts_retry_ok", False)
        self.edge_ok = kw.get("edge_ok", True)
        self.uncertain = set(kw.get("uncertain", ()))
        self.emotions_seen = None
        self.tr_calls = 0
        self.stt_calls = 0
        self.tts_texts: list = []
        self.tts_called_speakers: set = set()
        self.edge_calls = 0
        self.single_calls = 0

    # ---- soxta STT
    def transcribe(self, path, language=None):
        self.stt_calls += 1
        if self.stt_calls <= self.stt_fail_first:
            raise RuntimeError("STT vaqtincha ishlamadi")
        name = Path(path).name
        if name.startswith("gap_"):                      # qisqa bo'lak: ton bo'yicha qaysi qator ekanini topamiz
            hz = dominant_hz(path)
            for i, ln in enumerate(self.lines):
                if abs(TONE.get(ln.char, 600) - hz) < 25:
                    return [(0.0, 1.0, ln.text)]
            return []
        return [(ln.start, ln.end, ln.text) for i, ln in enumerate(self.lines) if i not in self.stt_drop]

    # ---- soxta tarjima
    def llm_translate(self, texts, target, slots, hints=None, budgets=None):
        self.tr_calls += 1
        if self.tr_mode == "down" or (self.tr_mode == "down_then_ok" and self.tr_calls <= self.tr_down_calls):
            raise RuntimeError("tarjima API limit (429)")
        out = []
        for t in texts:
            idx = next((i for i, ln in enumerate(self.lines) if ln.text == t), 0)
            ch = self.lines[idx].char
            if self.tr_mode == "first_only" and self.tr_calls == 1 and ch != self.lines[0].char:
                out.append((t, None, ch))                # v6.11 xatosi: boshqa personajlar tarjimasiz (asl matn)
            else:
                out.append((uz_text(idx), ("m" if ch[0] == "M" else "f" if ch[0] == "F" else None), ch))
        return out

    def translate_single(self, texts, target, slots=None):
        self.single_calls += 1
        if self.tr_mode in ("down", "down_then_ok"):
            return list(texts)                          # eski xulq: asl matn qaytadi (`r or t`)
        return [uz_text(next((i for i, ln in enumerate(self.lines) if ln.text == t), 0)) for t in texts]

    # ---- soxta TTS
    def synthesize(self, texts, genders, speakers, spk_hz, hints, speech_durs, target, wd, scope="", timbres=None, embeds=None, episode=0, verdicts=None,
                   vprofile=None, admin_applied=None, video_id="", emotions=None):
        self.emotions_seen = emotions
        wd = Path(wd) / "tts"
        wd.mkdir(parents=True, exist_ok=True)
        paths = tts_bridge.PathList([None] * len(texts))
        for i, (t, sp) in enumerate(zip(texts, speakers)):
            if not t.strip():
                continue
            self.tts_texts.append(t)
            self.tts_called_speakers.add(sp)
            if base(sp) in self.tts_fail:
                continue
            p = wd / f"l{i}.wav"
            tone_wav(p, max(speech_durs[i] * 0.9, 0.4))
            paths[i] = p

        def retry(i, k, _t=texts, _sp=speakers, _d=speech_durs):
            if base(_sp[i]) in self.tts_fail and not self.tts_retry_ok:
                return None
            p = wd / f"r{i}_{k}.wav"
            tone_wav(p, max(_d[i] * 0.9, 0.4))
            return p
        paths.retry = retry
        return paths

    async def edge_all(self, items, workdir, rate="+0%", target="uz"):
        self.edge_calls += 1
        out = []
        for i, it in enumerate(items):
            if not self.edge_ok:
                out.append(None)
                continue
            p = Path(workdir) / f"tts_{i}.mp3"
            tone_wav(p, 1.0, hz=DUB_HZ)
            out.append(p)
        return out

    def verdicts_for(self, pcm, segments, speakers, workers=1, use_cache=True, pcm_key=""):
        v = {}
        for sp in set(speakers):
            b = base(sp)
            lab = "male" if b[0] == "M" else "female" if b[0] == "F" else "uncertain"
            if b in self.uncertain:
                lab = "uncertain"
            v[sp] = gendercls.Verdict(label=lab, confidence=0.9 if lab != "uncertain" else 0.0, calibrated=False, mode="test", reasons=["synthetic_test"])
        return v, {"seconds": 0.0}

    def patch(self, stack):
        from unittest import mock
        P = lambda *a, **k: stack.enter_context(mock.patch.object(*a, **k))        # noqa: E731
        P(cloud_dub, "stt_available", lambda: True)
        P(cloud_dub, "transcribe", self.transcribe)
        P(cloud_dub, "_llm_translate", self.llm_translate)
        P(cloud_dub, "translate", self.translate_single)
        P(cloud_dub, "shorten_long_lines", lambda texts, budgets, target: texts)
        P(cloud_dub, "_tts_all", self.edge_all)
        P(tts_bridge, "synthesize", self.synthesize)
        P(videoprofile, "verdicts_for", self.verdicts_for)
        P(dubflow, "backoff", lambda k, **kw: 0.0)
        P(dialogue.time, "sleep", lambda s: None)


def run_dub(world: World, workdir=None, settings: dict | None = None, mutate_video=None, job_id=0, voice_scope=""):
    """-> (out_path, ledger_json, exception|None, tmp_dir). Video har chaqiruvda bir xil (deterministik) — admin qarori keyin qayta ishga tushirishda topiladi."""
    import contextlib
    tmp = Path(workdir or tempfile.mkdtemp(prefix="dubzo_t_"))
    src = tmp / "in.mp4"
    if not src.exists():
        make_video(str(src), world.lines, world.total)
    for k, v in {"stage_checkpoints": "0", "gemini_gender": "0", "tr_qa": "0", "stt_retries": "3", "qc_enabled": "1", "tr_retry_backoff": "0", "tr_llm_retries": "3", "tr_cache": "0", "qa_gate": "strict", "speech_gate": "1", "mixer_v2": "1", "stt_robust": "1", "admin_review": "1", "tts_uncertain_policy": "neutral_only", "emotion_mode": "detect", "sub_mode": "fallback", "sub_ocr": "auto", "tr_parallel": "3", "qa_source_tol_pct": "10", "stt_norm": "0", **(settings or {})}.items():
        db.set_setting(k, v)
    out = tmp / "out.mp4"
    err = None
    with contextlib.ExitStack() as st:
        world.patch(st)
        try:
            cloud_dub.dub(str(src), str(out), "uz", "bg", str(tmp / "w"), voice_scope=voice_scope, job_id=job_id)
        except Exception as e:  # noqa: BLE001
            err = e
    led = None
    p = tmp / "w" / "coverage.json"
    if p.exists():
        led = json.loads(p.read_text(encoding="utf-8"))
    return str(out), led, err, tmp


def band(x, a, b, lo, hi):
    return mixer.band_rms_db(x, a, b, sr=SR, lo=lo, hi=hi)


def scenario_lines(kind: str):
    L = Line
    if kind == "two":
        ch = ["M1", "F1"] * 3
        return [L(2 + 4 * i, 4.5 + 4 * i, ch[i], f"Where are you going tonight number {i}, I don't know what you mean") for i in range(6)], 28.0
    if kind == "five":
        ch = ["M1", "F1", "M2", "F2", "M3"] * 2
        return [L(1.5 + 3.2 * i, 3.9 + 3.2 * i, ch[i], f"Listen to me please number {i}, this is what we are going to do") for i in range(10)], 36.0
    if kind == "dominant":
        ls = [L(1.5 + 2.6 * i, 3.7 + 2.6 * i, "M1", f"I have a long story to tell you number {i}, so please sit down and listen") for i in range(8)]
        ls.append(L(23.0, 23.7, "F1", "What? No way, I can't believe it"))
        ls.append(L(25.0, 25.7, "M2", "Yes, you can, trust me"))
        return sorted(ls, key=lambda x: x.start), 30.0
    if kind == "interrupt":
        return [L(2.0, 5.0, "M1", "I told you this would happen and nobody wanted to listen to me"),
                L(4.0, 6.5, "F1", "That is not true, you never told us anything about this"),
                L(6.0, 8.0, "M2", "Stop it both of you, we do not have time for this now"),
                L(8.2, 10.4, "M1", "Fine, but remember that I said it first today")], 14.0
    raise KeyError(kind)
