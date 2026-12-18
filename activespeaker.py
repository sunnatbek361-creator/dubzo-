"""v6.9 — faol gapiruvchi (active speaker) QO'SHISH mantiqi: audio nutq segmentlari + yuz treklari (og'iz harakati) -> qaror.

MUHIM: bu modul yuz/lablarni O'ZI aniqlamaydi. Yuz detektori va og'iz-faollik (lip/mouth openness) signalini beruvchi backend
(masalan mediapipe FaceMesh yoki dlib — litsenziyasini tekshiring) ulanishi kerak; hozirgi muhitda cv2/mediapipe o'rnatilmagan -> backend
NOT DONE. Backend bo'lmasa har bir segment UNCERTAIN("no_lip_signal") bo'ladi: faqat yuz ko'rinishiga qarab gapiruvchi TAXMIN QILINMAYDI.
Qarorlar: ON_SCREEN(face_id) | OFF_SCREEN | NARRATION | UNCERTAIN. Chegaralar konservativ; real kinoda aniqligi O'LCHANMAGAN.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

ON_SCREEN, OFF_SCREEN, NARRATION, UNCERTAIN = "ON_SCREEN", "OFF_SCREEN", "NARRATION", "UNCERTAIN"
MIN_VISIBLE = 0.6        # segment davomida yuz ko'ringan ulush (kamida)
OFF_VISIBLE = 0.2        # hech bir yuz shuncha ham ko'rinmasa -> off-screen
MIN_LIFT = 0.25          # og'iz faolligi: segment ichida - tashqarisida (0..1 shkala)
MIN_CORR = 0.35          # og'iz faolligi va audio energiya korrelyatsiyasi
MARGIN = 0.15            # ikkinchi yuz bilan ball farqi


@dataclass
class FaceTrack:
    face_id: str
    fps: float
    mouth: list                      # har kadr: og'iz faolligi 0..1 yoki None (o'lchanmagan)
    visible: list                    # har kadr: yuz ko'rinadimi
    t0: float = 0.0


@dataclass
class Seg:
    start: float
    end: float
    speaker: str = ""
    narration: bool = False          # chaqiruvchi belgilaydi (masalan "narrator" spikeri yoki ovoz-orqa)


@dataclass
class Decision:
    kind: str = UNCERTAIN
    face_id: str | None = None
    confidence: float = 0.0
    reasons: list = field(default_factory=list)
    scores: dict = field(default_factory=dict)


def _pearson(a, b):
    n = len(a)
    if n < 4:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va < 1e-9 or vb < 1e-9:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def estimate_av_offset(env: list, mouth: list, fps: float, max_lag_s: float = 0.5) -> tuple[float, float] | None:
    """Audio energiya (env) va og'iz faolligi orasidagi kechikish (s): musbat = og'iz audiodan KEYIN. Qaytadi (offset_s, corr) yoki None."""
    n = min(len(env), len(mouth))
    best = None
    L = int(max_lag_s * fps)
    for lag in range(-L, L + 1):
        a, b = [], []
        for i in range(n):
            j = i + lag
            if 0 <= j < n and mouth[j] is not None:
                a.append(env[i]); b.append(mouth[j])
        c = _pearson(a, b)
        if c is not None and (best is None or c > best[1]):
            best = (lag / fps, c)
    return best


def _slice(track: FaceTrack, a: float, b: float):
    i0 = max(0, int(round((a - track.t0) * track.fps)))
    i1 = min(len(track.mouth), int(round((b - track.t0) * track.fps)))
    return i0, max(i0, i1)


def decide(seg: Seg, tracks: list[FaceTrack], env: list | None = None, env_fps: float | None = None,
           av_offset: float = 0.0, pad: float = 0.6) -> Decision:
    """env — audio energiya (har kadr, track fps bilan bir xil), korrelyatsiya uchun (ixtiyoriy)."""
    d = Decision()
    if seg.narration:
        d.kind, d.confidence = NARRATION, 0.9
        d.reasons.append("flagged_narration")
        return d
    a, b = seg.start + av_offset, seg.end + av_offset
    if b - a < 0.4:
        d.reasons.append("segment_too_short")
        return d
    cand = []
    max_vis = 0.0
    any_signal = False
    for t in tracks:
        i0, i1 = _slice(t, a, b)
        if i1 - i0 < 3:
            continue
        vis = sum(1 for v in t.visible[i0:i1] if v) / (i1 - i0)
        max_vis = max(max_vis, vis)
        if vis < MIN_VISIBLE:
            continue
        m_in = [x for x, v in zip(t.mouth[i0:i1], t.visible[i0:i1]) if v and x is not None]
        if len(m_in) < 3:
            continue
        any_signal = True
        o0, o1 = _slice(t, a - pad, a)
        p0, p1 = _slice(t, b, b + pad)
        m_out = [x for x, v in list(zip(t.mouth[o0:o1], t.visible[o0:o1])) + list(zip(t.mouth[p0:p1], t.visible[p0:p1])) if v and x is not None]
        lift = sum(m_in) / len(m_in) - (sum(m_out) / len(m_out) if m_out else 0.0)
        corr = None
        if env is not None and env_fps:
            ea = [env[k] for k in range(int(a * env_fps), min(len(env), int(b * env_fps)))]
            ma = [x if x is not None else 0.0 for x in t.mouth[i0:i1]]
            n = min(len(ea), len(ma))
            corr = _pearson(ea[:n], ma[:n])
        score = lift if corr is None else 0.5 * lift + 0.5 * max(0.0, corr)
        cand.append((score, t.face_id, lift, corr))
    if not tracks or max_vis < OFF_VISIBLE:
        d.kind, d.confidence = OFF_SCREEN, 0.5
        d.reasons.append("no_face_visible")                  # bu gapiruvchini TASDIQLAMAYDI: faqat kadrda yuz yo'q
        return d
    if not cand:
        d.reasons.append("no_lip_signal" if not any_signal else "faces_not_visible_enough")
        return d
    cand.sort(reverse=True)
    d.scores = {c[1]: round(c[0], 3) for c in cand}
    best = cand[0]
    if best[2] < MIN_LIFT or (best[3] is not None and best[3] < MIN_CORR):
        d.reasons.append("lips_not_clearly_active")
        return d
    if len(cand) > 1 and best[0] - cand[1][0] < MARGIN:
        d.reasons.append("multiple_faces_similar_activity")
        return d
    d.kind, d.face_id = ON_SCREEN, best[1]
    d.confidence = round(min(0.95, 0.4 + 0.5 * best[0]), 3)
    d.reasons.append("lip_activity_matches_audio")
    return d


def decide_all(segs: list[Seg], tracks: list[FaceTrack], env=None, env_fps=None, av_offset: float = 0.0) -> list[Decision]:
    return [decide(s, tracks, env, env_fps, av_offset) for s in segs]


def link_speakers(segs: list[Seg], decisions: list[Decision], min_votes: int = 3, min_share: float = 0.7) -> dict:
    """spiker yorlig'i -> face_id yoki UNCERTAIN. Faqat ON_SCREEN qarorlari ovoz beradi; yetarli va izchil bo'lmasa UNCERTAIN."""
    votes: dict = {}
    for s, d in zip(segs, decisions):
        if s.speaker and d.kind == ON_SCREEN:
            votes.setdefault(s.speaker, []).append(d.face_id)
    out = {}
    for sp in {s.speaker for s in segs if s.speaker}:
        v = votes.get(sp, [])
        if len(v) < min_votes:
            out[sp] = UNCERTAIN
            continue
        top = max(set(v), key=v.count)
        out[sp] = top if v.count(top) / len(v) >= min_share else UNCERTAIN
    return out
