"""Playwright orqali sahifani JavaScript bilan to'liq ochish (ixtiyoriy; o'rnatilmagan bo'lsa aniq xabar beradi).

Xavfsizlik: yangi bo'sh kontekst (cookie/sessiya yo'q), storage saqlanmaydi, service worker bloklangan, har bir so'rov SSRF
tekshiruvidan o'tadi, pleyerning ticket/token endpointlari (/wp-json/, /relay/) BEKOR qilinadi — ular chaqirilmaydi va
ularning javobi/cookie'si o'qilmaydi. Hech narsa bosilmaydi, login/CAPTCHA aylanib o'tilmaydi. Faqat ko'rinadigan media
URL'lar ro'yxati (sarlavhasiz) qaytariladi.
"""
from __future__ import annotations

import asyncio
import logging

import netsafe
from . import SourceError
from .medialinks import GATED_PATH

log = logging.getLogger("render")


def available() -> bool:
    try:
        import playwright.async_api  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


async def render_page(url: str, *, wait_s: float = 20.0) -> tuple[str, list[str]]:
    """(rendered_html, [media/image so'rovlari URL'lari]). Playwright yo'q/brauzer yo'q bo'lsa SourceError."""
    try:
        from playwright.async_api import async_playwright
    except Exception:  # noqa: BLE001
        raise SourceError("Playwright o'rnatilmagan (pip install playwright && playwright install chromium)")
    url = netsafe.check_url(url)
    seen: list[str] = []
    try:
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(args=["--no-sandbox"])
            try:
                ctx = await browser.new_context(service_workers="block", accept_downloads=False)

                async def guard(route):
                    u = route.request.url
                    try:
                        if any(p in u.lower() for p in GATED_PATH):
                            return await route.abort()
                        netsafe.check_url(u)
                    except Exception:  # noqa: BLE001
                        return await route.abort()
                    if route.request.resource_type in ("media", "image"):
                        seen.append(u)
                    await route.continue_()

                await ctx.route("**/*", guard)
                page = await ctx.new_page()
                await page.goto(url, wait_until="domcontentloaded", timeout=int(wait_s * 1000))
                try:
                    await page.wait_for_load_state("networkidle", timeout=int(wait_s * 1000))
                except Exception:  # noqa: BLE001
                    pass
                await asyncio.sleep(0.5)
                html = await page.content()
            finally:
                await browser.close()
    except SourceError:
        raise
    except Exception as e:  # noqa: BLE001
        raise SourceError(f"Playwright ishlamadi: {type(e).__name__}: {str(e)[:150]}")
    return html, seen
