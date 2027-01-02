"""19.12: #wunschliste (channel/wishlist.py) — розбір побажань, команди, пінги. Без мережі."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in (ROOT, os.path.join(ROOT, "research"), os.path.join(ROOT, "channel")):
    sys.path.insert(0, _d)
import deal_channel as dc  # noqa: E402
import shortage_watch as sw  # noqa: E402
import wishlist as wl  # noqa: E402

NOW = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc)
NAMES = [e[0] for e in dc.models(sw.WATCH)]


def msg(text, uid="1", mid="100", bot=False):
    return {"id": mid, "type": 0, "content": text, "author": {"id": uid, "bot": bot}}


class ParseTest(unittest.TestCase):
    def test_model_and_price(self):
        self.assertEqual(wl.parse("Suche RTX 4070 bis 400 €", NAMES), ("RTX 4070", 400))
        self.assertEqual(wl.parse("rtx 4070 super max 550", NAMES), ("RTX 4070 Super", 550))
        self.assertEqual(wl.parse("Steam Deck OLED bis 450", NAMES), ("Steam Deck OLED", 450))
        self.assertEqual(wl.parse("Steam Deck 512GB 300€", NAMES), ("Steam Deck LCD", 300))
        self.assertEqual(wl.parse("PS5 Pro unter 1.200 €", NAMES), ("PS5 Pro", 1200))

    def test_model_numbers_are_not_prices(self):
        self.assertEqual(wl.parse("RTX 4070 für meinen PC", NAMES), ("RTX 4070", None))   # «4070» — не ціна
        self.assertEqual(wl.parse("Samsung 990 Pro 2TB", NAMES), ("Samsung 990 Pro 2TB", None))

    def test_unknown(self):
        self.assertEqual(wl.parse("iPhone 15 bis 500", NAMES), (None, None))

    def test_all_names_are_scanned_models(self):
        self.assertIn("RTX 4070", NAMES)
        self.assertFalse([n for n in NAMES if "DDR" in n or "RAM" in n])   # оперативки в каналі немає


class HandleTest(unittest.TestCase):
    def test_add_list_update_stop(self):
        st = {}
        self.assertIn("Notiert", wl.handle(st, msg("RTX 4070 bis 400"), NAMES, NOW))
        self.assertIn("Notiert", wl.handle(st, msg("RTX 4070 bis 380", mid="101"), NAMES, NOW))   # та сама модель — оновили
        self.assertEqual([w["max"] for w in st["wishes"].values()], [380])
        self.assertIn("RTX 4070", wl.handle(st, msg("liste", mid="102"), NAMES, NOW))
        self.assertIn("gelöscht", wl.handle(st, msg("stopp", mid="103"), NAMES, NOW))
        self.assertEqual(st["wishes"], {})

    def test_ignores_bots_and_others_wishes_kept(self):
        st = {}
        self.assertIsNone(wl.handle(st, msg("RTX 4070", bot=True), NAMES, NOW))
        wl.handle(st, msg("RTX 4070", uid="2"), NAMES, NOW)
        wl.handle(st, msg("stopp", uid="1", mid="9"), NAMES, NOW)
        self.assertEqual(len(st["wishes"]), 1)                                        # чужі не чіпаємо

    def test_unknown_recorded_and_limit(self):
        st = {}
        self.assertIn("noch", wl.handle(st, msg("iPhone 15"), NAMES, NOW))
        self.assertEqual(st["wish_unknown"][0]["text"], "iPhone 15")
        for i, n in enumerate(NAMES[:wl.MAX_PER_USER]):
            wl.handle(st, msg(n, mid=str(200 + i)), NAMES, NOW)
        self.assertIn("schon", wl.handle(st, msg(NAMES[wl.MAX_PER_USER], mid="300"), NAMES, NOW))

    def test_expire(self):
        st = {}
        wl.handle(st, msg("RTX 4070"), NAMES, NOW - timedelta(days=61))
        wl.expire(st, NOW)
        self.assertEqual(st["wishes"], {})


class NotifyTest(unittest.TestCase):
    def test_matches_price_and_once(self):
        st = {}
        wl.handle(st, msg("RTX 4070 bis 400", uid="1"), NAMES, NOW)
        wl.handle(st, msg("RTX 4070", uid="2", mid="2"), NAMES, NOW)
        wl.handle(st, msg("RTX 3080 bis 900", uid="3", mid="3"), NAMES, NOW)
        self.assertEqual(wl.matches(st, "RTX 4070", 450, "i1"), ["2"])                # 450 > 400 — першому ні
        self.assertEqual(wl.matches(st, "RTX 4070", 390, "i2"), ["1", "2"])
        self.assertEqual(wl.matches(st, "RTX 4070", 390, "i2"), [])                    # про той самий лот — один раз
        t = wl.ping_text(["1", "2"], "RTX 4070", 390, "https://www.ebay.de/itm/1")
        self.assertIn("<@1> <@2>", t)
        self.assertIn("390 €", t)

    def test_notify_without_token_sends_nothing(self):
        st = {"wish_ch": "5"}
        wl.handle(st, msg("RTX 4070"), NAMES, NOW)
        with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": ""}), mock.patch.object(wl, "send") as s:
            self.assertEqual(wl.notify(st, "RTX 4070", 390, "u", "i"), 1)
            s.assert_not_called()

    def test_published_deal_carries_name_and_cost(self):
        st = {"ch_queue": {"i1": {"name": "RTX 4070", "at": NOW.isoformat(), "disc": 0.2, "url": "u", "text": "t",
                                  "lst": {"price": 380.0, "ship": 6.5}}}}
        self.assertEqual(dc.publish_due(st, NOW, lambda t, k: 7), "i1")
        self.assertEqual((st["ch_posted"]["i1"]["name"], st["ch_posted"]["i1"]["cost"]), ("RTX 4070", 386.5))


class RoundTest(unittest.TestCase):
    def test_reads_new_messages_and_replies(self):
        st = {"wish_ch": "5", "wish_intro": "1"}
        calls = []

        def fake(method, path, **kw):
            calls.append((method, path, kw))
            if method == "GET":
                return [msg("RTX 4070 bis 400", mid="11"), msg("hallo", uid="2", mid="10")]
            return {"id": "99"}
        with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "x"}), mock.patch.object(wl, "_req", side_effect=fake):
            self.assertEqual(wl.round_(st, NAMES, NOW), 2)
        self.assertEqual(st["wish_last"], "11")
        posts = [c for c in calls if c[0] == "POST"]
        self.assertEqual(posts[0][2]["json"]["message_reference"]["message_id"], "10")   # старіше — першим
        self.assertEqual(posts[1][2]["json"]["allowed_mentions"]["parse"], [])            # без @everyone


def chat_msg(mid, uid, text, hours_ago=1, bot=False):
    t = (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z")
    return {"id": str(mid), "content": text, "timestamp": t, "author": {"id": uid, "username": f"u{uid}", "bot": bot}}


class DigestTest(unittest.TestCase):
    def test_open_questions(self):
        msgs = [chat_msg(1, "a", "Lohnt sich die 4070?", 3), chat_msg(2, "b", "ja klar", 2),     # відповіли
                chat_msg(3, "c", "Wann kommen PS5 Deals?", 1), chat_msg(4, "bot", "x?", 0.5, bot=True),   # бот — не відповідь
                chat_msg(0, "owner", "Fragen?", 5), chat_msg(0, "d", "Alt?", 30)]
        self.assertEqual([m["id"] for m in wl.open_questions(msgs, "owner", NOW)], ["3"])

    def test_text(self):
        st = {"dg_members": 4, "ch_posted": {"i": {"at": NOW.isoformat(), "gone": True}}}
        wl.handle(st, msg("RTX 4070 bis 400"), NAMES, NOW)
        wl.handle(st, msg("iPhone 15", mid="2"), NAMES, NOW)
        t = wl.digest_text(st, NOW, 6, [chat_msg(3, "c", "Wann PS5?")], "g", "c")
        for s in ("Учасників: 6 (+2)", "нових 1, усього 1", "RTX 4070", "«iPhone 15»", "Угод за добу: 1, розібрали 1",
                  "Wann PS5?", "discord.com/channels/g/c/3"):
            self.assertIn(s, t)
        self.assertEqual(st["dg_members"], 6)

    def test_due_once_a_day_after_21(self):
        st = {"mod_ch": "m", "guild": "g", "chat_ch": "c"}
        evening = datetime(2026, 12, 19, 20, 30, tzinfo=timezone.utc)   # 21:30 у Берліні
        with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "x"}), \
                mock.patch.object(wl, "_req", return_value={}), mock.patch.object(wl, "send", return_value="1") as s:
            self.assertFalse(wl.digest_due(st, NOW))                       # 13:00 — рано
            self.assertTrue(wl.digest_due(st, evening))
            self.assertFalse(wl.digest_due(st, evening + timedelta(minutes=5)))   # уже було сьогодні
        self.assertEqual(s.call_count, 1)


if __name__ == "__main__":
    unittest.main()
