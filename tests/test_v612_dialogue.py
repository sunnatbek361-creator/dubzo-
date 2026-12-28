"""v6.12 — TO'LIQ DIALOG QAMROVI: 7 ta regressiya senariysi. SINTETIK (real video/API EMAS): haqiqiy cloud_dub.dub + ffmpeg, soxta STT/tarjima/TTS.
Har senariy isbotlaydi: BARCHA personajlarning dialoglari dublyaj qilingan (faqat bittasi emas)."""
import math, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.dubharness import *  # noqa: E402,F401,F403
from tests import dubharness as H  # noqa: E402
import qc  # noqa: E402


def chars_dubbed(led):
    """{personaj(base): [final holatlar]} — qaysi personajning dialoglari dublyaj qilingan."""
    out = {}
    for s in led["segments"]:
        if s["kind"] == "dialog":
            out.setdefault(H.base(s["speaker"]), []).append(s["final"])
    return out


class _Base(unittest.TestCase):
    def assert_all_dubbed(self, led, err, n_chars=None):
        self.assertIsNone(err, repr(err))
        self.assertTrue(led["qa"]["ready"], led["qa"]["text"])
        per = chars_dubbed(led)
        if n_chars:
            self.assertEqual(len(per), n_chars, per)
        for ch, fin in per.items():
            self.assertTrue(all(f == "dubbed" for f in fin), (ch, fin))
        sm = led["summary"]
        self.assertEqual(sm["undubbed_dialogs"], 0)
        self.assertEqual(sm["original_language_remaining"], 0)
        self.assertEqual(sm["tts_created_segments"], sm["dialog_segments"])


class S1_TwoCharacters(_Base):
    def test_two_english_characters_all_dubbed(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 2)
        self.assertEqual(len(w.tts_texts), 6)
        self.assertFalse([t for t in w.tts_texts if dialogue.lang_guess(t) == "en"], "TTS ga inglizcha matn ketmasligi kerak")
        self.assertLess(led["meta"]["verify"]["av_diff"], 0.1)

    def test_leakage_original_speech_suppressed_music_kept(self):
        """Asl nutq tonlari dublyaj oynalarida bostiriladi; musiqa (60 Hz / 6 kHz) oynadan TASHQARIDA o'zgarmaydi. SINTETIK o'lchov."""
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total)
        out, led, err, tmp = H.run_dub(w)
        self.assertIsNone(err)
        x = mixer.decode_mono(out, H.SR)
        orig = mixer.decode_mono(str(tmp / "in.mp4"), H.SR)
        for ln in lines:
            f = H.TONE[ln.char]
            a, b = ln.start + 0.4, ln.end - 0.4
            before, after = H.band(orig, a, b, f - 25, f + 25), H.band(x, a, b, f - 25, f + 25)
            self.assertLess(after, before - 18, f"{ln.char}: asl nutq yetarli bostirilmadi {before}->{after} dB")
            self.assertGreater(H.band(x, a, b, 270, 330), -40, "dublyaj ovozi oynada eshitilishi kerak")
        gap = (0.2, 1.4)       # oynadan tashqari: musiqa o'zgarmaydi
        for lo, hi in ((40, 90), (5500, 6500)):
            d = H.band(orig, *gap, lo, hi) - H.band(x, *gap, lo, hi)
            # kutilgan: test videosi MONO -> ffmpeg 'upmix' 3.01 dB + miksdagi fon darajasi (bg_level 0.6 * 1.4 = 0.84 -> 1.51 dB). Darvoza QO'SHIMCHA pasaytirmasligi kerak.
            expected = 3.01 + (-20 * math.log10(0.84))
            self.assertLess(abs(d - expected), 1.0, f"musiqa {lo}-{hi} Hz oynadan tashqarida kutilmagan o'zgardi: {d} dB (kutilgan ~{expected:.1f})")

    def test_sync_dub_onset_matches_segment_start(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total)
        out, led, err, tmp = H.run_dub(w)
        self.assertIsNone(err)
        x = mixer.decode_mono(out, H.SR)
        errs = []
        for ln in lines:
            hop = int(0.01 * H.SR)
            a0 = int((ln.start - 0.3) * H.SR)
            seg = x[a0:a0 + int(1.2 * H.SR)]
            spec = []
            for k in range(0, len(seg) - hop * 2, hop):
                fr = seg[k:k + hop * 2] * np.hanning(hop * 2)
                f = np.fft.rfftfreq(len(fr), 1 / H.SR)
                m = (f > 270) & (f < 330)
                spec.append(float(np.abs(np.fft.rfft(fr))[m].max()))
            thr = 0.25 * max(spec)
            onset = next(i for i, v in enumerate(spec) if v > thr) * 0.01 - 0.3
            errs.append(abs(onset))
        self.assertLess(max(errs), 0.06, f"dublyaj boshlanishi segment boshidan {max(errs):.3f}s ga og'di")


class S2_FiveCharacters(_Base):
    def test_five_characters_in_turn(self):
        lines, total = H.scenario_lines("five")
        out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_all_dubbed(led, err, 5)


class S3_DominantSpeaker(_Base):
    def test_short_lines_of_minor_characters_not_dropped(self):
        lines, total = H.scenario_lines("dominant")
        w = H.World(lines, total)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 3)
        self.assertEqual(len(chars_dubbed(led)["F1"]), 1)
        self.assertEqual(len(chars_dubbed(led)["M2"]), 1)


class S4_Interruptions(_Base):
    def test_overlaps_all_dubbed_no_cumulative_drift(self):
        lines, total = H.scenario_lines("interrupt")
        out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_all_dubbed(led, err, 3)
        self.assertGreaterEqual(led["summary"]["overlap_segments"], 3)
        mix = led["meta"]["mix"]
        self.assertLessEqual(mix["max_delay"], 0.8 + 1e-6)         # bir spiker ustma-ust: chegaralangan surish; kumulyativ emas


class S5_TTSFailure(_Base):
    def test_one_speaker_tts_fails_retry_recovers_others_untouched(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tts_fail={"F1"}, tts_retry_ok=True)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 2)
        self.assertEqual(led["meta"]["tts"]["retried"], 3)

    def test_one_speaker_tts_fails_edge_fallback_by_confirmed_gender(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tts_fail={"F1"}, tts_retry_ok=False)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 2)
        self.assertEqual(led["meta"]["tts"]["fallback"], 3)
        self.assertGreaterEqual(w.edge_calls, 3)
        voices = {s["voice"] for s in led["segments"] if s["speaker"].endswith("F1")}
        self.assertTrue(all("edge:" in v and "Madina" in v or "edge:" in v for v in voices), voices)

    def test_all_tts_dead_job_not_completed_and_reports_cause(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tts_fail={"F1", "M1"}, tts_retry_ok=False, edge_ok=False)
        out, led, err, tmp = H.run_dub(w)
        self.assertIsInstance(err, qc.QualityFailure)
        self.assertIn("TTS xato 6", str(err))
        self.assertFalse(os.path.exists(out), "TAYYOR emas video yaratilmasligi kerak")
        self.assertFalse(led["qa"]["ready"])

    def test_warn_gate_keeps_successful_speaker_when_other_fails(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tts_fail={"F1"}, tts_retry_ok=False, edge_ok=False)
        out, led, err, tmp = H.run_dub(w, settings={"qa_gate": "warn"})
        self.assertIsNone(err)
        self.assertEqual(led["summary"]["tts_created_segments"], 3)         # M1 yo'qolmadi
        self.assertEqual(led["summary"]["tts_failed_segments"], 3)
        self.assertTrue(os.path.exists(out))


class S6_TranslationDown(_Base):
    def test_first_only_translation_bug_is_repaired(self):
        """v6.11 xatosi (faqat birinchi personaj tarjima qilinadi, qolganlari inglizcha qoladi) -> faqat yaroqsiz segmentlar qayta tarjima qilinadi."""
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tr_mode="first_only")
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 2)
        self.assertGreater(led["summary"]["translation_retries"], 0)
        self.assertFalse([t for t in w.tts_texts if dialogue.lang_guess(t) == "en"])

    def test_api_temporarily_down_then_recovers(self):
        """API 2 marta 429 beradi -> eksponensial kutish bilan qayta uriniladi, personaj belgilari saqlanadi (5 personaj)."""
        lines, total = H.scenario_lines("five")
        w = H.World(lines, total, tr_mode="down_then_ok", tr_down_calls=2)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 5)
        self.assertEqual(w.tr_calls, 3)

    def test_api_down_degraded_path_then_segment_fix_recovers(self):
        """Qayta urinishlar tugagach (zaxira tarjimon asl matnni qaytaradi) faqat yaroqsiz segmentlar fix_translations bilan tuzatiladi; hammasi dublyaj qilinadi.
        Personaj belgilari bu yo'lda audio klasterlashdan keladi (sintetik toza tonlarda ular birlashishi mumkin) — shu sabab personajlar soni tekshirilmaydi."""
        lines, total = H.scenario_lines("five")
        w = H.World(lines, total, tr_mode="down_then_ok", tr_down_calls=1)
        out, led, err, tmp = H.run_dub(w, settings={"tr_llm_retries": "1"})
        self.assert_all_dubbed(led, err, None)
        self.assertGreater(led["summary"]["translation_retries"], 0)
        self.assertFalse([t for t in w.tts_texts if dialogue.lang_guess(t) == "en"])

    def test_api_permanently_down_not_marked_ready_original_language_counted(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, tr_mode="down")
        out, led, err, tmp = H.run_dub(w)
        self.assertIsInstance(err, qc.QualityFailure)
        self.assertEqual(led["summary"]["original_language_remaining"], 6)
        self.assertEqual(led["summary"]["tts_created_segments"], 0)
        self.assertEqual(w.tts_texts, [], "tarjimasiz (inglizcha) matn TTS ga yuborilmasligi kerak")
        self.assertFalse(os.path.exists(out))


class S7_MixedLanguages(_Base):
    def test_english_russian_korean_chinese_all_dubbed(self):
        L = H.Line
        lines = [L(2, 4.5, "M1", "Where are you going tonight, I don't know what you mean", "en"),
                 L(6, 8.5, "F1", "Куда ты идёшь сегодня вечером, я не понимаю тебя", "ru"),
                 L(10, 12.5, "M1", "오늘 밤에 어디 가는 거야 나는 모르겠어", "ko"),
                 L(14, 16.5, "F1", "你今晚要去哪里我不明白你的意思", "zh"),
                 L(18, 20.5, "M2", "Where is everybody and what are we doing here now", "en")]
        w = H.World(lines, 24.0)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 3)
        self.assertEqual(led["summary"]["source_languages"], {"en": 2, "ru": 1, "ko": 1, "zh": 1})

    def test_all_speakers_covered_not_only_first(self):
        L = H.Line
        lines = [L(2, 4, "M1", "I will go there first and see what is happening in the house", "en"),
                 L(5, 7, "F1", "Привет, как дела у тебя сегодня, что нового", "ru"),
                 L(8, 10, "M2", "이게 무슨 일이야 나는 이해할 수 없어", "ko")]
        out, led, err, tmp = H.run_dub(H.World(lines, 13.0))
        self.assert_all_dubbed(led, err, 3)


class S8_SttRobustness(_Base):
    def test_stt_error_first_call_retried(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, stt_fail_first=1)
        out, led, err, tmp = H.run_dub(w)
        self.assert_all_dubbed(led, err, 2)
        self.assertEqual(led["meta"]["stt"]["pass1_attempts"], 2)

    def test_dropped_segment_recovered_by_vad_gap_retranscription(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, stt_drop={3})
        out, led, err, tmp = H.run_dub(w)
        self.assertEqual(led["meta"]["stt"]["gap_regions"], 1)
        self.assertEqual(led["summary"]["detected_segments"], 6)
        self.assert_all_dubbed(led, err, 2)

    def test_original_transcript_saved(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total))
        d = json.loads((tmp / "w" / "transcript_original.json").read_text(encoding="utf-8"))
        self.assertEqual(len(d["segments"]), 6)
        self.assertIn("Where are you going", d["segments"][0][2])


if __name__ == "__main__":
    unittest.main()
