"""onshort.net sahifasi: serial nomi, poster, tavsif, janr va qismlar ro'yxati.

MUHIM (halollik): ONShort boshqa platformalardagi serialni YIG'UVCHI katalog. Sahifada ochiq (login/to'lovsiz)
to'g'ridan-to'g'ri video fayl bo'lmasa, video olinmaydi va sabab aniq aytiladi — himoyani aylanib o'tish yo'q.
Sahifa tuzilmasi haqiqiy saytda sinab ko'rilmagan: ajratish umumiy (og:/JSON-LD/<video>/havola nomlari) usullarga asoslangan.
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from . import Adapter, EpisodeRef, SourceError, SourceInfo, register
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
        for v in p.videos:                  # serial sahifasining o'zida ochiq video bo'lsa — 1-qism sifatida
            eps.setdefault(1, EpisodeRef(number=1, title=title)).video_url = v
        info.episodes = [eps[k] for k in sorted(eps)]
        if not info.episodes:
            info.notes.append("Sahifada qismlar ro'yxati topilmadi: u JavaScript orqali keyin yuklanadigan bo'lishi mumkin "
                              "(JavaScript bajarilmaydi) yoki havolalar «Episode N»/«N-qism»/«N» ko'rinishida emas.")
        if not any(e.video_url or e.page_url for e in info.episodes):
            info.notes.append("Sahifa ochiq video manbasini bermaydi: ONShort — katalog, video asosan boshqa platformalarda. "
                              "Faqat nom/poster/tavsif/qismlar ro'yxati olinadi.")
        return info

    async def find_video(self, ep: EpisodeRef, fetch) -> str:
        if ep.video_url:
            return ep.video_url
        if not ep.page_url:
            return ""
        final, body, _ = await fetch(ep.page_url)
        if (urlparse(final).hostname or "").lower() not in HOSTS:
            return ""
        p = parse(body, final)
        return p.videos[0] if p.videos else ""


register(OnShort())
