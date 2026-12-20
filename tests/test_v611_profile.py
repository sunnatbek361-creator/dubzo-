"""v6.11: video audio profili (kesh, parallel, resurs nazorati, sifat) — SINTETIK audio (synthvoice), HAQIQIY EMAS."""
import array, json, os, re, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"
os.environ.pop("SPEAKER_MODEL_DIR", None)
import numpy as np  # noqa: E402
import db  # noqa: E402
import characters as ch  # noqa: E402
import synthscenes as ss  # noqa: E402
import videoprofile as vpf  # noqa: E402
from voice_gender import analyze_speaker, formant_dispersion  # noqa: E402


def scene(seed=3, **kw):
    rng = np.random.default_rng(seed)
    cs = [ss.Char(i, rng, ss.Actor(k, rng)) for i, k in enumerate(["male", "female", "male"])]
    turns = [cs[i % 3] for i in range(9)]
    return cs, ss.scene(turns, rng, **kw)


def arr(sc):
    return array.array("h", sc["pcm"].tolist())


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); os.environ["STORAGE_DIR"] = self.td.name
        _, self.sc = scene(); self.pcm = arr(self.sc)

    def tearDown(self):
        self.td.cleanup(); os.environ.pop("STORAGE_DIR", None)

    def run_seg(self, workers=1, cache=True, sc=None, pcm=None):
        sc = sc or self.sc
        return vpf.analyze_segments(pcm or self.pcm, sc["segments"], analyze_speaker, formant_dispersion, workers=workers, use_cache=cache)

    def test_second_run_is_cache_hit_with_identical_result(self):
        h1, t1, e1, i1 = self.run_seg()
        h2, t2, e2, i2 = self.run_seg()
        self.assertEqual((i1["cache"], i2["cache"]), ("miss", "hit"))
        self.assertEqual(h1, h2); self.assertEqual(t1, t2)
        for a, b in zip(e1, e2):
            self.assertTrue((a is None and b is None) or np.allclose(a, b, atol=1e-3))

    def test_changed_audio_misses_cache(self):
        self.run_seg()
        _, sc2 = scene(seed=4)
        self.assertEqual(self.run_seg(sc=sc2, pcm=arr(sc2))[3]["cache"], "miss")

    def test_cache_disabled(self):
        self.run_seg(cache=False)
        self.assertEqual(self.run_seg(cache=False)[3]["cache"], "miss")

    def test_parallel_equals_sequential(self):
        h1, t1, e1, _ = self.run_seg(workers=1, cache=False)
        h2, t2, e2, i2 = self.run_seg(workers=2, cache=False)
        self.assertEqual(i2["workers"], min(2, vpf.workers_for(9, 2)))
        self.assertEqual(h1, h2); self.assertEqual(t1, t2)
        for a, b in zip(e1, e2):
            self.assertTrue((a is None and b is None) or np.allclose(a, b))

    def test_verdict_cache_roundtrip(self):
        v1, i1 = vpf.verdicts_for(self.pcm, self.sc["segments"], self.sc["speakers"])
        v2, i2 = vpf.verdicts_for(self.pcm, self.sc["segments"], self.sc["speakers"])
        self.assertEqual((i1["cache"], i2["cache"]), ("miss", "hit"))
        self.assertEqual({k: v.as_dict() for k, v in v1.items()}, {k: v.as_dict() for k, v in v2.items()})

    def test_purge_removes_old(self):
        self.run_seg()
        import time
        self.assertGreaterEqual(vpf.purge(time.time() + 4 * 86400), 1)


class ResourceTests(unittest.TestCase):
    def test_workers_limited_by_cap_and_tasks(self):
        self.assertEqual(vpf.workers_for(1, 4), 1)
        self.assertLessEqual(vpf.workers_for(50, 3), 3)

    def test_low_memory_forces_single_worker(self):
        import capacity
        old = capacity.resources
        capacity.resources = lambda: {"mem_free_mb": 50, "load_per_core": 0.1, "mem_total_mb": 1000, "cores": 8.0}
        try:
            db.set_setting("dyn_concurrency", "1")
            self.assertEqual(vpf.workers_for(20, 8), 1)
        finally:
            capacity.resources = old

    def test_neural_backend_uses_one_worker(self):
        import embedder
        old = embedder.backend_info
        embedder.backend_info = lambda refresh=False: {"name": "speechbrain_ecapa", "neural": True}
        try:
            self.assertEqual(vpf.workers_for(20, 8), 1)
        finally:
            embedder.backend_info = old


class QualityTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); os.environ["STORAGE_DIR"] = self.td.name
        db.set_setting("char_match_policy", "evidence")

    def tearDown(self):
        self.td.cleanup(); os.environ.pop("STORAGE_DIR", None)

    def test_clean_vs_noisy_grade_and_quality_flag(self):
        _, clean = scene(); _, noisy = scene(noise_db=-4.0)
        a, b = ss.analyze(clean), ss.analyze(noisy)
        self.assertEqual(a.audio["grade"], "good")
        self.assertIn(b.audio["grade"], ("fair", "poor"))
        self.assertTrue(all(d["quality_low"] for d in b.speakers.values()) or b.audio["grade"] == "fair")

    def test_noisy_second_video_never_confirms_or_creates_new(self):
        cs, clean = scene(seed=8)
        sid = 4100
        ch.resolve(sid, ss.profiles(ss.analyze(clean)), 1)
        rng = np.random.default_rng(9)
        noisy = ss.scene([cs[i % 3] for i in range(9)], rng, noise_db=-3.0)
        vp = ss.analyze(noisy)
        if vp.audio["grade"] != "poor":
            self.skipTest("shovqin darajasi 'poor' emas — bu tekshiruv qo'llanmaydi")
        res = ch.resolve(sid, ss.profiles(vp), 2)
        for cid in res.values():
            self.assertEqual(json.loads(ch.get(cid)["crossid_json"])["kind"], "UNCERTAIN")

    def test_overlap_never_gives_wrong_confident_gender(self):
        cs, sc = scene(seed=21, overlap=True)
        vp = ss.analyze(sc)
        truth = {sc["labels"][c.idx]: c.actor.kind for c in cs}
        for lab, d in vp.speakers.items():
            self.assertIn(d["verdict"]["label"], (truth[lab], "uncertain"), (lab, truth[lab], d["verdict"]))

    def test_profile_saved_and_loadable(self):
        _, sc = scene()
        vp = ss.analyze(sc)
        vpf.save(vp, "series:1", 2)
        row = db._x("SELECT profile_json, episode FROM video_profiles WHERE video_key=?", (vp.key,), "one")
        d = json.loads(row["profile_json"])
        self.assertEqual(row["episode"], 2); self.assertEqual(set(d["speakers"]), set(vp.speakers))
        self.assertNotIn("emb_vec", json.dumps(d))


class OrderTests(unittest.TestCase):
    def test_analysis_before_translation_and_voice_assignment(self):
        src = open(os.path.join(ROOT, "cloud_dub.py"), encoding="utf-8").read()
        i_an = src.index("videoprofile.analyze_segments(")
        i_tr = src.index("translate_with_speakers(_tr_in")
        i_vd = src.index("videoprofile.verdicts_for(")
        i_bu = src.index("videoprofile.build(")
        i_tts = src.index("tts_bridge.synthesize(")
        self.assertLess(i_an, i_tr)
        self.assertTrue(i_tr < i_vd < i_bu < i_tts)        # jins -> profil -> (personaj solishtirish + ovoz biriktirish tts_bridge ichida) -> TTS

    def test_bridge_resolves_characters_before_planning_voices(self):
        src = open(os.path.join(ROOT, "tts_bridge.py"), encoding="utf-8").read()
        self.assertTrue(src.index("_character_aliases(scope") < src.index("mgr.synthesize_script("))


if __name__ == "__main__":
    unittest.main()
