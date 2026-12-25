"""v6.11 — VIDEOLAR ARO PERSONAJ IDENTIFIKATSIYASI (SOURCE SPEAKER ID).

Savol: yangi videodagi spiker serialning ilgari ko'rilgan personajlaridan biri-mi? Natija: MATCH / NEW / UNCERTAIN.

QOIDA: faqat ovoz o'xshashligi bilan birlashtirilmaydi. MATCH uchun ovoz (qat'iy chegaralar) VA ovozdan MUSTAQIL kamida bitta
tasdiq kerak: dialog konteksti (murojaat qilingan ismlar, so'zlar, birga gaplashadigan personajlar), yoki personaj tarixi (>=2 ta
barqaror ko'rinish) + epizod qo'shniligi, yoki vizual identifikator (ulangan bo'lsa). Aks holda UNCERTAIN (vaqtinchalik personaj + "ehtimol c<ID>").

Ovoz o'zgargan bo'lishi mumkin (boshqa aktyor / AI ovozi / boshqa registr): ovoz mos kelmasa-yu, kontekst kuchli bo'lsa natija
MATCH EMAS, UNCERTAIN + hint (admin /charmerge bilan tasdiqlaydi; shunda yangi ovoz personajning yangi 'variant'i bo'lib saqlanadi).
Jins verdikti nomuvofiqligi (erkak personaj ayol registrida) rad etish sababi EMAS va dublyaj ovozini o'zgartirmaydi.

Bu modul faqat QAROR chiqaradi (db/TTSga tegmaydi); saqlash — characters.resolve, ovoz — dubvoice/tts.manager.
DIQQAT: chegaralar sintetik ma'lumotda sozlangan; haqiqiy yorliqli videolarda aniqlik O'LCHANMAGAN (NOT VERIFIED)."""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass, field

import speaker_embed

MATCH, NEW, UNCERTAIN = "MATCH", "NEW", "UNCERTAIN"
F0_TOL, DF_TOL = 0.12, 0.05            # ovoz darvozalari (v6.6 bilan bir xil)
MIN_SEC = 3.0                          # shundan kam nutqda NEW/MATCH qat'iy qaror yo'q -> UNCERTAIN
V_MATCH_NEURAL, V_MATCH_CLASSIC = 0.55, 0.70
NV_MIN = 0.50                          # ovozdan mustaqil tasdiq minimal darajasi
MARGIN = 0.12                          # MATCH nomzodi ikkinchisidan shuncha yaxshi bo'lishi kerak
V_PLAUSIBLE, CTX_PLAUSIBLE = 0.40, 0.50
MAX_VARIANTS = 8
_NAME_RE = re.compile(r"[A-ZА-ЯЁЎҚҒҲ][A-Za-zА-Яа-яЁёЎўҚқҒғҲҳ'’ʻ`-]{2,}")
_STOP = {"The", "This", "That", "What", "When", "Where", "Why", "How", "But", "And", "Yes", "Not", "You", "Your", "They", "She", "Her", "His",
         "Okay", "Well", "Now", "Hey", "Oh", "Что", "Это", "Как", "Вот", "Нет", "Да", "Hamma", "Lekin", "Mana", "Yoq", "Ha"}


# ------------------------------------------------------------------ kontekst (dialogdan) — ovozdan mustaqil dalil
def script_of(text: str) -> str:
    c = Counter()
    for ch in text:
        if not ch.isalpha():
            continue
        o = ord(ch)
        c["cyr" if 0x400 <= o <= 0x4FF else "cjk" if 0x3040 <= o <= 0x9FFF or 0xAC00 <= o <= 0xD7AF else "arab" if 0x600 <= o <= 0x6FF
          else "lat" if o < 0x250 else "oth"] += 1
    return c.most_common(1)[0][0] if c else ""


_TR = dict(zip("абвгдежзийклмнопрстуфхцчшщыэюяёўқғҳ", ["a", "b", "v", "g", "d", "e", "zh", "z", "i", "y", "k", "l", "m", "n", "o", "p", "r", "s", "t", "u", "f", "kh", "ts",
                                                    "ch", "sh", "sch", "y", "e", "yu", "ya", "yo", "o", "q", "g", "h"]))


def _norm_name(n: str) -> str:
    """Kirill ismlarni lotinga o'giradi (Анна -> anna), ' belgilarini olib tashlaydi: turli yozuvdagi dialoglarda ism solishtirilsin."""
    return "".join(_TR.get(ch, ch) for ch in n.lower()).replace("'", "").replace("’", "").replace("ʻ", "").replace("`", "")


def _names(text: str) -> list[str]:
    out = []
    for m in _NAME_RE.finditer(text):
        if m.group(0) in _STOP:
            continue
        pre = text[:m.start()].rstrip()
        sentence_start = (not pre) or pre[-1] in ".!?…-—\"«“"
        if sentence_start and not text[m.end():m.end() + 1] == ",":
            continue                           # gap boshidagi bosh harf ism emas (faqat "Anna, ..." murojaati hisobga olinadi)
        out.append(_norm_name(m.group(0)))
    return out


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[^\W\d_]{3,}", text.lower()) if w]


def build_context(speakers: list[str], texts: list[str], durs: list[float] | None = None) -> dict[str, dict]:
    """label -> kontekst: names_to (yonma-yon gaplarda unga murojaat qilingan ismlar), names_self, words, rate, script, n_lines."""
    out: dict[str, dict] = {}
    for i, (sp, tx) in enumerate(zip(speakers, texts)):
        c = out.setdefault(sp, {"names_to": Counter(), "names_self": Counter(), "words": Counter(), "chars": 0, "sec": 0.0, "n": 0, "scripts": Counter()})
        tx = tx or ""
        c["names_self"].update(_names(tx))
        c["words"].update(_words(tx))
        c["chars"] += sum(ch.isalnum() for ch in tx)
        c["sec"] += (durs[i] if durs and i < len(durs) else 1.0)
        c["n"] += 1
        sc = script_of(tx)
        if sc:
            c["scripts"][sc] += 1
        for j in (i - 1, i + 1):               # qo'shni gaplardagi ismlar — ko'pincha shu spikerga murojaat
            if 0 <= j < len(speakers) and speakers[j] != sp:
                c["names_to"].update(_names(texts[j] or ""))
    return {sp: _pack(c) for sp, c in out.items()}


def _pack(c: dict) -> dict:
    return {"names_to": dict(c["names_to"].most_common(40)), "names_self": dict(c["names_self"].most_common(40)),
            "words": dict(c["words"].most_common(80)), "rate": round(c["chars"] / c["sec"], 2) if c["sec"] > 0 else 0.0,
            "script": c["scripts"].most_common(1)[0][0] if c["scripts"] else "", "n": c["n"]}


def merge_context(old: dict | None, new: dict | None) -> dict:
    if not old:
        return new or {}
    if not new:
        return old
    out = dict(old)
    for k in ("names_to", "names_self", "words"):
        c = Counter(old.get(k) or {})
        c.update(new.get(k) or {})
        out[k] = dict(c.most_common(120 if k == "words" else 60))
    n0, n1 = old.get("n", 0), new.get("n", 0)
    out["rate"] = round((old.get("rate", 0) * n0 + new.get("rate", 0) * n1) / max(n0 + n1, 1), 2)
    out["n"] = n0 + n1
    out["script"] = new.get("script") or old.get("script", "")
    out["cooccur"] = old.get("cooccur", {})
    return out


def _cos(a: dict, b: dict) -> float:
    shared = set(a) & set(b)
    if not shared:
        return 0.0
    num = sum(a[k] * b[k] for k in shared)
    return num / (math.sqrt(sum(v * v for v in a.values())) * math.sqrt(sum(v * v for v in b.values())) + 1e-9)


def context_scores(new: dict | None, old: dict | None) -> dict:
    """Ikki kontekst orasidagi mustaqil dalil ballari — kosinus o'xshashlik (0..1) yoki None (hisoblab bo'lmaydi). Ular nomzodlar orasida
    farqlovchi bo'lishi kerak (decide ichida `_discriminate`): hammaga teng o'xshash dalil tasdiq emas."""
    r = {"names": None, "lexicon": None, "style": None}
    if not new or not old:
        return r
    if sum((new.get("names_to") or {}).values()) >= 2 and sum((old.get("names_to") or {}).values()) >= 2:
        r["names"] = _cos(new["names_to"], old["names_to"])
    same_script = new.get("script") and new.get("script") == old.get("script")
    if (same_script and sum((new.get("words") or {}).values()) >= 40 and sum((old.get("words") or {}).values()) >= 40
            and len(new["words"]) >= 6 and len(old["words"]) >= 6):    # turli yozuv bo'lsa yoki so'z kam bo'lsa leksika solishtirilmaydi (shovqin)
        r["lexicon"] = _cos(new["words"], old["words"])
    if new.get("rate") and old.get("rate"):
        r["style"] = max(0.0, 1 - abs(math.log(new["rate"] / old["rate"])) / 0.35)
    return r


def _discriminate(vals: list, gain: float = 0.2, floor: float = 0.5) -> list:
    """Nomzodlar bo'yicha ball ro'yxati (None bo'lishi mumkin) -> farqlovchi ball: boshqa nomzodlardan qanchalik ustun.
    Yagona nomzod bo'lsa: mutlaq ball >= 0.75 bo'lsagina hisobga olinadi (yagona solishtirish bazasi yo'q — ehtiyotkor)."""
    out = []
    for i, v in enumerate(vals):
        if v is None:
            out.append(None)
            continue
        others = [x for j, x in enumerate(vals) if j != i and x is not None]
        if others:
            out.append(max(0.0, min(1.0, (v - max(others)) / gain)) if v >= floor else 0.0)
        else:
            out.append(v if v >= 0.75 else 0.0)
    return out


# ------------------------------------------------------------------ ovoz dalili
def voice_score(p, variants: list[dict], neural: bool = False) -> tuple[float, bool, int]:
    """(ball 0..1, darvozalardan o'tdimi, eng yaqin variant indeksi). Har variant alohida tekshiriladi (ovoz o'zgarishi tarixi)."""
    best = (False, 0.0, -1)                    # (darvozadan o'tdi, ball, indeks): avval darvozadan o'tganlar, keyin ball
    for i, v in enumerate(variants):
        if p.f0 <= 0 or (v.get("f0") or 0) <= 0:
            continue
        d0 = abs(math.log(p.f0 / v["f0"]))
        comps = [max(0.0, 1 - d0 / F0_TOL)]
        ok = d0 <= F0_TOL
        if p.df > 0 and (v.get("df") or 0) > 0:
            d1 = abs(math.log(p.df / v["df"]))
            comps.append(max(0.0, 1 - d1 / DF_TOL))
            ok = ok and d1 <= DF_TOL
        ve = v.get("emb")
        ed = speaker_embed.distance(p.emb, speaker_embed.from_json(ve) if isinstance(ve, str) else ve)
        if ed is not None:
            comps += [max(0.0, 1 - ed / speaker_embed.EMB_MAX)] * 2
            ok = ok and ed <= speaker_embed.EMB_MAX
        cur = (ok, sum(comps) / len(comps), i)
        if cur[:2] > best[:2]:
            best = cur
    return best[1], best[0], best[2]


@dataclass
class Decision:
    kind: str = UNCERTAIN
    cid: int | None = None
    hint: int | None = None
    score: float = 0.0
    reasons: list = field(default_factory=list)
    evidence: dict = field(default_factory=dict)
    ranking: list = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"kind": self.kind, "cid": self.cid, "hint": self.hint, "score": round(self.score, 3), "reasons": list(self.reasons),
                "evidence": self.evidence, "ranking": self.ranking[:4]}


def _history(cand: dict, episode: int) -> tuple[float, float]:
    """(tarix ballari, metadata ballari). Tarix: tasdiqlangan ko'rinishlar soni; metadata: epizod qo'shniligi."""
    sp = cand["_sp"]
    n_good = max(int(sp.get("n_match", 0)), int(sp.get("n_confirmed", 0)))      # tasdiqlangan ko'rinishlar (NEW=1, MATCH/admin +1)
    hist = min(1.0, n_good / 3.0)
    last = sp.get("last_episode")
    meta = 0.2
    if episode and last:
        meta = 1.0 if abs(int(episode) - int(last)) <= 1 else 0.5 if abs(int(episode) - int(last)) <= 3 else 0.2
    return hist, meta


def decide(p, rows: list[dict], used: set, episode: int = 0, ctx: dict | None = None, resolved_here: list[int] | None = None,
           neural: bool = False, visual: str | None = None) -> Decision:
    """p — characters.Profile (f0, df, emb, seconds, gender, + ixtiyoriy quality_low). rows — characters qatorlari (_sp ustuni: source_profile dict)."""
    d = Decision()
    raw = []
    for r in rows:
        if r["character_id"] in used:
            continue
        sp = r.get("_sp") or {}
        variants = list(sp.get("variants") or [])
        if not variants and (r.get("f0") or 0) > 0:      # v6.10 dan qolgan qator: faqat agregat profil
            variants = [{"f0": r["f0"], "df": r.get("df") or 0, "emb": r.get("speaker_embedding") or ""}]
        vs, ok, vi = voice_score(p, variants, neural)
        cs = context_scores(ctx, sp.get("context"))
        cc = (sp.get("context") or {}).get("cooccur") or {}
        co = (sum(1 for x in resolved_here if str(x) in cc) / len(resolved_here)) if resolved_here else None
        vis = (1.0 if visual == sp["visual"] else 0.0) if (visual and sp.get("visual")) else None
        raw.append((r, sp, vs, ok, cs, co, vis))
    dn = _discriminate([x[4]["names"] for x in raw])
    dl = _discriminate([x[4]["lexicon"] for x in raw], gain=0.35, floor=0.6)      # leksika shovqinli dalil: kattaroq farq talab qilinadi
    dco = _discriminate([x[5] for x in raw])
    cands = []
    for k, (r, sp, vs, ok, cs, co, vis) in enumerate(raw):
        hist, meta = _history(dict(r, _sp=sp), episode)
        ctx_best = max([x for x in (dn[k], dl[k], dco[k], vis) if x is not None] or [0.0])
        nv = max(ctx_best, hist * meta)
        score = 0.5 * vs + 0.4 * nv + 0.1 * (cs["style"] or 0.0)
        ev = {"voice": round(vs, 3), "voice_gates_ok": ok, "names": _r(cs["names"]), "names_disc": _r(dn[k]), "lexicon": _r(cs["lexicon"]),
              "lexicon_disc": _r(dl[k]), "style": _r(cs["style"]), "cooccur": _r(co), "cooccur_disc": _r(dco[k]), "history": round(hist, 3),
              "metadata": round(meta, 3), "visual": _r(vis), "non_voice": round(nv, 3)}
        cands.append({"cid": r["character_id"], "score": score, "ev": ev, "voice": vs, "ok": ok, "nv": nv, "ctx": ctx_best})
    cands.sort(key=lambda c: -c["score"])
    d.ranking = [{"cid": c["cid"], "score": round(c["score"], 3)} for c in cands]
    d.score = cands[0]["score"] if cands else 0.0
    vmin = V_MATCH_NEURAL if neural else V_MATCH_CLASSIC
    low_q = bool(getattr(p, "quality_low", False))
    enough = p.seconds >= MIN_SEC and p.f0 > 0 and not low_q
    if not enough:
        d.reasons.append("dalil kam: " + ("past audio sifati" if low_q else f"nutq {p.seconds:.1f}s<{MIN_SEC:.0f}s yoki F0 yo'q"))
        if cands and (cands[0]["voice"] >= V_PLAUSIBLE or cands[0]["ctx"] >= CTX_PLAUSIBLE):
            d.hint, d.evidence = cands[0]["cid"], cands[0]["ev"]
        return d
    ok = [c for c in cands if c["ok"] and c["voice"] >= vmin and c["nv"] >= NV_MIN]
    if ok:
        top = ok[0]
        if top["ctx"] < NV_MIN and any(c is not top and c["ok"] for c in cands):
            d.reasons.append("faqat tarix/ovoz tasdiqlaydi, lekin ovozi o'xshash boshqa personaj ham bor — birlashtirilmaydi")
            d.hint, d.evidence = top["cid"], top["ev"]
            return d
        second = cands[1]["score"] if len(cands) > 1 and cands[1]["cid"] != top["cid"] else (cands[0]["score"] if cands[0]["cid"] != top["cid"] else 0.0)
        if top["score"] - second >= MARGIN or len(cands) == 1:
            d.kind, d.cid, d.score, d.evidence = MATCH, top["cid"], top["score"], top["ev"]
            d.reasons.append("ovoz + ovozdan mustaqil tasdiq (kontekst/tarix/metadata)")
            return d
        d.reasons.append("bir nechta teng nomzod")
        d.hint, d.evidence = top["cid"], top["ev"]
        return d
    if cands:
        top = cands[0]
        if top["ok"] and top["voice"] >= vmin and top["nv"] < NV_MIN:
            d.reasons.append("faqat ovoz o'xshash — mustaqil tasdiq yo'q (birlashtirilmaydi)")
            d.hint, d.evidence = top["cid"], top["ev"]
            return d
        best_ctx = max(cands, key=lambda c: c["ctx"])
        if best_ctx["ctx"] >= 0.6 and not best_ctx["ok"]:
            d.reasons.append("kontekst mos, ovoz mos emas — ovoz o'zgargan bo'lishi mumkin (admin tasdig'i)")
            d.hint, d.evidence = best_ctx["cid"], best_ctx["ev"]
            return d
        if top["voice"] >= V_PLAUSIBLE or top["ctx"] >= CTX_PLAUSIBLE:
            d.reasons.append("qisman o'xshash — aniq emas")
            d.hint, d.evidence = top["cid"], top["ev"]
            return d
    d.kind = NEW
    d.reasons.append("birinchi personaj" if not rows else "hech bir personaj ovoz ham, kontekst ham bo'yicha mos emas")
    return d


def _r(x):
    return None if x is None else round(float(x), 3)


# ------------------------------------------------------------------ source profile (personaj tarixi)
def new_variant(p, video_key: str = "", episode: int = 0, verdict: str = "", backend: str = "", how: str = "") -> dict:
    return {"video": video_key, "episode": int(episode or 0), "f0": round(p.f0, 2), "df": round(p.df, 4), "emb": speaker_embed.to_json(p.emb),
            "seconds": round(p.seconds, 2), "verdict": verdict or "", "backend": backend, "how": how}


def add_variant(sp: dict, variant: dict, ctx: dict | None, confirmed: bool, visual: str | None = None) -> dict:
    sp = dict(sp or {})
    vs = list(sp.get("variants") or [])
    vs = [v for v in vs if not (v.get("video") and v["video"] == variant["video"])]       # bir video — bir variant
    vs.append(variant)
    sp["variants"] = vs[-MAX_VARIANTS:]
    sp["context"] = merge_context(sp.get("context"), ctx)
    if confirmed:
        sp["n_confirmed"] = int(sp.get("n_confirmed", 0)) + 1
        sp["n_match"] = int(sp.get("n_match", 0)) + 1
    if variant.get("episode"):
        sp["last_episode"] = variant["episode"]
    if visual:
        sp["visual"] = visual
    return sp


def gender_status(sp: dict) -> str:
    """Personajning MANBA ovozi bo'yicha jins holati (dublyaj ovozi jinsidan ALOHIDA): male | female | conflict | uncertain."""
    vs = [v.get("verdict") for v in (sp or {}).get("variants", []) if v.get("verdict") in ("male", "female")]
    if not vs:
        return "uncertain"
    m, f = vs.count("male"), vs.count("female")
    if m and f:
        return "conflict"                      # turli videolarda turli registr — jins statusi ISHONCHSIZ, dublyaj ovozi o'zgarmaydi
    return "male" if m else "female"


def add_cooccur(sp: dict, others: list[int]) -> dict:
    sp = dict(sp or {})
    ctx = dict(sp.get("context") or {})
    co = dict(ctx.get("cooccur") or {})
    for o in others:
        co[str(o)] = co.get(str(o), 0) + 1
    ctx["cooccur"] = co
    sp["context"] = ctx
    return sp
