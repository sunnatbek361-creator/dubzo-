"""v6.11: SINTETIK ovoz-ball taqsimoti — bir xil aktyor (turli sahna) vs turli aktyor (bir xil jins) vs o'xshash juftlik. V_MATCH chegarasini tanlash uchun.
HAQIQIY ma'lumot EMAS (synthvoice). python3 scripts/eval_voice_scores_v611.py > reports_data/voice_scores_v611.json"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import numpy as np
import synthscenes as ss, crossid, characters as ch, speaker_embed
import logging; logging.disable(logging.CRITICAL)

def prof(rng, actors, n_turns=8):
    cs = [ss.Char(i, rng, a) for i, a in enumerate(actors)]
    turns = [cs[i % len(cs)] for i in range(n_turns * len(cs))]
    sc = ss.scene(turns, rng, with_context=False)
    vp = ss.analyze(sc)
    out = {}
    for c in cs:
        lab = sc["labels"][c.idx]
        out[c.idx] = ss.profiles(vp, {lab})[lab]
    return out

def vs(p, q):
    v = {"f0": q.f0, "df": q.df, "emb": speaker_embed.to_json(q.emb)}
    s, ok, _ = crossid.voice_score(p, [v])
    return s, ok

def main(n=int(os.environ.get("N", "14")), seed=11):
    rng = np.random.default_rng(seed)
    same, diff, sim = {"male": [], "female": []}, {"male": [], "female": []}, {"male": [], "female": []}
    for _ in range(n):
        for kind in ("male", "female"):
            a = ss.Actor(kind, rng); b = ss.Actor(kind, rng)
            c = ss.Actor(kind, rng, f0=a.spk["f0"] * 2 ** (1.5 / 12), scale=a.spk["scale"] * 1.03)
            p1 = prof(rng, [a, b, c]); p2 = prof(rng, [a, b, c])
            same[kind].append(vs(p1[0], p2[0])); diff[kind].append(vs(p1[0], p2[1])); sim[kind].append(vs(p1[0], p2[2]))
    def summ(rows):
        sc = np.array([r[0] for r in rows]); ok = np.array([r[1] for r in rows])
        return {"n": len(rows), "mean": round(float(sc.mean()), 3), "p10": round(float(np.percentile(sc, 10)), 3), "p50": round(float(np.percentile(sc, 50)), 3),
                "p90": round(float(np.percentile(sc, 90)), 3), "gates_ok_rate": round(float(ok.mean()), 3)}
    out = {"DATA": "SYNTHETIC (synthvoice), NOT real speech", "backend": "mfcc_stat"}
    for kind in ("male", "female"):
        out[kind] = {"same_actor": summ(same[kind]), "different_actor": summ(diff[kind]), "similar_actor_1.5st_3pct": summ(sim[kind])}
    thr = {}
    for t in (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8):
        r = {"threshold": t}
        for kind in ("male", "female"):
            r[kind] = {"same_pass": round(float(np.mean([s >= t and ok for s, ok in same[kind]])), 3),
                       "diff_pass": round(float(np.mean([s >= t and ok for s, ok in diff[kind]])), 3),
                       "similar_pass": round(float(np.mean([s >= t and ok for s, ok in sim[kind]])), 3)}
        thr[str(t)] = r
    out["thresholds"] = thr
    print(json.dumps(out, indent=1, ensure_ascii=False))

if __name__ == "__main__":
    main()
