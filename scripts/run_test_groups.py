"""Testlarni KICHIK GURUHLARGA bo'lib ishga tushiradi (pytest), har guruh uchun JUnit XML, timeout va checkpoint bilan.
Bir guruhdagi xato/timeout qolganlarini to'xtatmaydi. --resume: oldin MUVAFFAQIYATLI tugagan guruhlar o'tkazib yuboriladi (sandbox to'xtasa davom ettirish).
  python3 scripts/run_test_groups.py [--root DIR] [--out DIR] [--resume] [--timeout 480] [--only g1,g2]
Natija: OUT/junit_<guruh>.xml, OUT/<guruh>.log, OUT/checkpoint.json, OUT/summary.md. Chiqish kodi: 0 = hamma guruh o'tdi, 1 = xato/timeout bor."""
import argparse, json, os, re, resource, subprocess, sys, time
import xml.etree.ElementTree as ET
from pathlib import Path

GROUPS = [  # (nom, fayl regex) — tartib bo'yicha: fayl birinchi mos kelgan guruhga tushadi
    ("g1_core", r"test_(core|api|integration|jobs|keystore|manager|providers|gemini|cfai|browser)\.py"),
    ("g2_v5_v7", r"test_(v5|v6|v7_\w+)\.py|test_v6_(apilogic|backup|import|migration|miniapp_static|premium|sponsor|sync|timbre)\.py"),
    ("g3_v6_queue_chars", r"test_v6_(jobqueue|5_medialinks|6_characters|6_inbox)\.py|test_v6_5\w*\.py|test_v6_6\w*\.py"),
    ("g4_v67_v68", r"test_v6[78]_\w+\.py"),
    ("g5_audio_voice", r"test_v(69|610|611)_\w+\.py"),
    ("g6_dialogue_v612", r"test_v612_\w+\.py"),
    ("g7_admin_resilience_v613", r"test_v613_\w+\.py"),
    ("g8_emotion_v614", r"test_v614_\w+\.py"),
    ("g9_ops_v615", r"test_v615_\w+\.py"),
    ("g10_subs_v616", r"test_v616_\w+\.py"),
    ("g11_pipeline_v617", r"test_v617_\w+\.py"),
    ("g12_fix_v618", r"test_v618_\w+\.py"),
    ("g13_speed_v619", r"test_v619_\w+\.py"),
    ("g14_v620", r"test_v620\.py"),
    ("g15_security_v621", r"test_v621_\w+\.py"),
    ("g16_gender_audio_v622", r"test_v622\.py"),
    ("g17_identity_security_ads_v623", r"test_v623_\w+\.py"),
]


def assign(files):
    out = {g: [] for g, _ in GROUPS}
    out["g9_misc"] = []
    for f in sorted(files):
        for g, rx in GROUPS:
            if re.fullmatch(rx, f):
                out[g].append(f)
                break
        else:
            out["g9_misc"].append(f)
    return {g: v for g, v in out.items() if v}


def junit_counts(p):
    try:
        r = ET.parse(p).getroot()
        s = r if r.tag == "testsuite" else r.find("testsuite")
        return {k: int(s.get(k, 0)) for k in ("tests", "failures", "errors", "skipped")}
    except Exception:  # noqa: BLE001
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    ap.add_argument("--out", default="")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--timeout", type=int, default=480)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    root = Path(a.root)
    out = Path(a.out or root / "test_out")
    out.mkdir(parents=True, exist_ok=True)
    ck_path = out / "checkpoint.json"
    ck = json.loads(ck_path.read_text()) if (a.resume and ck_path.exists()) else {}
    files = [p.name for p in (root / "tests").glob("test_*.py")]
    groups = assign(files)
    if a.only:
        groups = {g: v for g, v in groups.items() if g in a.only.split(",")}
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("DB_PATH", None)
    for g, fl in groups.items():
        if a.resume and ck.get(g, {}).get("status") == "passed":
            print(f"[skip] {g} (oldin o'tgan)")
            continue
        junit = out / f"junit_{g}.xml"
        cmd = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={junit}"] + [f"tests/{f}" for f in fl]
        t0 = time.time()
        try:
            r = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=a.timeout, env=env)
            status = "passed" if r.returncode == 0 else "failed"
            log = (r.stdout or "") + (r.stderr or "")
        except subprocess.TimeoutExpired as e:
            status = "timeout"
            log = ((e.stdout or b"").decode(errors="replace") if isinstance(e.stdout, bytes) else (e.stdout or "")) + f"\nTIMEOUT {a.timeout}s"
        dt = time.time() - t0
        (out / f"{g}.log").write_text(log[-20000:], encoding="utf-8")
        ck[g] = {"status": status, "seconds": round(dt, 1), "files": len(fl), "counts": junit_counts(junit),
                 "peak_children_rss_mb": round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024, 0), "finished": int(time.time())}
        ck_path.write_text(json.dumps(ck, indent=1), encoding="utf-8")       # har guruhdan keyin checkpoint
        print(f"[{status}] {g}: {ck[g]['counts']} {dt:.0f}s")
    rows = ["| guruh | holat | testlar | xato | o'tkazilgan | vaqt (s) | fayllar |", "|---|---|---|---|---|---|---|"]
    tot = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for g in groups:
        c = ck.get(g, {})
        k = c.get("counts") or {}
        for kk in tot:
            tot[kk] += k.get(kk, 0)
        rows.append(f"| {g} | {c.get('status', '—')} | {k.get('tests', '—')} | {k.get('failures', 0) + k.get('errors', 0)} | {k.get('skipped', 0)} | {c.get('seconds', '—')} | {c.get('files', '—')} |")
    rows.append(f"| **jami** | | {tot['tests']} | {tot['failures'] + tot['errors']} | {tot['skipped']} | | |")
    (out / "summary.md").write_text("\n".join(rows) + "\n", encoding="utf-8")
    print("\n".join(rows))
    return 0 if all(ck.get(g, {}).get("status") == "passed" for g in groups) else 1


if __name__ == "__main__":
    sys.exit(main())
