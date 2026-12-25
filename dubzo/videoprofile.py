"""v6.11 — HAR BIR VIDEO UCHUN MUSTAQIL AUDIO PROFIL (parallel, keshlangan, resurs nazoratli).

Oqim (dublyaj boshlanishidan OLDIN, tugamaguncha TTS/ovoz biriktirish boshlanmaydi):
  1. analyze_segments : har segment uchun F0 / formant / embedding (parallel + disk kesh)      -> hints, timbres, embeds
  2. verdicts_for     : har spiker uchun MALE/FEMALE/UNCERTAIN (parallel + disk kesh)           -> gendercls.Verdict
  3. build            : audio profil (SNR, shovqin, balandlik, kliplash) + spiker profillari + dialog konteksti
  4. save             : video_profiles jadvali (admin/hisobot uchun; eski voice_id majburan qo'llanmaydi)
Keyin characters.resolve (crossid) personajlarni solishtiradi va dub ovoz biriktiriladi.

Kesh kaliti = audio baytlari xeshi + segmentlar + VERSION (+ embedding backend / jins modeli barmoq izi). Faqat sonlar saqlanadi
(audio/kalit emas). Resurs: ishchilar soni capacity.allowed_workers + yadro soniga ko'ra kamayadi; neyron backend bo'lsa 1 ta ishchi."""
from __future__ import annotations

import hashlib
import json
import logging
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

VERSION = "v611-1"
TTL = 3 * 86400
log = logging.getLogger("videoprofile")
STATS: dict = {"hits": 0, "misses": 0, "last_workers": 1}


def _root() -> Path:
    p = Path(os.environ.get("STORAGE_DIR") or os.path.join(tempfile.gettempdir(), "dubzo_storage")) / "vprofile"
    p.mkdir(parents=True, exist_ok=True)
    return p


def digest(pcm) -> str:
    return hashlib.blake2b(memoryview(pcm).cast("B") if not isinstance(pcm, (bytes, bytearray)) else pcm, digest_size=16).hexdigest()


def _key(kind: str, pcm_key: str, extra) -> str:
    h = hashlib.blake2b(digest_size=16)
    h.update(f"{VERSION}|{kind}|{pcm_key}|".encode())
    h.update(json.dumps(extra, sort_keys=True, default=str).encode())
    return h.hexdigest()


def _load(key: str):
    f = _root() / f"{key}.json"
    try:
        if f.exists() and time.time() - f.stat().st_mtime < TTL:
            return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    return None


def _store(key: str, data):
    try:
        f = _root() / f"{key}.json"
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
    except (OSError, TypeError, ValueError):
        log.warning("profil keshi yozilmadi")


def purge(now: float | None = None) -> int:
    n, now = 0, now or time.time()
    for f in _root().glob("*.json"):
        try:
            if now - f.stat().st_mtime > TTL:
                f.unlink()
                n += 1
        except OSError:
            pass
    return n


def workers_for(n_tasks: int, setting: int | None = None) -> int:
    """Parallel ishchilar soni: min(vazifa, yadro, sozlama) va resurs tanqisligida kamayadi; neyron embedding bo'lsa 1."""
    try:
        import capacity
        import embedder
        cap = int(setting or 1)
        cores = max(1, int(capacity._cores()))       # noqa: SLF001
        n = min(n_tasks, cap, max(1, cores))
        if embedder.backend_info().get("neural"):
            return 1                                  # og'ir model: bitta oqim (xotira/CPU nazorati)
        n = min(n, capacity.allowed_workers(cap))
        return max(1, n)
    except Exception:  # noqa: BLE001
        return 1


def _pmap(fn, n: int, workers: int) -> list:
    if workers <= 1 or n <= 1:
        return [fn(i) for i in range(n)]
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return list(ex.map(fn, range(n)))


# ------------------------------------------------------------------ 1. segment tahlili
def analyze_segments(pcm, segments, analyze_fn, formant_fn, workers: int | None = None, use_cache: bool = True, pcm_key: str = "") -> tuple:
    """-> (hints, timbres, embeds, info). analyze_fn(pcm,s,e)->hint tuple; formant_fn(pcm,s,e)->float|None. Natija tartibi segmentlar tartibida."""
    import embedder
    import speaker_embed
    t0 = time.perf_counter()
    pk = pcm_key or digest(pcm)
    spans = [(round(s, 3), round(e, 3)) for s, e, _ in segments]
    key = _key("seg", pk, {"spans": spans, "backend": embedder.backend_info()["name"]})
    if use_cache:
        c = _load(key)
        if c and len(c.get("hints", [])) == len(segments):
            STATS["hits"] += 1
            return ([tuple(h) for h in c["hints"]], c["timbres"], [speaker_embed.from_json(x) if x else None for x in c["embeds"]],
                    {"cache": "hit", "workers": 0, "seconds": round(time.perf_counter() - t0, 3), "key": key})
    STATS["misses"] += 1

    def one(i):
        s, e, _ = segments[i]
        h = analyze_fn(pcm, s, e)
        try:
            tb = formant_fn(pcm, s, e)
        except Exception:  # noqa: BLE001
            tb = None
        try:
            em = speaker_embed.embed(pcm, s, e)
        except Exception:  # noqa: BLE001
            em = None
        return h, tb, em

    w = workers_for(len(segments), workers)
    STATS["last_workers"] = w
    res = _pmap(one, len(segments), w)
    hints, timbres, embeds = [r[0] for r in res], [r[1] for r in res], [r[2] for r in res]
    if use_cache:
        _store(key, {"hints": [list(h) for h in hints], "timbres": timbres, "embeds": [speaker_embed.to_json(e) if e is not None else "" for e in embeds]})
    return hints, timbres, embeds, {"cache": "miss", "workers": w, "seconds": round(time.perf_counter() - t0, 3), "key": key}


# ------------------------------------------------------------------ 2. jins verdiktlari
def _model_fp() -> str:
    try:
        import gendercls
        m = gendercls.load_model()
        return hashlib.blake2b(json.dumps(m, sort_keys=True, default=str).encode(), digest_size=6).hexdigest() if m else "none"
    except Exception:  # noqa: BLE001
        return "err"


def verdicts_for(pcm, segments, speakers, workers: int | None = None, use_cache: bool = True, pcm_key: str = "") -> tuple[dict, dict]:
    """-> ({label: gendercls.Verdict}, info). Sifat darvozasi/UNCERTAIN qoidalari gendercls.classify_pcm da (o'zgarmagan)."""
    import gendercls
    t0 = time.perf_counter()
    spans: dict = {}
    for (s, e, _), sp in zip(segments, speakers):
        spans.setdefault(sp, []).append((round(s, 3), round(e, 3)))
    pk = pcm_key or digest(pcm)
    key = _key("gen", pk, {"spans": {k: v for k, v in sorted(spans.items())}, "model": _model_fp()})
    if use_cache:
        c = _load(key)
        if c and set(c) == set(spans):
            STATS["hits"] += 1
            return {sp: gendercls.Verdict(**{k: v for k, v in d.items() if k in gendercls.Verdict.__dataclass_fields__}) for sp, d in c.items()}, \
                {"cache": "hit", "workers": 0, "seconds": round(time.perf_counter() - t0, 3)}
    STATS["misses"] += 1
    labels = sorted(spans)
    w = workers_for(len(labels), workers)
    res = _pmap(lambda i: gendercls.classify_pcm(pcm, spans[labels[i]]), len(labels), w)
    out = dict(zip(labels, res))
    if use_cache:
        _store(key, {sp: v.as_dict() for sp, v in out.items()})
    return out, {"cache": "miss", "workers": w, "seconds": round(time.perf_counter() - t0, 3)}


# ------------------------------------------------------------------ 3. audio profil
def audio_profile(pcm) -> dict:
    """Butun video uchun: davomiylik, nutq ulushi, SNR, shovqin poli, balandlik, kliplash va 'good|fair|poor' darajasi."""
    import numpy as np
    import audioqual
    x = np.asarray(pcm, dtype=np.float64) / 32768.0
    if x.size < 800:
        return {"duration_s": round(x.size / 8000, 2), "grade": "poor", "reasons": ["too_short"]}
    q = audioqual.assess(x, 8000)
    fr = x[: len(x) // 160 * 160].reshape(-1, 160)
    rms = np.sqrt((fr ** 2).mean(axis=1) + 1e-12)
    dbs = 20 * np.log10(rms)
    snr = q.get("snr_db")
    clip = q.get("clip_ratio") or 0.0
    grade = "good" if (snr or 0) >= 18 and clip <= 0.005 else "fair" if (snr or 0) >= 12 and clip <= 0.01 else "poor"
    return {"duration_s": round(x.size / 8000, 2), "speech_s": round(q.get("speech_s", 0.0), 2), "speech_ratio": round(q.get("speech_ratio", 0.0), 3),
            "snr_db": None if snr is None else round(snr, 1), "noise_floor_dbfs": round(float(np.percentile(dbs, 10)), 1),
            "loudness_dbfs": round(float(20 * np.log10(np.sqrt((x ** 2).mean()) + 1e-12)), 1), "clip_ratio": round(float(clip), 4),
            "grade": grade, "reasons": list(q.get("reasons") or [])}


@dataclass
class VideoProfile:
    key: str = ""
    audio: dict = field(default_factory=dict)
    speakers: dict = field(default_factory=dict)       # label -> {seconds,f0,df,emb(json),verdict(dict),ctx,quality_low,n_segs}
    backend: dict = field(default_factory=dict)
    timings: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return {"key": self.key, "audio": self.audio, "backend": self.backend, "timings": self.timings,
                "speakers": {k: {kk: vv for kk, vv in v.items() if kk != "emb_vec"} for k, v in self.speakers.items()}}


def build(pcm, segments, speakers, src_texts, hints, timbres, embeds, verdicts, speech_durs, video_key: str = "", timings: dict | None = None) -> VideoProfile:
    import statistics
    import crossid
    import embedder
    import speaker_embed
    vp = VideoProfile(key=video_key, audio=audio_profile(pcm), backend=dict(embedder.backend_info()), timings=timings or {})
    ctxs = crossid.build_context(list(speakers), list(src_texts or [""] * len(speakers)), list(speech_durs))
    for sp in dict.fromkeys(speakers):
        idx = [i for i, s in enumerate(speakers) if s == sp]
        f0s = [hints[i][1] for i in idx if hints[i][1]]
        dfs = [timbres[i] for i in idx if timbres[i]]
        pairs = [(embeds[i], speech_durs[i]) for i in idx if embeds[i] is not None]
        emb = speaker_embed.aggregate([p[0] for p in pairs], [p[1] for p in pairs]) if pairs else None
        v = verdicts.get(sp) if verdicts else None
        n_used, n_rej = (v.n_used, v.n_rejected) if v else (0, 0)
        frac_good = n_used / max(n_used + n_rej, 1)
        vp.speakers[sp] = {"seconds": round(sum(speech_durs[i] for i in idx), 2), "n_segs": len(idx),
                           "f0": round(float(statistics.median(f0s)), 1) if f0s else 0.0,
                           "df": round(float(statistics.median(dfs)), 4) if dfs else 0.0, "emb": speaker_embed.to_json(emb), "emb_vec": emb,
                           "verdict": v.as_dict() if v else {"label": "uncertain"}, "frac_good_segments": round(frac_good, 3),
                           "quality_low": bool(vp.audio.get("grade") == "poor" or (v is not None and frac_good < 0.34)),
                           "ctx": ctxs.get(sp)}
    return vp


def save(vp: VideoProfile, scope: str = "", episode: int = 0) -> None:
    """video_profiles jadvaliga yozadi (xato dublyajni to'xtatmaydi). Eski (30 kundan) yozuvlar tozalanadi."""
    try:
        import characters
        import db
        characters._init()          # noqa: SLF001
        db._x("INSERT OR REPLACE INTO video_profiles(video_key,scope,episode,profile_json,created) VALUES(?,?,?,?,?)",
              (vp.key or "?", scope, int(episode or 0), json.dumps(vp.as_dict(), ensure_ascii=False), int(time.time())))
        db._x("DELETE FROM video_profiles WHERE created<?", (int(time.time()) - 30 * 86400,))
    except Exception:  # noqa: BLE001
        log.warning("video profil saqlanmadi", exc_info=True)
