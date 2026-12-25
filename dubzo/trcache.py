"""Tarjima keshi (bazada): bir xil kirish (bo'lak + kontekst + xulosa + prompt) qayta tarjima qilinmaydi; xato bilan to'xtagan ishni
qayta urinishda tayyor bo'laklar API'ga bormaydi. 30 kundan eski yozuvlar o'chiriladi. Kalit/ovoz ma'lumoti saqlanmaydi — faqat matn."""
from __future__ import annotations

import json
import time

import db

TTL = 30 * 86400
_ready = False


def _init():
    global _ready
    if _ready and db._conn is not None:        # noqa: SLF001
        return
    db._x("CREATE TABLE IF NOT EXISTS tr_cache(k TEXT PRIMARY KEY, payload TEXT, created INTEGER)")
    _ready = True


class DbCache:
    def get(self, key: str):
        _init()
        r = db._x("SELECT payload, created FROM tr_cache WHERE k=?", (key,), "one")
        if not r or time.time() - (r["created"] or 0) > TTL:
            return None
        try:
            return json.loads(r["payload"])
        except ValueError:
            return None

    def put(self, key: str, value) -> None:
        _init()
        db._x("INSERT OR REPLACE INTO tr_cache(k,payload,created) VALUES(?,?,?)", (key, json.dumps(value, ensure_ascii=False), int(time.time())))


def purge() -> int:
    _init()
    return db._x("DELETE FROM tr_cache WHERE created<?", (int(time.time()) - TTL,), "rowcount")
