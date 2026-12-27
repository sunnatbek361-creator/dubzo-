"""v6.17: HAQIQIY videolarda dub() (haqiqiy ffprobe/mux/yakuniy tekshiruv) — STT/tarjima/TTS/spiker SOXTA (tests/dubharness.World).
Har videoga 2 personajli bir necha dialog (ovozli bo'lak) qo'yiladi; natija: A/V paket PTS farqi, davomiylik farqi, outcome, orig-vs-out korrelyatsiya.
Ishlatish: python scripts/bench_v617.py --tree /path/to/dubzo --out res.json VIDEO [VIDEO ...]   (eski daraxtda: yakuniy tekshiruv yo'q — faqat paket PTS o'lchanadi)"""
import argparse, json, os, shutil, sys, tempfile, time
ap = argparse.ArgumentParser()
ap.add_argument("--tree", default=os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ap.add_argument("--out", default="")
ap.add_argument("--mode", default="bg")
ap.add_argument("videos", nargs="+")
a = ap.parse_args()
sys.path.insert(0, a.tree)
os.environ.setdefault("BOT_TOKEN", "1:x")
from tests import dubharness as H  # noqa: E402
import cloud_dub  # noqa: E402

def stream_ends(path):
    import subprocess
    res = {}
    for k in ("v", "a"):
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"{k}:0", "-show_entries", "packet=pts_time,duration_time", "-of", "csv=p=0", path], capture_output=True, text=True)
        first, end = None, 0.0
        for ln in r.stdout.splitlines():
            p = ln.split(",")
            try:
                t = float(p[0]); d = float(p[1]) if len(p) > 1 and p[1] not in ("", "N/A") else 0.0
            except (ValueError, IndexError):
                continue
            first = t if first is None or t < first else first
            end = max(end, t + d)
        res[k] = (first, end)
    return res

rows = []
for v in a.videos:
    m = cloud_dub.probe_media(v)
    tot = m["dur"]
    n = max(2, min(8, int((tot - 3) // 6)))
    lines = [H.Line(2.0 + i * ((tot - 5) / n), 2.0 + i * ((tot - 5) / n) + 2.5, ["M1", "F1"][i % 2], f"Where are you going tonight number {i}, I do not know what you mean") for i in range(n)]
    w = H.World(lines, tot)
    tmp = tempfile.mkdtemp(prefix="b617_")
    shutil.copyfile(v, os.path.join(tmp, "in.mp4"))
    t0 = time.perf_counter()
    out, led, err, tmpd = H.run_dub(w, workdir=tmp, settings={"stt_robust": "0", "sub_mode": "off"})
    el = time.perf_counter() - t0
    row = {"video": os.path.basename(v)[9:], "v_start": round(m["v_start"], 3), "a_start": round(m["a_start"], 3), "dur": round(tot, 3), "seconds": round(el, 1), "dialogs": n,
           "error": (type(err).__name__ + ": " + str(err)[:160]) if err else None}
    if os.path.exists(out):
        so, ss = stream_ends(out), stream_ends(v)
        row["out_av_end_diff"] = round(abs(so["a"][1] - so["v"][1]), 3)
        row["out_video_dur_vs_src"] = round(abs((so["v"][1] - so["v"][0]) - (ss["v"][1] - ss["v"][0])), 3)
        row["out_audio_end_vs_src_video_dur"] = round(abs((so["a"][1] - so["v"][0]) - (ss["v"][1] - ss["v"][0])), 3)
    if led:
        row["final_check"] = (led.get("meta") or {}).get("final_check")
    oc = None
    try:
        import finalcheck
        oc = finalcheck.read_outcome(os.path.join(tmp, "w"))
        st, why, _ = finalcheck.gate_for_send(os.path.join(tmp, "in.mp4"), out, os.path.join(tmp, "w"))
        row["gate_for_send"] = [st, why]
    except ImportError:
        row["gate_for_send"] = "yo'q (eski daraxt)"
    row["outcome"] = (oc or {}).get("status")
    rows.append(row)
    print(json.dumps(row, ensure_ascii=False), flush=True)
if a.out:
    json.dump(rows, open(a.out, "w"), ensure_ascii=False, indent=1)
