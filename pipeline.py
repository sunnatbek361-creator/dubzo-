"""Dublyaj konveyeri: nutq -> matn -> tarjima -> ovozlash -> aralashtirish.

Ikki rejim:
- bulut (cloud_dub.py): Groq Whisper + Azure/Google + edge-tts (Termux va kuchsiz serverlar)
- lokal: faster-whisper (int8) + librosa + pydub + edge-tts + ffmpeg
"""
import asyncio
import importlib.util
import os
import re
import subprocess
from pathlib import Path

VOICES = {
    "uz": {"male": "uz-UZ-SardorNeural", "female": "uz-UZ-MadinaNeural"},
    "ru": {"male": "ru-RU-DmitryNeural", "female": "ru-RU-SvetlanaNeural"},
}
MAX_SPEEDUP = 1.45
_HAS_RUBBERBAND: bool | None = None


def has_rubberband() -> bool:
    global _HAS_RUBBERBAND
    if _HAS_RUBBERBAND is None:
        try:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-h", "filter=rubberband"], capture_output=True, text=True, timeout=30)
            _HAS_RUBBERBAND = "Filter rubberband" in r.stdout
        except Exception:
            _HAS_RUBBERBAND = False
    return _HAS_RUBBERBAND


def tempo_filter(factor: float) -> str:
    """Matn aniqligini saqlab tezlashtiruvchi filtr (rubberband -> atempo)."""
    if has_rubberband():
        return f"rubberband=tempo={factor:.3f}:transients=crisp:detector=compound"
    return f"atempo={factor:.3f}"


def normalize_tts_text(text: str, target: str = "uz") -> str:
    """TTS talaffuzini tozalash: apostrof, belgilar va qavslarni tartibga soladi."""
    s = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", text)
    s = s.replace("*", "").replace("_", "").replace("—", ", ")
    # Barcha apostrof turlarini standart ' ga keltiramiz (o', g' to'g'ri o'qilishi uchun)
    for ch in ("’", "‘", "ʻ", "ʼ", "`", "´"):
        s = s.replace(ch, "'")
    s = re.sub(r"\b([ogOG])\s+'", r"\1'", s)
    if target == "uz":
        s = s.replace("%", " foiz").replace("&", " va ").replace("$", " dollar ")
    elif target == "ru":
        s = s.replace("%", " процентов").replace("&", " и ").replace("$", " долларов ")
    s = re.sub(r"\s+([,.!?;:])", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def split_words_to_segments(words: list[dict], fallback_segments: list[tuple[float, float, str]]) -> list[tuple[float, float, str]]:
    """So'z darajasidagi vaqt belgilaridan aniq segmentlar tuzadi (uzun pauzalarda ajratadi)."""
    clean = [
        (float(w["start"]), float(w["end"]), str(w.get("word") or w.get("text") or "").strip())
        for w in (words or [])
        if str(w.get("word") or w.get("text") or "").strip() and "start" in w and "end" in w
    ]
    if not clean:
        return fallback_segments

    groups: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []
    for s, e, tok in clean:
        if cur:
            prev_s, prev_e, prev_tok = cur[-1]
            gap = s - prev_e
            dur = prev_e - cur[0][0]
            ends_sent = prev_tok.endswith((".", "!", "?", "…"))
            if gap >= 0.40 or (ends_sent and gap >= 0.12) or (dur >= 5.0 and gap >= 0.25):
                groups.append(cur)
                cur = []
        cur.append((s, max(e, s + 0.05), tok))
    if cur:
        groups.append(cur)

    out: list[tuple[float, float, str]] = []
    for g in groups:
        txt = " ".join(w[2] for w in g).strip()
        if txt:
            out.append((g[0][0], g[-1][1], txt))
    return out or fallback_segments


def build_vocal_remove_filter(
    dub_in: int = 1,
    orig_in: int = 0,
    has_stereo_side: bool = True,
    side_ratio: float = 0.25,
    bg_level: float = 0.6,
    method: str = "keep",
    orig_pre: str = "",
) -> str:
    """Asl ovozni PASAYTIRIB (musiqa/effektlar eshitilib turadigan) dublyaj bilan aralashtiruvchi FFmpeg filtri.

    method="keep" (standart): original to'liq saqlanadi, faqat nutq diapazoni (500-3500 Hz) biroz pasaytiriladi va
        dublyaj gapirayotganda sidechain bilan yumshoq ducking qilinadi; gap orasida fon to'liq `bg_level` da turadi.
        (Eski usul markaziy kanalni kesib musiqani ham yo'q qilardi va fon juda past chiqardi.)
    method="vocalcut": eski mid/side usuli (musiqa markazda bo'lmagan stereo manbalar uchun).
    bg_level: fon balandligi (1.0 = asl). amix normalize=0: dublyaj va fon bir-birini 2 marta pasaytirmaydi.
    """
    bg_level = min(max(float(bg_level), 0.05), 2.0)
    dub_prep = (
        f"[{dub_in}:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
        "volume=1.25,asplit=2[dub][sc];"
    )
    if method == "vocalcut" and has_stereo_side:
        side_gain = min(max(0.32 / max(side_ratio, 0.06), 0.75), 2.2) * min(1.0, bg_level / 0.6 * 1.0)
        bg_prep = (
            f"[{orig_in}:a]{orig_pre}aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
            "acrossover=split=140 5500[low][mid][high];"
            "[low]stereotools=mlev=0.35:slev=1.2[lo];"
            "[mid]stereotools=mlev=0.05:slev=1.6,pan=stereo|c0=c0|c1=-1*c1,adelay=0|10[mi];"
            "[high]stereotools=mlev=0.2:slev=1.4,pan=stereo|c0=c0|c1=-1*c1[hi];"
            f"[lo][mi][hi]amix=inputs=3:normalize=0,volume={side_gain:.2f}[bg_in];"
        )
    else:
        bg_prep = (
            f"[{orig_in}:a]{orig_pre}aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,"
            "equalizer=f=1200:t=q:w=0.7:g=-5,equalizer=f=2800:t=q:w=0.9:g=-4,"
            f"volume={bg_level:.2f}[bg_in];"
        )
    sc_params = "threshold=0.03:ratio=3:attack=30:release=350:makeup=1"
    return (
        dub_prep
        + bg_prep
        + f"[bg_in][sc]sidechaincompress={sc_params}[bg];"
        + "[bg][dub]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95:level=0[a]"
    )


def run(cmd: list[str]):
    subprocess.run(cmd, check=True, capture_output=True, timeout=1800)


def probe_duration(path: str) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
        check=True, capture_output=True, text=True, timeout=60,
    ).stdout.strip()
    return float(out)


# ---------- 1. Nutqni matnga aylantirish ----------
_model = None


def _whisper():
    global _model
    if _model is None:
        from faster_whisper import WhisperModel

        _model = WhisperModel(os.getenv("WHISPER_MODEL", "base"), device="cpu", compute_type="int8",
                              cpu_threads=os.cpu_count() or 2)
    return _model


def transcribe(wav16k: str):
    segs, info = _whisper().transcribe(wav16k, vad_filter=True, beam_size=1, word_timestamps=True)
    fallback, words = [], []
    for s in segs:
        txt = s.text.strip()
        if txt:
            fallback.append((s.start, s.end, txt))
        for w in (getattr(s, "words", None) or []):
            wt = (getattr(w, "word", "") or "").strip()
            if wt:
                words.append({"start": w.start, "end": w.end, "word": wt})
    return split_words_to_segments(words, fallback), info.language


# ---------- 2. Personaj jinsini aniqlash (erkak / ayol) ----------
def detect_gender(y, sr, start: float, end: float, fallback: str) -> str:
    import librosa
    import numpy as np

    clip = y[int(start * sr): int(end * sr)]
    if len(clip) < sr * 0.35:
        return fallback
    hop = 256
    frame_len = 1024
    rms = librosa.feature.rms(y=clip, frame_length=frame_len, hop_length=hop)[0]
    f0 = librosa.yin(clip, fmin=70, fmax=330, sr=sr, frame_length=frame_len, hop_length=hop)
    n = min(len(rms), len(f0))
    if n == 0:
        return fallback
    rms_thr = max(float(np.max(rms[:n])) * 0.25, 0.008)
    valid = f0[:n][(rms[:n] >= rms_thr) & (f0[:n] > 72) & (f0[:n] < 325)]
    if len(valid) < 3:
        return fallback
    return "male" if float(np.median(valid)) < 165 else "female"


# ---------- 3. Tarjima ----------
def translate(texts: list[str], src: str, target: str) -> list[str]:
    if src == target:
        return texts
    from deep_translator import GoogleTranslator

    tr = GoogleTranslator(source=src if src else "auto", target=target)
    try:  # bitta so'rovda hammasi - ancha tez
        out = tr.translate_batch(texts)
        return [o or t for o, t in zip(out, texts)]
    except Exception:
        pass
    res = []
    for t in texts:
        try:
            res.append(tr.translate(t) or t)
        except Exception:
            res.append(t)
    return res


# ---------- 4. Ovozlash ----------
async def _tts_all(items, workdir: Path, rate: str = "+0%", target: str = "uz"):
    import edge_tts

    sem = asyncio.Semaphore(8)

    async def one(i, item):
        if len(item) == 4:
            text, voice, item_rate, item_pitch = item
        elif len(item) == 3:
            text, voice, item_rate = item
            item_pitch = "+0Hz"
        else:
            text, voice = item
            item_rate, item_pitch = rate, "+0Hz"
        out = workdir / f"tts_{i}.mp3"
        clean = normalize_tts_text(text, target)
        if not any(ch.isalnum() for ch in clean):
            return None
        async with sem:
            for attempt in range(2):
                try:
                    await edge_tts.Communicate(clean, voice, rate=item_rate, pitch=item_pitch).save(str(out))
                    return out
                except Exception as e:
                    if type(e).__name__ == "NoAudioReceived":
                        return None
                    if attempt == 0:
                        await asyncio.sleep(0.5)
                    else:
                        raise

    return await asyncio.gather(*[one(i, it) for i, it in enumerate(items)])


def fit_to_slot(mp3: Path | None, slot: float, workdir: Path, i: int) -> Path:
    """Ovoz uzunroq bo'lsa tezlashtiradi va slot ichida yumshoq tugatadi."""
    out = workdir / f"fit_{i}.wav"
    if mp3 is None or not mp3.exists() or mp3.stat().st_size == 0:
        run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-t", "0.15", str(out)])
        return out
    dur = probe_duration(str(mp3))
    target_slot = max(slot, 0.25)
    factor = min(max(dur / target_slot, 1.0), MAX_SPEEDUP) if target_slot > 0 else 1.0
    filters = []
    if factor > 1.03:
        filters.append(tempo_filter(factor))
    eff_dur = min(dur / factor, target_slot)
    if eff_dur > 0.08:
        filters.append(f"afade=t=out:st={max(eff_dur - 0.015, 0):.3f}:d=0.015")
    cmd = ["ffmpeg", "-y", "-i", str(mp3), "-ar", "44100", "-ac", "2"]
    if filters:
        cmd += ["-filter:a", ",".join(filters)]
    run(cmd + ["-t", f"{target_slot:.3f}", str(out)])
    return out


# ---------- 5. Fon (original ovoz / musiqa) ----------
def make_background(full_wav: str, workdir: Path) -> str:
    """Demucs bo'lsa - nutqsiz musiqa, bo'lmasa - FFmpeg vokal ajratish."""
    use_demucs = os.getenv("USE_DEMUCS")
    if use_demucs == "1" or (use_demucs != "0" and importlib.util.find_spec("demucs") is not None):
        try:
            run(["python", "-m", "demucs", "--two-stems=vocals", "-o", str(workdir / "sep"), full_wav])
            stem = next((workdir / "sep").rglob("no_vocals.wav"))
            return str(stem)
        except Exception:
            pass
    out = str(workdir / "bg_novocal.wav")
    try:
        run([
            "ffmpeg", "-y", "-i", full_wav, "-af",
            "acrossover=split=140 5500[low][mid][high];"
            "[low]stereotools=mlev=0.35:slev=1.2[lo];"
            "[mid]stereotools=mlev=0.015625:slev=1.6,pan=stereo|c0=c0|c1=-1*c1,adelay=0|10[mi];"
            "[high]stereotools=mlev=0.12:slev=1.4,pan=stereo|c0=c0|c1=-1*c1[hi];"
            "[lo][mi][hi]amix=inputs=3:normalize=0",
            out,
        ])
        return out
    except Exception:
        return full_wav


# ---------- Asosiy funksiya ----------
def _has_local_deps() -> bool:
    return all(importlib.util.find_spec(m) is not None for m in ("faster_whisper", "librosa", "pydub", "numpy"))


def _cloud_ready() -> bool:
    """Groq kaliti YOKI yoqilgan Cloudflare Workers AI (STT zaxirasi)."""
    import config as cfg
    if cfg.get("groq_api_key"):
        return True
    try:
        import cfai
        return cfai.enabled()
    except Exception:  # noqa: BLE001
        return False


def select_backend() -> str:
    """Qaysi dublyaj usulini tanlash: 'cloud' (Groq) yoki 'local' (faster-whisper)."""
    import config as cfg

    pref = (cfg.get("dub_backend") or "auto").lower()
    if pref in ("cloud", "local"):
        return pref
    if _cloud_ready():
        return "cloud"
    return "local" if _has_local_deps() else "cloud"


def is_ready() -> bool:
    """Dublyaj uchun kerakli kalit yoki lokal kutubxonalar tayyorligini tekshiradi."""
    import config as cfg

    if select_backend() == "cloud":
        return _cloud_ready()
    return _has_local_deps()


def dub(video: str, out_path: str, target: str, mode: str, workdir: str, on_stage=None, voice_scope: str = "", episode: int = 0, job_id: int = 0) -> str:
    """mode: 'bg' (asl ovoz/musiqa past) yoki 'only' (faqat dublyaj)."""
    if select_backend() == "cloud":
        import cloud_dub

        return cloud_dub.dub(video, out_path, target, mode, workdir, on_stage=on_stage, voice_scope=voice_scope, episode=episode, job_id=job_id)
    res = _dub_local(video, out_path, target, mode, workdir, on_stage=on_stage)
    import finalcheck, qc          # v6.17: lokal backend ham yakuniy validatsiyadan o'tadi (ledger yo'q — faqat fayl/oqim/A-V/asl emasligi)
    fv = finalcheck.validate(video, out_path, mode=mode)
    finalcheck.write_outcome(workdir, "done" if fv.ok else "failed", out_path, None, fv.problems, fv.metrics)
    if not fv.ok:
        raise qc.QualityFailure("Yakuniy tekshiruv: " + fv.text())
    return res


def _dub_local(video: str, out_path: str, target: str, mode: str, workdir: str, on_stage=None) -> str:
    import librosa
    from pydub import AudioSegment

    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    wav16 = str(wd / "a16.wav")
    full = str(wd / "full.wav")
    run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "16000", wav16])
    run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "2", "-ar", "44100", full])

    segments, src_lang = transcribe(wav16)
    if not segments:
        raise RuntimeError("Nutq topilmadi")

    y, sr = librosa.load(wav16, sr=16000)
    genders, last = [], "male"
    for s, e, _ in segments:
        last = detect_gender(y, sr, s, e, last)
        genders.append(last)

    texts = translate([t for _, _, t in segments], src_lang, target)
    items = [(txt, VOICES[target][g]) for txt, g in zip(texts, genders)]
    mp3s = asyncio.run(_tts_all(items, wd))

    total_ms = int(probe_duration(video) * 1000) + 500
    mix = AudioSegment.silent(duration=total_ms, frame_rate=44100).set_channels(2)

    if mode == "bg":
        bg_path = make_background(full, wd)
        bg = AudioSegment.from_file(bg_path).set_frame_rate(44100).set_channels(2)
        gain = -4 if bg_path != full else -17
        mix = mix.overlay(bg + gain)

    from concurrent.futures import ThreadPoolExecutor

    def fit(i):
        s, e, _ = segments[i]
        nxt = segments[i + 1][0] if i + 1 < len(segments) else e + 2.0
        return fit_to_slot(mp3s[i], max(nxt - s - 0.05, 0.5), wd, i)

    with ThreadPoolExecutor(max_workers=os.cpu_count() or 2) as ex:  # ffmpeg parallel
        wavs = list(ex.map(fit, range(len(segments))))
    for (s, _, _), wav in zip(segments, wavs):
        mix = mix.overlay(AudioSegment.from_file(wav) + 3, position=int(s * 1000))

    mixed = str(wd / "mix.wav")
    mix.export(mixed, format="wav")
    run(["ffmpeg", "-y", "-i", video, "-i", mixed, "-map", "0:v:0", "-map", "1:a:0",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "128k", "-t", f"{probe_duration(video):.3f}", "-movflags", "+faststart", out_path])   # v6.17: -shortest videoni kesib yuborishi mumkin
    return out_path


def shrink(path: str, max_mb: int = 49) -> str:
    """Telegram 50 MB chegarasi uchun siqish."""
    if os.path.getsize(path) <= max_mb * 1024 * 1024:
        return path
    dur = max(probe_duration(path), 1.0)
    kbps = int((max_mb * 8 * 1024 * 0.92) / dur) - 128
    out = str(Path(path).with_name(Path(path).stem + "_s.mp4"))
    run(["ffmpeg", "-y", "-i", path, "-c:v", "libx264", "-preset", "veryfast",
         "-pix_fmt", "yuv420p", "-b:v", f"{max(kbps, 200)}k", "-c:a", "aac", "-b:a", "128k",
         "-movflags", "+faststart", out])
    return out
