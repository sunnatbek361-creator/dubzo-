"""Majburiy obuna mantiqi: SOXTA bot (get_chat_member) bilan. aiogram o'rnatilmagan -> middleware/handler qismi BU YERDA sinalmaydi (BLOCKED)."""
import asyncio
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = ":memory:"
os.environ["BOT_TOKEN"] = "1:x"
import db  # noqa: E402
import forcesub as fs  # noqa: E402


class M:
    def __init__(self, status, is_member=False):
        self.status, self.is_member = status, is_member


class FakeBot:
    def __init__(self, table):
        self.table, self.calls = table, []       # table: {(chat, uid): status | Exception | "hang"}

    async def get_chat_member(self, chat, uid):
        self.calls.append((chat, uid))
        v = self.table.get((chat, uid), self.table.get((chat, "*"), "left"))
        if v == "hang":
            await asyncio.sleep(30)
        if isinstance(v, Exception):
            raise v
        if isinstance(v, tuple):
            return M(*v)
        return M(v)


def run(c):
    return asyncio.run(c)


class T(unittest.TestCase):
    def setUp(self):
        fs._init()
        db._x("DELETE FROM required_channels")
        fs._invalidate()
        fs.LAST_ERRORS.clear()
        fs.set_enabled(True)
        self.a = fs.add_channel("@kanala", "Kanal A")
        self.b = fs.add_channel("-1001234567890", "Kanal B", "https://t.me/+abcdef")

    def test_all_channels_required(self):
        bot = FakeBot({("@kanala", 7): "member", (-1001234567890, 7): "left"})
        self.assertEqual([c["title"] for c in run(fs.missing(bot, 7))], ["Kanal B"])
        bot = FakeBot({("@kanala", 7): "member", (-1001234567890, 7): "administrator"})
        fs._invalidate()
        self.assertEqual(run(fs.missing(bot, 7)), [])

    def test_statuses(self):
        for st, member, expect_missing in (("creator", False, 0), ("administrator", False, 0), ("member", False, 0), ("left", False, 1),
                                           ("kicked", False, 1), (("restricted", True), None, 0), (("restricted", False), None, 1)):
            fs._invalidate()
            tbl = {("@kanala", 1): st if not isinstance(st, tuple) else st, (-1001234567890, 1): "member"}
            if isinstance(st, str):
                tbl[("@kanala", 1)] = (st, member)
            self.assertEqual(len(run(fs.missing(FakeBot(tbl), 1))), expect_missing, st)

    def test_switch_off_and_pause_channel(self):
        bot = FakeBot({})
        self.assertEqual(len(run(fs.missing(bot, 5))), 2)
        fs.toggle_channel(self.b, False)                                   # vaqtincha o'chirildi
        self.assertEqual([c["title"] for c in run(fs.missing(FakeBot({}), 5))], ["Kanal A"])
        fs.set_enabled(False)                                              # butun tizim o'chiq
        bot2 = FakeBot({})
        self.assertEqual(run(fs.missing(bot2, 5)), [])
        self.assertEqual(bot2.calls, [])                                   # o'chiq bo'lsa Telegram API chaqirilmaydi

    def test_telegram_errors_fail_open_and_are_recorded(self):
        class Bad(Exception):
            pass
        bot = FakeBot({("@kanala", 9): Bad("Bad Request: chat not found"),
                       (-1001234567890, 9): Bad("Bad Request: not enough rights to get chat member")})
        self.assertEqual(run(fs.missing(bot, 9)), [])                      # xato foydalanuvchini bloklamaydi
        self.assertIn("topilmadi", fs.LAST_ERRORS["@kanala"][1])
        self.assertIn("ADMIN", fs.LAST_ERRORS["-1001234567890"][1])

    def test_timeout_does_not_block_and_is_parallel(self):
        old = fs.TIMEOUT
        fs.TIMEOUT = 0.2
        try:
            bot = FakeBot({("@kanala", 3): "hang", (-1001234567890, 3): "hang"})
            t0 = time.monotonic()
            self.assertEqual(run(fs.missing(bot, 3)), [])
            self.assertLess(time.monotonic() - t0, 0.6)                    # ketma-ket bo'lsa 0.4+; parallel ~0.2
        finally:
            fs.TIMEOUT = old

    def test_positive_cached_negative_rechecked_on_fresh(self):
        bot = FakeBot({("@kanala", 4): "member", (-1001234567890, 4): "member"})
        run(fs.missing(bot, 4))
        n = len(bot.calls)
        run(fs.missing(bot, 4))
        self.assertEqual(len(bot.calls), n)                                # a'zo bo'lganlar keshdan — API chaqirilmadi
        bot.table[("@kanala", 4)] = "left"
        run(fs.missing(bot, 4))
        self.assertEqual(len(bot.calls), n)                                # kesh hali amal qiladi
        miss = run(fs.missing(bot, 4, fresh=True))                         # "Obunani tekshirish" keshni chetlab o'tadi
        self.assertEqual([c["title"] for c in miss], ["Kanal A"])
        bot.table[("@kanala", 4)] = "member"
        self.assertEqual(run(fs.missing(bot, 4, fresh=True)), [])          # obuna bo'ldi -> darrov ruxsat

    def test_prompt_buttons(self):
        text, rows = fs.prompt(fs.channels())
        self.assertEqual(rows[-1], [("✅ Obunani tekshirish", "", "fsub:check")])
        self.assertEqual([r[0][1] for r in rows[:-1]], ["https://t.me/kanala", "https://t.me/+abcdef"])
        self.assertIn("Kanal A", text)

    def test_validation(self):
        self.assertEqual(fs.parse_chat("https://t.me/abcde"), ("@abcde", "@abcde"))
        self.assertEqual(fs.parse_chat("-1001234567890")[1], -1001234567890)
        for bad in ("abc", "123", "@a", "-5", "http://evil"):
            with self.assertRaises(ValueError):
                fs.parse_chat(bad)
        with self.assertRaises(ValueError):
            fs.add_channel("@kanala", "dup")
        with self.assertRaises(ValueError):
            fs.add_channel("-1009999999999", "private-no-link")           # yopiq kanal: havola shart
        with self.assertRaises(ValueError):
            fs.add_channel("@zzzzz", "x", "http://phish")
        self.assertTrue(fs.remove_channel(self.a))
        self.assertEqual([c["title"] for c in fs.channels()], ["Kanal B"])

    def test_many_channels_parallel_single_roundtrip_each(self):
        for i in range(10):
            fs.add_channel(f"@many{i:02d}x", f"M{i}")
        bot = FakeBot({})
        miss = run(fs.missing(bot, 11))
        self.assertEqual(len(miss), 12)
        self.assertEqual(len(bot.calls), 12)


if __name__ == "__main__":
    unittest.main()
