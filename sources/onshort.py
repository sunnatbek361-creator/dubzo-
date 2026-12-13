"""onshort.net sahifasi: serial nomi, poster, tavsif, janr va qismlar ro'yxati.

MUHIM (halollik): ONShort boshqa platformalardagi serialni YIG'UVCHI katalog. Sahifada ochiq (login/to'lovsiz)
to'g'ridan-to'g'ri video fayl bo'lmasa, video olinmaydi va sabab aniq aytiladi — himoyani aylanib o'tish yo'q.
Sahifa tuzilishi haqiqiy sahifa HTML'i bilan tekshirilgan: qismlar <button data-episode=N>; <video> da src yo'q, pleyer tokenli oqim oladi.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from . import ImageOnly, NoOpenSource, Adapter, EpisodeRef, SourceError, SourceInfo, register
from . import medialinks
from .htmlparse import declared_range, episode_number, json_episodes, jsonld_series, parse

HOSTS = ("onshort.net", "www.onshort.net")


class OnShort(Adapter):
    name = "onshort"

    def matches(self, url: str) -> bool:
        return (urlparse(url).hostname or "").lower() in HOSTS

    @staticmethod
    def _slug(url: str) -> str:
        parts = [p for p in urlparse(url).path.split("/") if p]
        return parts[0] if parts else ""

    async def load(self, url: str, fetch) -> SourceInfo:
        slug = self._slug(url)
        if not slug:
            raise SourceError("bu onshort.net bosh sahifasi — serial sahifasi havolasini yuboring "
                              "(masalan https://onshort.net/serial-nomi/)")
        final, body, _ = await fetch(url)
        if (urlparse(final).hostname or "").lower() not in HOSTS:
            raise SourceError("sahifa boshqa domenga yo'naltirildi — rad etildi")
        p = parse(body, final)
        ld = jsonld_series(p)
        title = (ld.get("name") or p.meta.get("og:title") or p.title or "").strip()
        title = re.sub(r"\s*[\|\-–—]\s*ONShort.*$", "", title, flags=re.I).strip()
        if not title:
            raise SourceError("sahifadan serial nomi topilmadi — bu serial sahifasi emasga o'xshaydi")
        info = SourceInfo(
            adapter=self.name, url=final, source_id=f"onshort:{slug}", title=title,
            description=(ld.get("description") or p.meta.get("og:description") or p.meta.get("description") or "").strip(),
            poster_url=(ld.get("image") or p.meta.get("og:image") or "").strip(),
            genres=[str(g).strip() for g in (ld.get("genre") or []) if str(g).strip()],
        )
        eps: dict[int, EpisodeRef] = {}
        base_host = (urlparse(final).hostname or "").lower()
        for href, text in p.links:
            if (urlparse(href).hostname or "").lower() != base_host:
                continue                    # tashqi platformalarga havolalar qism emas
            n = episode_number(text, href)
            if n and n not in eps:
                eps[n] = EpisodeRef(number=n, title=text[:120], page_url=href)
        for n in sorted(p.data_episodes):                      # <button data-episode="N"> (ONShort qism tugmalari havolasiz)
            eps.setdefault(n, EpisodeRef(number=n, title=f"Episode {n}", page_url=final))
        for n, page_url, vid_url in json_episodes(p):          # HTML ichiga yozilgan JSON (JavaScript bajarilmaydi)
            if page_url and (urlparse(page_url).hostname or "").lower() not in HOSTS:
                page_url = ""
            e = eps.setdefault(n, EpisodeRef(number=n))
            e.page_url, e.video_url = e.page_url or page_url, e.video_url or vid_url
        rng = declared_range(p)
        if rng:                                  # "Episodes 1–50": havolasiz qismlar ham ro'yxatga olinadi (video manbasi kutiladi)
            added = [n for n in range(rng[0], rng[1] + 1) if n not in eps]
            for n in added:
                eps[n] = EpisodeRef(number=n)
            if added:
                info.notes.append(f"{rng[0]}–{rng[1]} diapazondagi {len(added)} ta qism havolasiz — «Video manbasi kutilmoqda» holatida.")
        for v in p.videos:                  # sahifadagi ochiq video: raqami fayl nomida bo'lsa o'sha qismga; raqamsiz bo'lsa faqat 1 qismli sahifada
            n = medialinks.episode_of(v)
            if n:
                e = eps.setdefault(n, EpisodeRef(number=n))
                e.video_url = e.video_url or v
            elif len(eps) <= 1:
                e = eps.setdefault(1, EpisodeRef(number=1, title=title))
                e.video_url = e.video_url or v
        info.episodes = [eps[k] for k in sorted(eps)]
        if not info.episodes:
            info.notes.append("Sahifada qismlar ro'yxati topilmadi: u JavaScript orqali keyin yuklanadigan bo'lishi mumkin "
                              "(JavaScript bajarilmaydi) yoki havolalar «Episode N»/«N-qism»/«N» ko'rinishida emas.")
        if not any(e.video_url or e.page_url for e in info.episodes):
            info.notes.append("Sahifa ochiq video manbasini bermaydi: ONShort — katalog, video asosan boshqa platformalarda. "
                              "Faqat nom/poster/tavsif/qismlar ro'yxati olinadi.")
        return info

    GATED_MARK = (b"data-player-ticket", b"onshort-player/v1", b"X-ONShort-Ticket")
    GATED_REASON = ("Video manbasi kutilmoqda: sahifada ochiq video fayl yo'q. ONShort pleyeri qismni sessiyaga bog'langan "
                    "(ticket/token) va muddati tugaydigan oqim sifatida beradi — Dubzo bunday himoyalangan oqimni olmaydi. "
                    "Qismni o'zingiz yuklab botga yuboring yoki ruxsat etilgan to'g'ridan-to'g'ri .mp4 havola bering: "
                    "/import <mp4-havola> only <N> sid=<serial>")
    PLAIN_REASON = ("Video manbasi kutilmoqda: sahifada <video>/<source>/data-src da ochiq video fayl (.mp4/.webm/.mov) "
                    "topilmadi (login, token, HLS yoki DRM bo'lishi mumkin). Himoya aylanib o'tilmaydi.")

    def __init__(self):
        self._cache: dict[str, tuple[float, object, bool, int]] = {}
        self.probe = None                       # test uchun almashtiriladi; None = netsafe.probe
        self.render = None                      # None = sozlamaga qarab Playwright (bo'lsa)
        self.last_scan: dict[str, object] = {}  # page_url -> medialinks.Scan (admin diagnostikasi uchun)

    def _renderer(self):
        if self.render is not None:
            return self.render
        try:
            import config as cfg
            if (cfg.get("onshort_render") or "1").lower() in ("0", "off", "false", "no"):
                return None
        except Exception:  # noqa: BLE001
            pass
        from . import render
        return render.render_page if render.available() else None

    async def _scan(self, page_url: str, fetch):
        import time
        hit = self._cache.get(page_url)
        if hit and time.time() - hit[0] <= 120:       # 50 qism uchun bir sahifa 50 marta yuklanmaydi/tekshirilmaydi
            return hit[1], hit[2], hit[3]
        final, body, _ = await fetch(page_url)
        if (urlparse(final).hostname or "").lower() not in HOSTS:
            raise NoOpenSource("Video manbasi kutilmoqda: sahifa boshqa domenga yo'naltirildi — rad etildi")
        p = parse(body, final)
        probe = self.probe
        if probe is None:
            import netsafe
            probe = netsafe.probe
        sc = await medialinks.scan_page(final, body, probe=probe, render=self._renderer())
        gated = any(m in body for m in self.GATED_MARK) or bool(sc.blocked())
        total = max(1, len(p.data_episodes))
        self._cache[page_url] = (time.time(), sc, gated, total)
        self.last_scan[page_url] = sc
        return sc, gated, total

    async def find_video(self, ep: EpisodeRef, fetch) -> str:
        """Ochiq, TEKSHIRILGAN video fayl bo'lsagina qaytaradi. Faqat rasm topilsa ImageOnly; aks holda NoOpenSource."""
        if ep.video_url and medialinks.kind_by_ext(ep.video_url) != "image":
            return ep.video_url
        if not ep.page_url:
            raise NoOpenSource("Video manbasi kutilmoqda: bu qism uchun sahifa havolasi ham, video havolasi ham yo'q")
        sc, gated, total = await self._scan(ep.page_url, fetch)
        link = medialinks.pick_video(sc, ep.number, total)
        if link:
            return link.url
        # rasm faqat SHU qismga tegishli bo'lsa (fayl nomi/data-episode) yoki sahifa bitta qismli bo'lsa — boshqa qismlarga tegmaydi
        imgs = [l for l in sc.images() if l.episode == ep.number or (l.episode is None and total <= 1)]
        imgs.sort(key=lambda l: "/wp-content/" not in l.url)
        if imgs:
            raise ImageOnly(f"Faqat rasm topildi (video emas): {imgs[0].ext or 'rasm'} — cover bo'lishi mumkin. "
                            + (self.GATED_REASON if gated else self.PLAIN_REASON), imgs[0].url)
        raise NoOpenSource((self.GATED_REASON if gated else self.PLAIN_REASON) + " [" + sc.summary() + "]")


register(OnShort())
