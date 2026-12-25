#!/usr/bin/env python3
"""TTS provayderlarini JONLI tekshirish (haqiqiy API kalitlari kerak; .env dan olinadi).

  python scripts/tts_check.py                 # kalit/limit tekshiruvi (bepul yoki juda arzon so'rovlar)
  python scripts/tts_check.py --voices        # ElevenLabs akkauntlaridagi ovozlar ro'yxati
  python scripts/tts_check.py --synth         # har bir provayderda bitta qisqa gap sintez qilib out/ ga yozadi (belgi sarflaydi!)
  python scripts/tts_check.py --synth --text "Salom" --gender male

Kalitlar hech qachon chop etilmaydi. Natija: 0 — hammasi yaxshi, 1 — kamida bitta sozlangan provayder xato.
"""
import argparse
import asyncio
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))


def load_dotenv(path: Path):
    import os
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.split(" #")[0].strip().strip("'\""))


async def main(args) -> int:
    load_dotenv(ROOT / ".env")
    import tts
    from tts import redact
    from tts.http import AiohttpTransport
    from tts.providers import ElevenLabsProvider

    mgr = tts.build_manager(env=tts.Env(), transport=AiohttpTransport())
    bad = 0
    results = await mgr.check_all()
    print("== API tekshiruvi ==")
    for name, r in sorted(results.items()):
        configured = mgr.providers[name].configured()
        mark = "OK  " if r.get("ok") else ("--  " if not configured else "XATO")
        extra = f" qoldi={r['remaining']}" if r.get("remaining", -1) >= 0 else ""
        print(f"[{mark}] {name:<14} {redact.scrub(r.get('detail', ''))}{extra}")
        bad += int(configured and not r.get("ok"))

    if args.voices:
        print("\n== ElevenLabs ovozlari ==")
        for p in mgr.providers.values():
            if isinstance(p, ElevenLabsProvider) and p.configured():
                try:
                    for v in await p.fetch_voices(mgr.transport):
                        print(f"{p.name}: {v['id']}  {v['name']}  ({v['gender']})")
                except Exception as e:
                    print(f"{p.name}: xato — {redact.scrub(e)}")
                    bad += 1
        await mgr.transport.aclose()

    if args.synth:
        out = Path(args.out)
        out.mkdir(parents=True, exist_ok=True)
        print("\n== Sintez sinovi ==")
        for name, p in sorted(mgr.providers.items()):
            if not p.configured():
                continue
            try:
                path, voice = await mgr.synthesize_text(args.text, "uz", args.gender, out, provider=name)
                final = out / f"{name}_{voice.voice_id}{path.suffix}"
                path.replace(final)
                print(f"[OK  ] {name:<14} {final} ({final.stat().st_size} bayt)")
            except Exception as e:
                print(f"[XATO] {name:<14} {redact.scrub(e)}")
                bad += 1
    if not any(p.configured() and p.family != "edge" for p in mgr.providers.values()):
        print("\nOGOHLANTIRISH: VoiceLab/Gapi/ElevenLabs sozlanmagan — .env ni tekshiring.")
        return 2
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--voices", action="store_true")
    ap.add_argument("--synth", action="store_true")
    ap.add_argument("--text", default="Assalomu alaykum! Bu ovoz sinovi.")
    ap.add_argument("--gender", default="female", choices=["male", "female", "neutral"])
    ap.add_argument("--out", default="tts_check_out")
    sys.exit(asyncio.run(main(ap.parse_args())))
