"""Bulut dublyaj: Groq Whisper (nutq->matn) + Groq LLM/Azure/Google (tarjima) + ElevenLabs/edge-tts (ovoz).

numpy, librosa, pydub, faster-whisper KERAK EMAS — Termux va kuchsiz serverlar uchun.
Har bir personaj ovozi YIN F0 + kontekst bilan ajratiladi, ElevenLabs kaliti bo'lsa klonlanadi,
bo'lmasa har bir personajga alohida pitch/tembr beriladi. Asl nutq kesilib, fon tovushi saqlanadi.
"""
import asyncio
import importlib.util
import json
import logging
import math
import os
import re
import subprocess
import threading
import time
import sys
import urllib.request
import wave
from array import array
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import aiohttp

import config as cfg
import perf
from pipeline import (
    MAX_SPEEDUP,
    VOICES,
    _tts_all,
    build_vocal_remove_filter,
    normalize_tts_text,
    probe_duration,
    run,
    split_words_to_segments,
    tempo_filter,
)

GROQ_STT_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
GROQ_CHAT_URL = "https://api.groq.com/openai/v1/chat/completions"
GROQ_LLM_FALLBACKS = ("openai/gpt-oss-120b", "openai/gpt-oss-20b", "llama-3.3-70b-versatile")
LAST_TRANSLATOR = {"engine": ""}      # oxirgi tarjimani qaysi dvigatel qilgani (log va /tts panel uchun)
_tls = threading.local()               # parallel ishlarda har bir ish o'z tarjima yorlig'ini ko'radi


def current_translator() -> str:
    return getattr(_tls, "translator", "")


def _note_translator(label: str):
    _tls.translator = label
    LAST_TRANSLATOR["engine"] = label
    logging.info("TARJIMA: %s", label)
    try:
        import db
        db.set_setting("last_translator", label)
    except Exception:
        pass
ELEVENLABS_BASE = "https://api.elevenlabs.io/v1"
SR = 24000  # dublyaj treki chastotasi

_LANG_NAMES = {
    "uz": (
        "natural spoken Uzbek as real people in Uzbekistan talk in films and TV series "
        "(jonli so'zlashuv o'zbek tili, Latin script, standard apostrophe ' in o' and g'). "
        "Rules: (1) NEVER translate word by word and never copy the source sentence structure - say what an Uzbek "
        "would naturally say in that situation; (2) choose 'sen' (friends, family, young people, anger) or 'siz' "
        "(strangers, elders, bosses, politeness) by the relationship and keep it consistent for each pair of characters; "
        "(3) spell out ALL numbers, years, percentages and prices in Uzbek words ('yigirma besh', 'yuz foiz'); "
        "(4) render idioms by meaning, not literally ('xo'p', 'voy', 'qo'ysangiz-chi', 'jin ursin', 'bo'ldi'); "
        "(5) write foreign names the way Uzbeks say them ('Jon', 'Maykl', 'Elis'); (6) no English or Russian words, "
        "no bureaucratic or bookish phrasing; (7) keep the emotion with punctuation (! ? ... ,) because the voice engine "
        "reads punctuation as intonation, and use short natural sentences; (8) no brackets, no stage directions, no quotes around speech"
    ),
    "ru": "natural spoken Russian film dialogue (spell out all numbers and symbols in words, never leave non-Russian words)",
}


# ---------- 0. Video tahlili va bir martalik audio ajratish ----------
def _int_setting(key: str, default: int) -> int:
    try:
        return int(float(cfg.get(key) or default))
    except (TypeError, ValueError):
        return default


def probe_media(video: str) -> dict:
    """Bitta ffprobe chaqiruvida video/audio davomiyligi, start_time va kanallar sonini qaytaradi."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration:stream=codec_type,start_time,duration,channels",
         "-of", "json", video],
        check=True, capture_output=True, text=True, timeout=60,
    ).stdout
    info = json.loads(out)
    streams = info.get("streams") or []
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt_dur = float((info.get("format") or {}).get("duration") or 0.0)
    v_dur = float((v_stream or {}).get("duration") or 0.0) or fmt_dur
    return {
        "dur": v_dur,
        "has_a": a_stream is not None,
        "v_start": float((v_stream or {}).get("start_time") or 0.0),
        "a_start": float((a_stream or {}).get("start_time") or 0.0),
        "channels": int((a_stream or {}).get("channels") or 2),
    }


def probe_video(video: str) -> tuple[float, bool]:
    """Video davomiyligi va audio oqim borligini qaytaradi."""
    m = probe_media(video)
    return m["dur"], m["has_a"]


def has_audio(video: str) -> bool:
    """Videoda audio oqim bor-yo'qligini tekshiradi."""
    return probe_media(video)["has_a"]


def _read_s16le(path: Path) -> array:
    raw_bytes = path.read_bytes()
    if len(raw_bytes) % 2:
        raw_bytes = raw_bytes[:-1]
    a = array("h")
    a.frombytes(raw_bytes)
    if sys.byteorder == "big":
        a.byteswap()
    return a


def _rms(samples: array) -> float:
    if not samples:
        return 0.0
    return math.sqrt(sum(v * v for v in samples) / len(samples))


def _stt_norm() -> str:
    """v6.15: past ovozli videolar uchun FAQAT STT MP3 ga yumshoq tekislash (F0/gender/emotsiya PCM'i tegilmaydi). Standart o'chiq ("0"):
    STT aniqligiga ta'siri real STT bilan O'LCHANMAGAN."""
    return ",dynaudnorm=f=250:g=15:m=12:p=0.9" if str(cfg.get("stt_norm") or "0") == "1" else ""


def extract_audio(
    video: str,
    mp3_out: str,
    pcm_raw_out: Path,
    v_start: float = 0.0,
    a_start: float = 0.0,
    channels: int = 2,
) -> tuple[array, bool, float]:
    """Bitta ffmpeg o'tishda video boshiga tekislangan STT MP3, 8 kHz vokal PCM va stereo yon nisbatini chiqaradi."""
    delta = a_start - v_start
    align = ""
    if delta > 0.015:
        ms = int(round(delta * 1000))
        align = f"adelay={ms}:all=1,"
    elif delta < -0.015:
        align = f"atrim=start={-delta:.4f},asetpts=PTS-STARTPTS,"

    side_raw = pcm_raw_out.with_name("side8k.raw")
    mid_raw = pcm_raw_out.with_name("mid8k.raw")
    cmd = ["ffmpeg", "-y", "-i", video]
    if channels >= 2:
        fc = (
            f"[0:a]{align}aresample=16000,asplit=3[s_stt][s_mid][s_side];"
            f"[s_stt]aformat=sample_rates=16000:channel_layouts=mono{_stt_norm()}[out_stt];"
            "[s_mid]pan=mono|c0=0.5*c0+0.5*c1,aresample=8000,asplit=2[out_mid_full][m_bp];"
            "[m_bp]highpass=f=75,lowpass=f=650[out_f0];"
            "[s_side]pan=mono|c0=0.5*c0-0.5*c1,highpass=f=140,lowpass=f=5500,aresample=8000[out_side]"
        )
        cmd += [
            "-filter_complex", fc,
            "-map", "[out_stt]", "-c:a", "libmp3lame", "-b:a", "32k", mp3_out,
            "-map", "[out_f0]", "-f", "s16le", str(pcm_raw_out),
            "-map", "[out_mid_full]", "-f", "s16le", str(mid_raw),
            "-map", "[out_side]", "-f", "s16le", str(side_raw),
        ]
    else:
        fc = (
            f"[0:a]{align}aresample=16000,aformat=sample_rates=16000:channel_layouts=mono{_stt_norm()},asplit=2[out_stt][m_bp];"
            "[m_bp]aresample=8000,highpass=f=75,lowpass=f=650[out_f0]"
        )
        cmd += [
            "-filter_complex", fc,
            "-map", "[out_stt]", "-c:a", "libmp3lame", "-b:a", "32k", mp3_out,
            "-map", "[out_f0]", "-f", "s16le", str(pcm_raw_out),
        ]
    run(cmd)
    f0_pcm = _read_s16le(pcm_raw_out)
    has_stereo_side = False
    side_ratio = 0.0
    if channels >= 2 and side_raw.exists() and mid_raw.exists():
        mid_rms = _rms(_read_s16le(mid_raw)[::4])
        side_rms = _rms(_read_s16le(side_raw)[::4])
        side_ratio = side_rms / max(mid_rms, 1.0)
        has_stereo_side = side_rms > 45.0 and side_ratio > 0.035
    return f0_pcm, has_stereo_side, side_ratio


def load_pcm8k(video: str, wd: Path) -> array:
    """Videodan 8 kHz mono 16-bit PCM massivini o'qiydi."""
    raw = wd / "p8k.raw"
    run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "1", "-ar", "8000",
         "-af", "highpass=f=75,lowpass=f=650", "-f", "s16le", str(raw)])
    return _read_s16le(raw)


# ---------- 1. Nutq -> matn (Groq Whisper, so'z vaqt belgilari bilan) ----------
def stt_available() -> bool:
    """Nutq -> matn uchun kamida bitta provider (Groq kaliti yoki yoqilgan Cloudflare)."""
    if cfg.get("groq_api_key"):
        return True
    try:
        import cfai
        return cfai.enabled()
    except Exception:  # noqa: BLE001
        return False


def transcribe(mp3: str, language: str | None = None) -> list[tuple[float, float, str]]:
    """Nutq -> matn: provmgr tartibi (stt_order, standart groq,cloudflare). Groq Whisper asosiy; Cloudflare Whisper zaxira.
    v6.12: language (ixtiyoriy) — qisqa bo'lakda tilni aniq berish uchun; None = Whisper o'zi aniqlaydi."""
    import provmgr
    try:
        return provmgr.call("stt", "transcribe", mp3, **({"language": language} if language else {}))
    except provmgr.ChainError as e:
        if e.all_skipped:
            raise RuntimeError("GROQ_API_KEY kiritilmagan (.env yoki /set groq_api_key ...)") from e
        raise RuntimeError("Nutqni matnga o'girib bo'lmadi: " + str(e)) from e


def _groq_transcribe(mp3: str, key: str, language: str | None = None) -> list[tuple[float, float, str]]:
    async def go():
        form = aiohttp.FormData()
        form.add_field("model", cfg.get("groq_model") or "whisper-large-v3-turbo")
        if language:
            form.add_field("language", str(language)[:8])
        form.add_field("response_format", "verbose_json")
        form.add_field("timestamp_granularities[]", "segment")
        form.add_field("timestamp_granularities[]", "word")
        with open(mp3, "rb") as f:
            form.add_field("file", f, filename="audio.mp3", content_type="audio/mpeg")
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=300)) as s:
                async with s.post(GROQ_STT_URL, headers={"Authorization": f"Bearer {key}"}, data=form) as r:
                    if r.status != 200:
                        raise RuntimeError(f"Groq {r.status}: {(await r.text())[:200]}")
                    return await r.json()

    data = asyncio.run(go())
    _tls.stt_lang = str(data.get("language") or "")          # v6.12: Whisper aniqlagan til (bo'lak bo'yicha tilni belgilash uchun)
    segs = [
        (float(x["start"]), float(x["end"]), x["text"].strip())
        for x in (data.get("segments") or [])
        if (x.get("text") or "").strip()
    ]
    if not segs and (data.get("text") or "").strip():
        segs = [(0.0, max(probe_duration(mp3), 0.5), data["text"].strip())]
    return split_words_to_segments(data.get("words") or [], segs)


# ---------- 2. Professional tarjima + personajlarni ajratish (Gemini -> Groq LLM -> Azure -> Google) ----------
def dub_system_prompt(target: str) -> str:
    """Barcha LLM tarjimonlar (Gemini, Groq) uchun bir xil professional ko'rsatma."""
    lang_desc = _LANG_NAMES.get(target, target)
    return (
        f"You are an award-winning film dubbing scriptwriter and native-level editor translating dialogue into {lang_desc}. "
        "The lines are consecutive speech of ONE video, in order: use the whole conversation to understand who talks to whom, "
        "the mood and the story, fix obvious speech-recognition mistakes silently, and keep names and terms consistent. "
        "Every translation must sound like a real person speaking, never like a machine translation. "
        "Keep each line short enough to be spoken naturally within its 'sec' duration WITHOUT rushing: "
        "never exceed 'max_chars' characters (shorten by dropping fillers and rephrasing, keep the meaning and the emotion). "
        "If 'prev' / 'next' are given they are the ORIGINAL (untranslated) lines just before / after this part, for context only: do NOT translate them, but keep the same style, register, names and story continuity. "
        "If 'brief' is given (synopsis, characters, 'sen'/'siz' register per pair, glossary, recognition fixes) follow it STRICTLY: "
        "same name spelling, same register, same glossary terms in every line. "
        "Write natural spoken Uzbek in Latin script (not literary/bookish), write every number in words, no digits, no brackets. "
        "Each input item includes acoustic pitch hints ('hz' in Hz and 'ag': 'm', 'f', or '?'). "
        "Identify both speaker gender 'g' ('m' or 'f') AND a consistent character ID 'spk' "
        "(e.g. 'M1', 'M2', 'F1', 'F2') across lines using dialogue context, pronouns/names, turn-taking, and pitch 'hz' "
        "('ag' is measured from the real audio and is usually right; set 'g' equal to 'ag' unless the text clearly proves the speaker's gender — names, titles, pronouns). "
        "Never assign a female voice to a male character or vice versa, and never flip a character's gender on a single short/emotional line. "
        "Return strict JSON: "
        "{\"translations\": [{\"i\": <int>, \"t\": \"<translated text>\", \"g\": \"m\"|\"f\", \"spk\": \"M1\"}]} "
        "with the exact same indices 'i' for every input item."
    )


def _extract_json(text: str):
    """Model javobidan JSON'ni ajratadi (``` bloklar yoki ortiqcha matn bo'lsa ham)."""
    t = re.sub(r"^```(?:json)?|```\s*$", "", (text or "").strip(), flags=re.M).strip()
    try:
        return json.loads(t)
    except ValueError:
        pass
    dec = json.JSONDecoder()
    for i, ch in enumerate(t):
        if ch in "{[":
            try:
                return dec.raw_decode(t[i:])[0]
            except ValueError:
                continue
    raise ValueError("JSON topilmadi")


async def _groq_json(session: aiohttp.ClientSession, key: str, payload: dict):
    """Groq chat → JSON. 400 'Failed to validate JSON' (gpt-oss ba'zan shunday beradi) bo'lsa: javobdagi
    `failed_generation` dan o'qiymiz, bo'lmasa JSON-rejimsiz qayta urinamiz."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    p = dict(payload)
    if "gpt-oss" in str(p.get("model", "")):
        p.setdefault("reasoning_effort", "low")        # fikrlash tokenlari javobni kesib tashlamasin
    p.setdefault("max_completion_tokens", 8192)
    for attempt in (0, 1):
        for _rl in range(3):                      # v6.16: API limit (429) / vaqtincha server xatosi — Retry-After (maks 8 s) bilan 2 marta qayta
            async with session.post(GROQ_CHAT_URL, headers=headers, json=p) as r:
                body = await r.text()
                status = r.status
                _ra = (r.headers.get("Retry-After") or "") if hasattr(r, "headers") else ""
            if status in (429, 500, 502, 503, 504) and _rl < 2:
                try:
                    _w = float(_ra)
                except ValueError:
                    _w = 1.5 * (_rl + 1)
                logging.warning("Groq LLM %s — %.1f s kutib qayta uriniladi", status, min(_w, 8.0))
                await asyncio.sleep(min(_w, 8.0))
                continue
            break
        if status == 200:
            return _extract_json(json.loads(body)["choices"][0]["message"]["content"])
        if status == 400 and "json" in body.lower():
            try:
                fg = json.loads(body)["error"].get("failed_generation")
            except Exception:
                fg = None
            if fg:
                try:
                    return _extract_json(fg)
                except ValueError:
                    pass
            if attempt == 0 and "response_format" in p:
                p = {k: v for k, v in p.items() if k != "response_format"}
                continue
        raise RuntimeError(f"Groq LLM {status}: {body[:200]}")


async def _groq_llm_chunk(
    session: aiohttp.ClientSession,
    key: str,
    model: str,
    target: str,
    lines: list[dict],
    context: list[str] | None = None,
    following: list[str] | None = None,
) -> list[tuple[str, str | None, str | None]]:
    sys_prompt = dub_system_prompt(target)
    user_obj: dict = {"lines": lines}
    if context:
        user_obj["prev"] = context[-4:]          # v6.9: ASL (tarjima qilinmagan) oldingi satrlar — prompt shuni kutadi
    if following:
        user_obj["next"] = following[:2]         # v6.9: Groq yo'lida 'next' kontekst umuman yo'q edi
    payload = {
        "model": model,
        "temperature": 0.25,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(user_obj, ensure_ascii=False)},
        ],
    }
    parsed = await _groq_json(session, key, payload)
    items = parsed.get("translations") if isinstance(parsed, dict) else parsed
    if not isinstance(items, list):
        raise ValueError("LLM JSON format mismatch")
    by_idx = {}
    for x in items:
        if isinstance(x, dict) and "i" in x and "t" in x:
            g_raw = str(x.get("g") or "").strip().lower()
            g = "male" if g_raw.startswith("m") else ("female" if g_raw.startswith("f") else None)
            spk_raw = str(x.get("spk") or "").strip().upper()
            spk = spk_raw if spk_raw else None
            by_idx[int(x["i"])] = (str(x["t"]).strip(), g, spk)
    out = [by_idx.get(item["i"], ("", None, None)) for item in lines]
    if any(not v[0] for v in out):
        raise ValueError("Incomplete LLM translation chunk")
    return out


CPS_UZ = 14.0  # tabiiy o'zbekcha nutq tezligi: soniyasiga ~14 harf (TTS ni tezlashtirmasdan)


def char_budget(seconds: float) -> int:
    return max(12, int(seconds * CPS_UZ))


def _tr_spans(texts: list[str], max_items: int = 25, max_chars: int = 6000) -> list[tuple[int, int]]:
    """v6.16: matnlarni chunklarga ajratadi — har chunk <= max_items qator VA <= max_chars belgi (juda uzun matn kichik qismlarga), tartib saqlanadi."""
    spans, a, n = [], 0, 0
    for i, t in enumerate(texts):
        L = len(t or "")
        if i > a and (i - a >= max_items or n + L > max_chars):
            spans.append((a, i))
            a, n = i, 0
        n += L
    if texts:
        spans.append((a, len(texts)))
    return spans


def _groq_translate(
    texts: list[str],
    target: str,
    slots: list[float] | None,
    hints: list[tuple[str | None, float | None, bool, float]] | None = None,
    budgets: list[float] | None = None,
) -> list[tuple[str, str | None, str | None]]:
    key = cfg.get("groq_api_key")
    pref = (cfg.get("groq_llm_model") or "openai/gpt-oss-120b").strip()
    if not key or pref.lower() in ("off", "none", "false", "0"):
        raise RuntimeError("Groq LLM disabled")

    models = [pref] + [m for m in GROQ_LLM_FALLBACKS if m != pref]

    par = max(1, min(6, _int_setting("tr_parallel", 3)))          # v6.16: bir vaqtdagi chunklar (1 = eski ketma-ket xulq)
    spans = _tr_spans(texts)

    async def go():
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90)) as s:
            last_err: Exception | None = None
            for model in models:
                try:
                    sem = asyncio.Semaphore(par)

                    async def one(start, end, _model=model):
                        chunk = []
                        for j in range(end - start):
                            idx = start + j
                            item = {
                                "i": j,
                                "sec": round(slots[idx], 1) if slots else 3.0,
                                "max_chars": char_budget(budgets[idx] if budgets else (slots[idx] if slots else 3.0)),
                                "text": texts[idx],
                            }
                            if hints:
                                ag, hz, _, _ = hints[idx]
                                item["ag"] = "m" if ag == "male" else ("f" if ag == "female" else "?")
                                if hz:
                                    item["hz"] = round(hz)
                            chunk.append(item)
                        # v6.9: kontekst — ASL satrlar; v6.16: chunklar parallel bo'lsa ham qo'shni dialog konteksti (oldingi 4 / keyingi 2) saqlanadi
                        ctx = texts[max(0, start - 4):start]
                        nxt = texts[end:end + 2]
                        async with sem:
                            return await _groq_llm_chunk(s, key, _model, target, chunk, context=ctx, following=nxt)

                    parts = await asyncio.gather(*(one(a, b) for a, b in spans), return_exceptions=True)
                    for p_ in parts:
                        if isinstance(p_, BaseException):
                            raise p_
                    out = [x for p_ in parts for x in p_]                  # asl vaqt tartibida
                    _note_translator(f"Groq LLM · {model}" + ("" if model == pref else f" (zaxira; asosiy {pref} ishlamadi)"))
                    return out
                except Exception as e:
                    last_err = e
                    logging.warning("Groq LLM (%s) xato: %s", model, str(e)[:150])
            raise last_err or RuntimeError("Groq LLM failed")

    return asyncio.run(go())


def _google_gtx(text: str, target: str) -> str:
    """Google Translate yengil zaxira API (deep_translator cheklansa ishlaydi)."""
    import urllib.parse

    q = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target, "dt": "t", "q": text})
    req = urllib.request.Request(
        f"https://translate.googleapis.com/translate_a/single?{q}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as r:
        data = json.load(r)
    return "".join(part[0] for part in (data[0] or []) if part and part[0]).strip() or text


def _azure(texts: list[str], target: str, key: str, region: str) -> list[str]:
    out = []
    for i in range(0, len(texts), 50):
        chunk = texts[i:i + 50]
        headers = {"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"}
        if region:
            headers["Ocp-Apim-Subscription-Region"] = region
        req = urllib.request.Request(
            f"https://api.cognitive.microsofttranslator.com/translate?api-version=3.0&to={target}",
            data=json.dumps([{"Text": t} for t in chunk]).encode(),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=60) as r:
            out += [d["translations"][0]["text"] for d in json.load(r)]
    return out


def _tr_cache():
    try:
        if cfg.get("tr_cache") == "0":
            return None
        import trcache
        return trcache.DbCache()
    except Exception:  # noqa: BLE001
        return None


def _glossary():
    try:
        import glossary
        return glossary.store_for_scope()
    except Exception:  # noqa: BLE001
        return None


def _gemini_translate(texts, target, slots, hints=None, budgets=None):
    import geminitr
    res, info = geminitr.run(texts, target, slots, hints, budgets, env_get=lambda k: cfg.get(k) or "",
                             system_prompt=dub_system_prompt(target), char_budget=char_budget, secret_get=cfg.secret,
                             cache=_tr_cache(), glossary=_glossary())
    label = (f"Gemini · {info['model']}" + (" + xulosa" if info.get("brief") else "")
             + (f" + keshdan {info['cache_hits']}/{info['chunks']} bo'lak" if info.get("cache_hits") else "")
             + (f" + muharrir ({info['edits']} tuzatish)" if info["reviewed"] else ""))
    _note_translator(label)
    return res


def _llm_translate(texts, target, slots, hints=None, budgets=None):
    """Provayder menejeri (provmgr) tartibi bo'yicha (translator_order, standart gemini,groq,cloudflare); birinchi ishlagani qaytadi."""
    import provmgr
    try:
        return provmgr.call("translate", "translate", texts, target, slots, hints, budgets)
    except provmgr.ChainError as e:
        raise RuntimeError(("LLM tarjimon sozlanmagan: " if e.all_skipped else "") + str(e)) from e


def gender_verdicts(pcm, segments, speakers) -> dict:
    """spiker yorlig'i -> gendercls.Verdict (faqat sifatli, overlapsiz, yetarli nutq asosida; aks holda UNCERTAIN)."""
    import gendercls
    spans: dict = {}
    for (s, e, _), sp in zip(segments, speakers):
        spans.setdefault(sp, []).append((s, e))
    return {sp: gendercls.classify_pcm(pcm, sl) for sp, sl in spans.items()}


TR_QA_LAST: dict = {}


def _qa_fix(texts, res, target, slots, hints, budgets):
    """v6.9: tarjima sifat tekshiruvi (trqa): tushib qolgan / takrorlangan / tarjima qilinmagan satrlarni aniqlaydi va FAQAT shu satrlarni
    bir marta qayta tarjima qiladi (yangi natija tekshiruvdan o'tsagina almashtiriladi). Xatoda asl natija saqlanadi."""
    global TR_QA_LAST
    try:
        if cfg.get("tr_qa") == "0":
            return res
        import trqa
        rep = trqa.check(texts, [r[0] for r in res], budgets)
        TR_QA_LAST = {"counts": rep["counts"], "issue_rate": rep["issue_rate"], "n": rep["n"], "retried": 0, "fixed": 0}
        bad = trqa.flagged(rep)
        if not bad or len(bad) > max(3, int(len(texts) * 0.4)):
            return res
        sub = [texts[i] for i in bad]
        sl = [slots[i] for i in bad] if slots else None
        hs = [hints[i] for i in bad] if hints else None
        bg = [budgets[i] for i in bad] if budgets else None
        new = _llm_translate(sub, target, sl, hints=hs, budgets=bg)
        res = list(res)
        TR_QA_LAST["retried"] = len(bad)
        for i, r in zip(bad, new):
            if r and r[0] and not trqa.flagged(trqa.check([texts[i]], [r[0]], [budgets[i]] if budgets else None)):
                res[i] = (r[0], res[i][1], res[i][2])       # jins/spiker belgisi birinchi (kontekstli) natijadan saqlanadi
                TR_QA_LAST["fixed"] += 1
        logging.info("tarjima QA: %s, qayta urinildi=%d, tuzatildi=%d", rep["counts"], TR_QA_LAST["retried"], TR_QA_LAST["fixed"])
    except Exception:  # noqa: BLE001  (QA hech qachon dublyajni to'xtatmasin)
        logging.warning("tarjima QA ishlamadi", exc_info=True)
    return res


def translate_with_speakers(
    texts: list[str],
    target: str,
    slots: list[float] | None = None,
    hints: list[tuple[str | None, float | None, bool, float]] | None = None,
    budgets: list[float] | None = None,
) -> tuple[list[str], list[str | None], list[str | None]]:
    """Matnlarni tarjima qiladi va personaj jinsi + ID sini qaytaradi."""
    if not texts:
        return [], [], []
    # v6.13: vaqtincha xato (429/timeout) bo'lsa eksponensial kutish bilan qayta uriniladi — personaj/jins belgilari yo'qolmasin
    _tries = max(1, cfg.get_int("tr_llm_retries", 3))
    for _k in range(_tries):
        try:
            res = _llm_translate(texts, target, slots, hints=hints, budgets=budgets)
            res = _qa_fix(texts, res, target, slots, hints, budgets)
            return (
                [r or t for (r, _, _), t in zip(res, texts)],
                [g for _, g, _ in res],
                [s for _, _, s in res],
            )
        except Exception:
            logging.warning("LLM tarjima (Gemini/Groq) %d/%d urinishda ishlamadi", _k + 1, _tries, exc_info=_k + 1 == _tries)
            if _k + 1 < _tries:
                time.sleep(min(float(cfg.get("tr_retry_backoff") or 0.5) * (2 ** _k), 8.0))
    logging.warning("LLM tarjima ishlamadi, Azure/Google zaxirasiga o'tildi")

    return translate(texts, target, slots), [None] * len(texts), [None] * len(texts)


def shorten_long_lines(texts: list[str], budgets: list[float], target: str) -> list[str]:
    """TTS dan OLDIN: joyiga sig'maydigan qatorlarni ma'nosini saqlab qisqartiradi.

    Shunda ovoz "tezlatilmaydi" (tezlatilgan nutq robotga o'xshab eshitiladi), tabiiy tempda gapiradi.
    Xatoda asl matn qoladi.
    """
    over = [i for i, (t, b) in enumerate(zip(texts, budgets)) if len(t.strip()) > char_budget(b) * 1.12]
    key = cfg.get("groq_api_key")
    pref = (cfg.get("groq_llm_model") or "openai/gpt-oss-120b").strip()
    if not over or not key or pref.lower() in ("off", "none", "false", "0"):
        return texts
    lang_desc = _LANG_NAMES.get(target, target)
    sys_prompt = (
        f"You edit film dubbing lines written in {lang_desc}. Rewrite every line SHORTER so that a native speaker can say it "
        "naturally and calmly within the character limit 'max_chars' (hard limit). Keep the meaning, the emotion, the register "
        "(sen/siz) and the names; drop fillers and repetitions; do not add anything. The result must still sound like natural speech. "
        'Return strict JSON: {"lines": [{"i": <int>, "t": "<shorter text>"}]} with the same indices.'
    )
    items = [{"i": j, "max_chars": char_budget(budgets[i]), "text": texts[i]} for j, i in enumerate(over)]

    async def go():
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90)) as sess:
            last: Exception | None = None
            for model in [pref] + [m for m in GROQ_LLM_FALLBACKS if m != pref]:
                try:
                    payload = {
                        "model": model, "temperature": 0.2, "response_format": {"type": "json_object"},
                        "messages": [{"role": "system", "content": sys_prompt},
                                     {"role": "user", "content": json.dumps({"lines": items}, ensure_ascii=False)}],
                    }
                    parsed = await _groq_json(sess, key, payload)
                    arr = parsed.get("lines") if isinstance(parsed, dict) else parsed
                    return {int(x["i"]): str(x["t"]).strip() for x in arr if isinstance(x, dict) and "i" in x and "t" in x}
                except Exception as e:  # keyingi modelga o'tamiz
                    last = e
                    logging.warning("Qisqartirish (%s) xato: %s", model, str(e)[:120])
            raise last or RuntimeError("shorten failed")

    try:
        new = asyncio.run(go())
    except Exception:
        logging.warning("Qisqartirish ishlamadi, asl matn qoldi", exc_info=True)
        return texts
    out = list(texts)
    for j, i in enumerate(over):
        cand = new.get(j, "")
        if cand and len(cand) < len(texts[i]):
            out[i] = cand
    return out


def translate(texts: list[str], target: str, slots: list[float] | None = None) -> list[str]:
    """Matnlarni kontekst asosida tarjima qiladi (Groq LLM -> Azure -> Google)."""
    if not texts:
        return []
    try:
        res = _llm_translate(texts, target, slots)
        return [r or t for (r, _, _), t in zip(res, texts)]
    except Exception:
        logging.warning("LLM tarjima (Gemini/Groq) ishlamadi, Azure/Google zaxirasiga o'tildi", exc_info=True)

    return _plain_translate(texts, target)


def _plain_translate(texts: list[str], target: str) -> list[str]:
    """v6.16: Azure/Google zaxirasi — bir xil matnlar BIR marta tarjima qilinadi (dedup), chunklar parallel (tr_parallel), natija asl tartibda."""
    uniq = list(dict.fromkeys(texts))
    res = _plain_translate_unique(uniq, target)
    m = dict(zip(uniq, res))
    return [m.get(t, t) for t in texts]


def _plain_translate_unique(texts: list[str], target: str) -> list[str]:
    key = cfg.get("azure_translator_key")
    if key:
        try:
            res = _azure(texts, target, key, cfg.get("azure_translator_region") or "")
            _note_translator("Azure Translator (zaxira: Gemini/Groq ishlamadi)")
            return [r or t for r, t in zip(res, texts)]
        except Exception:
            logging.warning("Azure tarjima xatosi, Google zaxirasiga o'tildi", exc_info=True)

    from deep_translator import GoogleTranslator

    _note_translator("Google Translate (zaxira: Gemini/Groq va Azure ishlamadi — sifat past bo'lishi mumkin)")
    def one(chunk):
        tr = GoogleTranslator(source="auto", target=target)            # har oqim o'z tarjimoni (thread-xavfsiz)
        try:
            res = tr.translate_batch(chunk)
            return [r or t for r, t in zip(res, chunk)]
        except Exception:
            out = []
            for t in chunk:
                try:
                    out.append(tr.translate(t) or _google_gtx(t, target))
                except Exception:
                    try:
                        out.append(_google_gtx(t, target))
                    except Exception:
                        out.append(t)
            return out
    chunks = [texts[i:i + 30] for i in range(0, len(texts), 30)]
    par = max(1, min(4, _int_setting("tr_parallel", 3)))
    if par == 1 or len(chunks) == 1:
        return [x for c in chunks for x in one(c)]
    with ThreadPoolExecutor(max_workers=par) as ex:
        return [x for part in ex.map(one, chunks) for x in part]


# ---------- 3. Erkak / ayol va personaj ajratish: voice_gender.py (YIN F0 + moslashuvchan chegara + personaj ovozlari) ----------
from voice_gender import analyze_speaker, assign_speakers, limit_speakers  # noqa: E402


def analyze_gender(pcm: array, start: float, end: float) -> tuple[str | None, float | None, bool]:
    g, med, conf, _ = analyze_speaker(pcm, start, end)
    return g, med, conf


def detect_gender(pcm: array, start: float, end: float, fallback: str) -> str:
    g, _, _, _ = analyze_speaker(pcm, start, end)
    return g or fallback


def resolve_genders(
    hints: list[tuple[str | None, float | None, bool]],
    llm_genders: list[str | None],
) -> list[str]:
    """Orqaga moslik uchun."""
    padded = [(ag, hz, conf, 0.0) for ag, hz, conf in hints]
    genders, _, _ = assign_speakers(padded, llm_genders, [None] * len(hints))
    return genders


# ---------- 4. Ovoz klonlash (ElevenLabs eleven_v3) va ko'p-ovozli Edge-TTS ----------
def _extract_speaker_sample(
    video: str,
    segments: list[tuple[float, float, str]],
    indices: list[int],
    hints: list[tuple[str | None, float | None, bool, float]],
    out_mp3: Path,
    v_start: float = 0.0,
) -> bool:
    """Personajning eng toza nutq bo'laklaridan 6..22 soniyalik klonlash namunasini yig'adi."""
    ranked = sorted(
        [i for i in indices if (segments[i][1] - segments[i][0]) >= 0.45],
        key=lambda i: (hints[i][3], segments[i][1] - segments[i][0]),
        reverse=True,
    )
    if not ranked:
        ranked = list(indices)

    chosen: list[tuple[float, float]] = []
    total = 0.0
    for i in ranked:
        s, e, _ = segments[i]
        dur = e - s
        if dur < 0.25:
            continue
        chosen.append((s, e))
        total += dur
        if total >= 20.0:
            break
    if total < 2.2:
        return False

    chosen.sort()
    parts = []
    labels = []
    for k, (s, e) in enumerate(chosen):
        st = max(0.0, v_start + s)
        en = max(st + 0.2, v_start + e)
        parts.append(f"[0:a]atrim=start={st:.3f}:end={en:.3f},asetpts=PTS-STARTPTS[c{k}]")
        labels.append(f"[c{k}]")
    fc_clean = (
        ";".join(parts) + ";"
        + "".join(labels)
        + f"concat=n={len(chosen)}:v=0:a=1,aformat=sample_rates=44100:channel_layouts=stereo,"
        "pan=mono|c0=0.5*c0+0.5*c1,highpass=f=85,afftdn=nf=-25,loudnorm=I=-16:TP=-1.5:LRA=11[out]"
    )
    fc_simple = (
        ";".join(parts) + ";"
        + "".join(labels)
        + f"concat=n={len(chosen)}:v=0:a=1,aformat=sample_rates=44100:channel_layouts=stereo,"
        "pan=mono|c0=0.5*c0+0.5*c1,highpass=f=85[out]"
    )
    for fc in (fc_clean, fc_simple):
        try:
            run([
                "ffmpeg", "-y", "-i", video, "-filter_complex", fc,
                "-map", "[out]", "-ar", "44100", "-c:a", "libmp3lame", "-b:a", "192k", str(out_mp3),
            ])
            if out_mp3.exists() and out_mp3.stat().st_size > 4000:
                return True
        except Exception:
            logging.warning("Personaj namunasi ajratilmadi (%s), sodda filtr sinab ko'riladi", out_mp3.name)
    return False


async def check_elevenlabs_key(api_key: str) -> dict:
    """ElevenLabs API kaliti va tarif imkoniyatlarini tekshiradi."""
    key = (api_key or "").strip().strip("'\"")
    if not key:
        return {"ok": False, "error": "Kalit bo'sh"}
    try:
        async with aiohttp.ClientSession(
            headers={"xi-api-key": key},
            timeout=aiohttp.ClientTimeout(total=15),
        ) as session:
            async with session.get(f"{ELEVENLABS_BASE}/user/subscription") as r:
                if r.status == 200:
                    d = await r.json()
                    limit = int(d.get("character_limit") or 0)
                    used = int(d.get("character_count") or 0)
                    return {
                        "ok": True,
                        "tier": str(d.get("tier") or "unknown"),
                        "remaining": max(0, limit - used),
                        "limit": limit,
                        "can_clone": bool(d.get("can_use_instant_voice_cloning", False)),
                        "voice_slots": int(d.get("voice_limit") or 0),
                    }
                # Scoped kalitda user_read bo'lmasa, /voices orqali tekshiramiz
                err_txt = (await r.text())[:180]
                if r.status in (401, 403):
                    async with session.get(f"{ELEVENLABS_BASE}/voices") as vr:
                        if vr.status == 200:
                            return {"ok": True, "tier": "scoped", "remaining": -1, "can_clone": True, "voice_slots": 0}
                return {"ok": False, "status": r.status, "error": err_txt}
    except Exception as e:
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}


async def describe_elevenlabs_voices(api_key: str, ids: list[str]) -> list[str]:
    """Admin kiritgan voice_id larni tekshiradi: nomi, jinsi yoki xato (qatorlar ro'yxati)."""
    key = (api_key or "").strip().strip("'\"")
    if not key:
        return ["⚠️ ElevenLabs kaliti kiritilmagan: ovozlar tekshirilmadi."]
    lines: list[str] = []
    try:
        async with aiohttp.ClientSession(headers={"xi-api-key": key}, timeout=aiohttp.ClientTimeout(total=15)) as session:
            for vid in ids[:12]:
                try:
                    async with session.get(f"{ELEVENLABS_BASE}/voices/{vid}") as r:
                        if r.status == 200:
                            d = await r.json()
                            g = (d.get("labels") or {}).get("gender") or "?"
                            lines.append(f"✅ {d.get('name') or vid} ({g})")
                        elif r.status == 404:
                            lines.append(f"❌ {vid}: topilmadi (avval ElevenLabs'da 'My Voices'ga qo'shing)")
                        else:
                            lines.append(f"⚠️ {vid}: HTTP {r.status}")
                except Exception as e:
                    lines.append(f"⚠️ {vid}: {type(e).__name__}")
    except Exception as e:
        lines.append(f"⚠️ {type(e).__name__}: {e}")
    return lines


async def _cleanup_dubzo_voices(session: aiohttp.ClientSession) -> int:
    """Oldingi sessiyalardan qolgan vaqtinchalik dubzo_* ovozlarni tozalaydi."""
    removed = 0
    try:
        async with session.get(f"{ELEVENLABS_BASE}/voices") as r:
            if r.status != 200:
                return 0
            voices = (await r.json()).get("voices") or []
        for v in voices:
            name = str(v.get("name") or "")
            vid = v.get("voice_id")
            if vid and name.startswith("dubzo_"):
                async with session.delete(f"{ELEVENLABS_BASE}/voices/{vid}"):
                    removed += 1
    except Exception:
        pass
    return removed


async def _pick_account_voices(
    session: aiohttp.ClientSession,
    grouped: dict[str, list[int]],
    genders: list[str],
) -> dict[str, str]:
    """Klonlash mumkin bo'lmaganda (masalan Free tarif), hisobdagi tayyor ovozlardan jinsga mosini tanlaydi."""
    try:
        async with session.get(f"{ELEVENLABS_BASE}/voices") as r:
            if r.status != 200:
                return {}
            voices = (await r.json()).get("voices") or []
    except Exception:
        return {}

    male_names = {
        "adam", "antoni", "arnold", "bill", "brian", "callum", "charlie", "chris", "clyde",
        "daniel", "dave", "drew", "eric", "ethan", "fin", "george", "harry", "james",
        "jeremy", "josh", "liam", "marcus", "michael", "patrick", "paul", "roger", "sam",
        "thomas", "will",
    }
    female_names = {
        "alice", "aria", "bella", "charlotte", "domi", "dorothy", "elli", "emily", "freya",
        "gigi", "glinda", "grace", "jessica", "laura", "lily", "matilda", "mimi", "nicole",
        "rachel", "river", "sarah", "serena",
    }
    pools: dict[str, list[str]] = {"male": [], "female": [], "any": []}
    for v in voices:
        vid = v.get("voice_id")
        vname = str(v.get("name") or "")
        if not vid or vname.startswith("dubzo_"):
            continue
        labels = v.get("labels") or {}
        g = str(labels.get("gender") or "").strip().lower()
        if g in ("male", "man", "m"):
            pools["male"].append(vid)
        elif g in ("female", "woman", "f"):
            pools["female"].append(vid)
        else:
            first_tok = vname.strip().lower().split()[0] if vname.strip() else ""
            if first_tok in male_names:
                pools["male"].append(vid)
            elif first_tok in female_names:
                pools["female"].append(vid)
        pools["any"].append(vid)

    if not pools["any"]:
        return {}

    out: dict[str, str] = {}
    used_idx = {"male": 0, "female": 0}
    for spk_id, idxs in grouped.items():
        g = genders[idxs[0]]
        pool = pools.get(g) or pools["any"]
        out[spk_id] = pool[used_idx[g] % len(pool)]
        used_idx[g] += 1
    return out


async def _elevenlabs_tts_all(
    video: str,
    segments: list[tuple[float, float, str]],
    texts: list[str],
    genders: list[str],
    speakers: list[str],
    spk_hz: dict[str, float],
    hints: list[tuple[str | None, float | None, bool, float]],
    target: str,
    wd: Path,
    v_start: float = 0.0,
) -> list[Path | None]:
    """ElevenLabs Instant Voice Cloning + eleven_v3 orqali har bir personajni o'z ovozida gapirtiradi."""
    api_key = (cfg.get("elevenlabs_api_key") or "").strip().strip("'\"")
    model_id = (cfg.get("elevenlabs_model") or "eleven_v3").strip()
    if not api_key:
        return [None] * len(texts)

    # Eng ko'p gapirgan 8 ta asosiy personajni olamiz, qolganlarini o'xshash jinsdagi asosiyga biriktiramiz
    by_spk: dict[str, list[int]] = {}
    for i, s in enumerate(speakers):
        by_spk.setdefault(s, []).append(i)
    top_spks = sorted(by_spk.keys(), key=lambda s: sum(segments[i][1] - segments[i][0] for i in by_spk[s]), reverse=True)[
        :max(1, cfg.get_int("max_speakers", 6))]
    spk_map = dict(zip(speakers, speakers))
    for s in by_spk:
        if s not in top_spks:
            same_g = [t for t in top_spks if genders[by_spk[t][0]] == genders[by_spk[s][0]]]
            if same_g:
                spk_map[s] = min(same_g, key=lambda t: abs(spk_hz.get(t, 150.0) - spk_hz.get(s, 150.0)))
            else:
                spk_map[s] = top_spks[0]

    grouped: dict[str, list[int]] = {}
    for i, s in enumerate(speakers):
        grouped.setdefault(spk_map[s], []).append(i)

    created_voices: list[str] = []
    voice_for_spk: dict[str, str] = {}
    out_paths: list[Path | None] = [None] * len(texts)
    clone_allowed = (cfg.get("el_clone") or "1").strip().lower() not in ("0", "off", "false", "no")
    cleaned_stale = False

    # Admin tanlagan "cast": eng ko'p gapiradigan personajga birinchi ovoz, keyingisiga ikkinchisi va hokazo.
    # Har bir personaj alohida ovoz oladi (ovozlar tugasa - qaytadan aylanadi).
    cast = {"male": cfg.voice_ids("el_voices_male"), "female": cfg.voice_ids("el_voices_female")}
    if cast["male"] or cast["female"]:
        used = {"male": 0, "female": 0}
        order = sorted(grouped, key=lambda sp: sum(segments[i][1] - segments[i][0] for i in grouped[sp]), reverse=True)
        for sp in order:
            g = genders[grouped[sp][0]]
            pool = cast.get(g) or []
            if pool:
                voice_for_spk[sp] = pool[used[g] % len(pool)]
                used[g] += 1

    async with aiohttp.ClientSession(
        headers={"xi-api-key": api_key},
        timeout=aiohttp.ClientTimeout(total=120),
    ) as session:
        try:
            # 1. Har bir personaj ovozini klonlash
            for spk_id, idxs in grouped.items():
                if not clone_allowed:
                    break
                if spk_id in voice_for_spk:  # cast orqali ovoz berilgan
                    continue
                sample = wd / f"clone_{spk_id}.mp3"
                ok = await asyncio.to_thread(_extract_speaker_sample, video, segments, idxs, hints, sample, v_start)
                if not ok:
                    continue
                sample_bytes = sample.read_bytes()
                for try_clone in range(2):
                    form = aiohttp.FormData()
                    form.add_field("name", f"dubzo_{spk_id}")
                    form.add_field("description", f"Dubzo temporary character clone {spk_id}")
                    form.add_field("files", sample_bytes, filename=sample.name, content_type="audio/mpeg")
                    async with session.post(f"{ELEVENLABS_BASE}/voices/add", data=form) as r:
                        if r.status == 200:
                            data = await r.json()
                            vid = data.get("voice_id")
                            if vid:
                                voice_for_spk[spk_id] = vid
                                created_voices.append(vid)
                            break
                        err = (await r.text())[:220]
                        logging.warning("ElevenLabs clone xato (%s): %s", r.status, err)
                        low_err = err.lower()
                        if try_clone == 0 and not cleaned_stale and ("limit" in low_err or "maximum" in low_err or "slots" in low_err):
                            cleaned_stale = True
                            if await _cleanup_dubzo_voices(session) > 0:
                                continue
                        if r.status in (401, 402, 403) or "instant_voice_cloning" in low_err or "can_not_use" in low_err:
                            clone_allowed = False
                        break

            # Klonlash ishlamasa (masalan Free tarifda), hisobdagi tayyor ElevenLabs ovozlaridan foydalanamiz
            if len(voice_for_spk) < len(grouped):
                fallback_voices = await _pick_account_voices(session, grouped, genders)
                for spk_id, vid in fallback_voices.items():
                    voice_for_spk.setdefault(spk_id, vid)

            if not voice_for_spk:
                return out_paths

            # 2. Tanlangan/klonlangan ovozlar bilan sintez (eleven_v3 stability = 0.0 | 0.5 | 1.0)
            sem = asyncio.Semaphore(4)
            is_v3 = "v3" in model_id.lower()
            stability = 0.5 if is_v3 else 0.45

            async def synth_one(i: int):
                spk_id = spk_map[speakers[i]]
                vid = voice_for_spk.get(spk_id)
                if not vid:
                    return
                clean = normalize_tts_text(texts[i], target)
                if not any(ch.isalnum() for ch in clean):
                    return
                payload: dict = {
                    "text": clean,
                    "model_id": model_id,
                    "voice_settings": {
                        "stability": stability,
                        "similarity_boost": 0.80,
                        "style": 0.20,
                        "use_speaker_boost": True,
                    },
                }
                if is_v3 or target != "uz":
                    payload["language_code"] = target
                out_f = wd / f"tts_{i}.mp3"
                async with sem:
                    for attempt in range(2):
                        try:
                            async with session.post(f"{ELEVENLABS_BASE}/text-to-speech/{vid}", json=payload) as r:
                                if r.status == 200:
                                    out_f.write_bytes(await r.read())
                                    out_paths[i] = out_f
                                    return
                                err = (await r.text())[:220]
                                if r.status in (400, 422) and "language_code" in payload and attempt == 0:
                                    payload.pop("language_code", None)
                                    continue
                                if r.status in (401, 402, 429) or attempt == 1:
                                    logging.warning("ElevenLabs TTS xato (%s): %s", r.status, err)
                                    return
                        except Exception:
                            if attempt == 1:
                                return
                        await asyncio.sleep(0.5)

            await asyncio.gather(*[synth_one(i) for i in range(len(texts))])
        finally:
            # Vaqtinchalik klonlangan ovozlarni o'chirib tozalash (limit to'lib qolmasligi uchun)
            for vid in created_voices:
                try:
                    async with session.delete(f"{ELEVENLABS_BASE}/voices/{vid}"):
                        pass
                except Exception:
                    pass
    return out_paths


def _speaker_pitch_map(speakers: list[str], genders: list[str], spk_hz: dict[str, float]) -> dict[str, str]:
    """Edge-TTS zaxira rejimi uchun har bir personajga asl F0 ga mos alohida pitch beradi."""
    unique_m = [s for s in dict.fromkeys(speakers) if genders[speakers.index(s)] == "male"]
    unique_f = [s for s in dict.fromkeys(speakers) if genders[speakers.index(s)] == "female"]
    out: dict[str, str] = {}

    for group, base_hz, offsets in (
        (unique_m, 118.0, [0, -10, +10, -16, +16]),
        (unique_f, 205.0, [0, +10, -12, +18, -18]),
    ):
        used: list[int] = []
        for idx, s in enumerate(group):
            hz = spk_hz.get(s, base_hz)
            delta = int(round(max(-18.0, min(18.0, (hz - base_hz) * 0.45))))
            # Bir xil jinsdagi ikki personaj bir xil pitchga tushib qolmasligi uchun ajratamiz
            if any(abs(delta - u) < 6 for u in used):
                delta = offsets[idx % len(offsets)]
                while any(abs(delta - u) < 5 for u in used):
                    delta = delta + 6 if delta < 14 else delta - 12
            used.append(delta)
            out[s] = f"{delta:+d}Hz"
    return out


def _speaker_rate_offsets(speakers: list[str], genders: list[str]) -> dict[str, int]:
    """Edge-TTS da o'zbekcha faqat 2 ta ovoz bor (Sardor, Madina): personajlarni tempi bilan ham farqlaymiz."""
    offs = {"male": [0, -5, 4, -9, 8, -2], "female": [0, 4, -5, 8, -9, 2]}
    out: dict[str, int] = {}
    cnt = {"male": 0, "female": 0}
    for sp in dict.fromkeys(speakers):
        g = genders[speakers.index(sp)] if speakers.index(sp) < len(genders) else "neutral"
        if g not in offs:        # v6.18: 'neutral'/noma'lum jins (UNCERTAIN spiker) — siljishsiz; ilgari KeyError('neutral') TTSManager'ni yiqitardi
            out[sp] = 0
            continue
        out[sp] = offs[g][cnt[g] % len(offs[g])]
        cnt[g] += 1
    return out


def _combine_rate(base: str, off: int) -> str:
    try:
        v = int(base.replace("%", "").replace("+", ""))
    except ValueError:
        v = 0
    v = max(-20, min(25, v + off))
    return f"{v:+d}%"


# ---------- 5. Ovozni joyiga sig'dirish va trek yig'ish ----------
def _adaptive_rate(text: str, speech_dur: float) -> str:
    chars = sum(1 for c in text if c.isalnum())
    cps = chars / max(speech_dur, 0.45)
    if cps > 22:
        return "+10%"
    if cps > 18:
        return "+5%"
    return "+0%"


def _write_silence_wav(path: Path, dur_s: float):
    frames = max(int(dur_s * SR), 1)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        chunk = b"\x00\x00" * SR
        while frames >= SR:
            w.writeframes(chunk)
            frames -= SR
        if frames > 0:
            w.writeframes(b"\x00\x00" * frames)


FIT_SPEEDUP = 1.30       # odatiy eng katta tezlatish (undan tezi robotga o'xshaydi)
FIT_SPEEDUP_MAX = 1.55   # faqat qator juda uzun bo'lib qolganda
FIT_OVERRUN = 0.30       # slotdan oshish mumkin bo'lgan vaqt (soniya): keyingi qator biroz kechikadi, so'z kesilmaydi
FIT_OVERRUN_HARD = 1.2   # v6.9: tezlatish yetmasa ham nutq shu vaqtgacha KESILMAYDI (avval ~FIT_SPEEDUP_MAX dan keyin 17-36% kesilar edi)
CLIP_TARGET_DB = -21.0   # v6.9: faol nutq RMS maqsadi (dBFS); klip-klip baland/past sakrashlarni kamaytiradi
FIT_LOG: list = []       # har klip uchun tezlatish/oshish/kesilish yozuvi (diagnostika: fit_report())


def fit_clip(mp3: Path | None, speech_dur: float, max_slot: float, wd: Path, i: int) -> Path:
    """Chidamli o'ram: bitta buzuq TTS fayli butun dublyaj ishini yiqitmasin.
    Tartib: asosiy moslashtirish -> (xato bo'lsa) oddiy WAV ga o'tkazib slotga kesish -> (u ham xato bo'lsa) qisqa jimlik."""
    out = wd / f"clip_{i}.wav"
    try:
        res = _fit_clip_impl(mp3, speech_dur, max_slot, wd, i)
        if res.exists() and res.stat().st_size > 44:
            return res
        raise RuntimeError("fit_clip bo'sh natija berdi")
    except Exception as e:  # noqa: BLE001 (subprocess xatosi, buzuq fayl, ffmpeg filtri yo'q va h.k.)
        logging.warning("fit_clip(%s) xato, oddiy rejimga o'tildi: %s", i, type(e).__name__)
    try:
        if mp3 is not None and mp3.exists() and mp3.stat().st_size > 0:
            run(["ffmpeg", "-y", "-i", str(mp3), "-ar", str(SR), "-ac", "1", "-t", f"{max(max_slot, 0.25):.3f}", str(out)])
            if out.exists() and out.stat().st_size > 44:
                return out
    except Exception as e:  # noqa: BLE001
        logging.warning("fit_clip(%s) oddiy rejim ham xato: %s", i, type(e).__name__)
    _write_silence_wav(out, 0.12)
    return out


def _fit_clip_impl(mp3: Path | None, speech_dur: float, max_slot: float, wd: Path, i: int) -> Path:
    """TTS bosh/oxiridagi jimlikni kesib, faqat slotdan oshganda tezlashtiradi."""
    out = wd / f"clip_{i}.wav"
    if mp3 is None or not mp3.exists() or mp3.stat().st_size == 0:
        _write_silence_wav(out, 0.12)
        return out
    trimmed = wd / f"trim_{i}.wav"
    trim_f = (
        "silenceremove=start_periods=1:start_silence=0.02:start_threshold=-45dB,"
        "areverse,silenceremove=start_periods=1:start_silence=0.02:start_threshold=-45dB,areverse"
    )
    run(["ffmpeg", "-y", "-i", str(mp3), "-ar", str(SR), "-ac", "1", "-af", trim_f, str(trimmed)])
    src = trimmed if trimmed.exists() and probe_duration(str(trimmed)) > 0.08 else mp3
    dur = probe_duration(str(src))
    hard_limit = max(max_slot, 0.25)
    soft_limit = hard_limit + FIT_OVERRUN  # keyingi qatordan oldin biroz "nafas" (so'z kesilmaydi)

    if dur <= hard_limit:
        factor, limit = 1.0, hard_limit
    else:
        factor = min(dur / hard_limit, FIT_SPEEDUP)       # odatiy: ko'pi bilan 1.3x
        if dur / factor > soft_limit:
            factor = min(dur / soft_limit, FIT_SPEEDUP_MAX)  # favqulodda holat
        limit = soft_limit
    cut_pct = 0.0
    if dur / factor > limit:
        # v6.9: tezlatish chegarasiga yetdik. Nutqni kesmaymiz: oshishga ruxsat (keyingi klip build_track'da siljiydi), faqat juda uzun bo'lsa kesiladi.
        extended = min(dur / factor + 0.05, hard_limit + FIT_OVERRUN_HARD)
        if extended > limit:
            limit = extended
        if dur / factor > limit:
            cut_pct = round(100 * (1 - limit * factor / dur), 1)
    FIT_LOG.append({"i": i, "dur": round(dur, 2), "slot": round(hard_limit, 2), "factor": round(factor, 2),
                    "over_s": round(max(0.0, min(dur / factor, limit) - hard_limit), 2), "cut_pct": cut_pct})
    del FIT_LOG[:-500]
    fade_out = ""
    eff_dur = min(dur / factor, limit)
    if eff_dur > 0.08:
        fd = 0.12 if cut_pct else 0.03          # kesilgan bo'lsa yumshoqroq so'ndirish ("tiq" o'rniga)
        fade_out = f"afade=t=out:st={max(eff_dur - fd, 0):.3f}:d={fd}"
    fade_in = "afade=t=in:d=0.008"            # klip boshidagi "tiq" (click) ni yo'qotadi

    def render(stretch: str) -> None:
        filters = ([stretch] if stretch else []) + [fade_in] + ([fade_out] if fade_out else [])
        run(["ffmpeg", "-y", "-i", str(src), "-ar", str(SR), "-ac", "1", "-filter:a", ",".join(filters),
             "-t", f"{limit:.3f}", str(out)])

    try:
        return _render_stretch(render, factor, out)
    finally:
        _normalize_clip(out)


def _normalize_clip(path: Path) -> None:
    """Klip faol nutq RMS ni CLIP_TARGET_DB ga yaqinlashtiradi (±6 dB, cho'qqi ≤0.89). Xatoda klip o'zgarmaydi. clip_norm=0 — o'chiq."""
    if cfg.get("clip_norm") == "0":
        return
    try:
        import numpy as np
        with wave.open(str(path), "rb") as r:
            if r.getsampwidth() != 2 or r.getnchannels() != 1:
                return
            params = r.getparams()
            x = np.frombuffer(r.readframes(r.getnframes()), dtype="<i2").astype(np.float64) / 32768.0
        fr = 480
        n = len(x) // fr
        if n < 6:
            return
        e = np.sqrt(np.mean(x[:n * fr].reshape(n, fr) ** 2, axis=1))
        act = e > 10 ** (-45 / 20)
        if act.sum() < 5:
            return
        cur = 20 * np.log10(np.sqrt(np.mean(e[act] ** 2)) + 1e-9)
        peak = float(np.max(np.abs(x)))
        gain = max(-6.0, min(6.0, CLIP_TARGET_DB - cur))
        if peak > 0:
            gain = min(gain, 20 * np.log10(0.89 / peak))
        if abs(gain) < 0.5:
            return
        y = np.clip(x * 10 ** (gain / 20), -1.0, 1.0)
        with wave.open(str(path), "wb") as w:
            w.setparams(params)
            w.writeframes((y * 32767).astype("<i2").tobytes())
    except Exception:  # noqa: BLE001
        logging.warning("klip balandligi me'yorlanmadi", exc_info=True)


def fit_report() -> dict:
    """So'nggi klip moslashtirish statistikasi (admin diagnostikasi): tezlatilgan/oshgan/kesilgan klip soni."""
    rows = list(FIT_LOG)
    return {"clips": len(rows), "sped_up": sum(r["factor"] > 1.03 for r in rows), "over_slot": sum(r["over_s"] > 0.05 for r in rows),
            "cut": sum(r["cut_pct"] > 0 for r in rows), "max_factor": max((r["factor"] for r in rows), default=1.0),
            "max_over_s": max((r["over_s"] for r in rows), default=0.0)}


def _render_stretch(render, factor, out):
    if factor > 1.03:
        # rubberband formantni saqlaydi. v6.9 audit: titrash (flutter) bo'yicha atempo bilan farqi O'LCHANMADI (median nisbat ~1.0, n=10); yo'q bo'lsa atempo
        if _has_rubberband():
            try:
                render(f"rubberband=tempo={factor:.4f}:formant=preserved:transients=smooth")
                return out
            except Exception:
                logging.warning("rubberband ishlamadi, atempo'ga o'tildi", exc_info=True)
        render(tempo_filter(factor))
    else:
        render("")
    return out


_RB: bool | None = None


def _has_rubberband() -> bool:
    global _RB
    if _RB is None:
        try:
            r = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20)
            _RB = "rubberband" in r.stdout
        except Exception:
            _RB = False
    return _RB


def _write_silence(w: wave.Wave_write, frames: int):
    chunk = b"\x00\x00" * SR
    while frames >= SR:
        w.writeframes(chunk)
        frames -= SR
    if frames > 0:
        w.writeframes(b"\x00\x00" * frames)


def build_track(starts: list[float], clips: list[Path], total_s: float, out: str):
    """Qismlarni aniq vaqt kodiga qo'yadi, orasini jimlik bilan to'ldiradi."""
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        cursor = 0
        for s, p in zip(starts, clips):
            start = max(int(round(s * SR)), cursor)
            if start > cursor:
                _write_silence(w, start - cursor)
            with wave.open(str(p), "rb") as r:
                data = r.readframes(r.getnframes())
            w.writeframes(data)
            cursor = start + len(data) // 2
        total = int(round((total_s + 0.1) * SR))
        if total > cursor:
            _write_silence(w, total - cursor)


LAST_MIX: dict = {}          # v6.22: oxirgi mux qaysi fon usulini ishlatgani (stem|gate|keep)


def _demucs_stem(video: str, wd: Path) -> str | None:
    use_demucs = os.getenv("USE_DEMUCS")
    if use_demucs == "1" or (use_demucs != "0" and importlib.util.find_spec("demucs") is not None):
        try:
            full = str(wd / "full_orig.wav")
            run(["ffmpeg", "-y", "-i", video, "-vn", "-ac", "2", "-ar", "44100", full])
            run(["python", "-m", "demucs", "--two-stems=vocals", "-o", str(wd / "sep"), full])
            return str(next((wd / "sep").rglob("no_vocals.wav")))
        except Exception:
            logging.warning("Demucs ishlamadi, FFmpeg vokal ajratishga o'tildi", exc_info=True)
    return None


def _segment_clips(video: str, segments, speakers, per_speaker: int = 5, cap: int = 24, max_len: float = 4.0) -> dict[str, bytes]:
    """Gemini audio tekshiruvi uchun bo'laklar: har personajdan eng uzun `per_speaker` ta, qolgan joy umumiy eng uzunlar bilan
    to'ladi (jami `cap` tagacha). Kalit — bo'lak indeksi (satr). 16 kHz mono WAV."""
    cand = [(i, st, min(en - st, max_len)) for i, ((st, en, _), spk) in enumerate(zip(segments, speakers)) if spk and en - st >= 0.9]
    picked: dict[int, tuple[float, float]] = {}
    by: dict[str, list] = {}
    for i, st, d in cand:
        by.setdefault(speakers[i], []).append((d, i, st))
    for items in by.values():
        for d, i, st in sorted(items, reverse=True)[:per_speaker]:
            picked[i] = (st, d)
    for i, st, d in sorted(cand, key=lambda x: -x[2]):
        if len(picked) >= cap:
            break
        picked.setdefault(i, (st, d))
    if len(picked) > cap:                       # personajlar ko'p bo'lsa: eng uzunlari
        picked = dict(sorted(picked.items(), key=lambda kv: -kv[1][1])[:cap])

    def cut(item):
        i, (st, d) = item
        r = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{st:.2f}", "-t", f"{d:.2f}", "-i", video, "-vn",
                            "-ac", "1", "-ar", "16000", "-f", "wav", "-"], capture_output=True, timeout=60)
        return str(i), (r.stdout if r.returncode == 0 and len(r.stdout) > 4000 else b"")

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as ex:
        return {k: v for k, v in ex.map(cut, picked.items()) if v}


def _prefetch_gender_votes(video, segments, pjob=None):
    """v6.19: Gemini AUDIO jins ovozlari tarjima bilan PARALLEL olinadi (bo'laklar tanlovi spikerga bog'liq emas: <=100 bo'lakda barchasi olinadi)."""
    import geminitr
    import perf
    perf.adopt(pjob)
    clips = _segment_clips(video, segments, ["S"] * len(segments))
    votes_raw = geminitr.segment_gender_run(clips, env_get=lambda k: cfg.get(k) or "", secret_get=cfg.secret) if clips else {}
    return len(clips), votes_raw


def _gemini_gender_pass(video, segments, genders, speakers, spk_hz, hints, llm_genders, speech_durs, on_stage=None, prefetched=None):
    """Jinsni 3 dalil bo'yicha qayta hal qiladi: Gemini AUDIO (har bir bo'lak) + F0 akustikasi + tarjimon matni.
    Bir personaj ichida ikkala jins eshitilsa, ularni ajratadi. Har qanday xatoda mavjud natija o'zgarmaydi."""
    if (cfg.get("gemini_gender") or "1").lower() in ("0", "off", "false", "no"):
        return genders, speakers, spk_hz
    if not cfg.secret("GEMINI_API_KEY_1"):
        return genders, speakers, spk_hz
    try:
        import geminitr
        from voice_gender import DEFAULT_T, adaptive_threshold, fuse_segments
        if prefetched is not None:
            _n_clips, votes_raw = prefetched.result(timeout=max(cfg.get_int("gemini_voice_deadline_s", 60), 10) + 30)
            clips = range(_n_clips)
        else:
            clips = _segment_clips(video, segments, speakers)
            votes_raw = geminitr.segment_gender_run(clips, env_get=lambda k: cfg.get(k) or "", secret_get=cfg.secret) if clips else {}
        votes = {int(k): v for k, v in votes_raw.items()}
        T = adaptive_threshold([h[1] for h in hints if h[1] and h[2]]) or DEFAULT_T
        new_g, new_s, new_hz, rep = fuse_segments(genders, speakers, spk_hz, votes, speech_durs, [h[1] for h in hints],
                                                  llm_genders, T)
        changed = [k for k, v in rep.items() if v["split"]] + [s for s in rep if new_g[speakers.index(s)] != genders[speakers.index(s)]]
        logging.info("Jins tekshiruvi: %d/%d bo'lak ovozi olindi; natija %s; o'zgargan/ajratilgan: %s",
                     len(votes), len(clips), rep, sorted(set(changed)))
        return new_g, new_s, new_hz
    except Exception as e:
        logging.warning("Gemini jins tekshiruvi ishlamadi (mavjud natija qoldi): %s: %s", type(e).__name__, str(e)[:150])
        return genders, speakers, spk_hz


def _bg_level() -> float:
    """Admin: /set bg_level 0.6 (0.1-1.5). Fon (asl musiqa/effekt) balandligi."""
    try:
        return min(max(float(cfg.get("bg_level") or 0.6), 0.1), 1.5)
    except ValueError:
        return 0.6


def mux(
    video: str,
    track: str,
    out_path: str,
    mode: str,
    orig_audio: bool | None = None,
    v_start: float = 0.0,
    has_stereo_side: bool = True,
    side_ratio: float = 0.25,
    wd: Path | None = None,
    gate_windows: list | None = None,
    total_s: float = 0.0,
    a_start: float | None = None,
    gate_boost: bool = False,
):
    """Dublyaj treki va vokalsiz fon ovozini videoga yig'adi. v6.17 vaqt chizig'i qoidasi (original video — yagona reference):
    * T=0 — birinchi video kadr (PTS=v_start). Dublyaj treki, STT vaqtlari va asl audio (align_filter bilan) T-vaqtda.
    * `-itsoffset` ISHLATILMAYDI (filtr grafida u amix/aresample'da yo'qolib, audio v_start gacha siljib qolardi) — o'rniga yakuniy
      `adelay=v_start` bilan audio aniq video PTS'ida boshlanadi.
    * `-shortest` va `-t` ISHLATILMAYDI: audio `apad+atrim` bilan aniq (v_start+total_s) uzunlikda; video oqimi nusxalanadi (kesilmaydi).
    v6.12: gate_windows (faqat DUBLYAJ qilingan segmentlar) — asl nutq polosasi shu oynalarda bostiriladi (mixer.make_gated_bg)."""
    import mixer
    if orig_audio is None or a_start is None:
        m = probe_media(video)
        if orig_audio is None:
            orig_audio, v_start, has_stereo_side = m["has_a"], m["v_start"], m["channels"] >= 2
        if a_start is None:
            a_start = m["a_start"]
    total = total_s if total_s and total_s > 0 else probe_duration(video)
    try:                                    # video oqimining HAQIQIY uzunligi (paket PTS): mkv/VFR da format.duration video oqimidan uzun bo'lishi mumkin
        import finalcheck
        _vi = finalcheck.stream_info(video).get("v")
        if _vi and _vi["dur"] > 0.5:
            total = _vi["dur"]
    except Exception:  # noqa: BLE001
        pass
    v0 = v_start if v_start > 0.015 else 0.0
    end_t = v0 + total
    align = mixer.align_filter(a_start or 0.0, v_start or 0.0)

    # v6.17: filtr grafiga FAQAT WAV kirishlar beriladi (ularning vaqti 0 dan boshlanadi) — videoning start_time/ts_offset ta'siri yo'q.
    # Videoning o'zi `-copyts` bilan nusxalanadi (PTS o'zgarmaydi), audio esa aniq `adelay=v_start` bilan video PTS'iga qo'yiladi.
    bg_stem, stem_aligned, orig_wav = None, False, None
    if mode == "bg" and orig_audio and wd is not None:
        bg_stem = _demucs_stem(video, wd)
        if bg_stem is None and gate_windows:
            try:
                _db = float(cfg.get("speech_gate_db") or -30)
            except ValueError:
                _db = -30.0
            try:
                _hi = float(cfg.get("speech_gate_hi_db") or -18)
            except ValueError:
                _hi = -18.0
            if gate_boost:                       # v6.22: yakuniy tekshiruv asl nutq qolganini topdi -> chuqurroq (-45 dB), keng polosali darvoza bilan qayta miks
                _db, _hi = min(_db, -45.0), -30.0
            bg_stem = mixer.make_gated_bg(video, gate_windows, str(Path(wd) / "gated_bg.wav"), Path(wd), total, db=_db, align=align, hi_db=_hi,
                                          refine=(cfg.get("speech_gate_refine") or "1") != "0", wideband=gate_boost)
            stem_aligned = bg_stem is not None
            LAST_MIX["bg"] = "gate" if bg_stem else "keep"
        else:
            LAST_MIX["bg"] = "stem"
        if bg_stem is None and LAST_MIX.get("bg") == "keep":
            logging.warning("nutq darvozasi qurilmadi: ZAXIRA 'keep' yo'li — asl nutq fon darajasida QOLADI (yakuniy tekshiruv buni o'lchaydi)")
        if bg_stem is None:
            orig_wav = str(Path(wd) / "orig_T.wav")
            run(["ffmpeg", "-y", "-i", video, "-vn", "-af", f"{align}aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo",
                 "-t", f"{total + 0.1:.3f}", "-c:a", "pcm_s16le", orig_wav])
    inputs = ["-copyts", "-i", video, "-i", track] + (["-i", bg_stem or orig_wav] if (bg_stem or orig_wav) else [])

    tail_pad = f"adelay={int(round(v0 * 1000))}:all=1," if v0 > 0 else ""
    tail_pad += f"apad=whole_dur={end_t:.3f},atrim=end={end_t:.3f},asetpts=N/SR/TB"
    base = ["ffmpeg", "-y"] + inputs
    tail = ["-c:v", "copy", "-c:a", "aac", "-b:a", "128k"]
    if v0 <= 0:
        tail += ["-avoid_negative_ts", "make_zero"]
    if out_path.lower().endswith(".mp4"):
        tail += ["-movflags", "+faststart"]
    tail.append(out_path)

    if mode == "bg" and orig_audio and (bg_stem or orig_wav):
        if bg_stem:
            stem_pre = "" if stem_aligned else align
            fc = (
                "[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,volume=1.25,asplit=2[dub][sc];"
                f"[2:a]{stem_pre}aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,volume={min(1.5, _bg_level() * 1.4):.2f}[bg_in];"
                "[bg_in][sc]sidechaincompress=threshold=0.03:ratio=3:attack=40:release=350:makeup=1[bg];"
                "[bg][dub]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,alimiter=limit=0.95:level=0[a0]"
            )
        else:
            fc = build_vocal_remove_filter(
                dub_in=1,
                orig_in=2,
                has_stereo_side=has_stereo_side,
                side_ratio=side_ratio,
                bg_level=_bg_level(),
                method=(cfg.get("bg_method") or "keep"),
            ).replace("[a]", "[a0]")
        fc += f";[a0]{tail_pad}[a]"
        run(base + ["-filter_complex", fc, "-map", "0:v:0", "-map", "[a]"] + tail)
    else:
        fc = ("[1:a]aresample=48000,aformat=sample_rates=48000:channel_layouts=stereo,volume=1.25,alimiter=limit=0.95:level=0[a0];"
              f"[a0]{tail_pad}[a]")
        run(base + ["-filter_complex", fc, "-map", "0:v:0", "-map", "[a]"] + tail)


# ---------- Asosiy ----------
def _dub_impl(
    video: str,
    out_path: str,
    target: str,
    mode: str,
    workdir: str,
    on_stage: Callable[[str], None] | None = None,
    voice_scope: str = "",
    episode: int = 0,
    job_id: int = 0,
) -> str:
    """Bulut dublyaj konveyerini ishga tushiradi. voice_scope: personaj ovozlari doimiy saqlanadigan doira (masalan series:12).
    v6.12/v6.13: har segment daftarda (dialogue.Ledger) hisobga olinadi; barcha dialoglar hisobga olinmaguncha video TAYYOR emas."""
    if target not in VOICES:
        raise ValueError(f"Qo'llab-quvvatlanmaydigan til: {target}")
    try:
        import glossary
        glossary.scope_var.set(voice_scope or "")
    except Exception:  # noqa: BLE001
        pass
    if not stt_available():
        raise RuntimeError("GROQ_API_KEY kiritilmagan (.env yoki /set groq_api_key ...)")
    _t_all = time.perf_counter()
    _T: dict = {}
    media = probe_media(video)
    total_s = media["dur"]
    wd = Path(workdir)
    wd.mkdir(parents=True, exist_ok=True)
    video_src, media_src, no_audio = video, media, False
    if not media["has_a"]:
        # v6.16: ovozsiz video — subtitr (ichki/OCR) bo'lishi mumkin; shu holda jim audio trekli nusxa bilan davom etiladi (video oqimi nusxalanadi)
        if (cfg.get("sub_mode") or "fallback").lower() == "off":
            raise RuntimeError("Videoda ovoz treki topilmadi")
        _sil = str(wd / "silent_src.mp4")
        run(["ffmpeg", "-y", "-i", video, "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo", "-map", "0:v:0", "-map", "1:a:0",
             "-c:v", "copy", "-c:a", "aac", "-b:a", "32k", "-t", f"{total_s:.3f}", _sil])
        video, no_audio = _sil, True
        media = probe_media(video)
    mp3 = str(wd / "a.mp3")
    pcm, has_stereo_side, side_ratio = extract_audio(
        video, mp3, wd / "p8k.raw",
        v_start=media["v_start"], a_start=media["a_start"], channels=media["channels"],
    )

    perf.mark("stt")
    if on_stage:
        on_stage("stt")
    import stagecache
    _ck = stagecache.file_key(mp3)
    _use_ck = cfg.get("stage_checkpoints") != "0"
    import dialogue
    import dubflow
    import mixer
    import videoprofile
    _pk = videoprofile.digest(pcm)
    video_id = "v" + _pk[:20]
    _stt_meta: dict = {}

    def _do_stt():
        if (cfg.get("stt_robust") or "1") == "0":
            return [list(s) for s in transcribe(mp3)]
        import numpy as np
        from audiodiag import vad_segments
        x = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        n_cut = [0]
        _cut_lock = threading.Lock()

        def _cut(a, b):
            with _cut_lock:
                n_cut[0] += 1
                _n = n_cut[0]
            out = wd / f"gap_{_n}.mp3"
            try:
                run(["ffmpeg", "-y", "-ss", f"{a:.3f}", "-t", f"{max(b - a, 0.3):.3f}", "-i", mp3, "-ac", "1", "-ar", "16000", "-b:a", "48k", str(out)])
                return str(out) if out.exists() and out.stat().st_size > 500 else None
            except Exception:  # noqa: BLE001
                return None
        segs_, meta_ = dialogue.robust_transcribe(mp3, transcribe, lambda: vad_segments(x, 8000, min_len=0.6, max_len=25.0, gap=0.4), _cut,
                                                  retries=cfg.get_int("stt_retries", 3), workers=max(1, min(6, cfg.get_int("stt_workers", 4))))
        _stt_meta.update(meta_)
        return [list(s) for s in segs_]

    _t0 = time.perf_counter()
    if no_audio:
        _raw, _hit = [], False                       # jim sun'iy audio: STT chaqirilmaydi (hallutsinatsiya xavfi + bekor API sarfi)
    else:
        _raw, _hit = stagecache.cached("stt", _ck, _do_stt, _use_ck, accept=lambda r: bool(r))
    _T["stt"] = round(time.perf_counter() - _t0, 3)
    segments = [(float(a), float(b), str(t)) for a, b, t in _raw]
    if _hit:
        logging.info("STT bosqichi checkpoint'dan tiklandi (API chaqirilmadi)")
    perf.mark("subs")
    # v6.16: subtitr zaxirasi (ichki subtitr -> OCR). STT yetarli bo'lsa va sub_mode=fallback: hech narsa o'zgarmaydi (faqat vaqt o'lchanadi)
    _fused, _sub_meta = None, {}
    _t0 = time.perf_counter()
    try:
        import numpy as _np
        import subflow
        from audiodiag import vad_segments as _vad

        def _lang_of(t):
            try:
                import langs
                r_ = langs.detect(t)
                return r_.code if r_.conf >= 0.6 else ""
            except Exception:  # noqa: BLE001
                return ""
        _vad_w = [] if no_audio else _vad(_np.frombuffer(pcm, dtype=_np.int16).astype(_np.float32) / 32768.0, 8000, min_len=0.6, max_len=25.0, gap=0.4)
        segments, _fused, _sub_meta = subflow.run(video_src, wd, media_src["v_start"], segments, _vad_w, target, cfg.get, lang_of=_lang_of, no_audio=no_audio)
    except Exception:  # noqa: BLE001
        logging.warning("subtitr zaxirasi ishlamadi — STT natijasi bilan davom etiladi", exc_info=True)
    _T["subs"] = round(time.perf_counter() - _t0, 3)
    if _sub_meta.get("engaged"):
        logging.info("subtitr zaxirasi ishladi: %s", {k: _sub_meta.get(k) for k in ("reason", "selected_stream", "ocr", "fusion")})
    if not segments:
        raise RuntimeError("Nutq ham, subtitr ham topilmadi" if _sub_meta.get("mode") not in (None, "off") and (no_audio or _sub_meta.get("stt_insufficient")) else "Nutq topilmadi")
    dubflow.save_transcript(video_id, _raw, _stt_meta, wd)
    try:
        import subflow
        _lh = subflow.lang_hints(_fused, cfg.get)
    except Exception:  # noqa: BLE001
        _lh = {}
    ledger = dialogue.Ledger(segments, hints=_lh, allowed_langs=(cfg.get("src_langs") or "auto"))
    try:
        import subflow
        subflow.apply_to_ledger(ledger, _fused, _lh, (cfg.get("src_langs") or "auto"))
    except Exception:  # noqa: BLE001
        logging.warning("manba holati yozilmadi", exc_info=True)
    ledger.meta["subs"] = _sub_meta
    ledger.meta["stt"] = {k: v for k, v in _stt_meta.items() if k != "raw_pass1"}
    ledger.meta["video_id"] = video_id
    dubflow.apply_language_decisions(video_id, ledger)

    speech_durs: list[float] = []
    max_slots: list[float] = []
    budgets: list[float] = []
    perf.mark("audio_profile")
    # v6.11: 1-bosqich — video audio tahlili (parallel + keshlangan). Tugamaguncha tarjima/TTS/ovoz biriktirish boshlanmaydi.
    _use_pc = (cfg.get("profile_cache") or "1") != "0"

    def _formant(_p, _s, _e):
        from voice_gender import formant_dispersion
        return formant_dispersion(_p, _s, _e)

    hints, timbres, embeds, _pinfo = videoprofile.analyze_segments(
        pcm, segments, analyze_speaker, _formant, workers=cfg.get_int("profile_workers", 1), use_cache=_use_pc, pcm_key=_pk)
    logging.info("audio tahlil (segmentlar=%d): kesh=%s ishchilar=%s %.2fs", len(segments), _pinfo["cache"], _pinfo["workers"], _pinfo["seconds"])
    for i, (s, e, _) in enumerate(segments):
        speech_durs.append(max(e - s, 0.35))
        nxt = segments[i + 1][0] if i + 1 < len(segments) else max(e + 1.5, total_s)
        max_slots.append(max(nxt - s - 0.03, 0.30))
        # tabiiy tempda gapirish uchun vaqt: asl nutq + keyingi qatorgacha bo'sh joyning bir qismi
        budgets.append(min(max_slots[-1], speech_durs[-1] * 1.35 + 0.3))

    if on_stage:
        on_stage("tr")
    perf.mark("translation")
    _t_tr = time.perf_counter()
    _gfut = None
    if (cfg.get("gender_parallel") or "1") != "0" and (cfg.get("gemini_gender") or "1").lower() not in ("0", "off", "false", "no") \
            and cfg.secret("GEMINI_API_KEY_1") and 0 < len(segments) <= 100:
        from concurrent.futures import ThreadPoolExecutor as _TPE
        _gex = _TPE(max_workers=1, thread_name_prefix="gender")
        _gfut = _gex.submit(_prefetch_gender_votes, video, segments, perf.current())
        _gex.shutdown(wait=False)
    _tls.translator = ""
    _tr_in = [t for _, _, t in segments]
    _tr, _ = stagecache.cached(
        "tr", stagecache.file_key(mp3, {"t": _tr_in, "target": target, "sd": [round(x, 2) for x in speech_durs],
                                         "h": [(h[0], round(h[1] or 0)) for h in hints]}),
        lambda: [list(x) for x in translate_with_speakers(_tr_in, target, speech_durs, hints=hints, budgets=budgets)], _use_ck,
        accept=lambda _r: (not (getattr(_tls, "translator", "") or "").startswith(("Azure", "Google", "Cloudflare m2m100"))
                           and all(dialogue.is_translated(a, b, target)[0] for a, b in zip(_tr_in, _r[0]) if dialogue.is_dialog(a))))
    texts, llm_genders, llm_speakers = _tr[0], _tr[1], _tr[2]
    texts = shorten_long_lines(texts, budgets, target)
    # v6.12: har dialog tarjimasi tekshiriladi (bo'sh / asl matn bilan bir xil / maqsad tilida emas = YAROQSIZ); faqat yaroqsizlari qayta ishlanadi
    ledger.apply_translations(texts, target)
    if cfg.get("tr_retry") != "0" and ledger.untranslated():
        def _batch(ts):
            return [r[0] for r in _llm_translate(ts, target, None)]
        _fx = dialogue.fix_translations(ledger, _batch, lambda t: translate([t], target)[0], target)
        ledger.event("translation_fix", **_fx)
        logging.info("tarjima tuzatish: %s; qolgan yaroqsiz=%d", _fx, len(ledger.untranslated()))
    texts = [s_.tr if (s_.kind == "dialog" and s_.tr_status == "ok") else texts[i] for i, s_ in enumerate(ledger.segs)]
    _T["translation"] = round(time.perf_counter() - _t_tr, 3)
    try:                                           # v6.7: bo'sh/qilinmagan/takroriy tarjimani tayyor deb belgilamaslik
        if cfg.get("qc_enabled") != "0" and not ledger.untranslated():
            import qc
            _rep = qc.check_translation([t for _, _, t in segments], texts)
            if not _rep.ok:
                raise qc.QualityFailure("Tarjima sifati: " + _rep.text())
    except ImportError:
        pass
    genders, speakers, spk_hz = assign_speakers(hints, llm_genders, llm_speakers)
    perf.mark("gender")
    genders, speakers, spk_hz = _gemini_gender_pass(video, segments, genders, speakers, spk_hz, hints, llm_genders,
                                                    speech_durs, on_stage, prefetched=_gfut)
    perf.mark("speakers")
    genders, speakers, spk_hz = limit_speakers(genders, speakers, spk_hz, speech_durs, cfg.get_int("max_speakers", 6))

    # v6.10 ZERO-GUESS: jins faqat gendercls verdicti (sifat darvozasi + ko'p belgili tekshiruv) dan; ishonchli dalil yo'q -> UNCERTAIN -> neytral ovoz.
    legacy_genders = list(genders)
    verdicts = None
    _ptimings = {"segments": _pinfo}
    uncertain_idx: set = set()
    if (cfg.get("gender_policy") or "zero_guess") != "legacy":
        try:
            verdicts, _vinfo = videoprofile.verdicts_for(pcm, segments, speakers, workers=cfg.get_int("profile_workers", 1), use_cache=_use_pc, pcm_key=_pk)
            _ptimings["gender"] = _vinfo
            if (cfg.get("tts_uncertain_policy") or "neutral_only") != "allow_any":
                uncertain_idx = {i for i, sp in enumerate(speakers) if verdicts[sp].label not in ("male", "female")}
            logging.info("jins verdictlari (zero-guess): %s", {sp: (v.label, v.mode, v.reasons[:2]) for sp, v in verdicts.items()})
        except Exception:  # noqa: BLE001
            logging.warning("jins verdicti hisoblanmadi — barcha spiker UNCERTAIN deb olinadi", exc_info=True)
            import gendercls
            verdicts = {sp: gendercls.Verdict(reasons=["verdict_error"]) for sp in set(speakers)}
            uncertain_idx = set(range(len(speakers)))
            if cfg.get("tts_uncertain_policy") == "allow_any":
                uncertain_idx = set()

    # v6.12/v6.13: spiker holati + ADMIN INSON TEKSHIRUVI. UNCERTAIN jins/til admin tasdig'isiz erkak/ayol ovoziga o'tmaydi; boshqa spikerlar to'xtatilmaydi.
    ledger.set_speakers(speakers)
    applied_admin: dict = {}
    # v6.14: EMOTSIYA (personaj identifikatsiyasidan ALOHIDA). off | detect (faqat aniqlash+hisobot, standart) | apply (TTS qator parametrlariga cheklangan siljish)
    emo_results: list = []
    _emo_mode = (cfg.get("emotion_mode") or "detect").lower()
    if _emo_mode != "off":
        try:
            import emotion
            emo_results, _ebase = emotion.analyze(pcm, segments, [t for _, _, t in segments], speakers)
            for s_, r_ in zip(ledger.segs, emo_results):
                s_.emotion = r_.to_dict()
            ledger.meta["emotion"] = emotion.summary(emo_results)
            logging.info("emotsiya: %s", ledger.meta["emotion"])
        except Exception:  # noqa: BLE001
            logging.warning("emotsiya aniqlanmadi (dublyaj emotsiyasiz davom etadi)", exc_info=True)
            emo_results = []
    applied_admin: dict = {}
    if verdicts is not None:
        verdicts, applied_admin = dubflow.apply_video_gender_decisions(video_id, speakers, verdicts, ledger)
        if (cfg.get("tts_uncertain_policy") or "neutral_only") != "allow_any":
            uncertain_idx = {i for i, sp in enumerate(speakers) if verdicts[sp].label not in ("male", "female")}
    review_ids: list = []
    waiting_idx: set = set()
    _review_on = (cfg.get("admin_review") or "1") != "0" and (cfg.get("tts_uncertain_policy") or "neutral_only") != "allow_any"
    if _review_on:
        try:
            import adminreview

            def _cut_audio(a, b, out):
                run(["ffmpeg", "-y", "-ss", f"{max(a, 0):.3f}", "-t", f"{max(b - a, 0.3):.3f}", "-i", mp3, "-ac", "1", "-ar", "16000", "-b:a", "64k", out])
                return Path(out).exists()
            _ov = {s_.idx for s_ in ledger.segs if s_.overlap}
            for sp in sorted({speakers[i] for i in uncertain_idx} - set(applied_admin)):
                picks = adminreview.pick_samples(sp, speakers, segments, _ov)
                smp = adminreview.cut_samples(video_id, f"g_{sp}", picks, [t for _, _, t in segments], _cut_audio)
                rid = adminreview.request_review("gender", voice_scope, video_id, int(episode or 0), sp, smp, job_id=job_id,
                                                 meta={"lines": sum(1 for x in speakers if x == sp)})
                review_ids.append(rid)
                for s_ in ledger.dialogs():
                    if s_.speaker == sp:
                        s_.spk_status = s_.voice_status = "waiting_admin"
                        waiting_idx.add(s_.idx)
            for s_ in ledger.dialogs():
                if s_.lang_status in ("uncertain_language", "unsupported_language"):
                    smp = adminreview.cut_samples(video_id, f"l_{s_.idx}", [(s_.idx, s_.start, s_.end)], [t for _, _, t in segments], _cut_audio)
                    review_ids.append(adminreview.request_review("language", voice_scope, video_id, int(episode or 0), "", smp, segment_id=s_.idx, job_id=job_id,
                                                                 meta={"guess": s_.src_lang, "status": s_.lang_status}))
            if job_id:
                adminreview.attach_job(video_id, job_id)
        except Exception:  # noqa: BLE001  (tekshiruv so'rovi yaratilmasa — jins uchun neytral siyosat, til uchun QA to'xtatadi; hech narsa taxmin qilinmaydi)
            logging.warning("admin tekshiruvi so'rovi yaratilmadi", exc_info=True)
    for s_ in ledger.dialogs():
        if s_.idx in waiting_idx:
            continue
        lab = verdicts[s_.speaker].label if verdicts and s_.speaker in verdicts else legacy_genders[s_.idx]
        if s_.spk_status != "admin":
            s_.spk_status = "ok" if lab in ("male", "female") else "uncertain"
        s_.voice_status = "ok" if lab in ("male", "female") else "neutral"

    # v6.11: 3-bosqich — video profili (audio sifati + spiker profillari + dialog konteksti). Personaj solishtirish va ovoz biriktirish SHUNDAN KEYIN.
    vprofile = None
    try:
        vprofile = videoprofile.build(pcm, segments, speakers, [t for _, _, t in segments], hints, timbres, embeds, verdicts, speech_durs,
                                      video_key=_pk, timings=_ptimings)
        videoprofile.save(vprofile, voice_scope, int(episode or 0))
    except Exception:  # noqa: BLE001
        logging.warning("video profili qurilmadi (personaj solishtirish eski usulda davom etadi)", exc_info=True)

    perf.mark("tts")
    if on_stage:
        on_stage("tts")
    _t_tts = time.perf_counter()
    # 0. Yangi ko'p-provayderli TTSManager (VoiceLab/Gapi/ElevenLabs akkauntlari/Edge). Sozlanmagan yoki xato bo'lsa — eski yo'l.
    mp3s = None
    # faqat HAL QILINGAN dialoglar sintez qilinadi: kutayotgan spiker / noaniq til / tarjimasiz / admin "o'tkazib yubor" qatorlari bo'sh matn bilan o'tkaziladi
    _skip = set(waiting_idx) | {s_.idx for s_ in ledger.segs if s_.kind != "dialog" or s_.tr_status != "ok" or s_.admin_skip
                                or s_.lang_status in ("uncertain_language", "unsupported_language") or s_.src_status != "ok"}
    tts_texts = ["" if i in _skip else texts[i] for i in range(len(texts))]
    try:
        import tts_bridge
        mp3s = tts_bridge.synthesize(tts_texts, genders, speakers, spk_hz, speech_durs=speech_durs, hints=hints,
                                     target=target, wd=wd, scope=voice_scope, timbres=timbres, embeds=embeds, episode=int(episode or 0), verdicts=verdicts,
                                     vprofile=vprofile, admin_applied=applied_admin, video_id=video_id,
                                     **({"emotions": emo_results} if (emo_results and _emo_mode == "apply") else {}))
    except Exception:
        logging.exception("TTSManager ishlamadi — eski TTS yo'liga o'tildi")
        mp3s = None
    _va = getattr(mp3s, "assignment", None) if mp3s is not None else None      # v6.22: personaj/jins/ovoz tayinlash validatsiyasi
    if _va:
        ledger.meta["voice_assignment"] = {k: _va[k] for k in ("ok", "errors", "warnings", "characters")}
    if mp3s is None:
        # 1. Agar ElevenLabs API kaliti bo'lsa — har bir personaj ovozini klonlab eleven_v3 da gapirtiramiz
        mp3s = asyncio.run(_elevenlabs_tts_all(
            video, segments, tts_texts, legacy_genders, speakers, spk_hz, hints, target, wd, v_start=media["v_start"],
        ))
        # 2. Qolgan/kalitsiz qatorlar uchun har bir personajga alohida pitch bilan Edge-TTS
        missing = [i for i, p in enumerate(mp3s) if p is None and i not in _skip]
        if uncertain_idx and missing:       # v6.10: UNCERTAIN spiker uchun Edge (erkak/ayol) ovozi tanlanmaydi
            skipped = [i for i in missing if i in uncertain_idx]
            if skipped:
                logging.warning("UNCERTAIN spiker: %d qator Edge zaxira ovozida dublyaj QILINMADI (neytral ovoz yo'q; tts_uncertain_policy=allow_any bilan ruxsat)", len(skipped))
            missing = [i for i in missing if i not in uncertain_idx]
        if missing:
            pitch_map = _speaker_pitch_map(speakers, legacy_genders, spk_hz)
            rate_offs = _speaker_rate_offsets(speakers, legacy_genders)
            fb_items = [
                (tts_texts[i], VOICES[target][legacy_genders[i]],
                 _combine_rate(_adaptive_rate(texts[i], speech_durs[i]), rate_offs[speakers[i]]), pitch_map[speakers[i]])
                for i in missing
            ]
            fb_dir = wd / "fb"
            fb_dir.mkdir(exist_ok=True)
            fb_mp3s = asyncio.run(_tts_all(fb_items, fb_dir, target=target))
            for idx, p in zip(missing, fb_mp3s):
                mp3s[idx] = p

    # v6.12: har dialog uchun YAROQLI TTS klipi ta'minlanadi (yaroqlilik tekshiruvi -> backoff bilan qayta urinish -> bir spiker xatosi boshqalarni to'xtatmaydi -> zaxira)
    mp3s = list(mp3s) if not hasattr(mp3s, "retry") else mp3s

    def _fb(i, why):
        sp = speakers[i]
        lab = verdicts[sp].label if verdicts and sp in verdicts else legacy_genders[i]
        if verdicts is not None and lab not in ("male", "female"):
            if (cfg.get("tts_uncertain_policy") or "neutral_only") != "allow_any":
                return None, "", "policy"                      # UNCERTAIN: boshqa spiker/jins ovozi MAJBURLANMAYDI
            lab = legacy_genders[i]
        voice = VOICES[target][lab]
        d = wd / "fb2"
        d.mkdir(exist_ok=True)
        got = asyncio.run(_tts_all([(tts_texts[i], voice, _adaptive_rate(tts_texts[i], speech_durs[i]), "+0Hz")], d, target=target))
        if got and got[0]:
            dst = d / f"fb_{i}.mp3"
            os.replace(str(got[0]), str(dst))
            return dst, f"edge:{voice}", "ok"
        return None, "", "edge_failed"
    _rt = getattr(mp3s, "retry", None)
    tts_stats = dubflow.recover_tts(ledger, mp3s, (lambda i, k: _rt(i, k)) if _rt else (lambda i, k: None), _fb,
                                    max_retries=cfg.get_int("tts_line_retries", 2))
    ledger.meta["tts"] = tts_stats
    _T["tts"] = round(time.perf_counter() - _t_tts, 3)
    logging.info("TTS qamrovi: %s", tts_stats)

    perf.mark("mix_clips")
    if on_stage:
        on_stage("mux")
    ok_idx = [s_.idx for s_ in ledger.dialogs() if s_.tts_status == "ok"]
    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 4)) as ex:
        clips_d = dict(zip(ok_idx, ex.map(lambda i: fit_clip(mp3s[i], speech_durs[i], max_slots[i], wd, i), ok_idx)))
    for i, pth in list(clips_d.items()):                           # moslashtirilgan klip ham yaroqli bo'lishi shart (jim/kesilgan/buzuq klip finalga kirmaydi)
        ok_, why_, _st = mixer.validate_clip(pth)
        if ok_:
            ledger.segs[i].mix_status, ledger.segs[i].clip = "ok", str(pth)
        else:
            ledger.segs[i].mix_status, ledger.segs[i].tts_reason = "failed", "clip:" + why_
            del clips_d[i]
    try:
        logging.info("klip moslashtirish: %s", fit_report())
    except Exception:  # noqa: BLE001
        pass

    # v6.12: YAKUNIY QA (majburiy) — hamma segment hisobga olinmaguncha video TAYYOR emas; asl nutq HALI o'chirilmagan
    qa = dialogue.final_qa(ledger, gate=(cfg.get("qa_gate") or "strict").lower(), source_tol_pct=float(cfg.get("qa_source_tol_pct") or 10))
    dubflow.save_ledger(ledger, wd, video_id, qa)
    dubflow.append_report(wd, qa.text())
    logging.info(qa.text())
    if review_ids and any(s_.final in ("waiting_admin", "uncertain_language") for s_ in ledger.dialogs()):
        import adminreview
        raise adminreview.WaitingAdminReview(review_ids, video_id, qa.text())
    if not qa.ready:
        import qc
        raise qc.QualityFailure(qa.text())

    track = str(wd / "dub.wav")
    _items = [{"idx": i, "start": segments[i][0], "path": str(p), "speaker": speakers[i], "src_overlap": bool(ledger.segs[i].overlap)} for i, p in sorted(clips_d.items())]
    _built = False
    if (cfg.get("mixer_v2") or "1") != "0":
        try:
            _mr = mixer.build_track_v2(_items, total_s, track, SR)
            ledger.meta["mix"] = {"clips": len(_mr), "max_delay": max([r.get("delay", 0) for r in _mr if r.get("ok")] or [0]),
                                  "delayed_over_0.3s": sum(1 for r in _mr if r.get("ok") and r.get("delay", 0) > 0.3),
                                  "overlaps": sum(1 for r in _mr if r.get("overlap")), "unreadable": sum(1 for r in _mr if not r.get("ok"))}
            _built = True
        except Exception:  # noqa: BLE001
            logging.warning("mixer v2 ishlamadi — eski build_track", exc_info=True)
    if not _built:
        _order = sorted(clips_d)
        build_track([segments[i][0] for i in _order], [clips_d[i] for i in _order], total_s, track)
    _gate_win = dubflow.dub_windows(ledger) if (cfg.get("speech_gate") or "1") != "0" else []
    _placed = {r["idx"]: r for r in (_mr if _built else []) if r.get("ok")}       # v6.22: haqiqiy joylashgan TTS oraliqlari
    if _gate_win and _placed:
        _gate_win = _gate_win + [(r["start"], r["end"]) for r in _placed.values()]    # TTS klipi asl oynadan oshsa — oshgan qismi ostida ham asl nutq pasaytiriladi
    _timing = {"clips": len(_placed), "max_delay": 0.0, "max_overrun": 0.0, "overrun_over_1s": 0}
    for _sg in ledger.dialogs():
        _r = _placed.get(_sg.idx)
        if _r and _sg.final == "dubbed":
            _ov = max(0.0, _r["end"] - _sg.end)
            _timing["max_overrun"] = round(max(_timing["max_overrun"], _ov), 3)
            _timing["max_delay"] = round(max(_timing["max_delay"], float(_r.get("delay") or 0.0)), 3)
            _timing["overrun_over_1s"] += 1 if _ov > 1.0 else 0
    ledger.meta["tts_timing"] = _timing
    perf.mark("mux")
    _t_mx = time.perf_counter()
    mux(
        video, track, out_path, mode,
        orig_audio=media["has_a"], v_start=media["v_start"], a_start=media["a_start"],
        has_stereo_side=has_stereo_side, side_ratio=side_ratio, wd=wd, gate_windows=_gate_win, total_s=total_s,
    )
    _T["mux"] = round(time.perf_counter() - _t_mx, 3)
    _T["total"] = round(time.perf_counter() - _t_all, 3)
    ledger.meta["timings"] = _T
    perf.mark("final_check")
    # v6.17: YAKUNIY CHIQISH VALIDATSIYASI (ffprobe/ffmpeg): fayl, oqimlar, A/V <= 0.10 s, davomiylik asl bilan, asl audio EMAS, dublyaj oynalari
    import finalcheck
    import qc
    _strict = (cfg.get("qa_gate") or "strict").lower() == "strict"
    _sum = ledger.summary()
    _fv = finalcheck.validate(video_src, out_path, windows=dubflow.dub_windows(ledger), summary=_sum, mode=mode, voice_report=ledger.meta.get("voice_assignment"), ledger=ledger,
                             placed_idx=set(_placed) if _built else None, timing=_timing)
    _lk = (_fv.metrics.get("orig_leak") or {})
    if _lk.get("status") == "FAIL" and _gate_win and mode == "bg":                # v6.22: o'z-o'zini tuzatish — bir marta chuqurroq darvoza bilan qayta miks
        logging.warning("asl nutq qoldig'i topildi (%s oyna) -> chuqur darvoza bilan qayta miks", _lk.get("original_tilda_qolgan"))
        try:
            mux(video, track, out_path, mode, orig_audio=media["has_a"], v_start=media["v_start"], a_start=media["a_start"], has_stereo_side=has_stereo_side,
                side_ratio=side_ratio, wd=wd, gate_windows=_gate_win + [(float(a_), float(b_)) for a_, b_ in (_lk.get("leaky_spans") or [])],
                total_s=total_s, gate_boost=True)      # leaky_spans: asl nutq qolgan aniq bo'laklar ham darvozaga qo'shiladi (oyna chegarasi yetmagan joylar)
            _fv2 = finalcheck.validate(video_src, out_path, windows=dubflow.dub_windows(ledger), summary=_sum, mode=mode, voice_report=ledger.meta.get("voice_assignment"),
                                       ledger=ledger, placed_idx=set(_placed) if _built else None, timing=_timing)
            ledger.meta["leak_remux"] = {"before": _lk.get("original_tilda_qolgan"), "after": (_fv2.metrics.get("orig_leak") or {}).get("original_tilda_qolgan"),
                                         "status_after": (_fv2.metrics.get("orig_leak") or {}).get("status")}
            _fv = _fv2
        except Exception:  # noqa: BLE001
            logging.warning("qayta miks ishlamadi", exc_info=True)
    ledger.meta["bg_mix"] = {**LAST_MIX, "separation": __import__("mixer").separation_capability()}
    ledger.meta["final_check"] = {"ok": _fv.ok, "problems": _fv.problems, "soft": _fv.soft, "metrics": _fv.metrics}
    ledger.meta["verify"] = {"ok": _fv.ok and not _fv.soft, "av_diff": _fv.metrics.get("av_end_diff"), "problems": _fv.problems + _fv.soft,
                             "empty_windows": _fv.metrics.get("empty_windows", [])}      # eski kalit (testlar/hisobotlar) — endi paket PTS bo'yicha, chegara 0.10 s
    dubflow.save_ledger(ledger, wd, video_id, qa)
    if not _fv.ok or (_fv.soft and _strict):
        finalcheck.write_outcome(wd, "failed", out_path, _sum, _fv.problems + _fv.soft, _fv.metrics)
        raise qc.QualityFailure("Yakuniy tekshiruv: " + _fv.text())
    _partial = bool(_sum["undubbed_dialogs"]) or bool(_fv.soft)
    finalcheck.write_outcome(wd, "partial" if _partial else "done", out_path, _sum, _fv.soft, _fv.metrics)
    if _partial:
        logging.warning("natija QISMAN (partial): %s dialogdan %s tasi dublyajsiz; %s", _sum["dialog_segments"], _sum["undubbed_dialogs"], _fv.soft)
    return out_path


def dub(video, out_path, target, mode, workdir, *args, **kwargs):
    """v6.19: _dub_impl ni PERF o'lchovi bilan o'raydi: har bosqich vaqti, API kutish, CPU/RAM -> log + <workdir>/perf.json (xatoda ham)."""
    pj = perf.begin_job(os.path.basename(str(video)))
    pj.mark("probe_extract")
    try:
        return _dub_impl(video, out_path, target, mode, workdir, *args, **kwargs)
    finally:
        try:
            summ = pj.finish()
            summ["video"] = os.path.basename(str(video))
            perf.log_summary(summ)
            (Path(workdir) / "perf.json").write_text(json.dumps(summ, ensure_ascii=False))
        except Exception:  # noqa: BLE001
            logging.debug("perf yozilmadi", exc_info=True)
        perf.adopt(None)


