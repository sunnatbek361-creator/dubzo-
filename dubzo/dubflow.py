"""v6.12/v6.13 — dublyaj oqimi yordamchilari (cloud_dub.dub dan chaqiriladi): admin qarorlarini qo'llash, TTS tiklash, QA daftari saqlash.
Hamma tashqi chaqiruvlar (TTS/tarjima/ffmpeg) funksiya sifatida beriladi -> tarmoqsiz testlanadi."""
from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

import dialogue
import mixer

log = logging.getLogger("dubflow")


# ------------------------------------------------------------------ admin qarorlari (jins)
def apply_video_gender_decisions(video_id: str, speakers: list[str], verdicts: dict, ledger: dialogue.Ledger | None = None) -> tuple[dict, dict]:
    """Video darajasidagi faol admin qarorlari (male/female) verdictni TASDIQLANGAN qiladi; 'unknown' -> UNCERTAIN qoladi (neytral ovoz siyosati), qayta so'ralmaydi.
    Qaror faqat qaror qilingan segment HOZIR ham shu spikerga tegishli bo'lsa amal qiladi. -> (verdicts, {spiker: qaror})."""
    import adminreview
    import gendercls
    applied: dict = {}
    for sp in sorted(set(speakers)):
        d = adminreview.gender_for_video(video_id, sp, seg_speaker_of=lambda i: speakers[i])
        if not d:
            continue
        applied[sp] = d
        if d["gender"] in ("male", "female"):
            verdicts[sp] = gendercls.Verdict(label=d["gender"], confidence=1.0, calibrated=False, mode="admin", reasons=["admin_confirmed"])
    if ledger is not None:
        for s in ledger.dialogs():
            d = applied.get(s.speaker)
            if d:
                s.spk_status = "admin"
    return verdicts, applied


def apply_language_decisions(video_id: str, ledger: dialogue.Ledger) -> dict:
    """UNCERTAIN_LANGUAGE segmentlar uchun admin qarori: til kodi -> shu til bilan davom; 'skip' -> admin_skip (aniq dublyajsiz, hisobga olingan)."""
    import adminreview
    n = {"lang": 0, "skip": 0}
    for s in ledger.dialogs():
        if s.lang_status not in ("uncertain_language", "unsupported_language"):
            continue
        d = adminreview.language_for_segment(video_id, s.idx)
        if not d:
            continue
        if d["lang"] == "skip":
            s.admin_skip, s.lang_status = True, "admin"
            n["skip"] += 1
        else:
            s.src_lang, s.lang_status, s.lang_conf = d["lang"], "admin", 1.0
            n["lang"] += 1
    return n


def hint_langs(ledger: dialogue.Ledger) -> list[str]:
    """Tarjimon uchun har segment manba tili (bo'sh = noma'lum)."""
    return [s.src_lang if s.src_lang not in ("", "und") else "" for s in ledger.segs]


# ------------------------------------------------------------------ TTS tiklash
def backoff(k: int, base: float = 0.5, cap: float = 8.0) -> float:
    return min(base * (2 ** k), cap)


def recover_tts(ledger: dialogue.Ledger, paths: list, retry_fn, fallback_fn, max_retries: int = 2, sleep=time.sleep, validate=None) -> dict:
    """Har tarjima qilingan dialog uchun yaroqli TTS klipini ta'minlaydi (mavjud yaroqli klip qayta ishlanmaydi):
    1) yaroqlilik tekshiruvi (bor, o'qiladi, jim emas, kesilmagan); 2) asosiy ovozda exponential backoff bilan retry_fn(i, k);
    3) fallback_fn(i, reason) -> (yo'l|None, ovoz_yorlig'i, holat) — holat 'policy' bo'lsa dublyajsiz (siyosat), aks holda yo'l yaroqli bo'lishi shart.
    Bitta qator xatosi boshqalarni to'xtatmaydi. paths joyida yangilanadi."""
    validate = validate or (lambda p: mixer.validate_any(p))
    st = {"ok": 0, "retried": 0, "fallback": 0, "failed": 0, "policy": 0, "waiting_admin": 0}
    for s in ledger.dialogs():
        i = s.idx
        if s.admin_skip or s.final in ("uncertain_language",):
            continue
        if s.tr_status != "ok":
            s.tts_status, s.tts_reason = "failed", "no_translation"
            st["failed"] += 1
            continue
        if s.voice_status == "waiting_admin":
            s.tts_status, s.tts_reason = "pending", "waiting_admin"
            st["waiting_admin"] += 1
            continue
        p = paths[i] if i < len(paths) else None
        ok, why, _ = validate(p) if p else (False, "missing", {})
        s.tts_attempts = max(s.tts_attempts, 1)
        k = 0
        while not ok and k < max_retries:
            sleep(backoff(k))
            k += 1
            s.tts_attempts += 1
            try:
                p = retry_fn(i, k)
            except Exception as e:  # noqa: BLE001
                p, why = None, "retry_error:" + type(e).__name__
            if p:
                ok, why, _ = validate(p)
            if ok:
                st["retried"] += 1
                s.notes.append("tts_retry_ok")
        if not ok:
            try:
                p2, label, status = fallback_fn(i, why)
            except Exception as e:  # noqa: BLE001
                p2, label, status = None, "", "error:" + type(e).__name__
            if status == "policy":
                s.tts_status, s.tts_reason = "skipped_policy", why or "policy"
                paths[i] = None
                st["policy"] += 1
                continue
            if p2:
                ok2, why2, _ = validate(p2)
                if ok2:
                    p, ok, s.voice = p2, True, label
                    st["fallback"] += 1
                    s.notes.append("tts_fallback")
                else:
                    why = why2
            elif status:
                why = status
        if ok:
            paths[i] = p
            s.tts_status, s.tts_reason = "ok", ""
            st["ok"] += 1
        else:
            paths[i] = None
            s.tts_status, s.tts_reason = "failed", why or "failed"
            st["failed"] += 1
    return st


# ------------------------------------------------------------------ oynalar va QA saqlash
def dub_windows(ledger: dialogue.Ledger) -> list[tuple[float, float]]:
    """Asl nutq bostiriladigan oynalar: FAQAT muvaffaqiyatli dublyaj qilingan dialoglar (dublyajsizlarning asl ovozi saqlanadi)."""
    return [(s.start, s.end) for s in ledger.dialogs() if s.final == "dubbed"]


def save_ledger(ledger: dialogue.Ledger, wd, video_id: str = "", qa: dialogue.QAReport | None = None, extra: dict | None = None):
    """workdir/coverage.json + (video bo'yicha) STORAGE_DIR/ledgers/<video_id>.json (restartdan keyin ham ko'rinadi). Faqat matn/raqam; kalit YO'Q."""
    data = ledger.to_json()
    if qa is not None:
        data["qa"] = {"ready": qa.ready, "reasons": qa.reasons, "gate": qa.gate, "text": qa.text()}
    if extra:
        data["extra"] = extra
    try:
        Path(wd).mkdir(parents=True, exist_ok=True)
        (Path(wd) / "coverage.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    except OSError:
        pass
    try:
        base = os.environ.get("STORAGE_DIR") or os.path.join(os.environ.get("TMPDIR", "/tmp"), "dubzo_storage")
        d = Path(base) / "ledgers"
        d.mkdir(parents=True, exist_ok=True)
        tmp = d / f"{(video_id or 'x')[:40]}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, d / f"{(video_id or 'x')[:40]}.json")
    except OSError:
        pass
    try:
        import db
        db.set_setting("last_dub_qa", json.dumps({"t": int(time.time()), "summary": data["summary"], "qa": data.get("qa", {}).get("text", "")}, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass
    return data


def _storage(sub: str) -> Path:
    base = os.environ.get("STORAGE_DIR") or os.path.join(os.environ.get("TMPDIR", "/tmp"), "dubzo_storage")
    d = Path(base) / sub
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_transcript(video_id: str, raw_segments, meta: dict | None, wd=None) -> str:
    """Original (STT) transkripsiya saqlanadi: STORAGE_DIR/transcripts/<video_id>.json (30 kundan keyin tozalanadi) + workdir nusxasi. Faqat matn/vaqt."""
    data = {"video_id": video_id, "t": int(time.time()), "segments": [[round(float(a), 3), round(float(b), 3), str(t)] for a, b, t in raw_segments],
            "meta": {k: v for k, v in (meta or {}).items() if k != "raw_pass1"}}
    path = ""
    try:
        d = _storage("transcripts")
        f = d / f"{video_id[:40]}.json"
        tmp = d / f"{video_id[:40]}.tmp"
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, f)
        path = str(f)
    except OSError:
        pass
    if wd is not None:
        try:
            (Path(wd) / "transcript_original.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return path


def load_transcript(video_id: str):
    try:
        d = json.loads((_storage("transcripts") / f"{video_id[:40]}.json").read_text(encoding="utf-8"))
        return [(a, b, t) for a, b, t in d["segments"]]
    except (OSError, ValueError, KeyError):
        return None


def purge_transcripts(days: int = 30) -> int:
    n = 0
    for sub in ("transcripts", "ledgers"):
        for f in _storage(sub).glob("*.json"):
            try:
                if time.time() - f.stat().st_mtime > days * 86400:
                    f.unlink()
                    n += 1
            except OSError:
                pass
    return n


def append_report(wd, text: str):
    """Admin hisobotiga (tts_report.txt, main.py shuni yuboradi) QA satrini qo'shadi."""
    try:
        p = Path(wd) / "tts_report.txt"
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        p.write_text((old + "\n\n" if old else "") + text, encoding="utf-8")
    except OSError:
        pass


# ---------------------------------------------------------------- v6.15: xato logi o'qish (admin /dubqa)
def _ledger_dir() -> Path:
    base = os.environ.get("STORAGE_DIR") or os.path.join(os.environ.get("TMPDIR", "/tmp"), "dubzo_storage")
    return Path(base) / "ledgers"


def list_ledgers(n: int = 10) -> list:
    """Oxirgi n ta saqlangan dublyaj hisoboti: [(video_id, mtime, tayyor, dialoglar, muvaffaqiyatsiz)]. Restartdan keyin ham ishlaydi."""
    d = _ledger_dir()
    out = []
    try:
        files = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)[:max(1, n)]
    except OSError:
        return out
    for p in files:
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            s = data.get("summary", {})
            fails = sum(1 for g in data.get("segments", []) if g.get("kind") == "dialog" and g.get("final") not in ("dubbed", "admin_skipped"))
            out.append((p.stem, int(p.stat().st_mtime), bool((data.get("qa") or {}).get("ready")), s.get("dialog_segments", 0), fails))
        except (OSError, ValueError):
            out.append((p.stem, 0, False, 0, -1))
    return out


def ledger_report(video_id: str, max_lines: int = 25) -> str:
    """Bitta videoning segment darajasidagi xatolari (bosqich + sabab). Faqat matn; kalit YO'Q; manba matni qisqartiriladi."""
    vid = "".join(c for c in str(video_id) if c.isalnum() or c in "_-.")[:40]
    p = _ledger_dir() / f"{vid}.json"
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "Hisobot topilmadi (video_id noto'g'ri yoki hali dublyaj qilinmagan)."
    s = data.get("summary", {})
    q = data.get("qa") or {}
    head = [f"video {vid}: {'TAYYOR' if q.get('ready') else 'TAYYOR EMAS'} (gate={q.get('gate', '?')})",
            f"dialog {s.get('dialog_segments', 0)} · tarjima {s.get('translated_segments', 0)} · TTS {s.get('tts_created_segments', 0)} · TTS xato {s.get('tts_failed_segments', 0)}"]
    for r in (q.get("reasons") or [])[:6]:
        head.append(f"• {str(r)[:140]}")
    bad = [g for g in data.get("segments", []) if g.get("kind") == "dialog" and g.get("final") not in ("dubbed", "admin_skipped")]
    for g in bad[:max_lines]:
        why = g.get("tr_reason") if g.get("tr_status") != "ok" else g.get("tts_reason")
        head.append(f"#{g.get('idx')} {g.get('start', 0):.1f}-{g.get('end', 0):.1f}s {g.get('speaker', '?')} [{g.get('src_lang', '?')}] {g.get('final')} — {str(why or '')[:60]} | {str(g.get('src', ''))[:40]}")
    if len(bad) > max_lines:
        head.append(f"… yana {len(bad) - max_lines} ta")
    v = (data.get("meta") or {}).get("verify")
    if v:
        head.append(f"A/V: {'OK' if v.get('ok') else 'MUAMMO'} farq {v.get('av_diff')} s {v.get('problems') or ''}")
    return "\n".join(head)[:3800]
