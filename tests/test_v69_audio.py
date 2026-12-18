"""v6.9 audio tuzatishlari: limiter level=0, nutq kesilmasligi, klip balandligini me'yorlash, fit_report. Haqiqiy ffmpeg; sintetik sinus signal
(TTS provayder chiqishi EMAS — provayder sifati offlayn tekshirilmaydi)."""
import os, re, shutil, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, types, tempfile, subprocess, wave
from pathlib import Path
sys.path.insert(0, os.environ["DUBZO_ROOT"])
os.environ["BOT_TOKEN"] = "1:x"; os.environ["DB_PATH"] = ":memory:"
try:
    import aiohttp
except ImportError:
    stub = types.ModuleType("aiohttp")
    for n in ("ClientSession", "ClientTimeout", "FormData", "ClientError"):
        setattr(stub, n, type(n, (Exception,), {}))
    sys.modules["aiohttp"] = stub
import numpy as np
import cloud_dub as cd
wd = Path(tempfile.mkdtemp())
def sine(name, db_rms, dur):
    amp = 10 ** (db_rms / 20) * 2 ** 0.5 * 8   # lavfi sine amplitudasi 1/8
    p = wd / name
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", f"sine=frequency=300:d={dur}", "-af", f"volume={amp:.5f}", "-ar", "24000", "-ac", "1", str(p)], check=True)
    return p
def read(p):
    with wave.open(str(p)) as r:
        return np.frombuffer(r.readframes(r.getnframes()), dtype="<i2").astype(float) / 32768
rms_db = lambda x: 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
'''


def run_body(tc, body, env_extra=None):
    env = dict(os.environ, DUBZO_ROOT=ROOT, **(env_extra or {}))
    env.pop("DB_PATH", None)
    r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
    tc.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-1800:])
    tc.assertIn("OK", r.stdout)


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg yo'q")
class AudioFixTests(unittest.TestCase):
    def test_all_limiters_use_level0(self):
        for f in ("cloud_dub.py", "pipeline.py"):
            with open(os.path.join(ROOT, f), encoding="utf-8") as fh:
                src = fh.read()
            hits = re.findall(r"alimiter=limit=0\.95[^,\"'\[]*", src)
            self.assertTrue(hits, f)
            for h in hits:
                self.assertIn(":level=0", h, f"{f}: {h}")

    def test_limiter_peak_respects_limit(self):
        r = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=300:d=1", "-af", "volume=0.9,volume=1.25,alimiter=limit=0.95:level=0",
                            "-f", "f32le", "-"], capture_output=True)
        import numpy as np
        x = np.frombuffer(r.stdout, dtype="<f4")
        self.assertLessEqual(float(np.max(np.abs(x))), 0.951)

    def test_no_truncation_when_overrun_fits(self):
        run_body(self, 'src = sine("a.wav", -20, 3.0); cd.FIT_LOG.clear()\n'
                       'out = cd._fit_clip_impl(src, 3.0, 1.5, wd, 1)\n'
                       'row = cd.FIT_LOG[-1]; assert row["cut_pct"] == 0, row\n'
                       'assert cd.probe_duration(str(out)) > 1.85, cd.probe_duration(str(out)); print("OK")')

    def test_truncation_only_beyond_hard_overrun(self):
        run_body(self, 'src = sine("a.wav", -20, 8.0); cd.FIT_LOG.clear()\n'
                       'out = cd._fit_clip_impl(src, 8.0, 1.0, wd, 2)\n'
                       'assert cd.FIT_LOG[-1]["cut_pct"] > 0\n'
                       'rep = cd.fit_report(); assert rep["cut"] == 1 and rep["clips"] == 1, rep; print("OK")')

    def test_normalize_raises_quiet_and_lowers_loud(self):
        run_body(self, 'q = sine("q.wav", -32, 1.5); b0 = rms_db(read(q)); cd._normalize_clip(q); b1 = rms_db(read(q))\n'
                       'assert 4.5 < b1 - b0 < 6.5, (b0, b1)\n'
                       'l = sine("l.wav", -10, 1.5); c0 = rms_db(read(l)); cd._normalize_clip(l); c1 = rms_db(read(l))\n'
                       'assert -6.5 < c1 - c0 < -0.5, (c0, c1); assert np.max(np.abs(read(l))) <= 0.9\n'
                       'print("OK")')

    def test_normalize_spread_shrinks(self):
        run_body(self, 'ps = [sine(f"s{i}.wav", d, 1.5) for i, d in enumerate((-30, -26, -22, -18, -15))]\n'
                       'before = [rms_db(read(p)) for p in ps]\n'
                       '[cd._normalize_clip(p) for p in ps]\n'
                       'after = [rms_db(read(p)) for p in ps]\n'
                       'assert max(after) - min(after) < max(before) - min(before) - 3.0, (before, after); print("OK")')

    def test_clip_norm_off(self):
        run_body(self, 'q = sine("q.wav", -32, 1.5); b0 = read(q).copy(); cd._normalize_clip(q); assert (read(q) == b0).all(); print("OK")',
                 {"CLIP_NORM": "0"})

    def test_normalize_survives_garbage(self):
        run_body(self, 'g = wd / "g.wav"; g.write_bytes(b"junk" * 100); cd._normalize_clip(g); print("OK")')


if __name__ == "__main__":
    unittest.main()
