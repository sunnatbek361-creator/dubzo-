"""v6.23 — tezlik o'lchovlari (SINTETIK/SIMULATSIYA: soxta provayder kechikishi, sintetik profillar). Haqiqiy STT/TTS/tarjima kechikishi O'LCHANMAGAN.
  python3 scripts/bench_v623.py > bench_v623.json"""
import asyncio, json, os, statistics, sys, tempfile, time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import logging; logging.disable(logging.CRITICAL)
import db, characters as ch, charprofile as cp, adplat
from characters import Profile as P
from tests.helpers import FakeProvider
from tests.test_manager import mk
from tts.models import ScriptLine, SpeakerInfo, VoiceRef


def t(fn, n=1):
    xs = []
    for _ in range(n):
        a = time.perf_counter(); fn(); xs.append((time.perf_counter() - a) * 1000)
    return {"n": n, "median_ms": round(statistics.median(xs), 3), "p95_ms": round(sorted(xs)[max(0, int(len(xs) * .95) - 1)], 3)}


def ctx(i):
    return {"names_to": {f"n{i}": 3}, "names_self": {}, "words": {f"w{i}{j}": 3 for j in range(12)}, "rate": 14.0, "script": "lat", "n": 12}


def bench_identity():
    db.set_setting("char_match_policy", "evidence")
    out = {}
    s = 9000
    for ep in range(1, 6):
        profs = {f"S{i}": P("male" if i % 2 else "female", .9, 100 + 14 * i, 480 + 20 * i, 30.0, None, ctx=ctx(i)) for i in range(8)}
        r = t(lambda: ch.resolve(s, profs, ep))
        out[f"resolve_8chars_ep{ep}"] = r["median_ms"]
    out["profile_view"] = t(lambda: cp.series_profiles(s), 20)
    return out


def bench_ads():
    items = [{"id": f"i{n}", "platform": f"p{n % 3}", "placements": list(adplat.PLACEMENTS[:9]), "title": "t", "text": "x", "link": "https://example.com/"} for n in range(60)]
    cfg, errs = adplat.validate_config({"platforms": [{"id": f"p{k}", "network": "text", "priority": k} for k in range(3)], "items": items,
                                        "placements": {p: {"enabled": True, "count": 3} for p in adplat.PLACEMENTS}})
    return {"items": len(cfg["items"]), "errors": len(errs), "select_many_10_placements": t(lambda: adplat.select_many(cfg, list(adplat.PLACEMENTS), day="d"), 200),
            "validate_config_60_items": t(lambda: adplat.validate_config({"platforms": cfg["platforms"], "items": items}), 20)}


def bench_tts_parallel():
    res = {}
    for par in (1, 2, 4):
        p = FakeProvider("edge", voices=[VoiceRef("edge", f"v{i}", g) for i, g in enumerate(("male", "female", "male", "female", "neutral"))], concurrency=par)
        p.delay = 0.05
        m = mk([p])
        lines = [ScriptLine(i, f"Gap {i}", f"S{i % 4}", 1.5) for i in range(32)]
        spk = {f"S{i}": SpeakerInfo(("male", "female")[i % 2], .9, 10) for i in range(4)}
        with tempfile.TemporaryDirectory() as td:
            a = time.perf_counter()
            r = asyncio.run(m.synthesize_script(lines, spk, "", Path(td), "uz"))
            res[f"gate{par}_32lines_50ms_each"] = {"wall_s": round(time.perf_counter() - a, 2), "failed": r.failed, "max_parallel": p.max_active}
    return res


def main():
    out = {"DATA": "SINTETIK/SIMULATSIYA (haqiqiy provayder/STT/tarjima emas)", "cpu": os.cpu_count()}
    out["identity"] = bench_identity()
    out["ads"] = bench_ads()
    out["tts_bounded_parallelism_simulated"] = bench_tts_parallel()
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
