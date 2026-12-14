"""14.12: публічний канал RAM-знижок (research/deal_channel.py) — відбір, текст, черга, «weg», ціни дня. Без мережі."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "research"))
import deal_channel as dc  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def lst(**k):
    base = dict(id="v1|1|0", title="Corsair Vengeance DDR5 32GB (2x16GB) 6000 CL36", price=360.0, ship=6.99, url="https://www.ebay.de/itm/1",
                created="2026-12-14T11:50:00.000Z", offer=True, cond="3000", seller="s", fb=120, pct=100.0, country="DE", group=False)
    base.update(k)
    return base


def ev(**k):
    base = dict(verdict="SKIP", type="DDR5 UDIMM 32 ГБ (2×16) кіт · фірмовий · від 6000 МГц", total=32, median_sale=431, quick_sale=396,
                buy_cost=366.99, pickup=False)
    base.update(k)
    return base


class CandidateTest(unittest.TestCase):
    def test_window_and_rules(self):
        self.assertAlmostEqual(dc.candidate(ev(), lst()), 0.149, places=3)               # 367 з 431 — на 15% дешевше
        self.assertIsNone(dc.candidate(ev(buy_cost=400), lst()))                       # лише на 7% — не угода
        self.assertIsNone(dc.candidate(ev(buy_cost=150), lst()))                       # третина ринку — схоже на шахрая
        self.assertIsNone(dc.candidate(ev(verdict="BUY"), lst()))                      # наше — у канал ніколи
        self.assertIsNone(dc.candidate(ev(verdict="NEGOTIATE"), lst()))
        self.assertIsNone(dc.candidate(ev(), lst(fb=2)))                               # новий продавець
        self.assertIsNone(dc.candidate(ev(), lst(ship=None)))                          # лише самовивіз
        self.assertIsNone(dc.candidate(ev(pickup=True), lst()))
        cons = ev(); cons.pop("total")
        self.assertIsNone(dc.candidate(cons, lst()))                                    # консолі — ні (немає «total»)

    def test_german_text(self):
        self.assertEqual(dc.german_type("DDR5 UDIMM 32 ГБ (2×16) кіт · фірмовий"), "DDR5 Desktop 32 GB (2×16) Kit")
        self.assertEqual(dc.german_type("DDR4 SO-DIMM 32 ГБ (одна планка)"), "DDR4 Laptop (SO-DIMM) 32 GB (1 Riegel)")
        t = dc.post_text(ev(), lst(), 0.149)
        self.assertIn("<b>367 €</b> inkl. Versand (360 € + 6,99 € Versand)", t)
        self.assertIn("~431 € → <b>15 % günstiger</b>", t)
        self.assertIn("Preisvorschlag möglich", t)
        self.assertNotRegex(t, "[А-Яа-яІіЇїЄє]")                                       # жодної кирилиці в публічному пості


class QueueTest(unittest.TestCase):
    def test_best_first_gap_and_daily_limit(self):
        st, sent = {}, []
        send = lambda text, kb: (sent.append(text), len(sent))[1]   # noqa: E731
        dc.enqueue(st, lst(id="a"), ev(), 0.12, NOW)
        dc.enqueue(st, lst(id="b"), ev(), 0.20, NOW)
        self.assertEqual(dc.publish_due(st, NOW, send), "b")                            # найбільша знижка першою
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(minutes=10), send))      # пауза
        self.assertEqual(dc.publish_due(st, NOW + timedelta(minutes=30), send), "a")
        dc.enqueue(st, lst(id="b"), ev(), 0.20, NOW)                                    # уже опубліковано — не вдруге
        self.assertNotIn("b", st["ch_queue"])
        dc.enqueue(st, lst(id="c"), ev(), 0.3, NOW)
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(minutes=60), send, check=lambda i, e: False))   # не пройшов перевірку
        self.assertEqual(len(sent), 2)
        dc.enqueue(st, lst(id="d"), ev(), 0.3, NOW)
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(hours=3), send))           # у черзі > 2 год — застаріло
        st2 = {"ch_posted": {str(i): {"m": i, "at": NOW.isoformat(), "text": ""} for i in range(dc.PER_DAY)}}
        dc.enqueue(st2, lst(id="e"), ev(), 0.3, NOW)
        self.assertIsNone(dc.publish_due(st2, NOW, send))                               # ліміт на день


class GoneTest(unittest.TestCase):
    def test_marks_gone_once(self):
        st = {"ch_posted": {"a": {"m": 5, "at": NOW.isoformat(), "text": "POST", "created": "2026-12-14T11:50:00.000Z"},
                            "b": {"m": 6, "at": NOW.isoformat(), "text": "POST2"}}}
        edits = []
        n = dc.update_gone(st, NOW + timedelta(minutes=27), lambda ids: {"b": True}, lambda m, t: edits.append((m, t)))
        self.assertEqual(n, 1)
        self.assertEqual(edits[0][0], 5)
        self.assertTrue(edits[0][1].startswith("✅ <b>Weg nach ~37 Min</b>"))
        self.assertTrue(edits[0][1].endswith("POST"))
        self.assertEqual(dc.update_gone(st, NOW + timedelta(minutes=40), lambda ids: {"b": True}, lambda m, t: edits.append(m)), 0)

    def test_api_error_does_not_mark(self):
        st = {"ch_posted": {"a": {"m": 5, "at": NOW.isoformat(), "text": "P"}}}

        def boom(ids):
            raise RuntimeError("x")
        self.assertEqual(dc.update_gone(st, NOW, boom, lambda m, t: None), 0)
        self.assertNotIn("gone", st["ch_posted"]["a"])


class MarketTest(unittest.TestCase):
    def test_daily_once_after_8(self):
        prices = {"types": {"ddr5|udimm|0|32|2": {"p25": 360, "med": 408, "hist": [["2026-12-06", 372], ["2026-12-13", 372]]},
                            "ddr4|udimm|0|32|2": {"p25": 150, "med": 170}}}
        st, sent = {}, []
        send = lambda text, kb: (sent.append(text), len(sent))[1]   # noqa: E731
        self.assertFalse(dc.market_due(st, datetime(2026, 12, 14, 6, 0, tzinfo=timezone.utc), prices, send))   # 7:00 Берлін
        self.assertTrue(dc.market_due(st, NOW, prices, send))
        self.assertFalse(dc.market_due(st, NOW + timedelta(hours=2), prices, send))    # раз на день
        self.assertIn("DDR5 Desktop 32 GB (2×16): <b>360–408 €</b> ↘️", sent[0])
        self.assertIn("DDR4 Desktop 32 GB (2×16): <b>150–170 €</b>", sent[0])

    def test_intro_once_and_pinned(self):
        st, sent, pins = {}, [], []
        send = lambda text, kb: (sent.append(text), 42)[1]   # noqa: E731
        self.assertTrue(dc.intro_due(st, send, pins.append))
        self.assertFalse(dc.intro_due(st, send, pins.append))
        self.assertEqual((len(sent), pins), (1, [42]))


if __name__ == "__main__":
    unittest.main()
