"""v6.11 — SINTETIK sahna generatori (FAQAT sinov/baholash). Personajlar, aktyor ovozlari (synthvoice), shablon dialoglar (uz/en/ru).
DIQQAT: audio va matn ikkalasi SINTETIK — natijalar identifikatsiya MANTIG'ining nazorat ostidagi tekshiruvi; HAQIQIY kino/AI-video aniqligi EMAS.
Dialog shablonli: personajga xos so'zlar va murojaat ismlari BILA TURIB qo'yilgan — kontekst dalilining haqiqiy foydasi O'LCHANMAGAN."""
from __future__ import annotations

import numpy as np

import synthvoice as sv

LEX = {
    "uz": ["bugun", "ketdik", "yaxshi", "kerak", "qani", "nega", "mening", "uyga", "tezroq", "ishonaman", "xavotir", "kutaman", "gapir", "eshit", "ayt",
           "mashina", "yo'l", "kecha", "ertaga", "doim", "hech", "qachon", "senga", "menga", "birga", "ketamiz", "keldi", "bordi", "qaytdi", "boshla"],
    "en": ["today", "going", "right", "need", "come", "why", "mine", "home", "faster", "believe", "worry", "waiting", "speak", "listen", "tell",
           "car", "road", "yesterday", "tomorrow", "always", "never", "ever", "with", "together", "leave", "arrived", "went", "back", "start", "stop"],
    "ru": ["сегодня", "идём", "хорошо", "нужно", "давай", "почему", "мой", "домой", "быстрее", "верю", "волнуюсь", "жду", "говори", "слушай", "скажи",
           "машина", "дорога", "вчера", "завтра", "всегда", "никогда", "вместе", "уйдём", "пришёл", "ушёл", "вернулся", "начни", "стоп", "правда", "время"],
}
NAMES = {"uz": ["Anvar", "Dilnoza", "Sardor", "Malika", "Bobur", "Zilola"], "en": ["Anvar", "Dilnoza", "Sardor", "Malika", "Bobur", "Zilola"],
         "ru": ["Анвар", "Дилноза", "Сардор", "Малика", "Бобур", "Зилола"]}


class Actor:
    def __init__(self, kind: str, rng, f0=None, scale=None, flat=False):
        self.spk = sv.make_speaker(kind, rng, f0=f0, scale=scale)
        self.spk["flat"] = flat
        self.kind = kind


class Char:
    """Personaj: nomi (boshqalar murojaat qiladi), shaxsiy leksika indekslari, aktyor (har video uchun o'zgarishi mumkin)."""
    def __init__(self, idx: int, rng, actor: Actor):
        self.idx, self.name_i, self.actor = idx, idx % 6, actor
        self.words = sorted(rng.choice(30, size=12, replace=False).tolist())


def line(ch: Char, addressed: Char | None, rng, lang: str, with_context: bool = True) -> str:
    pool = [LEX[lang][i] for i in (ch.words if with_context else range(30))]
    ws = [str(w) for w in rng.choice(pool, size=7)]
    pre = (NAMES[lang][addressed.name_i] + ", ") if (addressed is not None and with_context) else ""
    txt = pre + " ".join(ws)
    return txt[0].upper() + txt[1:] + "."


def scene(turns: list[Char], rng, lang: str = "uz", utt_s: float = 2.6, with_context: bool = True, noise_db: float = -35.0, labels: dict | None = None,
          overlap: bool = False):
    """turns: gapirish tartibidagi personajlar. -> dict(pcm int16 8k, segments [(s,e,text)], speakers [label], texts, truth [Char.idx], labels {idx:label})."""
    ids = sorted({c.idx for c in turns})
    perm = list(rng.permutation(len(ids)))
    labels = labels or {i: f"S{perm[k] + 1}" for k, i in enumerate(ids)}       # yorliqlar har videoda aralashadi
    parts, segs, spk, texts, truth, t = [], [], [], [], [], 0.0
    prev = None
    for c in turns:
        tx = line(c, prev, rng, lang, with_context)
        x = sv.utterance(c.actor.spk, rng, utt_s, noise_db)
        if overlap:
            other = turns[(turns.index(c) + 1) % len(turns)]
            if other.idx != c.idx:
                x = np.clip(x.astype(np.int32) + sv.utterance(other.actor.spk, rng, utt_s, noise_db).astype(np.int32), -32768, 32767).astype(np.int16)
        parts.append(x)
        parts.append((rng.standard_normal(int(0.3 * sv.SR)) * 32767 * 0.5 * 10 ** (noise_db / 20)).clip(-32768, 32767).astype(np.int16))      # bo'shliqda ham foni shovqin (haqiqiy videodagidek)
        segs.append((t, t + utt_s, tx))
        spk.append(labels[c.idx]); texts.append(tx); truth.append(c.idx)
        t += utt_s + 0.3
        prev = c
    return {"pcm": np.concatenate(parts), "segments": segs, "speakers": spk, "texts": texts, "truth": truth, "labels": labels}


def analyze(sc: dict, use_cache: bool = False, workers: int = 1):
    """Haqiqiy kod yo'li (videoprofile): segment tahlili -> verdiktlar -> video profili. -> VideoProfile."""
    import array
    import videoprofile as vpf
    from voice_gender import analyze_speaker, formant_dispersion
    pcm = array.array("h", sc["pcm"].tolist()) if not isinstance(sc["pcm"], array.array) else sc["pcm"]
    durs = [e - s for s, e, _ in sc["segments"]]
    h, tb, em, info = vpf.analyze_segments(pcm, sc["segments"], analyze_speaker, formant_dispersion, workers=workers, use_cache=use_cache)
    vd, _ = vpf.verdicts_for(pcm, sc["segments"], sc["speakers"], workers=workers, use_cache=use_cache)
    return vpf.build(pcm, sc["segments"], sc["speakers"], sc["texts"], h, tb, em, vd, durs, video_key=vpf.digest(pcm))


def profiles(vp, label_filter=None) -> dict:
    """VideoProfile -> characters.Profile (tts_bridge._character_aliases bilan bir xil xaritalash)."""
    import characters
    import speaker_embed
    out = {}
    for lab, d in vp.speakers.items():
        if label_filter and lab not in label_filter:
            continue
        v = d["verdict"].get("label", "")
        out[lab] = characters.Profile(v if v in ("male", "female") else "neutral", 0.0, d["f0"], d["df"], d["seconds"], speaker_embed.from_json(d["emb"]),
                                      ctx=d["ctx"], verdict=v, quality_low=d["quality_low"], video_key=vp.key, backend=vp.backend.get("name", ""))
    return out
