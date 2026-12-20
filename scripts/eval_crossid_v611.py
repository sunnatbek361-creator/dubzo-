"""v6.11: videolar aro personaj identifikatsiyasi — SINTETIK stsenariylar (synthvoice audio + shablon dialog). HAQIQIY aniqlik EMAS.
Har stsenariy: 1-video -> personajlar yaratiladi; 2-video (ovoz/til/shovqin o'zgargan) -> har personaj uchun MATCH(to'g'ri) | MATCH(NOTO'G'RI) | NEW | UNCERTAIN(hint to'g'ri/noto'g'ri/yo'q).
  N=5 python3 scripts/eval_crossid_v611.py > reports_data/crossid_eval_v611.json"""
import json, os, sys, collections, itertools
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x"); os.environ.setdefault("DB_PATH", ":memory:")
import logging; logging.disable(logging.CRITICAL)
import numpy as np
import db, characters as ch, synthscenes as ss

_sid = itertools.count(100)


def mk_chars(rng, kinds, flat=False, f0r=None):
    out = []
    for i, k in enumerate(kinds):
        f0 = float(rng.uniform(*f0r[i])) if f0r and f0r[i] else None
        out.append(ss.Char(i, rng, ss.Actor(k, rng, f0=f0, flat=flat)))
    return out


def turns_for(cs, rng, per=6):
    t = [c for c in cs for _ in range(per)]
    rng.shuffle(t)
    return t


def episode(sid, ep, cs, rng, **kw):
    sc = ss.scene(turns_for(cs, rng, kw.pop("per", 6)), rng, **kw)
    vp = ss.analyze(sc)
    res = ch.resolve(sid, ss.profiles(vp), ep)
    return {c.idx: res[sc["labels"][c.idx]] for c in cs}, vp


def classify(sid, cid1, cid2):
    """-> {char_idx: etiket}"""
    out = {}
    rows = {r["character_id"]: r for r in ch.list_chars(sid)}
    for idx, cid in cid2.items():
        if cid in cid1.values():
            out[idx] = "MATCH_correct" if cid1[idx] == cid else "MATCH_WRONG"
        else:
            dec = json.loads(rows[cid]["crossid_json"] or "{}")
            kind = dec.get("kind", "NEW")
            if kind == "UNCERTAIN":
                h = dec.get("hint")
                out[idx] = "UNCERTAIN_hint_correct" if h == cid1[idx] else ("UNCERTAIN_hint_other" if h else "UNCERTAIN_no_hint")
            else:
                out[idx] = "NEW"
    return out


def shift_actor(c, rng, st):
    from synthscenes import Actor
    a = Actor(c.actor.kind, rng, f0=c.actor.spk["f0"] * 2 ** (st / 12.0), scale=c.actor.spk["scale"] * (1 + 0.04 * np.sign(st)))
    c2 = ss.Char(c.idx, rng, a); c2.words, c2.name_i = c.words, c.name_i
    return c2


def scenario(name, n, seed):
    tally = collections.Counter()
    for t in range(n):
        rng = np.random.default_rng(seed + t)
        sid = next(_sid)
        kw1, kw2, cs2 = {}, {}, None
        if name == "A_same_char_different_voice":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = [shift_actor(c, rng, 5 if c.idx % 2 == 0 else -5) for c in cs]
        elif name == "B_different_char_similar_voice":
            cs = mk_chars(rng, ["male", "female"])
            x = cs[0]; y = ss.Char(2, rng, ss.Actor("male", rng, f0=x.actor.spk["f0"] * 2 ** (1.5 / 12), scale=x.actor.spk["scale"] * 1.03))
            cs2 = [cs[1], y]                        # 2-videoda X yo'q, o'rniga o'xshash ovozli YANGI personaj Y
        elif name == "C_same_gender_characters":
            cs = mk_chars(rng, ["male", "male", "male"]); cs2 = cs
        elif name == "D_unusual_register":
            cs = mk_chars(rng, ["male", "female", "male"], f0r=[(150, 175), (165, 185), None]); cs2 = cs
        elif name == "E_ai_like_flat_voices":
            cs = mk_chars(rng, ["male", "female", "male"], flat=True); cs2 = cs
        elif name == "F_multilingual_uz_to_en":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = cs; kw1, kw2 = {"lang": "uz"}, {"lang": "en"}
        elif name == "F_multilingual_uz_to_ru":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = cs; kw1, kw2 = {"lang": "uz"}, {"lang": "ru"}
        elif name == "G_noise":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = cs; kw2 = {"noise_db": -6.0}
        elif name == "G_overlap":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = cs; kw2 = {"overlap": True}
        elif name == "I_no_dialog_context":
            cs = mk_chars(rng, ["male", "female", "male"]); cs2 = cs; kw1 = kw2 = {"with_context": False}
        else:
            raise ValueError(name)
        c1, _ = episode(sid, 1, cs, rng, **dict(kw1))
        c2, _ = episode(sid, 2, cs2, rng, **dict(kw2))
        if name == "B_different_char_similar_voice":
            # 2-videoda: idx1 = ilgari ko'rilgan ayol personaj (to'g'ri MATCH kutiladi); idx2 = YANGI personaj Y (X ga o'xshash ovoz) — X ning id sini olsa NOTO'G'RI birlashtirish
            lab = classify(sid, {1: c1[1], 2: c1[0]}, {1: c2[1], 2: c2[2]})
            if lab[2] == "MATCH_correct":
                lab[2] = "MATCH_WRONG"
            elif lab[2] == "UNCERTAIN_hint_correct":
                lab[2] = "NEWchar_flagged_probably_X"       # hint X ga ishora qiladi (ovoz o'xshash), lekin birlashtirilmadi
        else:
            lab = classify(sid, c1, c2)
        for v in lab.values():
            tally[v] += 1
    return dict(tally)


def multi_episode(policy, n, seed, eps=6):
    out = collections.Counter(); ids = []
    for t in range(n):
        rng = np.random.default_rng(seed + t)
        db.set_setting("char_match_policy", policy)
        sid = next(_sid)
        cs = mk_chars(rng, ["male", "female", "male", "female"])
        first = None
        for ep in range(1, eps + 1):
            c, _ = episode(sid, ep, cs, rng, per=5)
            if first is None:
                first = c
            else:
                for idx, cid in c.items():
                    out["MATCH_correct" if cid == first[idx] else "MATCH_WRONG" if cid in first.values() else "other_id"] += 1
        ids.append(len(ch.list_chars(sid)))
    db.set_setting("char_match_policy", "")
    return {**dict(out), "characters_created_per_series(true=4)": ids}


SEED = int(os.environ.get("SEED", "1000"))


def main():
    n = int(os.environ.get("N", "5"))
    names = ["A_same_char_different_voice", "B_different_char_similar_voice", "C_same_gender_characters", "D_unusual_register", "E_ai_like_flat_voices",
             "F_multilingual_uz_to_en", "F_multilingual_uz_to_ru", "G_noise", "G_overlap", "I_no_dialog_context"]
    only = os.environ.get("ONLY")
    out = {"DATA": "SYNTHETIC audio (synthvoice) + templated dialogs — NOT real speech/real series", "trials_per_scenario": n, "seed_base": SEED, "backend": "mfcc_stat (non-neural)"}
    for nm in names:
        if only and only not in nm:
            continue
        out[nm] = scenario(nm, n, SEED)
    if not only or only == "H":
        out["H_multi_episode_evidence"] = multi_episode("evidence", max(2, n // 2), SEED + 1000)
        out["H_multi_episode_strict_v610"] = multi_episode("strict", max(2, n // 2), SEED + 1000)
    print(json.dumps(out, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main()
