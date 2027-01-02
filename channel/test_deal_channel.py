"""14.12: публічний канал «Technik-Deals» (channel/deal_channel.py) — без RAM, відбір, текст, черга, «weg». Без мережі."""
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
for _d in (ROOT, os.path.join(ROOT, "research"), os.path.join(ROOT, "channel")):
    sys.path.insert(0, _d)
import deal_channel as dc  # noqa: E402
import shortage_watch as sw  # noqa: E402

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
GPU = next(e for e in sw.WATCH if e[0] == "RTX 4070")


def lst(**k):
    base = dict(id="v1|1|0", title="MSI GeForce RTX 4070 Ventus 2X 12GB", price=580.0, ship=6.99, url="https://www.ebay.de/itm/1",
                created="2026-12-14T11:50:00.000Z", offer=True, cond="3000", seller="s", fb=120, pct=100.0, country="DE", group=False,
                cats=["Grafik-/Videokarten", "Computer, Tablets & Netzwerk"])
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
    def test_marks_gone_once_and_rarely(self):
        st = {"ch_posted": {"a": {"m": 5, "at": NOW.isoformat(), "text": "POST", "created": "2026-12-14T11:50:00.000Z"},
                            "b": {"m": 6, "at": NOW.isoformat(), "text": "POST2"}}}
        edits, asked = [], []
        fetch = lambda i: (asked.append(i), i == "b")[1]   # noqa: E731
        edit = lambda p, t: edits.append((p["m"], t))   # noqa: E731
        self.assertEqual(dc.update_gone(st, NOW + timedelta(minutes=27), fetch, edit), 1)
        self.assertEqual(edits[0][0], 5)
        self.assertTrue(edits[0][1].startswith("✅ <b>Weg nach ~37 Min</b>"))
        self.assertTrue(edits[0][1].endswith("POST"))
        self.assertEqual(dc.update_gone(st, NOW + timedelta(minutes=40), fetch, edit), 0)
        self.assertEqual(asked, ["a", "b"])                                             # «b» — наступна перевірка через 30 хв, не щокола
        dc.update_gone(st, NOW + timedelta(minutes=58), fetch, edit)
        self.assertEqual(asked, ["a", "b", "b"])

    def test_unknown_is_not_gone(self):
        st = {"ch_posted": {"a": {"m": 5, "at": NOW.isoformat(), "text": "P"}}}
        self.assertEqual(dc.update_gone(st, NOW, lambda i: None, lambda p, t: None), 0)
        self.assertNotIn("gone", st["ch_posted"]["a"])

    def test_intro_once_and_pinned(self):
        st, sent, pins = {}, [], []
        send = lambda text, kb: (sent.append(text), 42)[1]   # noqa: E731
        self.assertTrue(dc.intro_due(st, send, pins.append))
        self.assertFalse(dc.intro_due(st, send, pins.append))
        self.assertEqual((len(sent), pins), (1, [42]))
        self.assertIn("Konsolen", sent[0])
        self.assertNotIn("Arbeitsspeicher", sent[0])

    def test_intro_link_change_edits_pinned_once(self):
        st, calls = {"ch_intro": 7}, []
        fail = lambda mid, text: calls.append(mid) or {"ok": False, "description": "Too Many Requests"}
        good = lambda mid, text: calls.append((mid, dc.DISCORD in text)) or {"ok": True}
        dc.intro_due(st, None, None, fail)
        self.assertNotIn("ch_intro_link", st)          # не вийшло -> спробуємо ще
        dc.intro_due(st, None, None, good)
        dc.intro_due(st, None, None, good)
        self.assertEqual(calls, [7, (7, True)])        # після успіху більше не чіпаємо

    def test_changed_offer_is_not_live(self):
        """23.12: Xbox Series S за 350 € стала аукціоном, а пост 3 доби висів як жива угода."""
        self.assertTrue(dc.auction_only({"buyingOptions": ["AUCTION"]}))
        self.assertFalse(dc.auction_only({"buyingOptions": ["FIXED_PRICE", "BEST_OFFER"]}))
        self.assertFalse(dc.auction_only({}))
        self.assertEqual(dc.total({"price": {"value": "320"}, "shippingOptions": [{"shippingCost": {"value": "6"}}]}), 326.0)
        self.assertIsNone(dc.total({}))
        mk = lambda: {"m": 1, "at": NOW.isoformat(), "text": "T", "cost": 300.0}   # noqa: E731
        st, edits = {"ch_posted": {"auc": mk(), "up": mk(), "same": mk()}}, []

        def fetch(iid):
            return "auction" if iid == "auc" else True
        fetch.total = {"up": 330.0, "same": 306.0}
        self.assertEqual(dc.update_gone(st, NOW + timedelta(hours=72), fetch, lambda p, t: edits.append(t)), 2)   # і після 48 год
        self.assertIn("Auktion", edits[0])
        self.assertIn("Preis", edits[1])
        self.assertNotIn("gone", st["ch_posted"]["same"])
        self.assertNotIn("gone_min", st["ch_posted"]["auc"])                              # не «розібрали»

    def test_stale_deals_checked_again(self):
        text = dc.post_text("Xbox Series S", lst(title="Microsoft Xbox Series S 512GB"), 428, 0.28)
        p = {"m": 1, "at": NOW.isoformat(), "text": text, "v": dc.CHECK_V}
        st = {"ch_posted": {"a": p}}
        self.assertIsNone(dc.to_recheck(st, NOW + timedelta(hours=3)))
        iid, e = dc.to_recheck(st, NOW + timedelta(hours=5))
        self.assertEqual((iid, round(e["age_h"])), ("a", 5))
        p["rc"] = dc.stale_stage(p, NOW + timedelta(hours=5))
        self.assertIsNone(dc.to_recheck(st, NOW + timedelta(hours=20)))
        self.assertIsNotNone(dc.to_recheck(st, NOW + timedelta(hours=25)))
        p["rc"] = dc.stale_stage(p, NOW + timedelta(hours=25))
        self.assertIsNone(dc.to_recheck(st, NOW + timedelta(days=6)))                     # двічі — і досить
        ok = {"is_expected_product": "yes", "complete_and_working": "yes"}
        self.assertIsNone(dc.ai_verdict(dict(ok, suspicious=True, problem_de="")))        # без доказу не прибираємо
        self.assertIn("підозріло", dc.ai_verdict(dict(ok, suspicious=True, problem_de="Nur ein Foto vom Karton")))
        self.assertEqual(dc.stale_prompt(None), "")
        self.assertIn("suspicious", dc.stale_prompt(5))

    def test_stock_line(self):
        t = dc.post_text("RTX 4070", lst(), 745, 0.2)
        self.assertIn("Einzelstück", dc.fix_stock(t, {"estimatedAvailabilities": [{"estimatedAvailableQuantity": 1}]}))
        self.assertIn("8 Stück verfügbar", dc.fix_stock(t, {"estimatedAvailabilities": [{"estimatedAvailableQuantity": 8}]}))


if __name__ == "__main__":
    unittest.main()


class StatsAndContentTest(unittest.TestCase):
    """14.12: статистика для звітів і «плюшки» каналу за розкладом."""

    def test_subs_and_summary(self):
        st = {"ch_subs": [["2026-12-13", 3]]}
        self.assertEqual(dc.subs_due(st, NOW, lambda: 7), 7)
        self.assertIsNone(dc.subs_due(st, NOW + timedelta(hours=1), lambda: 9))         # раз на добу
        st["ch_posted"] = {"a": {"at": NOW.isoformat(), "gone": NOW.isoformat(), "gone_min": 12},
                           "b": {"at": NOW.isoformat(), "gone": NOW.isoformat(), "gone_min": 40},
                           "c": {"at": (NOW - timedelta(days=3)).isoformat()}}
        s = dc.summary(st, NOW)
        self.assertEqual((s["subs"], s["subs_d"], s["posts"], s["gone"], s["gone_med"]), (7, 4, 2, 2, 40))
        self.assertEqual(dc.summary_line(s), "📣 Tech Snipe: підписників 7 (+4 за добу) · постів 2 · розібрали 2 (медіана 40 хв)")
        self.assertIsNone(dc.summary({}, NOW))

    def test_schedule(self):
        hist = {n: [["2026-11-27", 100, 110, 20], ["2026-12-09", 120, 130, 20]] for n in dc.PRICE_MODELS}
        sent, polls = [], []
        send = lambda text, kb: (sent.append(text), len(sent))[1]   # noqa: E731
        poll = lambda q, o: (polls.append(q), 1)[1]   # noqa: E731
        st = {"ch_posted": {"a": {"at": "2026-12-14T09:00:00+00:00", "disc": 0.24, "gone_min": 12}}}
        mon = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)                          # пн 11:00 Берлін
        self.assertEqual(dc.extra_due(st, mon, hist, send, poll), "prices")
        self.assertIn("RTX 4070: ab ~<b>120 €</b> ↗️ +20 %", sent[-1])
        self.assertIsNone(dc.extra_due(st, mon, hist, send, poll))                          # раз на день
        eve = datetime(2026, 12, 14, 19, 30, tzinfo=timezone.utc)                           # 20:30
        self.assertEqual(dc.extra_due(st, eve, hist, send, poll), "recap")
        self.assertIn("schnellste nach <b>12 Min</b>", sent[-1])
        fri = datetime(2026, 12, 18, 17, 30, tzinfo=timezone.utc)
        self.assertEqual(dc.extra_due(st, fri, hist, send, poll), "scam")                   # нічого не відсіяно → порада
        self.assertTrue(sent[-1].startswith("💡 <b>Kauf-Tipp"))
        dc.block(st, fri, "Sony PS5 Pro NEU OVP", 390, 1316, "neues Konto ohne Bewertungen")
        st["ch_extra"]["scam"] = ""
        dc.extra_due(st, fri, hist, send, poll)
        self.assertIn("„Sony PS5 Pro NEU OVP“ für <b>390 €</b> – üblich ab ~1.316 €", sent[-1])
        sun = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(dc.extra_due(st, sun, hist, send, poll), "poll")
        for t in sent:
            self.assertNotRegex(t, "[А-Яа-яІіЇїЄє]")                                       # публічне — лише німецькою

    def test_why_de(self):
        self.assertEqual(dc.why_de(["в описі просить переказ / PayPal Freunde"]), "Zahlung außerhalb von eBay verlangt")
        self.assertEqual(dc.why_de(["новий акаунт без відгуків і ціна нижче 75% ринку"]), "neues Konto ohne Bewertungen")


class QuotaAndDiscordTest(unittest.TestCase):
    """15.12: ліміт eBay спільний — канал не забирає запити в основного бота; дзеркало в Discord."""

    def test_quota_guard(self):
        reset = "2026-12-15T08:00:00.000Z"
        self.assertTrue(dc.quota_ok(3730, reset, NOW))                                   # 20 год до скидання — треба 2 100
        self.assertFalse(dc.quota_ok(2000, reset, NOW))
        self.assertTrue(dc.quota_ok(600, reset, datetime(2026, 12, 15, 6, 0, tzinfo=timezone.utc)))
        self.assertFalse(dc.quota_ok(None, None, NOW))                                   # не знаємо — не шукаємо

    def test_discord_payload(self):
        t = dc.post_text("RTX 4070", lst(), 745, 0.212)
        e = dc.discord_payload(t, "deal", "https://www.ebay.de/itm/1", "https://i.ebayimg.com/x.jpg")["embeds"][0]
        self.assertEqual((e["title"], e["url"]), ("🔥 MSI GeForce RTX 4070 Ventus 2X 12GB", "https://www.ebay.de/itm/1"))
        self.assertIn("**587 €** inkl. Versand", e["description"])
        self.assertIn("[Zum Angebot auf eBay](https://www.ebay.de/itm/1)", e["description"])
        self.assertNotIn("<b>", e["description"])

    def test_switch_non_oled(self):
        sw_e = next(e for e in sw.WATCH if e[0] == "Switch OLED")
        self.assertFalse(dc.title_ok("Switch OLED", "Nintendo Switch 1st Gen - Non-OLED - Gebraucht"))
        self.assertTrue(dc.title_ok(sw_e[0], "Nintendo Switch OLED-Modell HEG-001 64GB"))

    def test_backfill_live_only_once(self):
        mk = lambda h, **k: dict({"at": (NOW - timedelta(hours=h)).isoformat(), "text": "T", "url": "u"}, **k)   # noqa: E731
        st = {"ch_posted": {"old": mk(60), "a": mk(5), "b": mk(2), "gone": mk(1, gone="x"), "done": mk(1, d="1"), "failed": mk(1, d="")}}
        self.assertEqual([p["at"] for p in dc.backfill(st, NOW)], [st["ch_posted"]["a"]["at"], st["ch_posted"]["b"]["at"]])

    def test_spoiler_escape_and_cleanup(self):
        t = dc.post_text("PS5 Pro", lst(title="PLAYSTATION 5 PRO mit CONTROLLER || SEHR GUT ||"), 1316, 0.16)
        e = dc.discord_payload(t, "deal", "u")["embeds"][0]
        self.assertNotIn("||", e["title"])
        self.assertIn("SEHR GUT", e["title"])
        self.assertIn("**587 €**", e["description"])                                      # наше виділення лишилось
        bad = dc.post_text("Xbox Series S", lst(title="Microsoft Xbox Series S , 1 TB , weiß mit 7 CoD Spiele & Kinekt"), 428, 0.43)
        good = dc.post_text("Xbox Series S", lst(title="Microsoft Xbox Series S 512GB"), 428, 0.28)
        st = {"ch_posted": {"x": {"text": bad}, "y": {"text": good}, "z": {"text": dc.gone_text({"at": NOW.isoformat(), "text": good}, NOW)}}}
        self.assertEqual(dc.outdated(st), ["x"])


class FullCheckTest(unittest.TestCase):
    """15.12: перед постом — уся перевірка, як для RAM (наявність, характеристики, опис, продавець, фото через Gemini)."""

    def run_check(self, name="Xbox Series S", title="Microsoft Xbox Series S 512GB Weiß", desc="Funktioniert einwandfrei, privat.",
                  aspects=None, status="IN_STOCK", ai="yes", http=200, feedback=(), score=120):
        import ebay_watch as ew
        import photo_check
        from unittest import mock
        item = {"itemId": "v1|1|0", "title": title, "description": desc, "price": {"value": "320", "currency": "EUR"},
                "seller": {"username": "s", "feedbackScore": score, "feedbackPercentage": "100"}, "image": {"imageUrl": "http://x/s-l500.jpg"},
                "shippingOptions": [{"shippingCost": {"value": "6"}}], "itemLocation": {"country": "DE"},
                "categoryPath": "PC- & Videospiele|Konsolen",
                "localizedAspects": [{"name": k, "value": v} for k, v in (aspects or {}).items()],
                "estimatedAvailabilities": [{"estimatedAvailabilityStatus": status}]}
        resp = mock.Mock(status_code=http, json=lambda: item)
        js = None if ai is None else {"is_expected_product": ai, "complete_and_working": "yes", "product_seen": "x"}
        client = mock.Mock(_headers=lambda: {})
        st = {}
        e = {"name": name, "quick": 428, "lst": {"title": title, "price": 320.0, "ship": 6.0, "fb": 120, "seller": "s"}}
        with mock.patch("requests.get", return_value=resp), mock.patch.object(ew, "seller_feedback", return_value=None if feedback is None else list(feedback)), \
                mock.patch.object(photo_check, "_download", return_value=b"jpg"), mock.patch.object(photo_check, "ask_gemini", return_value=js):
            import channel_round
            return channel_round.check(ew, client, "v1|1|0", e, st)

    def test_all_gates(self):
        self.assertIs(self.run_check(), True)
        self.assertIs(self.run_check(status="OUT_OF_STOCK"), False)                       # PlayStation Portal 15.12 — вже проданий
        self.assertIs(self.run_check(http=404), False)
        self.assertIs(self.run_check(aspects={"Plattform": "Microsoft Xbox One S"}), False)   # характеристики — інша консоль
        self.assertIs(self.run_check(aspects={"Plattform": "Microsoft Xbox Series X|S"}), True)
        self.assertIs(self.run_check(desc="Nur Bastler, geht nicht an, defekt"), False)
        self.assertIs(self.run_check(ai="no"), False)                                     # на фото інше
        self.assertIs(self.run_check(ai="unsure"), False)
        self.assertIsNone(self.run_check(ai=None))                                        # Gemini не відповів — не публікуємо, чекаємо
        self.assertIsNone(self.run_check(http=500))
        self.assertIs(self.run_check(feedback=None), True)                                # відгуки не відкрились, але продавець великий
        self.assertIsNone(self.run_check(feedback=None, score=11))                        # малий — чекаємо, не публікуємо
        self.assertIs(self.run_check(feedback=[dict(type="negative", text="ohne Funktion", price=None)], score=301), False)

    def test_models_in(self):
        self.assertEqual(dc.models_in("NVIDIA GeForce RTX 4060 Ti"), {"gpu": {"rtx4060ti"}})
        self.assertIsNone(dc.aspect_conflict("PS5 Pro", {"Plattform": "Sony PlayStation 5"}))   # продавці так і пишуть
        self.assertIsNotNone(dc.aspect_conflict("RTX 4060", {"Chipsatz/GPU-Modell": "NVIDIA GeForce RTX 4060 Ti"}))

    def test_no_hammering(self):
        """Gemini не відповідає → одна спроба за коло, далі раз на 15 хв, до 4 разів; добова межа запитів."""
        st, calls = {}, []
        dc.enqueue(st, lst(id="a"), "RTX 4070", 745, 0.2, NOW)
        dc.enqueue(st, lst(id="b"), "RTX 4070", 745, 0.3, NOW)
        none = lambda i, e: calls.append(i)   # noqa: E731
        dc.publish_due(st, NOW, lambda t, k: 1, none)
        self.assertEqual(calls, ["b"])
        dc.publish_due(st, NOW + timedelta(minutes=1), lambda t, k: 1, none)
        self.assertEqual(calls, ["b", "a"])
        for m in range(2, 110):
            dc.publish_due(st, NOW + timedelta(minutes=m), lambda t, k: 1, none)
        self.assertEqual((calls.count("a"), calls.count("b")), (4, 4))
        c = {}
        self.assertEqual(sum(dc.ai_allowed(c, NOW) for _ in range(100)), dc.AI_PER_DAY)
        self.assertTrue(dc.ai_allowed(c, NOW + timedelta(days=1)))

    def test_ram_first(self):
        """Користувач 15.12: оперативка завжди вище — канал мовчить, коли Gemini збоїть в основного бота або в каналу."""
        hour = NOW.strftime("%Y-%m-%dT%H")
        self.assertFalse(dc.ai_allowed({"photo_fail_run": 3}, NOW))                   # Gemini в оперативки лежить
        self.assertTrue(dc.ai_allowed({"photo_fail_run": 1, "stats": {hour: {"photo_fail": 1}}}, NOW))   # 20.12: один 503 — ні
        st = {}
        dc.ai_pause(st, NOW)
        self.assertFalse(dc.ai_allowed(st, NOW + timedelta(minutes=19)))
        self.assertTrue(dc.ai_allowed(st, NOW + timedelta(minutes=21)))
        import inspect
        import ebay_watch as ew
        src = inspect.getsource(ew.poll_once)
        self.assertGreater(src.index("channel_round("), src.index("fetch_auctions("))   # канал — після всієї роботи з RAM
        self.assertGreater(src.index("channel_round("), src.index("ka_dispatch_check("))

    def test_ended_listing_is_gone(self):
        """16.12: завершений лот eBay віддає як IN_STOCK — дивимось на itemEndDate; час — коли продали, а не коли перевірили."""
        stock = [{"estimatedAvailabilityStatus": "IN_STOCK"}]
        self.assertIsNone(dc.ended_at({"estimatedAvailabilities": stock}, NOW))
        self.assertIsNone(dc.ended_at({"estimatedAvailabilities": stock, "itemEndDate": "2026-12-20T10:00:00.000Z"}, NOW))
        end = dc.ended_at({"estimatedAvailabilities": stock, "itemEndDate": "2026-12-14T11:58:00.000Z"}, NOW)
        self.assertEqual(end.minute, 58)
        mk = lambda **k: dict({"m": 1, "at": NOW.isoformat(), "text": "T", "created": "2026-12-14T11:30:00.000Z"}, **k)   # noqa: E731
        st, edits = {"ch_posted": {"a": mk(), "old": mk(gone=NOW.isoformat(), gone_min=1440)}}, []
        self.assertEqual(dc.update_gone(st, NOW + timedelta(hours=3), lambda i: end, lambda p, t: edits.append(t)), 1)
        self.assertEqual([t[:25] for t in edits], ["✅ <b>Weg nach ~28 Min</b>"[:25]] * 2)     # і новий, і старий неточний
        dc.update_gone(st, NOW + timedelta(hours=9), lambda i: end, lambda p, t: edits.append(t))
        self.assertEqual(len(edits), 2)


class RealListingsTest(unittest.TestCase):
    """16.12 (користувач: «змоделюй усі можливі ситуації»): справжні назви й описи з прогону 2 006 оголошень eBay.de."""

    BAD = {
        "Xbox Series S": ["Microsoft Elite Series 2 Kabelloser Controller für Xbox Series S/X/One - Blau", "WD BLACK C50 1TB Storage SSD Card for Xbox Series S/X",
                          "Seagate Storage Expansion Card 1 TB für Xbox Series X / Series S – guter Zustand",
                          "POGA Pro Gaming-Koffer/Case mit integriertem Monitor, weiß, für xbox series s",
                          "Microsoft Xbox Series S 512GB Spielkonsole mit Stromkabel – Ohne Controller", "Xbox Series S Konsole mit 512 GB ohne Kabel ohne alles in weiss #B-Ware"],
        "PS5 Pro": ["Sony PlayStation 5 Pro 2 TB SSD Weiß/Schwarz OHNE Controller", "Sony PlayStation 5 Pro Digital Edition – Wie neu (Abholung)",
                    "PS5 Disc Edition + Samsung 980 Pro 1TB SSD"],
        "Switch OLED": ["Nintendo Switch oled, Tablet Only, Wifi doesnt Work", "Nintendo Switch OLED Zubehörpaket Dock  Netzteil HDMI Kabel", "Nintendo Switch OLED Zubehör-Set Weiß – OVP – Ohne Konsole",
                        "Nintendo Switch OLED Konsole * Ersatzgerät * Switch OLED Tablet ohne Zubehör", "Nintendo Switch OLED Weiß 64GB Konsole - rechter Joy-Con geht nicht",
                        "Nintendo Switch OLED Model Pokémon Scarlet & Violet Edition Ohne Das Tablet", "Nintendo Switch OLED Zelda / Nur OLED Tablet ohne Zubehör"],
        "Steam Deck LCD": ["Original Valve Steam Deck Docking Station", "Valve Steam Deck 64 GB Handheld Spielekonsole", "Valve Steam Deck LCD 512 GB mit Dock - R-Taste reagiert nur teilweise",
                           "SK hynix BC901 512GB NVMe M.2 2230 HFS512GEJ3X108N Steam Deck defekt"],
        "ROG Ally": ["Asus ROG Ally Konsole RC71L AMD Ryzen Z1, 16GB 512GB in weiß", "Display für Asus Rog Ally RC71L Z1 Extreme"],
        "Meta Quest 3": ["Meta Quest 3 Elite Strap mit Akku", "Original Meta Quest 3 Ladestation", "Tragetasche für Meta Quest 3 + Elite-Riemen"],
        "RTX 3080": ["EKWB Vector FE RTX 3080 GPU-Wasserblock Schwarz", "GIGABYTE GeForce RTX 3080 GAMING OC WATERFORCE WB 10G"],
        "RTX 3090": ["NVIDIA GeForce RTX NVLink Bridge 4-Slot RTX 3090 Founders Edition OVP SLI"],
        "RTX 4060": ["Gaming PC RTX 4060 Ryzen 5 5600", "ASUS Dual GeForce RTX 4060 Ti EVO OC Edition 8GB"],
        "MacBook Air M1": ["MacBook Air 13\" M1 2020 A2337 8GB 256GB Logicboard Mainboard", "Apple MacBook Air 13,3 Zoll M1 8GB 256GB SSD Silber A2337 headless/screenless",
                           "Apple MacBook Air 13,3 Zoll (256GB SSD, M1, 8GB) Laptop - Silber - ohne Netzteil"],
        "MacBook Air M2": ["ORIGINAL APPLE DISPLAY ASSEMBLY MACBOOK Air 13\" M2 A2681 STARLIGHT", "Apple MacBook Air 13\" M2 2022 A2681 8GB 256GB Teclado Español QWERTY ES"],
        "iPad Air M2": ["Apple Magic Keyboard für 11\" iPad Air (M2) - Dänisch - Schwarz", "Smart Folio für iPad Air 13-inch (M2) - Denim"],
        "DJI Mini 4 Pro": ["DJI Mini 4 Pro Drohne - wie NEU, mit Rechnung", "DJI Mini 4 Pro Kamera-Drohne, Flugbereit mit RC-N2 Fernsteuerung & Tragetasche",
                           "DJI RC 2 Fernsteuerung für Mini 4 Pro Air 3 Air 3S Neo 5,5 FHD Display + Tasche", "DJI Mini 4 Pro Kameradrohne mit RC 2 Fernsteuerung KONTOGEBUNDEN"],
        "GoPro Hero 12": ["USB-C Port für GoPro Hero 12 Black", "Kamera für GoPro Hero 12 Black"],
        "Dyson V15": ["Dyson V15 Grundgehäuse mit Motor", "Dyson Floor Dok freistehende Ladestation mit Netzteil für Dyson V11 (Extra), V15"],
    }
    GOOD = {
        "PS5 Pro": "Sony Playstation 5 Pro 2TB + Controller, alle Kabel, OVP", "Xbox Series S": "Microsoft Xbox Series S 512GB Weiß Heimkonsole mit Kabeln für Xbox Series X|S",
        "Switch OLED": "Nintendo Switch OLED Konsole 64 GB weiß mit OVP, Dock, Joy-Con, Case", "Steam Deck LCD": "Valve Steam Deck 256gb LCD Konsole - Guter zustand",
        "ROG Ally": "ASUS ROG Ally Z1 Extreme 512GB weiß Top-Zustand + 512GB microSD + Case + OVP", "Meta Quest 3": "Meta Quest 3 128GB VR-Headset - Weiß",
        "RTX 3080": "MSI GeForce RTX 3080 GAMING X TRIO 10GB GDDR6X LHR Grafikkarte", "RTX 4060": "Palit GeForce RTX 4060 StormX 8GB GDDR6 PCIe x16 DP HDMI",
        "MacBook Air M1": "Apple MacBook Air 2020 A2337 | M1 | 8GB | 256GB SSD | 13,3 Zoll | macOS", "iPad Air M2": "Apple iPad Air 11 Zoll M2 - 256 GB - Wi-Fi - Space Grau",
        "DJI Mini 4 Pro": "DJI Mini 4 Pro Drohne mit RC2 Fernsteuerung und Tasche", "Dyson V15": "Dyson V15 Detect Absolute Kabelloser Stabstaubsauger, Gelb/Nickel"}

    def test_titles(self):
        for name, ts in self.BAD.items():
            for t in ts:
                self.assertFalse(dc.title_ok(name, t), f"{name}: {t}")
        for name, t in self.GOOD.items():
            self.assertTrue(dc.title_ok(name, t), f"{name}: {t}")

    def test_bundle_with_accessories_is_fine(self):
        self.assertTrue(dc.title_ok("Switch OLED", "Nintendo Switch Oled 64GB Schwarz – Neon Rot/Blau Mit Zubehörpaket"))
        self.assertTrue(dc.title_ok("Xbox Series S", "Microsoft Xbox Series S 512 GB Weiß – Top Zustand, OVP + Zubehörpaket"))

    def test_every_model_has_category(self):
        for e in dc.models(sw.WATCH):
            self.assertIn(e[0], dc.CATS)
        self.assertTrue(dc.cat_ok("RTX 3080", ["Grafik-/Videokarten", "Computer"]))
        self.assertFalse(dc.cat_ok("RTX 3080", ["Wasserkühlung", "Computer"]))
        self.assertFalse(dc.cat_ok("MacBook Air M1", ["Mainboards"]))
        self.assertFalse(dc.cat_ok("PS5 Pro", []))

    def test_descriptions(self):
        bad = [("Switch OLED", "Es ist keine Docking Station , kein Netzteil , kein Original-Zubehör enthalten"), ("Switch OLED", "jedoch hat das Display haarrisse."),
               ("Switch OLED", "voll funktionsfähig Ohne Kabel, nur die Konsole"), ("Meta Quest 3", "Auf den Linsen sind Kratzer vorhanden."),
               ("Steam Deck LCD", "Leider hat der Akku gelitten (63% Battery Health)"),
               ("Steam Deck LCD", "Die Rückseite müsste mit einem nicht originalen Teil ausgetauscht werden"), ("RTX 3090", "Die Karte erreicht bis zu 105°C bei der Hotspot"),
               ("MacBook Air M1", "Mangel: Netzteil nicht im Lieferumfang"), ("Xbox Series S", "Verkauf ohne Controller, ohne Spiele"),
               ("MacBook Air M2", "Bei etwa 4–6 Tasten ist nach längerer Nichtbenutzung beim ersten Drücken gelegentlich"), ("PS5 Pro", "Konsole geht nicht mehr an, Laufwerk defekt")]
        for n, t in bad:
            self.assertIsNotNone(dc.text_trap(n, t), t)
        good = [("Xbox Series S", "Kein Stick-Drift, keine Pixelfehler, Controller funktioniert einwandfrei"), ("PS5 Pro", "PS5 Pro (2 TB, ohne Disc-Laufwerk) DualSense-Controller Alle Kabel"),
                ("RTX 3060 12GB", "Lieferumfang: Grafikkarte (ohne Zubehör)."), ("MacBook Air M1", "Die Aktivierungssperre ist deaktiviert"),
                ("iPad Air M2", "Ein Netzteil ist nicht im Lieferumfang enthalten."), ("MacBook Air M1", "Akkukapazität: 89 %, Ladezyklen: 365"),
                ("Steam Deck OLED", "Buttons, Sticks, Trackpads und Lüfter laufen ohne Probleme. Ohne OVP"), ("DJI Mini 4 Pro", "es besteht keine Kontobindung")]
        for n, t in good:
            self.assertIsNone(dc.text_trap(n, t), t)


class FollowTest(unittest.TestCase):
    """16.12: розсилка на сервери, що стежать за #deals-de; без токена або при помилці наш пост не страждає."""

    def test_publish(self):
        from unittest import mock
        calls = []

        def post(url, **k):
            calls.append((url, k.get("headers")))
            ok = mock.Mock(status_code=200, content=b"x", json=lambda: {"id": "7", "channel_id": "5"})
            return ok if "crosspost" not in url else mock.Mock(status_code=self.code, content=b"x", json=lambda: {"message": "nope"})
        pay = dc.discord_payload("T", "info")
        with mock.patch("requests.post", side_effect=post):
            self.code = 200
            with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": ""}):
                self.assertEqual(dc.discord_send("https://hook", pay), "7")
                self.assertEqual(len(calls), 1)
            with mock.patch.dict(os.environ, {"DISCORD_BOT_TOKEN": "t"}):
                self.assertEqual(dc.discord_send("https://hook", pay), "7")
                self.assertTrue(calls[-1][0].endswith("/channels/5/messages/7/crosspost"))
                self.assertEqual(calls[-1][1], {"Authorization": "Bot t"})
                self.code = 403
                self.assertEqual(dc.discord_send("https://hook", pay), "7")
