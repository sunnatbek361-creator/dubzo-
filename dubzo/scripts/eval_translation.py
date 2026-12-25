"""Gemini / Groq / Cloudflare tarjimasini BIR XIL namunada solishtirish (provmgr adapterlari orqali, kalitlar kerak).
  python3 scripts/eval_translation.py tests/data/tr_samples.json [--providers gemini,groq,cloudflare]
Kalit bo'lmasa provayder 'skipped: no key' deb belgilanadi (soxta natija CHIQARILMAYDI). Natija: QA ko'rsatkichlari (trqa); tabiiylik — odam baholashi kerak."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import trqa  # noqa: E402


def main(path, provs):
    data = json.load(open(path, encoding="utf-8"))
    src = [x["text"] for x in data["lines"]]
    budgets = [x.get("sec", 3.0) for x in data["lines"]]
    import provmgr
    outputs, skipped = {}, {}
    for p in provs:
        ad = provmgr.get(p)
        try:
            if ad is None:
                skipped[p] = "not registered"; continue
            why = ad.configured()
            if why:
                skipped[p] = "skipped: " + why; continue
            res = ad.translate(src, "uz", budgets, None, budgets)
            outputs[p] = [r[0] if isinstance(r, (tuple, list)) else r for r in res]
        except Exception as e:  # noqa: BLE001
            skipped[p] = f"error: {type(e).__name__}: {str(e)[:120]}"
    rep = trqa.compare(src, outputs, budgets, data.get("names")) if outputs else {}
    print(json.dumps({"samples": len(src), "compared": rep, "skipped": skipped, "note": "avtomatik QA; tabiiylik odam tomonidan baholanishi kerak"}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1], (sys.argv[sys.argv.index("--providers") + 1] if "--providers" in sys.argv else "gemini,groq,cloudflare").split(","))
