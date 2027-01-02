"""20.12: ролі з пінгами й нагадування про bump (channel/discord_extras.py). Без мережі."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in (ROOT, os.path.join(ROOT, "research"), os.path.join(ROOT, "channel")):
    sys.path.insert(0, _d)
import deal_channel as dc  # noqa: E402
import discord_extras as dx  # noqa: E402
import shortage_watch as sw  # noqa: E402

NOW = datetime(2026, 12, 20, 13, 0, tzinfo=timezone.utc)   # 14:00 у Берліні


def disboard(hours_ago, text="Bump erfolgreich!"):
    t = (NOW - timedelta(hours=hours_ago)).isoformat().replace("+00:00", "Z")
    return {"author": {"username": "DISBOARD", "bot": True}, "timestamp": t, "content": "",
            "embeds": [{"description": f"<@1> {text}"}]}


class RolesTest(unittest.TestCase):
    def test_every_model_but_dyson_has_a_role(self):
        names = [e[0] for e in dc.models(sw.WATCH)]
        self.assertEqual([n for n in names if not dx.role_of(n)], ["Dyson V15"])
        self.assertEqual(dx.role_of("RTX 4070"), "Grafikkarten")
        self.assertEqual(dx.role_of("Steam Deck OLED"), "Handhelds")
        self.assertEqual(dx.role_of("PS5 Pro"), "Konsolen")
        self.assertEqual(dx.role_of("MacBook Air M1"), "Apple")

    def test_ping_only_when_role_exists(self):
        st = {"guild": "g"}
        calls = []

        def fake(method, path, **kw):
            calls.append((method, path, kw))
            return [{"name": "Konsolen", "id": "77"}, {"name": "Admin", "id": "1"}] if method == "GET" else {"id": "9"}
        with mock.patch.object(dx.wishlist, "_req", side_effect=fake):
            self.assertTrue(dx.ping_deal(st, "ch", "PS5 Pro", 640.0, NOW))
            self.assertFalse(dx.ping_deal(st, "ch", "RTX 4070", 400.0, NOW))       # ролі Grafikkarten ще немає
        post = [c for c in calls if c[0] == "POST"][0]
        self.assertEqual(post[2]["json"]["content"], "🔔 <@&77> PS5 Pro für 640 €")
        self.assertEqual(post[2]["json"]["allowed_mentions"], {"parse": [], "roles": ["77"]})   # без @everyone
        self.assertEqual(sum(1 for c in calls if c[0] == "GET"), 1)                    # ролі закешовано


class BumpTest(unittest.TestCase):
    def test_last_bump(self):
        self.assertIsNone(dx.last_bump([disboard(1, "Bitte warte noch 30 Minuten")]))
        t = dx.last_bump([disboard(3), disboard(1), {"author": {"username": "x"}, "timestamp": "2026-12-20T12:00:00Z"}])
        self.assertEqual(t, NOW - timedelta(hours=1))

    def test_due(self):
        b = NOW - timedelta(hours=2, minutes=1)
        self.assertFalse(dx.bump_due({}, NOW, NOW - timedelta(minutes=90)))          # ще кулдаун
        st = {}
        self.assertTrue(dx.bump_due(st, NOW, b))
        st["dx_bump_reminded"] = NOW.isoformat()
        self.assertFalse(dx.bump_due(st, NOW + timedelta(hours=3), b))                # про цей цикл уже нагадали
        self.assertTrue(dx.bump_due(st, NOW + timedelta(hours=6), b))                 # пропустили — ще раз через 6 год
        self.assertTrue(dx.bump_due(st, NOW + timedelta(hours=3), NOW + timedelta(minutes=30)))   # новий bump — новий цикл
        self.assertFalse(dx.bump_due({}, datetime(2026, 12, 20, 23, 0, tzinfo=timezone.utc), b))  # уночі мовчить
        self.assertFalse(dx.bump_due({"dx_bump_reminded": NOW.isoformat()}, NOW + timedelta(hours=5), None))
        self.assertTrue(dx.bump_due({"dx_bump_reminded": NOW.isoformat()}, NOW + timedelta(hours=6), None))

    def test_round_pings_owner_once(self):
        st = {"mod_ch": "m", "chat_ch": "c", "guild": "g", "dx_owner": "42"}
        posts = []

        def fake(method, path, **kw):
            if method == "POST":
                posts.append(kw["json"])
                return {"id": "1"}
            return [disboard(3)]
        with mock.patch.object(dx.wishlist, "_req", side_effect=fake):
            self.assertTrue(dx.bump_round(st, NOW))
            self.assertFalse(dx.bump_round(st, NOW + timedelta(minutes=10)))
        self.assertEqual(len(posts), 1)
        self.assertIn("<@42>", posts[0]["content"])
        self.assertIn("</bump:", posts[0]["content"])
        self.assertEqual(posts[0]["allowed_mentions"], {"parse": [], "users": ["42"]})


if __name__ == "__main__":
    unittest.main()
