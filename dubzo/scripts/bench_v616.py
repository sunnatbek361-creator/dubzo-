"""v6.16 benchmark. Eski (v6.15) va yangi daraxtni BIR XIL videolarda solishtiradi. Bosqich yorliqlari:
  REAL: ffprobe/ffmpeg/OCR(Tesseract)/mux/fusion — haqiqiy kod, haqiqiy video.
  FAKE: STT, tarjima API, TTS — soxta (kechikishsiz); ularning vaqti REAL EMAS.
  SIMULATED: tarjima chunk kechikishi modeli (bir chunk = --delay soniya) — real API vaqti EMAS.
  python3 scripts/bench_v616.py --root /tmp/v4/dubzo [--old /tmp/chk615/dubzo] --video a.mp4 ... > out.json"""
import argparse, json, os, shutil, statistics, sys, tempfile, time
from pathlib import Path

ap = argparse.ArgumentParser()
ap.add_argument("--root", required=True)
ap.add_argument("--video", nargs="*", default=[])
ap.add_argument("--runs", type=int, default=3)
ap.add_argument("--sim", action="store_true", help="tarjima parallelligi modeli (SIMULATED)")
ap.add_argument("--delay", type=float, default=0.5)
a = ap.parse_args()
sys.path.insert(0, a.root)
os.chdir(a.root)
from tests import dubharness as H  # noqa: E402
import cloud_dub  # noqa: E402


class FakeWorld(H.World):
    """STT bo'sh (past ovoz modeli); tarjima/TTS soxta."""
    def __init__(self, stt_empty=True, **k):
        super().__init__([], 0.0, **k); self.stt_empty = stt_empty
    def transcribe(self, path, language=None):
        self.stt_calls += 1
        return []
    def llm_translate(self, texts, target, slots, hints=None, budgets=None):
        self.tr_calls += 1
        return [(H.uz_text(i), "male", "M1") for i, _ in enumerate(texts)]
    def translate_single(self, texts, target, slots=None):
        return [H.uz_text(i) for i, _ in enumerate(texts)]


def run_video(path):
    tmp = Path(tempfile.mkdtemp(prefix="b616_"))
    shutil.copy(path, tmp / "in.mp4")
    w = FakeWorld()
    t0 = time.perf_counter()
    out, led, err, _ = H.run_dub(w, workdir=str(tmp), settings={"sub_mode": "fallback", "sub_ocr": "auto", "sub_ocr_budget_s": "120", "qa_gate": "warn"} if os.path.exists(os.path.join(a.root, "subflow.py")) else {"qa_gate": "warn"})
    dt = time.perf_counter() - t0
    r = {"file": os.path.basename(path)[9:], "total_s": round(dt, 2), "error": (str(err)[:120] if err else None), "output": bool(out and os.path.exists(out))}
    if led:
        s = led["summary"]
        r.update(dialogs=s["dialog_segments"], dubbed=s["final_status"].get("dubbed", 0), source_by=s.get("source_by"), qa_ready=led["qa"]["ready"],
                 timings=led["meta"].get("timings"), subs=({k: v for k, v in (led["meta"].get("subs") or {}).items() if k in ("engaged", "reason", "seconds", "ocr")}))
        if out and os.path.exists(out):
            import mixer
            v = mixer.verify_output(out, [])
            r["av_diff_s"], r["verify_ok"] = v.get("av_diff"), v.get("ok")
    return r


def sim_translation():
    import asyncio
    from unittest import mock
    res = {}
    for n in (25, 100, 300, 600):
        texts = [f"line {i} " + "x" * 40 for i in range(n)]
        row = {}
        for par in (1, 2, 3, 4, 6):
            async def fake_chunk(session, key, model, target, lines, context=None, following=None):
                await asyncio.sleep(a.delay)
                return [("T", None, None) for _ in lines]
            class Sess:
                async def __aenter__(s): return s
                async def __aexit__(s, *x): return False
            class Aio:
                ClientSession = staticmethod(lambda **k: Sess()); ClientTimeout = staticmethod(lambda **k: None)
            with mock.patch.object(cloud_dub, "aiohttp", Aio), mock.patch.object(cloud_dub, "_groq_llm_chunk", fake_chunk), \
                    mock.patch.object(cloud_dub, "_int_setting", lambda k, d: par if k == "tr_parallel" else d), \
                    mock.patch.object(cloud_dub.cfg, "get", lambda k, d=None: {"groq_api_key": "k", "groq_llm_model": "m"}.get(k, d)):
                t0 = time.perf_counter(); cloud_dub._groq_translate(texts, "uz", [2.0] * n); row[f"par{par}"] = round(time.perf_counter() - t0, 2)
        res[f"{n}_lines"] = row
    return {"label": "SIMULATED (chunk kechikishi %.2f s, real API EMAS)" % a.delay, "seconds": res}


out = {"root": a.root, "runs": []}
for v in a.video:
    rs = [run_video(v) for _ in range(a.runs)]
    ok = [r for r in rs if r["output"]]
    out["runs"].append({"file": rs[0]["file"], "ok_runs": len(ok), "total_s": [r["total_s"] for r in rs], "median_total_s": round(statistics.median(r["total_s"] for r in rs), 2), "first": rs[0]})
if a.sim:
    out["translation_sim"] = sim_translation()
print(json.dumps(out, ensure_ascii=False, indent=1))
