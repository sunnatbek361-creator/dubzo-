"""v6.17 — KRITIK: (1) asl video dublyaj sifatida yuborilmasin, (2) vaqt kodi / A-V sinxron.
SINTETIK (real video/API EMAS): haqiqiy cloud_dub.dub / mux + haqiqiy ffmpeg/ffprobe; STT/tarjima/TTS soxta.
Telegramga yuboriladigan fayl: main.py aynan `finalcheck.gate_for_send` dan o'tkazadi — har testda shu darvoza tekshiriladi (`deliverable`)."""
import hashlib, os, shutil, subprocess, sys, tempfile, unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.dubharness import *  # noqa: E402,F401,F403
from tests import dubharness as H  # noqa: E402
from tests import synclab as S  # noqa: E402
import cloud_dub, finalcheck, qc, webvideo  # noqa: E402


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def deliverable(tmp):
    """main.py dagi yuborish darvozasi: (holat, sabab, outcome). holat 'done'/'partial' bo'lsagina fayl yuboriladi."""
    return finalcheck.gate_for_send(str(tmp / "in.mp4"), str(tmp / "out.mp4"), str(tmp / "w"))


def never_original(tc, tmp):
    """Yuboriladigan fayl hech qachon asl video bo'lmasligi kerak (agar mavjud bo'lsa)."""
    out, src = tmp / "out.mp4", tmp / "in.mp4"
    state, why, _ = deliverable(tmp)
    if state != "failed":
        tc.assertTrue(out.exists())
        tc.assertNotEqual(sha(out), sha(src), "asl video yuboriladigan fayl bo'lib qoldi")


class R1_Happy(unittest.TestCase):
    def test_translation_success_two_chars(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assertIsNone(err, repr(err))
        state, why, oc = deliverable(tmp)
        self.assertEqual(state, "done", why)
        self.assertEqual(oc["dubbed"], oc["dialogs"])
        never_original(self, tmp)
        fc = led["meta"]["final_check"]
        self.assertTrue(fc["ok"], fc)
        self.assertLessEqual(fc["metrics"]["av_end_diff"], 0.10)
        self.assertLessEqual(fc["metrics"]["video_dur_diff"], 0.10)
        self.assertLessEqual(fc["metrics"]["audio_vs_src_video_diff"], 0.10)
        self.assertLess(fc["metrics"]["orig_vs_out_corr_median"], finalcheck.SAME_AUDIO_RHO)

    def test_multi_segment_multi_character_all_dubbed(self):
        lines, total = H.scenario_lines("five")
        out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assertIsNone(err, repr(err))
        state, why, oc = deliverable(tmp)
        self.assertEqual(state, "done", why)
        self.assertEqual((oc["dialogs"], oc["dubbed"]), (10, 10))
        per = {}
        for s in led["segments"]:
            if s["kind"] == "dialog":
                per.setdefault(H.base(s["speaker"]), []).append(s["final"])
        self.assertEqual(len(per), 5, per)
        self.assertTrue(all(f == "dubbed" for v in per.values() for f in v), per)
        never_original(self, tmp)


class R2_Failures(unittest.TestCase):
    def assert_blocked(self, tmp, err, why_part=""):
        self.assertIsNotNone(err)
        state, why, oc = deliverable(tmp)
        self.assertEqual(state, "failed", (state, why))                 # Telegramga HECH NARSA yuborilmaydi
        if why_part:
            self.assertIn(why_part, str(err) + why)

    def test_stt_fails(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total, stt_fail_first=99), settings={"sub_mode": "off"})
        self.assert_blocked(tmp, err)
        self.assertFalse((tmp / "out.mp4").exists())

    def test_tts_fails_all_strict(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total, tts_fail={"M1", "F1"}, edge_ok=False))
        self.assert_blocked(tmp, err)
        self.assertEqual(type(err).__name__, "QualityFailure")
        self.assertFalse((tmp / "out.mp4").exists(), "TTS muvaffaqiyatsiz bo'lsa video yig'ilmasligi kerak")

    def test_tts_fails_all_even_in_warn_mode_is_failed_not_partial(self):
        """warn rejimida ham birorta dialog dublyaj qilinmagan bo'lsa — FAILED (aks holda chiqish asl video bilan deyarli bir xil)."""
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total, tts_fail={"M1", "F1"}, edge_ok=False), settings={"qa_gate": "warn"})
        self.assert_blocked(tmp, err)
        self.assertEqual(type(err).__name__, "QualityFailure")
        self.assertIn("birorta dialog dublyaj qilinmadi", str(err))

    def test_tts_fails_one_character_warn_mode_is_partial_not_done(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total, tts_fail={"F1"}, edge_ok=False), settings={"qa_gate": "warn"})
        self.assertIsNone(err, repr(err))
        state, why, oc = deliverable(tmp)
        self.assertEqual(state, "partial", (state, why))
        self.assertEqual((oc["dialogs"], oc["dubbed"], oc["undubbed"]), (6, 3, 3))
        never_original(self, tmp)

    def test_tts_fails_one_character_strict_is_failed(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = H.run_dub(H.World(lines, total, tts_fail={"F1"}, edge_ok=False))
        self.assert_blocked(tmp, err)

    def test_mux_raises(self):
        lines, total = H.scenario_lines("two")
        with mock.patch.object(cloud_dub, "mux", side_effect=RuntimeError("ffmpeg mux xato")):
            out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_blocked(tmp, err, "mux")
        self.assertFalse((tmp / "out.mp4").exists())

    def test_final_output_missing(self):
        lines, total = H.scenario_lines("two")
        with mock.patch.object(cloud_dub, "mux", lambda *a, **k: None):      # mux "muvaffaqiyatli" qaytdi, lekin fayl yozilmadi
            out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_blocked(tmp, err, "mavjud emas")
        self.assertEqual(type(err).__name__, "QualityFailure")

    def test_original_video_fallback_identical_copy(self):
        """Eng xavfli xato: mux asl videoni out sifatida qoldiradi (nusxa). Yuborilmasligi shart."""
        lines, total = H.scenario_lines("two")
        with mock.patch.object(cloud_dub, "mux", lambda video, track, out_path, *a, **k: shutil.copyfile(video, out_path)):
            out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_blocked(tmp, err, "aynan o'zi")
        self.assertEqual(type(err).__name__, "QualityFailure")

    def test_original_video_fallback_remuxed_same_audio(self):
        """Asl audio qayta o'ralgan (bayt-bayt boshqa, lekin audio o'sha): dublyaj oynalaridagi korrelyatsiya bilan ushlanadi."""
        lines, total = H.scenario_lines("two")

        def fake(video, track, out_path, *a, **k):
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", video, "-c:v", "copy", "-c:a", "aac", "-b:a", "96k", out_path], check=True)
        with mock.patch.object(cloud_dub, "mux", fake):
            out, led, err, tmp = H.run_dub(H.World(lines, total))
        self.assert_blocked(tmp, err)
        self.assertEqual(type(err).__name__, "QualityFailure")
        self.assertIn("asl audio bilan", str(err))

    def test_output_path_equals_source_is_refused(self):
        lines, total = H.scenario_lines("two")
        tmp = Path(tempfile.mkdtemp())
        src = tmp / "in.mp4"
        H.make_video(str(src), lines, total)
        r = finalcheck.validate(str(src), str(src))
        self.assertFalse(r.ok)
        self.assertIn("yo'li", r.text())


class R3_GateForSend(unittest.TestCase):
    def setUp(self):
        lines, total = H.scenario_lines("two")
        self.out, self.led, self.err, self.tmp = H.run_dub(H.World(lines, total))
        self.assertIsNone(self.err, repr(self.err))
        self.wd = self.tmp / "w"

    def test_ok(self):
        self.assertEqual(deliverable(self.tmp)[0], "done")

    def test_file_changed_after_outcome(self):
        with open(self.tmp / "out.mp4", "ab") as f:
            f.write(b"x")
        self.assertEqual(deliverable(self.tmp)[0], "failed")

    def test_path_mismatch(self):
        other = self.tmp / "other.mp4"
        shutil.copyfile(self.tmp / "out.mp4", other)
        st, why, _ = finalcheck.gate_for_send(str(self.tmp / "in.mp4"), str(other), str(self.wd))
        self.assertEqual(st, "failed")
        self.assertIn("mos emas", why)

    def test_replaced_by_original_after_outcome(self):
        shutil.copyfile(self.tmp / "in.mp4", self.tmp / "out.mp4")
        self.assertEqual(deliverable(self.tmp)[0], "failed")

    def test_no_outcome(self):
        (self.wd / finalcheck.OUTCOME_FILE).unlink()
        st, why, _ = deliverable(self.tmp)
        self.assertEqual(st, "failed")
        self.assertIn("outcome", why)

    def test_outcome_failed_status(self):
        finalcheck.write_outcome(self.wd, "failed", str(self.tmp / "out.mp4"), None, ["sabab"])
        self.assertEqual(deliverable(self.tmp)[0], "failed")


class R4_Timeline(unittest.TestCase):
    """Klik testi: chiqishdagi dublyaj va asl audio hodisasi video chaqnashiga nisbatan <= 0.05 s (aniqlash aniqligi ~0.01 s). SINTETIK."""
    TOL = 0.05

    def check(self, **kw):
        r = S.run_case(**kw)
        self.assertLessEqual(abs(r["sync_dub"]), self.TOL, (kw, r["sync_dub"]))
        if r["sync_orig"] is not None:
            self.assertLessEqual(abs(r["sync_orig"]), self.TOL, (kw, r["sync_orig"]))
        v = finalcheck.stream_info(r["out"])
        self.assertLessEqual(abs(v["a"]["end"] - v["v"]["end"]), 0.10, kw)
        self.assertLessEqual(abs(v["v"]["dur"] - finalcheck.stream_info(r["src"])["v"]["dur"]), 0.10, kw)
        return r

    def test_zero_offsets(self):
        self.check(v_start=0.0, a_start=0.0, mode="only")

    def test_v_start_422_ms_bg_the_v616_bug(self):
        """v6.16: bg rejimida v_start=0.422 s bo'lsa dublyaj/asl audio -0.417 s siljirdi (itsoffset filtr grafida yo'qolardi)."""
        self.check(v_start=0.422, a_start=0.0, mode="bg")

    def test_a_start_422_ms_bg_orig_audio_misaligned_in_v616(self):
        self.check(v_start=0.0, a_start=0.422, mode="bg")

    def test_phone_like_offsets_bg(self):
        self.check(v_start=0.114, a_start=0.092, mode="bg")
        self.check(v_start=0.161, a_start=0.0, mode="bg")

    def test_phone_like_offsets_only(self):
        self.check(v_start=0.114, a_start=0.092, mode="only")

    def test_fps_variants(self):
        for fps in (15, 24, 25, 30, 60):
            self.check(v_start=0.1, a_start=0.0, fps=fps, mode="bg")

    def test_vfr_video(self):
        self.check(v_start=0.1, a_start=0.05, fps=24, vfr=True, mode="bg")

    def test_track_shorter_than_video(self):
        r = self.check(v_start=0.1, a_start=0.0, mode="bg", track_delta=-3.0)

    def test_track_longer_than_video(self):
        self.check(v_start=0.1, a_start=0.0, mode="only", track_delta=+5.0)

    def test_audio_longer_than_video_source(self):
        """Asl audio videodan uzun (yoki qisqa): chiqish = video davomiyligi; video kesilmaydi, audio cho'zilmaydi."""
        tmp = Path(tempfile.mkdtemp())
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=black:s=160x120:r=25:d=6", "-f", "lavfi", "-i", "sine=f=300:d=9",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(tmp / "s.mp4")], check=True)
        m = cloud_dub.probe_media(str(tmp / "s.mp4"))
        H.mixer.write_wav(tmp / "d.wav", np.zeros(16000 * 7, dtype=np.float32), 16000)
        for mode in ("only", "bg"):
            cloud_dub.mux(str(tmp / "s.mp4"), str(tmp / "d.wav"), str(tmp / f"o_{mode}.mp4"), mode, wd=tmp, total_s=m["dur"])
            i = finalcheck.stream_info(str(tmp / f"o_{mode}.mp4"))
            self.assertAlmostEqual(i["v"]["dur"], 6.0, delta=0.1)
            self.assertAlmostEqual(i["a"]["dur"], 6.0, delta=0.1)
            self.assertLessEqual(abs(i["a"]["end"] - i["v"]["end"]), 0.10)

    def test_silent_source_video_no_audio_stream(self):
        tmp = Path(tempfile.mkdtemp())
        S.make_video(str(tmp / "s.mp4"), 6.0, 0.0, 0.0, 25, False, 3.0, 3.0, with_audio=False)
        m = cloud_dub.probe_media(str(tmp / "s.mp4"))
        self.assertFalse(m["has_a"])
        H.mixer.write_wav(tmp / "d.wav", np.zeros(16000 * 7, dtype=np.float32), 16000)
        cloud_dub.mux(str(tmp / "s.mp4"), str(tmp / "d.wav"), str(tmp / "o.mp4"), "bg", wd=tmp, total_s=m["dur"])
        i = finalcheck.stream_info(str(tmp / "o.mp4"))
        self.assertIsNotNone(i["a"])
        self.assertLessEqual(abs(i["a"]["end"] - i["v"]["end"]), 0.10)


class R5_WebvideoSyncfixKeepsVideo(unittest.TestCase):
    def test_syncfix_does_not_truncate_video_when_audio_is_shorter(self):
        """Eski syncfix `-shortest` bilan videoni audio uzunligigacha kesardi."""
        tmp = Path(tempfile.mkdtemp())
        out = str(tmp / "short_audio.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=6", "-f", "lavfi",
                        "-i", "sine=frequency=300:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out], check=True)
        self.assertTrue(webvideo.sync_problems(webvideo.diagnose(out)))
        r = webvideo.ensure_web_ready(out)
        self.assertEqual(r["action"], "syncfix")
        d = webvideo.diagnose(out)
        self.assertAlmostEqual(d["v_dur"], 6.0, delta=0.15, msg="video kesilgan")


class R6_VerifyStrict(unittest.TestCase):
    def test_verify_output_default_tolerance_is_010(self):
        import inspect
        self.assertEqual(inspect.signature(H.mixer.verify_output).parameters["sync_tol"].default, 0.10)

    def test_av_end_diff_over_010_is_a_qa_error(self):
        tmp = Path(tempfile.mkdtemp())
        out = str(tmp / "bad.mp4")
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=25:duration=6", "-f", "lavfi",
                        "-i", "sine=frequency=300:duration=6.5", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", out], check=True)
        v = H.mixer.verify_output(out, [])
        self.assertFalse(v["ok"])
        self.assertGreater(v["av_diff"], 0.10)
        r = finalcheck.validate(None, out)
        self.assertFalse(r.ok)
        self.assertIn("A/V tugash farqi", r.text())


if __name__ == "__main__":
    unittest.main()
