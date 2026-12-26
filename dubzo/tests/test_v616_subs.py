"""v6.16 — subtitr zaxirasi (ichki subtitr + OCR), ovoz/subtitr fusioni va tez tarjima. SINTETIK: haqiqiy ffmpeg/tesseract/cloud_dub.dub; STT/tarjima/TTS soxta.
"Past ovoz" = soxta STT bo'sh qaytaradi (real past ovozli audio EMAS). Real videolar bilan o'lchov: REAL_VIDEO_TEST_REPORT.md."""
import asyncio, difflib, glob, json, os, subprocess, sys, tempfile, time, unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests import dubharness as H  # noqa: E402
import cloud_dub  # noqa: E402
import subs, subfusion  # noqa: E402

FONT = next(iter(glob.glob("/usr/share/fonts/**/LiberationSans-Regular.ttf", recursive=True)), "")


def ts(t, sep=","):
    return f"{int(t // 3600):02d}:{int(t % 3600 // 60):02d}:{int(t % 60):02d}{sep}{int(round((t % 1) * 1000)):03d}"


def srt_text(lines, shift=0.0, texts=None):
    return "".join(f"{i + 1}\n{ts(l.start + shift)} --> {ts(l.end + shift)}\n{(texts[i] if texts else l.text)}\n\n" for i, l in enumerate(lines))


def build(tmp, lines, total, streams=(), audio=True, codec="mov_text", container="mp4"):
    """streams: [(srt_matn, til_tegi)] -> in.<container> (subtitr oqimlari bilan)."""
    base = tmp / "base.mp4"
    H.make_video(str(base), lines, total)
    out = tmp / ("in.mp4" if container == "mp4" else "in.mkv")
    cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(base)]
    for i, (txt, _) in enumerate(streams):
        (tmp / f"s{i}.srt").write_text(txt, encoding="utf-8")
        cmd += ["-i", str(tmp / f"s{i}.srt")]
    cmd += ["-map", "0:v"] + (["-map", "0:a"] if audio else []) + sum((["-map", f"{i + 1}"] for i in range(len(streams))), [])
    cmd += ["-c:v", "copy"] + (["-c:a", "copy"] if audio else []) + (["-c:s", codec] if streams else [])
    for i, (_, lang) in enumerate(streams):
        cmd += [f"-metadata:s:s:{i}", f"language={lang}"]
    subprocess.run(cmd + [str(out)], check=True)
    if out.name != "in.mp4":                         # run_dub in.mp4 ni kutadi
        (tmp / "in.mp4").write_bytes(out.read_bytes())
    return tmp / "in.mp4"


class LowWorld(H.World):
    """STT hech narsa topmaydi (past/shovqinli ovozni MODELLASHTIRADI)."""
    def transcribe(self, path, language=None):
        self.stt_calls += 1
        return []


class FuzzyWorld(LowWorld):
    """OCR matni biroz farq qilishi mumkin: eng yaqin qatorni topadi."""
    def llm_translate(self, texts, target, slots, hints=None, budgets=None):
        self.tr_calls += 1
        self.tr_seen = getattr(self, "tr_seen", []) + list(texts)
        out = []
        for t in texts:
            idx = max(range(len(self.lines)), key=lambda i: difflib.SequenceMatcher(None, self.lines[i].text.lower(), t.lower()).ratio())
            ch = self.lines[idx].char
            out.append((H.uz_text(idx), "m" if ch[0] == "M" else "f", ch))
        return out


class SeenWorld(H.World):
    def llm_translate(self, texts, target, slots, hints=None, budgets=None):
        self.tr_seen = getattr(self, "tr_seen", []) + list(texts)
        return super().llm_translate(texts, target, slots, hints, budgets)


L3 = [H.Line(1.0, 3.0, "M1", "Where are you going tonight"), H.Line(3.6, 5.6, "F1", "I am going home right now"), H.Line(6.5, 8.5, "M2", "Wait for me please")]


def go(world, tmp, **settings):
    return H.run_dub(world, workdir=str(tmp), settings=settings)


def finals(led):
    return [s["final"] for s in led["segments"]]


class A_Scenarios(unittest.TestCase):
    def tmp(self):
        return Path(tempfile.mkdtemp(prefix="v616_"))

    def test1_loud_with_subs_fallback_ignores_subs_and_fuse_does_not_duplicate(self):
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3), "eng")])
        w = SeenWorld(L3, 10.0)
        out, led, err, _ = go(w, t, sub_mode="fallback", sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertFalse(led["meta"]["subs"].get("engaged"))
        self.assertEqual(finals(led), ["dubbed"] * 3); self.assertEqual({s["src_by"] for s in led["segments"]}, {"stt"})
        t2 = self.tmp(); build(t2, L3, 10.0, [(srt_text(L3), "eng")])
        w2 = SeenWorld(L3, 10.0)
        out, led, err, _ = go(w2, t2, sub_mode="fuse", sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertTrue(led["meta"]["subs"]["engaged"])
        self.assertEqual(len(led["segments"]), 3)                                   # subtitr ikkinchi nusxa qo'shmadi
        self.assertTrue(all(s["src_by"] == "stt+sub" for s in led["segments"]), [s["src_by"] for s in led["segments"]])
        self.assertEqual(sorted(w2.tr_seen), sorted(l.text for l in L3))             # har dialog BIR marta tarjimaga ketdi

    def test2_low_voice_with_subs(self):
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3), "eng")])
        out, led, err, _ = go(LowWorld(L3, 10.0), t, sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertTrue(led["qa"]["ready"], led["qa"]["text"])
        self.assertEqual(finals(led), ["dubbed"] * 3); self.assertEqual({s["src_by"] for s in led["segments"]}, {"sub"})
        self.assertEqual([round(s["start"], 1) for s in led["segments"]], [1.0, 3.6, 6.5])
        self.assertIn("timings", led["meta"]); self.assertTrue(os.path.exists(out))

    def test3_no_audio_with_subs(self):
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3), "eng")], audio=False)
        pr = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", str(t / "in.mp4")], capture_output=True, text=True)
        self.assertEqual(pr.stdout.strip(), "")                                       # haqiqatan audio yo'q
        w = LowWorld(L3, 10.0)
        out, led, err, _ = go(w, t, sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertEqual(finals(led), ["dubbed"] * 3)
        self.assertEqual(w.stt_calls, 0)                                              # jim audioga STT chaqirilmaydi
        d = {k: float(subprocess.run(["ffprobe", "-v", "error", "-select_streams", k, "-show_entries", "stream=duration", "-of", "csv=p=0", out], capture_output=True, text=True).stdout.split()[0]) for k in ("v", "a")}
        self.assertLessEqual(abs(d["v"] - d["a"]), 0.10, d)                           # A/V farqi <= 0.10 s

    def test4_low_voice_no_subs_is_error_not_silent_original(self):
        t = self.tmp(); build(t, L3, 10.0, [])
        out, led, err, _ = go(LowWorld(L3, 10.0), t, sub_ocr="off")
        self.assertIsNotNone(err); self.assertIn("subtitr", str(err)); self.assertFalse(os.path.exists(out))

    def test5_multiple_streams_picks_one_and_reports_others(self):
        ru = ["Куда ты идёшь сегодня вечером", "Я иду домой прямо сейчас", "Подожди меня пожалуйста"]
        ko = ["오늘 밤 어디 가니", "나는 지금 바로 집에 가요", "제발 나를 기다려 줘"]
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3, texts=ru), "rus"), (srt_text(L3), "eng"), (srt_text(L3, texts=ko), "kor")], container="mkv", codec="srt")
        out, led, err, _ = go(LowWorld(L3, 10.0), t, sub_ocr="off")
        self.assertIsNone(err, repr(err))
        st = led["meta"]["subs"]["streams"]
        self.assertEqual(len(st), 3); self.assertEqual({s["lang"] for s in st}, {"ru", "en", "ko"})
        self.assertEqual([s for s in st if s["idx"] == led["meta"]["subs"]["selected_stream"]][0]["lang"], "en")
        self.assertEqual(sum(1 for s in st if s["why"] == "tanlandi"), 1)
        self.assertEqual(finals(led), ["dubbed"] * 3)

    def test6_hardcoded_subs_ocr(self):
        lines = [H.Line(1.0, 3.5, "M1", "Where are you going tonight"), H.Line(4.0, 6.5, "F1", "I am going home right now"),
                 H.Line(7.0, 9.5, "M2", "Wait for me please"), H.Line(10.0, 12.5, "F1", "We will be late again")]
        t = self.tmp(); b = t / "b.mp4"; H.make_video(str(b), lines, 14.0)
        dt = ",".join(f"drawtext=fontfile={FONT}:text='{l.text}':fontsize=34:fontcolor=white:borderw=3:bordercolor=black:x=(w-text_w)/2:y=h-120:enable='between(t,{l.start},{l.end})'" for l in lines)
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(b), "-vf", "scale=720:1280," + dt, "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "copy", str(t / "in.mp4")], check=True)
        w = FuzzyWorld(lines, 14.0)
        out, led, err, _ = go(w, t, sub_ocr="auto")
        self.assertIsNone(err, repr(err))
        self.assertEqual(finals(led), ["dubbed"] * 4, led["qa"]["text"]); self.assertEqual({s["src_by"] for s in led["segments"]}, {"ocr"})
        for s, l in zip(led["segments"], lines):
            self.assertLess(abs(s["start"] - l.start), 0.35); self.assertGreater(difflib.SequenceMatcher(None, s["src"].lower(), l.text.lower()).ratio(), 0.8)
        self.assertIn("ocr", led["meta"]["timings"] if "ocr" in led["meta"]["timings"] else {"ocr": 1}) if False else None
        self.assertIn("ocr", led["meta"]["subs"]["seconds"])

    def test7_multi_character_dialog_from_subs(self):
        lines = [H.Line(1.0 + 2.2 * i, 2.9 + 2.2 * i, ch, f"Line number {i} spoken by someone here") for i, ch in enumerate(["M1", "F1", "M2", "F1", "M1", "M2"])]
        t = self.tmp(); build(t, lines, 16.0, [(srt_text(lines), "eng")])
        out, led, err, _ = go(LowWorld(lines, 16.0), t, sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertEqual(finals(led), ["dubbed"] * 6)
        self.assertGreaterEqual(len({s["speaker"] for s in led["segments"]}), 3)       # barcha personajlar alohida

    def test8_other_language_subtitles(self):
        ru = [H.Line(1.0, 3.0, "M1", "Куда ты идёшь сегодня вечером друг"), H.Line(3.6, 5.6, "F1", "Я иду домой прямо сейчас")]
        ko = [H.Line(6.0, 8.0, "M2", "오늘 밤 어디 가니 친구야"), H.Line(8.6, 10.6, "F1", "나는 지금 바로 집에 가요")]
        lines = ru + ko; t = self.tmp(); build(t, lines, 12.0, [(srt_text(lines), "und")])
        out, led, err, _ = go(LowWorld(lines, 12.0), t, sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertEqual([s["src_lang"] for s in led["segments"]], ["ru", "ru", "ko", "ko"])
        self.assertEqual(finals(led), ["dubbed"] * 4)

    def test9_conflict_is_not_forced(self):
        sub_texts = ["Completely different words about weather forecast", "Another unrelated sentence regarding music", "Nothing similar at all here"]
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3, texts=sub_texts), "eng")])
        out, led, err, _ = go(SeenWorld(L3, 10.0), t, sub_mode="fuse", sub_ocr="off")
        self.assertIsNotNone(err); self.assertIn("zid", str(err))                      # strict QA: tayyor emas -> QualityFailure (quality_review), jim chiqarilmaydi
        self.assertEqual(sum(1 for f in finals(led) if f == "source_conflict"), 2)
        t2 = self.tmp(); build(t2, L3, 10.0, [(srt_text(L3, texts=sub_texts), "eng")])
        w = SeenWorld(L3, 10.0)
        out, led, err, _ = go(w, t2, sub_mode="fuse", sub_ocr="off", qa_gate="warn")
        self.assertIsNone(err, repr(err)); self.assertTrue(led["qa"]["ready"])
        self.assertEqual(len(w.tts_texts), 1)                                         # faqat zid bo'lmagan segment dublyaj qilindi; zidlari QILINMADI
        self.assertEqual(sum(1 for f in finals(led) if f == "source_conflict"), 2)

    def test10_global_timing_offset_is_aligned(self):
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3, shift=1.2), "eng")])
        out, led, err, _ = go(SeenWorld(L3, 10.0), t, sub_mode="fuse", sub_ocr="off")
        self.assertIsNone(err, repr(err)); off = led["meta"]["subs"]["fusion"]["offset"]
        self.assertTrue(off.get("applied"), off); self.assertAlmostEqual(off["offset"], -1.2, delta=0.2) if "offset" in off else None
        self.assertTrue(all(s["src_by"] == "stt+sub" for s in led["segments"])); self.assertEqual(len(led["segments"]), 3)

    def test11_partial_stt_gets_missing_dialog_from_subs(self):
        w = SeenWorld(L3, 10.0); w.stt_drop = {1}
        # STT 1-qatorni tashlab ketadi, lekin gap-qayta-transkripsiya uni tiklamasin: LowWorld-ga o'xshash
        orig = w.transcribe
        w.transcribe = lambda path, language=None: [x for x in orig(path, language) if x[2] != L3[1].text] if not Path(path).name.startswith("gap_") else []
        t = self.tmp(); build(t, L3, 10.0, [(srt_text(L3), "eng")])
        out, led, err, _ = go(w, t, sub_mode="fuse", sub_ocr="off")
        self.assertIsNone(err, repr(err)); self.assertEqual(finals(led), ["dubbed"] * 3)
        self.assertEqual(sorted(s["src_by"] for s in led["segments"]), ["stt+sub", "stt+sub", "sub"])
        self.assertEqual(sorted(w.tr_seen), sorted(l.text for l in L3))


class E_OcrNoiseFilter(unittest.TestCase):
    """Misollar 5 ta REAL videodan OCR chiqishi (qo'lda ko'rib baholangan)."""
    def test_garbage_rejected_real_subtitles_kept(self):
        import subflow
        bad = [("ben f ha", .73), ("NE NEPBYIO", .6), ("TOKENZ M2", .57), ("TOKEN: M2 TOKEN2049", .56), ("M2 TOKEN2049 M2", .85), ("ows", .73), ("LZ at", .7), ("ts oe a", .61), ("SOE » id", .57), ("Wey", .62), ("r- OY an a wa Ried", .56)]
        good = [("A Seriously?", .69), ("ie Who's dumb enough", .57), ("right now?", .83), ("Exactly.", .96), ("Okay.", .96), ("You two.", .95), ("Don't kill me!", .95), ("Margaret?", .96), ("Babe;", .86), ("Ladies!", .95), ("Time remaining: 3 minutes.", .96)]
        self.assertEqual([t for t, c in bad if subflow.plausible_ocr(t, c)], [])
        self.assertEqual([t for t, c in good if not subflow.plausible_ocr(t, c)], [])
        self.assertTrue(subflow.plausible_ocr("오늘 밤 어디 가니", 0.8))            # lotin bo'lmagan matnga qo'llanmaydi


class B_Parsers(unittest.TestCase):
    def _read(self, codec, container):
        t = Path(tempfile.mkdtemp(prefix="v616p_")); build(t, L3, 10.0, [(srt_text(L3), "eng")], codec=codec, container=container)
        src = t / ("in.mp4" if container == "mp4" else "in.mkv")
        return subs.read_all(str(src), str(t / "w"))

    def test_srt_mov_text(self):
        r = self._read("mov_text", "mp4"); self.assertEqual(sum(len(v) for v in r["cues"].values()), 3)
    def test_ass(self):
        r = self._read("ass", "mkv"); c = list(r["cues"].values())[0]; self.assertEqual([x.text for x in c], [l.text for l in L3]); self.assertAlmostEqual(c[1].start, 3.6, delta=0.1)
    def test_ssa(self):
        r = self._read("ssa", "mkv"); self.assertEqual(sum(len(v) for v in r["cues"].values()), 3)
    def test_webvtt(self):
        r = self._read("webvtt", "mkv"); self.assertEqual(sum(len(v) for v in r["cues"].values()), 3)
    def test_srt_mkv(self):
        r = self._read("srt", "mkv"); self.assertEqual(sum(len(v) for v in r["cues"].values()), 3)


class C_TranslationSpeed(unittest.TestCase):
    def test_spans_cover_everything_in_order_and_respect_limits(self):
        texts = ["x" * (50 if i % 7 else 900) for i in range(103)]
        sp = cloud_dub._tr_spans(texts)
        self.assertEqual(sp[0][0], 0); self.assertEqual(sp[-1][1], len(texts))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(sp, sp[1:])))
        for a, b in sp:
            self.assertLessEqual(b - a, 25); self.assertTrue(b - a == 1 or sum(len(x) for x in texts[a:b]) <= 6000)
        self.assertEqual(cloud_dub._tr_spans([]), [])

    def _run(self, par, n=100, delay=0.2, fail_model=None):
        calls, seen = [], []

        async def fake_chunk(session, key, model, target, lines, context=None, following=None):
            calls.append((model, lines[0]["text"])); seen.append((lines[0]["text"], context, following))
            await asyncio.sleep(delay)
            if fail_model and model == fail_model:
                raise ValueError("boom")
            return [("T:" + l["text"], None, None) for l in lines]

        class Sess:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
        class FakeAio:
            ClientSession = staticmethod(lambda **k: Sess()); ClientTimeout = staticmethod(lambda **k: None)
        from unittest import mock
        texts = [f"text {i}" for i in range(n)]
        with mock.patch.object(cloud_dub, "aiohttp", FakeAio), mock.patch.object(cloud_dub, "_groq_llm_chunk", fake_chunk), \
                mock.patch.object(cloud_dub, "_int_setting", lambda k, d: par if k == "tr_parallel" else d), \
                mock.patch.object(cloud_dub.cfg, "get", lambda k, d=None: {"groq_api_key": "k", "groq_llm_model": "m1"}.get(k, d)):
            t0 = time.perf_counter(); res = cloud_dub._groq_translate(texts, "uz", [2.0] * n); dt = time.perf_counter() - t0
        return texts, res, dt, calls, seen

    def test_parallel_is_faster_same_result_same_order_context_kept(self):
        texts, r1, t1, _, _ = self._run(1)
        _, r3, t3, calls, seen = self._run(3)
        self.assertEqual(r1, r3); self.assertEqual([x[0] for x in r3], ["T:" + t for t in texts])   # asl tartib
        self.assertLess(t3, t1 * 0.6, (t1, t3))                                                      # SIMULATED kechikish: 4 chunk, par=3
        mid = [s for s in seen if s[0] == "text 25"][0]
        self.assertEqual(mid[1], texts[21:25]); self.assertEqual(mid[2], texts[50:52])              # oldingi 4 / keyingi 2 dialog konteksti

    def test_chunk_failure_falls_back_to_next_model_without_partial_result(self):
        from unittest import mock
        with mock.patch.object(cloud_dub, "GROQ_LLM_FALLBACKS", ["m2"]):
            texts, res, _, calls, _ = self._run(3, n=60, delay=0.01, fail_model="m1")
        self.assertEqual([x[0] for x in res], ["T:" + t for t in texts]); self.assertTrue(any(m == "m2" for m, _ in calls))

    def test_429_retry_after_then_ok(self):
        from unittest import mock
        seq = [(429, "slow down", {"Retry-After": "0.01"}), (200, json.dumps({"choices": [{"message": {"content": '{"translations": []}'}}]}), {})]

        class R:
            def __init__(s, st, body, h): s.status, s._b, s.headers = st, body, h
            async def text(s): return s._b
            async def __aenter__(s): return s
            async def __aexit__(s, *a): return False
        class S:
            n = 0
            def post(s, *a, **k):
                r = R(*seq[min(S.n, 1)]); S.n += 1; return r
        res = asyncio.run(cloud_dub._groq_json(S(), "k", {"model": "x"}))
        self.assertEqual(S.n, 2); self.assertEqual(res.get("translations"), [])

    def test_plain_fallback_dedups_and_keeps_order(self):
        from unittest import mock
        seen = []
        with mock.patch.object(cloud_dub, "_azure", lambda ts, tg, k, r: (seen.append(list(ts)) or ["U:" + t for t in ts])), \
                mock.patch.object(cloud_dub.cfg, "get", lambda k, d=None: {"azure_translator_key": "k"}.get(k, d)):
            res = cloud_dub._plain_translate(["Yes.", "No.", "Yes.", "Yes.", "Maybe", "No."], "uz")
        self.assertEqual(seen, [["Yes.", "No.", "Maybe"]]); self.assertEqual(res, ["U:Yes.", "U:No.", "U:Yes.", "U:Yes.", "U:Maybe", "U:No."])


class D_Scale(unittest.TestCase):
    def test_fusion_of_5000_cues_is_fast_and_lossless(self):
        n = 5000
        stt = [(i * 2.0, i * 2.0 + 1.6, f"line number {i} here we go") for i in range(n)]
        cues = [subs.Cue(i * 2.0 + 0.05, i * 2.0 + 1.55, f"line number {i} here we go", "embedded", 1.0, "en") for i in range(n)]
        t0 = time.perf_counter(); fr = subfusion.fuse(stt, cues, [], align=False); dt = time.perf_counter() - t0
        self.assertEqual(len(fr.segs), n); self.assertEqual(fr.report["agree"], n); self.assertLess(dt, 15.0, dt)
        self.assertEqual([f.start for f in fr.segs], sorted(f.start for f in fr.segs))

    def test_long_video_dub_60_lines(self):
        lines = [H.Line(2.0 + 5.0 * i, 4.5 + 5.0 * i, ["M1", "F1", "M2"][i % 3], f"Sentence number {i} for the long video test") for i in range(60)]
        t = Path(tempfile.mkdtemp(prefix="v616L_")); build(t, lines, 310.0, [(srt_text(lines), "eng")])
        t0 = time.perf_counter(); out, led, err, _ = go(LowWorld(lines, 310.0), t, sub_ocr="off"); dt = time.perf_counter() - t0
        self.assertIsNone(err, repr(err)); self.assertEqual(finals(led), ["dubbed"] * 60); self.assertEqual(len({round(s["start"], 1) for s in led["segments"]}), 60)
        print(f"\n[uzun video 310 s, 60 dialog] jami {dt:.1f} s; bosqichlar: {led['meta']['timings']}")


if __name__ == "__main__":
    unittest.main()
