"""v6.22: HAQIQIY video audiosida asl nutq qoldig'i o'lchovi. Asl audio = haqiqiy video; dublyaj = SINTETIK 'ovoz' (glottal+formant, HAQIQIY TTS EMAS);
oynalar = energiya VAD (STT EMAS). O'lchov esa haqiqiy: miks natijasi (cloud_dub.mux, AAC) -> finalcheck.leak_report.
Variantlar: v621 (oyna kengaytirishsiz, hi polosa -9 dB), v622 (kengaytirish + hi -18 dB), keep (darvoza o'chiq: asl nutq fon darajasida).
python3 scripts/real_leak_v622.py video.mp4 [--trunc]"""
import json, os, sys, tempfile
from pathlib import Path
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
from tests import stubs  # noqa: E402
stubs.install()
import numpy as np  # noqa: E402
import cloud_dub as cd, finalcheck, mixer  # noqa: E402
from tests import leakkit  # noqa: E402


def run(path, trunc=True, genders=("male", "female")):
    wd = Path(tempfile.mkdtemp(prefix="leak622_"))
    media = cd.probe_media(path)
    total = media["dur"]
    x16 = mixer.decode_mono(path, 16000)
    wins = leakkit.energy_windows(x16)
    stt = leakkit.truncate(wins) if trunc else wins
    items = []
    for i, (a, b) in enumerate(wins):
        g = genders[i % len(genders)]
        clip = wd / f"c{i}.wav"
        mixer.write_wav(clip, leakkit.synth_voice(max(b - a, 0.5) * 0.95, g, seed=i, sr=cd.SR), cd.SR)
        items.append({"idx": i, "start": a, "path": str(clip), "speaker": f"{g[0].upper()}_{i % len(genders)}"})
    track = str(wd / "dub.wav")
    mixer.build_track_v2(items, total, track, cd.SR)
    res = {"file": os.path.basename(path)[9:], "dur_s": round(total, 2), "windows": len(wins), "stt_windows_truncated": bool(trunc), "dub": "SINTETIK ovoz (TTS emas)"}
    variants = {"v621": {"speech_gate_hi_db": "-9", "speech_gate_refine": "0"}, "v622": {}, "keep": {"speech_gate": "0"}}
    old_get = cd.cfg.get
    for name, over in variants.items():
        out = str(wd / f"out_{name}.mp4")
        cd.cfg.get = lambda k, d=None, _o=over: _o.get(k, old_get(k, d))
        try:
            gw = stt if over.get("speech_gate", "1") != "0" else []
            cd.mux(path, track, out, "bg", orig_audio=media["has_a"], v_start=media["v_start"], a_start=media["a_start"], has_stereo_side=media["channels"] >= 2,
                   wd=wd / f"w_{name}" if (wd / f"w_{name}").mkdir() is None else None, gate_windows=gw, total_s=total)
        finally:
            cd.cfg.get = old_get
        y = finalcheck._mono16k(out)
        lr = finalcheck.leak_report(x16, y, wins, [], max_db=-18.0)
        if name == "v622" and lr["leaky_spans"]:           # o'z-o'zini tuzatish: qolgan bo'laklar darvozaga qo'shiladi + chuqur keng polosali qayta miks
            out2 = str(wd / "out_heal.mp4")
            cd.cfg.get = lambda k, d=None: old_get(k, d)
            try:
                cd.mux(path, track, out2, "bg", orig_audio=media["has_a"], v_start=media["v_start"], a_start=media["a_start"], has_stereo_side=media["channels"] >= 2,
                       wd=(wd / "w_heal") if (wd / "w_heal").mkdir() is None else None, gate_windows=stt + [tuple(x_) for x_ in lr["leaky_spans"]], total_s=total, gate_boost=True)
            finally:
                cd.cfg.get = old_get
            lr2 = finalcheck.leak_report(x16, finalcheck._mono16k(out2), wins, [], max_db=-18.0)
            res["v622_heal"] = {"status": lr2["status"], "qolgan_oyna": lr2["original_tilda_qolgan"], "o'lchangan": lr2["measured"], "pooled_leak_db": lr2["pooled_leak_db"]}
        res[name] = {"status": lr["status"], "qolgan_oyna": lr["original_tilda_qolgan"], "o'lchangan": lr["measured"], "pooled_leak_db": lr["pooled_leak_db"],
                     "worst_db": [w["leak_db"] for w in lr["worst"][:3]]}
    return res


if __name__ == "__main__":
    for p in [a for a in sys.argv[1:] if not a.startswith("--")]:
        print(json.dumps(run(p, "--notrunc" not in sys.argv), ensure_ascii=False))
