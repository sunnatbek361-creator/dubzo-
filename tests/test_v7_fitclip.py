"""fit_clip chidamliligi: haqiqiy ffmpeg, buzuq/bo'sh/yo'q fayllar (subprocess: muhitni ifloslantirmaydi)."""
import os
import shutil
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRE = r'''
import os, sys, types, tempfile, subprocess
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
import cloud_dub as cd
wd = Path(tempfile.mkdtemp())
good = wd / "good.wav"
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=300:d=1.0", str(good)], check=True)
ok = lambda p: p.exists() and p.stat().st_size > 44
'''


@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg yo'q")
class FitClipTests(unittest.TestCase):
    def run_body(self, body):
        env = dict(os.environ, DUBZO_ROOT=ROOT)
        env.pop("DB_PATH", None)
        r = subprocess.run([sys.executable, "-c", PRE + body], capture_output=True, text=True, env=env, timeout=100)
        self.assertEqual(r.returncode, 0, r.stdout[-800:] + r.stderr[-1800:])
        self.assertIn("OK", r.stdout)

    def test_good_clip_still_works(self):
        self.run_body('out = cd.fit_clip(good, 1.0, 2.0, wd, 1); assert cd.probe_duration(str(out)) > 0.5; print("OK")')

    def test_corrupt_file_does_not_abort_dub(self):
        self.run_body('bad = wd / "bad.mp3"; bad.write_bytes(b"\\x00garbage-not-audio" * 50)\n'
                      'out = cd.fit_clip(bad, 1.0, 2.0, wd, 2); assert ok(out); print("OK")')

    def test_missing_and_empty(self):
        self.run_body('e = wd / "e.mp3"; e.write_bytes(b"")\n'
                      'for i, f in enumerate((None, e, wd / "nope.mp3")): assert ok(cd.fit_clip(f, 1.0, 1.0, wd, 10 + i))\nprint("OK")')

    def test_internal_failure_falls_back(self):
        self.run_body('def boom(*a, **k): raise RuntimeError("boom")\n'
                      'cd._fit_clip_impl = boom\nout = cd.fit_clip(good, 1.0, 1.0, wd, 20); assert ok(out)\n'
                      'cd.run = boom\nout = cd.fit_clip(good, 1.0, 1.0, wd, 21); assert ok(out)\nprint("OK")')


if __name__ == "__main__":
    unittest.main()
