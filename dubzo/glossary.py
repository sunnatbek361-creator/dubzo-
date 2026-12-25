"""Serial bo'yicha doimiy lug'at (ismlar, joy nomlari, atamalar) — v6.7.
Har qism o'z 'brief'ida lug'at yaratadi; bu modul uni serial doirasida saqlaydi va keyingi qismlarga beradi, shunda ism imlosi
qismdan qismga o'zgarmaydi. Eski yozuv ustun (birinchi aniqlangan imlo saqlanadi); admin `/gloss` bilan o'zgartira oladi."""
from __future__ import annotations

import contextvars
import re

import db

CAP = 200
scope_var: contextvars.ContextVar[str] = contextvars.ContextVar("glossary_scope", default="")


def _key(s: str) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def merge(old: list[dict], new: list[dict], cap: int = CAP) -> list[dict]:
    """old yozuvlari ustun (bir xil `src` bo'lsa o'zi qoladi); yangi `src` lar qo'shiladi. Noto'g'ri shakldagilar tashlanadi."""
    out, seen = [], set()
    for g in list(old or []) + list(new or []):
        if not isinstance(g, dict):
            continue
        src, uz = str(g.get("src") or "").strip(), str(g.get("uz") or "").strip()
        if not src or not uz or len(src) > 80 or len(uz) > 80 or _key(src) in seen:
            continue
        seen.add(_key(src))
        out.append({"src": src, "uz": uz})
    return out[:cap]


def _init():
    db._x("CREATE TABLE IF NOT EXISTS series_glossary(scope TEXT, src_key TEXT, src TEXT, uz TEXT, locked INTEGER DEFAULT 0, "
          "created INTEGER, PRIMARY KEY(scope, src_key))")


class Store:
    def __init__(self, scope: str):
        self.scope = scope
        _init()

    def load(self) -> list[dict]:
        return [{"src": r["src"], "uz": r["uz"]} for r in
                db._x("SELECT src, uz FROM series_glossary WHERE scope=? ORDER BY locked DESC, created, rowid", (self.scope,), "all")]

    def save(self, entries: list[dict]) -> int:
        import time
        n = 0
        for g in merge(self.load(), entries):
            if db._x("INSERT OR IGNORE INTO series_glossary(scope,src_key,src,uz,created) VALUES(?,?,?,?,?)",
                     (self.scope, _key(g["src"]), g["src"], g["uz"], int(time.time())), "rowcount"):
                n += 1
        return n


def store_for_scope(scope: str | None = None) -> Store | None:
    s = scope if scope is not None else scope_var.get()
    return Store(s) if s and s.startswith("series:") else None


def set_term(scope: str, src: str, uz: str) -> None:
    """Admin: atamani qo'lda belgilash (qulflangan: avtomatik o'zgarmaydi)."""
    import time
    _init()
    db._x("INSERT INTO series_glossary(scope,src_key,src,uz,locked,created) VALUES(?,?,?,?,1,?) "
          "ON CONFLICT(scope,src_key) DO UPDATE SET uz=excluded.uz, locked=1", (scope, _key(src), src.strip()[:80], uz.strip()[:80], int(time.time())))


def delete_term(scope: str, src: str) -> bool:
    _init()
    return bool(db._x("DELETE FROM series_glossary WHERE scope=? AND src_key=?", (scope, _key(src)), "rowcount"))
