"""v6.13 — ADMIN INSON TEKSHIRUVI + chidamlilik. SINTETIK (real video/API EMAS): haqiqiy cloud_dub.dub + adminreview + SQLite, soxta STT/tarjima/TTS.
Telegram qatlami (adminreview_bot.py) aiogram o'rnatilmagan muhitda ISHGA TUSHIRILMAGAN — tugma mantiqi adminreview_ui orqali (aiogramsiz) sinaladi."""
import os, sys, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.dubharness import *  # noqa: E402,F401,F403
from tests import dubharness as H  # noqa: E402
import adminreview, adminreview_ui, qc  # noqa: E402

SCOPE = "series:613"


def _reset():
    adminreview._init()
    db._x("DELETE FROM admin_decisions", (), "rowcount")
    db._x("DELETE FROM admin_reviews", (), "rowcount")


class _Iso(unittest.TestCase):
    def setUp(self):
        _reset()


def run(w, **kw):
    kw.setdefault("voice_scope", SCOPE)
    return H.run_dub(w, **kw)


def fin(led, ch):
    return [s["final"] for s in led["segments"] if s["kind"] == "dialog" and H.base(s["speaker"]) == ch]


class A_UncertainGender(_Iso):
    def test_uncertain_waits_admin_others_not_blocked_and_no_guess(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, uncertain={"F1"})
        out, led, err, tmp = run(w, job_id=9001)
        self.assertIsInstance(err, adminreview.WaitingAdminReview)
        self.assertTrue(err.review_ids)
        self.assertEqual(set(fin(led, "M1")), {"dubbed"}, "boshqa spiker to'xtatilmadi va yo'qolmadi")
        self.assertEqual(set(fin(led, "F1")), {"waiting_admin"})
        self.assertFalse([sp for sp in w.tts_called_speakers if H.base(sp) == "F1"], "UNCERTAIN spiker admin tasdig'isiz TTS ga yuborilmaydi (erkak/ayol ovozi tanlanmaydi)")
        self.assertFalse(os.path.exists(out), "kutayotgan job COMPLETED/tayyor video bermaydi")
        self.assertIn("kutmoqda", led["qa"]["text"].lower())
        r = adminreview.get_review(err.review_ids[0])
        self.assertEqual((r["kind"], r["video_id"][:1], r["job_id"], r["project_id"]), ("gender", "v", 9001, SCOPE))
        self.assertTrue(r["samples"] and os.path.exists(r["samples"][0]["path"]), "audio parcha kesib olingan")

    def test_buttons_caption_and_flow(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = run(H.World(lines, total, uncertain={"F1"}), job_id=9002)
        rid = err.review_ids[0]
        spec = adminreview_ui.keyboard_spec(rid, "gender")
        labels = [t for row in spec for t, _ in row]
        self.assertEqual(labels, ["♂ Erkak", "♀ Ayol", "⚪ Aniqlanmadi", "🔁 Qayta tinglash", "⏭ Keyingi parcha"])
        cap = adminreview.caption(rid)
        for part in ("Video", "Epizod", "Spiker", "Segment", SCOPE):
            self.assertIn(part, cap)
        n = len(adminreview.get_review(rid)["samples"])
        if n > 1:
            a = adminreview.current_sample(rid)["idx"]
            b = adminreview.next_sample(rid)["idx"]
            self.assertNotEqual(a, b, "⏭ keyingi parcha")
        res = adminreview_ui.handle(f"ar:g:{rid}:female", 555)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["released_job"], 9002)

    def test_admin_decision_resumes_all_dubbed_and_is_stored(self):
        lines, total = H.scenario_lines("two")
        w = H.World(lines, total, uncertain={"F1"})
        out, led, err, tmp = run(w, job_id=9003)
        rid = err.review_ids[0]
        r = adminreview.get_review(rid)
        res = adminreview.decide(rid, "female", 4242, voice_id="uz-UZ-MadinaNeural")
        self.assertTrue(res["ok"] and res["released"])
        w2 = H.World(lines, total, uncertain={"F1"})
        out2, led2, err2, _ = run(w2, workdir=tmp, job_id=9003)
        self.assertIsNone(err2, repr(err2))
        self.assertTrue(led2["qa"]["ready"], led2["qa"]["text"])
        self.assertEqual(set(fin(led2, "F1")), {"dubbed"})
        self.assertEqual(set(fin(led2, "M1")), {"dubbed"})
        d = adminreview.history(video_id=r["video_id"])[0]
        for k in ("project_id", "video_id", "episode_id", "speaker_id", "segment_id", "gender", "admin_id", "decision_timestamp", "voice_id"):
            self.assertIn(k, d)
        self.assertEqual((d["gender"], d["admin_id"], d["voice_id"], d["project_id"]), ("female", 4242, "uz-UZ-MadinaNeural", SCOPE))
        self.assertGreater(d["decision_timestamp"], 0)
        self.assertGreaterEqual(d["segment_id"], 0)

    def test_unknown_choice_means_neutral_policy_not_asked_again(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = run(H.World(lines, total, uncertain={"F1"}), job_id=9004)
        adminreview.decide(err.review_ids[0], "unknown", 1)
        out2, led2, err2, _ = run(H.World(lines, total, uncertain={"F1"}), workdir=tmp, job_id=9004)
        self.assertNotIsInstance(err2, adminreview.WaitingAdminReview, "⚪ Aniqlanmadi — qayta so'ralmaydi, neytral ovoz siyosati")
        self.assertEqual(len(adminreview.pending(job_id=9004)), 0)


class B_ChangeRevoke(_Iso):
    def test_wrong_decision_can_be_changed_and_revoked_with_audit(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = run(H.World(lines, total, uncertain={"F1"}), job_id=9010)
        rid = err.review_ids[0]
        vid = adminreview.get_review(rid)["video_id"]
        d1 = adminreview.decide(rid, "male", 7)          # XATO qaror
        ch = adminreview.change(d1["decision_id"], "female", 8)
        self.assertTrue(ch["ok"])
        sp = adminreview.get_review(rid)["speaker_id"]
        self.assertEqual(adminreview.gender_for_video(vid, sp)["gender"], "female")
        hist = adminreview.history(video_id=vid)
        self.assertEqual(len(hist), 2, "eski qaror tarixda (audit) qoladi")
        self.assertEqual(sum(1 for h in hist if h["active"]), 1)
        self.assertTrue(adminreview.revoke(ch["decision_id"], 8))
        self.assertIsNone(adminreview.gender_for_video(vid, sp))
        self.assertFalse(adminreview.change(999999, "male", 1)["ok"])
        self.assertFalse(adminreview.decide(rid, "robot", 1)["ok"], "noto'g'ri qiymat rad etiladi")
        out2, led2, err2, _ = run(H.World(lines, total, uncertain={"F1"}), workdir=tmp, job_id=9010)
        self.assertIsInstance(err2, adminreview.WaitingAdminReview, "bekor qilingach spiker yana UNCERTAIN -> qayta so'raladi")

    def test_decision_not_applied_to_other_character_or_video(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = run(H.World(lines, total, uncertain={"F1"}), job_id=9011)
        rid = err.review_ids[0]
        r = adminreview.get_review(rid)
        adminreview.decide(rid, "male", 3)
        self.assertIsNone(adminreview.gender_for_video("v_boshqa_video", r["speaker_id"]), "boshqa videoga o'tmaydi")
        self.assertIsNone(adminreview.gender_for_video(r["video_id"], "F_F9"), "boshqa spiker yorlig'iga o'tmaydi")
        # qaror qilingan segment hozir BOSHQA spikerga tegishli bo'lsa (yorliqlar siljigan) — qo'llanmaydi
        self.assertIsNone(adminreview.gender_for_video(r["video_id"], r["speaker_id"], seg_speaker_of=lambda i: "BOSHQA"))
        self.assertIsNotNone(adminreview.gender_for_video(r["video_id"], r["speaker_id"], seg_speaker_of=lambda i: r["speaker_id"]))


class C_NoAnswer(_Iso):
    def test_timeout_gender_neutral_language_expired_job_not_completed(self):
        lines, total = H.scenario_lines("two")
        out, led, err, tmp = run(H.World(lines, total, uncertain={"F1"}), job_id=9020)
        rid = err.review_ids[0]
        self.assertEqual(adminreview.expire_due(timeout=3600), [], "vaqt hali o'tmadi — job kutadi")
        self.assertEqual(len(adminreview.pending(job_id=9020)), 1)
        res = adminreview.expire_due(now=int(time.time()) + 7200, timeout=3600)
        mine = [x for x in res if x["id"] == rid]
        self.assertEqual(mine[0]["action"], "neutral_policy")
        self.assertEqual(adminreview.get_review(rid)["status"], "decided")
        self.assertEqual(adminreview.history(video_id=adminreview.get_review(rid)["video_id"])[0]["gender"], "unknown", "erkak/ayol AVTOMATIK tanlanmaydi")
        db.set_setting("admin_review_timeout_h", "0")
        try:
            self.assertEqual(adminreview.expire_due(now=int(time.time()) + 10**7), [], "0 = cheksiz kutish")
        finally:
            db.set_setting("admin_review_timeout_h", "24")

    def test_uncertain_language_waits_then_skip_is_accounted_not_dubbed(self):
        L = H.Line
        lines = [L(2, 4.5, "M1", "Where are you going tonight, I don't know what you mean", "en"),
                 L(6, 8.5, "F1", "Xqzv blorp wuzzle gnarf zzkt", "xx"),
                 L(10, 12.5, "M1", "I will go there first and see what is happening here", "en")]
        out, led, err, tmp = run(H.World(lines, 16.0), job_id=9021)
        self.assertIsInstance(err, adminreview.WaitingAdminReview, repr(err))
        self.assertEqual(led["summary"]["uncertain_language"], 1)
        rid = [r for r in err.review_ids if adminreview.get_review(r)["kind"] == "language"][0]
        adminreview.decide(rid, "skip", 5)
        out2, led2, err2, _ = run(H.World(lines, 16.0), workdir=tmp, job_id=9021)
        self.assertIsNone(err2, repr(err2))
        self.assertEqual(led2["summary"]["unaccounted"], 0)
        self.assertEqual(led2["summary"]["tts_created_segments"], 2)
        self.assertEqual(led2["summary"].get("admin_skipped", 1), 1)


class D_Parallel(_Iso):
    def test_two_jobs_pending_independently_decision_releases_only_its_job(self):
        """Ikki video (ikki job) parallel kutmoqda: bir job qarori ikkinchisini bo'shatmaydi. (patch.object jarayon bo'yicha umumiy bo'lgani uchun
        dub() ning o'zi ikki oqimda yurgizilmaydi — bu shu qatlamning izolyatsiyasini tekshiradi; haqiqiy parallel ishlash NOT VERIFIED.)"""
        lines, total = H.scenario_lines("two")
        _, _, e1, _ = run(H.World(lines, total, uncertain={"F1"}), job_id=9031, voice_scope="series:pa")
        r1 = e1.review_ids[0]
        # ikkinchi job: boshqa video (boshqa kontent -> boshqa video_id)
        lines2 = [H.Line(l.start + 0.3, l.end + 0.3, l.char, l.text, l.lang) for l in lines]      # audio boshqacha -> video_id boshqa
        _, _, e2, _ = run(H.World(lines2, total, uncertain={"F1"}), job_id=9032, voice_scope="series:pb")
        r2 = e2.review_ids[0]
        self.assertNotEqual(adminreview.get_review(r1)["video_id"], adminreview.get_review(r2)["video_id"])
        self.assertEqual({x["id"] for x in adminreview.pending()}, {r1, r2})
        res = adminreview.decide(r1, "female", 1)
        self.assertTrue(res["released"])
        self.assertFalse(adminreview.job_ready(9032), "ikkinchi job hali kutmoqda")
        self.assertEqual({x["id"] for x in adminreview.pending()}, {r2})


if __name__ == "__main__":
    unittest.main()
