"""v6.10 personaj/ovoz barqarorligi epizodlar bo'ylab — SINTETIK (REAL audio EMAS).
Sintetik personajlar (shu jumladan o'xshash juftlik) bir necha 'epizod'da yangi gaplar bilan qaytadi: characters.resolve + TTSManager.plan (soxta provayder).
Metrikalar: character_id barqarorligi, noto'g'ri birlashtirish, ortiqcha bo'linish, provisional ulushi, ovoz barqarorligi, TTS-chiqish tekshiruvi (voicecheck)."""
import json, os, sys, tempfile, wave
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ["DB_PATH"] = ":memory:"
import numpy as np  # noqa: E402
import characters as ch  # noqa: E402
import db  # noqa: E402
import gendercls as G  # noqa: E402
import speaker_embed  # noqa: E402
import synthvoice as sv  # noqa: E402
import voicecheck  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tts.models import SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import MemoryBindings  # noqa: E402

EPISODES, SERIES = 6, 777


def profile(pcm, spans):
    segs = [G.segment_features(pcm, a, b) for a, b in spans]
    v = G.classify_features(segs)
    good = [(f, q) for f, q, why in segs if f is not None and not why]
    if not good:
        return None, v
    f0 = float(np.median([f["f0_med"] for f, _ in good if f.get("f0_med")] or [0.0]))
    dfs = [f["df"] for f, _ in good if f.get("df")]
    embs = [speaker_embed.embed(pcm, a, b) for (a, b), (f, q, why) in zip(spans, segs) if f is not None and not why]
    emb = speaker_embed.aggregate(embs, [4.0] * len(embs)) if embs else None
    # tts/classify.build_speaker_infos bilan bir xil: aniq yorliq + kalibrlanmagan rejim -> 0.5; UNCERTAIN -> 0.0
    conf = float(v.confidence) if v.confidence else (0.5 if v.label in ("male", "female") else 0.0)
    return ch.Profile(v.label if v.label in ("male", "female") else "neutral", conf, f0, float(np.median(dfs)) if dfs else 0.0,
                      sum(q["speech_s"] for _, q in good), emb), v


def main():
    rng = np.random.default_rng(1234)
    chars = {}
    base_m = sv.make_speaker("male", rng, f0=110.0, scale=1.0)
    chars["M1"] = base_m
    chars["M2_similar_to_M1"] = {**base_m, "f0": 110.0 * 2 ** (1.5 / 12), "scale": 1.03}
    chars["M3"] = sv.make_speaker("male", rng, f0=95.0, scale=0.97)
    chars["F1"] = sv.make_speaker("female", rng, f0=210.0)
    chars["F2"] = sv.make_speaker("female", rng, f0=225.0)
    chars["F3_low"] = sv.make_speaker("female", rng, f0=175.0)
    voices = [VoiceRef("edge", f"v_{g}{i}", g) for g in ("male", "female", "neutral") for i in range(3)]
    prov = FakeProvider("edge", voices=voices)
    binds = MemoryBindings()
    scope = f"series:{SERIES}"
    cid_of = {}          # (episode, truth) -> cid
    voice_of = {}
    pend = 0; total = 0
    td = Path(tempfile.mkdtemp())
    for ep in range(1, EPISODES + 1):
        present = [n for n in chars if rng.random() < 0.8] or ["M1"]
        profs, verd, truth_of = {}, {}, {}
        for n in present:
            pcm = np.concatenate([sv.utterance(chars[n], rng, 4.0, -30.0 - float(rng.uniform(0, 8))) for _ in range(2)])
            p, v = profile(pcm, [(0, 4), (4, 8)])
            if p is None:
                continue
            profs[n] = p; verd[n] = v
        ids = ch.resolve(SERIES, profs, ep)
        for n, cid in ids.items():
            cid_of[(ep, n)] = cid; total += 1
            row = ch.get(cid)
            if row and row["speaker_uncertain"]:
                pend += 1
        infos = {f"c{cid}": SpeakerInfo(verd[n].label if verd[n].label in ("male", "female") else "neutral", 0.8, 8,
                                        verdict=verd[n].label, pending=bool((ch.get(cid) or {}).get("speaker_uncertain")))
                 for n, cid in ids.items()}
        m = mk([prov], {}, bindings=binds)
        plan = m.plan(scope, infos, "uz", {k: 100 for k in infos})
        for n, cid in ids.items():
            vs = plan.get(f"c{cid}") or []
            voice_of.setdefault(cid, []).append(vs[0].ref if vs else None)
    by_truth, by_cid = {}, {}
    for (ep, n), cid in cid_of.items():
        by_truth.setdefault(n, set()).add(cid); by_cid.setdefault(cid, set()).add(n)
    res = {"data": "SYNTHETIC — real audio EMAS", "episodes": EPISODES, "appearances": total, "provisional_appearances": pend,
           "characters_true": len(chars), "cids_created": len({c for c in cid_of.values()}),
           "truth_to_cids": {n: sorted(v) for n, v in by_truth.items()},
           "truths_with_single_id": sum(1 for v in by_truth.values() if len(v) == 1), "truths_seen": len(by_truth),
           "wrong_merges(cid containing >1 true char)": [{"cid": c, "chars": sorted(v)} for c, v in by_cid.items() if len(v) > 1],
           "voice_stability": {str(c): sorted({x for x in v if x}) for c, v in voice_of.items()},
           "cids_with_more_than_one_voice": sum(1 for v in voice_of.values() if len({x for x in v if x}) > 1),
           "cids_without_voice_in_some_episode": sum(1 for v in voice_of.values() if any(x is None for x in v))}
    # TTS-chiqish tekshiruvi: stend-in "TTS" = personajning o'z ovozi (bir xil) vs boshqa ovoz
    same_flags = other_flags = same_n = other_n = 0
    for n in ("M1", "M3", "F1"):
        key, vref = f"c_{n}", f"edge:{n}"
        for k in range(4):
            p = td / f"{n}_{k}.wav"
            with wave.open(str(p), "wb") as w:
                w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(sv.utterance(chars[n], rng, 3.0).astype("<i2").tobytes())
            r = voicecheck.check_clips(scope, key, vref, "", [p])
            if k > 0:
                same_n += 1; same_flags += bool(r["flags"])
        q = td / f"{n}_other.wav"
        oth = sv.make_speaker("female" if n.startswith("M") else "male", rng)
        with wave.open(str(q), "wb") as w:
            w.setnchannels(1); w.setsampwidth(2); w.setframerate(8000); w.writeframes(sv.utterance(oth, rng, 3.0).astype("<i2").tobytes())
        r = voicecheck.check_clips(scope, key, vref, "", [q])
        other_n += 1; other_flags += bool(r["flags"])
    res["tts_verify_same_voice_false_flag"] = f"{same_flags}/{same_n}"
    res["tts_verify_different_voice_flagged"] = f"{other_flags}/{other_n}"
    json.dump(res, open("reports_data/consistency_eval_v610.json", "w"), indent=1)
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
