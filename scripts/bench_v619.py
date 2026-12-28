"""v6.19 benchmark. HAQIQIY: video fayllar, ffprobe/ffmpeg (audio ajratish, subtitr/OCR zaxirasi, mux, yakuniy tekshiruv), bosqich vaqtlari (perf.json).
SIMULATED (soxta): STT/tarjima/jins tekshiruvi API'si — sun'iy kechikish (--stt/--tr/--gender soniya) bilan. Bu real Groq/Gemini tezligi EMAS.
Ishlatish: python scripts/bench_v619.py --tree /yo'l/dubzo --out res.json VIDEO..."""
import argparse, json, os, shutil, sys, tempfile, time
ap = argparse.ArgumentParser()
ap.add_argument("--tree", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ap.add_argument("--out", default="")
ap.add_argument("--stt", type=float, default=5.0)
ap.add_argument("--tr", type=float, default=8.0)
ap.add_argument("--gender", type=float, default=6.0)
ap.add_argument("videos", nargs="+")
a = ap.parse_args()
sys.path.insert(0, a.tree)
os.environ.setdefault("BOT_TOKEN", "1:x")
from unittest import mock  # noqa: E402
from tests import dubharness as H  # noqa: E402
import cloud_dub, geminitr  # noqa: E402

_sleep = time.sleep      # harness dialogue.time.sleep ni (global) o`chirib qo`yadi — haqiqiy sleep saqlanadi
_orig_tr, _orig_stt = H.World.llm_translate, H.World.transcribe


def slow_tr(self, *x, **k):
    _sleep(a.tr)
    return _orig_tr(self, *x, **k)


def slow_stt(self, *x, **k):
    _sleep(a.stt)
    return _orig_stt(self, *x, **k)


def slow_gender(clips, **k):
    _sleep(a.gender)
    return {}


H.World.llm_translate, H.World.transcribe = slow_tr, slow_stt
rows = []
for v in a.videos:
    m = cloud_dub.probe_media(v)
    tot = m["dur"]
    n = max(2, min(8, int((tot - 3) // 6)))
    lines = [H.Line(2.0 + i * ((tot - 5) / n), 2.0 + i * ((tot - 5) / n) + 2.5, ["M1", "F1"][i % 2], f"Where are you going tonight number {i}, I do not know what you mean") for i in range(n)]
    w = H.World(lines, tot)
    tmp = tempfile.mkdtemp(prefix="b619_")
    shutil.copyfile(v, os.path.join(tmp, "in.mp4"))
    t0 = time.perf_counter()
    with mock.patch.object(geminitr, "segment_gender_run", slow_gender), mock.patch.object(cloud_dub.cfg, "secret", lambda n: "k" if n == "GEMINI_API_KEY_1" else ""):
        out, led, err, _ = H.run_dub(w, workdir=tmp, settings={"stt_robust": "0", "sub_mode": "off", "gemini_gender": "1"})
    el = time.perf_counter() - t0
    row = {"video": os.path.basename(v)[-24:], "dur": round(tot, 1), "total_s": round(el, 1), "rtf": round(el / tot, 3), "dialogs": n,
           "error": (type(err).__name__ + ": " + str(err)[:120]) if err else None}
    pj = os.path.join(tmp, "w", "perf.json")
    if os.path.exists(pj):
        d = json.load(open(pj))
        row["stages"] = {s["stage"]: s["sec"] for s in d["stages"]}
        row["slowest"] = d["slowest"]
        row["peak_rss_mb"] = d["peak_rss_mb"]
        row["cpu_s"] = d["cpu_sec"]
    tm = ((led or {}).get("meta") or {}).get("timings")
    if tm:
        row["timings"] = tm
    rows.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)
if a.out:
    json.dump(rows, open(a.out, "w"), ensure_ascii=False, indent=1)
