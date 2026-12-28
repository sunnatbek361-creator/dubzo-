"""v6.12 — DIALOG QAMROVI: segment ledgeri, til/tarjima tekshiruvi, qayta urinishlar, majburiy yakuniy QA.

Muammo (v6.11 auditi): bitta personaj o'zbekcha, qolganlari inglizcha qolardi. Sabablar (modul bo'yicha, tafsilot: hisobotlar):
  cloud_dub.transcribe/_groq_transcribe : tilni butun fayl bo'yicha aniqlaydi, bo'sh/xato natijada qayta urinish yo'q, o'tkazib yuborilgan nutq tekshirilmaydi;
  cloud_dub.translate/translate_with_speakers : xato bo'lsa `r or t` — ASL inglizcha matn jim o'tib TTSga ketadi;
  cloud_dub.dub (TTS zaxirasi)         : zaxira faqat `mp3s is None` bo'lganda; qisman None (bitta spiker xatosi) -> jim klip;
  cloud_dub.fit_clip                   : None klip -> 0.12 s jimlik, hisobga olinmaydi;
  cloud_dub.build_track                : ustma-ust tushgan klip ketma-ket suriladi (sinxron siljishi), overlap aralashtirilmaydi;
  pipeline.build_vocal_remove_filter   : 'keep' usuli asl inglizcha nutqni fonda 0.6 balandlikda QOLDIRADI.
Bu modul sof (db/tarmoqsiz): ledger, tekshiruvlar va qayta urinish mantiqi; tashqi chaqiruvlar (STT/tarjima/TTS) funksiya sifatida beriladi."""
from __future__ import annotations

import json
import logging
import re
import time
from collections import Counter
from dataclasses import dataclass, field

log = logging.getLogger("dialogue")

EN_STOP = set("the a an and or but if so to of in on at for with from by as is are was were be been am do does did don't doesn't didn't have has had i you he she it we they me him her us them "
              "my your his its our their this that these those there here what who whom when where why how not no yes can could will would should may might must just very too also "
              "about into over than then them up out now like get got go going gonna wanna let lets let's i'm you're he's she's it's we're they're i'll you'll i've you've can't won't "
              "okay ok oh hey please thanks thank sorry".split())
UZ_STOP = set("va bu men sen siz biz ular yo'q yoq ha nima qanday uchun bilan emas bor kerak menga senga unga bizga sizga mening sening uning bizning sizning bugun haqida lekin endi juda yaxshi "
              "qani nega kim qayer qayerda keyin ham deb edi bo'ladi bo'lsa shu u o'sha bir ikki nimaga qachon hozir doim hech yana albatta mumkin mana ana sal ozgina rahmat kechir "
              "xo'p mayli ketdik keldi bordi qaytdi gapir eshit ayt boshla tezroq ishonaman xavotir kutaman mashina yo'l kecha ertaga qachon senga birga ketamiz uyga".split())
RU_STOP = set("и в не на я что он она оно мы вы они это как так но да нет ты мой твой его её наш ваш их был была было были есть быть тут там вот уже ещё только очень всё".split())
_TOK = re.compile(r"[^\W\d_]+(?:['’ʻ`-][^\W\d_]+)*", re.UNICODE)
_NON_DIALOG = re.compile(r"^[\s\W_]*(?:[\[\(\*♪♫].*[\]\)\*♪♫])?[\s\W_]*$", re.UNICODE)
_TAGS = {"music", "applause", "laughter", "laughs", "silence", "noise", "sigh", "sighs", "cheering", "bell", "siren", "музыка", "аплодисменты", "смех", "musiqa", "kulgi"}


def norm(s: str) -> str:
    return " ".join(_TOK.findall((s or "").lower()))


def lang_guess(text: str) -> str:
    """'en' | 'uz' | 'ru' | 'other' | 'unknown' — yengil evristika (stop-so'zlar + yozuv). Qisqa matnda 'unknown'."""
    text = text or ""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return "unknown"
    cyr = sum(1 for c in letters if 0x400 <= ord(c) <= 0x4FF)
    cjk = sum(1 for c in letters if 0x3040 <= ord(c) <= 0x9FFF or 0xAC00 <= ord(c) <= 0xD7AF or 0x600 <= ord(c) <= 0x6FF or 0x900 <= ord(c) <= 0xDFF)
    if cjk > len(letters) * 0.5:
        return "other"
    toks = [t.lower() for t in _TOK.findall(text)]
    if cyr > len(letters) * 0.5:
        if any(ch in text.lower() for ch in "ўқғҳ"):
            return "uz"
        return "ru" if sum(1 for t in toks if t in RU_STOP) >= 1 or len(toks) >= 3 else "unknown"
    n = len(toks)
    if n == 0:
        return "unknown"
    toks = [t.replace("’", "'").replace("ʻ", "'").replace("`", "'") for t in toks]
    en = sum(1 for t in toks if t in EN_STOP)
    uz = sum(1 for t in toks if t in UZ_STOP) + sum(1 for t in toks if re.search(r"(o'|g')", t))
    if n <= 2:
        return "en" if en >= 1 and uz == 0 else ("uz" if uz >= 1 and en == 0 else "unknown")
    if en / n >= 0.25 and en > uz * 1.5:
        return "en"
    if uz / n >= 0.2 and uz > en:
        return "uz"
    return "unknown"


def is_dialog(text: str) -> bool:
    """Ovozli gap bormi? Bo'sh yoki faqat tovush belgilari ([Music], ♪, (applause)) — dialog EMAS (alohida sanaladi)."""
    t = (text or "").strip()
    if not any(c.isalnum() for c in t):
        return False
    bracketed = t[0] in "[(*♪♫" and t[-1] in "])*♪♫"
    if bracketed and norm(re.sub(r"[\[\]\(\)\*♪♫]", " ", t)) in _TAGS:
        return False
    return True


def is_translated(src: str, tgt: str, target: str = "uz") -> tuple[bool, str]:
    """(ok, sabab). Tarjima yaroqlimi: bo'sh emas, asl matn bilan bir xil emas (nom/undov bundan mustasno), maqsad tilida (ingliz/rus emas)."""
    if not (tgt or "").strip() or not any(c.isalnum() for c in tgt):
        return False, "empty"
    ns, nt = norm(src), norm(tgt)
    gl = lang_guess(tgt)
    if target != "en" and gl == "en":
        return False, "target_is_english"
    if target == "uz" and gl == "ru":
        return False, "target_is_russian"
    if target == "uz" and gl == "other":
        return False, "target_wrong_script"
    if ns and ns == nt:
        sl = lang_guess(src)
        if sl == target or (len(ns.split()) <= 2 and sl != "en"):
            return True, "passthrough"          # allaqachon maqsad tilida yoki nom/undov
        return False, "same_as_source"
    return True, ""


# ---------------------------------------------------------------- ledger
@dataclass
class Seg:
    idx: int
    start: float
    end: float
    text: str
    kind: str = "dialog"                 # dialog | non_dialog
    src_lang: str = ""
    lang_conf: float = 0.0
    lang_status: str = "pending"         # pending | ok | uncertain_language | unsupported_language | admin
    spk_status: str = "pending"          # pending | ok | uncertain | waiting_admin | admin
    voice_status: str = "pending"        # pending | ok | neutral | waiting_admin | none
    mix_status: str = "pending"          # pending | ok | failed
    admin_skip: bool = False             # admin aniq "dublyajsiz qoldir" degan (hisobga olingan)
    speaker: str = ""                    # diarizatsiya yorlig'i (S1..)
    char: str = ""                       # doimiy personaj kaliti (c<id>) — mavjud bo'lsa
    tr: str = ""
    tr_status: str = "pending"           # pending | ok | failed
    tr_reason: str = ""
    tr_attempts: int = 0
    tts_status: str = "pending"          # pending | ok | failed | skipped_policy
    tts_reason: str = ""
    tts_attempts: int = 0
    voice: str = ""
    clip: str = ""
    overlap: bool = False
    src_by: str = "stt"                  # v6.16: matn manbai: stt | sub | ocr | stt+sub | stt+ocr
    src_status: str = "ok"               # v6.16: ok | conflict | unreliable (manba zid/ishonchsiz — dublyaj QILINMAYDI, matn majburan qabul qilinmaydi)
    src_note: str = ""
    src_alt: str = ""
    emotion: dict = field(default_factory=dict)          # v6.14: emotsiya natijasi (personaj ID dan ALOHIDA)
    notes: list = field(default_factory=list)

    @property
    def stages(self) -> dict:
        """Har bosqich statusi: STT -> LANGUAGE -> SPEAKER -> TRANSLATION -> VOICE -> TTS -> MIX."""
        return {"stt": "ok", "language": self.lang_status, "speaker": self.spk_status, "translation": self.tr_status,
                "voice": self.voice_status, "tts": self.tts_status, "mix": self.mix_status}

    @property
    def final(self) -> str:
        if self.kind != "dialog":
            return "non_dialog"
        if self.admin_skip:
            return "admin_skipped"
        if self.lang_status in ("uncertain_language", "unsupported_language"):
            return "uncertain_language"
        if self.src_status in ("conflict", "unreliable"):
            return "source_" + self.src_status
        if self.spk_status == "waiting_admin" or self.voice_status == "waiting_admin":
            return "waiting_admin"
        if self.tr_status == "pending" or self.tts_status == "pending":
            return "unaccounted"
        if self.tr_status != "ok":
            return "untranslated"
        if self.tts_status == "ok" and self.mix_status == "failed":
            return "mix_failed"
        return {"ok": "dubbed", "failed": "tts_failed", "skipped_policy": "skipped_policy"}.get(self.tts_status, "unaccounted")


class Ledger:
    def __init__(self, segments=(), hints=None, allowed_langs: str = ""):
        self.segs: list[Seg] = []
        self.meta: dict = {"allowed_langs": allowed_langs}
        self.events: list = []
        for i, (s, e, t) in enumerate(segments):
            self.add(i, s, e, t, (hints or {}).get(i, ""))
        self.mark_overlaps()

    def add(self, i, s, e, t, hint: str = ""):
        seg = Seg(i, float(s), float(e), str(t or ""))
        seg.kind = "dialog" if is_dialog(seg.text) else "non_dialog"
        if seg.kind == "dialog":
            try:
                import langs
                seg.src_lang, seg.lang_conf, _m, seg.lang_status = langs.classify(seg.text, hint, self.meta.get("allowed_langs", ""))
            except Exception:  # noqa: BLE001
                seg.src_lang, seg.lang_status = lang_guess(seg.text), "ok"
        else:
            seg.tr_status = seg.tts_status = seg.lang_status = seg.spk_status = seg.voice_status = seg.mix_status = "ok"
        self.segs.append(seg)

    def mark_overlaps(self):
        order = sorted(self.segs, key=lambda x: x.start)
        for a, b in zip(order, order[1:]):
            if b.start < a.end - 0.05:
                a.overlap = b.overlap = True
                a.notes.append("overlap") if "overlap" not in a.notes else None
                b.notes.append("overlap") if "overlap" not in b.notes else None

    def dialogs(self) -> list[Seg]:
        return [s for s in self.segs if s.kind == "dialog"]

    def set_speakers(self, speakers: list[str], chars: dict | None = None):
        for s, sp in zip(self.segs, speakers):
            s.speaker = sp
            s.char = (chars or {}).get(sp, "")

    def event(self, kind: str, **kw):
        self.events.append({"t": round(time.time(), 1), "kind": kind, **kw})

    # ------------- tarjima
    def apply_translations(self, texts: list[str], target: str = "uz"):
        for s, t in zip(self.segs, texts):
            if s.kind != "dialog":
                continue
            ok, why = is_translated(s.text, t, target)
            s.tr = t if t is not None else ""
            s.tr_attempts += 1
            s.tr_status, s.tr_reason = ("ok", why) if ok else ("failed", why)

    def untranslated(self) -> list[Seg]:
        return [s for s in self.dialogs() if s.tr_status != "ok"]

    # ------------- hisobot
    def summary(self) -> dict:
        d = self.dialogs()
        fin = Counter(s.final for s in self.segs)
        per_spk: dict = {}
        for s in d:
            k = s.char or s.speaker or "?"
            r = per_spk.setdefault(k, {"dialogs": 0, "dubbed": 0, "failed": 0})
            r["dialogs"] += 1
            r["dubbed" if s.final in ("dubbed", "admin_skipped") else "failed"] += 1
        return {
            "detected_segments": len(self.segs), "dialog_segments": len(d), "non_dialog_segments": len(self.segs) - len(d),
            "translated_segments": sum(1 for s in d if s.tr_status == "ok"),
            "translation_failed": sum(1 for s in d if s.tr_status == "failed"),
            "tts_created_segments": sum(1 for s in d if s.tts_status == "ok"),
            "tts_failed_segments": sum(1 for s in d if s.tts_status == "failed"),
            "tts_skipped_policy": sum(1 for s in d if s.tts_status == "skipped_policy"),
            "undubbed_dialogs": sum(1 for s in d if s.final not in ("dubbed", "admin_skipped")),
            "original_language_remaining": sum(1 for s in d if s.final == "untranslated"),
            "unaccounted": fin.get("unaccounted", 0),
            "uncertain_language": fin.get("uncertain_language", 0),
            "waiting_admin": fin.get("waiting_admin", 0),
            "source_problem": fin.get("source_conflict", 0) + fin.get("source_unreliable", 0),
            "source_by": dict(Counter(s.src_by for s in d)),
            "admin_skipped": fin.get("admin_skipped", 0),
            "mix_failed": sum(1 for s in d if s.mix_status == "failed"),
            "overlap_segments": sum(1 for s in d if s.overlap),
            "source_languages": dict(Counter(s.src_lang or "unknown" for s in d)),
            "speakers": per_spk, "final_status": dict(fin),
            "translation_retries": sum(max(s.tr_attempts - 1, 0) for s in d), "tts_retries": sum(max(s.tts_attempts - 1, 0) for s in d),
        }

    def to_json(self) -> dict:
        return {"summary": self.summary(), "meta": self.meta, "events": self.events[-200:],
                "segments": [{"idx": s.idx, "start": round(s.start, 3), "end": round(s.end, 3), "speaker": s.speaker, "char": s.char, "kind": s.kind,
                              "src_lang": s.src_lang, "src": s.text, "tr": s.tr, "tr_status": s.tr_status, "tr_reason": s.tr_reason, "tts_status": s.tts_status,
                              "tts_reason": s.tts_reason, "voice": s.voice, "final": s.final, "overlap": s.overlap, "emotion": s.emotion,
                              "src_by": s.src_by, "src_status": s.src_status, "src_note": s.src_note, "src_alt": s.src_alt[:80]} for s in self.segs]}


# ---------------------------------------------------------------- yakuniy QA
@dataclass
class QAReport:
    ready: bool
    counts: dict
    reasons: list
    problems: list                      # [(idx, speaker, final, sabab)]
    gate: str = "strict"
    warnings: list = field(default_factory=list)      # v6.16: tayyorlikni to'xtatmaydigan, lekin ko'rsatiladigan ogohlantirishlar

    def text(self) -> str:
        c = self.counts
        head = (f"Dublyaj QA: aniqlangan {c['detected_segments']} (dialog {c['dialog_segments']}), tarjima {c['translated_segments']}, "
                f"TTS {c['tts_created_segments']}, TTS xato {c['tts_failed_segments']}, dublyajsiz {c['undubbed_dialogs']}, original tilda qolgan {c['original_language_remaining']}")
        if self.ready:
            return head + " — TAYYOR" + (" (ogohlantirish: " + "; ".join(self.warnings) + ")" if self.warnings else "")
        return head + " — TAYYOR EMAS: " + "; ".join(self.reasons[:4]) + (" | " + "; ".join(f"#{i}({sp or '?'}):{f}/{why}" for i, sp, f, why in self.problems[:8]) if self.problems else "")


def final_qa(ledger: Ledger, gate: str = "strict", allow_undubbed_pct: float = 0.0, source_tol_pct: float = 0.0) -> QAReport:
    """Barcha dialog segmentlari hisobda bo'lmaguncha 'tayyor' EMAS. gate: strict (standart) | warn (qisman natija ruxsat, lekin hisobotda)."""
    c = ledger.summary()
    reasons, problems, warnings = [], [], []
    if c["unaccounted"]:
        reasons.append(f"{c['unaccounted']} segment hisobga olinmagan")
    if c["waiting_admin"]:
        reasons.append(f"{c['waiting_admin']} segment admin tasdig'ini kutmoqda (WAITING_ADMIN_REVIEW)")
    if c["uncertain_language"]:
        reasons.append(f"{c['uncertain_language']} segment tili aniqlanmagan/qo'llab-quvvatlanmaydi (UNCERTAIN_LANGUAGE)")
    if c.get("source_problem"):
        msg = f"{c['source_problem']} segment matni ishonchsiz yoki ovoz/subtitr zid (majburan qabul qilinmadi, dublyajsiz)"
        if 100.0 * c["source_problem"] / max(c["dialog_segments"], 1) <= source_tol_pct:
            warnings.append(msg)                 # v6.16: kichik ulush (sozlanadi) butun videoni to'xtatmaydi; segmentlar baribir dublyajsiz va ro'yxatda
        else:
            reasons.append(msg)
    if c["mix_failed"]:
        reasons.append(f"{c['mix_failed']} segment miksda yaroqsiz")
    if c["original_language_remaining"]:
        reasons.append(f"{c['original_language_remaining']} dialog original tilda qolgan (tarjima yo'q)")
    if c["tts_failed_segments"] or c["tts_skipped_policy"]:
        reasons.append(f"{c['tts_failed_segments']} TTS xato, {c['tts_skipped_policy']} siyosat bo'yicha dublyajsiz"
                       + (" (jinsi noaniq spiker: neytral ovoz provayderi yo'q; admin tasdiqlashi yoki tts_uncertain_policy=allow_any kerak)" if c["tts_skipped_policy"] else ""))
    if c["detected_segments"] != c["dialog_segments"] + c["non_dialog_segments"]:
        reasons.append("segmentlar soni mos emas")
    for s in ledger.dialogs():
        if s.final not in ("dubbed", "admin_skipped"):
            problems.append((s.idx, s.char or s.speaker, s.final, s.tr_reason if s.final == "untranslated" else s.tts_reason))
    pct = 100.0 * c["undubbed_dialogs"] / max(c["dialog_segments"], 1)
    no_dub = bool(c["dialog_segments"]) and not (c.get("final_status") or {}).get("dubbed", 0)
    if no_dub:                                                    # v6.17: birorta ham dialog dublyaj qilinmagan — chiqish asl video bilan deyarli bir xil bo'lardi
        reasons.append("birorta dialog dublyaj qilinmadi (natija asl videodan farq qilmaydi)")
    ready = not reasons
    hard = c["unaccounted"] or c["waiting_admin"] or c["uncertain_language"] or no_dub       # 'warn' rejimi ham bularni o'tkazmaydi
    if not ready and not hard:
        if gate == "warn":
            ready = True                                     # qisman natija ruxsat (admin tanlovi) — hisobotda ko'rsatiladi
        elif allow_undubbed_pct > 0 and pct <= allow_undubbed_pct and not c["original_language_remaining"]:
            ready = True
    return QAReport(ready, c, reasons, problems, gate, warnings)


# ---------------------------------------------------------------- tarjima: qayta urinish (faqat yaroqsizlari, takrorsiz)
def fix_translations(ledger: Ledger, batch_fn, single_fn=None, target: str = "uz", rounds: int = 2) -> dict:
    """Yaroqsiz tarjimalarni qayta ishlaydi. batch_fn(texts)->list[str] (LLM zanjiri), single_fn(text)->str (zaxira: Azure/Google...).
    Yaroqli segmentlar qayta yuborilmaydi; bir xil matnlar bir marta (dedup); har segment cheklangan urinish."""
    stats = {"rounds": 0, "requested": 0, "fixed": 0, "calls": 0}
    cache: dict[str, str] = {}
    for r in range(rounds):
        bad = [s for s in ledger.untranslated() if s.tr_attempts <= rounds]
        if not bad:
            break
        stats["rounds"] += 1
        uniq = list(dict.fromkeys(s.text for s in bad if s.text not in cache))
        stats["requested"] += len(uniq)
        if uniq:
            try:
                stats["calls"] += 1
                res = batch_fn(uniq)
                for t, o in zip(uniq, res):
                    if o and is_translated(t, o, target)[0]:
                        cache[t] = o
            except Exception as e:  # noqa: BLE001
                ledger.event("retry_batch_failed", error=type(e).__name__)
        if single_fn is not None and r == rounds - 1:
            for t in [u for u in uniq if u not in cache]:
                try:
                    stats["calls"] += 1
                    o = single_fn(t)
                    if o and is_translated(t, o, target)[0]:
                        cache[t] = o
                except Exception as e:  # noqa: BLE001
                    ledger.event("retry_single_failed", error=type(e).__name__)
        for s in bad:
            s.tr_attempts += 1
            if s.text in cache:
                s.tr, s.tr_status, s.tr_reason = cache[s.text], "ok", "retried"
                stats["fixed"] += 1
            elif not s.tr_reason:
                s.tr_reason = "retry_failed"
    for s in ledger.untranslated():
        s.tr_reason = (s.tr_reason or "failed")
    return stats


# ---------------------------------------------------------------- STT: qamrov
def coverage_gaps(vad_regions, segments, min_len: float = 0.6, min_cover: float = 0.35) -> list[tuple[float, float]]:
    """VAD aniqlagan nutq oraliqlari, STT segmentlari yetarli qoplamagan (yoki umuman yo'q) — tushib qolgan nutq nomzodlari."""
    gaps = []
    for vs, ve in vad_regions:
        if ve - vs < min_len:
            continue
        cov = 0.0
        for s, e, _ in segments:
            cov += max(0.0, min(ve, e) - max(vs, s))
        if cov / max(ve - vs, 1e-6) < min_cover:
            gaps.append((vs, ve))
    merged: list[list[float]] = []
    for g in gaps:
        if merged and g[0] - merged[-1][1] <= 0.5:
            merged[-1][1] = g[1]
        else:
            merged.append([g[0], g[1]])
    return [(a, b) for a, b in merged]


_HALLU = {"thank you", "thanks", "thanks for watching", "thank you for watching", "you", "bye", "bye bye", "subtitles by the amara org community", "subscribe",
          "please subscribe", "like and subscribe", "mbc", "amara org", "спасибо", "спасибо за просмотр", "продолжение следует", "субтитры сделал dimatorzok"}


def is_hallucination(text: str) -> bool:
    """Whisper jim/musiqa/shovqin oraliqlarida tez-tez to'qiydigan iboralar (faqat QAYTA transkripsiya qilingan oraliqlar uchun filtr)."""
    n = norm(text)
    return (not n) or n in _HALLU or len(n.replace(" ", "")) < 2


def merge_segments(base, extra, tol: float = 0.15):
    out = list(base)
    extra = [x for x in extra if not is_hallucination(x[2])]
    for s, e, t in extra:
        if any(min(e, e2) - max(s, s2) > tol * (e - s) + 0.05 for s2, e2, _ in base):
            continue                          # allaqachon qoplangan
        out.append((s, e, t))
    return sorted(out, key=lambda x: (x[0], x[1]))


def suspect_ratio(segments) -> float:
    """Uzunligi >=3 so'z bo'lgan segmentlarning qanchasi tilni aniqlab bo'lmaydigan (garbled/til xatosi)."""
    long_ = [t for _, _, t in segments if len(_TOK.findall(t)) >= 3]
    if not long_:
        return 0.0
    return sum(1 for t in long_ if lang_guess(t) == "unknown") / len(long_)


def robust_transcribe(path: str, transcribe_fn, vad_fn=None, cut_fn=None, retries: int = 3, sleep=time.sleep, language: str = "", log_fn=None, workers: int = 1):
    """Mustahkam STT: (1) butun fayl, bo'sh/xatoda qayta urinish; (2) VAD bo'yicha tushib qolgan nutq oraliqlari alohida qayta transkripsiya
    (qisqa bo'lakda til alohida aniqlanadi); (3) tilni aniqlab bo'lmagan segmentlar bo'lakda aniq til bilan qayta.
    transcribe_fn(path, language=None)->[(s,e,text)]; vad_fn()->[(s,e)]; cut_fn(s,e)->path|None. -> (segments, meta)."""
    meta = {"pass1_segments": 0, "pass1_attempts": 0, "gap_regions": 0, "gap_recovered": 0, "suspect_before": 0, "lang_retried": 0, "errors": []}
    seg: list = []
    for a in range(retries):
        meta["pass1_attempts"] = a + 1
        try:
            seg = [(float(s), float(e), str(t).strip()) for s, e, t in transcribe_fn(path, language=language or None) if str(t).strip()]
            if seg:
                break
            meta["errors"].append("empty_transcript")
            if a >= 1:                      # v6.16: bo'sh javob xato EMAS (past ovoz/musiqa) — 2 urinishdan keyin 12 s kutmay, VAD bo'laklari/subtitrga o'tamiz
                break
            continue
        except Exception as e:  # noqa: BLE001
            meta["errors"].append(type(e).__name__ + ":" + str(e)[:80])
        sleep(min(2.0 * (a + 1), 6.0))
    meta["pass1_segments"] = len(seg)
    meta["raw_pass1"] = [list(x) for x in seg]
    regions = None
    if vad_fn is not None and cut_fn is not None:
        try:
            regions = vad_fn()
        except Exception as e:  # noqa: BLE001
            meta["errors"].append("vad:" + type(e).__name__)
    if not seg and regions:                       # butun fayl STT butunlay ishlamadi -> bo'laklab urinamiz (bitta xato butun videoni buzmasin)
        gaps = [(a, b) for a, b in regions if b - a >= 0.6]
    else:
        gaps = coverage_gaps(regions, seg) if regions else []
    meta["gap_regions"] = len(gaps)
    extra = []

    def _gap(g):
        gs, ge = g
        clip = cut_fn(max(gs - 0.2, 0.0), ge + 0.2)
        if not clip:
            return []
        errs = []
        for lg in ([language or None] if (language or not seg) else [None]):
            try:
                got = transcribe_fn(clip, language=lg)
            except Exception as e:  # noqa: BLE001
                errs.append("gap:" + type(e).__name__)
                continue
            if got:
                off = max(gs - 0.2, 0.0)
                return [(s + off, e + off, str(t).strip()) for s, e, t in got if str(t).strip()], errs
        return [], errs

    todo = gaps[:200]
    if workers > 1 and len(todo) > 1:          # v6.19: mustaqil bo'laklar PARALLEL (natija vaqt tartibida birlashtiriladi)
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=min(workers, len(todo))) as ex:
            results = list(ex.map(_gap, todo))
    else:
        results = [_gap(g) for g in todo]
    for r in results:
        if isinstance(r, tuple):
            extra += r[0]
            meta["errors"] += r[1]
    meta["gap_recovered"] = len(extra)
    seg = merge_segments(seg, extra)
    meta["suspect_before"] = round(suspect_ratio(seg), 3)
    if regions and cut_fn is not None and meta["suspect_before"] > 0.35:         # til aniqlash xatosi: shubhali segmentlarni bo'lakda qayta
        fixed = []
        for s, e, t in seg:
            if len(_TOK.findall(t)) >= 3 and lang_guess(t) == "unknown":
                clip = cut_fn(max(s - 0.1, 0.0), e + 0.1)
                new = None
                for lg in (None, "en"):
                    try:
                        got = transcribe_fn(clip, language=lg) if clip else None
                    except Exception:  # noqa: BLE001
                        got = None
                    if got:
                        txt = " ".join(str(x[2]).strip() for x in got).strip()
                        if txt and lang_guess(txt) != "unknown":
                            new = txt
                            break
                meta["lang_retried"] += 1
                fixed.append((s, e, new or t))
            else:
                fixed.append((s, e, t))
        seg = fixed
    meta["suspect_after"] = round(suspect_ratio(seg), 3)
    if log_fn:
        log_fn(meta)
    return seg, meta
