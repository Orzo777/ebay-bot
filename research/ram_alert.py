"""Миттєва і автоматична оцінка оголошень RAM: парсить назву, визначає тип,
порівнює ціну зі стелями купівлі з реальних продажів (Terapeak, 21.09.2026,
research/ram_terapeak.py) і формує вердикт BUY/CHECK/SKIP.

Ручна перевірка (пишете самі, коли скинули оголошення в чат):
    python research/ram_alert.py "SK Hynix 16GB DDR5 SODIMM RAM 5600MHz PC5-5600B" 50

Надіслати вердикт у Telegram (той самий бот/чат, що й основний бот, потрібні
секрети TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID в оточенні):
    python research/ram_alert.py "..." 50 --tg
"""
import json
import statistics
import re
import os
import sys

sys.path.insert(0, ".")
from ram_parse import NOT_SERVER, SERVER_DESC, parse_title, snap

# (gen, form, ecc, total, modules) -> реальні продажі (Terapeak). Період у полі `period`:
#   30 днів (23.09.2026) — для типів із великою вибіркою: ціна DDR5 росте ~12%/міс, 90-денна медіана
#   відставала на 5–14%; 90 днів (21–23.09.2026) — де продажів за 30 днів замало для висновку.
# КРИТИЧНО: ключ фіксує САМЕ КІЛЬКІСТЬ ПЛАНОК, а не лише "кіт це чи ні" — інакше DDR4
# 4x16 ГБ (дешевий, не наш тип) зливається з DDR4 2x32 ГБ (наш тип, дорожчий), бо в обох
# total=64 і kit=True. Усі наші "кіт"-типи — саме 2-планкові; усе інше (3x, 4x, 8x...) —
# інший ринок і в таблицю свідомо не входить.
# 26.09.2026 (вечір): 7 типів оновлено з заміру Terapeak (30 днів, ~840 проданих, класифікація парсером бота).
# 10.10.2026: новий замір Terapeak (30 днів, 4 367 оголошень з продажами DDR4/DDR5/консолей) — оновлено типи з ≥ 20 продажами;
# щоденна поправка за цінами оголошень відпливла (DDR4 2×16: бот 144 при реальних 129, Xbox: 612 при 538) — якір скинеться.
# 11.10.2026: повний замір Terapeak (30 днів, 4 527 оголошень з продажами, 2 514 розпізнано класифікатором; ціна = продаж +
# пересилка, вага min(продано, 3)). Медіана за 30 днів; якщо за останні 14 днів вона зсунулась на ≥ 5% при ≥ 12 продажах —
# свіжіші 14 днів (ринок росте: DDR5 SO-DIMM 2×32 і DDR4 SO-DIMM 32 ГБ). Розкладку беремо лише явну («2x16», K2, CT2K,
# номер одиночної планки) — «32GB DDR5» без розкладки змішував одиночні планки з наборами і занижував ціну наборів.
# 17.12.2026 (користувач: «ціни на ноутбучну завищені»): реальні продажі eBay.de, сторінка «Verkauft», вживані, 3 435 розпізнано;
# 30 днів, з пересилкою, БЕЗ «Preisvorschlag angenommen» (там eBay показує ціну до торгу — завищує). 2×48, 2×24, 4×16 DDR5,
# 1×32 DIMM — 60–90 днів (мало продажів). DDR5 SO-DIMM 2×16: бот 317–362 при реальних 296–308 — поправку тягнули самі
# ціни оголошень (+23%); тепер вона вгору не більше +10% від заміру (price_refresh.HI).
TERAPEAK_DATE, TERAPEAK_EVERY = "2026-12-17", 14   # дата заміру нижче; тижневий звіт нагадує, коли мине 14 днів
REAL_BASE = {
    ("ddr5", "udimm", False, 32, 2): dict(p25=391, med=436, st=19, period=30, name="DDR5 UDIMM 32 ГБ (2×16) кіт"),
    ("ddr5", "udimm", False, 64, 2): dict(p25=689, med=799, st=9, period=30, name="DDR5 UDIMM 64 ГБ (2×32) кіт"),
    ("ddr5", "udimm", False, 16, 1): dict(p25=180, med=197, st=6, period=14, name="DDR5 UDIMM 16 ГБ (одна планка)"),
    ("ddr5", "udimm", False, 32, 1): dict(p25=309, med=361, st=15, period=30, name="DDR5 UDIMM 32 ГБ (одна планка)"),
    ("ddr5", "sodimm", False, 32, 2): dict(p25=296, med=308, st=8, period=14, name="DDR5 SO-DIMM 32 ГБ (2×16) кіт"),
    ("ddr5", "sodimm", False, 64, 2): dict(p25=587, med=614, st=10, period=30, name="DDR5 SO-DIMM 64 ГБ (2×32) кіт"),
    ("ddr5", "sodimm", False, 32, 1): dict(p25=287, med=307, st=16, period=30, name="DDR5 SO-DIMM 32 ГБ"),
    ("ddr5", "sodimm", False, 16, 1): dict(p25=154, med=174, st=18, period=30, name="DDR5 SO-DIMM 16 ГБ"),
    # 31.10 (користувач: «ноутбучна пам'ять — такий самий напрям, як ПК, розширити й вирівняти»): реальні продажі eBay.de
    # (вживані, сторінка «Verkauft», 1 489 назв, класифікатор бота): 2×8 — 105 продажів за ~80 дн., 2×48 — 24 за ~57 дн.
    # Раніше обидва — «цей тип не купуємо»; на KA 31.10 пропустили «Samsung 2×8 DDR5 SO-DIMM» за 49 €.
    ("ddr5", "sodimm", False, 16, 2): dict(p25=125, med=131, st=38, period=30, name="DDR5 SO-DIMM 16 ГБ (2×8) кіт"),
    ("ddr5", "sodimm", False, 96, 2): dict(p25=1110, med=1199, st=12, period=30, name="DDR5 SO-DIMM 96 ГБ (2×48) кіт"),
    ("ddr5", "udimm", False, 48, 2): dict(p25=542, med=607, st=9, period=30, name="DDR5 UDIMM 48 ГБ (2×24) кіт"),
    ("ddr5", "udimm", False, 16, 2): dict(p25=190, med=207, st=10, period=30, name="DDR5 UDIMM 16 ГБ (2×8) кіт"),
    ("ddr5", "udimm", False, 64, 4): dict(p25=612, med=685, st=3, period=30, name="DDR5 UDIMM 64 ГБ (4×16) кіт"),
    ("ddr4", "sodimm", False, 32, 2): dict(p25=119, med=134, st=15, period=30, name="DDR4 SO-DIMM 32 ГБ (2×16) кіт"),
    ("ddr4", "udimm", False, 32, 2): dict(p25=156, med=183, st=30, period=30, name="DDR4 UDIMM 32 ГБ (2×16) кіт"),
    ("ddr4", "udimm", False, 64, 2): dict(p25=356, med=411, st=6, period=30, name="DDR4 UDIMM 64 ГБ (2×32) кіт"),
    # 4 планки — свій ринок, а не «дві пари»: 4×16 DDR4 продається за 260 €, а як дві пари бот рахував ~338 € (завищено)
    ("ddr4", "udimm", False, 64, 4): dict(p25=265, med=311, st=6, period=30, name="DDR4 UDIMM 64 ГБ (4×16) кіт"),
    ("ddr4", "sodimm", False, 32, 1): dict(p25=149, med=154, st=15, period=14, name="DDR4 SO-DIMM 32 ГБ"),
    ("ddr4", "sodimm", False, 64, 2): dict(p25=297, med=315, st=5, period=30, name="DDR4 SO-DIMM 64 ГБ (2×32) кіт"),
}
if os.getenv("RAM_PRICES_OFF") == "1":   # лише тести: незмінні ціни жовтня
    from frozen_prices import REAL_BASE


def _with_refresh(base: dict) -> dict:
    """Ціни зі щотижневого оновлення (research/ram_prices.json, пише price_refresh.py) поверх Terapeak.
    RAM_PRICES_OFF=1 — лише базові цифри Terapeak (тести, щоб оновлення не змінювало очікувані вердикти)."""
    table = {k: dict(v) for k, v in base.items()}
    if os.getenv("RAM_PRICES_OFF") == "1":
        return table
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_prices.json"), encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return table
    for k, v in table.items():
        e = (data.get("types") or {}).get(f"{k[0]}|{k[1]}|{int(k[2])}|{k[3]}|{k[4]}")
        # поправка рахувалась від старого знімка Terapeak (REAL_BASE з того часу оновлено) — вона застаріла:
        # до наступного щотижневого запуску (він сам скине якір) беремо свіжий знімок як є
        if e and "p25_tp" in e and (e["p25_tp"], e.get("med_tp")) != (v["p25"], v["med"]):
            continue
        if e and e.get("p25") and e.get("med"):
            v["p25"], v["med"] = e["p25"], e["med"]
    return table


# 18.10 (крок 1 плану): ціни з НАШИХ продажів. Тижневий звіт рахує для типу з ≥5 продажами за 90 днів середнє «продали /
# медіана бота» і пише поправку в research/own_factors.json (лише множники, без сум). Тут — множимо p25 і медіану типу:
# і стелі купівлі, і ціни продажу («продати N») спираються на те, за скільки продаємо саме ми.
OWN_MIN_SALES, OWN_CLAMP = 5, (0.85, 1.10)


def own_factors() -> dict:
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "own_factors.json"), encoding="utf-8") as fh:
            return {k: float(v) for k, v in (json.load(fh).get("factors") or {}).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def _with_own(table: dict) -> dict:
    if os.getenv("RAM_PRICES_OFF") == "1":
        return table
    f = own_factors()
    for k, v in table.items():
        x = f.get(f"{k[0]}|{k[1]}|{int(k[2])}|{k[3]}|{k[4]}")
        if x:
            x = min(OWN_CLAMP[1], max(OWN_CLAMP[0], x))
            v["p25"], v["med"], v["own"] = round(v["p25"] * x), round(v["med"] * x), x
    return table


def key_of(type_name: str) -> tuple | None:
    """Назва типу з evaluate («DDR4 UDIMM 32 ГБ (2×16) кіт · фірмовий …») → ключ REAL."""
    return next((k for k, v in sorted(REAL_BASE.items(), key=lambda kv: -len(kv[1]["name"]))
                 if str(type_name).startswith(v["name"])), None)


REAL = _with_own(_with_refresh(REAL_BASE))


def _top_used() -> dict:
    """«ddr4|udimm|0|32|2» → {«brand_slow»: [135, 145, 150, …]} — п'ять найдешевших вживаних (research/price_refresh.py)."""
    if os.getenv("RAM_PRICES_OFF") == "1":
        return {}
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "ram_prices.json"), encoding="utf-8") as fh:
            types = json.load(fh).get("types") or {}
    except (OSError, ValueError):
        return {}
    return {k: v["top_used"] for k, v in types.items() if isinstance(v, dict) and v.get("top_used")}


TOP_USED = _top_used()
NOISE_BRANDS = {"other", "HP", "Dell", "Lenovo", "Apple", "Supermicro", "Medion", "ASUS", "QNAP/Synology", "2-Power"}
# Найбільша споживча одиночна планка. «DDR4 64GB» без розкладки — це точно набір (2×32 або 4×16),
# а не одна планка: такі не відкидаємо, а оцінюємо як 2-планковий кіт із вимогою уточнити розкладку.
MAX_SINGLE_GB = {"ddr4": 32, "ddr5": 48}


# 09.10.2026: комісії з продажу 0 — довідка eBay «Gebühren für private Verkäufer»: продаж у межах Німеччини
# безкоштовний (320 оголошень на місяць без Angebotsgebühr); Verify при автопублікації: «Final Value Fee waived».
# Рішення користувача 09.10 — прибрати одразу. Була 6,5% + 0,45 €. Буде виплата не повна — повернути тут.
# Продаж на eBay.de: приватний продавець, комісії немає;
# пересилка — DHL Paket до 2 кг €6.19 (Päckchen €4.19 не має відстеження і страховки — для eBay не годиться),
# упаковка ~€1; якщо дорожче €500 — DHL-страховка до €2 500 за €6.99 (базова покриває лише €500).
FEE_SELL, ORDER_FEE_SELL, SHIP_OUT_RAM, PACK_RAM, INSURE_OVER_500 = 0.0, 0.0, 6.19, 1.0, 6.99
# 28.10 (користувач: «пам'ятай, що ще з'їсть відсоток реклама»): з 25.10 усі лоти eBay з рекламою Basis 5% — платиться
# з суми продажу (з доставкою), якщо покупець прийшов через рекламу. У рішенні «бери» — для всієї DDR4 (31.10); DDR5 — без
# (користувач: «сучасна пам'ять, можливо, і без реклами продасться — гляну, коли куплю»).
AD_RATE = 0.05 * 1.19   # 31.10: eBay бере 19% ПДВ поверх (№5: 160 € × 5% = 8,00 → у звіті 9,52 €)

# 13.10: перемикач «комерційний акаунт eBay» (Kleingewerbe) — ПОКИ ВИМКНЕНО (рішення користувача 13.10).
# Увімкнути: "0" → "1" тут і BUSINESS_SELLER = true у tools/ledger.gs (облік: комісія в нових продажах, податок у «облік»).
# eBay.de для гевербе, «Computer, Tablets & Netzwerk», вживане: 5% від суми з доставкою + 0,45 € за замовлення
# + 0,35 € за оголошення без магазину; Kleinunternehmer ПДВ не повертає → ×1,19. Повернення (14 днів) — резерв 5% замість 3%.
# Податок на прибуток (~30%, залежить від зарплати) — лише в показі прибутку, у межі купівлі не входить.
BIZ_FEE_PCT, BIZ_FEE_FIXED, BIZ_RETURNS, TAX_RATE = 0.05 * 1.19, (0.45 + 0.35) * 1.19, 0.05, 0.30


def business() -> bool:
    return os.getenv("BUSINESS_SELLER", "0") == "1"


def sell_fee(sale_price: float) -> tuple[float, float]:
    """→ (комісія eBay з продажу, частка повернень для резерву)."""
    if business():
        return BIZ_FEE_PCT * sale_price + BIZ_FEE_FIXED, BIZ_RETURNS
    return FEE_SELL * sale_price + ORDER_FEE_SELL, 0.03


def after_tax(profit: float) -> float:
    return profit * (1 - TAX_RATE) if profit > 0 else profit


def costs(sale_price: float) -> float:
    """Комісія + пересилка покупцю (як безкоштовна — консервативно) + упаковка + страховка + резерв повернень."""
    fee, ret = sell_fee(sale_price)
    return (fee + SHIP_OUT_RAM + PACK_RAM
            + (INSURE_OVER_500 if sale_price > 500 else 0) + ret * (2 * SHIP_OUT_RAM + fee))


# Що платить ПОКУПЕЦЬ понад ціну в оголошенні: пересилка продавцю + «Sicher bezahlen» (0,50 € + 4,5%, 2026).
BUY_FEE_FIXED, BUY_FEE_PCT = 0.50, 0.045
SHIP_IN_RAM = 5.50   # DHL Päckchen, який обирає продавець у «Sicher bezahlen»


def buy_cost(item: float, ship_in: float) -> float:
    return item + ship_in + BUY_FEE_FIXED + BUY_FEE_PCT * item


def item_for_cost(total: float, ship_in: float) -> float:
    """Яка ціна в оголошенні дає таку повну вартість покупки."""
    return (total - ship_in - BUY_FEE_FIXED) / (1 + BUY_FEE_PCT)


# Самовивіз у Гамбурзі (підписки «… in Hamburg», з 27.09): платимо готівкою при зустрічі, тож ні пересилки, ні
# збору «Sicher bezahlen»; лише дорога (HVV туди й назад). Шахрайство з передоплатою тут неможливе: гроші — після огляду.
PICKUP_COST = 6.0


def total_for(r: dict, item: float) -> float:
    """Повна вартість купівлі за ціни товару item (з урахуванням самовивозу)."""
    return item + PICKUP_COST if r.get("pickup") else buy_cost(item, r.get("ship_in", 0.0))


def item_for(r: dict, total: float) -> float:
    """Ціна в оголошенні, що дає таку повну вартість (з урахуванням самовивозу)."""
    return total - PICKUP_COST if r.get("pickup") else item_for_cost(total, r.get("ship_in", 0.0))


def apply_pickup(r: dict) -> dict:
    """Перерахунок вердикту для самовивозу. SKIP/UNKNOWN без цін лишаються як є."""
    if "net_q" not in r:
        return r
    cost = r["price"] + PICKUP_COST
    r.update(pickup=True, buy_cost=cost, ship_in=0.0, profit_est=r["net_q"] - cost,
             verdict=no_haggle(tier(cost, r["cap"], r["good"], r["excellent"], r.get("vb", False), r["net_q"]), r.get("no_haggle")))
    return r


def no_haggle(verdict: str, on) -> str:
    """18.11: одна настільна планка — без «торгуйся»: або вигідно за ціною оголошення, або пропускаємо."""
    return "SKIP" if on and verdict == "NEGOTIATE" else verdict


# Ціна-заглушка (28.09: «RAM 1x32Gb 2x16Gb DDR 4» за 1 € → «ВІДМІННО»): дешевше 10 € або 15% ринку — не ціна.
PLACEHOLDER_MIN, PLACEHOLDER_SHARE = 10.0, 0.15
# 10.10 (рішення користувача): набір з 4 планок (4×16, 4×32) — продаємо як дві пари 2×; 5% знижки за дві окремі продажі
# (довше, дві пересилки й пакування рахуються окремо). Раніше «4 планки — тип, що не купуємо» → такі набори пропускали.
QUAD_SHARE = 0.95
# 10.10 (рішення користувача): «бери», якщо за МЕДІАНОЮ свого сегмента лишається ≥ 50 € чистими і ≥ 20% на вкладене
# (раніше — 30% навіть при найдешевшій чверті продажів: з бюджетом ~1 000 € бот пропускав звичайні угоди на 40–60 €).
# «вигідно» — ≥ 80 €, «дуже вигідно» — ≥ 110 €. Мало карток → MIN_PROFIT 40 (домовились 10.10).
MIN_PROFIT, GOOD_PROFIT, EXC_PROFIT, MIN_ROI = 50.0, 80.0, 110.0, 0.20


# 14.10 (рішення користувача): заробіток і межі — від середини між швидким продажем (p25) і медіаною, а не від медіани:
# у сегментах з великим розкидом (DDR4 2×16 фірмові до 2666: 124 / 176 €) медіана завищувала заробіток; наш перший продаж —
# ~87% медіани. Після 5+ власних продажів — калібрування від них (крок 1). Ціни продажу в оголошеннях (sell.py) — не чіпаємо.
SALE_BASIS = 0.5


def sale_basis(p25: float, med: float, share: float = SALE_BASIS) -> float:
    """Ціна продажу, від якої рахуємо заробіток: між швидкою (p25) і медіаною."""
    return p25 + share * (med - p25)


# 28.10 (рішення користувача: «наш прокол — купили повільні планки, тепер важко здихатись; на DDR5 не поширюй — там своя
# гра»): повільна DDR4 (до 2666) — заробіток від ціни ШВИДКОГО продажу (p25). Наші №4/5/8 (2133/2400) куплені за ~100 €
# під середину 148 € і висять по 163–169 €, а реально такі йдуть по 120–150 € (наші продажі: 100, 118, 120, 149 €).
SLOW_DDR4_BASIS = 0.0
# 28.10 (уточнення користувача): «швидкий продаж, але не сильно занижений» — медіана п'яти найдешевших вживаних живих
# оголошень сегмента (TOP_USED, оновлюється щодня), не нижче p25 і не вище колишньої середини p25–медіана. Даних немає —
# чверть шляху від p25 до медіани.
SLOW_DDR4_FALLBACK = 0.25


def slow_basis(p25: float, med: float, tops: list | None) -> tuple[float, str]:
    """→ (ціна продажу для повільної DDR4, звідки)."""
    hi = sale_basis(p25, med)
    if tops and len(tops) >= 3:
        mid = statistics.median(sorted(tops)[:5])
        return min(max(mid, p25), hi), f"медіана 5 найдешевших зараз ≈ {mid:.0f} €"
    return sale_basis(p25, med, SLOW_DDR4_FALLBACK), "швидкий продаж + ¼ до медіани"


def caps_from(net: float) -> tuple[float, float, float]:
    """Чистими після продажу за медіаною → межі повної вартості купівлі: (бери, вигідно, дуже вигідно)."""
    return (min(net - MIN_PROFIT, net / (1 + MIN_ROI)), min(net - GOOD_PROFIT, net / 1.35), min(net - EXC_PROFIT, net / 1.5))


# Фірмові набори (Corsair, G.Skill, Kingston Fury…) продаються дорожче за звичайні планки з розібраних ПК, а швидкі
# (DDR5 від 6000, DDR4 від 2933 МГц) — дорожче за повільні: DDR5 2×16 фірмові 6000+ — 393 €, до 5600 — 326 € (11.10).
# Комірка «сегмент_швидкість» (від 8 продажів) → «сегмент» (від 5) → загальна база. Ціни (p25, медіана) — абсолютні з того
# ж заміру; множник до бази рахується сам, тож щоденна поправка price_refresh зсуває й сегменти.
BRANDED = re.compile(r"corsair|g\.?\s?skill|kingston\s*fury|hyperx|ballistix|teamgroup|t-force|patriot|viper|vengeance|trident|"
                     r"ripjaws|fury\s*beast|fury\s*renegade|dominator|lexar\s*ares|adata\s*xpg|xpg\s*lancer|flare\s*x|aegis|crucial\s*pro|"
                     r"predator\s*pallas|\bpallas\b", re.I)
SEG_PRICES = {   # 17.12.2026 — той самий замір, що й REAL_BASE
    ("ddr5", "udimm", False, 32, 2): {"brand": (400, 449), "oem": (346, 396), "brand_fast": (412, 452), "brand_slow": (356, 378),
                                      "oem_fast": (407, 438), "oem_slow": (314, 350)},
    ("ddr5", "udimm", False, 64, 2): {"brand": (715, 807), "oem": (573, 639), "brand_fast": (756, 850), "brand_slow": (655, 698)},
    ("ddr5", "udimm", False, 16, 2): {"brand": (216, 230), "oem": (180, 192), "oem_slow": (178, 190)},
    ("ddr5", "sodimm", False, 32, 2): {"oem": (291, 306)},
    ("ddr5", "sodimm", False, 64, 2): {"brand": (589, 600), "oem": (528, 626)},
    ("ddr4", "udimm", False, 32, 2): {"brand": (170, 187), "oem": (123, 136), "brand_fast": (176, 190), "brand_slow": (148, 156),
                                      "oem_fast": (148, 171), "oem_slow": (117, 130)},
    ("ddr4", "udimm", False, 64, 2): {"brand": (395, 426), "oem": (300, 333), "brand_fast": (396, 426), "oem_fast": (294, 334)},
    ("ddr4", "udimm", False, 64, 4): {"brand": (298, 330), "oem": (235, 250), "brand_fast": (311, 362), "brand_slow": (265, 299)},
    ("ddr4", "sodimm", False, 32, 1): {"oem_fast": (149, 155), "oem_slow": (146, 148)},
    ("ddr4", "sodimm", False, 32, 2): {"brand": (129, 136), "oem": (116, 132), "brand_fast": (138, 148), "brand_slow": (129, 130),
                                       "oem_fast": (124, 137), "oem_slow": (116, 129)},
    ("ddr4", "sodimm", False, 64, 2): {"brand": (317, 330), "oem": (294, 311), "oem_fast": (301, 312), "oem_slow": (294, 309)},
}
if os.getenv("RAM_PRICES_OFF") == "1":
    from frozen_prices import SEG_PRICES
SEGMENT = {k: {c: (v[0] / REAL_BASE[k]["p25"], v[1] / REAL_BASE[k]["med"]) for c, v in cells.items()}
           for k, cells in SEG_PRICES.items()}
FAST_FROM, SLOW_TO = {"ddr5": 6000, "ddr4": 2933}, {"ddr5": 5600, "ddr4": 2666}
_BARE_SPEED = re.compile(r"(?<![\d.,])(\d{4})(?![\d.,]|\s*(?:gb|tb|w\b|mah|zoll))", re.I)


def speed_bucket(gen: str, title: str, parsed: int | None) -> str | None:
    """«fast» / «slow» / None. Швидкість — з парсера, інакше голе число стандартної частоти («DDR5 32GB 6000»)."""
    sp = parsed
    if not sp:
        sp = next((int(m.group(1)) for m in _BARE_SPEED.finditer(title) if snap(gen, int(m.group(1))) == int(m.group(1))), None)
    if not sp or gen not in FAST_FROM:
        return None
    return "fast" if sp >= FAST_FROM[gen] else "slow"


def evaluate(title: str, price: float, shipping: float | None = None, vb: bool = False, _as_pairs: bool = False) -> dict:
    ship_in = SHIP_IN_RAM if shipping is None else shipping
    total_price = price
    p, reason = parse_title(title)
    if not p:
        return dict(verdict="UNKNOWN", reason=f"парсер не розпізнав назву: {reason}", title=title, price=total_price)
    ecc_udimm = bool(p.get("ecc_udimm"))
    if p["ecc"] and not ecc_udimm:
        return dict(verdict="SKIP", reason="ECC/серверна пам'ять — поза нашими прибутковими типами", title=title,
                    price=total_price, wrong_type=True)
    if p.get("mixed"):
        return dict(verdict="SKIP", reason="дві різні планки (різні бренди) — не заводський кіт, продається дешевше",
                    title=title, price=total_price, wrong_type=True)
    key = (p["gen"], p["form"], False if ecc_udimm else p["ecc"], p["total"], p["modules"])
    if p["modules"] == 1 and p.get("kit_word") and re.search(r"quad", title, re.I) and p["total"] % 4 == 0:
        p = dict(p, modules=4)   # «64GB DDR4 Quad-Kit» — 4 планки
        key = key[:4] + (4,)
    if p["modules"] == 4 and p["total"] // 4 <= 8:   # 18.10 (користувач): 4×8 — мало в кого 4 слоти, продається погано
        return dict(verdict="SKIP", reason=f"{p['gen'].upper()} {p['total']} ГБ з 4 планок по {p['total'] // 4} ГБ — не купуємо: "
                                           f"потрібні 4 слоти, продається погано (рішення 18.10)",
                    title=title, price=total_price, wrong_type=True)
    real = REAL.get(key)
    quad = None
    if (not real or _as_pairs) and p["modules"] == 4 and p["total"] % 4 == 0:
        quad = REAL.get(key[:3] + (p["total"] // 2, 2))
        if quad:
            real = dict(quad, p25=2 * quad["p25"], med=2 * quad["med"], st=quad["st"] / 2,
                        name=f"{quad['name'].split(' (')[0].replace(str(p['total'] // 2), str(p['total']), 1)} (4×{p['total'] // 4}) "
                             f"— продаси як 2 пари 2×{p['total'] // 4}")
    kit_unknown = False
    # Кількість планок не вказана: «32GB DDR5 Corsair» / «64GB Kit» майже завжди 2 планки (28.09: 7 з ~60 оголошень DDR5
    # на KA писали лише «32GB» і бот їх відкидав як «тип, що не купуємо»). «(1x64GB)» — точно одна, не вгадуємо.
    if p["modules"] == 1 and not p.get("explicit_single"):
        two = REAL.get(key[:4] + (2,))
        big = p["total"] > MAX_SINGLE_GB.get(p["gen"], 32) or p["total"] >= 32
        # 10.10: з новим типом DDR5 1×32 «32GB DDR5» лишається набором 2×16 (так частіше); інші — як раніше
        if two and (p.get("kit_word") or (big and (not real or key == ("ddr5", "udimm", False, 32, 1)))):
            real, kit_unknown = two, True
            key = key[:4] + (2,)   # далі (сегмент фірмовий / звичайні) — як для набору
    # 18.11 (рішення користувача): настільна (UDIMM) ОДНА планка — у ПК ставлять пари, одну беруть лише докупити: продається
    # повільно (Terapeak: DDR5 1×16 — 6% продано, 1×32 — 15%, кіт 2×16 — 19%). 16 ГБ і менше — не купуємо зовсім; більші —
    # від ціни ШВИДКОГО продажу (p25) і без «торгуйся». Ноутбучні одиночні (там часто один слот) — як були.
    desk_single = p["form"] == "udimm" and key[4] == 1
    if desk_single and p["total"] <= 16:
        return dict(verdict="SKIP", reason=f"{p['gen'].upper()} настільна, одна планка {p['total']} ГБ — не купуємо: "
                                           f"продається дуже повільно (рішення 18.11)",
                    title=title, price=total_price, wrong_type=True)
    if not real:
        return dict(verdict="SKIP",
                    reason=f"{p['gen'].upper()} {'ноутбучна' if p['form'] == 'sodimm' else p['form'].upper()} "
                           f"{p['total']} ГБ ({p['modules']} план.) — цей тип не купуємо: на eBay продається дешево "
                           f"або рідко (заміри 21–26.09)",
                    title=title, price=total_price, wrong_type=True)
    if ecc_udimm:   # ціни звичайної того ж об'єму × ECC_UDIMM_FACTOR: покупців менше (без Terapeak — обережно)
        real = dict(real, p25=round(real["p25"] * ECC_UDIMM_FACTOR), med=round(real["med"] * ECC_UDIMM_FACTOR),
                    name=real["name"].replace("UDIMM", "ECC UDIMM", 1))
    if price < max(PLACEHOLDER_MIN, PLACEHOLDER_SHARE * real["p25"]):
        return dict(verdict="SKIP", reason=f"ціна {price:.0f} € — заглушка («1 €», «VB»), а не справжня ціна",
                    title=title, price=total_price, wrong_type=False)
    sg = SEGMENT.get(key[:3] + (p["total"] // 2, 2) if quad else key[:2] + (False,) + key[3:])
    if sg:   # фірмовий набір чи звичайні планки, швидкі чи повільні — свої ціни продажу (ECC UDIMM — від звичайних)
        seg = "oem" if ecc_udimm else "brand" if BRANDED.search(title) else "oem"
        spd = speed_bucket(p["gen"], title, p.get("speed"))
        cell = f"{seg}_{spd}" if spd and f"{seg}_{spd}" in sg else seg if seg in sg else None
        fp, fm = sg[cell] if cell else (1.0, 1.0)
        if quad:
            quad = dict(quad, p25=round(quad["p25"] * fp), med=round(quad["med"] * fm))
            real = dict(real, p25=2 * quad["p25"], med=2 * quad["med"])
        else:
            real = dict(real, p25=round(real["p25"] * fp), med=round(real["med"] * fm))
        if not ecc_udimm:
            real["name"] = real["name"] + (" · фірмовий" if seg == "brand" else " · звичайні планки") + \
                ((f" · від {FAST_FROM[p['gen']]} МГц" if spd == "fast" else f" · до {SLOW_TO[p['gen']]} МГц")
                 if cell and "_" in cell else "")
    slow4 = p["gen"] == "ddr4" and speed_bucket(p["gen"], title, p.get("speed")) == "slow"
    qb = sale_basis(quad["p25"], quad["med"]) if quad else None
    rb = sale_basis(real["p25"], real["med"])
    if desk_single:   # 18.11: одна настільна планка — від ціни швидкого продажу
        rb = float(real["p25"])
        real = dict(real, name=real["name"] + f" · одна планка — рахую за швидким продажем ≈ {rb:.0f} €")
    if slow4:   # 28.10: повільна DDR4 — від цін, з якими ми в топ-3–5 найдешевших, а не від середини p25–медіана
        cell = ("oem" if ecc_udimm else "brand" if BRANDED.search(title) else "oem") + "_slow"
        kstr = "|".join(str(int(x) if isinstance(x, bool) else x) for x in (key[:3] + (p["total"] // 2, 2) if quad else key))
        tops = TOP_USED.get(kstr, {}).get(cell)
        if quad:
            qb, how = slow_basis(quad["p25"], quad["med"], tops)
        else:
            rb, how = slow_basis(real["p25"], real["med"], tops)
        real["name"] = real["name"] + f" · повільна — продаж ≈ {qb or rb:.0f} € ({how})"
    ad = AD_RATE if p["gen"] == "ddr4" else 0.0   # 31.10 (користувач): реклама — для всієї DDR4; DDR5 — поки без (своя гра)
    net_q = (QUAD_SHARE * 2 * (qb - costs(qb) - ad * qb) if quad   # дві продажі пар — кожна зі своїми витратами
             else rb - costs(rb) - ad * rb)
    cap, good, excellent = caps_from(net_q)
    cost = buy_cost(price, ship_in)
    profit_est = net_q - cost
    verdict = no_haggle(tier(cost, cap, good, excellent, vb, net_q), desk_single)
    brand_flag = "невідомий/сумнівний бренд" if (p["brand"] in NOISE_BRANDS or not p["brand"]) else p["brand"]
    # Одна планка (modules==1) — назва каже лише сумарний обсяг, і за текстом НЕМОЖЛИВО
    # перевірити, чи це справді одна фізична планка, чи продавець просто не написав "2x8"
    # для того самого числа (продавці часто пишуть лише підсумкову ємність). Фото рятує не
    # завжди (нове фото легко попросити, старе — ні), тож попереджаємо завжди для цих типів.
    single_module_warning = p["modules"] == 1 and not kit_unknown
    # 30.10 (користувач: «може вигідніше 2 по 2×16 ставити потім? таке теж треба рахувати, а не 4»): набір з 4 планок, для
    # якого є свої ціни (DDR4 4×16), — рахуємо й «двома парами» і беремо вигідніше
    if p["modules"] == 4 and not quad and not _as_pairs and REAL.get(key[:3] + (p["total"] // 2, 2)):
        alt = evaluate(title, price, shipping, vb, _as_pairs=True)
        if alt.get("net_q", -1e9) > net_q:
            return alt
    return dict(verdict=verdict, type=real["name"], price=total_price, cap=cap, good=good, excellent=excellent,
                quick_sale=real["p25"], median_sale=real["med"], sell_through=real["st"], profit_est=profit_est,
                net_q=net_q, brand=brand_flag, title=title, single_module_warning=single_module_warning,
                total=p["total"], kit_unknown=kit_unknown, buy_cost=cost, ship_in=ship_in, vb=vb,
                **({"slow_basis": round(qb or rb)} if slow4 else {}), **({"no_haggle": True} if desk_single else {}),
                **({"ecc_udimm": True, "notes": [ECC_UDIMM_NOTE]} if ecc_udimm else {}))


# ECC без буфера: оголошення eBay 04.10 — набори 2×16 DDR4-2666 ECC UDIMM від ~140 €, планки 60–130 € (ціни оголошень, не
# продажів); звичайна 2×16 продається за 141–161 €. Беремо звичайну −15%: покупців менше, продається повільніше.
ECC_UDIMM_FACTOR = 0.85
ECC_UDIMM_NOTE = ("ECC без буфера (UDIMM): у звичайних ПК зазвичай працює (AMD — з ECC, Intel — як звичайна), "
                  "купують і під сервери/NAS. Продавай з «ECC Unbuffered» у назві; оцінка — звичайна −15%.")


# Вердикти, на які йде картка. NEGOTIATE — понад стелю, але після реального торгу стає вигідним (див. HAGGLE_* нижче).
# «VB» (Verhandlungsbasis) — продавець сам готовий торгуватись: −10%; фіксована ціна — лише −5%.
SEND_VERDICTS = ("BUY-EXCELLENT", "BUY-GOOD", "BUY", "NEGOTIATE")
NEGOTIATE_UP, NEGOTIATE_UP_FIXED = 1.15, 1.08
# 13.10 (користувач): «торгуйся» — коли торг помітно міняє ВІДСОТОК: 120 → 100 € відчутно, а 300 → 280 € при +30–40 € ні
# (великі гроші в товарі на 2 тижні). Тепер — лише якщо після реального торгу (VB −10%, фіксована ціна −5%) заробіток
# ≥ 25% від вкладеного і ≥ 20 €. Раніше: будь-що до +15% понад стелю, тож на дорогих лотах після торгу лишалось ледь 20%,
# а дешеві (заробіток < 50 €) не приходили зовсім.
# 14.10 (користувач): німці скидають 10–15 € незалежно від суми — торг у євро, не у відсотках; і «торгуйся» лише коли
# після такого торгу це звичайне «бери» (≥ 50 € і ≥ 20%): заробіток 20–30 € не вартий зусиль.
HAGGLE_EUR = {True: 15.0, False: 10.0}   # VB / фіксована ціна


def tier(total: float, cap: float, good: float, excellent: float, vb: bool = False, net: float | None = None) -> str:
    """total — ПОВНА вартість покупки (товар + пересилка + Sicher bezahlen); net — чистими після продажу (для «торгуйся»)."""
    if total <= excellent:
        return "BUY-EXCELLENT"
    if total <= good:
        return "BUY-GOOD"
    if total <= cap:
        return "BUY"
    if net is None:   # старі виклики без чистого — колишня смуга понад стелю
        return "NEGOTIATE" if total <= cap * (NEGOTIATE_UP if vb else NEGOTIATE_UP_FIXED) else "SKIP"
    return "NEGOTIATE" if total - HAGGLE_EUR[bool(vb)] <= cap else "SKIP"


def cost_of(r: dict, item: float) -> float:
    """Повна вартість покупки за такою ціною в оголошенні (пересилка й Sicher bezahlen або самовивіз)."""
    return item + PICKUP_COST if r.get("pickup") else buy_cost(item, r.get("ship_in", 0.0))


def offer_price(r: dict) -> int | None:
    """Зустрічна ціна ТОВАРУ для «МОЖНА» і «ТОРГУЙСЯ». Ціль — повна вартість покупки ~10% нижче
    теперішньої, не нижче «добре», не вище стелі; з неї віднімаємо пересилку і Sicher bezahlen і
    округлюємо ВНИЗ до цілих 5 € — продавець бачить круглу суму, а разом виходить не більше цілі."""
    if r.get("verdict") not in ("BUY", "NEGOTIATE"):
        return None
    # 14.10: реальний торг — −15 € з VB, −10 € з фіксованою ціною (саме з цього рахується вердикт), кругла сума
    offer = int(5 * round((r["price"] - HAGGLE_EUR[bool(r.get("vb"))]) / 5))
    return offer if offer > 0 else None


# Ціна нижче третини ринку (28.09: «ADATA DDR5 2×8» за €30 при ринку €150–180 → «ВІДМІННО — БЕРИ»). Так буває,
# коли продавець не знає ціни, але частіше — помилка в назві (одна планка / інший тип), шахрай або «Suche».
TOO_CHEAP = 0.35


def too_cheap(r: dict) -> bool:
    return bool(r.get("quick_sale")) and r["price"] < TOO_CHEAP * r["quick_sale"]


def cheap_headline(r: dict, ebay: bool = False) -> str:
    pay = "оплата лише через eBay" if ebay else "лише «Sicher bezahlen»"
    return (f"⚠️ <b>ПІДОЗРІЛО ДЕШЕВО — {100 * r['price'] / r['quick_sale']:.0f}% ринку</b>: помилка в назві чи шахрай? "
            f"Перевір фото етикетки, {pay}." if too_cheap(r) else "")


# Що продавець уже написав в описі (сторінку оголошення бот і так відкриває для перевірки на шахраїв) —
# про це не питаємо, а на картці показуємо. Вирази вузькі: «ohne Gewähr» (юридична формула) — не «не тестовано».
_DESC_BROKEN = re.compile(r"funktioniert nicht|nicht funktionsfähig|\bdefekt|kaputt|startet nicht|kein bild|"
                          # симптоми без слова «defekt» (27.09: «geht nach 5–30 Minuten von alleine aus … an Bastler»)
                          r"geht\s+(?:\w+\s+){0,3}(?:von\s+)?(?:alleine|allein|selbst|einfach)\s+(?:\w+\s+)?aus|"
                          r"schaltet\s+sich\s+(?:\w+\s+){0,4}(?:ab|aus)\b|(?:für|an|als)\s+bastler|bastlerware|"
                          r"überhitz|blue\s?light|blaue[sn]?\s+licht|stürzt\s+(?:\w+\s+){0,2}ab|hängt\s+sich\s+(?:\w+\s+)?auf|"
                          r"liest\s+keine|zieht\s+(?:die\s+)?dis[ck]s?\s+nicht|kein\s+(?:ton|signal)|"
                          # «lediglich das Laufwerk streikt» (eBay 29.09)
                          r"\bstreikt|laufwerk\s+(?:\w+\s+){0,2}(?:geht\s+nicht|spinnt)|"
                          # 17.10 (KA 3543763957, «дуже вигідно»): «Selten kam es zu Abstürzen … da die Windows-Speicherdiagnose
                          # Probleme feststellen konnte» — несправна пам'ять без слова «defekt»
                          r"\babst[üu]rz\w*|blue\s?screen\w*|\bbsod\b|\binstabil|friert\s+(?:\w+\s+){0,2}ein\b|"
                          r"(?:probleme?|fehler)\s+(?:\w+\s+)?(?:fest(?:stellen|gestellt|stellte)|gefunden|finden|erkannt|angezeigt|gemeldet)",
                          re.I)
_DESC_UNTESTED = re.compile(r"ungetestet|nicht getestet|ungeprüft|nicht geprüft|(?:kann|konnte)\s+(?:\w+\s+)?nicht\s+test|"
                            # «Absolut keine Ahnung ob der Riegel funktioniert … kein System zum testen» (eBay 29.09)
                            r"keine\s+ahnung,?\s+ob|kein\w*\s+(?:\w+\s+)?(?:system|pc|rechner|mainboard)\s+(?:\w+\s+)?zum\s+test|"
                            r"nicht\s+(?:mehr\s+)?ausprobiert|ohne\s+gew[äa]hr,?\s+ob", re.I)
_DESC_WORKS = re.compile(r"getestet|funktioniert|funktionsfähig|einwandfrei|fehlerfrei|problemlos|memtest|"
                         r"läuft\s+(?:stabil|super|perfekt|top|ohne)|keine\s+(?:probleme|fehler|mängel)|"
                         # 11.10: «wegen Upgrade ausgebaut», «lief bis zuletzt im Gaming-PC» — справна, не питаємо
                         r"aufgerüstet|upgrade|lief(?:en)?\s+(?:\w+\s+){0,3}(?:stabil|ohne|bis)|bis\s+zuletzt|"
                         r"im\s+(?:täglichen\s+)?(?:betrieb|einsatz)", re.I)
# 11.10: довго користувався / вийняв з ПК — чек не питаємо («18 Monate genutzt», «seit 2022», «aus meinem PC»)
_DESC_LONG_USE = re.compile(r"\b\d+\s*(?:monat|jahr)(?:e|en)?\b|seit\s+(?:\d{4}|\w+\s+(?:jahr|monat))|"
                            r"(?:jahre?|monate?)\s+(?:lang\s+)?(?:genutzt|benutzt|im\s+einsatz|verbaut)|"
                            r"aus\s+(?:meinem|einem|unserem)\s+(?:\w+\s+)?(?:pc|rechner|computer|laptop|notebook)|ausgebaut", re.I)
_DESC_NO_RECEIPT = re.compile(r"\b(?:keine?n?|ohne)\s+(?:\w+\s+)?(?:rechnung|kaufbeleg|quittung|kassenbon)|"
                              r"rechnung\s+(?:ist\s+)?(?:nicht|leider nicht)", re.I)
_DESC_RECEIPT = re.compile(r"rechnung|kaufbeleg|quittung|kassenbon|kaufnachweis", re.I)


# Несправне не купуємо зовсім (рішення 27.09: ремонт консолей не робимо). «keine Defekte», «nicht defekt»,
# «Controller defekt» у наборі з робочою консоллю — НЕ дефект самого товару.
_NEG_BEFORE = re.compile(r"(?:kein\w*|ohne|nicht|nie|frei\s+von|\b0)\s+(?:\w+\s+){0,2}$", re.I)
_PART_BEFORE = re.compile(r"(?:controller|joy-?con\w*|fernbedienung|kabel|ovp|verpackung|karton|hülle|dock\w*)\W+(?:\w+\W+){0,2}$", re.I)


def broken_reason(desc: str | None) -> str | None:
    """Фрагмент опису, де продавець пише про несправність самого товару, або None."""
    for m in _DESC_BROKEN.finditer(desc or ""):
        before = desc[max(0, m.start() - 40):m.start()]
        if _NEG_BEFORE.search(before):   # «kein Überhitzen», «keine Defekte», «nicht defekt» (28.09)
            continue
        if m.group(0).lower().startswith("defekt") and _PART_BEFORE.search(before):
            continue
        return desc[max(0, m.start() - 30):m.end() + 20].strip()
    return None


# ---- уточнення за описом (28.09, контрольний прохід по 395 свіжих оголошеннях підписок) ----
# Назва часто неповна: «DDR5 RAM 16gb» — а в описі «mein alter Laptop RAM»; «32GB DDR4 RAM» — «bestehend aus 4x 8GB»;
# «SK hynix 2x 32 GB … 239 €» — «Preis für einen Speicherriegel»; «XBOX Series X 1TB» — «ich suche …».
_D_WANTED = re.compile(r"^\W{0,5}(?:hallo\W+|moin\W+|hi\W+)?(?:ich\s+)?such(?:e|en)\b|\bich\s+suche\s+(?:eine|einen|ein|die|den)\b",
                       re.I)
_D_PER_UNIT = re.compile(r"preis\s+(?:ist\s+)?(?:pro|je|für\s+(?:einen|ein|eine|1))\s+(?:riegel|stück|modul|stick|speicherriegel)|"
                         r"\d+\s*(?:€|eur\w*)\s*(?:\w+\s+){0,2}(?:je|pro)\s+(?:riegel|stück|modul|stick)\b|"
                         r"(?:je|pro)\s+(?:riegel|stück|modul|stick)\s*(?:\w+\s+){0,2}\d+\s*(?:€|eur)|"
                         r"einzelpreis|stückpreis|preis\s+pro\s+stück|"
                         # 28.10 (користувач: «ціна за одну планку вказана — ледь не купив»): «Der Preis gilt für ein 32gb Ram!»
                         r"preis\s+(?:gilt|ist|versteht\s+sich|bezieht\s+sich)\s+(?:nur\s+)?(?:auf|für|pro|je)\s+"
                         r"(?:ein(?:en|e|s)?|1|einzelne[nrs]?|den|das|die)\s+(?:[\w-]+\s+){0,2}"
                         r"(?:riegel|stück|modul|stick|ram|speicher\w*|\d+\s*gb\w*)\b|"
                         r"(?:pro|je)\s+(?:\d+\s*gb\s+)?(?:ram|speicherriegel|einzelnen?\s+riegel)\b|"
                         r"\b(?:einzeln|einzelverkauf|auch\s+einzeln)\b|"
                         # 13.11 (EU-пошук; користувач: «срочно, перевір» — 2×32 DDR5 з Італії за 390 €, а в описі «prezzo
                         # riferito al singolo banco» / «the price listed is for a single module»): англ., італ., фр., ісп.
                         r"price\s+(?:\w+\s+){0,2}(?:is\s+)?(?:for|per)\s+(?:a\s+|one\s+|1\s+|each\s+|the\s+)?(?:single\s+)?"
                         r"(?:module|stick|piece|unit|dimm|ram)\b|\bprice\s+each\b|\bsold\s+(?:separately|individually)\b|"
                         r"\d+\s*(?:€|eur\w*)\s*(?:per|each|for\s+one)\s+(?:module|stick|piece)\b|"
                         r"prezzo\s+(?:\w+\s+){0,2}(?:al|per|a|ad)\s+(?:singol[oa]|un[oa]?|1|ogni|ciascun[oa]?)\s+(?:\w+\s+)?"
                         r"(?:banco|banchi|modulo|pezzo|stick|ram)\b|\d+\s*(?:€|euro)\s*(?:cad(?:auno|\.)|al\s+pezzo|a\s+banco)|"
                         r"prix\s+(?:\w+\s+){0,2}(?:par|pour)\s+(?:une?\s+|1\s+|chaque\s+)?(?:seule?\s+)?"
                         r"(?:barrette|module|pi[eè]ce|unit[eé])\b|prix\s+unitaire|\bvendu\w*\s+[àa]\s+l'unit[eé]|"
                         r"\d+\s*(?:€|euros?)\s*(?:la|par)\s+barrette|"
                         r"precio\s+(?:\w+\s+){0,2}(?:por|de|para)\s+(?:una?\s+|1\s+|cada\s+)?(?:sol[oa]\s+)?"
                         r"(?:unidad|m[oó]dulo|pieza|memoria)\b|precio\s+unitario|\d+\s*(?:€|euros?)\s*(?:por|cada)\s+(?:unidad|m[oó]dulo)",
                         re.I)
# 28.10: у назві кіт («(64GB Kit) 2x 32GB»), а опис — про ОДНУ планку («dieses Modul», «Der Riegel ist …», «ein … modul»)
# і жодного слова про пару — ціна, найімовірніше, за одну. Множник — кількість планок з назви.
_D_ONE_STICK = re.compile(r"\bdieses?\s+(?:[\w-]+\s+)?(?:modul|riegel|stick)\b|\bder\s+riegel\s+(?:ist|war|wurde|läuft|lief|hat)\b|"
                          r"\bdas\s+(?:[\w-]+\s+)?modul\s+(?:ist|war|wurde|läuft|lief|hat)\b|"
                          r"\bein(?:en|es)?\s+(?:[\w-]+\s+){0,2}[\w-]*(?:modul|riegel)\b(?!\s*(?:aus|von|eines)\s)", re.I)
_D_MANY_STICKS = re.compile(r"\bbeide\w*|\bzwei\b|\b[2-8]\s*(?:x|×|\*|stück|stk|riegel|module)|\bpaar\b|\bkit\b|\bset\b|"
                            r"\bdie\s+(?:riegel|module|sticks)\b|\bmodule\s+(?:sind|waren|laufen)|\briegel\s+(?:sind|waren|laufen)",
                            re.I)


def one_stick_only(desc: str) -> bool:
    """Опис говорить лише про одну планку і жодного разу — про кілька."""
    d = desc or ""
    return bool(_D_ONE_STICK.search(d)) and not _D_MANY_STICKS.search(d)


# Речення опису про ціну (не «Neupreis / UVP»): у картку дослівно — щоб умови ціни було видно одразу, навіть коли ШІ мовчить
_D_PRICE_SENT = re.compile(r"[^.!?\n]*\b(?:preis|einzeln|pro\s+(?:stück|riegel|modul)|je\s+(?:stück|riegel|modul)|zusammen|"
                           r"nur\s+(?:im\s+)?(?:set|paar|kit))\b[^.!?\n]*[.!?]?", re.I)


def price_quote(desc: str | None) -> str | None:
    for m in _D_PRICE_SENT.finditer(desc or ""):
        s = m.group(0).strip()
        if s and not _D_NEW_PRICE.search(s) and not re.search(r"(?i)neupreis|\bnp\b|uvp|preisvorschl|festpreis|"
                                                              r"preis\s*(?:ist\s*)?(?:vb|verhandelbar)|preise?\s+inkl", s):
            return s[:140]
    return None
# 15.10: «4 x 16GB RAM» за 84 € — а в описі «1 x 16GB … Set mit: 4 x 16GB (64GB RAM) -> EUR 329,00»: 84 € — за одну планку.
# Ціна набору з опису (той самий обсяг, що в назві) — справжня ціна; «NP / UVP / Neupreis / bezahlt» — не ціна продажу.
_D_SET_PRICE = re.compile(r"(\d)\s*[x×]\s*(\d{1,3})\s*gb[^€\n]{0,60}?(?:(?:€|eur\w*)\s*(\d{2,4})(?:[.,]\d{2})?\b|"
                          r"\b(\d{2,4})(?:[.,]\d{2})?\s*(?:€|eur))", re.I)
_D_NEW_PRICE = re.compile(r"(?:neupreis|\bnp\b|uvp|damals|bezahlt|gekauft\s+für|kostete|original\s*preis)[^.\n]{0,25}$", re.I)


def _title_modules(res: dict) -> int:
    """Скільки планок ми порахували з назви («DDR5 UDIMM 64 ГБ (2×32) кіт» → 2)."""
    m = re.search(r"\((\d)×\d+\)", res.get("type") or "")
    return int(m.group(1)) if m else (2 if res.get("kit_unknown") else res.get("modules") or 1)


def desc_set_price(desc: str, total: int) -> tuple[int, int, float] | None:
    """Опис → (планок, ГБ на планку, ціна) для набору того ж обсягу, що в назві; None — немає."""
    for m in _D_SET_PRICE.finditer(desc or ""):
        n, per = int(m.group(1)), int(m.group(2))
        if n * per != total or _D_NEW_PRICE.search((desc or "")[max(0, m.start() - 40):m.start()]):
            continue
        return n, per, float(m.group(3) or m.group(4))
    return None


_D_LAPTOP = re.compile(r"so-?\s?dimm|(?:für|aus|im|in)\s+(?:\w+\s+){0,2}(?:laptop|notebook)|laptop-?(?:ram|speicher)|"
                       r"notebook-?(?:ram|speicher)", re.I)
_D_NOT_LAPTOP = re.compile(r"(?:nicht|kein\w*)\s+(?:\w+\s+){0,2}(?:für\s+)?(?:laptop|notebook)|desktop|\budimm", re.I)
_D_SINGLE = re.compile(r"\b1\s*x\s*(\d{1,3})\s?gb|\bein(?:en|zelne[nr]?|zeln)?,?\s+(?:[\w-]+,?\s+){0,2}[\w-]*(?:riegel|modul|stick)\b|"
                       r"einzelner|einzelnes", re.I)
_D_KIT = re.compile(r"(?<![\d.])([2-8])\s*(?:x|mal|\*)\s*(\d{1,3})\s?gb", re.I)


# Консоль без моделі в назві (29.09, KA: «Xbox zu verkaufen» €250, «Switch Nintendo» €250, «Nintendo Spielkonsole» €190) —
# модель часто лише в описі. Беремо її, тільки якщо в описі згадана рівно ОДНА модель і жодної іншої.
CONSOLE_NO_MODEL = re.compile(r"\bx-?box\b|\bswitch\b|nintendo|playstation|\bps\b|spielkonsole|\bkonsole\b", re.I)
_DESC_MODELS = [("Xbox Series X", r"serie[sn]?\s*x\b"), ("", r"serie[sn]?\s+s\b|series-s|xbox\s*one|\bone\s*[xs]\b|xbox\s*360"),
                ("PS5", r"\bps\s?-?5\b|playstation\s*-?5"), ("", r"\bps\s?-?[34]\b|playstation\s*-?[34]|portal|\bpro\b|\bvr\s?2?\b"),
                ("Nintendo Switch 2", r"switch\s?2\b"),
                ("", r"switch\s*(?:oled|lite|v\s?[12]\b|1\b)|\boled\b|\blite\b|wii|3ds")]


def model_from_desc(title: str, desc: str | None) -> str | None:
    """Назва без моделі консолі + опис → назва моделі для повторної оцінки, або None (не видно / кілька моделей)."""
    if not desc or not CONSOLE_NO_MODEL.search(title or ""):
        return None
    found = {name for name, rx in _DESC_MODELS if re.search(rx, desc, re.I)}
    return next(iter(found)) if len(found) == 1 and "" not in found else None


_D_SWITCH_INCOMPLETE = re.compile(r"\bohne\s+(?:(?:das|den|die|jegliche[sn]?)\s+)?(?:zubeh[öo]r\b(?!\s+ist)|dock\b(?!\s+möglich)|"
                                  r"joy-?\s?cons?\b(?!\W*drift)|ladekabel\b|netzteil\b)|\bnur\s+(?:das\s+)?tabl?ett?\b", re.I)
# Слабкі ознаки в назві («Nintendo Switch gebraucht», «… Edition») — консоль лише якщо опис це підтверджує (pass 12)
_D_CONSOLE_PROOF = re.compile(r"konsole\b|console|\bdock\w*|joy-?\s?cons?|handheld-?konsole|hac-?\d|\bv[12]\b|tablet|"
                              r"netzteil|netzkabel|ladekabel|ladegerät|ladestation|\bhdmi|\bcontroller\w*|\bstation\b", re.I)
_D_GAME = re.compile(r"spielmodul|cartridge|\bmodul\b|spielkarte\w*|nur\s+(?:das\s+)?spiel\b|\bdownload-?code|\bhülle\s+und\s+spiel",
                     re.I)
# «Konsole nicht enthalten», «nicht Teil des Angebots», «kompatibel mit … OLED», «Handheld-Modus», «an die Konsole angeschlossen»
_D_NO_CONSOLE = re.compile(r"konsole\s+(?:ist\s+|sind\s+|wird\s+)?(?:nicht|kein\w*)\s+(?:\w+\s+){0,3}"
                           r"(?:enthalten|dabei|teil\b|inklusive|mitverkauft|im\s+lieferumfang)|"
                           r"ohne\s+(?:die\s+)?konsole\b|nicht\s+die\s+konsole\b(?!,?\s*sondern)|\bnur\s+(?:das\s+)?spiel\b|"
                           r"\bnur\s+das\s+modul\b|für\s+(?:die\s+)?joy-?\s?cons?\b|"
                           r"(?:für|kompatibel\s+mit)\s+(?:die\s+|der\s+|deine\s+|ihre\s+)?(?:ps\s?5|playstation\s*5|xbox[\w\s]{0,10}|"
                           r"switch[\w\s]{0,6})\s*-?\s*konsole", re.I)


def _console_proof_ok(d: str) -> bool:
    """Опис підтверджує, що продається консоль: ≥1 доказ без заперечення; якщо є «Modul/Spielkarte» — ≥2 різні докази."""
    if _D_NO_CONSOLE.search(d):
        return False
    hits = {m.group(0).lower()[:5] for m in _D_CONSOLE_PROOF.finditer(d)}
    return len(hits) >= (2 if _D_GAME.search(d) else 1)


def refine_by_desc(res: dict, title: str, price: float, vb: bool, desc: str | None, evaluate_fn) -> dict:
    """Перерахунок з урахуванням опису. Повертає новий результат (або той самий, якщо опис нічого не змінює)."""
    d = desc or ""
    if res.get("verdict") not in SEND_VERDICTS:
        return res
    # слабкі ознаки консолі в назві — без підтвердження в описі (або без опису взагалі) не шлемо
    if res.get("needs_console_proof") and not _console_proof_ok(d):
        return dict(verdict="SKIP", reason="з назви й опису не видно, що це консоль (схоже на гру / аксесуар)", title=title,
                    price=price)
    if not d:
        return res
    if _D_WANTED.search(d[:120]):
        return dict(verdict="SKIP", reason="це оголошення «шукаю», а не продаж", title=title, price=price)
    srv = SERVER_DESC.search(d) if "total" in res else None
    if srv and not NOT_SERVER.search(d):   # 03.10: у назві «PC4-2666V», в описі HMA82GR7… — серверна, хоч і «für PC»
        return dict(verdict="SKIP", reason=f"за описом — серверна пам'ять (Registered ECC, «{srv.group(0).strip()}»): "
                                           "у звичайний ПК не піде, продається дешево", title=title, price=price, wrong_type=True)
    # Switch лише планшетом: «Lieferung ohne Joycons, Dock und Ladekabel», «kommt ohne Zubehör» (eBay 29.09); Lite — завжди без дока
    if "Switch" in res.get("type", "") and "Lite" not in res.get("type", "") and _D_SWITCH_INCOMPLETE.search(d):
        return dict(verdict="SKIP", reason="за описом — лише планшет, без дока / Joy-Con / зарядки", title=title, price=price)
    extra = []
    is_ram = "total" in res
    if is_ram:
        total = res["total"]
        k = next(((int(n), int(m)) for n, m in _D_KIT.findall(d) if int(n) * int(m) == total), None)
        if k:
            extra.append(f"{k[0]}x{k[1]}GB")
        elif (res.get("kit_unknown") or res.get("single_module_warning")) and _D_SINGLE.search(d):
            extra.append(f"1x{total}GB")
        if "SO-DIMM" not in res.get("type", "") and _D_LAPTOP.search(d) and not _D_NOT_LAPTOP.search(d):
            extra.append("SO-DIMM")
    new_price = price
    sp = desc_set_price(d, res["total"]) if is_ram else None
    if sp and sp[2] > price + 15:   # у назві — ціна однієї планки, весь набір — дорожче
        new_price = sp[2]
        if not extra:
            extra.append(f"{sp[0]}x{sp[1]}GB")
    elif _D_PER_UNIT.search(d) or (is_ram and _title_modules(res) >= 2 and one_stick_only(d)):
        mods = int(extra[0].split("x")[0]) if extra and "x" in extra[0] and not extra[0].startswith("SO") else \
            (2 if res.get("kit_unknown") else _title_modules(res))
        new_price = price * max(mods, 2)
    if not extra and new_price == price:
        return res
    new = evaluate_fn(title + " " + " ".join(extra), new_price, vb=vb)
    if new.get("verdict") == "SKIP" and not new.get("reason"):
        new["reason"] = "за описом — інший тип або ціна"
    new["refined"] = ", ".join(extra + ([f"ціна за штуку → разом {new_price:.0f} €"] if new_price != price else []))
    if sp and new_price == sp[2]:
        new["reason"] = (f"за описом {price:.0f} € — ціна однієї планки; {sp[0]}×{sp[1]} ГБ — {sp[2]:.0f} €"
                         + (" (не вигідно)" if new.get("verdict") == "SKIP" else ""))
    elif new_price != price:   # 28.10: «Der Preis gilt für ein 32gb Ram!» — щоб у лозі й картці було видно чому
        q = price_quote(d)
        new["reason"] = (f"за описом {price:.0f} € — ціна за одну планку, увесь набір ≈ {new_price:.0f} €"
                         + (f" («{q[:80]}»)" if q else "") + (" — не вигідно" if new.get("verdict") == "SKIP" else ""))
    return new


def desc_facts(desc: str | None, r: dict | None = None) -> dict:
    """Опис → {works: True/False/None, receipt: True/False/None, kit_ok: bool}. None — опис не згадує."""
    d = desc or ""
    works = (False if broken_reason(d) or _DESC_UNTESTED.search(d)
             else True if _DESC_WORKS.search(d) else None)
    receipt = False if _DESC_NO_RECEIPT.search(d) else True if _DESC_RECEIPT.search(d) else None
    kit_ok = False
    if r and r.get("total"):
        t = r["total"]
        if r.get("kit_unknown"):
            kit_ok = bool(re.search(rf"\b2\s*[x×]\s*{t // 2}\s*gb|\b(?:zwei|2)\s+(?:riegel|module|stück)", d, re.I))
        elif r.get("single_module_warning"):
            kit_ok = bool(re.search(rf"\b1\s*[x×]\s*{t}\s*gb|\bein(?:en|zelner)?\s+(?:riegel|modul)", d, re.I))
    return dict(works=works, receipt=receipt, kit_ok=kit_ok)


def is_console(r: dict) -> bool:
    return r.get("brand") in ("Sony", "Microsoft", "Nintendo")


def candidate_questions(r: dict, du: bool = True) -> list[str]:
    """Усі питання, що можуть знадобитись (без огляду на опис) — для Gemini, яка сама відкидає зайві (seller_msg.py)."""
    q = []
    if r.get("single_module_warning"):
        q.append(f'Ist es genau EIN Riegel mit {r["total"]} GB?')
    elif r.get("kit_unknown"):
        q.append(f'Sind es 2x{r["total"] // 2} GB oder mehr Riegel?')
    if too_cheap(r) and r.get("item_acc", "den RAM") == "den RAM":
        q.append("Kannst du ein Foto vom Aufkleber schicken?" if du else "Können Sie ein Foto vom Aufkleber schicken?")
    q.append(r.get("check_q", "Lief er fehlerfrei?"))
    if is_console(r):   # 11.10: чек — лише для консолей (крадені); за б/у пам'ять його ніхто не має і не питає
        q.append("Hast du noch die Rechnung?" if du else "Gibt es noch eine Rechnung?")
    return q


def _questions(r: dict, du: bool = True) -> list[str]:
    """Запасний варіант без Gemini: лише питання, на які опис не відповів."""
    f, d = desc_facts(r.get("desc"), r), r.get("desc") or ""
    skip = set()
    if f["kit_ok"]:
        skip |= {q for q in candidate_questions(r, du) if "Riegel" in q}
    if f["works"] is not None:
        skip.add(r.get("check_q", "Lief er fehlerfrei?"))
    if f["receipt"] is not None or _DESC_LONG_USE.search(d):
        skip |= {q for q in candidate_questions(r, du) if "Rechnung" in q}
    return [q for q in candidate_questions(r, du) if q not in skip]


def _pron(what: str) -> str:
    return {"den": "ihn", "die": "sie", "das": "es"}.get(what.split()[0].lower(), "es")


def buyer_message(r: dict, offer: int | None = None) -> str:
    """Текст продавцю на KA (німецькою, ≤256 символів — ліміт кнопки «копіювати» в Telegram).
    Спершу рішення (беру, зарезервуй), потім умови, в кінці лише питання, на які опис не відповів. 11.10: звучить як
    людина («ich würde … gern nehmen», на «du», як заведено на KA), а з Gemini — ще й з урахуванням опису (seller_msg.py).
    «Ще в наявності?» не питаємо: зняте оголошення продавець і так закриває або ставить «Reserviert»."""
    what = r.get("item_acc", "den RAM")
    pron = _pron(what)
    price_part = f" für {offer} €" if offer is not None else ""
    head = f"Hallo, ich würde {what} gern{price_part} nehmen – reservierst du {pron} mir?"
    if r.get("pickup"):
        head = f"Hallo, ich würde {what} gern{price_part} nehmen."
        terms = "Ich kann heute oder morgen in Hamburg abholen und bar zahlen – wann passt es dir?"
    else:
        terms = 'Ich zahle gleich per „Sicher bezahlen", Versand und Gebühr übernehme ich.'
    parts = [head, terms, *_questions(r), "Viele Grüße"]
    while len(" ".join(parts)) > 256 and len(parts) > 3:   # задовге — спершу жертвуємо останнім питанням (чек)
        parts.pop(-2)
    text = " ".join(parts)
    import seller_msg
    goal = (f"Say you'd like to buy {what} for {offer} € and would buy right away." if offer is not None
            else f"Say you'd like to buy {what} at the listed price and would buy right away.")
    terms_en = ("Say you can pick it up in Hamburg today or tomorrow and pay cash; ask when it suits them." if r.get("pickup")
                else 'Say you pay right away via "Sicher bezahlen" (use exactly these words) and cover shipping and the fee.')
    return seller_msg.humanize(r, offer, text, "ka", goal, terms_en, _questions(r), not r.get("pickup"))


def offer_template(r: dict) -> str | None:
    """Другий текст (із пропозицією ціни) — лише для «МОЖНА»: там можна й купити як є.
    «ТОРГУЙСЯ» (29.09, прохання користувача): один текст, одразу зі знижкою — див. seller_template."""
    o = offer_price(r)
    return None if o is None or r.get("verdict") == "NEGOTIATE" else buyer_message(r, o)


def seller_template(r: dict) -> str:
    o = offer_price(r) if r.get("verdict") == "NEGOTIATE" else None
    return buyer_message(r, o)


def plain_text_needed(r: dict) -> bool:
    """04.10 (прохання користувача): з «Direkt kaufen» купуєш кнопкою «Kaufen» — звичайний текст продавцю і його кнопка
    зайві; лишається лише текст зі знижкою («МОЖНА» / «ТОРГУЙСЯ»)."""
    return not (r.get("buy_now") and r.get("verdict") != "NEGOTIATE")


def card_seller_text(r: dict) -> str | None:
    """Текст для кнопки «скопіювати» під карткою: None — кнопки немає."""
    return seller_template(r) if plain_text_needed(r) else None


def desc_line(r: dict) -> str | None:
    """Рядок на картку: що продавець сам написав в описі."""
    if r.get("desc") is None:
        return None
    f = desc_facts(r["desc"], r)
    bits = []
    if f["works"] is True:
        bits.append("✓ пише, що справне / протестоване")
    elif f["works"] is False:
        bits.append("⚠️ пише, що НЕ тестоване або з дефектом")
    if f["receipt"] is True:
        bits.append("🧾 є чек")
    elif f["receipt"] is False:
        bits.append("без чека")
    if f["kit_ok"]:
        bits.append("✓ кількість планок вказана")
    q = price_quote(r["desc"])
    return ("📝 В описі: " + (" · ".join(bits) if bits else "нічого про справність і чек — питання в тексті")
            + (f"\n💬 Про ціну: «{q}»" if q else ""))


def _speed_label(st: float) -> str:
    if st >= 30:
        return "продається швидко"
    if st >= 15:
        return "продається помірно"
    return "продається повільно"


def _item_cap(r: dict, key: str) -> int:
    """Стеля як ціна В ОГОЛОШЕННІ (пересилку й Sicher bezahlen уже враховано)."""
    return int(item_for(r, r[key]))


def eur(x: float) -> str:
    """+42 € / −5 € — заробіток зі знаком."""
    return f"{'+' if x >= 0 else '−'}{abs(x):.0f} €"


def gain(profit: float, cost: float | None) -> str:
    """«+42 € (+33%)» — заробіток і відсоток від вкладеного."""
    return eur(profit) + (f" ({'+' if profit >= 0 else '−'}{abs(100 * profit / cost):.0f}%)" if cost else "")


def verdict_head(r: dict) -> str:
    """10.10: перший рядок — рішення і заробіток; 14.10: коротко, торг — окремим рядком у блоці грошей."""
    if r["verdict"] == "NEGOTIATE":
        return f"💬 <b>ТОРГУЙСЯ</b> · зараз {gain(r['profit_est'], r.get('buy_cost'))}"
    if r.get("unverified"):   # 23.10: дешево, а фото не підтвердили товар — спершу перевір
        return f"🟠 <b>СПЕРШУ ПЕРЕВІР</b> · якщо справжнє — {gain(r['profit_est'], r.get('buy_cost'))}"
    tag = {"BUY-EXCELLENT": "🟢🟢 <b>ДУЖЕ ВИГІДНО</b>", "BUY-GOOD": "🟢 <b>ВИГІДНО</b>", "BUY": "🟡 <b>БЕРИ</b>"}[r["verdict"]]
    return f"{tag} · <b>{gain(r['profit_est'], r.get('buy_cost'))}</b>"


# 14.10 (крок 8, користувач: «інформація зливається в суцільний текст»): картка — три блоки через порожній рядок:
# що це (рішення, назва, тип) → гроші (ціна, торг, межі, продаж) → перевірки (ризик, опис, фото, попередження) у цитаті.
def checks_block(lines: list[str]) -> str:
    return "<blockquote>" + "\n".join(lines) + "</blockquote>" if lines else ""


def add_check(text: str, line: str) -> str:
    """Дописати рядок у блок перевірок (рядок «📷 …» після фото-перевірки); блоку немає — окремим абзацом."""
    if text.endswith("</blockquote>"):
        return text[:-len("</blockquote>")] + "\n" + line + "</blockquote>"
    return text + "\n\n" + line


def card(head: list[str], money: list[str], checks: list[str]) -> str:
    return "\n\n".join(x for x in ("\n".join(head), "\n".join(money), checks_block(checks)) if x)


def warn_lines(r: dict) -> list[str]:
    """Попередження, які варто бачити одразу (опис, одна планка / скільки планок, нотатки оцінювача)."""
    from html import escape
    out = []
    if desc_line(r):
        out.append(escape(desc_line(r)))
    if desc_facts(r.get("desc"), r)["kit_ok"]:
        pass   # продавець уже написав в описі, скільки планок
    elif r.get("single_module_warning"):
        out.append(f"⚠️ Перевір, що це <b>одна</b> планка на {r['total']} ГБ")
    elif r.get("kit_unknown"):
        out.append(f"⚠️ Скільки планок — не вказано: бери лише <b>2×{r['total'] // 2} ГБ</b> (4×{r['total'] // 4} — дешевше)")
    out += [f"⚠️ {escape(n)}" for n in r.get("notes", [])]
    return out


def format_html(r: dict) -> str:
    """10.10 (прохання користувача): коротка картка — рішення й заробіток, назва, ціна → разом, пропозиція, межі, продаж,
    попередження. Тексти продавцю — лише в кнопках «📋» під карткою (build_keyboard), не в тексті. Лише для BUY* / NEGOTIATE."""
    from html import escape

    offer = offer_price(r)
    cost = r.get("buy_cost")
    price = f"💶 <b>{r['price']:.0f} €</b>" + (" VB" if r.get("vb") else "")
    if cost:
        price += (f" · 🚶 самовивіз → з дорогою {cost:.0f} €" if r.get("pickup") else f" → разом {cost:.0f} €")
    if r.get("buy_now") and r["verdict"] != "NEGOTIATE":
        price += " · ⚡ Direkt kaufen"
    head = [verdict_head(r), *([cheap_headline(r)] if too_cheap(r) else []),
            f"<i>{escape(r['title'][:90])}</i>", escape(r["type"])]
    money = [price]
    if offer is not None and r.get("net_q"):
        c = total_for(r, offer)
        money.append(f"🤝 Запропонуй <b>{offer} €</b> → <b>{gain(r['net_q'] - c, c)}</b>")
    money += [f"📏 Бери до {_item_cap(r, 'cap')} € · вигідно до {_item_cap(r, 'good')} €",
              f"🏷 Продаси за {r['quick_sale']}–{r['median_sale']} € · {_speed_label(r['sell_through']).replace('продається ', '')}"]
    return card(head, money, [*r.get("risk_lines", []), *warn_lines(r)])   # risk_lines — вже екрановано


def format_message(r: dict) -> str:
    if r["verdict"] in ("UNKNOWN", "SKIP"):
        return f"⏭ {r['title'][:70]}\n{r.get('reason', '')} (ціна {r['price']:.0f}€)"
    tag = {"BUY-EXCELLENT": "🟢🟢 ВІДМІННО, БЕРИ", "BUY-GOOD": "🟢 ДОБРЕ, БЕРИ", "BUY": "🟡 CHECK (тонка маржа)",
           "NEGOTIATE": "💬 ТОРГУЙСЯ (після торгу −10/15 € — «бери»)"}[r["verdict"]]
    warn = ("\n⚠️ У назві вказано лише сумарний обсяг — уточніть у продавця, що це РІВНО ОДНА планка, "
            "а не 2+ менших модулі разом (наприклад 2×8 замість однієї 16 ГБ).") if r.get("single_module_warning") else ""
    return (f"{tag}: {r['type']}\n"
            f"«{r['title'][:80]}»\n"
            f"Ціна: {r['price']:.0f}€ | стеля ROI30%: {r['cap']:.0f}€ | добра: {r['good']:.0f}€ | відмінна: {r['excellent']:.0f}€\n"
            f"Реальний продаж (90 дн.): медіана {r['median_sale']}€, швидкий {r['quick_sale']}€, sell-through {r['sell_through']}%\n"
            f"Бренд: {r['brand']}\n"
            f"Орієнтовно чистими (продаж за {r['quick_sale']}€): ≈{r['profit_est']:.0f}€"
            f"{warn}")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("title")
    ap.add_argument("price", type=float)
    ap.add_argument("--shipping", type=float, default=0.0)
    ap.add_argument("--tg", action="store_true", help="надіслати вердикт у Telegram (ті самі секрети, що й основний бот)")
    args = ap.parse_args()
    res = evaluate(args.title, args.price, args.shipping)
    msg = format_message(res)
    print(msg)
    if args.tg:
        import config
        import main as botmain

        if config.TELEGRAM_CREDS_OK:
            botmain.send_telegram("[RAM] " + msg)
        else:
            print("[DRY RUN] TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не задані в оточенні")
