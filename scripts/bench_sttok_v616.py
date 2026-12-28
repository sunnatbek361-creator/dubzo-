"""v6.16: STT ISHLAYDIGAN yo'lda eski/yangi daraxt umumiy vaqti (SINTETIK video; STT/tarjima/TTS soxta). Subtitr zaxirasi qo'shgan qo'shimcha xarajatni (ffprobe) ko'rsatadi.
  python3 scripts/bench_sttok_v616.py --root <daraxt> --runs 3"""
import argparse, json, os, statistics, sys, tempfile, time
from pathlib import Path
ap = argparse.ArgumentParser(); ap.add_argument("--root", required=True); ap.add_argument("--runs", type=int, default=3); a = ap.parse_args()
sys.path.insert(0, a.root); os.chdir(a.root)
from tests import dubharness as H  # noqa: E402
res = {}
for name, n, total in (("3_dialog_10s", 3, 10.0), ("60_dialog_310s", 60, 310.0)):
    lines = [H.Line(1.0 + (total - 3) / n * i, 1.0 + (total - 3) / n * i + min(2.0, (total - 3) / n * 0.7), ["M1", "F1", "M2"][i % 3], f"Sentence number {i} for the benchmark test") for i in range(n)]
    ts = []
    for r in range(a.runs):
        tmp = Path(tempfile.mkdtemp(prefix="bk_")); w = H.World(lines, total)
        t0 = time.perf_counter(); out, led, err, _ = H.run_dub(w, workdir=str(tmp)); ts.append(round(time.perf_counter() - t0, 2))
        assert err is None, repr(err)
    res[name] = {"runs_s": ts, "median_s": statistics.median(ts), "dubbed": led["summary"]["final_status"].get("dubbed")}
print(json.dumps({"root": a.root, "label": "SINTETIK video + soxta STT/tarjima/TTS", "results": res}, ensure_ascii=False))
