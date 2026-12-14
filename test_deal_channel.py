"""14.12: публічний канал «Technik-Deals» (research/deal_channel.py) — без RAM, відбір, текст, черга, «weg». Без мережі."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "research"))
import deal_channel as dc  # noqa: E402
import shortage_watch as sw  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
GPU = next(e for e in sw.WATCH if e[0] == "RTX 4070")


def lst(**k):
    base = dict(id="v1|1|0", title="MSI GeForce RTX 4070 Ventus 2X 12GB", price=580.0, ship=6.99, url="https://www.ebay.de/itm/1",
                created="2026-12-14T11:50:00.000Z", offer=True, cond="3000", seller="s", fb=120, pct=100.0, country="DE", group=False)
    base.update(k)
    return base


class ModelsTest(unittest.TestCase):
    def test_never_ram_but_consoles_ok(self):
        names = [e[0] for e in dc.models(sw.WATCH)]
        self.assertIn("RTX 4070", names)
        self.assertIn("Xbox Series S", names)                                           # консолі можна (користувач 14.12)
        self.assertFalse([n for n in names if "RAM" in n or "DDR" in n])
        self.assertIsNone(dc.candidate(GPU, lst(title="RTX 4070 PC mit 32GB DDR5 RAM"), 745))   # згадка RAM у назві — ні

    def test_ref_price(self):
        hist = {"RTX 4070": [["2026-12-09", 745, 807, 18]], "Thin": [["2026-12-09", 100, 110, 4]], "Old": [["2026-11-01", 100, 110, 40]]}
        self.assertEqual(dc.ref_price(hist, "RTX 4070", NOW), 745.0)
        self.assertIsNone(dc.ref_price(hist, "Thin", NOW))                              # < 10 оголошень — ненадійно
        self.assertIsNone(dc.ref_price(hist, "Old", NOW))                               # замір старший за 14 днів
        self.assertIsNone(dc.ref_price(hist, "Nope", NOW))


class CandidateTest(unittest.TestCase):
    def test_window_and_rules(self):
        self.assertAlmostEqual(dc.candidate(GPU, lst(), 745), 0.212, places=3)         # 587 з 745 — на 21% дешевше
        self.assertIsNone(dc.candidate(GPU, lst(price=700), 745))                       # лише на 5% — не угода
        self.assertIsNone(dc.candidate(GPU, lst(price=250), 745))                       # третина ринку — схоже на шахрая
        self.assertIsNone(dc.candidate(GPU, lst(fb=2), 745))                            # новий продавець
        self.assertIsNone(dc.candidate(GPU, lst(ship=None), 745))                       # лише самовивіз
        self.assertIsNone(dc.candidate(GPU, lst(title="RTX 4070 Super 12GB"), 745))   # інша модель (виключення)
        self.assertIsNone(dc.candidate(GPU, lst(title="RTX 4070 defekt"), 745))
        self.assertIsNone(dc.candidate(GPU, lst(), None))                               # немає бази цін

    def test_german_text(self):
        t = dc.post_text("RTX 4070", lst(), 745, 0.212)
        self.assertIn("<b>587 €</b> inkl. Versand (580 € + 6,99 € Versand)", t)
        self.assertIn("RTX 4070 gebraucht sonst meist ab ~745 € → <b>21 % günstiger</b>", t)
        self.assertIn("Preisvorschlag möglich", t)
        self.assertNotRegex(t, "[А-Яа-яІіЇїЄє]")                                       # жодної кирилиці в публічному пості

    def test_fresh_and_rotation(self):
        self.assertTrue(dc.fresh(lst(), NOW))
        self.assertFalse(dc.fresh(lst(created="2026-12-13T11:50:00.000Z"), NOW))
        st, ms = {}, [("a",), ("b",)]
        self.assertEqual([dc.next_model(st, ms)[0] for _ in range(3)], ["a", "b", "a"])


class QueueTest(unittest.TestCase):
    def test_best_first_gap_and_daily_limit(self):
        st, sent = {}, []
        send = lambda text, kb: (sent.append(text), len(sent))[1]   # noqa: E731
        dc.enqueue(st, lst(id="a"), "RTX 4070", 745, 0.12, NOW)
        dc.enqueue(st, lst(id="b"), "RTX 4070", 745, 0.20, NOW)
        self.assertEqual(dc.publish_due(st, NOW, send), "b")                            # найбільша знижка першою
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(minutes=10), send))      # пауза
        self.assertEqual(dc.publish_due(st, NOW + timedelta(minutes=30), send), "a")
        dc.enqueue(st, lst(id="b"), "RTX 4070", 745, 0.20, NOW)                         # уже опубліковано — не вдруге
        self.assertNotIn("b", st["ch_queue"])
        dc.enqueue(st, lst(id="c"), "RTX 4070", 745, 0.3, NOW)
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(minutes=60), send, check=lambda i, e: False))   # не пройшов перевірку
        self.assertEqual(len(sent), 2)
        dc.enqueue(st, lst(id="d"), "RTX 4070", 745, 0.3, NOW)
        self.assertIsNone(dc.publish_due(st, NOW + timedelta(hours=3), send))           # у черзі > 2 год — застаріло
        st2 = {"ch_posted": {str(i): {"m": i, "at": NOW.isoformat(), "text": ""} for i in range(dc.PER_DAY)}}
        dc.enqueue(st2, lst(id="e"), "RTX 4070", 745, 0.3, NOW)
        self.assertIsNone(dc.publish_due(st2, NOW, send))                               # ліміт за добу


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

    def test_intro_once_and_pinned(self):
        st, sent, pins = {}, [], []
        send = lambda text, kb: (sent.append(text), 42)[1]   # noqa: E731
        self.assertTrue(dc.intro_due(st, send, pins.append))
        self.assertFalse(dc.intro_due(st, send, pins.append))
        self.assertEqual((len(sent), pins), (1, [42]))
        self.assertIn("Konsolen", sent[0])
        self.assertNotIn("Arbeitsspeicher", sent[0])


if __name__ == "__main__":
    unittest.main()
