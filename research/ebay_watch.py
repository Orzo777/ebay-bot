"""eBay.de як ДРУГЕ джерело купівлі (поруч із Kleinanzeigen): ті самі типи, ті самі оцінювачі, та сама картка в Telegram.

Що робить: щохвилини (з 01.12; було раз на 3 хв) бере найновіші оголошення «Sofort-Kaufen» з Німеччини в категоріях RAM і Konsolen
(Browse API, sort=newlyListed) і пропускає кожне через ram_alert.evaluate / console_alert.evaluate_console —
ті самі стелі, що й для KA. Картка йде лише на вердикти BUY*/NEGOTIATE.

Відмінності від KA:
  • повна вартість = ціна + пересилка з оголошення (на eBay.de покупець не платить збору за захист покупця);
  • «торгуйся»: з «Preisvorschlag» (BEST_OFFER) — кнопкою eBay, без нього — питанням «знизите до X €?»;
  • продавцю нічого не пишемо — «Sofort-Kaufen»; оплата через eBay, гарантія повернення грошей eBay;
  • перевірка на шахраїв: опис (getItem, 1 виклик лише для кандидата) на WhatsApp / PayPal Freunde / переказ,
    і відгуки продавця;
  • здешевлення вже існуючого оголошення теж ловимо (пам'ятаємо ціну кожного побаченого оголошення 7 днів).

Квота Browse API — 5000/день спільна: RAM 1 запит щохвилини + самовивіз і аукціони раз на 6 хв ≈ 2 000/день.
Запуск: python research/ebay_watch.py --state ebay_watch_state.json --minutes 55 [--every 60] [--dry-run]
"""
import argparse
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, ".")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import config
from console_alert import alerts_on as console_alerts_on, evaluate_console
from ka_listing_check import _CONTACT, _PAYMENT
import backup_mail
import deal_channel
import health
import wishlist
import discord_extras
from photo_check import STATS as PHOTO_STATS
from photo_check import ebay_images, photo_line
from ram_alert import (_DESC_UNTESTED, PICKUP_COST, SEND_VERDICTS, _questions, cheap_headline, too_cheap, _speed_label, broken_reason, desc_facts,
                       add_check, checks_block, evaluate, refine_by_desc, tier, no_haggle)

RAM_CAT, CONSOLE_CAT = "170083", "139971"
# (запит, категорія, мін. ціна, макс. ціна). Верх — трохи вище найбільшої стелі «торгуйся» серед типів групи.
QUERIES = [
    # 01.12: один запит на обидва покоління (було два) — щоб за тієї ж квоти питати щохвилини, а не раз на 3 хв
    # (користувач упустив вигідний лот: картка прийшла через 7 хв, лот уже купили). 4×16 DDR5 — до ~490 €, 4×32 DDR4 — до ~380 €
    ("(ddr5, ddr4)", RAM_CAT, 15, 540),
    ("xbox series x", CONSOLE_CAT, 150, 420),
    ("(ps5, playstation 5)", CONSOLE_CAT, 150, 360),
    ("switch 2", CONSOLE_CAT, 100, 320),
]
FRESH_HOURS = 6        # старіше оголошення без здешевлення — хтось уже бачив, не сповіщаємо
KEEP_DAYS = 7
BAD_CONDITIONS = {"7000"}   # «als Ersatzteil / defekt»
HAMBURG_ZIP = re.compile(r"^(?:20|21|22)")   # API маскує індекс: «22***»
# 04.11 (користувач: «шукати по всьому ЄС з урахуванням доставки в Гамбург»): усередині ЄС — без мита й ПДВ, eBay-захист
# той самий; ціна доставки — до Гамбурга (заголовок нижче), вона й так у кожній оцінці. Великобританія, Швейцарія — ні (мито).
EU_CC = {"AT", "BE", "BG", "HR", "CY", "CZ", "DK", "EE", "FI", "FR", "DE", "GR", "HU", "IE", "IT", "LV", "LT", "LU", "MT",
         "NL", "PL", "PT", "RO", "SK", "SI", "ES", "SE"}
EU_FILTER = "itemLocationRegion:EUROPEAN_UNION,deliveryCountry:DE"
HAMBURG_CTX = {"X-EBAY-C-ENDUSERCTX": "contextualLocation=country%3DDE%2Czip%3D20095"}
COUNTRY_UK = {"AT": "Австрія", "BE": "Бельгія", "BG": "Болгарія", "HR": "Хорватія", "CY": "Кіпр", "CZ": "Чехія", "DK": "Данія",
              "EE": "Естонія", "FI": "Фінляндія", "FR": "Франція", "GR": "Греція", "HU": "Угорщина", "IE": "Ірландія",
              "IT": "Італія", "LV": "Латвія", "LT": "Литва", "LU": "Люксембург", "MT": "Мальта", "NL": "Нідерланди",
              "PL": "Польща", "PT": "Португалія", "RO": "Румунія", "SK": "Словаччина", "SI": "Словенія", "ES": "Іспанія",
              "SE": "Швеція"}


def in_eu(lst: dict) -> bool:
    return lst.get("country") in (None, "") or lst["country"] in EU_CC
# Самовивіз у Гамбурзі (27.09): оголошення з опцією «Abholung» у радіусі 30 км — ціна + дорога, без пересилки.
# Окремі 2 запити (консолі разом, RAM разом) — через раз, щоб тримати квоту (~2 900 викликів/добу).
PICKUP_QUERIES = [
    ("(xbox series x, ps5, playstation 5, switch 2)", CONSOLE_CAT, 100, 430),
    ("(ddr5, ddr4)", RAM_CAT, 15, 540),
]
PICKUP_FILTER = ("deliveryOptions:{SELLER_ARRANGED_LOCAL_PICKUP},pickupCountry:DE,pickupPostalCode:20095,"
                 "pickupRadius:30,pickupRadiusUnit:km")
_SB_NOTE = re.compile(r"\s*(?:·\s*)?[Лл]ише «?Sicher bezahlen»?[^.!·]*[.!]?")   # поради для KA; на eBay оплата і так через eBay
ITEM_URL = "https://api.ebay.com/buy/browse/v1/item/"
CALLS = {"n": 0}


def _num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------------- чиста логіка (тестується)
def clean_url(url: str | None) -> str | None:
    """10.10: itemWebUrl з API має довгий хвіст (_skw, hash, amdata) — на iPhone у браузері Telegram сторінка eBay
    почала безкінечно перезавантажуватись при «Preis vorschlagen»; коротке /itm/<номер> ще й відкриває застосунок eBay."""
    m = re.search(r"ebay\.[a-z.]+/itm/(?:[^/?#]+/)?(\d{9,15})", url or "")
    return f"https://www.ebay.de/itm/{m.group(1)}" if m else url


_DETAILS: dict = {}   # 19.10: з повного оголошення (get_item у fetch_desc) — приватний, скільки продано / в наявності


def _details(it: dict) -> dict:
    """Поля, яких немає в результатах пошуку, лише в get_item: тип продавця, продано / в наявності."""
    sl, av = it.get("seller") or {}, (it.get("estimatedAvailabilities") or [{}])[0]
    out = {}
    if sl.get("sellerAccountType"):
        out["private"] = sl["sellerAccountType"] == "INDIVIDUAL"
    if av.get("estimatedSoldQuantity") is not None or av.get("estimatedAvailableQuantity") is not None:
        out["sold"] = int(av.get("estimatedSoldQuantity") or 0)
        out["units"] = out["sold"] + int(av.get("estimatedAvailableQuantity") or 0)
    return out


def listing_of(it: dict) -> dict:
    so = it.get("shippingOptions") or []
    ship = _num(((so[0] if so else {}).get("shippingCost") or {}).get("value"))
    sl = it.get("seller") or {}
    loc = it.get("itemLocation") or {}
    return dict(id=it["itemId"], title=html.unescape(it.get("title", "")), price=_num((it.get("price") or {}).get("value")),
                ship=ship, url=clean_url(it.get("itemWebUrl")), created=it.get("itemCreationDate"),
                offer=("BEST_OFFER" in (it.get("buyingOptions") or [])), cond=str(it.get("conditionId") or ""),
                seller=sl.get("username") or "", fb=int(sl.get("feedbackScore") or 0),
                pct=_num(sl.get("feedbackPercentage")), zip=str(loc.get("postalCode") or ""),
                country=loc.get("country"),
                # «pickupOptions» є й в оголошеннях з Райне чи Мюнхена (29.09: 31 з 901, жодне не з Гамбурга) — самовивіз
                # лише з гамбурзьким індексом; запит самовивозу (радіус 30 км) ставить прапорець сам у poll_once
                pickup_ok=bool(it.get("pickupOptions")) and bool(HAMBURG_ZIP.match(str(loc.get("postalCode") or ""))),
                images=ebay_images(it),
                # оголошення з варіантами (колір/модель/ємність): ціна — найдешевшого варіанта, не того, що в назві
                group=bool(it.get("itemGroupHref") or it.get("itemGroupType") or it.get("itemGroupId")),
                dist=_num((it.get("distanceFromPickupLocation") or {}).get("value")), **_details(it))


def evaluate_ebay(lst: dict) -> dict:
    """Оцінка тими самими функціями, що й KA, але з eBay-вартістю купівлі: ціна + пересилка, без збору KA."""
    ship, pickup = lst["ship"], False
    # 04.11: самовивіз — лише в Німеччині (міланський індекс 20121 теж «20…»)
    can_pickup = lst.get("pickup_ok") or (ship is None and lst.get("country") in (None, "", "DE") and HAMBURG_ZIP.match(lst["zip"]))
    if ship is None and not can_pickup:
        return dict(verdict="SKIP", reason="лише самовивіз, не в Гамбурзі", title=lst["title"], price=lst["price"])
    if can_pickup and (ship is None or PICKUP_COST < ship):   # забрати самому дешевше за пересилку
        ship, pickup = PICKUP_COST, True
    if lst["cond"] in BAD_CONDITIONS:
        return dict(verdict="SKIP", reason="стан «на запчастини / дефект»", title=lst["title"], price=lst["price"])
    if lst.get("group"):
        return dict(verdict="SKIP", reason="оголошення з варіантами — ціна найдешевшого варіанта, не того, що в назві",
                    title=lst["title"], price=lst["price"])
    broken = broken_reason(lst["title"])   # «PS5 … (Laufwerk liest keine Disks mehr)» — дефект у самій назві
    if broken:
        return dict(verdict="SKIP", reason=f"дефект у назві: «{broken}»", title=lst["title"], price=lst["price"])
    vb = lst["offer"]
    r = evaluate_console(lst["title"], lst["price"], ship, vb) or evaluate(lst["title"], lst["price"], ship, vb)
    if "net_q" not in r:   # SKIP / UNKNOWN
        return r
    cost = lst["price"] + ship
    r.update(buy_cost=cost, ship_in=ship, profit_est=r["net_q"] - cost, pickup=pickup,
             verdict=no_haggle(tier(cost, r["cap"], r["good"], r["excellent"], vb, r["net_q"]), r.get("no_haggle")))
    r["notes"] = [_SB_NOTE.sub("", n).strip() for n in r.get("notes", [])]
    r["notes"] = [n for n in r["notes"] if n]
    return r


def auction_eval(lst: dict) -> dict:
    """Аукціон: поточна ставка — не ціна. «Заглушка 1 €» / «дешевше €150» (захист від шахраїв у фіксованих цінах) не
    застосовуємо (30.09): межу беремо з оцінки за умовною ціною, а вартість — за реальною ставкою."""
    r = evaluate_ebay(lst)
    if "net_q" not in r and (r.get("wrong_type") is False or "заглушка" in (r.get("reason") or "")):
        probe = evaluate_ebay(dict(lst, price=999.0))
        # 10.10: гру / підставку «[PlayStation 5]» за 12–40 € консоль від гри відрізняє зокрема ціна — за умовною ціною
        # пропускаємо лише назви з сильним доказом консолі (Konsole, Slim, Disc, 1TB…)
        if "net_q" in probe and not probe.get("needs_console_proof"):
            cost = (lst["price"] or 0) + probe["ship_in"]
            r = dict(probe, price=lst["price"] or 0, buy_cost=cost, profit_est=probe["net_q"] - cost, verdict="BUY")
    return r


def refine_ebay(r: dict, lst: dict, desc: str | None) -> dict:
    """Уточнення за описом (ноутбучна пам'ять, «4x 8GB», ціна за планку, «ich suche») з eBay-вартістю купівлі."""
    new = refine_by_desc(r, lst["title"], lst["price"], lst["offer"], desc,
                         lambda t, p, vb=False: evaluate_ebay(dict(lst, title=t, price=p)))
    if new is not r:
        new["desc"] = desc
    return new


def offer_ebay(r: dict) -> int | None:
    """Зустрічна сума: повна вартість ~10% нижче, не нижче «добре». З «Preisvorschlag» — через кнопку eBay; без нього —
    питанням продавцю (він може знизити ціну в оголошенні). Для «МОЖНА» без Preisvorschlag не торгуємось — купуй."""
    if r.get("verdict") not in ("BUY", "NEGOTIATE") or (r["verdict"] == "BUY" and not r.get("vb")):
        return None
    from ram_alert import HAGGLE_EUR   # 14.10: реальний торг у євро (−15 з Preisvorschlag, −10 без), кругла сума
    offer = int(5 * round((r["price"] - HAGGLE_EUR[bool(r.get("vb"))]) / 5))
    return offer if offer > 0 else None


def ebay_message(r: dict, offer: int | None = None) -> str:
    """Текст продавцю через «Frage an den Verkäufer» / до Preisvorschlag (≤256 символів — ліміт кнопки копіювання).
    Як і на KA: спершу рішення, потім умови, в кінці лише питання, на які опис не відповів. Оплата — тільки через eBay."""
    what = r.get("item_acc", "den RAM")
    if offer is None:
        head = f"Hallo, ich würde {what} gern kaufen."
        goal = f"Say you'd like to buy {what} at the listed price."
    elif r.get("vb"):
        head = f"Hallo, ich würde {what} gern für {offer} € nehmen und schicke Ihnen gleich einen Preisvorschlag."
        goal = f"Say you'd like to buy {what} for {offer} € and will send a price offer (Preisvorschlag) right away."
    else:   # Preisvorschlag вимкнений: продавець може знизити ціну в оголошенні
        head = f"Hallo, würden Sie {what} auch für {offer} € abgeben? Wenn Sie den Preis anpassen, kaufe ich sofort."
        goal = (f"Ask whether they would sell {what} for {offer} € by lowering the price in the listing; "
                "then you buy immediately.")
    terms = ("Ich kann heute oder morgen in Hamburg abholen, bezahlt wird über eBay – wann passt es Ihnen?" if r.get("pickup")
             else "Bezahlt wird über eBay, bitte gut verpackt und versichert verschicken.")
    parts = [head, terms, *_questions(r, du=False), "Viele Grüße"]
    while len(" ".join(parts)) > 256 and len(parts) > 3:
        parts.pop(-2)
    import seller_msg
    terms_en = ("Say you can pick it up in Hamburg today or tomorrow, payment through eBay; ask when it suits them."
                if r.get("pickup") else "Say payment goes through eBay and ask to ship it well packed and insured.")
    return seller_msg.humanize(r, offer, " ".join(parts), "ebay", goal, terms_en, _questions(r, du=False), False)


def seller_line(lst: dict) -> str:
    """19.10: про продавця — для ШІ-читання оголошення (photo_check: опис + фото)."""
    det = dict(_DETAILS.get(str(lst.get("id")), {}), **{k: lst[k] for k in ("private", "sold", "units") if k in lst})
    return (f"eBay seller {lst.get('seller')}: {lst.get('fb')} ratings" + (f", {lst['pct']:.0f}% positive" if lst.get("pct") is not None else "")
            + (", private" if det.get("private") else ", business" if det.get("private") is False else "")
            + (f", {det['sold']} sold of {det['units']}" if det.get("units") else ""))


SCAM_RATIO = 0.45                  # дешевше за 45% «швидкої» ціни на eBay не продають — лише шахраї
NEW_CONDS = {"1000", "1500"}        # Neu / Neu: Sonstige


def risk_of(lst: dict, desc: str | None, quick_sale: float, auction: bool = False) -> dict:
    """Жорсткі ознаки (картки не буде) і м'які (попередження на картці)."""
    hard, soft = [], []
    if desc and _CONTACT.search(desc):
        hard.append("в описі кличе писати поза eBay (WhatsApp / телефон / e-mail)")
    if desc and _PAYMENT.search(desc):
        hard.append("в описі просить переказ / PayPal Freunde")
    if lst["fb"] < 0:   # 19.10: рейтинг −1 (G.Skill 64 ГБ DDR5 за 210 € — третина ринку) проходив як «мало відгуків»
        hard.append(f"негативний рейтинг продавця ({lst['fb']})")
    elif lst["fb"] == 0 and quick_sale and lst["price"] < 0.75 * quick_sale:
        hard.append("новий акаунт без відгуків і ціна нижче 75% ринку")   # 28.09: Switch 2 за €236 від 0 відгуків
    # 19.10 (G.Skill 2×32 DDR5 «Neu» за 210 € при ринку ~600 €, приватний, «продано 4», рейтинг −1: брав оплату й скасовував)
    det = dict(_DETAILS.get(str(lst.get("id")), {}), **{k: lst[k] for k in ("private", "sold", "units") if k in lst})
    total = (lst["price"] or 0) + (lst.get("ship") or 0)
    ratio = total / quick_sale if quick_sale and total and not auction else None   # аукціон: ціна — поточна ставка
    if ratio is not None and ratio < SCAM_RATIO:
        hard.append(f"ціна нереально низька — {100 * ratio:.0f}% ринку")
    elif ratio is not None and ratio < 0.8:
        if lst.get("cond") in NEW_CONDS and det.get("private") and det.get("units", 0) >= 3 and lst["fb"] < 20:
            hard.append(f"приватний продавець продає кілька «нових» ({det['units']} шт) нижче ринку, відгуків {lst['fb']}")
        elif det.get("sold", 0) >= 3 and lst["fb"] <= 2:
            hard.append(f"продано вже {det['sold']}, а відгуків {lst['fb']} — типовий акаунт-одноденка")
        elif ratio < 0.65:
            soft.append(f"ціна підозріло низька — {100 * ratio:.0f}% ринку: перевір відгуки продавця")
    if lst["fb"] < 10:
        soft.append(f"мало відгуків ({lst['fb']})")
    if lst["pct"] is not None and lst["fb"] >= 10 and lst["pct"] < 97:
        soft.append(f"позитивних відгуків лише {lst['pct']:.0f}%")
    return dict(hard=hard, soft=soft)


# 26.10 (користувач: «Kingston FURY Beast DDR5 64 ГБ за 402 € — бот прислав „вигідно“, а в продавця єдиний відгук як
# продавця — „товар так і не прийшов, eBay повернув гроші“»). Рейтинг з Browse API рахує й відгуки за покупки (94%, 17),
# тож продавець з одним проданим і цим негативом виглядав нормально. Тепер — публічна сторінка відгуків «як продавцю».
FDBK_URL = "https://www.ebay.de/fdbk/feedback_profile/{}?filter=feedback_page%3ARECEIVED_AS_SELLER"
_NOT_DELIVERED = re.compile(r"nie\s+(?:angekommen|erhalten|geliefert|bekommen)|nicht\s+(?:angekommen|erhalten|geliefert|"
                            r"bekommen|versendet|verschickt)|keine?\s+(?:ware|lieferung|sendungsnummer)|betrug|betrüger|fake|"
                            r"scam|abzocke|erstatt|käuferschutz|geld\s+zurück|never\s+(?:arrived|received)|not\s+received", re.I)


def parse_feedback(page: str) -> list[dict]:
    """Відгуки зі сторінки (найновіші — перші): [{type: positive/neutral/negative, text, price}]."""
    out = []
    for row in re.findall(r"<tr data-feedback-id=\d+>(.*?)</tr>", page, re.S):
        kind = re.search(r'data-test-type="?(positive|neutral|negative)', row)
        text = re.search(r'class="?card__comment"?>\s*<span aria-label="([^"]*)"', row)
        price = re.search(r'card__price.{0,120}?EUR\s*([\d.]+,\d\d)', row, re.S)
        out.append(dict(type=kind.group(1) if kind else "", text=html.unescape(text.group(1)) if text else "",
                        price=float(price.group(1).replace(".", "").replace(",", ".")) if price else None))
    return out


def seller_feedback(user: str) -> list[dict] | None:
    """Відгуки, отримані як продавець (перша сторінка); None — сторінку не отримали (тоді нічого не вирішуємо)."""
    import requests
    if not user:
        return None
    try:
        r = requests.get(FDBK_URL.format(user), timeout=15, headers={"Accept-Language": "de-DE,de;q=0.9",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"})
    except requests.RequestException:
        return None
    if r.status_code != 200 or "feedback-cards" not in r.text:
        print(f"   відгуки продавця: сторінка недоступна (HTTP {r.status_code})")
        return None
    return parse_feedback(r.text)


# 21.11 (columbus-12: «Corsair LPX 32GB NEU» — прийшли 4-гігові планки з наклейками 32GB; «100% позитивних» — це лише
# за 12 місяців, а серед старших відгуків: «gebraucht und nicht wie deklariert Neu», «defekt … keine Kommunikation»).
# Скарги «не той товар / не як в описі / вживане замість нового / дефект» — окремо від «не прийшло».
_MISDESC = re.compile(r"nicht\s+(?:wie\s+)?(?:beschrieben|deklariert|angegeben|angeboten)|gebraucht\w*\s+(?:\w+\s+){0,3}"
                      r"(?:statt|nicht|kein\w*)\s+(?:\w+\s+){0,2}neu|nicht\s+neu|falsche[rns]?\s+(?:artikel|ware|teil|modul\w*)|"
                      r"andere[rns]?\s+(?:artikel|ware|modell)|gefälscht|fälschung|umgelabelt|umetikettiert|"
                      r"\bdefekt\b|kaputt|funktioniert\w*\s+nicht|nicht\s+funktionsfähig|not\s+as\s+described|wrong\s+item|"
                      r"counterfeit|\bfake\b", re.I)


FB_UNKNOWN = "відгуки продавця НЕ перевірено (eBay не показав сторінку) — глянь їх сам перед покупкою"


def feedback_risk(fb: list[dict] | None) -> dict:
    """Негатив «не прийшло / шахрай» серед відгуків як продавця — картки не буде; у новачка (до 20) — будь-який негатив.
    21.11: два й більше негативи «не як в описі / дефект / підробка» — картки не буде; один — помітне попередження."""
    if fb is None:   # 16.12: з серверів GitHub сторінка відгуків часто не відкривається, а картка про це мовчала
        return dict(hard=[], soft=[FB_UNKNOWN])
    hard, soft = [], []
    neg = [f for f in fb if f["type"] == "negative"]
    if not neg:
        return dict(hard=hard, soft=soft)
    cut = lambda t: t[:90] + ("…" if len(t) > 90 else "")   # noqa: E731
    quote = cut(neg[0]["text"])
    miss = [f for f in neg if _MISDESC.search(f["text"])]
    gone = [f for f in neg if _NOT_DELIVERED.search(f["text"])]
    if len(miss) >= 2:
        hard.append(f"покупці вже скаржились, що товар не як в описі: «{cut(miss[0]['text'])}» ({len(miss)} таких з "
                    f"{len(fb)} відгуків як продавцю; «100% позитивних» рахує лише останні 12 міс.)")
    elif gone and len(fb) < 50:
        hard.append(f"покупці пишуть, що товар не прийшов: «{cut(gone[0]['text'])}» ({len(neg)} з {len(fb)} відгуків як продавцю)")
    elif miss:
        soft.append(f"один покупець уже скаржився «не як в описі»: «{cut(miss[0]['text'])}» — тестуй одразу після отримання")
    elif len(fb) < 20:
        hard.append(f"негатив серед {len(fb)} відгуків як продавцю: «{quote}»")
    else:
        soft.append(f"є негатив як продавцю: «{quote}»")
    return dict(hard=hard, soft=soft)


def is_fresh(lst: dict, now: datetime, hours: float = FRESH_HOURS) -> bool:
    try:
        created = datetime.fromisoformat(lst["created"].replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        return True
    return now - created <= timedelta(hours=hours)


def decide(lst: dict, state: dict, now: datetime) -> str | None:
    """Чи варто взагалі оцінювати: 'new' — нове свіже, 'drop' — здешевлення вже баченого, None — ні.
    'pickup' — уже бачене, але щойно з'ясувалось, що його можна забрати в Гамбурзі (запит самовивозу — через раз).
    Запам'ятовує ціну в state['items'] (id → [ціна, дата, самовивіз])."""
    items = state.setdefault("items", {})
    prev = items.get(lst["id"])
    total = lst["price"] + (lst["ship"] or 0)
    pickup = bool(lst.get("pickup_ok")) or bool(prev and len(prev) > 2 and prev[2])
    items[lst["id"]] = [total, now.isoformat(), pickup]
    if prev is None:
        return "new" if is_fresh(lst, now) else None
    if total < prev[0] - 0.5:
        return "drop"
    return "pickup" if lst.get("pickup_ok") and not (len(prev) > 2 and prev[2]) and is_fresh(lst, now) else None


def prune(state: dict, now: datetime, days: int = KEEP_DAYS):
    cut = (now - timedelta(days=days)).isoformat()
    state["items"] = {k: v for k, v in state.get("items", {}).items() if v[1] >= cut}


def _age_label(lst: dict, now: datetime) -> str:
    try:
        mins = (now - datetime.fromisoformat(lst["created"].replace("Z", "+00:00"))).total_seconds() / 60
    except (AttributeError, ValueError):
        return ""
    return (f"{mins:.0f} хв тому" if mins < 90 else f"{mins / 60:.0f} год тому" if mins < 48 * 60
            else f"{mins / 1440:.0f} дн. тому")


def unverified(ph, risk: dict) -> bool:
    """23.10 (користувач: «лот без фото, а бот каже „бери“, хоча не зрозуміло, що там»): G.Skill Aegis 2×16 3200 за 100 € —
    ціна 65% ринку, а фото не підтвердили модель. Ціна підозріло низька І фото не підтвердили товар (немає / нечіткі /
    прочитано лише опис) → не «бери», а «спершу перевір»."""
    from photo_check import AI_FAILED
    if ph and ph[0] == AI_FAILED:   # 28.10: ШІ не відповів — опис ніхто не прочитав, «бери» не пишемо
        return True
    cheap = any(s.startswith("ціна підозріло низька") for s in risk.get("soft") or [])
    confirmed = bool(ph) and "Фото збігається з назвою" in ph[0]
    return cheap and not confirmed


def format_card(r: dict, lst: dict, risk: dict, why: str, now: datetime) -> str:
    """10.10: коротка картка, як на KA; тексти продавцю — лише в кнопках «📋» (keyboard)."""
    from ram_alert import card, gain, verdict_head
    esc = html.escape
    offer = offer_ebay(r)
    dist = f" ({lst['dist']:.0f} км)" if lst.get("dist") else ""
    ship_txt = (f"🚶 самовивіз{dist}" if r.get("pickup") else f"+ {r['ship_in']:.2f} €".replace(".", ","))
    seller = f"{esc(lst['seller'])} ({lst['fb']}" + (f", {lst['pct']:.0f}%" if lst["pct"] is not None else "") + ")"
    head = ["🛒 <b>eBay</b> · " + verdict_head(r) + (" · 📉 ЗДЕШЕВШАЛО" if why == "drop" else ""),
            *([cheap_headline(r, ebay=True)] if too_cheap(r) else []),
            f"<i>{esc(r['title'][:90])}</i>", esc(r["type"])]
    money = [f"💶 <b>{lst['price']:.0f} €</b> {ship_txt} → разом {r['buy_cost']:.0f} €" + (" · Preisvorschlag ✓" if lst["offer"] else "")]
    if offer is not None:
        c = offer + r["ship_in"]
        money.append((f"🤝 Preisvorschlag <b>{offer} €</b>" if lst["offer"] else f"🤝 Напиши продавцю: <b>{offer} €</b>")
                     + f" → <b>{gain(r['net_q'] - c, c)}</b>")
    money += [f"📏 Бери до {r['cap']:.0f} € разом · вигідно до {r['good']:.0f} €",
              f"🏷 Продаси за {r['quick_sale']}–{r['median_sale']} € · {_speed_label(r['sell_through']).replace('продається ', '')}"]
    checks = [f"👤 {seller}" + (f" · {_age_label(lst, now)}" if _age_label(lst, now) else "")]
    if lst.get("country") and lst["country"] != "DE":   # 04.11: з іншої країни ЄС — доставка вже в ціні, мита немає
        # 18.11 (користувач: «пише доставка врахована, а там +15 € з-за кордону»): врахована — означає вже в «разом» вище
        checks.append(f"🌍 Продавець: {COUNTRY_UK.get(lst['country'], lst['country'])} — доставка до Гамбурга "
                      f"{(lst['ship'] or 0):.2f} € уже додана: разом {r['buy_cost']:.0f} € (ціна {lst['price']:.0f} € + доставка); "
                      f"мита й ПДВ немає (ЄС), захист покупця eBay діє; йде ~4–7 днів")
    checks += [f"⚠️ {esc(s)}" for s in risk["soft"]]
    f = desc_facts(r.get("desc"), r)
    if f["works"] is False:
        checks.append("⚠️ В описі: НЕ тестоване або з дефектом")
    if r.get("single_module_warning") and not f["kit_ok"]:
        checks.append(f"⚠️ Перевір, що це <b>одна</b> планка на {r['total']} ГБ")
    elif r.get("kit_unknown") and not f["kit_ok"]:
        checks.append(f"⚠️ Скільки планок — не вказано: бери лише <b>2×{r['total'] // 2} ГБ</b>")
    checks += [f"⚠️ {esc(n)}" for n in r.get("notes", [])]
    return card(head, money, checks)


# ----------------------------------------------------------------------------- мережа
def _client():
    from main import EbayClient
    return EbayClient()


def fetch_new(client, q: str, cat: str, lo: int, hi: int, pickup: bool = False) -> list[dict]:
    from main import _request_with_backoff
    # самовивіз — лише Німеччина (Гамбург); решта — увесь ЄС з доставкою в Німеччину (04.11)
    where = "itemLocationCountry:DE" if pickup else EU_FILTER
    flt = f"buyingOptions:{{FIXED_PRICE}},{where},price:[{lo}..{hi}],priceCurrency:EUR"
    params = {"q": q, "category_ids": cat, "sort": "newlyListed", "limit": 100,
              "filter": flt + ("," + PICKUP_FILTER if pickup else "")}
    CALLS["n"] += 1
    d = _request_with_backoff("GET", config.EBAY_BROWSE_SEARCH_URL, headers=dict(client._headers(), **HAMBURG_CTX), params=params)
    return d.get("itemSummaries") or []


def fetch_desc(client, item_id: str) -> str | None:
    from main import _request_with_backoff
    CALLS["n"] += 1
    try:
        d = _request_with_backoff("GET", ITEM_URL + item_id, headers=client._headers(), params={})
    except Exception:
        return None
    _DETAILS[str(item_id)] = _details(d)
    raw = d.get("description") or d.get("shortDescription") or ""
    raw = re.sub(r"(?is)<(style|script)\b.*?</\1\s*>", " ", raw)   # шаблони продавців: десятки КБ CSS перед текстом
    text = html.unescape(re.sub(r"<[^>]+>", " ", raw))
    return re.sub(r"\s+", " ", text).strip()


def keyboard(url: str, r: dict) -> dict:
    offer = offer_ebay(r)
    if offer is not None and r.get("verdict") == "NEGOTIATE":   # «торгуйся»: одна кнопка, одразу з пропозицією
        return {"inline_keyboard": [[{"text": "🔗 Відкрити на eBay", "url": url}],
                                    [{"text": f"📋 Текст із пропозицією {offer} €",
                                      "copy_text": {"text": ebay_message(r, offer)[:256]}}]]}
    rows = [[{"text": "🔗 Відкрити на eBay", "url": url}],
            [{"text": "📋 Скопіювати текст продавцю", "copy_text": {"text": ebay_message(r)[:256]}}]]
    if offer is not None:
        rows.append([{"text": f"📋 Текст із пропозицією {offer} €", "copy_text": {"text": ebay_message(r, offer)[:256]}}])
    return {"inline_keyboard": rows}


def send_card(text: str, url: str, r: dict, auction: bool = False):
    """→ (message_id, reply_markup) — щоб потім дописати рядок «📷 …». Аукціон — лише кнопка «відкрити» (ставку робиш сам)."""
    import requests
    kb = {"inline_keyboard": [[{"text": "🔗 Відкрити на eBay", "url": url}]]} if auction else keyboard(url, r)
    import quiet   # 09.10: уночі «можна» — без звуку; «бери» і аукціони — зі звуком
    data = {"chat_id": config.TELEGRAM_CHAT_ID, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true",
            "reply_markup": json.dumps(kb, ensure_ascii=False),
            "disable_notification": "true" if not auction and quiet.silent(r.get("verdict")) else "false"}
    api = f"{config.TELEGRAM_API_BASE}/bot{config.TELEGRAM_BOT_TOKEN}/sendMessage"
    resp = requests.post(api, data=data, timeout=15)
    if resp.status_code == 400:   # старий клієнт без copy_text — картка важливіша за кнопку
        data["reply_markup"] = json.dumps({"inline_keyboard": kb["inline_keyboard"][:1]}, ensure_ascii=False)
        resp = requests.post(api, data=data, timeout=15)
    resp.raise_for_status()
    return (resp.json().get("result") or {}).get("message_id"), data["reply_markup"]


# ----------------------------------------------------------------------------- «поділитися → бот» для eBay (28.09)
_EBAY_ID = re.compile(r"ebay\.[a-z.]+/itm/(?:[^/\s?]+/)?(\d{9,14})")
_EBAY_SHORT = re.compile(r"https?://(?:www\.)?ebay\.(?:us|to)/\S+")


def ebay_item_id(text: str) -> str | None:
    """Номер оголошення з посилання eBay; коротке посилання із застосунку (ebay.us/…) розкриваємо редиректом."""
    m = _EBAY_ID.search(text or "")
    if m:
        return m.group(1)
    s = _EBAY_SHORT.search(text or "")
    if s:
        import requests
        try:
            final = requests.get(s.group(0), timeout=10, allow_redirects=True).url
        except Exception:
            return None
        m = _EBAY_ID.search(final)
        return m.group(1) if m else None
    return None


try:
    from zoneinfo import ZoneInfo
    _BERLIN = ZoneInfo("Europe/Berlin")
except Exception:   # Windows без tzdata
    _BERLIN = timezone(timedelta(hours=2))


def bin_offer(r: dict, it: dict, now: datetime) -> tuple[int, str] | None:
    """10.10 (ідея користувача): на аукціоні без ставок продавець може ДОДАТИ «Sofort-Kaufen» — eBay дозволяє, доки немає
    жодної ставки. Пропонуємо суму між «вигідно» і нашим максимумом (до 5 €); усе лишається на eBay із захистом покупця.
    → (сума, текст продавцю ≤256) або None (є ставки / до кінця < 1 год / вже дорожче)."""
    try:
        left = datetime.fromisoformat(it["itemEndDate"].replace("Z", "+00:00")) - now
    except (KeyError, ValueError, TypeError):
        return None
    if int(it.get("bidCount") or 0) or left < timedelta(hours=1):
        return None
    max_bid, good_bid = int(r["cap"] - r["ship_in"]), int(r["good"] - r["ship_in"])
    offer = max(5, int((good_bid + max_bid) / 2) // 5 * 5)
    if r["price"] >= offer:
        return None
    what = r.get("item_acc", "den RAM")
    text = (f"Hallo! Ich würde {what} sofort für {offer} € kaufen. Könnten Sie einen Sofort-Kaufen-Preis von {offer} € "
            "hinzufügen? Das geht, solange es noch keine Gebote gibt. Bezahlung natürlich über eBay. Danke!")
    return offer, text[:256]


def auction_lines(r: dict, it: dict, now: datetime) -> list[str]:
    """Аукціон: показана ціна — поточна ставка, не кінцева. Радимо максимальну ставку (eBay сам підніматиме до неї)."""
    bids = it.get("bidCount") or 0
    try:
        end = datetime.fromisoformat(it["itemEndDate"].replace("Z", "+00:00"))
        left = end - now
        left_txt = (f"{left.days} дн. {left.seconds // 3600} год" if left.days else
                    f"{left.seconds // 3600} год {left.seconds % 3600 // 60} хв" if left.seconds >= 3600 else
                    f"<b>{left.seconds // 60} хв</b>")
        left_txt += f" (о {end.astimezone(_BERLIN):%H:%M})"
    except (KeyError, ValueError, TypeError):
        left, left_txt = None, "?"
    max_bid = int((r["cap"] - r["ship_in"]) // 1)
    good_bid = int((r["good"] - r["ship_in"]) // 1)
    from ram_alert import gain
    lines = [f"🔨 Зараз <b>{r['price']:.0f} €</b> ({bids} ставок) · до кінця {left_txt}"]
    if r["price"] >= max_bid:
        lines.append(f"⛔ Уже дорожче вигідного: наш максимум {max_bid} € (з пересилкою {r['cap']:.0f} €)")
    else:
        when = "за 1–2 хв до кінця" if left is not None and left <= timedelta(hours=1) else "в останні хвилини (нагадаю за ~20 хв)"
        lines += [f"👉 Постав максимум <b>{max_bid} €</b> {when} · краще {good_bid} €",
                  f"🏆 Виграєш за {max_bid} € → <b>{gain(r['net_q'] - r['cap'], r['cap'])}</b>"]
    return lines


# 06.10 (прохання користувача): картка аукціону «жива». Раніше вона показувала ставку на момент надсилання, а коли
# користувач відкривав eBay, там уже було дорожче рекомендованого. Тепер щокола (~1 хв з 01.12) бот оновлює ту саму картку:
# поточна ставка, скільки лишилось, чи ще вигідно; після кінця — «🏁 завершено, фінальна ставка». Один запит API
# на активний аукціон за коло (картка йде за 2–20 хв до кінця → ~7 запитів на аукціон).
LIVE_AFTER_END = timedelta(minutes=10)   # після кінця ще пробуємо забрати фінальну ставку, потім забуваємо


def auction_card(it: dict, r: dict, head: str, tail: str) -> dict:
    return {"head": head, "tail": tail, "end": it.get("itemEndDate"), "price": float(r["price"]), "type": r.get("type", ""),
            "bids": int(it.get("bidCount") or 0), "r": {k: r[k] for k in ("cap", "ship_in", "good", "net_q")}}


def live_text(c: dict, now: datetime) -> str:
    """Текст картки аукціону на зараз: «🟢 іде» + ставка/час/порада або «🏁 завершено» з фінальною ставкою."""
    r = dict(c["r"], price=c["price"])
    max_bid = int((r["cap"] - r["ship_in"]) // 1)
    try:
        end = datetime.fromisoformat(c["end"].replace("Z", "+00:00"))
    except (AttributeError, ValueError):
        end = None
    if end is not None and now >= end:
        body = [f"🏁 <b>Завершено</b> о {end.astimezone(_BERLIN):%H:%M} · фінал <b>{c['price']:.0f} €</b> ({c['bids']} ставок)",
                "✅ У межах нашого максимуму — якщо виграв, облік запише покупку з листа eBay." if c["price"] <= max_bid
                else f"⛔ Пішло дорожче за наш максимум {max_bid} € — пропускаємо."]
    else:
        body = [f"🟢 <b>Іде</b> · оновлено о {now.astimezone(_BERLIN):%H:%M}",
                *auction_lines(r, {"bidCount": c["bids"], "itemEndDate": c["end"]}, now)]
    return "\n\n".join(x for x in (c["head"].strip(), "\n".join(body), c["tail"].strip()) if x)


def edit_card(message_id: int, text: str, markup: str | None):
    import requests
    data = {"chat_id": config.TELEGRAM_CHAT_ID, "message_id": message_id, "text": text[:4096], "parse_mode": "HTML",
            "disable_web_page_preview": "true"}
    if markup:
        data["reply_markup"] = markup
    try:   # 400 «message is not modified» / картку видалили — не біда
        requests.post(f"{config.TELEGRAM_API_BASE}/bot{config.TELEGRAM_BOT_TOKEN}/editMessageText", data=data, timeout=15)
    except Exception:
        pass


def update_auction_cards(client, state: dict, now: datetime) -> int:
    """Щокола: свіжа ставка й час для кожної надісланої картки аукціону; після кінця — фінал і забуваємо."""
    from main import _request_with_backoff
    cards = state.get("auction_cards") or {}
    n = 0
    for iid, c in list(cards.items()):
        try:
            end = datetime.fromisoformat(c["end"].replace("Z", "+00:00"))
        except (AttributeError, ValueError):
            cards.pop(iid, None)
            continue
        if now > end + LIVE_AFTER_END:
            cards.pop(iid, None)
            continue
        try:
            CALLS["n"] += 1
            it = _request_with_backoff("GET", ITEM_URL + iid, headers=client._headers(), params={})
        except Exception:
            it = None   # після кінця Browse API часто віддає 404 — лишається остання відома ставка
        if it:
            bid = (it.get("currentBidPrice") or it.get("price") or {}).get("value")
            if bid:
                c["price"] = float(bid)
            c["bids"] = int(it.get("bidCount") or c["bids"])
            c["end"] = it.get("itemEndDate") or c["end"]
        if c.get("m"):
            edit_card(c["m"], live_text(c, now), c.get("kb"))
            n += 1
        if now >= datetime.fromisoformat(c["end"].replace("Z", "+00:00")):
            # 09.10: фінал аукціону — для тижневого звіту (чи реалістичні наші максимальні ставки)
            mx = int((c["r"]["cap"] - c["r"]["ship_in"]) // 1)
            res = state.setdefault("auction_results", [])
            res.append({"d": now.date().isoformat(), "final": round(c["price"]), "max": mx, "type": c.get("type", "")})
            del res[:-200]
            cards.pop(iid, None)   # фінал показали
    return n


def share_ebay(item_id: str, client=None, now: datetime | None = None) -> tuple[str, dict | None, dict | None]:
    """Оцінка одного оголошення eBay (посилання, яким поділились із ботом) → (html, результат, оголошення)."""
    from main import _request_with_backoff
    now = now or datetime.now(timezone.utc)
    client = client or _client()
    try:
        it = _request_with_backoff("GET", ITEM_URL + "get_item_by_legacy_id", headers=dict(client._headers(), **HAMBURG_CTX),
                                   params={"legacy_item_id": item_id})
    except Exception as e:
        return f"⚫ Оголошення eBay не відкривається ({e.__class__.__name__}) — можливо, його вже зняли.", None, None
    auction = "AUCTION" in (it.get("buyingOptions") or []) and "FIXED_PRICE" not in (it.get("buyingOptions") or [])
    if auction:   # ціна аукціону — поточна ставка
        it = dict(it, price=it.get("currentBidPrice") or it.get("price") or {"value": "0"})
    lst = listing_of(it)
    r = auction_eval(lst) if auction else evaluate_ebay(lst)
    esc = html.escape
    if "net_q" not in r:
        return (f"⏭ <b>Не бери</b> · <i>{esc(lst['title'][:90])}</i> — {lst['price'] or 0:.0f} €\n"
                f"{esc(r.get('reason', ''))}"), r, lst
    desc = fetch_desc(client, lst["id"])
    r["desc"] = desc
    broken = broken_reason(desc)
    risk = risk_of(lst, desc, r.get("quick_sale", 0), auction=auction)
    if not risk["hard"]:   # 21.11: і для посилання, яким поділились, — відгуки продавця (як у картках сторожа)
        fr = feedback_risk(seller_feedback(lst.get("seller")))
        risk = dict(hard=fr["hard"], soft=risk["soft"] + fr["soft"])
    # аукціон: уточнення за описом (4×8 замість 2×16 тощо) — за умовною ціною; відкидаємо лише інший тип товару
    new = refine_ebay(r, dict(lst, price=999.0), desc) if auction else refine_ebay(r, lst, desc)
    if auction and new is not r and not new.get("wrong_type"):
        new = r
    if new is not r and (auction or new["verdict"] not in SEND_VERDICTS):
        return (f"⏭ <b>Не бери</b> · <i>{esc(lst['title'][:90])}</i> — {lst['price'] or 0:.0f} €\n"
                f"За описом: {esc(new.get('refined', ''))} — {esc(new.get('reason') or 'не вигідно')}"), new, lst
    r = new
    if broken:
        return f"⛔ <b>Не бери — в описі дефект</b> · <i>{esc(lst['title'][:90])}</i>\n   • «{esc(broken)}»", r, lst
    if risk["hard"]:
        return ("⛔ <b>Не бери — схоже на шахрая</b> · <i>" + esc(lst["title"][:90]) + "</i>\n"
                + "\n".join("   • " + esc(h) for h in risk["hard"])), r, lst
    if auction:
        top = [f"🔨 <b>Аукціон eBay</b> · {esc(r['type'])}", f"<i>{esc(lst['title'][:90])}</i>"]
        head = auction_lines(r, it, now)   # 14.10: стан торгів — окремим блоком, перевірки — у цитаті
        checks = [f"🏷 Продаси за {r['quick_sale']}–{r['median_sale']} €", f"👤 {esc(lst['seller'])} ({lst['fb']})",
                  *[f"⚠️ {esc(s)}" for s in risk["soft"]],
                  *(["⚠️ Продавець пише, що НЕ тестовано — ставку роби з поправкою на ризик"]
                    if desc and _DESC_UNTESTED.search(desc) else [])]
        b = bin_offer(r, it, now)
        label = None
        if b and lst.get("offer"):   # 10.10: аукціон з «oder Preisvorschlag» (продавець дозволив, доки немає ставок)
            b = (b[0], ebay_message(r, b[0]))
            label = f"📋 Текст до Preisvorschlag {b[0]} €"
            head.append(f"🤝 У цього аукціону є <b>Preisvorschlag</b> — запропонуй <b>{b[0]} €</b> зараз, поки немає ставок "
                        "(«Preisvorschlag senden»; після першої ставки кнопка зникне)")
        elif b:
            label = f"📋 Текст продавцю: Sofort-Kaufen за {b[0]} €"
            head.append(f"💡 Ставок ще немає — можна попросити продавця додати «Sofort-Kaufen» за <b>{b[0]} €</b> "
                        "(текст — кнопкою; купуєш на eBay, захист покупця діє)")
        from ram_alert import card
        return card(top, head, checks), dict(r, verdict="AUCTION", bin_offer=b[0] if b else None, bin_text=b[1] if b else None,
                                      bin_label=label), lst
    if r["verdict"] not in SEND_VERDICTS:
        return (f"⏭ <b>Не бери</b> · <i>{esc(lst['title'][:90])}</i> — {lst['price']:.0f} € + пересилка "
                f"{lst['ship'] or 0:.2f} €\nВигідно лише до {r['cap']:.0f} € разом з пересилкою "
                f"(продається за {r['quick_sale']}–{r['median_sale']} €)."), r, lst
    return format_card(r, lst, risk, "share", now), r, lst


# Аукціони (28.09): поточна ставка — не ціна. Сповіщаємо ОДИН раз, коли до кінця ≤ 3 год, а ставка ще нижча за нашу
# межу: користувач ставить максимальну ставку й забуває (eBay сам торгується за нього до цієї суми).
# 29.09 (прохання користувача): сповіщення в ОСТАННІ хвилини — ставка вже майже кінцева, а пізня ставка не провокує
# торг (конкуренти не встигають перебити). Вікно 20 хв > інтервал аукціонних запитів (~6 хв, через коло) + пауза між запусками Actions (1–3 хв):
# гарантовано встигаємо хоча б раз. Раніше 2 хв — уже пізно (Telegram + відкрити eBay + поставити ставку).
# Усі наші категорії: RAM DDR4/DDR5, Xbox Series X, PS5, Switch 2 (першу Switch не купуємо з 04.10).
AUCTION_QUERIES = [("(ddr5, ddr4)", RAM_CAT, 1, 540),
                   ("(xbox series x, ps5, playstation 5, switch 2)", CONSOLE_CAT, 1, 420)]
AUCTION_MINUTES = (2, 20)
AUCTION_BID_SHARE = 0.70


def active(queries: list) -> list:
    """11.10: консолі на паузі (console_alert.alerts_on) — їхні запити не робимо, лишаються лише RAM."""
    return [q for q in queries if q[1] != CONSOLE_CAT or console_alerts_on()]


def fetch_auctions(client, q: str, cat: str, lo: int, hi: int) -> list[dict]:
    from main import _request_with_backoff
    params = {"q": q, "category_ids": cat, "sort": "endingSoonest", "limit": 100,
              "filter": f"buyingOptions:{{AUCTION}},{EU_FILTER},price:[{lo}..{hi}],priceCurrency:EUR"}
    CALLS["n"] += 1
    d = _request_with_backoff("GET", config.EBAY_BROWSE_SEARCH_URL, headers=dict(client._headers(), **HAMBURG_CTX), params=params)
    return d.get("itemSummaries") or []


def auction_candidate(it: dict, state: dict, now: datetime) -> tuple[dict, dict] | None:
    """Аукціон, що закінчується за AUCTION_MINUTES і досі дешевший за нашу максимальну ставку (раз на оголошення)."""
    done = state.setdefault("auctions", {})
    if it.get("itemId") in done:
        return None
    try:
        end = datetime.fromisoformat(it["itemEndDate"].replace("Z", "+00:00"))
    except (KeyError, ValueError, TypeError):
        return None
    if not (timedelta(minutes=AUCTION_MINUTES[0]) <= end - now <= timedelta(minutes=AUCTION_MINUTES[1])):
        return None
    it = dict(it, price=it.get("currentBidPrice") or it.get("price"))
    lst = listing_of(it)
    if lst["price"] is None or not in_eu(lst):
        return None
    r = auction_eval(lst)
    # На останніх хвилинах запас не потрібен: максимальна ставка = межа; переб'ють — нічого не втрачаєш (30.09; було 0.9×)
    # 14.10 (рішення користувача): аукціони закінчуються біля ринку (G.Skill: 141 € при нашому максимумі 116 €) — картка
    # лише коли ставка ще ≤ 70% нашого максимуму: за останні 20 хв ставки зазвичай ростуть на 20–30%.
    if "net_q" not in r or lst["price"] > AUCTION_BID_SHARE * (r["cap"] - r["ship_in"]):
        return None
    done[it["itemId"]] = now.isoformat()
    return lst, r


def due(state: dict, key: str, sec: int, now: datetime) -> bool:
    """01.12: «пора» — минуло ≥ sec (з допуском 20 с на тривалість кола) від минулого разу; позначає цей раз."""
    t, last = now.timestamp(), state.get(key, 0)
    if t - last < sec - 20:
        return False
    state[key] = t
    return True


def channel_check(client, iid: str, e: dict, state: dict | None = None) -> bool | None:
    """15.12: повна перевірка перед постом, як для RAM: наявність → характеристики → опис → продавець → фото й текст через ШІ.
    True — публікувати; False — ні; None — eBay чи ШІ не відповіли (спробуємо пізніше, без перевірки не публікуємо)."""
    import photo_check
    import requests
    lst, name = e.get("lst") or {}, e.get("name") or ""
    CALLS["n"] += 1
    try:
        r = requests.get(ITEM_URL + iid, headers=client._headers(), timeout=20)
        if r.status_code not in (200, 404):
            return None
        d = r.json() if r.status_code == 200 else {}
    except Exception as ex:
        print(f"   [канал] перевірка {iid}: {ex.__class__.__name__}")
        return None
    title = d.get("title") or lst.get("title") or ""
    desc = d.get("description") or d.get("shortDescription") or ""
    aspects = {a.get("name"): a.get("value") for a in d.get("localizedAspects") or []}
    _DETAILS[str(iid)] = _details(d)
    fresh_lst = dict(lst, **{k: v for k, v in listing_of(dict(d, itemId=iid)).items() if v is not None}) if d else lst
    why = []
    if not d or deal_channel.ended_at(d, datetime.now(timezone.utc)):
        why = ["уже продано / знято"]
    elif deal_channel.auction_only(d):
        why = ["лише аукціон, без «Sofort-Kaufen»"]
    elif not deal_channel.title_ok(name, title):
        why = ["назва не проходить правило моделі"]
    elif not deal_channel.cat_ok(name, str(d.get("categoryPath") or "").split("|")):
        why = [f"інша категорія: {str(d.get('categoryPath') or '?').split('|')[-1]}"]
    elif deal_channel.text_trap(name, desc):
        why = [f"опис: «{deal_channel.text_trap(name, desc)}»"]
    elif deal_channel.aspect_conflict(name, aspects):
        why = [deal_channel.aspect_conflict(name, aspects)]
    elif broken_reason(desc) or broken_reason(title):
        why = [f"дефект: {broken_reason(desc) or broken_reason(title)}"]
    else:
        fb = seller_feedback(fresh_lst.get("seller"))
        why = risk_of(fresh_lst, desc, e.get("quick", 0))["hard"] or feedback_risk(fb)["hard"]
        # 16.12: відгуків не видно — публікуємо лише від продавця з великою й чистою історією (цифри дає API), решта чекає
        if not why and fb is None and not (int(fresh_lst.get("fb") or 0) >= 50 and float(fresh_lst.get("pct") or 0) >= 99):
            print(f"   [канал] відгуки не відкрились, продавець малий ({fresh_lst.get('fb')}) — «{title[:50]}» чекає")
            return None
    if not why:
        if not deal_channel.ai_allowed(state, datetime.now(timezone.utc)):
            print("   [канал] Gemini лишаємо оперативці (ліміт каналу або збої) — лот чекає")
            return None
        imgs = [b for b in (photo_check._download(u) for u in ebay_images(d)[:2]) if b]
        if not imgs:
            return None
        js = photo_check.ask_gemini(imgs, deal_channel.ai_prompt(name, title, desc, aspects)
                                    + deal_channel.stale_prompt(e.get("age_h")), budget=20)   # не тримаємо пошук RAM
        if js is None:
            print(f"   [канал] ШІ не відповів — «{title[:50]}» чекає")
            deal_channel.ai_pause(state, datetime.now(timezone.utc))
            return None
        bad = deal_channel.ai_verdict(js)
        why = [bad] if bad else []
    e["why"] = "; ".join(map(str, why))
    if why:
        print(f"   [канал] не публікую «{title[:50]}»: {'; '.join(map(str, why))[:160]}")
        if state is not None and lst.get("price") is not None and "продано" not in why[0]:
            cost = float(lst.get("price") or 0) + float(lst.get("ship") or 0)
            deal_channel.block(state, datetime.now(timezone.utc), title, cost, e.get("quick", 0), deal_channel.why_de(why))
        return False
    if e.get("text"):
        e["text"] = deal_channel.fix_stock(e["text"], d)
    return True


def channel_scan(client, state: dict, now: datetime):
    """14.12: одна модель техніки за раз — найновіші вживані «Sofort-Kaufen» з Німеччини → кандидати в канал."""
    import shortage_watch
    from main import _request_with_backoff
    e = deal_channel.next_model(state, deal_channel.models(shortage_watch.WATCH))
    if not e:
        return
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_prices.json"), encoding="utf-8") as fh:
            hist = (json.load(fh).get("shortage") or {}).get("hist") or {}
    except (OSError, ValueError):
        return
    ref = deal_channel.ref_price(hist, e[0], now)
    if ref is None:
        return
    params = {"q": e[1], "sort": "newlyListed", "limit": 50,
              "filter": "buyingOptions:{FIXED_PRICE},conditionIds:{3000},itemLocationCountry:DE,priceCurrency:EUR,"
                        f"price:[{e[3]}..{e[4]}]"}
    if e[2]:
        params["category_ids"] = e[2]
    CALLS["n"] += 1
    d = _request_with_backoff("GET", config.EBAY_BROWSE_SEARCH_URL, headers=dict(client._headers(), **HAMBURG_CTX), params=params)
    seen = state.setdefault("ch_seen", {})
    for it in d.get("itemSummaries") or []:
        lst = listing_of(it)
        lst["cats"] = [c.get("categoryName") for c in it.get("categories") or []]
        if lst["id"] in seen:
            continue
        seen[lst["id"]] = now.isoformat()
        if not deal_channel.fresh(lst, now):
            continue
        if (deal_channel.title_ok(e[0], lst["title"]) and deal_channel.cat_ok(e[0], lst["cats"]) and lst["ship"] is not None and lst["price"] is not None
                and lst["price"] + lst["ship"] < deal_channel.FLOOR * ref):   # 14.12: «нереально дешево» — для «Betrugsmasche»
            deal_channel.block(state, now, lst["title"], lst["price"] + lst["ship"], ref, "Preis unrealistisch niedrig")
        disc = deal_channel.candidate(e, lst, ref)
        if disc:
            print(f"   [канал] {e[0]}: {lst['title'][:60]} — на {disc * 100:.0f}% нижче звичайних оголошень")
            deal_channel.enqueue(state, lst, e[0], ref, disc, now)
    cut = (now - timedelta(days=3)).isoformat()
    state["ch_seen"] = {k: v for k, v in seen.items() if v >= cut}


def channel_allowed(client, state: dict, now: datetime) -> bool:
    """15.12: ліміт 5 000/добу спільний — канали шукають лише тоді, коли основному боту до скидання вистачить."""
    if due(state, "ch_quota_at", 600, now):
        rem, reset = deal_channel.fetch_quota(client)
        if rem is not None:
            state["ch_quota"] = [rem, reset]
    rem, reset = (state.get("ch_quota") or [None, None])[:2]
    ok = deal_channel.quota_ok(rem, reset, now)
    if not ok and due(state, "ch_quota_log", 3600, now):
        print(f"   [канал] пауза: ліміт eBay ({rem} до {reset}) — основний бот важливіший")
    return ok


def channel_round(client, state: dict, now: datetime, chat: str):
    hook_de, hook_info = os.getenv("DISCORD_WEBHOOK_DE", ""), os.getenv("DISCORD_WEBHOOK_INFO", "")
    send = deal_channel.sender(chat)
    deal_channel.intro_due(state, send, deal_channel.pinner(chat), deal_channel.editor(chat))
    deal_channel.subs_due(state, now, deal_channel.member_counter(chat))   # 14.12: раз на добу — для звітів
    for iid in deal_channel.outdated(state):   # 15.12: самоочищення — помилкові пости за новими правилами
        p = state["ch_posted"].pop(iid)
        deal_channel.tg("deleteMessage", {"chat_id": chat, "message_id": p["m"]})
        if hook_de and p.get("d"):
            deal_channel.discord_delete(hook_de, p["d"])
        print(f"   [канал] прибрано помилковий пост {iid}")
    allowed = channel_allowed(client, state, now)
    old = deal_channel.to_recheck(state, now) if allowed else None   # 15.12: живі пости — через повну перевірку
    if old:
        iid, e0 = old
        p = state["ch_posted"][iid]
        if deal_channel.avail_fetcher(client, ITEM_URL, CALLS)(iid) not in (True, None):   # уже продано — не видаляти, а «✅ Weg»
            p["v"], p["nc"], v = deal_channel.CHECK_V, "", None
        else:
            v = channel_check(client, iid, e0, state)
        if v is False:
            state["ch_posted"].pop(iid)
            deal_channel.tg("deleteMessage", {"chat_id": chat, "message_id": p["m"]})
            if hook_de and p.get("d"):
                deal_channel.discord_delete(hook_de, p["d"])
            print(f"   [канал] прибрано пост, що не пройшов повну перевірку: {iid}")
            try:   # 23.12: власник бачить, що й чому прибрано; пінг ролі до цього поста — теж геть
                if p.get("ping"):
                    wishlist._req("DELETE", f"/channels/{wishlist.find_channel(state, 'deals-de', 'deals_ch')}/messages/{p['ping']}")
                mod = wishlist.find_channel(state, wishlist.MOD_CHANNEL, "mod_ch")
                if mod:
                    wishlist.send(mod, f"🧹 Прибрав пост «{e0['lst']['title'][:80]}»: {e0.get('why') or 'не пройшов перевірку'}\n<{p.get('url')}>")
            except Exception as ex:
                print(f"   [discord] прибирання: {ex.__class__.__name__}")
        elif v:
            p["v"], p["rc"] = deal_channel.CHECK_V, deal_channel.stale_stage(p, now)
            if e0.get("age_h"):
                print(f"   [канал] повторна перевірка через {e0['age_h']:.0f} год: гаразд — {iid}")
        else:
            p["rt"] = (now + timedelta(minutes=30)).isoformat()
    if allowed and due(state, "ch_scan_at", deal_channel.SCAN_EVERY, now):
        channel_scan(client, state, now)
    # одна повна перевірка за коло: або старий пост, або новий лот
    iid = deal_channel.publish_due(state, now, send, lambda i, e: channel_check(client, i, e, state)) if allowed and not old else None
    if iid:
        print(f"   [канал] опубліковано {iid}")
        p = state["ch_posted"][iid]
        if hook_de:
            p["d"] = deal_channel.discord_send(hook_de, deal_channel.discord_payload(p["text"], "deal", p["url"], p.get("img")))
        try:   # 20.12: пінг ролі категорії (окремим повідомленням — щоб не потрапило на сервери-підписники)
            p["ping"] = p.get("d") and discord_extras.ping_deal(state, wishlist.find_channel(state, "deals-de", "deals_ch"),
                                                                p.get("name") or "", p.get("cost") or 0, now)
            if p["ping"]:
                print("   [discord] пінг ролі")
        except Exception as ex:
            print(f"   [discord] роль: {ex.__class__.__name__}")
        try:   # 19.12: пінг тим, хто чекав цю модель у #wunschliste
            k = wishlist.notify(state, p.get("name") or "", p.get("cost") or 0, p["url"], iid)
            if k:
                print(f"   [wunschliste] пінг: {k}")
        except Exception as ex:
            print(f"   [wunschliste] {ex.__class__.__name__}")
    if due(state, "wish_at", wishlist.CHECK_EVERY, now):   # 19.12: читаємо #wunschliste (лише Discord, без eBay-запитів)
        try:
            import shortage_watch
            n = wishlist.round_(state, [e[0] for e in deal_channel.models(shortage_watch.WATCH)], now)
            if n:
                print(f"   [wunschliste] відповідей: {n}")
            if wishlist.digest_due(state, now):   # 19.12: раз на добу — зведення власнику в #moderator-only
                print("   [wunschliste] зведення в #moderator-only")
        except Exception as ex:
            print(f"   [wunschliste] {ex.__class__.__name__}")
    if os.getenv("DISCORD_BOT_TOKEN") and due(state, "dx_bump_at", 600, now):   # 20.12: нагадування про /bump
        try:
            if discord_extras.bump_round(state, now):
                print("   [discord] нагадав про bump")
        except Exception as ex:
            print(f"   [wunschliste] {ex.__class__.__name__}")
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_prices.json"), encoding="utf-8") as fh:
            hist = (json.load(fh).get("shortage") or {}).get("hist") or {}
    except (OSError, ValueError):
        hist = {}

    if hook_de:   # 15.12: щойно підключений Discord — не порожній: угоди з Telegram, що ще продаються
        one = deal_channel.avail_fetcher(client, ITEM_URL, CALLS)
        for p in deal_channel.backfill(state, now):
            iid0 = next((k for k, v in state["ch_posted"].items() if v is p), "")
            if one(iid0) is not True:   # 15.12: PlayStation Portal перенесли вже проданим
                p["d"] = ""
                continue
            p["d"] = deal_channel.discord_send(hook_de, deal_channel.discord_payload(p["text"], "deal", p["url"], p.get("img"))) or ""
    if hook_info and not state.get("ch_info_init"):
        text = deal_channel.price_text(hist, now)
        if text and deal_channel.discord_send(hook_info, deal_channel.discord_payload(text, "info")):
            state["ch_info_init"] = now.isoformat()

    def mirror(key: str, text: str):   # підсумок дня — до угод, решта — у спільний канал
        hook = hook_de if key == "recap" else (hook_info or hook_de)
        if hook:
            deal_channel.discord_send(hook, deal_channel.discord_payload(text, "info"))
    ex = deal_channel.extra_due(state, now, hist, send, deal_channel.poller(chat), mirror)
    if ex:
        print(f"   [канал] додатковий пост: {ex}")

    def edit(p: dict, text: str):
        deal_channel.editor(chat)(p["m"], text)
        if hook_de and p.get("d"):
            deal_channel.discord_edit(hook_de, p["d"], deal_channel.discord_payload(text, "gone", p["url"]))
    if allowed and due(state, "ch_gone_at", deal_channel.CHECK_EVERY, now):
        n = deal_channel.update_gone(state, now, deal_channel.avail_fetcher(client, ITEM_URL, CALLS), edit)
        if n:
            print(f"   [канал] позначено «weg»: {n}")


def poll_once(client, state: dict, dry_run: bool, now: datetime | None = None) -> int:
    now = now or datetime.now(timezone.utc)
    first_run = not state.get("items")
    sent = auctions_sent = api_errors = 0
    calls0, photo0 = CALLS["n"], dict(PHOTO_STATS)
    state["round"] = state.get("round", 0) + 1
    # 01.12: коло — щохвилини; самовивіз, аукціони й сторож — за часом, як і раніше (квота API)
    chat = None if dry_run else deal_channel.load_cfg().get("chat")   # 14.12: публічний канал знижок на техніку (research/channel.json)
    jobs = [(q, False) for q in active(QUERIES)] + ([(q, True) for q in active(PICKUP_QUERIES)] if due(state, "pickup_at", 360, now) else [])
    merged = {}   # одне оголошення може прийти з обох запитів — самовивіз «прилипає»
    for (q, cat, lo, hi), pickup in jobs:
        try:
            raw = fetch_new(client, q, cat, lo, hi, pickup)
        except Exception as e:
            print(f"   [{q}] помилка API: {e}")
            api_errors += 1
            quota_error(state, e, now)
            continue
        for it in raw:
            lst = listing_of(it)
            lst["pickup_ok"] = lst["pickup_ok"] or pickup
            if lst["id"] in merged:
                merged[lst["id"]]["pickup_ok"] |= lst["pickup_ok"]
            else:
                merged[lst["id"]] = lst
    for lst in merged.values():
        if lst["price"] is None or not in_eu(lst):
            continue
        why = decide(lst, state, now)
        if first_run or why is None:   # перший запуск лише запам'ятовує, що вже висить
            continue
        r = evaluate_ebay(lst)
        print(f" - [{why}] {lst['title'][:70]} | {lst['price']:.0f}+{lst['ship'] or 0:.0f}€ -> {r['verdict']}"
              + (f" ({r['reason']})" if r.get("reason") else ""))
        if r["verdict"] not in SEND_VERDICTS:
            continue
        desc = fetch_desc(client, lst["id"])
        r["desc"] = desc
        r = refine_ebay(r, lst, desc)
        if r["verdict"] not in SEND_VERDICTS:
            print(f"   за описом: {r['verdict']} ({r.get('refined', '')}; {r.get('reason') or ''})")
            continue
        broken = broken_reason(desc)
        if broken:   # несправне не купуємо (27.09)
            print(f"   ДЕФЕКТ в описі — картку не надсилаю: «{broken}»")
            continue
        risk = risk_of(lst, desc, r.get("quick_sale", 0))
        if not risk["hard"]:
            fr = feedback_risk(seller_feedback(lst.get("seller")))
            risk = dict(hard=fr["hard"], soft=risk["soft"] + fr["soft"])
        if risk["hard"]:
            print("   ШАХРАЙ — картку не надсилаю: " + "; ".join(risk["hard"]))
            continue
        if dry_run:
            print("   [DRY RUN] надіслав би картку")
        else:
            r["ai_seller"] = seller_line(lst)   # 19.10: ШІ читає й опис — з даними продавця (у картку не йде)
            ph = photo_line(r, lst["title"], lst.get("images") or [])
            r2 = r.pop("_relayout", None)
            if r2 and r2.get("verdict") in SEND_VERDICTS:   # 30.10: на фото інша розкладка (4×16 замість 2×32) — оцінка за фото
                print(f"   ПЕРЕРАХУВАВ ЗА ФОТО: {r2['layout'][0]}×{r2['layout'][1]} ГБ → {r2['verdict']}")
                r, ph = dict(r2, desc=r.get("desc"), ai_seller=r.get("ai_seller")), (ph[0], False)
            if ph and ph[1]:
                print("   ФОТО НЕ ЗБІГАЄТЬСЯ — картку не надсилаю: " + re.sub(r"<[^>]+>", "", ph[0]).replace("\n", " ")[:200])
                continue
            r["unverified"] = unverified(ph, risk)
            card = format_card(r, lst, risk, why, now)
            send_card(add_check(card, ph[0]) if ph else card, lst["url"], r)
            # 18.10 (воронка в тижневому звіті): скільки «бери» / «торгуйся» дійшло до тебе
            health.bump(state, "ebay_v_" + ("buy" if str(r.get("verdict")).startswith("BUY") else "neg"), 1, now)
        sent += 1
    if due(state, "auction_at", 360, now):   # аукціони — раз на ~6 хв (квота API): у вікно 20 хв потрапляємо щонайменше двічі
        for q, cat, lo, hi in active(AUCTION_QUERIES):
            try:
                raw = fetch_auctions(client, q, cat, lo, hi)
            except Exception as e:
                print(f"   [аукціони {q}] помилка API: {e}")
                api_errors += 1
                quota_error(state, e, now)
                continue
            for it in raw:
                cand = auction_candidate(it, state, now)
                if not cand:
                    continue
                lst, r = cand
                desc = fetch_desc(client, lst["id"])
                r["desc"] = desc
                r2 = refine_ebay(r, lst, desc)
                if r2 is not r and r2["verdict"] not in SEND_VERDICTS:
                    print(f" - [аукціон] {lst['title'][:70]} — за описом не те: {r2.get('refined', '')}")
                    continue
                r = r2
                risk = risk_of(lst, desc, r.get("quick_sale", 0), auction=True)
                if not risk["hard"]:
                    fr = feedback_risk(seller_feedback(lst.get("seller")))
                    risk = dict(hard=fr["hard"], soft=risk["soft"] + fr["soft"])
                print(f" - [аукціон] {lst['title'][:70]} | ставка {lst['price']:.0f}€ -> макс. {r['cap'] - r['ship_in']:.0f}€")
                if broken_reason(desc) or risk["hard"] or (desc and _DESC_UNTESTED.search(desc)):
                    print("   дефект / шахрай / не тестовано — пропускаю")
                    continue
                esc = html.escape
                head = "\n".join([f"🔨 <b>Аукціон eBay</b> · {esc(r['type'])}", f"<i>{esc(lst['title'][:90])}</i>"])
                tail = checks_block([f"🏷 Продаси за {r['quick_sale']}–{r['median_sale']} €",
                                     f"👤 {esc(lst['seller'])} ({lst['fb']})", *[f"⚠️ {esc(s)}" for s in risk["soft"]]])
                card = auction_card(it, r, head, tail)
                if dry_run:
                    print("   [DRY RUN] надіслав би картку аукціону")
                else:
                    # фото — ДО надсилання, як для «Sofort-Kaufen» (01.10: гра «EA Sports FC 26 - Switch 2» пішла з ⛔ у картці)
                    r["ai_seller"] = seller_line(lst)
                    ph = photo_line(r, lst["title"], lst.get("images") or [])
                    if ph and ph[1]:
                        print("   ФОТО НЕ ЗБІГАЄТЬСЯ — картку аукціону не надсилаю")
                        continue
                    if ph:
                        card["tail"] = add_check(card["tail"], ph[0])
                    mid, kb = send_card(live_text(card, now), lst["url"], dict(r, verdict="BUY"), auction=True)
                    state.setdefault("auction_cards", {})[it["itemId"]] = dict(card, m=mid, kb=kb)   # далі — живі оновлення
                auctions_sent += 1
        cut = (now - timedelta(days=2)).isoformat()
        state["auctions"] = {k: v for k, v in state.get("auctions", {}).items() if v >= cut}
    if state.get("auction_cards") and not dry_run:
        try:
            update_auction_cards(client, state, now)
        except Exception as e:
            print(f"   [аукціони] оновлення карток: {e.__class__.__name__}")
    if first_run:
        print(f"   перший запуск: запам'ятав {len(state.get('items', {}))} оголошень, сповіщення — з наступного кругу")
    prune(state, now)
    track_round(state, len(jobs), api_errors, sent, auctions_sent, CALLS["n"] - calls0, photo0, now)
    if not dry_run:   # 03.11: запасна пошта (якщо задано MAIL_*) — нові листи KA → обробка, як check() в Apps Script для Gmail
        try:
            backup_mail.poll(state, now, _dispatch, send=health.office_send)
            # решта листів (eBay, чати KA, PayPal, перевізники) — в Apps Script, у ті самі обробники, що для Gmail
            backup_mail.relay(state, os.getenv("OFFICE_BOT_TOKEN", ""))
        except Exception as e:
            print(f"   [запасна пошта] {e.__class__.__name__}")
    if not dry_run and due(state, "hourly_at", 3600, now):   # ~раз на годину
        ka_dispatch_check(state, now)
        price_refresh_check(state, now)
    # 15.12: канал — останнім у колі: спершу оголошення й аукціони RAM, пошта, сторожі; каналу — лише те, що лишилось
    if chat:
        try:
            channel_round(client, state, now, chat)
        except Exception as e:   # канал ніколи не валить основного сторожа
            print(f"   [канал] {e.__class__.__name__}: {str(e)[:120]}")
    return sent + auctions_sent


def _last_ka_dispatch() -> datetime | None:
    """Коли Apps Script востаннє запускав KA-пошту (workflow_dispatch ram_mail_alert.yml)."""
    import requests
    tok = os.getenv("GH_API_TOKEN")
    # БЕЗ фільтра event=…: відфільтровані запити GitHub бере з пошукового індексу, що відстає на години
    # (02.10: о 12:22 повернув запуск 5-годинної давнини, хоча останній був хвилину тому → хибна тривога)
    r = requests.get(f"https://api.github.com/repos/{os.getenv('GITHUB_REPOSITORY', 'Orzo777/ebay-bot')}"
                     "/actions/workflows/ram_mail_alert.yml/runs", params={"per_page": 50},
                     headers={"Authorization": f"Bearer {tok}"} if tok else {}, timeout=15)
    if r.status_code != 200:
        return None
    runs = [x for x in r.json().get("workflow_runs") or [] if x.get("event") == "workflow_dispatch"]
    if not runs:
        return None   # 50 запусків поспіль за розкладом — не знаємо; краще промовчати, ніж збрехати
    return max(datetime.fromisoformat(x["created_at"].replace("Z", "+00:00")) for x in runs)


def _prices_updated() -> str:
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_prices.json"), encoding="utf-8") as fh:
            return json.load(fh).get("updated", "")
    except (OSError, ValueError):
        return ""


def _dispatch(workflow: str) -> int:
    import requests
    tok = os.getenv("GH_API_TOKEN")
    if not tok:
        return 0
    r = requests.post(f"https://api.github.com/repos/{os.getenv('GITHUB_REPOSITORY', 'Orzo777/ebay-bot')}/actions/workflows/"
                      f"{workflow}/dispatches", json={"ref": "main"}, timeout=15,
                      headers={"Authorization": f"Bearer {tok}", "Accept": "application/vnd.github+json"})
    return r.status_code


def price_refresh_check(state: dict, now: datetime, updated_fn=_prices_updated, dispatch=_dispatch):
    """Сторож цін — раз на добу (cron GitHub запізнюється на години): після 5:00 UTC, якщо ціни сьогодні ще не оновлено."""
    today = now.strftime("%Y-%m-%d")
    if now.hour < 5 or updated_fn() >= today or state.get("refresh_dispatched") == today:
        return False
    code = dispatch("price_refresh.yml")
    print(f"   [сторож цін] запуск: {code}")
    if code == 204:
        state["refresh_dispatched"] = today
    return code == 204


def _check_age() -> int | None:
    """Скільки хвилин тому check() в Apps Script востаннє успішно шукав у Gmail (зашифрований запит «health»; None — не знаємо)."""
    import as_health
    key = os.getenv("OFFICE_BOT_TOKEN", "")
    url = key and as_health.webapp_url(key)
    res = url and as_health.ask(url, key, heal=False)
    age = (res or {}).get("check", -1)
    return age if isinstance(age, int) and age >= 0 else None


def ka_dispatch_check(state: dict, now: datetime, send=health.office_send, last_fn=_last_ka_dispatch, age_fn=_check_age):
    """Незалежно від Apps Script: вдень >3 год без запуску KA-пошти від Apps Script — сигнал (01.10: Gmail-ліміт
    Google вимкнув check() з 5:00 до вечора, сторож в Apps Script теж не зміг попередити).
    28.11: хибна тривога «9 год не запускав» — check працював щохвилини, просто з півночі не прийшло жодного листа KA
    (запуск буває лише на новий лист). Тож перед тривогою питаємо сам Apps Script: check свіжий — листів просто не було."""
    try:
        last = last_fn()
    except Exception as e:
        print(f"   [сторож] GitHub API: {e.__class__.__name__}")
        return
    if last is None or not 9 <= now.astimezone(_BERLIN).hour < 23:
        return
    hours = (now - last).total_seconds() / 3600
    seen = state.get("ka_gap_seen", 0) + 1 if hours > 3 else 0
    state["ka_gap_seen"] = seen
    if seen >= 2:   # підтверджено дві перевірки поспіль (~2 год), а не один дивний відповідь API
        try:
            age = age_fn()
        except Exception as e:
            print(f"   [сторож] стан Apps Script: {e.__class__.__name__}")
            age = None
        if age is not None and age <= 15:
            print(f"   [сторож] {hours:.0f} год без запусків KA-пошти, але check працює ({age} хв тому) — нових листів KA не було")
            return
        health.alert(state, "ka_dispatch", f"⛔ Apps Script уже {hours:.0f} год не запускав обробку листів Kleinanzeigen. "
                     "Картки з KA приходитимуть пачками із запізненням (запасний запуск GitHub — раз на кілька годин). "
                     "Apps Script → «Виконання»: чи працює check і чи немає помилок.", 6, now, send)


def quota_error(state: dict, e: Exception, now: datetime, send=health.office_send):
    """Денна квота Browse API (5 000) закінчилась — жоден пошук не пройде до півночі за Тихоокеанським часом."""
    if re.search(r"429|quota|exceeded|too many", str(e), re.I):
        health.alert(state, "ebay_quota", "🛑 eBay API: закінчилась денна квота запитів (5 000). eBay-сторож і оцінка "
                     "eBay-посилань не працюють до ~9:00 за Берліном; Kleinanzeigen працює як звичайно. "
                     "Якщо повторюється щодня — скажи, зменшимо частоту перевірок.", 12, now, send)


def track_round(state: dict, n_jobs: int, api_errors: int, cards: int, auctions: int, calls: int, photo0: dict,
                now: datetime, send=health.office_send):
    """Лічильники для щоденного звіту + сповіщення, якщо eBay API не відповідає 3 кола поспіль (~10 хв)."""
    health.bump(state, "ebay_rounds", 1, now)
    health.bump(state, "ebay_calls", calls, now)
    health.bump(state, "ebay_api_errors", api_errors, now)
    health.bump(state, "ebay_cards", cards, now)
    health.bump(state, "ebay_auctions", auctions, now)
    health.track_photo(state, photo0, PHOTO_STATS, now, send)
    state["api_down_run"] = state.get("api_down_run", 0) + 1 if n_jobs and api_errors >= n_jobs else 0
    if state["api_down_run"] >= 3:
        health.alert(state, "ebay_api", "⚠️ eBay API не відповідає вже " + str(state["api_down_run"]) + " кола поспіль "
                     "(~10 хв). Нові оголошення eBay зараз не перевіряються. Якщо це збій eBay — мине саме; "
                     "якщо триває годинами — перевір секрети EBAY_APP_ID / EBAY_CERT_ID.", 6, now, send)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default="ebay_watch_state.json")
    ap.add_argument("--minutes", type=float, default=0, help="крутитись стільки хвилин (0 — один круг)")
    ap.add_argument("--every", type=float, default=float(os.getenv("EBAY_WATCH_EVERY", "60")))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    try:
        state = json.load(open(a.state, encoding="utf-8"))
    except (OSError, ValueError):
        state = {}
    client = _client()
    end = time.time() + a.minutes * 60
    rounds = sent = 0
    while True:
        t0 = time.time()
        sent += poll_once(client, state, a.dry_run)
        rounds += 1
        with open(a.state, "w", encoding="utf-8") as fh:
            json.dump(state, fh)
        if time.time() + a.every > end:
            break
        time.sleep(max(5.0, a.every - (time.time() - t0)))
    print(f"кругів {rounds}, карток {sent}, викликів API {CALLS['n']}, у пам'яті {len(state.get('items', {}))} оголошень")


if __name__ == "__main__":
    main()
