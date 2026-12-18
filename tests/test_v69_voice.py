"""v6.9 voicecls (MALE/FEMALE/UNCERTAIN), diarize (klasterlash), activespeaker (faol gapiruvchi). Kiruvchi qiymatlar QO'LDA berilgan
sintetik belgilar — mantiq tekshiruvi; haqiqiy kino aniqligi o'lchanmagan."""
import os, sys, unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("BOT_TOKEN", "1:x")
import activespeaker as A  # noqa: E402
import diarize as D  # noqa: E402
import voicecls as V  # noqa: E402

DF_M, DF_F, DF_C = 500.0, 580.0, 700.0       # voice_gender: MALE_DF=530, FEMALE_DF=555, CHILD_DF=650


class VoiceClsTests(unittest.TestCase):
    def c(self, f0, df=None, n=3, sec=2.0, **kw):
        return V.classify([f0] * n, [df] * n if df else None, [sec] * n, **kw)

    def test_clear_male_and_female_need_timbre_agreement(self):
        m, f = self.c(110, DF_M), self.c(215, DF_F)
        self.assertEqual((m.label, f.label), (V.MALE, V.FEMALE))
        self.assertEqual(m.basis, "f0+timbre")
        self.assertGreater(m.confidence, 0.6)

    def test_pitch_alone_is_not_enough_by_default(self):
        v = self.c(110)
        self.assertEqual(v.label, V.UNCERTAIN)
        self.assertIn("no_timbre_f0_not_enough", v.reasons)

    def test_f0_only_is_capped_and_marked(self):
        v = self.c(110, allow_f0_only=True)
        self.assertEqual((v.label, v.basis), (V.MALE, "f0_only"))
        self.assertLessEqual(v.confidence, 0.6)

    def test_child_by_timbre_or_very_high_f0_is_uncertain(self):
        self.assertEqual(self.c(300, DF_C).label, V.UNCERTAIN)
        self.assertEqual(self.c(300, DF_F).label, V.UNCERTAIN)
        v = self.c(230, DF_C)
        self.assertEqual(v.label, V.UNCERTAIN)
        self.assertIn("timbre_child", v.reasons)

    def test_ambiguous_f0_zone_needs_timbre(self):
        self.assertEqual(self.c(168).label, V.UNCERTAIN)          # F0 kuchsiz moyil (ayol tomon), tembr yo'q
        self.assertEqual(self.c(168, DF_F).label, V.FEMALE)       # tembr F0 yo'nalishiga mos
        self.assertEqual(self.c(168, DF_M).label, V.UNCERTAIN)    # tembr yolg'iz qaror chiqarmaydi
        self.assertEqual(self.c(158, DF_M).label, V.MALE)
        self.assertLessEqual(self.c(168, DF_F).confidence, 0.5)

    def test_conflict_is_uncertain_unless_f0_decisive(self):
        v = self.c(145, DF_F)                         # F0 erkakka moyil, lekin aniq emas, tembr ayol
        self.assertEqual(v.label, V.UNCERTAIN)
        self.assertIn("f0_timbre_conflict", v.reasons)
        d = self.c(105, DF_F)                          # F0 juda aniq: yorliq qoladi, ishonch past
        self.assertEqual(d.label, V.MALE)
        self.assertLessEqual(d.confidence, 0.35)

    def test_low_evidence(self):
        self.assertEqual(V.classify([120], [DF_M], [0.5]).label, V.UNCERTAIN)
        self.assertEqual(V.classify([None, None], None, [2, 2]).label, V.UNCERTAIN)
        self.assertEqual(V.classify([], None, []).label, V.UNCERTAIN)

    def test_unstable_prosody_lowers_confidence(self):
        steady = V.classify([110, 111, 109, 110], [DF_M] * 4, [2] * 4)
        wild = V.classify([80, 160, 90, 150, 110], [DF_M] * 5, [2] * 5)
        self.assertEqual(wild.label, V.MALE)
        self.assertLess(wild.confidence, steady.confidence)

    def test_classify_hints_adapter(self):
        hints = [("male", 112.0, True, 900.0), ("male", 118.0, True, 900.0), ("male", None, False, 10.0)]
        v = V.classify_hints(hints, [DF_M, DF_M, None], [2.0, 2.0, 1.0])
        self.assertEqual(v.label, V.MALE)


class DiarizeTests(unittest.TestCase):
    def test_same_f0_and_df_merge(self):
        r = D.cluster([D.Seg(120, 2, 500), D.Seg(122, 2, 505), D.Seg(119, 2, 498)])
        self.assertEqual(r["labels"], [0, 0, 0])

    def test_f0_alone_never_merges(self):
        r = D.cluster([D.Seg(120, 2), D.Seg(120, 2)])
        self.assertEqual(r["labels"], [0, 1])

    def test_formant_veto_splits_same_pitch_speakers(self):
        r = D.cluster([D.Seg(120, 2, 480), D.Seg(121, 2, 560)])
        self.assertEqual(r["n"], 2)

    def test_far_f0_splits(self):
        self.assertEqual(D.cluster([D.Seg(110, 2, 500), D.Seg(200, 2, 500)])["n"], 2)

    def test_weak_segment_uncertain_and_not_absorbed(self):
        r = D.cluster([D.Seg(120, 2, 500), D.Seg(None, 2, 500), D.Seg(120, 0.3, 500)])
        self.assertEqual(r["labels"], [0, D.UNCERTAIN, D.UNCERTAIN])
        self.assertEqual(r["n"], 1)

    def test_ambiguous_between_two_clusters_is_uncertain(self):
        segs = [D.Seg(100, 2, 480), D.Seg(100 * 2 ** (2.4 / 12), 2, 510),      # 2 xil klaster (F0 2.4 yarim ton farq; formant farq veto emas)
                D.Seg(100 * 2 ** (1.2 / 12), 2, 495)]                           # ikkisiga ham teng yaqin
        r = D.cluster(segs)
        self.assertEqual(r["n"], 2)
        self.assertEqual(r["labels"][2], D.UNCERTAIN)

    def test_score_metrics(self):
        s = D.score([1, 1, 2, 2], [0, 0, 0, D.UNCERTAIN])
        self.assertEqual(s["mixed_clusters"], 1)
        self.assertEqual(s["coverage"], 0.75)


def _track(fid, mouth, vis=None, fps=10.0):
    return A.FaceTrack(fid, fps, mouth, vis if vis is not None else [True] * len(mouth))


class ActiveSpeakerTests(unittest.TestCase):
    seg = A.Seg(2.0, 4.0, "S1")

    def mouth(self, active, n=100):
        return [0.9 if active and 20 <= i < 40 else 0.05 for i in range(n)]

    def test_single_face_with_matching_lips(self):
        d = A.decide(self.seg, [_track("f1", self.mouth(True))])
        self.assertEqual((d.kind, d.face_id), (A.ON_SCREEN, "f1"))

    def test_visible_face_without_lip_activity_is_not_speaker(self):
        d = A.decide(self.seg, [_track("f1", self.mouth(False))])
        self.assertEqual(d.kind, A.UNCERTAIN)

    def test_no_lip_backend_means_uncertain_not_guess(self):
        d = A.decide(self.seg, [_track("f1", [None] * 100)])
        self.assertEqual((d.kind, d.reasons), (A.UNCERTAIN, ["no_lip_signal"]))

    def test_two_faces_picks_the_moving_one(self):
        d = A.decide(self.seg, [_track("f1", self.mouth(False)), _track("f2", self.mouth(True))])
        self.assertEqual(d.face_id, "f2")

    def test_two_faces_similar_activity_uncertain(self):
        d = A.decide(self.seg, [_track("f1", self.mouth(True)), _track("f2", self.mouth(True))])
        self.assertEqual(d.kind, A.UNCERTAIN)

    def test_off_screen_and_narration(self):
        off = A.decide(self.seg, [_track("f1", self.mouth(True), [False] * 100)])
        self.assertEqual(off.kind, A.OFF_SCREEN)
        self.assertEqual(A.decide(A.Seg(2, 4, "N", narration=True), [_track("f1", self.mouth(True))]).kind, A.NARRATION)
        self.assertEqual(A.decide(self.seg, []).kind, A.OFF_SCREEN)

    def test_av_offset_estimation_and_correction(self):
        env = [1.0 if 20 <= i < 40 else 0.0 for i in range(100)]
        mouth = [0.9 if 23 <= i < 43 else 0.05 for i in range(100)]            # og'iz audiodan 0.3 s KEYIN (fps=10)
        off, corr = A.estimate_av_offset(env, mouth, 10.0)
        self.assertAlmostEqual(off, 0.3, places=1)
        self.assertGreater(corr, 0.9)
        # tuzatilmasa lift kichikroq; tuzatilsa ON_SCREEN
        d = A.decide(self.seg, [_track("f1", mouth)], av_offset=off)
        self.assertEqual(d.kind, A.ON_SCREEN)

    def test_link_speakers_needs_consistent_votes(self):
        segs = [A.Seg(i, i + 1, "S1") for i in range(4)] + [A.Seg(10, 11, "S2")]
        decs = [A.Decision(A.ON_SCREEN, "f1")] * 4 + [A.Decision(A.ON_SCREEN, "f2")]
        m = A.link_speakers(segs, decs)
        self.assertEqual(m["S1"], "f1")
        self.assertEqual(m["S2"], A.UNCERTAIN)                                   # 1 ta ovoz — yetarli emas


if __name__ == "__main__":
    unittest.main()
