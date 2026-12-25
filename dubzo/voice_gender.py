"""Erkak/ayol ovozini aniqlash va personajlarni ajratish (sof Python, numpy kerak emas).

Asosiy g'oyalar:
1. YIN (4 kHz) — oktava xatosiz: faqat F0 ANIQ yaxshiroq bo'lgan karrali lagga o'tadi
   (eski kod deyarli teng bo'lganda ham yarmiga tushirib, ayol ovozini erkak qilib qo'yardi).
2. Butun video bo'yicha moslashuvchan chegara: ikki guruh (past/yuqori) F0 ajratilsa, chegara o'rtasiga qo'yiladi.
3. Akustika LLM'dan ustun: LLM ovozni eshitmaydi, faqat matndan taxmin qiladi.
4. Bir personaj ichida jins bir xil bo'ladi (median F0 bo'yicha), aniq farq bo'lsa ikkiga bo'linadi.
"""
from __future__ import annotations

import math
from array import array

SR_Y = 4000          # YIN chastotasi (pcm 8 kHz dan har ikkinchi namuna)
W = 128              # oyna (32 ms)
TAU_MIN = 11         # ~364 Hz
TAU_MAX = 61         # ~66 Hz
DEFAULT_T = 162.0    # standart chegara (Hz)
MIN_FRAMES = 3


def _rms(samples) -> float:
    n = len(samples)
    return math.sqrt(sum(v * v for v in samples) / n) if n else 0.0


def yin_f0(fr8k, seg_rms: float) -> float | None:
    """Bitta kadr uchun F0 (Hz) yoki None."""
    x = fr8k[::2]
    if len(x) < W + TAU_MAX + 1:
        return None
    a = x[:W]
    if _rms(a) < max(seg_rms * 0.25, 90.0):
        return None

    cm = [1.0] * (TAU_MAX + 1)
    run = 0.0
    for tau in range(1, TAU_MAX + 1):
        d = 0.0
        for p, q in zip(a, x[tau:tau + W]):
            e = p - q
            d += e * e
        run += d
        cm[tau] = d * tau / run if run > 0.0 else 1.0

    tau = None
    for thr in (0.15, 0.25):
        t = TAU_MIN
        while t < TAU_MAX:
            if cm[t] < thr:
                while t + 1 <= TAU_MAX and cm[t + 1] < cm[t]:
                    t += 1
                tau = t
                break
            t += 1
        if tau is not None:
            break
    if tau is None:
        return None

    # Oktava tuzatish (faqat yuqoriga xato ehtimoli bor: F0 > 185 Hz) va karrali lag ANIQ yaxshiroq bo'lsagina.
    # Shovqin/musiqada yarim chastotaga "tuzatish" ayol ovozini erkak qilib yuborardi — shuning uchun qat'iy shart.
    for mult in (2, 3):
        m = tau * mult
        if SR_Y / tau > 185.0 and m < TAU_MAX - 1 and cm[m] < 0.30 * cm[tau] and cm[m] < 0.05:
            while m + 1 <= TAU_MAX and cm[m + 1] < cm[m]:
                m += 1
            tau = m
            break

    shift = 0.0
    if TAU_MIN < tau < TAU_MAX:
        s0, s1, s2 = cm[tau - 1], cm[tau], cm[tau + 1]
        den = 2.0 * (2.0 * s1 - s2 - s0)
        if abs(den) > 1e-9:
            shift = max(-1.0, min(1.0, (s2 - s0) / den))
    return SR_Y / (tau + shift)


def analyze_speaker(pcm: array, start: float, end: float) -> tuple[str | None, float | None, bool, float]:
    """(jins_taxmini, mediana_F0, ishonchli_mi, rms). Jins standart chegara bo'yicha — oxirgi qaror assign_speakers'da."""
    win = 400  # 50 ms @ 8 kHz
    a = max(0, int(start * 8000))
    b = min(int(end * 8000), len(pcm))
    if b - a < win:
        return None, None, False, 0.0
    seg = pcm[a:b]
    seg_rms = _rms(seg[::3])
    if seg_rms < 90.0:
        return None, None, False, seg_rms

    # 12 tagacha teng oraliqdagi kadrlar; faqat yetarlicha baland (nutq) kadrlar sanaladi
    step = max((b - a - win) // 11, 160)
    f0s: list[float] = []
    pos = a
    while pos + win <= b and len(f0s) < 12:
        f = yin_f0(pcm[pos:pos + win], seg_rms)
        if f and 66.0 <= f <= 364.0:
            f0s.append(f)
        pos += step
    if len(f0s) < 2:
        return None, None, False, seg_rms
    f0s.sort()
    med = f0s[len(f0s) // 2]
    return ("male" if med < DEFAULT_T else "female"), med, len(f0s) >= MIN_FRAMES, seg_rms


def adaptive_threshold(hzs: list[float]) -> float:
    """Video bo'yicha chegara: ikki aniq guruh (log-masshtabda 2-means) bo'lsa — ularning o'rtasi."""
    v = sorted(math.log(h) for h in hzs if h)
    if len(v) < 4:
        return DEFAULT_T
    c1, c2 = v[0], v[-1]
    g1, g2 = v, []
    for _ in range(20):
        g1 = [x for x in v if abs(x - c1) <= abs(x - c2)]
        g2 = [x for x in v if abs(x - c1) > abs(x - c2)]
        if not g1 or not g2:
            return DEFAULT_T
        n1, n2 = sum(g1) / len(g1), sum(g2) / len(g2)
        if abs(n1 - c1) < 1e-4 and abs(n2 - c2) < 1e-4:
            break
        c1, c2 = n1, n2
    if min(len(g1), len(g2)) < 2 or math.exp(c2 - c1) < 1.3:
        return DEFAULT_T          # bitta guruh: standart chegara
    mid = math.exp((c1 + c2) / 2)
    return mid if 135.0 <= mid <= 200.0 else DEFAULT_T


def _acoustic(hz: float | None, conf: bool, T: float) -> tuple[str | None, int]:
    """(jins, kuch): 3 — aniq, 1 — chegara yaqinida, 0 — yo'q."""
    if not hz or not conf:
        return None, 0
    g = "male" if hz < T else "female"
    return g, (3 if abs(math.log(hz / T)) > 0.11 else 1)


def assign_speakers(
    hints: list[tuple[str | None, float | None, bool, float]],
    llm_genders: list[str | None],
    llm_speakers: list[str | None],
) -> tuple[list[str], list[str], dict[str, float]]:
    """Har bir qatorga barqaror jins va personaj ID beradi: (genders, speakers, spk_hz)."""
    n = len(hints)
    if n == 0:
        return [], [], {}
    llm_genders = (list(llm_genders) + [None] * n)[:n]
    llm_speakers = (list(llm_speakers) + [None] * n)[:n]

    T = adaptive_threshold([h[1] for h in hints if h[1] and h[2]])
    ac = [_acoustic(h[1], h[2], T) for h in hints]

    # 1. Qator darajasida dastlabki jins: aniq akustika > LLM > zaif akustika > oldingi qator
    prelim: list[str | None] = []
    for (g, s), lg in zip(ac, llm_genders):
        if g and s >= 3:
            prelim.append(g)
        elif lg in ("male", "female"):
            prelim.append(lg)
        elif g:
            prelim.append(g)
        else:
            prelim.append(None)
    last = next((p for p in prelim if p), "male")
    for i, p in enumerate(prelim):
        if p is None:
            prelim[i] = last
        last = prelim[i]

    # 2. Personajlar
    use_llm = sum(1 for s in llm_speakers if s) >= max(1, n // 2)
    keys = [(llm_speakers[i] or f"U{i}") if use_llm else None for i in range(n)]
    final_g = list(prelim)
    final_spk: list[str] = [""] * n

    if use_llm:
        groups: dict[str, list[int]] = {}
        for i, k in enumerate(keys):
            groups.setdefault(k, []).append(i)
        for k, idxs in groups.items():
            votes = {"male": 0, "female": 0}
            strong = {"male": 0, "female": 0}
            for i in idxs:
                g, s = ac[i]
                if g:
                    votes[g] += s
                    if s >= 3:
                        strong[g] += 1
                if llm_genders[i] in votes:
                    votes[llm_genders[i]] += 1
            both = strong["male"] >= 2 and strong["female"] >= 2   # LLM ikki kishini bir ID qilib yuborgan
            if both:
                for i in idxs:
                    g = ac[i][0] if ac[i][1] >= 3 else prelim[i]
                    final_g[i] = g
                    final_spk[i] = f"{'M' if g == 'male' else 'F'}_{k}"
            else:
                g = "male" if votes["male"] >= votes["female"] else "female"
                for i in idxs:
                    final_g[i] = g
                    final_spk[i] = f"{'M' if g == 'male' else 'F'}_{k}"
    else:
        # LLM yo'q: har bir jins ichida F0 bo'yicha klasterlash (24 Hz)
        clusters: list[list] = []  # [gender, center, [idx]]
        for i in range(n):
            g, hz = prelim[i], hints[i][1]
            best, bd = None, 999.0
            for ci, (cg, ch, _) in enumerate(clusters):
                d = abs((hz or ch) - ch)
                if cg == g and d < 24.0 and d < bd:
                    best, bd = ci, d
            if best is None:
                clusters.append([g, hz or (120.0 if g == "male" else 210.0), [i]])
                best = len(clusters) - 1
            else:
                clusters[best][2].append(i)
                vals = [hints[k][1] for k in clusters[best][2] if hints[k][1]]
                if vals:
                    clusters[best][1] = sum(vals) / len(vals)
            nth = sum(1 for c in clusters[: best + 1] if c[0] == g)
            final_spk[i] = f"{'M' if g == 'male' else 'F'}{nth}"

    # 3. Personaj bo'yicha o'rtacha F0
    spk_hz: dict[str, float] = {}
    for sp in set(final_spk):
        hzs = sorted(hints[i][1] for i in range(n) if final_spk[i] == sp and hints[i][1] and hints[i][2])
        if hzs:
            spk_hz[sp] = hzs[len(hzs) // 2]
        else:
            male = any(final_g[i] == "male" for i in range(n) if final_spk[i] == sp)
            spk_hz[sp] = 120.0 if male else 208.0
    return final_g, final_spk, spk_hz


def limit_speakers(
    genders: list[str],
    speakers: list[str],
    spk_hz: dict[str, float],
    durations: list[float],
    max_n: int,
) -> tuple[list[str], list[str], dict[str, float]]:
    """Ovozlar sonini max_n gacha qisqartiradi (4+ personaj, lekin tasodifiy "mayda" personajlarsiz).

    Eng ko'p gapiradigan max_n ta personaj saqlanadi; qolganlari ayni jinsdagi, F0 si eng yaqin
    asosiy personajga qo'shiladi. Har bir jins (agar videoda bo'lsa) kamida bitta ovozga ega bo'ladi.
    """
    if max_n <= 0 or not speakers:
        return genders, speakers, spk_hz
    total: dict[str, float] = {}
    gender_of: dict[str, str] = {}
    for g, s, d in zip(genders, speakers, durations):
        total[s] = total.get(s, 0.0) + d
        gender_of.setdefault(s, g)
    if len(total) <= max_n:
        return genders, speakers, spk_hz

    ranked = sorted(total, key=lambda s: total[s], reverse=True)
    keep = ranked[:max_n]
    for g in ("male", "female"):
        if any(gender_of[s] == g for s in total) and not any(gender_of[s] == g for s in keep):
            best = next(s for s in ranked if gender_of[s] == g)
            # eng kam gapiradigan, boshqa jinsning bir nechta vakili bor ovozni almashtiramiz
            other = [s for s in keep if sum(1 for k in keep if gender_of[k] == gender_of[s]) > 1]
            if other:
                keep.remove(min(other, key=lambda s: total[s]))
                keep.append(best)
    keep_set = set(keep)

    remap: dict[str, str] = {}
    for s in total:
        if s in keep_set:
            remap[s] = s
            continue
        same = [k for k in keep if gender_of[k] == gender_of[s]] or keep
        remap[s] = min(same, key=lambda k: abs(spk_hz.get(k, 150.0) - spk_hz.get(s, 150.0)))

    new_speakers = [remap[s] for s in speakers]
    new_genders = [gender_of[remap[s]] for s in speakers]
    new_hz = {k: v for k, v in spk_hz.items() if k in keep_set}
    return new_genders, new_speakers, new_hz


def apply_audio_gender(genders: list[str], speakers: list[str], spk_hz: dict, verdicts: dict, T: float = DEFAULT_T,
                       min_conf: float = 0.6) -> tuple[list[str], list[str]]:
    """Gemini audio hukmini (taxminiy) mavjud qaror bilan birlashtiradi. O'zgargan personajlar ro'yxatini ham qaytaradi.

    Qoida: akustika aniq bo'lsa (F0 chegaradan >=18% uzoq) — u saqlanadi (faqat Gemini ishonchi >=0.9 va F0 28% dan
    yaqin bo'lsa o'zgaradi). Akustika noaniq/yo'q bo'lsa — Gemini ishonchi >= min_conf bo'lganda uning hukmi olinadi.
    """
    out = list(genders)
    changed: list[str] = []
    for spk, (g, c) in verdicts.items():
        if c < min_conf or g not in ("male", "female"):
            continue
        idxs = [i for i, x in enumerate(speakers) if x == spk]
        if not idxs:
            continue
        cur = max(("male", "female"), key=lambda k: sum(1 for i in idxs if out[i] == k))
        if cur == g:
            continue
        hz = spk_hz.get(spk)
        margin = abs(hz - T) / T if hz else 0.0
        if hz and margin >= 0.18 and not (c >= 0.9 and margin < 0.28):
            continue
        for i in idxs:
            out[i] = g
        changed.append(spk)
    return out, changed


def _prior(hz: float | None, T: float) -> tuple[str | None, float]:
    """Akustik (F0) dalil: (jins, og'irlik). Chegaradan uzoq bo'lsa kuchli, yaqin bo'lsa kuchsiz."""
    if not hz:
        return None, 0.0
    return ("male" if hz < T else "female"), (6.0 if abs(math.log(hz / T)) > 0.11 else 2.0)


def fuse_segments(
    genders: list[str],
    speakers: list[str],
    spk_hz: dict[str, float],
    seg_votes: dict[int, tuple[str, float]],
    seg_dur: list[float],
    seg_hz: list[float | None],
    llm_genders: list[str | None] | None,
    T: float = DEFAULT_T,
    min_conf: float = 0.6,
    split_conf: float = 0.8,
    split_frac: float = 0.35,
    split_min: int = 2,
) -> tuple[list[str], list[str], dict[str, float], dict[str, dict]]:
    """Uch dalilni birlashtiradi: (1) Gemini AUDIO bo'yicha har bir bo'lakka ovoz, (2) F0 akustikasi,
    (3) tarjimon matndan (ism, so'zlar) chiqargan jins. Har personaj uchun ball: + erkak / − ayol.
    Agar bitta "personaj" ichida ikkala jins ham aniq eshitilsa (ikki odam bitta yorliqqa tushgan) — alohida
    personajga AJRATILADI. Qaytaradi: (genders, speakers, spk_hz, hisobot)."""
    genders, speakers, spk_hz = list(genders), list(speakers), dict(spk_hz)
    by: dict[str, list[int]] = {}
    for i, sp in enumerate(speakers):
        if sp:
            by.setdefault(sp, []).append(i)
    sgn = lambda g: 1.0 if g == "male" else -1.0       # noqa: E731
    report: dict[str, dict] = {}
    extra = 0
    for sp, idxs in by.items():
        score = a_w = 0.0
        votes = {i: seg_votes[i] for i in idxs if i in seg_votes and seg_votes[i][1] >= min_conf}
        for i, (g, c) in votes.items():
            w = c * min(max(seg_dur[i], 0.5), 6.0)
            score += sgn(g) * w
            a_w += w
        pg, pw = _prior(spk_hz.get(sp), T)
        if pg:
            score += sgn(pg) * pw
        t_n = 0
        t_score = 0.0
        for i in idxs:
            lg = llm_genders[i] if llm_genders and i < len(llm_genders) else None
            if lg in ("male", "female"):
                t_score += sgn(lg) * 0.8
                t_n += 1
        score += max(-6.0, min(6.0, t_score))
        denom = a_w + pw + min(6.0, 0.8 * t_n)
        final = ("male" if score > 0 else "female") if score != 0 else genders[idxs[0]]
        conf = round(abs(score) / denom, 2) if denom else 0.0
        rep = {"g": final, "conf": conf, "votes": len(votes), "split": ""}

        opp = [i for i, (g, c) in votes.items() if g != final and c >= split_conf]
        opp_w = sum(votes[i][1] * min(max(seg_dur[i], 0.5), 6.0) for i in opp)
        if len(opp) >= split_min and a_w > 0 and opp_w >= split_frac * a_w:
            other = "female" if final == "male" else "male"
            extra += 1
            new = f"{'F' if other == 'female' else 'M'}x{extra}"
            while new in by or new in spk_hz:
                extra += 1
                new = f"{'F' if other == 'female' else 'M'}x{extra}"
            hz = sorted(seg_hz[i] for i in opp if seg_hz[i])
            spk_hz[new] = hz[len(hz) // 2] if hz else spk_hz.get(sp, 150.0)
            for i in opp:
                speakers[i] = new
                genders[i] = other
            rep["split"] = new
        for i in idxs:
            if speakers[i] == sp:
                genders[i] = final
        report[sp] = rep
    return genders, speakers, spk_hz, report


# ---------- Tembr (spektral) belgisi: formantlar orasidagi masofa ~ ovoz yo'li uzunligi ----------
# F0 faqat "ton balandligi"; baland erkak (F0 150-200) va past ayol/bola F0 si bir-birining ustiga tushadi.
# Formant masofasi (Δf = mean(F_n/(2n-1))) esa ovoz yo'li uzunligiga bog'liq: erkak ~ 500-530, ayol ~ 555-640, bola >= 650 Hz (Δf = 500 Hz = 17.5 sm yo'l).
# DIQQAT: bu evristika sintetik (manba-filtr) signallarda tekshirilgan; haqiqiy nutqda ISHONCHLILIGI o'lchanmagan,
# shuning uchun u faqat F0 noaniq zonasida ISHONCHNI tuzatadi va hech qachon yagona qaror emas.
MALE_DF, FEMALE_DF, CHILD_DF = 530.0, 555.0, 650.0


def formant_dispersion(pcm: array, start: float, end: float, sr: int = 8000) -> float | None:
    """Median formant dispersion (Hz) yoki None (numpy yo'q / signal yetarli emas)."""
    try:
        import numpy as np
    except Exception:  # noqa: BLE001  (yengil rejimda numpy yo'q)
        return None
    a, b = max(0, int(start * sr)), min(int(end * sr), len(pcm))
    if b - a < int(0.25 * sr):
        return None
    x = np.asarray(pcm[a:b], dtype=np.float64)
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    n, hop = int(0.03 * sr), int(0.015 * sr)
    win = np.hamming(n)
    vals: list[float] = []
    for p in range(0, len(x) - n, hop):
        fr = x[p:p + n]
        if float(np.sqrt(np.mean(fr * fr))) < 60.0:
            continue
        fr = fr * win
        r = np.correlate(fr, fr, "full")[n - 1:n + 11]
        if r[0] <= 0:
            continue
        rr = np.correlate(fr, fr, "full")[n - 1:n + 10]
        try:
            T = np.array([[rr[abs(i - j)] for j in range(10)] for i in range(10)]) + np.eye(10) * rr[0] * 1e-6
            ar = np.concatenate(([1.0], -np.linalg.solve(T, rr[1:11])))
        except Exception:  # noqa: BLE001
            continue
        roots = [z for z in np.roots(ar) if z.imag > 0.01]
        fb = sorted((np.angle(z) * sr / (2 * math.pi), -0.5 * sr / math.pi * math.log(abs(z))) for z in roots)
        fm = [f for f, bw in fb if 200.0 < f < 3800.0 and bw < 350.0]
        if len(fm) >= 3:
            vals.append(sum(fm[i] / (2 * i + 1) for i in range(3)) / 3.0)
    if len(vals) < 8:
        return None
    vals.sort()
    return float(vals[len(vals) // 2])


def timbre_label(df: float | None) -> str | None:
    if df is None:
        return None
    if df >= CHILD_DF:
        return "child"
    if df < MALE_DF:
        return "male"
    if df >= FEMALE_DF:
        return "female"
    return None       # oraliq: noaniq
