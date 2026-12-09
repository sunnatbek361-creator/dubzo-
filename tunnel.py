"""Mini App uchun avtomatik HTTPS tunnel (cloudflared / SSH fallback)."""
import asyncio
import atexit
import logging
import os
import re
import shutil
from contextlib import suppress
from pathlib import Path

import aiohttp
from aiogram import Bot
from aiogram.types import MenuButtonDefault, MenuButtonWebApp, WebAppInfo

import config as cfg

_CF_URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.trycloudflare\.com")
_SSH_URL_RE = re.compile(r"https://[a-zA-Z0-9.-]+\.(?:lhr\.life|localhost\.run|serveo\.net|serveousercontent\.com)")

_task: asyncio.Task | None = None
_proc: asyncio.subprocess.Process | None = None
_state: dict[str, str | bool] = {
    "active": False,
    "url": "",
    "provider": "",
    "error": "",
}


def status() -> dict[str, str | bool]:
    """Joriy avto-tunnel holatini qaytaradi."""
    return dict(_state)


def _find_bin(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    prefix = os.environ.get("PREFIX", "")
    for cand in (
        Path(prefix) / "bin" / name if prefix else None,
        Path.home() / ".local" / "bin" / name,
        Path("/usr/local/bin") / name,
        Path("/usr/bin") / name,
    ):
        if cand and cand.is_file() and os.access(cand, os.X_OK):
            return str(cand)
    return None


def _providers(port: int) -> list[tuple[str, list[str], re.Pattern[str]]]:
    out: list[tuple[str, list[str], re.Pattern[str]]] = []
    cf = _find_bin("cloudflared")
    if cf:
        out.append((
            "cloudflared",
            [cf, "tunnel", "--no-autoupdate", "--protocol", "http2", "--url", f"http://127.0.0.1:{port}"],
            _CF_URL_RE,
        ))
    ssh = _find_bin("ssh")
    if ssh:
        out.append((
            "localhost.run",
            [
                ssh, "-o", "StrictHostKeyChecking=no", "-o", "UserKnownHostsFile=/dev/null",
                "-o", "ServerAliveInterval=30", "-o", "ExitOnForwardFailure=yes",
                "-T", "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run",
            ],
            _SSH_URL_RE,
        ))
    return out


async def _wait_dns_and_http(url: str, timeout_s: float = 20.0) -> bool:
    """Android DNS manfiy keshini buzmaslik uchun avval 1.1.1.1 DoH orqali hostni tekshiradi."""
    host = url.split("://", 1)[1].split("/", 1)[0]
    deadline = asyncio.get_running_loop().time() + timeout_s
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as s:
        while asyncio.get_running_loop().time() < deadline:
            try:
                async with s.get(
                    f"https://1.1.1.1/dns-query?name={host}&type=A",
                    headers={"Accept": "application/dns-json"},
                ) as r:
                    if r.status == 200:
                        data = await r.json(content_type=None)
                        if data.get("Answer"):
                            break
            except Exception:
                pass
            await asyncio.sleep(1.5)
        else:
            await asyncio.sleep(3.0)

        while asyncio.get_running_loop().time() < deadline:
            try:
                async with s.get(f"{url}/api/config") as r:
                    if r.status == 200:
                        return True
            except Exception:
                pass
            await asyncio.sleep(1.5)
    return False


async def _set_menu(bot: Bot | None, url: str):
    if not bot:
        return
    try:
        if url:
            await bot.set_chat_menu_button(
                menu_button=MenuButtonWebApp(text="Dubzo", web_app=WebAppInfo(url=url))
            )
        elif not cfg.manual_webapp_url():
            await bot.set_chat_menu_button(menu_button=MenuButtonDefault())
    except Exception:
        logging.warning("Menu button yangilanmadi", exc_info=True)


async def _kill_proc():
    global _proc
    p = _proc
    _proc = None
    if p is None or p.returncode is not None:
        return
    with suppress(ProcessLookupError):
        p.terminate()
    try:
        await asyncio.wait_for(p.wait(), timeout=4)
    except asyncio.TimeoutError:
        with suppress(ProcessLookupError):
            p.kill()
        with suppress(Exception):
            await p.wait()


def _cleanup_sync():
    if _proc is not None and _proc.returncode is None:
        with suppress(ProcessLookupError):
            _proc.terminate()


atexit.register(_cleanup_sync)


async def _run_provider(bot: Bot | None, name: str, cmd: list[str], pat: re.Pattern[str]) -> bool:
    """Bitta tunnel provayderini ishga tushiradi; URL topilmasa False, tugasa True/False qaytaradi."""
    global _proc
    _state.update({"active": False, "provider": name, "error": ""})
    _proc = await asyncio.create_subprocess_exec(
        *cmd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    url = ""
    registered = name != "cloudflared"
    ready_event = asyncio.Event()

    async def read_logs():
        nonlocal url, registered
        assert _proc and _proc.stdout
        while True:
            raw = await _proc.stdout.readline()
            if not raw:
                break
            line = raw.decode("utf-8", errors="replace").strip()
            if not url:
                m = pat.search(line)
                if m:
                    url = m.group(0)
                    if registered:
                        ready_event.set()
            if not registered and "Registered tunnel connection" in line:
                registered = True
                if url:
                    ready_event.set()

    reader = asyncio.create_task(read_logs())
    try:
        try:
            await asyncio.wait_for(ready_event.wait(), timeout=25)
        except asyncio.TimeoutError:
            if not url:
                _state["error"] = f"{name}: tunnel URL olinmadi (timeout)"
                return False

        if not await _wait_dns_and_http(url, timeout_s=22.0):
            _state["error"] = f"{name}: {url} tashqi tarmoqdan javob bermadi"
            return False

        cfg.set_auto_webapp_url(url)
        _state.update({"active": True, "url": url, "provider": name, "error": ""})
        logging.info("Mini App avto-tunnel (%s): %s", name, url)
        await _set_menu(bot, url)

        await _proc.wait()
        return True
    finally:
        cfg.set_auto_webapp_url("")
        _state["active"] = False
        _state["url"] = ""
        await _kill_proc()
        reader.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await reader


async def _loop(bot: Bot | None, port: int):
    backoff = 3
    while True:
        if cfg.manual_webapp_url() or (cfg.get("auto_tunnel") or "1").lower() in ("0", "off", "false"):
            _state.update({"active": False, "url": "", "provider": "", "error": ""})
            return

        provs = _providers(port)
        if not provs:
            _state.update({
                "active": False,
                "url": "",
                "provider": "",
                "error": "cloudflared yoki ssh topilmadi (Termux: pkg install cloudflared)",
            })
            logging.warning("Mini App avto-tunnel: cloudflared/ssh topilmadi")
            return

        had_session = False
        for name, cmd, pat in provs:
            if cfg.manual_webapp_url():
                return
            try:
                ok = await _run_provider(bot, name, cmd, pat)
                if ok:
                    had_session = True
                    break
            except asyncio.CancelledError:
                raise
            except Exception as e:
                _state["error"] = f"{name}: {type(e).__name__}: {e}"
                logging.warning("Tunnel (%s) xatosi: %s", name, e)

        backoff = 3 if had_session else min(backoff * 2, 30)
        await asyncio.sleep(backoff)


async def ensure_running(bot: Bot | None, port: int):
    """Agar qo'lda URL berilmagan bo'lsa, fon rejimida avto-tunnelni ishga tushiradi."""
    global _task
    if cfg.manual_webapp_url() or (cfg.get("auto_tunnel") or "1").lower() in ("0", "off", "false"):
        return
    if _task and not _task.done():
        return
    _task = asyncio.create_task(_loop(bot, port))


async def stop(bot: Bot | None = None):
    """Avto-tunnelni to'xtatadi."""
    global _task
    t = _task
    _task = None
    if t and not t.done():
        t.cancel()
        with suppress(asyncio.CancelledError, Exception):
            await t
    await _kill_proc()
    cfg.set_auto_webapp_url("")
    _state.update({"active": False, "url": "", "provider": "", "error": ""})
    if bot and cfg.manual_webapp_url():
        await _set_menu(bot, cfg.manual_webapp_url())


async def restart(bot: Bot | None, port: int, wait_s: float = 20.0) -> str:
    """Tunnelni qayta ishga tushiradi va yangi URL tayyor bo'lguncha kutadi."""
    await stop(bot=None)
    await ensure_running(bot, port)
    deadline = asyncio.get_running_loop().time() + wait_s
    while asyncio.get_running_loop().time() < deadline:
        if cfg.auto_webapp_url():
            return cfg.auto_webapp_url()
        if _state.get("error") and (not _task or _task.done()):
            break
        await asyncio.sleep(0.5)
    return cfg.auto_webapp_url()
