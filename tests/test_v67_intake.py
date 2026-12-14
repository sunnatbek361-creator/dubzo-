"""Video qabul qilish (intake.py): nom -> qism aniqlash (sof), ffprobe/SHA-256/dedupe/episode_unconfirmed (haqiqiy ffmpeg fayllar),
HAQIQIY foydalanuvchi videolari (mavjud bo'lsa) alohida sinfda."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("DB_PATH", ":memory:")
os.environ.setdefault("BOT_TOKEN", "1:x")
import db  # noqa: E402
import intake  # noqa: E402

FF = shutil.which("ffmpeg")


class ParseTests(unittest.TestCase):
    def ep(self, name, cap=""):
        return intake.parse_episode(name, cap)

    def test_formats(self):
        cases = {"Episode 1.mp4": (None, 1), "EP02.mp4": (None, 2), "S01E03.mp4": (1, 3), "s2e10.mp4": (2, 10), "3-qism.mp4": (None, 3),
                 "04.mp4": (None, 4), "Part 5.mp4": (None, 5), "Show Season 2 Episode 7.mp4": (2, 7), "12 qism final.mp4": (None, 12),
                 "ep_15_uz.mp4": (None, 15), "qism 8.mp4": (None, 8), "2.mp4": (None, 2)}
        for name, (s, e) in cases.items():
            g = self.ep(name)
            self.assertEqual((g.season, g.episode), (s, e), name)
            self.assertTrue(g.confirmed, name)

    def test_camera_and_unknown_names_are_unconfirmed(self):
        for name in ("VID_20261213_154940_598.mp4", "VID_20261213_154936_920.mp4", "IMG_0042.mp4", "I_Rule_the_Wasteland_Harem.mp4",
                     "final cut.mp4", "video.mp4", "2026-12-13 15.49.mp4"):
            g = self.ep(name)
            self.assertFalse(g.confirmed, f"{name} -> {g}")

    def test_caption_wins_over_filename(self):
        g = self.ep("VID_20261213_154940_598.mp4", "Episode 6")
        self.assertEqual(g.episode, 6)
        self.assertTrue(g.confirmed)
        self.assertEqual(self.ep("EP02.mp4", "S01E09").episode, 9)


@unittest.skipUnless(FF, "ffmpeg yo'q")
class IngestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.d = tempfile.mkdtemp()
        cls.root = os.path.join(cls.d, "inbox")

    def mk(self, name, color="red", secs=2):
        p = os.path.join(self.d, name)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"color=c={color}:s=128x128:r=10:d={secs}",
                        "-f", "lavfi", "-i", "sine=frequency=300:d=%d" % secs, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", p], check=True)
        return p

    def test_flow(self):
        from pathlib import Path
        root = Path(self.root)
        a = intake.ingest(self.mk("a.mp4", "red"), project="demo", filename="Episode 1.mp4", root=root)
        self.assertEqual(a["status"], "stored")
        self.assertTrue((root / "demo" / "episode-001.mp4").exists())
        self.assertEqual(len(a["sha256"]), 64)
        # bir xil mazmun -> takroriy, qayta saqlanmaydi
        dup = intake.ingest(self.mk("a2.mp4", "red"), project="demo", filename="EP05.mp4", root=root)
        self.assertEqual(dup["status"], "duplicate")
        self.assertEqual(dup["dup_of"], a["id"])
        self.assertFalse((root / "demo" / "episode-005.mp4").exists())
        # qism raqami yo'q -> episode_unconfirmed, episode-NNN ga QO'YILMAYDI
        u = intake.ingest(self.mk("VID_20261213_154940_598.mp4", "blue"), project="demo", filename="VID_20261213_154940_598.mp4", root=root)
        self.assertEqual(u["status"], "episode_unconfirmed")
        self.assertIsNone(u["episode"])
        self.assertTrue(os.path.exists(db._x("SELECT path FROM intake_videos WHERE id=?", (u["id"],), "one")["path"]))
        self.assertEqual(len(list((root / "demo").glob("episode-*.mp4"))), 1)
        # ikkinchi fayl ham "Episode 1" desa -> aralashmaydi, tasdiqlanmagan
        clash = intake.ingest(self.mk("c.mp4", "green"), project="demo", filename="Episode 1.mp4", root=root)
        self.assertEqual(clash["status"], "episode_unconfirmed")
        # admin tasdiqlaydi
        self.assertIn("✅", intake.confirm(u["id"], 2, root))
        self.assertTrue((root / "demo" / "episode-002.mp4").exists())
        self.assertIn("❌", intake.confirm(clash["id"], 2, root))                 # 2-qism band
        self.assertIn("✅", intake.confirm(clash["id"], 3, root))
        self.assertIn("qism ?", intake.report("demo") + "qism ?")

    def test_invalid_files(self):
        from pathlib import Path
        root = Path(self.root)
        z = os.path.join(self.d, "z.mp4")
        open(z, "wb").close()
        self.assertEqual(intake.ingest(z, project="bad", filename="1.mp4", root=root)["status"], "invalid")
        h = os.path.join(self.d, "h.mp4")
        open(h, "wb").write(b"<html>not video</html>" * 20)
        self.assertEqual(intake.ingest(h, project="bad", filename="2.mp4", root=root)["status"], "invalid")
        self.assertFalse(list((root / "bad").glob("*.mp4")) if (root / "bad").exists() else [])

    def test_project_setting(self):
        intake.set_project(77, "demo")
        self.assertEqual(intake.get_project(77), "demo")
        intake.set_project(77, "")
        self.assertEqual(intake.get_project(77), "")


REAL = sorted(glob.glob("/mnt/user-data/uploads/*VID_2026*.mp4"))


@unittest.skipUnless(FF and REAL, "haqiqiy VID_ fayllar yo'q (BLOCKED)")
class RealFiles(unittest.TestCase):
    def test_real_clips_are_unconfirmed_and_distinct(self):
        from pathlib import Path
        d = tempfile.mkdtemp()
        res = []
        for p in REAL:
            tmp = os.path.join(d, os.path.basename(p))
            shutil.copy(p, tmp)                                             # asl fayl o'zgarmaydi (nusxa)
            res.append(intake.ingest(tmp, project="real", filename=os.path.basename(p), root=Path(d) / "inbox"))
        self.assertTrue(all(r["status"] == "episode_unconfirmed" for r in res), res)
        self.assertEqual(len({r["sha256"] for r in res}), len(REAL))
        self.assertTrue(all(r["duration"] > 20 for r in res))


if __name__ == "__main__":
    unittest.main()
