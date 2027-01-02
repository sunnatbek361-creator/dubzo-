"""v6.23 — shaxsiyat (speaker identity) chegaralarini HAQIQIY BELGILANGAN audioda kalibrlash skripti.

Kirish: --manifest fayl.jsonl, har qator: {"wav": "yo'l.wav", "speaker": "<personaj yorlig'i>", "start": 0.0, "end": 6.0, "episode": 1}
(speaker yorlig'ini odam belgilaydi — bu GROUND TRUTH). Chiqish: bir xil/boshqa personaj masofa taqsimoti, EER, tavsiya etilgan chegara,
va joriy chegaralar (speaker_embed.EMB_MAX) uchun FAR/FRR. Hech qanday kalit/tarmoq kerak emas.
--selftest: SINTETIK ovozlar bilan skript to'g'ri ishlashini tekshiradi (natija HAQIQIY aniqlik EMAS, shunday yoziladi).
  python3 scripts/calibrate_identity.py --manifest labels.jsonl --out calib.json
  python3 scripts/calibrate_identity.py --selftest"""
import argparse, itertools, json, os, subprocess, sys, tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import logging; logging.disable(logging.CRITICAL)
import numpy as np
import speaker_embed


def load_pcm(path: str):
    """8 kHz mono int16 (ffmpeg orqali)."""
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", "8000", "-f", "s16le", "-"], capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, dtype=np.int16)


def collect(rows):
    cache, embs = {}, []
    for r in rows:
        pcm = cache.get(r["wav"])
        if pcm is None:
            pcm = cache[r["wav"]] = load_pcm(r["wav"])
        e = speaker_embed.embed(pcm, float(r.get("start", 0)), float(r.get("end", len(pcm) / 8000)))
        if e is not None:
            embs.append((r["speaker"], int(r.get("episode", 0)), e))
    return embs


def curves(embs):
    same, diff = [], []
    for (s1, e1, v1), (s2, e2, v2) in itertools.combinations(embs, 2):
        d = speaker_embed.distance(v1, v2)
        if d is None:
            continue
        (same if s1 == s2 else diff).append(d)
    return np.array(same), np.array(diff)


def analyse(same, diff):
    if len(same) < 5 or len(diff) < 5:
        return {"status": "NOT_ENOUGH_DATA", "n_same": int(len(same)), "n_diff": int(len(diff)),
                "note": "kamida ~5 juft bir xil va ~5 juft boshqa personaj kerak; ishonchli kalibrlash uchun har personajdan bir nechta epizod"}
    ths = np.unique(np.concatenate([same, diff]))
    best = None
    for t in ths:
        frr = float(np.mean(same > t))             # bir xil personaj rad etildi
        far = float(np.mean(diff <= t))            # boshqa personaj qabul qilindi (XAVFLI xato)
        cand = (abs(far - frr), t, far, frr)
        best = cand if best is None or cand[0] < best[0] else best
    t_cur = speaker_embed.EMB_MAX
    strict = float(np.max(same[same <= np.percentile(same, 95)])) if len(same) else 0
    far_at = lambda t: float(np.mean(diff <= t))   # noqa: E731
    zero_far = float(np.min(diff) * 0.999)
    return {"status": "OK", "n_same": int(len(same)), "n_diff": int(len(diff)),
            "same_mean": float(same.mean()), "same_p95": float(np.percentile(same, 95)), "diff_mean": float(diff.mean()), "diff_p05": float(np.percentile(diff, 5)),
            "eer": float((best[2] + best[3]) / 2), "eer_threshold": float(best[1]),
            "current_EMB_MAX": float(t_cur), "far_at_current": far_at(t_cur), "frr_at_current": float(np.mean(same > t_cur)),
            "threshold_for_zero_observed_far": zero_far, "frr_at_zero_far": float(np.mean(same > zero_far)),
            "recommendation": "Noto'g'ri birlashtirish (FAR) qimmatroq: chegarani far_at_current≈0 bo'ladigan qiymatga yaqin tanlang, FRR oshsa — NEEDS_REVIEW (admin) ga tushadi."}


def selftest():
    from scipy.signal import lfilter
    rng = np.random.default_rng(1)

    def voice(f0, formants, dur=4.0, sr=8000):
        t = np.arange(int(dur * sr)) / sr
        ph = np.cumsum(2 * np.pi * f0 * (1 + 0.02 * np.sin(2 * np.pi * 3 * t)) / sr)
        x = sum(np.sin(k * ph) / k for k in range(1, 30)) * (0.6 + 0.4 * (np.sin(2 * np.pi * 2.5 * t) > 0))
        for fc, bw in formants:
            r = np.exp(-np.pi * bw / sr); th = 2 * np.pi * fc / sr
            x = lfilter([1 - r], [1, -2 * r * np.cos(th), r * r], x)
        x = x / (np.abs(x).max() + 1e-9) * 9000 + rng.normal(0, 60, len(x))
        return x.astype(np.int16)
    spk = {f"S{i}": (f0, [(500 * s, 80), (1500 * s, 120), (2500 * s, 160)]) for i, (f0, s) in enumerate(((100, .95), (125, 1.05), (160, .9), (200, 1.1), (110, 1.15), (230, .95)))}
    embs = []
    for name, (f0, fm) in spk.items():
        for ep in range(4):
            pcm = voice(f0 * rng.uniform(.95, 1.05), [(f * rng.uniform(.98, 1.02), b) for f, b in fm])
            e = speaker_embed.embed(pcm, 0, 4.0)
            if e is not None:
                embs.append((name, ep, e))
    same, diff = curves(embs)
    out = analyse(same, diff)
    out["DATA"] = "SINTETIK (selftest) — bu HAQIQIY aniqlik emas"
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest"); ap.add_argument("--out"); ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        res = selftest()
    elif a.manifest:
        rows = [json.loads(l) for l in open(a.manifest, encoding="utf-8") if l.strip()]
        same, diff = curves(collect(rows))
        res = analyse(same, diff)
        res["DATA"] = f"manifest: {a.manifest} ({len(rows)} qator) — aniqlik FAQAT shu belgilar to'g'ri bo'lsa ma'noli"
    else:
        ap.error("--manifest yoki --selftest kerak")
    s = json.dumps(res, ensure_ascii=False, indent=1)
    if a.out:
        open(a.out, "w", encoding="utf-8").write(s)
    print(s)


if __name__ == "__main__":
    main()
