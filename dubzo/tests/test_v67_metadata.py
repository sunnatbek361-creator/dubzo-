"""OnShort metadata: noto'g'ri poster bog'lanmaydi, to'liq bo'lmasa metadata_pending (MOCK tarjima/yuklash — tarmoq YO'Q)."""
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BODY = r'''
import os, sys, asyncio, tempfile
sys.path.insert(0, os.environ["DUBZO_ROOT"])
d = tempfile.mkdtemp()
os.environ["DB_PATH"] = ":memory:"; os.environ["BOT_TOKEN"] = "1:x"; os.environ["STORAGE_DIR"] = d
import db, importer, netsafe, sources, textutil
FAIL = {"tr": False}
async def tr(text, target): return text if FAIL["tr"] else "UZ:" + text
textutil.translate = tr
PAYLOAD = {"v": b"\x89PNG\r\n\x1a\n" + b"0" * 40}
async def dl(url, dest, **kw): open(dest, "wb").write(PAYLOAD["v"])
netsafe.download = dl
def info(title, desc="Tavsif", poster="https://onshort.net/p.jpg", n="a"):
    return sources.SourceInfo(adapter="onshort", url="u"+n, source_id="onshort:"+n, title=title, description=desc, poster_url=poster,
                              genres=["Action"], episodes=[sources.EpisodeRef(1)])
def meta(sid):
    r = db._x("SELECT meta_status, meta_note FROM series WHERE id=?", (sid,), "one"); return r["meta_status"], r["meta_note"]
# 1) hammasi joyida
sid, new, w = asyncio.run(importer.ensure_series(info("Show One", n="a")))
assert meta(sid)[0] == "ok" and os.path.exists(db.get_series(sid)["poster"]), meta(sid)
# 2) poster o'rniga HTML keldi -> poster bog'lanmaydi, metadata_pending
PAYLOAD["v"] = b"<html><body>captcha</body></html>"
sid2, _, w2 = asyncio.run(importer.ensure_series(info("Show Two", n="b")))
assert not (db.get_series(sid2)["poster"] or ""), "HTML poster bog'landi!"
st, note = meta(sid2); assert st == "metadata_pending" and "poster" in note, (st, note)
assert any("metadata_pending" in x for x in w2)
# 3) tavsif va poster topilmadi
PAYLOAD["v"] = b"\x89PNG\r\n\x1a\n" + b"0" * 40
sid3, _, _ = asyncio.run(importer.ensure_series(info("Show Three", desc="", poster="", n="c")))
st, note = meta(sid3); assert st == "metadata_pending" and "tavsif topilmadi" in note and "poster topilmadi" in note, (st, note)
# 4) tarjima ishlamadi -> asl nom qoladi, pending
FAIL["tr"] = True
sid4, _, _ = asyncio.run(importer.ensure_series(info("Show Four", n="d")))
assert db.get_series(sid4)["title_uz"] == "Show Four"; assert "nom tarjima qilinmadi" in meta(sid4)[1]
# 5) mavjud serial (nom bo'yicha) -> metadata qayta yozilmaydi / poster almashmaydi
before = db.get_series(sid)["poster"]
sid5, new5, _ = asyncio.run(importer.ensure_series(info("Show One", n="zzz")))
assert sid5 == sid and not new5 and db.get_series(sid)["poster"] == before and meta(sid)[0] == "ok"
print("OK")
'''


class T(unittest.TestCase):
    def test_metadata(self):
        r = subprocess.run([sys.executable, "-c", BODY], env={**os.environ, "DUBZO_ROOT": ROOT}, capture_output=True, text=True, timeout=90)
        self.assertEqual(r.stdout.strip().splitlines()[-1:] or [""], ["OK"], r.stderr[-1500:] + r.stdout[-500:])


if __name__ == "__main__":
    unittest.main()
