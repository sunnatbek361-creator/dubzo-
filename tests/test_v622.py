"""v6.22 — GENDER IZOLYATSIYASI va ASL OVOZNI ALMASHTIRISH (haqiqiy audio o'lchovi).
HALOL belgilash:
  * Gender/ovoz tayinlash testlari: haqiqiy TTSManager.plan/adminreview/dubflow + SOXTA provayderlar (real API EMAS).
  * Audio testlari: ASL audio = (a) SINTETIK sahna (glottal+formant 'nutq' + musiqa) yoki (b) foydalanuvchining HAQIQIY videosi (fayl bo'lmasa SKIP);
    DUBLYAJ = SINTETIK 'ovoz' (haqiqiy TTS EMAS); oynalar = energiya VAD (haqiqiy STT EMAS). O'lchov (ffmpeg miks + AAC + finalcheck.leak_report) esa HAQIQIY.
  * Aniqlik chegarasi (kalibrlangan): -14 dB va undan baland asl nutq qoldig'i ANIQLANADI; -20 dB dan past qoldiq o'lchov shovqinidan ajralmaydi."""
import os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
from tests import stubs  # noqa: E402
stubs.install()
import numpy as np  # noqa: E402
import db  # noqa: E402
import adminreview, dubflow, finalcheck, gendercls, mixer, voiceassign  # noqa: E402
import cloud_dub as cd  # noqa: E402
from tests import leakkit  # noqa: E402
from tests.helpers import FakeProvider  # noqa: E402
from tests.test_manager import mk  # noqa: E402
from tts.models import SpeakerInfo, VoiceRef  # noqa: E402
from tts.voices import Binding, MemoryBindings  # noqa: E402

REAL_VIDEO = os.environ.get("DUBZO_REAL_VIDEO", "/mnt/user-data/uploads/a7e466a7-VID_20261230_095557_585.mp4")
SR = 16000


def prov(nm=2):
    return FakeProvider("edge", voices=[VoiceRef("edge", f"v_{g}{i}", g) for g in ("male", "female", "neutral") for i in range(1, nm + 1)])


def info(verdict, secs=10, admin=False):
    reasons = ("admin_confirmed", "mode:admin") if admin else ()
    return SpeakerInfo(verdict if verdict in ("male", "female") else "neutral", 0.9, secs, verdict=verdict, reasons=reasons)


def plan(m, scope, spk):
    return m.plan(scope, spk, "uz", {k: 100 for k in spk})


# ===================================================================== 1. GENDER IZOLYATSIYASI
class GenderIsolation(unittest.TestCase):
    def test_male_and_female_are_separate_characters_with_separate_voices(self):
        spk = {"M_M1": info("male", 30), "F_F1": info("female", 20)}
        p = plan(mk([prov()]), "avatar:v1", spk)
        self.assertEqual(p["M_M1"][0].gender, "male")
        self.assertEqual(p["F_F1"][0].gender, "female")
        self.assertNotEqual(p["M_M1"][0].voice_id, p["F_F1"][0].voice_id)

    def test_multiple_male_female_never_cross_gender_and_never_one_voice_for_all(self):
        spk = {"M_M1": info("male", 50), "F_F1": info("female", 45), "M_M2": info("male", 40), "F_F2": info("female", 30), "M_M3": info("male", 20)}
        p = plan(mk([prov(2)]), "avatar:v2", spk)
        for sp, ref in ((k, v[0]) for k, v in p.items()):
            self.assertEqual(ref.gender, spk[sp].verdict, sp)
        self.assertGreater(len({v[0].voice_id for v in p.values()}), 2, "bitta ovoz hammaga biriktirilmagan")
        rep = voiceassign.run("v2", spk, {k: v[0] for k, v in p.items()})
        self.assertTrue(rep["ok"], rep["errors"])
        self.assertEqual(rep["characters"], 5)
        self.assertEqual(len({r["character_id"] for r in rep["records"].values()}), 5)
        # 3 erkak, 2 ta erkak ovoz: bir xil jinsli ovoz ulashiladi — faqat OGOHLANTIRISH
        self.assertTrue(any("bitta ovozni ulashgan" in w for w in rep["warnings"]))

    def test_admin_gender_overrides_confirmed_auto_binding(self):
        b = MemoryBindings(); b.set(Binding("avatar:v3", "M_M1", "edge:v_male1", "male", 0.9, "auto_verified"))
        spk = {"M_M1": info("female", 30, admin=True)}                 # admin: bu personaj AYOL
        p = plan(mk([prov()], bindings=b), "avatar:v3", spk)
        self.assertEqual(p["M_M1"][0].gender, "female")
        self.assertEqual(b.get("avatar:v3", "M_M1").source, "admin")
        self.assertEqual(b.get("avatar:v3", "M_M1").gender, "female")

    def test_without_admin_confirmed_binding_still_kept(self):       # v6.11 xatti-harakati buzilmadi
        b = MemoryBindings(); b.set(Binding("avatar:v3", "c1", "edge:v_male1", "male", 0.9, "auto_verified"))
        self.assertEqual(plan(mk([prov()], bindings=b), "avatar:v3", {"c1": info("female")})["c1"][0].ref, "edge:v_male1")

    def test_admin_gender_of_one_speaker_does_not_touch_other_speakers(self):
        spk = {"M_M1": info("female", 30, admin=True), "F_F1": info("female", 20), "M_M2": info("uncertain", 10)}
        p = plan(mk([prov()]), "avatar:v4", spk)
        self.assertEqual(p["M_M1"][0].gender, "female")                # admin qarori faqat M_M1 ga
        self.assertEqual(p["F_F1"][0].gender, "female")
        self.assertEqual(p["M_M2"][0].gender, "neutral")               # UNCERTAIN personaj hech kimning jinsini 'olmaydi'

    def test_bindings_do_not_leak_between_videos(self):
        import tts_bridge
        store = {}
        tts_bridge.db.get_setting = lambda k: store.get(k)
        s1, s2 = tts_bridge.voice_bind_scope("", "vidA"), tts_bridge.voice_bind_scope("", "vidB")
        self.assertNotEqual(s1, s2)
        self.assertEqual(tts_bridge.voice_bind_scope("", ""), "", "video_id yo'q -> bog'lama saqlanmaydi")
        b = MemoryBindings()
        m = mk([prov()], bindings=b)
        plan(m, s1, {"M_M1": info("male", 30)})                         # A videoda M_M1 = erkak ovoz tasdiqlanadi
        self.assertIsNotNone(b.get(s1, "M_M1"))
        self.assertIsNone(b.get(s2, "M_M1"), "B video bog'lamasi bo'sh")
        pB = plan(m, s2, {"M_M1": info("female", 30)})                  # B videoda xuddi shu yorliq AYOL
        self.assertEqual(pB["M_M1"][0].gender, "female")
        self.assertEqual(b.get(s1, "M_M1").gender, "male", "A video bog'lamasi o'zgarmadi")

    def test_admin_decision_db_is_per_video_and_per_speaker(self):
        adminreview._init()
        db._x("DELETE FROM admin_decisions", (), "rowcount"); db._x("DELETE FROM admin_reviews", (), "rowcount")
        smp = [{"idx": 0, "start": 0.0, "end": 1.0, "path": ""}]
        r = adminreview.request_review("gender", "", "vidX", 0, "M_M1", smp, segment_id=0)
        adminreview.decide(r, "female", 5)
        spk_of = lambda i: "M_M1"                                       # noqa: E731
        d = adminreview.gender_for_video("vidX", "M_M1", seg_speaker_of=spk_of)
        self.assertEqual(d["gender"], "female")
        self.assertIsNone(adminreview.gender_for_video("vidX", "F_F1", seg_speaker_of=spk_of), "boshqa personajga o'tmaydi")
        self.assertIsNone(adminreview.gender_for_video("vidY", "M_M1", seg_speaker_of=spk_of), "boshqa videoga o'tmaydi")
        v = {"M_M1": gendercls.Verdict(label="male", confidence=0.9, calibrated=False, mode="auto", reasons=[]),
             "F_F1": gendercls.Verdict(label="female", confidence=0.9, calibrated=False, mode="auto", reasons=[])}
        v, applied = dubflow.apply_video_gender_decisions("vidX", ["M_M1", "F_F1"], v, None) if False else dubflow.apply_video_gender_decisions("vidX", ["M_M1"], {"M_M1": v["M_M1"]}, None)
        self.assertEqual(v["M_M1"].label, "female")
        self.assertEqual(v["M_M1"].mode, "admin")
        self.assertEqual(list(applied), ["M_M1"])


class AssignmentValidation(unittest.TestCase):
    def _rec(self, spk, voices):
        return voiceassign.build_records("vid", spk, {k: VoiceRef("edge", v, g) for k, (v, g) in voices.items()})

    def test_opposite_gender_voice_is_error(self):
        rep = voiceassign.validate(self._rec({"M_M1": info("male")}, {"M_M1": ("vf", "female")}))
        self.assertFalse(rep["ok"]); self.assertIn("jins male", rep["errors"][0])

    def test_admin_violation_flagged(self):
        rep = voiceassign.validate(self._rec({"A": info("female", admin=True)}, {"A": ("vm", "male")}))
        self.assertFalse(rep["ok"]); self.assertIn("ADMIN", rep["errors"][0])

    def test_cross_gender_shared_voice_and_one_voice_for_all(self):
        spk = {"M_M1": info("male"), "F_F1": info("female")}
        rep = voiceassign.validate(self._rec(spk, {"M_M1": ("v1", "neutral"), "F_F1": ("v1", "neutral")}))
        self.assertFalse(rep["ok"])
        self.assertTrue(any("turli jinsli" in e for e in rep["errors"]))
        self.assertTrue(any("BITTA ovoz" in e for e in rep["errors"]))

    def test_ok_case_and_file_has_no_secrets(self):
        spk = {"M_M1": info("male"), "F_F1": info("female")}
        with tempfile.TemporaryDirectory() as td:
            rep = voiceassign.run("vid", spk, {"M_M1": VoiceRef("edge", "vm", "male"), "F_F1": VoiceRef("edge", "vf", "female")}, wd=td)
            self.assertTrue(rep["ok"])
            txt = open(os.path.join(td, "voice_assignment.json")).read()
            r = rep["records"]["vid:M_M1"]
            for k in ("character_id", "gender", "dub_voice_id", "tts_config", "provider"):
                self.assertIn(k, r)
            self.assertNotIn("key", txt.lower().replace("character_key", ""))

    def test_missing_voice_is_warning(self):
        rep = voiceassign.run("vid", {"U1": info("uncertain")}, {})
        self.assertTrue(rep["ok"])


class BridgeIntegration(unittest.TestCase):
    """HAQIQIY tts_bridge.synthesize + TTSManager (provayderlar SOXTA): personaj/jins/ovoz yozuvlari va validatsiya."""

    def setUp(self):
        import tts, tts_bridge
        from tests.helpers import FakeTransport
        from tests.test_manager import Env
        from tts.manager import TTSManager
        os.environ["TTS_ENGINE"] = "manager"
        tts.reset_manager()
        self.tb = tts_bridge
        tts._manager = TTSManager([FakeProvider("gapi", voices=[VoiceRef("gapi", "zebo", "female"), VoiceRef("gapi", "doston", "male")])], Env(env={"TTS_ENGINE": "manager"}),
                                  FakeTransport(lambda *a: None))
        self.tts = tts

    def tearDown(self):
        os.environ.pop("TTS_ENGINE", None)
        self.tts.reset_manager()

    def _go(self, verdicts, video_id="vidB", admin_applied=None):
        texts = ["Salom dunyo", "Yaxshimisiz", "Men ketdim"]
        spk = ["M_M1", "F_F1", "M_M1"]
        hints = [("male", 110.0, True, 0.1), ("female", 210.0, True, 0.1), ("male", 110.0, True, 0.1)]
        td = tempfile.mkdtemp()
        paths = self.tb.synthesize(texts, ["male", "female", "male"], spk, {"M_M1": 110.0, "F_F1": 210.0}, hints, [1.5, 1.5, 1.5], "uz", Path(td), "",
                                   verdicts=verdicts, admin_applied=admin_applied, video_id=video_id)
        return paths, td

    def _v(self, m, f, mode="test"):
        return {"M_M1": gendercls.Verdict(label=m, confidence=0.9, calibrated=False, mode=mode if m else "test", reasons=[]),
                "F_F1": gendercls.Verdict(label=f, confidence=0.9, calibrated=False, mode="test", reasons=[])}

    def test_records_validation_and_file(self):
        paths, td = self._go(self._v("male", "female"))
        a = paths.assignment
        self.assertTrue(a["ok"], a["errors"])
        r = a["records"]
        self.assertEqual(r["vidB:M_M1"]["voice_gender"], "male"); self.assertEqual(r["vidB:F_F1"]["voice_gender"], "female")
        self.assertEqual((r["vidB:M_M1"]["dub_voice_id"], r["vidB:F_F1"]["dub_voice_id"]), ("doston", "zebo"))
        self.assertTrue(os.path.exists(os.path.join(td, "voice_assignment.json")))

    def test_admin_verdict_wins_and_only_for_its_speaker(self):
        v = self._v("female", "female", mode="admin")                    # admin M_M1 ni AYOL deb belgiladi
        paths, td = self._go(v, admin_applied={"M_M1": {"gender": "female", "id": 1}})
        r = paths.assignment["records"]
        self.assertEqual(r["vidB:M_M1"]["voice_gender"], "female"); self.assertEqual(r["vidB:M_M1"]["gender_source"], "admin")
        self.assertEqual(r["vidB:F_F1"]["gender_source"], "auto")
        self.assertTrue(paths.assignment["ok"])
        self.assertTrue(any("bitta ovozni ulashgan" in w for w in paths.assignment["warnings"]), "ikkala ayol bitta ayol ovozini ulashadi (puldagi yagona) — ogohlantirish")

    def test_other_video_not_affected_by_previous_admin_decision(self):
        self._go(self._v("female", "female", mode="admin"), video_id="vidA", admin_applied={"M_M1": {"gender": "female", "id": 1}})
        paths, _ = self._go(self._v("male", "female"), video_id="vidB")
        self.assertEqual(paths.assignment["records"]["vidB:M_M1"]["voice_gender"], "male")


# ===================================================================== 2. ASL OVOZ — o'lchov asboblari
def _bed(total, wins, music=True, seed=1):
    """Sintetik ASL sahna: har oynada nutq (erkak/ayol navbat bilan) + doimiy musiqa."""
    n = int(total * SR)
    x = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / SR
    if music:
        for f in (196.0, 247.0, 330.0, 1250.0):
            x += (0.012 * np.sin(2 * np.pi * f * t)).astype(np.float32)
        x += (0.004 * np.random.default_rng(seed).standard_normal(n)).astype(np.float32)
    for i, (a, b) in enumerate(wins):
        v = leakkit.synth_voice(b - a, ("male", "female")[i % 2], -18.0, seed=seed + i)
        x[int(a * SR): int(a * SR) + len(v)] += v
    return x


def _video(path, x, total):
    wav = str(path) + ".wav"
    mixer.write_wav(wav, x, SR, channels=2)          # stereo (haqiqiy videolar kabi; mono->stereo -3 dB artefaktini oldini oladi)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", f"color=c=black:s=64x64:r=10:d={total}", "-i", wav, "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "96k", "-shortest", str(path)], check=True)
    return str(path)


def _dub_track(wd, wins, total, genders=None):
    items = []
    for i, (a, b) in enumerate(wins):
        g = (genders or ("male", "female"))[i % 2]
        clip = Path(wd) / f"d{i}.wav"
        mixer.write_wav(clip, leakkit.synth_voice(max(b - a, 0.5) * 0.9, g, -20.0, seed=100 + i, sr=cd.SR), cd.SR)
        items.append({"idx": i, "start": a, "path": str(clip), "speaker": f"{g[0].upper()}_{g[0].upper()}{i % 2 + 1}"})
    out = str(Path(wd) / "dub.wav")
    mixer.build_track_v2(items, total, out, cd.SR)
    return out


def _mix(video, track, stt_wins, total, wd, **over):
    """cloud_dub.mux (haqiqiy ffmpeg) -> final mp4. over: cfg qiymatlari (speech_gate_hi_db, speech_gate_refine ...)."""
    media = cd.probe_media(video)
    out = str(Path(wd) / "out.mp4")
    old = cd.cfg.get
    cd.cfg.get = lambda k, d=None: over.get(k, old(k, d))
    try:
        Path(wd, "w").mkdir(exist_ok=True)
        cd.mux(video, track, out, "bg", orig_audio=media["has_a"], v_start=media["v_start"], a_start=media["a_start"], has_stereo_side=media["channels"] >= 2,
               wd=Path(wd, "w"), gate_windows=stt_wins if over.get("speech_gate", "1") != "0" else [], total_s=total)
    finally:
        cd.cfg.get = old
    return out


class LeakMetric(unittest.TestCase):
    """O'lchov asbobining O'ZI tekshiriladi (null va musbat nazorat) — 'original_tilda_qolgan=0' faqat shu asbob bilan ishonchli."""

    @classmethod
    def setUpClass(cls):
        cls.total = 14.0
        cls.wins = [(1.0, 3.5), (5.0, 7.0), (9.0, 12.5)]
        cls.x = _bed(cls.total, cls.wins)
        n = len(cls.x)
        d = np.zeros(n, dtype=np.float32)
        for i, (a, b) in enumerate(cls.wins):
            v = leakkit.synth_voice((b - a) * 0.95, ("female", "male")[i % 2], -20.0, seed=50 + i)
            d[int(a * SR): int(a * SR) + len(v)] += v
        cls.dub = d

    def test_null_control_no_original_is_pass(self):
        lr = finalcheck.leak_report(self.x, self.dub, self.wins, [], -18.0)
        self.assertEqual(lr["original_tilda_qolgan"], 0)
        self.assertIn(lr["status"], ("PASS",))

    def test_positive_controls_detected(self):
        for g in (-9, -12):
            lr = finalcheck.leak_report(self.x, self.dub + self.x * 10 ** (g / 20), self.wins, [], -18.0)
            self.assertEqual(lr["status"], "FAIL", g)
            self.assertEqual(lr["original_tilda_qolgan"], len(self.wins), g)
            self.assertGreaterEqual(len(lr["leaky_spans"]), len(self.wins), "qolgan bo'laklar qayta miks uchun qaytariladi")

    def test_original_only_output_fails_and_deep_gate_passes(self):
        self.assertEqual(finalcheck.leak_report(self.x, self.x.copy(), self.wins, [], -18.0)["status"], "FAIL")
        self.assertEqual(finalcheck.leak_report(self.x, self.dub + 0.03 * self.x, self.wins, [], -18.0)["status"], "PASS")

    def test_silent_original_is_not_measurable_not_pass(self):
        z = np.zeros_like(self.x)
        lr = finalcheck.leak_report(z, self.dub, self.wins, [], -18.0)
        self.assertEqual(lr["status"], "NOT_MEASURABLE")

    def test_no_audio_source_is_not_measurable_not_crash(self):
        for src in (np.zeros(0, dtype=np.float32), np.zeros(100, dtype=np.float32)):
            lr = finalcheck.leak_report(src, self.dub, self.wins, [], -18.0)
            self.assertEqual(lr["status"], "NOT_MEASURABLE")

    def test_keep_spans_excluded_from_tail(self):
        y = self.dub + self.x                                   # asl hamma joyda qolgan
        lr = finalcheck.leak_report(self.x, y, [(1.0, 3.5)], [(3.6, 4.9)], -18.0)
        self.assertEqual(lr["tail_leaky"], 0, "dublyajsiz (ataylab asl ovozli) dialog dumi hisobga olinmaydi")

    def test_dialogue_integrity(self):
        import dialogue
        led = dialogue.Ledger([(0.0, 2.0, "Hello there my friend how are you"), (0.2, 2.1, "Hello there my friend how are you"), (5.0, 6.0, "Another sentence entirely different")])
        for s in led.segs:
            s.tr_status = s.tts_status = "ok"
        di = finalcheck.dialogue_integrity(led, placed_idx={0, 2})
        self.assertEqual(di["lost"], [1])
        self.assertEqual(di["duplicates"], [(0, 1)])
        self.assertEqual(finalcheck.dialogue_integrity(led, placed_idx={0, 1, 2})["lost"], [])


class MixerSuppression(unittest.TestCase):
    """2-bo'lim: asl nutqni bostirish (sintetik asl sahna + HAQIQIY ffmpeg miks)."""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp(prefix="t622_")
        cls.total = 16.0
        cls.wins = [(1.5, 4.0), (6.0, 8.5), (11.0, 14.0)]               # dialoglar orasida pauza (musiqa-faqat joylar)
        cls.x = _bed(cls.total, cls.wins)
        cls.video = _video(Path(cls.td) / "src.mp4", cls.x, cls.total)
        cls.x16 = mixer.decode_mono(cls.video, SR)
        cls.stt = leakkit.truncate(cls.wins, 0.30, 0.45)             # STT chegarasi so'z boshi/oxirini kesgan

    def _stem(self, name, **kw):
        wd = Path(self.td) / name; wd.mkdir(exist_ok=True)
        g = mixer.make_gated_bg(self.video, self.stt, str(wd / "g.wav"), wd, self.total, **kw)
        self.assertTrue(g)
        return mixer.decode_mono(g, SR)

    def test_refine_windows_extend_truncated_edges_and_stay_inside_neighbors(self):
        ws = mixer.merge_windows(self.stt, self.total)
        rw = mixer.refine_windows(self.x16, ws, self.total)
        for (a, b), (a2, b2) in zip(ws, rw):
            self.assertLessEqual(a2, a + 1e-6); self.assertGreaterEqual(b2, b - 1e-6)
        self.assertTrue(any(b2 - b > 0.15 for (a, b), (a2, b2) in zip(ws, rw)), "so'z dumi qamrab olinadi")
        for (a2, b2), (a3, b3) in zip(rw, rw[1:]):
            self.assertLess(b2, a3, "oynalar bir-biriga o'tmaydi")
        self.assertLessEqual(rw[0][0], ws[0][0]); self.assertGreaterEqual(rw[-1][1], ws[-1][1])

    def test_refine_does_not_extend_into_music_only_gap(self):
        a_wide = mixer.refine_windows(self.x16, [(1.5, 4.0)], self.total)[0]
        self.assertLess(a_wide[1] - 4.0, 0.9)                           # musiqa-faqat pauzaga cheksiz cho'zilmaydi

    def test_v622_beats_v621_on_truncated_edges(self):
        old = self._stem("old", hi_db=-9.0, refine=False)           # v6.21 xatti-harakati
        new = self._stem("new")
        edges = []
        for a, b in self.wins:
            edges += [(a, a + 0.35), (b - 0.6, b - 0.1)]
        def lk(y):
            return float(np.mean([finalcheck.window_leak(self.x16, y, p, q)["db"] for p, q in edges]))
        self.assertLess(lk(new), lk(old) - 8.0, f"yangi {lk(new):.1f} dB, eski {lk(old):.1f} dB")

    def test_high_band_is_gated_deeper(self):
        for name, hi in (("hi_old", -9.0), ("hi_new", -18.0)):
            y = self._stem(name, hi_db=hi, refine=False)
            seg = (self.wins[0][0] + 0.8, self.wins[0][1] - 0.8)
            a = mixer.band_rms_db(self.x16, *seg, SR, 4200, 7900); b = mixer.band_rms_db(y, *seg, SR, 4200, 7900)
            setattr(self, name, a - b)
        self.assertGreater(self.hi_new, self.hi_old + 6.0)

    def test_music_outside_windows_preserved_with_pauses(self):
        y = self._stem("mus")
        for a, b in ((0.1, 1.0), (4.9, 5.5), (9.4, 10.2), (14.9, 15.8)):           # dialoglar orasidagi pauzalar
            d = abs(mixer.band_rms_db(self.x16, a, b, SR, 150, 3800) - mixer.band_rms_db(y, a, b, SR, 150, 3800))
            self.assertLess(d, 1.5, f"{a}-{b} musiqa o'zgarmadi")

    def test_wideband_fallback_when_acrossover_missing(self):
        calls = []
        def runner(cmd):
            calls.append(cmd)
            if "acrossover" in " ".join(cmd):
                raise RuntimeError("no acrossover")
            return subprocess.run(cmd, check=True, capture_output=True, timeout=300)
        wd = Path(self.td) / "fb"; wd.mkdir(exist_ok=True)
        g = mixer.make_gated_bg(self.video, self.stt, str(wd / "g.wav"), wd, self.total, runner=runner)
        self.assertTrue(g and Path(g).stat().st_size > 1000)
        self.assertTrue(any("acrossover" in " ".join(c) for c in calls) and len(calls) >= 3)
        y = mixer.decode_mono(g, SR)
        a, b = self.wins[1]
        self.assertLess(finalcheck.window_leak(self.x16, y, a + 0.3, b - 0.3)["db"], -22.0)

    def test_separation_capability_reported(self):
        cap = mixer.separation_capability()
        self.assertIn(cap["method"], ("stem", "gate")); self.assertIn("demucs", cap)


# ===================================================================== 3. SSENARIYLAR (5 ta so'ralgan holat)
class Scenarios(unittest.TestCase):
    def _run(self, wins, total, genders=None, seed=3, **over):
        td = tempfile.mkdtemp(prefix="s622_")
        x = _bed(total, wins, seed=seed)
        video = _video(Path(td) / "src.mp4", x, total)
        x16 = mixer.decode_mono(video, SR)
        track = _dub_track(td, wins, total, genders)
        stt = leakkit.truncate(wins, 0.12, 0.2)
        out = _mix(video, track, stt, total, td, **over)
        y = finalcheck._mono16k(out)
        return x16, y, out, video, td

    def _assert_clean(self, wins, x16, y, out, video, label):
        lr = finalcheck.leak_report(x16, y, wins, [], -18.0)
        self.assertEqual(lr["original_tilda_qolgan"], 0, f"{label}: {lr['worst'][:2]}")
        self.assertEqual(lr["status"], "PASS", label)
        fv = finalcheck.validate(video, out, windows=wins, summary=None, mode="bg")
        self.assertTrue(fv.ok, fv.text())
        for a, b in wins:                                              # dublyaj har oynada eshitiladi (bo'sh oyna yo'q)
            self.assertGreater(mixer.band_rms_db(y, a, b), -50.0)
        return lr

    def test_1_male_and_female_video(self):
        wins = [(1.0, 3.5), (4.5, 7.0), (8.0, 10.5), (11.5, 14.0)]
        x16, y, out, video, _ = self._run(wins, 16.0)
        self._assert_clean(wins, x16, y, out, video, "erkak+ayol")

    def test_2_several_male_female_video(self):
        wins = [(0.8 + 2.4 * i, 2.8 + 2.4 * i) for i in range(7)]
        x16, y, out, video, _ = self._run(wins, 19.0, genders=("male", "female"))
        lr = self._assert_clean(wins, x16, y, out, video, "ko'p personaj")
        self.assertGreaterEqual(lr["measured"], 7)

    def test_4_original_and_dub_mixing_ungated_fails_gated_passes(self):
        """Asl inglizcha + o'zbekcha dublyaj aralashib ketadigan holat: darvozasiz miks FAIL (aniqlanadi), darvozali miks PASS."""
        wins = [(1.0, 3.5), (5.0, 7.5)]
        x16, y, out, video, td = self._run(wins, 10.0)
        self._assert_clean(wins, x16, y, out, video, "darvozali")
        track16 = mixer.decode_mono(str(Path(td) / "dub.wav"), SR)
        bad = x16 * 0.5                                                   # asl nutq -6 dB da qoldirilgan (darvoza YO'Q)
        m = min(len(bad), len(track16)); bad[:m] += track16[:m]
        lr = finalcheck.leak_report(x16, bad, wins, [], -18.0)
        self.assertEqual(lr["status"], "FAIL"); self.assertEqual(lr["original_tilda_qolgan"], len(wins))

    def test_5_pauses_between_dialogues_music_kept_english_not_back_after_tts(self):
        wins = [(1.0, 2.6), (6.5, 8.0), (13.0, 15.0)]                  # katta pauzalar
        x16, y, out, video, td = self._run(wins, 18.0)
        self._assert_clean(wins, x16, y, out, video, "pauzalar")
        for a, b in ((3.2, 6.0), (8.8, 12.5), (15.8, 17.5)):
            d = abs(mixer.band_rms_db(x16, a, b, SR, 150, 3800) - mixer.band_rms_db(y, a, b, SR, 150, 3800))
            self.assertLess(d, 2.5, "pauzada fon musiqa saqlangan (bg_level*1.4 = -1.5 dB ichida)")
        # TTS klipi (0.9*oyna) tugagach asl inglizcha nutq dumi qayta eshitilmasin: faqat NUTQ-faqat etalon (musiqasiz) bilan o'lchanadi
        sp = _bed(18.0, wins, music=False, seed=3)
        sp16 = mixer.decode_mono(_video(Path(td) / "sp.mp4", sp, 18.0), SR)
        tail = [finalcheck.window_leak(sp16, y, b - 0.45, b)["db"] for a, b in wins]
        head = [finalcheck.window_leak(sp16, y, a, a + 0.3)["db"] for a, b in wins]
        self.assertTrue(all(t < -14.0 for t in tail + head), (tail, head))

    def test_voice_report_and_integrity_make_final_check_soft_fail(self):
        wins = [(1.0, 3.5), (5.0, 7.5)]
        x16, y, out, video, td = self._run(wins, 10.0)
        fv = finalcheck.validate(video, out, windows=wins, summary=None, mode="bg", voice_report={"ok": False, "errors": ["M_M1: jins male, lekin ovoz female"], "warnings": []})
        self.assertTrue(any("ovoz tayinlash" in s for s in fv.soft))
        self.assertTrue(fv.ok)


# ===================================================================== 4. FOYDALANUVCHINING HAQIQIY VIDEOSI
@unittest.skipUnless(os.path.exists(REAL_VIDEO), "haqiqiy video (foydalanuvchi yuklagan) yo'q — SKIP")
class RealVideo(unittest.TestCase):
    """ASL audio HAQIQIY (foydalanuvchi videosi); dublyaj SINTETIK; oynalar energiya VAD (STT EMAS)."""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.mkdtemp(prefix="r622_")
        cls.x = mixer.decode_mono(REAL_VIDEO, SR)
        cls.wins = leakkit.energy_windows(cls.x)
        cls.total = len(cls.x) / SR
        cls.stt = leakkit.truncate(cls.wins, 0.15, 0.25)

    def test_windows_found(self):
        self.assertGreaterEqual(len(self.wins), 3)

    def test_gate_depth_and_edges_on_real_audio(self):
        res = {}
        for name, kw in (("v621", dict(hi_db=-9.0, refine=False)), ("v622", {})):
            wd = Path(self.td) / name; wd.mkdir()
            g = mixer.make_gated_bg(REAL_VIDEO, self.stt, str(wd / "g.wav"), wd, self.total, **kw)
            y = mixer.decode_mono(g, SR)
            core = [finalcheck.window_leak(self.x, y, a + 0.5, b - 0.8)["db"] for a, b in self.wins if b - a > 2.0]
            edge = [finalcheck.window_leak(self.x, y, a, a + 0.25)["db"] for a, b in self.wins] + [finalcheck.window_leak(self.x, y, b - 0.4, b)["db"] for a, b in self.wins]
            res[name] = (float(np.mean(core)), float(np.mean(edge)))
        self.assertLess(res["v622"][0], -25.0, "oyna o'zagi -25 dB dan past")
        self.assertLess(res["v622"][1], res["v621"][1] - 8.0, f"chetlar: {res}")

    def test_final_mix_real_audio_no_original_left(self):
        track = _dub_track(self.td, self.wins, self.total)
        out = _mix(REAL_VIDEO, track, self.stt, self.total, self.td)
        y = finalcheck._mono16k(out)
        lr = finalcheck.leak_report(self.x, y, self.wins, [], -18.0)
        self.assertEqual(lr["original_tilda_qolgan"], 0, lr["worst"][:3])
        self.assertIn(lr["status"], ("PASS",))
        fv = finalcheck.validate(REAL_VIDEO, out, windows=self.wins, summary=None, mode="bg")
        self.assertTrue(fv.ok, fv.text())
        self.assertLess(fv.metrics["av_end_diff"], 0.1); self.assertLess(fv.metrics["video_dur_diff"], 0.1)


class Settings(unittest.TestCase):
    def test_new_settings(self):
        import config
        self.assertTrue(config.VERSION >= "6.22")
        for k in ("speech_gate_hi_db", "speech_gate_refine", "orig_leak_max_db"):
            self.assertIn(k, config.DEFAULTS); self.assertIn(k, config.EDITABLE)
        with self.assertRaises(ValueError):
            config.clean_setting("speech_gate_hi_db", "5")
        self.assertEqual(config.clean_setting("orig_leak_max_db", "-20"), "-20")


if __name__ == "__main__":
    unittest.main()
