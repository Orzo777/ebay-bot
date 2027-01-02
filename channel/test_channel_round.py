"""02.01: канал відокремлено від сторожа оперативки — коло каналу працює, а зламаний канал нікого не валить. Без мережі."""
import os
import re
import sys
import unittest
from datetime import datetime, timezone
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in (ROOT, os.path.join(ROOT, "research"), os.path.join(ROOT, "channel")):
    sys.path.insert(0, _d)
import channel_round as cr  # noqa: E402
import deal_channel as dc  # noqa: E402
import ebay_watch as ew  # noqa: E402
import health  # noqa: E402

NOW = datetime(2027, 1, 2, 12, 0, tzinfo=timezone.utc)


class SplitTest(unittest.TestCase):
    def test_everything_taken_from_watcher_exists(self):
        src = open(cr.__file__, encoding="utf-8").read()
        for n in set(re.findall(r"\bew\.(\w+)", src)):
            self.assertTrue(hasattr(ew, n), n)
        self.assertTrue(os.path.exists(cr.PRICES))

    def run_round(self, state):
        resp = mock.Mock(status_code=200, content=b"{}", json=lambda: {"ok": True, "result": {"message_id": 5}}, text="")
        client = mock.Mock(_headers=lambda: {})
        env = {"DISCORD_WEBHOOK_DE": "", "DISCORD_WEBHOOK_INFO": "", "DISCORD_BOT_TOKEN": ""}
        item = {"itemId": "v1|9|0", "title": "MSI GeForce RTX 4070 Ventus", "price": {"value": "500", "currency": "EUR"}}
        with mock.patch.dict(os.environ, env), mock.patch("requests.get", return_value=resp), \
                mock.patch("requests.post", return_value=resp), mock.patch("requests.request", return_value=resp), \
                mock.patch.object(dc, "fetch_quota", return_value=(4900, "2027-01-03T07:00:00.000Z")), \
                mock.patch.object(dc, "ref_price", return_value=700.0), mock.patch.object(dc, "subs_due"), \
                mock.patch("main._request_with_backoff", return_value={"itemSummaries": [item]}) as search:
            ew.channel_round(client, state, NOW, "@x")
        return search

    def test_whole_round_runs_through_watcher(self):
        st = {}
        calls = ew.CALLS["n"]
        self.assertTrue(self.run_round(st).called)
        self.assertIn("v1|9|0", st["ch_seen"])
        self.assertGreater(ew.CALLS["n"], calls)   # запити каналу рахує той самий лічильник, що й оперативка

    def test_broken_channel_does_not_touch_ram(self):
        with mock.patch.object(ew, "CHANNEL_DIR", "/nope"), mock.patch.dict(sys.modules, {"deal_channel": None}):
            self.assertIsNone(ew.channel_mod("deal_channel"))
            self.assertIsNone(ew.channel_chat())          # канал вимкнено, сторож іде далі
            self.assertEqual(health.channel_line({}, NOW), "")   # звіт без рядка каналу
        self.assertEqual(ew.channel_chat(), "@techsnipe_de")


if __name__ == "__main__":
    unittest.main()
