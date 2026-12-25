"""Avtomatik sifat nazorati (qc.py). SINTETIK ffmpeg fayllari va (mavjud bo'lsa) HAQIQIY foydalanuvchi videolari alohida."""
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import qc  # noqa: E402

FF = shutil.which("ffmpeg")
D = tempfile.mkdtemp()


def mk(name, *, vcodec="libx264", acodec="aac", secs=4, audio="sine=frequency=440", video="testsrc=s=160x284:r=15", fast=True, extra=()):
    p = os.path.join(D, name)
    cmd = ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"{video}:d={secs}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"{audio}:d={secs}"]
    cmd += ["-c:v", vcodec, "-pix_fmt", "yuv420p"] + (["-c:a", acodec] if audio else ["-an"])
    if fast:
        cmd += ["-movflags", "+faststart"]
    subprocess.run(cmd + list(extra) + [p], check=True)
    return p


@unittest.skipUnless(FF, "ffmpeg yo'q")
class SyntheticQC(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.src = mk("src.mp4")
        cls.good = mk("good.mp4")

    def test_good_passes(self):
        r = qc.check(self.src, self.good)
        self.assertTrue(r.ok, r.text())

    def test_missing_audio_fails(self):
        r = qc.check(self.src, mk("noaudio.mp4", audio=None))
        self.assertFalse(r.ok)
        self.assertTrue(any("audio oqimi yo'q" in f for f in r.failures), r.failures)

    def test_silent_audio_fails(self):
        r = qc.check(self.src, mk("silent.mp4", audio="anullsrc=r=44100:cl=mono"))
        self.assertFalse(r.ok)
        self.assertTrue(any("jim" in f for f in r.failures), r.failures)

    def test_black_video_fails_but_black_source_is_not_blamed(self):
        black = mk("black.mp4", video="color=c=black:s=160x284:r=15")
        r = qc.check(self.src, black)
        self.assertFalse(r.ok)
        self.assertTrue(any("qora" in f for f in r.failures), r.failures)
        self.assertTrue(qc.check(black, black).ok)                    # manbaning o'zi qora bo'lsa — dublyaj aybi emas

    def test_duration_mismatch_fails(self):
        r = qc.check(self.src, mk("short.mp4", secs=2))
        self.assertFalse(r.ok)
        self.assertTrue(any("davomiylik" in f for f in r.failures), r.failures)

    def test_wrong_codec_fails(self):
        r = qc.check(self.src, mk("mpeg4.mp4", vcodec="mpeg4"))
        self.assertTrue(any("H.264" in f for f in r.failures), r.failures)

    def test_cropped_aspect_fails(self):
        r = qc.check(self.src, mk("wide.mp4", video="testsrc=s=284x160:r=15"))
        self.assertTrue(any("nisbati" in f for f in r.failures), r.failures)

    def test_not_faststart_detected(self):
        # bu sandboxdagi ffmpeg moov'ni doim oldinga qo'yadi, shuning uchun mdat-oldin tartibini atomlarni qayta joylab hosil qilamiz
        # (faqat atom tartibini tekshiruvchi funksiya uchun; bunday fayl dekodlanmaydi)
        import struct
        d = open(self.good, "rb").read()
        atoms, i = [], 0
        while i < len(d):
            size, typ = struct.unpack(">I4s", d[i:i + 8])
            atoms.append((typ, d[i:i + size]))
            i += size
        by = {t: b for t, b in atoms}
        rev = os.path.join(D, "moov_last.mp4")
        open(rev, "wb").write(by[b"ftyp"] + by[b"mdat"] + by[b"moov"])
        self.assertFalse(qc.faststart(rev))
        self.assertTrue(qc.faststart(self.good))
        # check() ichida faststart talabi: faststart() False qaytarsa xato, require_faststart=False bo'lsa e'tiborsiz
        orig = qc.faststart
        try:
            qc.faststart = lambda p: False
            self.assertTrue(any("faststart" in f for f in qc.check(self.src, self.good).failures))
            self.assertTrue(qc.check(self.src, self.good, require_faststart=False).ok)
        finally:
            qc.faststart = orig

    def test_truncated_file_fails(self):
        p = os.path.join(D, "trunc.mp4")
        data = open(self.good, "rb").read()
        open(p, "wb").write(data[: len(data) // 2])
        self.assertFalse(qc.check(self.src, p).ok)

    def test_zero_and_garbage(self):
        z = os.path.join(D, "zero.mp4")
        open(z, "wb").close()
        self.assertFalse(qc.check(self.src, z).ok)
        g = os.path.join(D, "garbage.mp4")
        open(g, "wb").write(b"not a video" * 100)
        self.assertFalse(qc.check(self.src, g).ok)


class TranslationQC(unittest.TestCase):
    def test_empty_untranslated_and_repeated(self):
        src = [f"This is source line number {i}" for i in range(10)]
        self.assertTrue(qc.check_translation(src, [f"Bu tarjima {i}" for i in range(10)]).ok)
        self.assertFalse(qc.check_translation(src, [""] * 5 + [f"Bu tarjima {i}" for i in range(5)]).ok)
        self.assertFalse(qc.check_translation(src, list(src)).ok)                          # tarjima qilinmagan
        self.assertFalse(qc.check_translation(src, ["Xuddi shu uzun gap takrorlanadi"] * 10).ok)
        self.assertFalse(qc.check_translation(src, ["x"] * 9).ok)                          # qatorlar soni mos emas


REAL = sorted(glob.glob("/mnt/user-data/uploads/*.mp4"))


@unittest.skipUnless(FF and REAL, "haqiqiy foydalanuvchi videolari yo'q (BLOCKED)")
class RealMediaQC(unittest.TestCase):
    """HAQIQIY videolar (manba sifatida; dublyajlangan emas): QC haqiqiy fayllarda ishlaydi va asl ma'lumotni topadi."""

    def test_real_videos_open_decode_and_have_audio(self):
        for p in REAL[:6]:
            r = qc.check(p, p, require_faststart=False)
            self.assertTrue(r.ok, f"{os.path.basename(p)}: {r.text()}")
            self.assertGreater(r.metrics["duration"], 20)
            self.assertGreater(r.metrics["mean_db"], -40)

    def test_real_sources_lack_faststart_is_detected(self):
        eps = [p for p in REAL if any(k in p for k in ("I_Rule", "-2.mp4", "-3.mp4"))]
        self.assertTrue(eps)
        self.assertTrue(all(not qc.faststart(p) for p in eps))      # haqiqiy topilma: asl qismlarda moov oxirida


if __name__ == "__main__":
    unittest.main()
