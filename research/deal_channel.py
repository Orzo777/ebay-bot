"""Публічний Telegram-канал з RAM-знижками для покупців у Німеччині (14.12.2026).

Користувач: «максимально автоматизувати і спростити для мене; пам'ятай, для якої аудиторії канал». Аудиторія — ті, хто
в Німеччині купує вживану оперативку для свого ПК чи ноутбука (дефіцит DRAM — гаряча тема). Їм «угода» — це ціна помітно
нижче звичайної ціни продажу, а не наш заробіток на перепродажі. Тож у канал іде те, що НАМ не вигідно перепродати, але
покупцю вигідно купити: повна ціна (з доставкою) між FLOOR і SHARE від медіани продажів того самого типу.

Правила (рішення користувача 14.12):
  • те, що бот радить купити самому (BUY / NEGOTIATE), у канал не йде ніколи;
  • лише звичайні посилання eBay (без партнерських), лише RAM — ціни RAM перевірені на продажах; консолі — ні
    (їхня модель ринкових цін зараз завищена, а помилка в «Marktpreis» у публічному каналі вбиває довіру);
  • перед публікацією — ті самі перевірки, що для наших карток: опис (дефект, шахрайські фрази), відгуки продавця;
  • не частіше GAP_MIN хвилин і не більше PER_DAY постів на день — найбільша знижка з черги;
  • коли лот зник (продано / знято) — пост доповнюється «✅ … nach X Min weg» (доказ, що угоди справжні);
  • щоранку — «📊 RAM-Preise heute» з нашої таблиці цін; при першому запуску — вітальний пост, закріплений.
Адреса каналу — research/channel.json («chat»: "@…"); поки null — канал вимкнений.
"""
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
    _BERLIN = ZoneInfo("Europe/Berlin")
except Exception:   # Windows без tzdata — лише для локальних запусків
    _BERLIN = timezone(timedelta(hours=1))

CFG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channel.json")
SHARE, FLOOR = 0.88, 0.45      # повна ціна ≤ 88% медіани продажів (і ≥ 45% — дешевше схоже на шахрая)
PER_DAY, GAP_MIN = 8, 25
QUEUE_TTL = timedelta(hours=2)  # кандидат у черзі довше — уже не свіжий
TRACK = timedelta(hours=48)     # скільки стежимо, чи лот зник
CHECK_EVERY = 600               # с, перевірка «зник?» (bulk getItems — окрема квота 5 000)
MARKET_HOUR = 8                 # з 8:00 за Берліном — щоденний пост цін

OURS = {"BUY", "BUY-GOOD", "BUY-EXCELLENT", "NEGOTIATE"}


def load_cfg(path: str = CFG_PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------------------------------ тип німецькою
_TYPE_DE = [(r"ГБ", "GB"), (r"\bкіт\b", "Kit"), (r"\(одна планка\)", "(1 Riegel)"), (r"UDIMM", "Desktop"),
            (r"SO-DIMM", "Laptop (SO-DIMM)")]


def german_type(t: str) -> str:
    """«DDR5 UDIMM 32 ГБ (2×16) кіт · фірмовий · від 6000 МГц» → «DDR5 Desktop 32 GB (2×16) Kit»."""
    s = str(t or "").split(" · ")[0].strip()
    for a, b in _TYPE_DE:
        s = re.sub(a, b, s)
    return s


# ------------------------------------------------------------------------------------------------ відбір
def candidate(r: dict, lst: dict) -> float | None:
    """→ знижка (0.12 = на 12% нижче медіани продажів) або None. Лише RAM, лише не наші угоди, лише з доставкою."""
    if r.get("verdict") in OURS or "total" not in r or "median_sale" not in r or "buy_cost" not in r:
        return None
    if r.get("pickup") or lst.get("ship") is None or lst.get("group") or r.get("single_module_warning"):
        return None
    if int(lst.get("fb") or 0) < 5 or (lst.get("pct") is not None and float(lst["pct"]) < 95):   # публічно — лише перевірені продавці
        return None
    med, cost = float(r["median_sale"]), float(r["buy_cost"])
    if med <= 0 or not FLOOR * med <= cost <= SHARE * med:
        return None
    return round(1 - cost / med, 3)


def _num(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def post_text(r: dict, lst: dict, disc: float) -> str:
    title = html.escape(str(lst.get("title") or "")[:90])
    cost, med = float(r["buy_cost"]), float(r["median_sale"])
    ship = lst.get("ship") or 0
    lines = [f"🔥 <b>{title}</b>",
             f"🧩 {html.escape(german_type(r.get('type', '')))}",
             f"💶 <b>{_num(cost)} €</b> inkl. Versand" + (f" ({_num(lst['price'])} € + {ship:.2f} € Versand)".replace(f"{ship:.2f}", f"{ship:.2f}".replace(".", ",")) if ship else ""),
             f"📉 Üblicher Verkaufspreis gebraucht: ~{_num(med)} € → <b>{disc * 100:.0f} % günstiger</b>"]
    who = []
    if lst.get("fb") is not None:
        who.append(f"Verkäufer: {int(lst['fb'])} Bewertungen" + (f", {lst['pct']:.0f} % positiv" if lst.get("pct") else ""))
    if lst.get("country") and lst["country"] != "DE":
        who.append(f"Versand aus {lst['country']}")
    if lst.get("offer"):
        who.append("Preisvorschlag möglich")
    if who:
        lines.append("👤 " + " · ".join(who))
    lines.append("🛡 eBay-Käuferschutz · Einzelstück – wer zuerst kommt")
    return "\n".join(lines)


def keyboard(url: str) -> str:
    return json.dumps({"inline_keyboard": [[{"text": "🔗 Zum Angebot auf eBay", "url": url}]]}, ensure_ascii=False)


def enqueue(state: dict, lst: dict, r: dict, disc: float, now: datetime):
    q = state.setdefault("ch_queue", {})
    if lst["id"] in q or lst["id"] in state.get("ch_posted", {}):
        return
    q[lst["id"]] = {"at": now.isoformat(), "disc": disc, "url": lst.get("url"), "created": lst.get("created"),
                    "text": post_text(r, lst, disc), "seller": lst.get("seller"), "lst": {k: v for k, v in lst.items() if k != "images"},
                    "quick": r.get("quick_sale", 0)}


def _today_posts(state: dict, now: datetime) -> int:
    d = now.astimezone(_BERLIN).date().isoformat()
    return sum(1 for p in state.get("ch_posted", {}).values()
               if datetime.fromisoformat(p["at"]).astimezone(_BERLIN).date().isoformat() == d and not p.get("market"))


def publish_due(state: dict, now: datetime, send, check=None) -> str | None:
    """Найбільша знижка з черги, якщо можна (пауза, ліміт на день). check(item_id, entry) → True, якщо лот можна
    публікувати (опис, продавець); False — викидаємо. → item_id опублікованого або None."""
    q = state.setdefault("ch_queue", {})
    for k in [k for k, v in q.items() if now - datetime.fromisoformat(v["at"]) > QUEUE_TTL]:
        del q[k]
    last = state.get("ch_last")
    if not q or (last and now - datetime.fromisoformat(last) < timedelta(minutes=GAP_MIN)) or _today_posts(state, now) >= PER_DAY:
        return None
    for iid in sorted(q, key=lambda k: -q[k]["disc"]):
        e = q.pop(iid)
        if check is not None and not check(iid, e):
            continue
        mid = send(e["text"], keyboard(e["url"]))
        if not mid:
            return None
        state.setdefault("ch_posted", {})[iid] = {"m": mid, "at": now.isoformat(), "text": e["text"], "url": e["url"],
                                                  "created": e.get("created")}
        state["ch_last"] = now.isoformat()
        return iid
    return None


# ------------------------------------------------------------------------------------------------ «✅ weg nach X Min»
def gone_text(p: dict, now: datetime) -> str:
    try:
        t0 = datetime.fromisoformat(str(p.get("created") or p["at"]).replace("Z", "+00:00"))
    except ValueError:
        t0 = datetime.fromisoformat(p["at"])
    mins = max(1, round((now - t0).total_seconds() / 60))
    span = f"{mins} Min" if mins < 120 else f"{mins // 60} Std"
    return f"✅ <b>Weg nach ~{span}</b> – verkauft oder vom Verkäufer beendet.\n\n" + p["text"]


def update_gone(state: dict, now: datetime, fetch_avail, edit) -> int:
    """fetch_avail([item_id…]) → {item_id: True (ще є) / False (продано / знято)}; лоти, яких немає у відповіді, — зникли.
    edit(message_id, text) — дописати «✅ weg». → скільки постів позначено."""
    posted = state.get("ch_posted", {})
    live = [k for k, p in posted.items() if not p.get("gone") and not p.get("market") and now - datetime.fromisoformat(p["at"]) < TRACK]
    n = 0
    for i in range(0, len(live), 20):
        chunk = live[i:i + 20]
        try:
            avail = fetch_avail(chunk)
        except Exception as e:
            print(f"   [канал] перевірка «зник?»: {e.__class__.__name__}")
            return n
        for iid in chunk:
            if avail.get(iid, False):
                continue
            p = posted[iid]
            edit(p["m"], gone_text(p, now))
            p["gone"] = now.isoformat()
            n += 1
    cut = now - timedelta(days=7)
    for k in [k for k, p in posted.items() if datetime.fromisoformat(p["at"]) < cut]:
        del posted[k]
    return n


# ------------------------------------------------------------------------------------------------ щоденні ціни
MARKET_TYPES = [("ddr5|udimm|0|32|2", "DDR5 Desktop 32 GB (2×16)"), ("ddr5|udimm|0|64|2", "DDR5 Desktop 64 GB (2×32)"),
                ("ddr5|sodimm|0|32|2", "DDR5 Laptop 32 GB (2×16)"), ("ddr5|sodimm|0|64|2", "DDR5 Laptop 64 GB (2×32)"),
                ("ddr4|udimm|0|32|2", "DDR4 Desktop 32 GB (2×16)"), ("ddr4|udimm|0|64|2", "DDR4 Desktop 64 GB (2×32)"),
                ("ddr4|sodimm|0|32|2", "DDR4 Laptop 32 GB (2×16)")]


def market_text(prices: dict, today: str) -> str | None:
    types = prices.get("types") or {}
    rows = []
    for key, label in MARKET_TYPES:
        v = types.get(key)
        if not v or not v.get("p25") or not v.get("med"):
            continue
        trend = ""
        h = [x for x in (v.get("hist") or []) if x[0] < today]
        old = [x for x in h if (datetime.fromisoformat(today) - datetime.fromisoformat(x[0])).days >= 7]
        if old and old[-1][1]:
            ch = (v["p25"] - old[-1][1]) / old[-1][1]
            trend = " ↗️" if ch >= 0.03 else " ↘️" if ch <= -0.03 else " ➡️"
        rows.append(f"• {label}: <b>{_num(v['p25'])}–{_num(v['med'])} €</b>{trend}")
    if not rows:
        return None
    d = datetime.fromisoformat(today)
    return "\n".join([f"📊 <b>RAM-Preise heute</b> ({d:%d.%m.})", "<i>So viel bringen gebrauchte Kits gerade wirklich (eBay.de, inkl. Versand):</i>",
                      "", *rows, "", "Alles deutlich darunter landet hier im Kanal. ↗️↘️ = Trend zur Vorwoche."])


def market_due(state: dict, now: datetime, prices: dict, send) -> bool:
    loc = now.astimezone(_BERLIN)
    today = loc.date().isoformat()
    if loc.hour < MARKET_HOUR or state.get("ch_market") == today:
        return False
    text = market_text(prices, today)
    state["ch_market"] = today
    if not text:
        return False
    mid = send(text, None)
    if mid:
        state.setdefault("ch_posted", {})["market-" + today] = {"m": mid, "at": now.isoformat(), "text": text, "market": True}
    return bool(mid)


INTRO = ("👋 <b>Willkommen bei den RAM-Deals!</b>\n\n"
         "Hier landen gebrauchte Arbeitsspeicher-Angebote auf eBay.de, die <b>deutlich unter dem üblichen Verkaufspreis</b> liegen – "
         "DDR4 und DDR5, Desktop und Laptop.\n\n"
         "🤖 Ein Bot prüft rund um die Uhr jedes neue Angebot: Preis gegen echte Verkaufspreise, Beschreibung, Verkäuferbewertungen. "
         "Fakes und Betrugsversuche werden aussortiert.\n"
         "📊 Jeden Morgen: aktuelle RAM-Preise.\n"
         "✅ Ist ein Angebot weg, steht es am Post – meist nach wenigen Minuten. Benachrichtigungen an lassen lohnt sich.\n\n"
         "Alle Käufe laufen direkt über eBay mit Käuferschutz. Kein Affiliate, keine Werbung.")


def intro_due(state: dict, send, pin) -> bool:
    if state.get("ch_intro"):
        return False
    mid = send(INTRO, None)
    if mid:
        state["ch_intro"] = mid
        try:
            pin(mid)
        except Exception as e:
            print(f"   [канал] закріпити: {e.__class__.__name__}")
    return bool(mid)


# ------------------------------------------------------------------------------------------------ Telegram / eBay
def tg(method: str, data: dict) -> dict:
    import requests
    import config
    r = requests.post(f"{config.TELEGRAM_API_BASE}/bot{config.TELEGRAM_BOT_TOKEN}/{method}", data=data, timeout=15)
    js = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
    if not js.get("ok"):
        print(f"   [канал] {method}: {r.status_code} {str(js.get('description') or '')[:80]}")
    return js


def sender(chat: str):
    def send(text: str, markup: str | None) -> int | None:
        data = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if markup:
            data["reply_markup"] = markup
        return (tg("sendMessage", data).get("result") or {}).get("message_id")
    return send


def editor(chat: str):
    def edit(mid: int, text: str):
        tg("editMessageText", {"chat_id": chat, "message_id": mid, "text": text[:4096], "parse_mode": "HTML",
                               "disable_web_page_preview": "true"})
    return edit


def pinner(chat: str):
    def pin(mid: int):
        tg("pinChatMessage", {"chat_id": chat, "message_id": mid, "disable_notification": "true"})
    return pin


def avail_fetcher(client, item_url: str, calls: dict):
    """bulk getItems (до 20 за раз; окрема денна квота buy.browse.item.bulk) → {id: ще продається?}."""
    from main import _request_with_backoff

    def fetch(ids: list[str]) -> dict:
        calls["bulk"] = calls.get("bulk", 0) + 1
        d = _request_with_backoff("GET", item_url, headers=client._headers(), params={"item_ids": ",".join(ids)})
        out = {}
        for it in d.get("items") or []:
            av = (it.get("estimatedAvailabilities") or [{}])[0]
            out[it.get("itemId")] = av.get("estimatedAvailabilityStatus", "IN_STOCK") != "OUT_OF_STOCK"
        return out
    return fetch
