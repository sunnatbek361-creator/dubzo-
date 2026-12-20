"""v6.10 — spiker embedding BACKEND tanlovi (aniq fallback, jim xato yo'q).
  speechbrain_ecapa : NEYRON (torch + speechbrain + LOKAL og'irlik papkasi SPEAKER_MODEL_DIR kerak). Litsenziya: speechbrain kodi Apache-2.0;
                      og'irliklar (spkrec-ecapa-voxceleb) litsenziyasi va VoxCeleb ma'lumotiga cheklovlar ishlatishdan OLDIN tekshirilishi shart.
                      Bu muhitda torch yo'q -> BU YO'L SINALMAGAN (NOT TESTED).
  mfcc_stat         : NEYRON EMAS (numpy; MFCC mean+std, speaker_embed.py). Bir xil jinsdagi spikerlarni ISHONCHLI ajratmaydi.
backend_info() har doim qaysi backend faol ekanini va sababini qaytaradi; diarizatsiya natijalari shu bilan belgilanadi."""
from __future__ import annotations

import logging
import os

import speaker_embed

log = logging.getLogger("embedder")
_state: dict = {}


def _neural():
    d = os.environ.get("SPEAKER_MODEL_DIR", "")
    if not d:
        return None, "SPEAKER_MODEL_DIR o'rnatilmagan"
    if not os.path.isdir(d):
        return None, "SPEAKER_MODEL_DIR papkasi yo'q"
    try:
        import torch  # noqa: F401
        from speechbrain.inference.speaker import EncoderClassifier
        return EncoderClassifier.from_hparams(source=d, savedir=d, run_opts={"device": "cpu"}), ""
    except Exception as e:  # noqa: BLE001
        return None, f"neyron backend yuklanmadi: {type(e).__name__}"


def backend_info(refresh: bool = False) -> dict:
    if _state and not refresh:
        return _state["info"]
    enc, why = _neural()
    if enc is not None:
        _state.update(enc=enc, info={"name": "speechbrain_ecapa", "neural": True, "status": "ok", "reason": "", "tested": False})
    else:
        _state.update(enc=None, info={"name": "mfcc_stat", "neural": False, "status": "fallback", "reason": why or "neyron backend yo'q", "tested": True})
        log.warning("spiker embedding: NEYRON backend yo'q (%s) -> mfcc_stat; bir xil jinsdagi spikerlarni ajratish ISHONCHSIZ, "
                    "noaniq holatlar UNCERTAIN/tentative bo'ladi", why)
    return _state["info"]


def embed(pcm, start: float, end: float):
    """-> (vektor | None, backend_nomi)."""
    info = backend_info()
    if info["neural"]:
        try:
            import numpy as np
            import torch
            a, b = max(0, int(start * 8000)), min(int(end * 8000), len(pcm))
            if b - a < 8000:
                return None, info["name"]
            x = torch.from_numpy(np.asarray(pcm[a:b], dtype=np.float32) / 32768.0)[None, :]
            x = torch.nn.functional.interpolate(x[None], scale_factor=2.0, mode="linear")[0]       # 8 -> 16 kHz (taxminiy)
            return _state["enc"].encode_batch(x).squeeze().detach().cpu().numpy(), info["name"]
        except Exception:  # noqa: BLE001
            log.warning("neyron embedding xato — mfcc_stat ga o'tildi", exc_info=True)
    return speaker_embed.embed(pcm, start, end), "mfcc_stat"


def distance(a, b, backend: str = "mfcc_stat"):
    """Kichik = o'xshash. mfcc_stat: speaker_embed.distance (SCALE'ga normallangan); neyron: kosinus masofa."""
    if a is None or b is None:
        return None
    if backend == "speechbrain_ecapa":
        import numpy as np
        a, b = np.asarray(a, float), np.asarray(b, float)
        return float(1 - a @ b / (np.linalg.norm(a) * np.linalg.norm(b) + 1e-9))
    return speaker_embed.distance(a, b)
