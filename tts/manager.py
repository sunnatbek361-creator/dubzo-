"""TTSManager: barcha provayderlarni yagona interfeys orqali boshqaradi.

Mas'uliyatlar: provayder tanlash (til/ovoz/limit/narx/holat), retry+timeout+rate-limit, circuit breaker,
fallback, kesh va takroriy so'rovlarni yo'q qilish, personaj->ovoz doimiyligi, log va statistika.

Qoida: ElevenLabs akkaunti limiti tugasa — boshqa AKKAUNTGA o'tilmaydi (limitni aylanib o'tish bo'lardi);
boshqa PROVAYDERga (VoiceLab/Gapi/Edge) fallback qilinadi.
"""
from __future__ import annotations

import asyncio
import re
import hashlib
import logging
import random
import shutil
import time
from pathlib import Path

from .cache import AudioCache, make_key
from .errors import (AllProvidersFailed, AuthError, InvalidRequestError, ProviderUnavailable, QuotaExceededError,
                     RateLimitError, TransientError, TTSError, UnsupportedError)
from .health import CircuitBreaker, MemoryUsage, Stats
from .models import ScriptLine, ScriptResult, SpeakerInfo, TTSRequest, VoiceRef
from .redact import scrub
from .settings import Env
from .voices import Binding, MemoryBindings, VoiceOverrides

log = logging.getLogger("tts.manager")

DEFAULT_PRIORITY = "voicelab|gapi,elevenlabs,gapiring,edge"   # '|' = bir xil daraja, ',' = keyingi daraja


def parse_priority(raw: str) -> list[list[str]]:
    tiers = []
    for part in (raw or DEFAULT_PRIORITY).split(","):
        fams = [x.strip().lower() for x in part.split("|") if x.strip()]
        if fams:
            tiers.append(fams)
    return tiers


def speed_hint(text: str, duration: float, max_speed: float) -> float:
    """Original vaqtga sig'ish uchun yengil tezlik maslahati; hech qachon max_speed dan oshmaydi (robotlashtirmaslik)."""
    chars = sum(1 for c in text if c.isalnum())
    cps = chars / max(duration, 0.45) if duration else 0.0
    s = 1.10 if cps > 22 else 1.05 if cps > 18 else 1.0
    return min(s, max(1.0, max_speed))


class TTSManager:
    def __init__(self, providers: list, env: Env, transport, cache: AudioCache | None = None,
                 bindings=None, usage=None, stats: Stats | None = None, put_setting=None, sleep=None):
        self.providers = {p.name: p for p in providers}
        self.env = env
        self.transport = transport
        self.cache = cache
        self.bindings = bindings or MemoryBindings()
        self.usage = usage or MemoryUsage()
        self.stats = stats or Stats(self.usage)
        self.breakers = {n: CircuitBreaker(n) for n in self.providers}
        self._put = put_setting or (lambda k, v: None)
        self.overrides = VoiceOverrides(env.get, self._put)
        self._sleep = sleep or asyncio.sleep

    # ------------------------------------------------------------------ konfiguratsiya
    def enabled(self, name: str) -> bool:
        p = self.providers[name]
        return self.env.flag(f"tts_{name}_enabled", True) and self.env.flag(f"tts_{p.family}_enabled", True)

    def family_providers(self, family: str) -> list:
        return sorted((p for p in self.providers.values() if p.family == family), key=lambda p: p.name)

    def families_order(self, language: str = "uz") -> list[str]:
        known = {p.family for p in self.providers.values()}
        tiers = parse_priority(self.env.get("tts_priority", DEFAULT_PRIORITY))
        cost_aware = self.env.flag("tts_cost_aware", False)
        auto: list[str] = []
        for tier in tiers:
            fams = [f for f in tier if f in known]
            if cost_aware and len(fams) > 1:
                fams.sort(key=lambda f: min(p.cost_per_1k for p in self.family_providers(f)))
            auto += [f for f in fams if f not in auto]
        auto += [f for f in sorted(known) if f not in auto]
        if self.env.get("tts_mode", "auto") == "manual":
            sel = self.env.get("tts_manual_provider", "").lower()
            fam = self.providers[sel].family if sel in self.providers else sel
            if fam in known:
                rest = [] if self.env.flag("tts_manual_strict", False) else [f for f in auto if f != fam]
                return [fam] + rest
        return auto

    def provider_state(self, p, language: str, est_chars: int = 0) -> str:
        """'' = ishlatsa bo'ladi; aks holda sababi."""
        if not p.configured():
            return "sozlanmagan"
        if not self.enabled(p.name):
            return "admin o'chirgan"
        if not p.supports(language):
            return f"{language} tilini qo'llamaydi"
        snap = self.breakers[p.name].snapshot()
        if snap["state"] != "closed":
            return f"{snap['state']} ({snap['retry_in']}s): {snap['reason']}"
        if p.daily_char_limit and self.usage.chars_today(p.name) + est_chars > p.daily_char_limit:
            return "kunlik belgi limiti"
        return p.quota_blocker(est_chars)

    def voices_of(self, p, language: str) -> list[VoiceRef]:
        ov = self.overrides.all()
        out = []
        for v in p.voices(language):
            g = ov.get(v.ref)
            out.append(VoiceRef(v.provider, v.voice_id, g, v.label) if g in ("male", "female", "neutral") else v)
        return out

    def find_voice(self, ref: str, language: str = "uz") -> VoiceRef | None:
        name, vid = VoiceRef.parse_ref(ref)
        p = self.providers.get(name)
        if not p:
            return None
        return next((v for v in self.voices_of(p, language) if v.voice_id == vid), None)

    # ------------------------------------------------------------------ rejalashtirish
    @staticmethod
    def _stable(key: str) -> int:
        return int(hashlib.sha1(key.encode("utf-8")).hexdigest()[:12], 16)

    def _candidates(self, info: SpeakerInfo, language: str, est: int, used: dict, key: str = "",
                    avoid: frozenset = frozenset()) -> list[VoiceRef]:
        import voicepick
        min_conf = self.env.float("tts_gender_min_conf", 0.6)
        neutral_first = self.env.flag("tts_low_conf_neutral", False)
        prefs = voicepick.preferences(info, min_conf, neutral_first, (self.env.get("tts_uncertain_policy", voicepick.NEUTRAL_ONLY) or voicepick.NEUTRAL_ONLY).lower())
        order = self.families_order(language)
        out: list[VoiceRef] = []
        seen: set[str] = set()
        for pref in prefs:
            for fam in order:
                if fam in seen:
                    continue
                pool = [(p, v) for p in self.family_providers(fam) for v in self.voices_of(p, language) if v.gender == pref]
                if not pool:
                    continue
                vids: list[str] = []                # avval ovoz (har bir personaj boshqa ovozda), keyin akkaunt
                for _, v in pool:
                    if v.voice_id not in vids:
                        vids.append(v.voice_id)
                start = used.get((fam, pref), 0)
                vid = vids[start % len(vids)]
                for k in range(len(vids)):        # 1 odam = 1 ovoz: boshqa personajga band ovozni tanlamaymiz
                    if vids[(start + k) % len(vids)] not in avoid:
                        vid = vids[(start + k) % len(vids)]
                        break
                owners = [(p, v) for p, v in pool if v.voice_id == vid]
                # Akkaunt qat'iy (hash) biriktiriladi: limit/xatoga qarab boshqa akkauntga O'TILMAYDI
                p, v = owners[self._stable(f"{fam}|{key}|{vid}") % len(owners)]
                if self.provider_state(p, language, est):
                    continue
                out.append(v)
                seen.add(fam)
        return out

    @staticmethod
    def _permanent(scope: str, sp: str) -> bool:
        """v6.23: serial personaji (scope 'series:<id>', kalit 'c<id>') ovozi DOIMIY: provayder/ovoz yo'qolsa yoki jins dalili o'zgarsa ham
        avtomatik yangi ovoz berilmaydi; faqat shu ishga vaqtincha (bir jinsdagi) zaxira; bog'lama o'zgarmaydi; zid dalil — NEEDS_REVIEW."""
        return bool(scope) and scope.startswith("series:") and re.fullmatch(r"c\d+", sp or "") is not None

    def plan(self, scope: str, speakers: dict[str, SpeakerInfo], language: str, est: dict[str, int],
             events: list | None = None) -> dict[str, list[VoiceRef]]:
        import voicepick
        used: dict[tuple[str, str], int] = {}
        plans: dict[str, list[VoiceRef]] = {}
        taken: dict[str, str] = {}            # voice_id -> speaker (shu serial ichida band ovozlar)
        ev = events if events is not None else []

        def note(sp_, kind, **d):
            ev.append({"scope": scope, "speaker": sp_, "kind": kind, **d})
        if scope:
            for ob in self.bindings.list(scope):
                if ob.speaker not in speakers:
                    taken[ob.voice_ref.split(":", 1)[-1]] = ob.speaker
        for sp in sorted(speakers, key=lambda s: -speakers[s].seconds):
            info = speakers[sp]
            perm = self._permanent(scope, sp)
            avoid = frozenset(v for v, o in taken.items() if o != sp)
            cands = self._candidates(info, language, est.get(sp, 0), used, f"{scope}|{sp}", avoid)
            b = self.bindings.get(scope, sp) if scope else None
            bound = self.find_voice(b.voice_ref, language) if b else None
            if b is not None and bound is None and b.source in ("auto", "provisional") and not perm:
                b = None                      # avtomatik bog'lama eskirgan (provayder/ovoz endi yo'q): qayta bog'laymiz (faqat serialdan tashqari ovozlar)
            confirmed = voicepick.is_confirmed(b)
            admin_now = "mode:admin" in (getattr(info, "reasons", ()) or ())
            if b is not None and admin_now and voicepick.gender_conflict(info, b.gender):
                bound, confirmed, b = None, False, None   # v6.22: admin jinsi ESKI bog'lamadan (auto_verified/locked ham) USTUN — ovoz qayta tanlanadi (ochiq admin qarori)
                if perm:
                    note(sp, "admin_change", reason="admin jinsi bog'lamaga zid")
            if b is not None and not confirmed and voicepick.gender_conflict(info, b.gender):
                if perm:
                    note(sp, "needs_review", reason="gender_conflict", voice=b.voice_ref)   # v6.23: doimiy ovoz SAQLANADI, zid dalil admin tekshiruviga
                else:
                    bound, confirmed, b = None, False, None   # tasdiqlanmagan bog'lamaga ZID yangi dalil — qayta bog'lanadi. v6.11: TASDIQLANGAN dub ovoz manba ovozi o'zgarsa ham saqlanadi
            stale = (bound is not None and not confirmed and getattr(info, "verdict", "") in ("male", "female") and bound.gender != info.verdict)
            if bound is not None and not confirmed and (voicepick.gender_conflict(info, bound.gender) or stale) and b is not None:
                if perm:
                    note(sp, "needs_review", reason="gender_evidence_differs", voice=b.voice_ref)
                else:
                    bound, confirmed = None, False   # yangi ishonchli dalil bog'langan ovozga ZID: admin bo'lmasa qayta bog'lanadi
                    b = None
            avail = bound is not None and not self.provider_state(self.providers[bound.provider], language, est.get(sp, 0))
            if avail:
                rest = [c for c in cands if c.provider != bound.provider]
                if confirmed or perm:
                    rest = [c for c in rest if voicepick.fallback_ok(c.gender, bound.gender, info)]
                cands = [bound] + rest
            elif confirmed or (perm and b is not None):   # tasdiqlangan/doimiy ovoz hozir mavjud emas: zaxira faqat shu jinsda; bog'lama O'ZGARMAYDI
                cands = [c for c in cands if voicepick.fallback_ok(c.gender, b.gender, info)]
                if perm:
                    note(sp, "provider_unavailable", voice=b.voice_ref, fallback=(cands[0].ref if cands else ""))
            if cands:
                taken[cands[0].voice_id] = sp
                fam = self.providers[cands[0].provider].family
                used[(fam, cands[0].gender)] = used.get((fam, cands[0].gender), 0) + 1
                if scope:
                    pend = bool(getattr(info, "pending", False))
                    if b is None:
                        # v6.10: vaqtinchalik (pending) personaj ham bir xil ovozda qoladi ('provisional' — TASDIQLANMAGAN, is_confirmed=False);
                        # ishonchli verdict ZID kelsa yoki tasdiqlansa qayta bog'lanadi. Aks holda har qismda ovoz aylanib ketardi.
                        src = "provisional" if pend else ("admin" if (admin_now and cands[0].gender == getattr(info, "verdict", "")) else voicepick.binding_source(info, cands[0].gender))
                        self.bindings.set(Binding(scope, sp, cands[0].ref, cands[0].gender, info.confidence, src))
                        if perm:
                            note(sp, "selected", voice=cands[0].ref, source=src)
                    elif b.source in ("auto", "provisional") and not pend and voicepick.binding_source(info, cands[0].gender) == "auto_verified" and cands[0].ref == b.voice_ref:
                        self.bindings.set(Binding(scope, sp, b.voice_ref, b.gender, info.confidence, "auto_verified"))
            plans[sp] = cands
        return plans

    # ------------------------------------------------------------------ sintez
    async def synthesize_script(self, lines: list[ScriptLine], speakers: dict[str, SpeakerInfo], scope: str,
                                out_dir: Path, language: str = "uz") -> ScriptResult:
        out_dir = Path(out_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        n = (max(l.index for l in lines) + 1) if lines else 0
        paths: list[Path | None] = [None] * n
        by_sp: dict[str, list[ScriptLine]] = {}
        for l in lines:
            by_sp.setdefault(l.speaker, []).append(l)
        infos = {sp: speakers.get(sp) or SpeakerInfo() for sp in by_sp}
        est = {sp: sum(len(l.text) for l in ls) for sp, ls in by_sp.items()}
        res = ScriptResult(paths=paths, plan={})
        try:
            await self._refresh_quotas(language)
            plans = self.plan(scope, infos, language, est, events=res.events)
            outs = await asyncio.gather(*[
                self._run_speaker(sp, by_sp[sp], infos[sp], plans[sp], language, out_dir, res) for sp in by_sp])
            for sp, (voice, got) in zip(by_sp, outs):
                if voice:
                    res.plan[sp] = voice
                for idx, pth in got.items():
                    paths[idx] = pth
            res.failed = sum(1 for l in lines if paths[l.index] is None)
        finally:
            try:
                await self.transport.aclose()
            except Exception:
                pass
        return res

    async def _refresh_quotas(self, language: str):
        for p in self.providers.values():
            if p.family in ("elevenlabs", "gapi") and p.configured() and self.enabled(p.name):
                try:
                    await asyncio.wait_for(p.refresh(self.transport), 20)
                except Exception as e:
                    log.info("limit yangilanmadi provider=%s: %s", p.name, scrub(f"{type(e).__name__}: {e}")[:120])

    async def _run_speaker(self, sp, lines, info, cands, language, out_dir, res: ScriptResult):
        if not cands:
            res.notes.append(f"{sp}: mos provayder/ovoz topilmadi")
            return None, {}
        max_tries = min(len(cands), 1 + max(0, self.env.int("tts_max_replans", 2)))
        for k, voice in enumerate(cands[:max_tries]):
            p = self.providers[voice.provider]
            got, fatal = await self._synth_lines(p, voice, lines, info, language, out_dir)
            if fatal:
                res.fallbacks += 1
                res.notes.append(f"{sp}: {voice.provider} ishlamadi -> keyingi provayder")
                continue
            for l in lines:                      # qator darajasida rad etilganlar: bitta marta keyingi ovozda
                if got.get(l.index) is None:
                    for alt in cands[k + 1:k + 2]:
                        pth, _ = await self._synth_lines(self.providers[alt.provider], alt, [l], info, language, out_dir)
                        if pth.get(l.index):
                            got[l.index] = pth[l.index]
                            res.notes.append(f"{sp}: {l.index}-qator {alt.provider} ovozida (asosiy rad etdi)")
            return voice, got
        return None, {}

    async def _synth_lines(self, p, voice: VoiceRef, lines, info: SpeakerInfo, language, out_dir):
        """Bitta ovozda barcha qatorlar. (natijalar, fatal): fatal=True — provayder darajasidagi xato (ovozni almashtirish kerak)."""
        max_speed = self.env.float("tts_max_speed", 1.15)
        abort = asyncio.Event()
        groups: dict[tuple, list[ScriptLine]] = {}
        for l in lines:
            sp = speed_hint(l.text, l.duration, max_speed)
            if p.family == "edge":
                params = {**info.params, **{k: v for k, v in l.params.items() if not k.startswith("el_")}}
            elif p.family == "elevenlabs":              # v6.14: faqat emotsiya siljishlari (el_*); voice_id/model o'zgarmaydi
                params = {k: v for k, v in l.params.items() if k.startswith("el_")}
            else:
                params = {}
            groups.setdefault((l.text, round(sp, 2), tuple(sorted(params.items()))), []).append(l)

        async def one(key, ls):
            text, sp, ptuple = key
            req = TTSRequest(text, language, sp, dict(ptuple))
            return await self._one(p, voice, req, out_dir, f"tts_{ls[0].index}", abort)

        keys = list(groups)
        results = await asyncio.gather(*[one(k, groups[k]) for k in keys], return_exceptions=True)
        got: dict[int, Path | None] = {}
        fatal = False
        for k, r in zip(keys, results):
            if isinstance(r, Path):
                for l in groups[k]:
                    got[l.index] = r
            else:
                if isinstance(r, (InvalidRequestError, UnsupportedError)):
                    for l in groups[k]:
                        got[l.index] = None
                else:
                    fatal = True
                    abort.set()
        return got, fatal

    async def _one(self, p, voice, req: TTSRequest, out_dir: Path, stem: str, abort: asyncio.Event) -> Path:
        key = make_key(v=1, ref=voice.ref, lang=req.language, text=req.text, speed=round(req.speed, 2),
                       salt=p.cache_salt(), params=sorted(req.params.items()))
        if self.cache:
            hit = self.cache.get(key)
            if hit:
                dst = out_dir / f"{stem}{hit.suffix}"
                shutil.copyfile(hit, dst)
                self.stats.record_ok(p.name, 0, 0, cached=True)
                return dst
        out = await self._call_with_retry(p, voice, req, out_dir, stem, abort)
        if self.cache:
            self.cache.put(key, out.path, out.fmt)
        return out.path

    def _backoff(self, n: int) -> float:
        return min(8.0, self.env.float("tts_backoff", 0.6) * (2 ** n)) * (0.75 + random.random() * 0.5)

    async def _call_with_retry(self, p, voice, req, out_dir, stem, abort):
        br = self.breakers[p.name]
        attempts = 1 + max(0, self.env.int("tts_max_retries", 2))
        last: TTSError | None = None
        for n in range(attempts):
            if abort.is_set():
                raise ProviderUnavailable("boshqa qatorda provayder xatosi: bekor qilindi")
            if not br.allow():
                raise ProviderUnavailable(f"{p.name}: vaqtincha o'chirilgan")
            t0 = time.monotonic()
            try:
                async with p.gate:
                    out = await asyncio.wait_for(p.synthesize(req.text, voice, req, out_dir, stem, self.transport), p.timeout)
                br.success()
                self.stats.record_ok(p.name, out.chars, (time.monotonic() - t0) * 1000)
                return out
            except asyncio.TimeoutError:
                err: TTSError = TransientError(f"timeout {p.timeout:.0f}s")
            except TTSError as e:
                err = e
            except Exception as e:                      # kutilmagan xato: provayder xatosi sifatida
                err = TransientError(f"{type(e).__name__}: {e}")
            kind = type(err).__name__
            if isinstance(err, RateLimitError):
                wait = err.retry_after if err.retry_after is not None else self._backoff(n)
                p.gate.penalize(wait)                   # barcha chaqiruvchilar uchun sekinlashtirish
                br.release()
                self.stats.record_fail(p.name, "RateLimit", str(err))
                last = err
                await self._sleep(min(wait, 30.0))
                continue
            if isinstance(err, QuotaExceededError):
                br.exhaust(err.retry_after or 3600.0, str(err))
                self.stats.record_fail(p.name, "Quota", str(err))
                raise err
            if isinstance(err, AuthError):
                br.trip(3600.0, str(err))
                self.stats.record_fail(p.name, "Auth", str(err))
                raise err
            if err.counts_as_failure:
                br.failure(str(err))
            else:
                br.release()
            self.stats.record_fail(p.name, kind, str(err))
            last = err
            if not err.retryable:
                raise err
            await self._sleep(self._backoff(n))
        raise last or TransientError("noma'lum xato")

    # ------------------------------------------------------------------ bitta matn (admin test/skriptlar)
    async def synthesize_text(self, text: str, language: str, gender: str, out_dir: Path,
                              provider: str | None = None) -> tuple[Path, VoiceRef]:
        """Test: tanlangan (yoki avtomatik) provayderda bitta matn. Fallback bilan."""
        out_dir.mkdir(parents=True, exist_ok=True)
        info = SpeakerInfo(gender=gender, confidence=1.0 if gender in ("male", "female") else 0.0)
        cands = self._candidates(info, language, len(text), {}, "test")
        if provider:
            cands = [v for v in cands if v.provider == provider or self.providers[v.provider].family == provider]
        errors: list[str] = []
        try:
            for v in cands:
                p = self.providers[v.provider]
                try:
                    out = await self._call_with_retry(p, v, TTSRequest(text, language), out_dir, f"test_{p.name}", asyncio.Event())
                    return out.path, v
                except TTSError as e:
                    errors.append(f"{p.name}: {scrub(e)}")
        finally:
            await self.transport.aclose()
        raise AllProvidersFailed(errors or ["mos provayder/ovoz yo'q"])

    # ------------------------------------------------------------------ admin
    async def check_all(self) -> dict[str, dict]:
        out = {}
        try:
            for name, p in self.providers.items():
                if not p.configured():
                    out[name] = {"ok": False, "detail": "sozlanmagan"}
                    continue
                try:
                    r = await asyncio.wait_for(p.check(self.transport), 60)
                except Exception as e:
                    r = {"ok": False, "detail": scrub(f"{type(e).__name__}: {e}")[:150]}
                if r.get("ok"):
                    self.breakers[name].reset()       # admin tekshiruvi muvaffaqiyatli: provayderni qayta yoqamiz
                out[name] = r
        finally:
            await self.transport.aclose()
        return out

    def status(self, language: str = "uz") -> dict:
        stats = self.stats.snapshot()
        rows = []
        for name, p in sorted(self.providers.items()):
            row = {"name": name, "family": p.family, "configured": p.configured(), "enabled": self.enabled(name),
                   "state": self.provider_state(p, language) or "ok", "breaker": self.breakers[name].snapshot(),
                   "voices": len(self.voices_of(p, language)), "today_chars": self.usage.chars_today(name),
                   "stats": stats.get(name, {})}
            if hasattr(p, "cfg") and getattr(p.cfg, "label", ""):
                row["label"] = p.cfg.label
            if p.family == "elevenlabs":
                row.update(tier=p.tier, remaining=p.remaining, limit=p.limit)
            if p.family == "gapi":
                row["balance_g"] = getattr(p, "available_g", -1.0)
            rows.append(row)
        return {"mode": self.env.get("tts_mode", "auto"), "manual": self.env.get("tts_manual_provider", ""),
                "order": self.families_order(language), "providers": rows,
                "cache": self.cache.stats() if self.cache else {}}

    def list_voices(self, language: str = "uz") -> list[VoiceRef]:
        return [v for p in sorted(self.providers.values(), key=lambda x: x.name) if p.configured()
                for v in self.voices_of(p, language)]

    def set_setting(self, key: str, value: str):
        self._put(key.lower(), value)

    def toggle(self, name: str) -> bool:
        """Provayder yoki guruhni (voicelab/gapi/elevenlabs/edge/elevenlabs_2...) yoqadi/o'chiradi. Yangi holatni qaytaradi."""
        name = name.lower()
        if name not in self.providers and not any(p.family == name for p in self.providers.values()):
            raise ValueError("noma'lum provayder")
        cur = self.env.flag(f"tts_{name}_enabled", True)
        self.set_setting(f"tts_{name}_enabled", "0" if cur else "1")
        return not cur

    def set_mode(self, mode: str, provider: str = ""):
        if mode not in ("auto", "manual"):
            raise ValueError("rejim: auto | manual")
        if mode == "manual":
            prov = provider.lower()
            if prov not in self.providers and not any(p.family == prov for p in self.providers.values()):
                raise ValueError("qo'lda rejim uchun provayder tanlang")
            self.set_setting("tts_manual_provider", prov)
        self.set_setting("tts_mode", mode)

    def set_voice_gender(self, ref: str, gender: str):
        if gender not in ("male", "female", "neutral", "auto"):
            raise ValueError("gender: male | female | neutral | auto")
        if gender != "auto" and not self.find_voice(ref):
            raise ValueError("bunday ovoz sozlanmagan")
        self.overrides.set(ref, gender)

    def bind_speaker(self, scope: str, speaker: str, ref: str):
        v = self.find_voice(ref)
        if not v:
            raise ValueError("bunday ovoz sozlanmagan")
        self.bindings.set(Binding(scope, speaker, v.ref, v.gender, 1.0, "admin"))
