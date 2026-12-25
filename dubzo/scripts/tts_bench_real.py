#!/usr/bin/env python3
"""v6.15: HAQIQIY TTS ni o'lchash (sizning serveringizda / kalitlar bor joyda ishga tushiriladi; kalitlar chop etilmaydi).
O'lchaydi: kechikish (s), davomiylik, tezlik (belgi/s), clipping, bosh/oxirgi jimlik, shu `voice_id` takror sintezda F0/yorqinlik barqarorligi.
Sinov matnlari — qisqa o'zbekcha gaplar. Xotira: ovoz SIFATI (tabiiylik) bu skript bilan o'lchanmaydi — tinglash kerak.

  python scripts/tts_bench_real.py                       # faqat Edge (bepul)
  python scripts/tts_bench_real.py --provider elevenlabs --yes   # PULLIK/belgi sarflaydi: faqat --yes bilan
  python scripts/tts_bench_real.py --out tts_bench_out   # natija: tts_bench.json + tts_bench.md
"""
import argparse, asyncio, json, statistics, subprocess, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SENTENCES = [
    "Salom, bugun ob-havo juda yaxshi.",
    "Men senga hamma narsani tushuntirib beraman, faqat ishon menga.",
    "Yo'q! Bunday bo'lishi mumkin emas!",
    "Sekinroq gapir, hech kim eshitmasin.",
    "Biz ertaga ertalab soat sakkizda yo'lga chiqamiz.",
    "Nima uchun bunday qilding? Menga javob ber.",
]


def analyze_clip(path, text="") -> dict:
    """ffmpeg/numpy bilan: davomiylik, clipping ulushi, bosh/oxirgi jimlik, F0 mediani, spektral markaz. Provayderga bog'liq emas."""
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", "16000", "-f", "s16le", "-"], capture_output=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float64) / 32768.0
    if x.size < 1600:
        return {"ok": False, "reason": "bo'sh yoki juda qisqa audio"}
    dur = x.size / 16000.0
    fr = x[: x.size // 320 * 320].reshape(-1, 320)
    rms = np.sqrt((fr ** 2).mean(1)) + 1e-9
    db = 20 * np.log10(rms)
    act = db > (db.max() - 35)
    idx = np.flatnonzero(act)
    lead = idx[0] * 0.02 if idx.size else dur
    trail = (len(db) - 1 - idx[-1]) * 0.02 if idx.size else dur
    # F0 mediani: ovozli kadrlar ustida avtokorrelyatsiya (40 ms oyna), 70-400 Hz
    f0s = []
    for i in range(0, x.size - 640, 320):
        w = x[i:i + 640]
        if np.sqrt((w ** 2).mean()) < 10 ** ((db.max() - 25) / 20):
            continue
        w = w - w.mean()
        ac = np.correlate(w, w, "full")[w.size - 1:]
        lo, hi = 40, 228
        k = lo + int(np.argmax(ac[lo:hi]))
        if ac[0] > 0 and ac[k] / ac[0] > 0.4:
            f0s.append(16000.0 / k)
    spec = np.abs(np.fft.rfft(x[: x.size // 512 * 512].reshape(-1, 512), axis=1)).mean(0)
    cent = float((spec * np.fft.rfftfreq(512, 1 / 16000)).sum() / (spec.sum() + 1e-9))
    return {"ok": True, "dur_s": round(dur, 3), "chars_per_s": round(len(text) / dur, 2) if text else None,
            "clip_frac": round(float((np.abs(x) > 0.985).mean()), 5), "lead_s": round(float(lead), 2), "trail_s": round(float(trail), 2),
            "f0_median_hz": round(float(np.median(f0s)), 1) if len(f0s) >= 5 else None, "centroid_hz": round(cent, 0), "peak": round(float(np.abs(x).max()), 3)}


def summarize(rows: list) -> dict:
    ok = [r for r in rows if r.get("ok")]
    lat = [r["latency_s"] for r in ok]
    out = {"requests": len(rows), "ok": len(ok), "failed": len(rows) - len(ok),
           "latency_s": {"mean": round(statistics.mean(lat), 2), "max": round(max(lat), 2)} if lat else None,
           "clipping_clips": sum(1 for r in ok if r["clip_frac"] > 0.001),
           "silent_or_empty": sum(1 for r in rows if not r.get("ok"))}
    by_voice = {}
    for r in ok:
        by_voice.setdefault(r.get("voice_id", "?"), []).append(r)
    st = {}
    for v, rs in by_voice.items():
        f0 = [r["f0_median_hz"] for r in rs if r.get("f0_median_hz")]
        cn = [r["centroid_hz"] for r in rs]
        st[v] = {"n": len(rs), "f0_spread_hz": round(max(f0) - min(f0), 1) if len(f0) > 1 else None,
                 "centroid_spread_hz": round(max(cn) - min(cn), 0) if len(cn) > 1 else None}
    out["voice_consistency"] = st
    return out


async def run(mgr, providers, genders, repeats, outdir: Path, texts=SENTENCES) -> dict:
    from tts import redact
    outdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for name in providers:
        for g in genders:
            for rep in range(repeats):
                for t in texts:
                    row = {"provider": name, "gender": g, "rep": rep}
                    t0 = time.perf_counter()
                    try:
                        path, voice = await mgr.synthesize_text(t, "uz", g, outdir, provider=name)
                        row.update(latency_s=round(time.perf_counter() - t0, 2), voice_id=getattr(voice, "voice_id", "?"))
                        row.update(analyze_clip(path, t))
                    except Exception as e:          # xato yozib qo'yiladi (kalit tozalangan), keyingi so'rov davom etadi
                        row.update(ok=False, reason=redact.scrub(f"{type(e).__name__}: {e}")[:160], latency_s=round(time.perf_counter() - t0, 2))
                    rows.append(row)
    per = {}
    for name in providers:
        for g in genders:
            per[f"{name}/{g}"] = summarize([r for r in rows if r["provider"] == name and r["gender"] == g])
    return {"rows": rows, "summary": per, "note": "Tabiiylik/aniq talaffuz TINGLASH bilan baholanadi — bu yerda o'lchanmaydi."}


async def main(a):
    import tts
    from tts.http import AiohttpTransport
    from scripts.tts_check import load_dotenv
    load_dotenv(ROOT / ".env")
    mgr = tts.build_manager(env=tts.Env(), transport=AiohttpTransport())
    provs = [p.strip() for p in a.provider.split(",") if p.strip()]
    paid = [p for p in provs if p != "edge"]
    if paid and not a.yes:
        print("Pullik/belgi sarflovchi provayderlar uchun --yes kerak:", paid); return 2
    provs = [p for p in provs if p in mgr.providers and mgr.providers[p].configured()]
    if not provs:
        print("Sozlangan provayder yo'q"); return 2
    res = await run(mgr, provs, a.gender.split(","), a.repeats, Path(a.out))
    Path(a.out, "tts_bench.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(res["summary"], ensure_ascii=False, indent=1))
    await mgr.transport.aclose()
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--provider", default="edge")
    ap.add_argument("--gender", default="male,female")
    ap.add_argument("--repeats", type=int, default=2)
    ap.add_argument("--out", default="tts_bench_out")
    ap.add_argument("--yes", action="store_true")
    sys.exit(asyncio.run(main(ap.parse_args())))
