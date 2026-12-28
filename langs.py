"""v6.13 — har BIR segment tilini alohida aniqlash (faqat inglizchaga bog'lanmaslik). Bepul, offlayn evristika (yozuv tizimi + stop-so'zlar).

Natija: (kod, ishonch, usul). Ishonchsiz bo'lsa kod = 'und' -> UNCERTAIN_LANGUAGE (admin ko'rib chiqadi), taxmin QILINMAYDI.
Qo'llab-quvvatlanadigan manba tillar (tarjima zanjiri — Gemini/Groq/Cloudflare LLM — ko'p tilli; ro'yxat siyosat, sinov natijasi emas): SUPPORTED.
Cheklov (ochiq): qisqa (<3 so'z) lotin yozuvli matn va yaqin tillar (uz/tr, es/pt/it) evristika bilan ishonchli ajratilmaydi -> 'und'.
Haqiqiy API bilan bo'lak bo'yicha til aniqlash (Whisper `language` maydoni) TEST QILINMAGAN (kalit yo'q) — faqat soxta provayder bilan sinalgan."""
from __future__ import annotations

import re
from dataclasses import dataclass

SUPPORTED = ("en", "ru", "uk", "ko", "zh", "ja", "tr", "ar", "fa", "es", "fr", "de", "it", "pt", "hi", "id", "kk", "ky", "nl", "pl", "th", "vi", "he", "el", "uz")
NAMES = {"en": "Inglizcha", "ru": "Ruscha", "uk": "Ukraincha", "ko": "Koreyscha", "zh": "Xitoycha", "ja": "Yaponcha", "tr": "Turkcha", "ar": "Arabcha", "fa": "Forscha",
         "es": "Ispancha", "fr": "Fransuzcha", "de": "Nemischa", "it": "Italyancha", "pt": "Portugalcha", "hi": "Hindcha", "id": "Indonezcha", "kk": "Qozoqcha", "ky": "Qirg'izcha",
         "nl": "Gollandcha", "pl": "Polyakcha", "th": "Tailandcha", "vi": "Vyetnamcha", "he": "Ivritcha", "el": "Yunoncha", "uz": "O'zbekcha"}
_TOK = re.compile(r"[^\W\d_]+(?:['’ʻ`-][^\W\d_]+)*", re.UNICODE)

_W = {
    "en": "the a an and or but if so to of in on at for with from by as is are was were be been am do does did don't doesn't didn't have has had i you he she it we they me him her us them my your his its our their this that these those there here what who when where why how not no yes can could will would should may might must just very too also about into over than then up out now like get got go going gonna let i'm you're he's she's it's we're they're i'll you'll i've can't won't okay please thanks sorry".split(),
    "uz": "va bu men sen siz biz ular yo'q yoq ha nima qanday uchun bilan emas bor kerak menga senga unga bizga mening sening uning bugun haqida lekin endi juda yaxshi qani nega kim qayer qayerda keyin ham deb edi bo'ladi bo'lsa shu u o'sha bir ikki qachon hozir hech yana albatta mumkin mana ana rahmat kechir xo'p mayli ketdik keldi bordi ayt eshit ishonaman kutaman mashina yo'l kecha ertaga birga ketamiz uyga".split(),
    "es": "el la los las de que y en un una es por con para no se su al lo como más pero sus le ya o este sí porque esta entre cuando muy sin sobre también me hasta hay donde quien desde todo nos estoy tengo quiero eres soy vamos".split(),
    "fr": "le la les de des du un une et est en que qui dans pour pas sur au avec ce il elle je tu nous vous ils ne se ça mais ou où plus par été suis très oui non c'est j'ai qu'est".split(),
    "de": "der die das und ist nicht ich du er sie es wir ihr ein eine zu den dem mit von auf für auch aber wie was wo bin habe haben nein ja doch schon noch mein dein".split(),
    "tr": "bir bu ve de da ne için ile ben sen o biz siz çok evet hayır mi mı mu var yok gibi ama daha şey değil nasıl neden ki gel git benim senin".split(),
    "pt": "o a os as de que e do da em um uma para com não é se na no por mais mas como foi eu você ele ela nós eles muito já também está estou".split(),
    "it": "il lo la i gli le di che e è un una per con non si da in del della ma come più io tu lui lei noi sono ho hai molto anche".split(),
    "id": "yang dan di ke dari ini itu dengan untuk tidak ya saya kamu dia kami kita mereka apa ada akan sudah juga bisa atau".split(),
    "nl": "de het een en van ik je jij hij zij wij ze is dat niet op te met voor maar ook als dan er zijn heb".split(),
    "pl": "nie to jest się na że w z do i o jak ale co tak już czy ja ty on my wy".split(),
    "vi": "và của là có không được một những tôi bạn anh em này cho với trong".split(),
    "ru": "и в не на я что он она оно мы вы они это как так но да нет ты мой твой его её наш ваш их был была было были есть быть тут там вот уже ещё только очень всё".split(),
    "uk": "і в не на я що він вона ми ви вони це як так але да ні ти мій твій його її наш ваш їх був була було були є бути тут там ось вже ще тільки дуже все".split(),
}
_SETS = {k: set(v) for k, v in _W.items()}
_LATIN = ("en", "uz", "es", "fr", "de", "tr", "pt", "it", "id", "nl", "pl", "vi")


@dataclass(frozen=True)
class LangResult:
    code: str          # ISO kod | 'und' (aniqlanmadi)
    conf: float        # 0..1 (evristik; KALIBRLANMAGAN)
    method: str        # script | stopwords | hint | short | none

    @property
    def uncertain(self) -> bool:
        return self.code == "und"


def _script_counts(text: str) -> dict:
    c = {"hangul": 0, "kana": 0, "han": 0, "arabic": 0, "deva": 0, "thai": 0, "hebrew": 0, "greek": 0, "cyr": 0, "latin": 0}
    for ch in text:
        o = ord(ch)
        if not ch.isalpha():
            continue
        if 0xAC00 <= o <= 0xD7AF or 0x1100 <= o <= 0x11FF or 0x3130 <= o <= 0x318F:
            c["hangul"] += 1
        elif 0x3040 <= o <= 0x30FF:
            c["kana"] += 1
        elif 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF:
            c["han"] += 1
        elif 0x600 <= o <= 0x6FF or 0x750 <= o <= 0x77F:
            c["arabic"] += 1
        elif 0x900 <= o <= 0x97F:
            c["deva"] += 1
        elif 0xE00 <= o <= 0xE7F:
            c["thai"] += 1
        elif 0x590 <= o <= 0x5FF:
            c["hebrew"] += 1
        elif 0x370 <= o <= 0x3FF:
            c["greek"] += 1
        elif 0x400 <= o <= 0x4FF:
            c["cyr"] += 1
        else:
            c["latin"] += 1
    return c


def detect(text: str) -> LangResult:
    """Bitta segment tili. Ishonchsiz -> LangResult('und', ..) (taxmin qilinmaydi)."""
    text = (text or "").strip()
    sc = _script_counts(text)
    n = sum(sc.values())
    if n == 0:
        return LangResult("und", 0.0, "none")
    top = max(sc, key=sc.get)
    share = sc[top] / n
    if sc["kana"] and (sc["kana"] + sc["han"]) / n > 0.5:
        return LangResult("ja", 0.95, "script")
    if share >= 0.6 and top != "latin" and top != "cyr":
        code = {"hangul": "ko", "han": "zh", "arabic": "fa" if re.search(r"[پچژگ]", text) else "ar", "deva": "hi", "thai": "th", "hebrew": "he", "greek": "el"}[top]
        return LangResult(code, 0.95 if share > 0.9 else 0.8, "script")
    toks = [t.lower().replace("’", "'").replace("ʻ", "'").replace("`", "'") for t in _TOK.findall(text)]
    if share >= 0.6 and top == "cyr":
        low = text.lower()
        if re.search(r"[іїєґ]", low) and not re.search(r"[ыэъ]", low):
            return LangResult("uk", 0.85, "script")
        if re.search(r"[әңғүұқөһ]", low) and not re.search(r"[ўҳ]", low):
            return LangResult("kk", 0.85, "script")
        if re.search(r"[ўқғҳ]", low):
            return LangResult("uz", 0.85, "script")
        if re.search(r"[ө]", low) and "ң" in low:
            return LangResult("ky", 0.8, "script")
        ru = sum(1 for t in toks if t in _SETS["ru"])
        uk = sum(1 for t in toks if t in _SETS["uk"] and t not in _SETS["ru"])
        if uk > ru:
            return LangResult("uk", 0.6, "stopwords")
        return LangResult("ru", 0.9 if (ru or len(toks) >= 3) else 0.5, "stopwords" if ru else "script")
    if not toks:
        return LangResult("und", 0.0, "none")
    # lotin yozuvi: stop-so'zlar + harf belgilari
    scores = {}
    for lg in _LATIN:
        scores[lg] = sum(1 for t in toks if t in _SETS[lg])
    scores["uz"] += sum(1 for t in toks if re.search(r"(o'|g')", t))
    low = text.lower()
    for lg, rx in (("tr", r"[ığşİ]"), ("pl", r"[łąęż]"), ("vi", r"[ăơưđ]"), ("pt", r"[ãõ]"), ("es", r"[ñ¿¡]"), ("de", r"ß")):
        if re.search(rx, low):
            scores[lg] += 2
    best = sorted(scores.items(), key=lambda kv: -kv[1])
    (l1, s1), (l2, s2) = best[0], best[1]
    nt = len(toks)
    if s1 == 0:
        return LangResult("und", 0.0, "none")
    if nt <= 2:
        if s1 >= 1 and s2 == 0 and l1 in ("en", "uz"):
            return LangResult(l1, 0.5, "short")
        return LangResult("und", 0.2, "short")
    ratio = s1 / nt
    if ratio >= 0.2 and s1 >= s2 * 1.6 + 0.01:
        return LangResult(l1, round(min(0.95, 0.4 + ratio + 0.1 * (s1 - s2)), 2), "stopwords")
    return LangResult("und", round(ratio, 2), "stopwords")


def with_hint(res: LangResult, hint: str) -> LangResult:
    """Whisper bo'lak bo'yicha aniqlagan til (to'liq til nomi yoki ISO). Evristika 'und' bo'lsa — hint qabul qilinadi (conf 0.6); qarama-qarshi bo'lsa 'und'."""
    h = _iso(hint)
    if not h:
        return res
    if res.code == "und":
        return LangResult(h, 0.6, "hint")
    if res.code == h:
        return LangResult(h, max(res.conf, 0.85), res.method)
    if res.conf >= 0.8 and res.method == "script":
        return res                              # yozuv tizimi aniq: hint noto'g'ri bo'lishi mumkin (Whisper bo'lakni boshqa tilga "o'giradi")
    return LangResult("und", 0.3, "conflict")


_FULL = {"english": "en", "russian": "ru", "ukrainian": "uk", "korean": "ko", "chinese": "zh", "japanese": "ja", "turkish": "tr", "arabic": "ar", "persian": "fa", "spanish": "es",
         "french": "fr", "german": "de", "italian": "it", "portuguese": "pt", "hindi": "hi", "indonesian": "id", "kazakh": "kk", "kyrgyz": "ky", "dutch": "nl", "polish": "pl",
         "thai": "th", "vietnamese": "vi", "hebrew": "he", "greek": "el", "uzbek": "uz"}


def _iso(h: str) -> str:
    h = (h or "").strip().lower()
    if not h:
        return ""
    h = _FULL.get(h, h)
    h = {"cmn": "zh", "yue": "zh", "iw": "he"}.get(h, h)
    return h[:2] if len(h) == 2 or h in SUPPORTED else ""


def is_supported(code: str, allowed: str = "") -> bool:
    allow = tuple(x.strip() for x in allowed.split(",") if x.strip()) if allowed and allowed != "auto" else SUPPORTED
    return code in allow


def classify(text: str, hint: str = "", allowed: str = "") -> tuple[str, float, str, str]:
    """-> (kod, ishonch, usul, holat): holat = ok | uncertain_language | unsupported_language."""
    r = with_hint(detect(text), hint)
    if r.code == "und":
        return "und", r.conf, r.method, "uncertain_language"
    if not is_supported(r.code, allowed):
        return r.code, r.conf, r.method, "unsupported_language"
    return r.code, r.conf, r.method, "ok"
