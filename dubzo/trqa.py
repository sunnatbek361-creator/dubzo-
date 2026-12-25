"""v6.9 — tarjima SIFAT tekshiruvi (QA): to'liqlik, takror, tartib, uzunlik byudjeti, tarjima qilinmagan qoldiq, nom izchilligi.
Bu qoidaga asoslangan avtomatik tekshiruv — tarjima TABIIYLIGINI baholamaydi (buni faqat o'zbek tilini biladigan odam baholay oladi).
Real Gemini/Groq/Cloudflare taqqoslash uchun scripts/eval_translation.py — kalitlar bilan ishga tushiriladi."""
from __future__ import annotations

import re

CPS_UZ = 14.0
BUDGET_SLACK = 1.12
_EN_STOP = {"the", "and", "you", "are", "is", "was", "that", "this", "with", "for", "not", "have", "what", "your", "but", "they", "from",
            "will", "would", "there", "can", "just", "don't", "i'm", "it's", "he", "she", "we", "my", "me", "do", "to", "of", "in", "on", "it"}
_UZ_MARK = {"va", "bu", "men", "sen", "siz", "u", "biz", "nima", "yo'q", "ha", "emas", "uchun", "bilan", "endi", "qani", "juda", "mening", "sening",
            "kerak", "bor", "yoq", "ham", "lekin", "agar", "nega", "qanday", "qayerda", "bo'ldi", "bo'ladi", "mumkin", "yaxshi"}
_CYR = re.compile(r"[\u0400-\u04FF]")
_WORD = re.compile(r"[A-Za-z\u02BB\u02BC'‘’`ʻʼ]+")
_DIGIT = re.compile(r"\d")


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


def _words(s: str) -> list[str]:
    return [w.lower() for w in _WORD.findall(s or "")]


def en_ratio(s: str) -> float:
    ws = _words(s)
    return (sum(1 for w in ws if w in _EN_STOP) / len(ws)) if ws else 0.0


def uz_markers(s: str) -> int:
    return sum(1 for w in _words(s) if w.replace("’", "'").replace("ʻ", "'") in _UZ_MARK)


def check(src: list[str], out: list[str], budgets: list[float] | None = None, names: dict[str, str] | None = None) -> dict:
    """src/out — parallel ro'yxatlar. budgets[i] — satr uchun soniyalar. names — {asl_nom: kutilgan_o'zbekcha_yozilishi}.
    Qaytaradi: {"ok": bool, "issues": [{"i", "kind", "detail"}], "counts": {...}}."""
    issues: list[dict] = []

    def add(i, kind, detail=""):
        issues.append({"i": i, "kind": kind, "detail": detail})

    if len(src) != len(out):
        add(-1, "count_mismatch", f"src={len(src)} out={len(out)}")
    n = min(len(src), len(out))
    for i in range(n):
        s, o = (src[i] or "").strip(), (out[i] or "").strip()
        if s and not o:
            add(i, "dropped", "bo'sh tarjima")
            continue
        if not s:
            continue
        ns, no = _norm(s), _norm(o)
        if len(ns) >= 12 and ns == no and en_ratio(s) > 0.15:
            add(i, "untranslated", "asl matn o'zgarishsiz qaytgan")
        elif _CYR.search(o) and not _CYR.search(s):
            add(i, "script_mismatch", "natijada kirill (o'zbek lotin yozuvi kutiladi)")
        elif len(_words(o)) >= 4 and en_ratio(o) >= 0.3 and uz_markers(o) == 0:
            add(i, "english_residue", f"inglizcha so'zlar ulushi {en_ratio(o):.2f}")
        if _DIGIT.search(o):
            add(i, "digits", "raqamlar so'z bilan yozilishi kerak")
        if len(s) >= 25 and len(o) <= max(3, len(s) // 8):
            add(i, "too_short", f"asl {len(s)} harf, natija {len(o)}")
        if budgets and i < len(budgets) and budgets[i]:
            lim = max(12, int(budgets[i] * CPS_UZ)) * BUDGET_SLACK
            if len(o) > lim:
                add(i, "over_budget", f"{len(o)} > {int(lim)} harf")
    # takror: turli asl satrlar uchun bir xil (yoki ketma-ket bir xil) tarjima
    seen: dict[str, int] = {}
    for i in range(n):
        o = _norm(out[i])
        if len(o) < 14:
            continue
        j = seen.get(o)
        if j is not None and _norm(src[i]) != _norm(src[j]):
            add(i, "duplicated", f"{j}-satr bilan bir xil tarjima")
        seen.setdefault(o, i)
    # nom izchilligi
    for nm, uz in (names or {}).items():
        for i in range(n):
            if re.search(r"\b" + re.escape(nm) + r"\b", src[i] or "", re.I) and uz and \
                    not re.search(r"(?<![A-Za-z])" + re.escape(uz), out[i] or "", re.I):      # old chegara; o'zbek qo'shimchalari (Jonga) ruxsat
                add(i, "name_inconsistent", f"'{nm}' -> '{uz}' kutilgan")
    kinds: dict[str, int] = {}
    for it in issues:
        kinds[it["kind"]] = kinds.get(it["kind"], 0) + 1
    return {"ok": not issues, "issues": issues, "counts": kinds, "n": n, "issue_rate": round(len({it["i"] for it in issues if it["i"] >= 0}) / max(1, n), 3)}


def order_ok(ids: list[int], expected: list[int]) -> bool:
    """Model qaytargan 'i' lar kutilgan ketma-ketlikda, takror/yo'qotishsiz."""
    return list(ids) == list(expected)


def flagged(rep: dict, kinds=("dropped", "untranslated", "duplicated", "script_mismatch", "english_residue", "too_short")) -> list[int]:
    """Qayta tarjima qilishga arziydigan satr indekslari."""
    return sorted({it["i"] for it in rep["issues"] if it["kind"] in kinds and it["i"] >= 0})


def compare(src: list[str], outputs: dict[str, list[str]], budgets: list[float] | None = None, names: dict | None = None) -> dict:
    """Bir xil namunada bir nechta provayder natijasi: har biri uchun QA hisoboti + provayderlar o'zaro kelishuvi (bir xil satrlar ulushi)."""
    res = {}
    for p, o in outputs.items():
        r = check(src, o, budgets, names)
        res[p] = {"issue_rate": r["issue_rate"], "counts": r["counts"], "avg_len": round(sum(len(x or "") for x in o) / max(1, len(o)), 1)}
    ps = sorted(outputs)
    agree = {}
    for a in range(len(ps)):
        for b in range(a + 1, len(ps)):
            A, B = outputs[ps[a]], outputs[ps[b]]
            m = min(len(A), len(B))
            agree[f"{ps[a]}~{ps[b]}"] = round(sum(1 for i in range(m) if _norm(A[i]) == _norm(B[i])) / max(1, m), 3)
    return {"providers": res, "exact_agreement": agree}
