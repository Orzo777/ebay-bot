"""Публічний Telegram-канал «Technik-Deals» для покупців у Німеччині (14.12.2026).

Користувач: «максимально автоматизувати і спростити для мене»; «канал загалом про техніку»; «ми не робимо собі конкурентів».
Тож у каналі НІКОЛИ немає того, на чому заробляємо ми, — оперативної пам'яті (будь-якої); консолі — можна (користувач
14.12). Усе інше — популярна техніка з переліку сторожа дефіциту (shortage_watch.WATCH): відеокарти, процесори, SSD,
консолі, Steam Deck / ROG Ally, iPad / MacBook / Mac mini, AirPods, Quest, DJI, GoPro, Dyson, Toniebox…

Як шукаємо: по черзі одна модель за раз (раз на SCAN_EVERY с → кожна модель ~раз на годину; ~720 запитів на день),
найновіші вживані «Sofort-Kaufen» з Німеччини. Угода — повна ціна (з доставкою) між FLOOR і SHARE від p25 вживаних
оголошень цієї моделі (заміри сторожа дефіциту, ram_prices.json «shortage»). Перед постом — ті самі перевірки, що для
наших карток (опис, шахрайські фрази, відгуки продавця); продавці з ≥5 відгуками й ≥95%.
Не частіше GAP_MIN хв і не більше PER_DAY постів на день — найбільша знижка з черги. Лот зник — пост дописується
«✅ Weg nach ~X Min». При першому запуску — закріплений вітальний пост. Лише звичайні посилання eBay (без партнерських).
Адреса каналу — research/channel.json («chat»: "@…"); поки null — канал вимкнений.
"""
import html
import json
import os
import re
from datetime import datetime, timedelta, timezone

CFG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channel.json")
SHARE, FLOOR = 0.85, 0.45      # повна ціна ≤ 85% p25 вживаних оголошень моделі (і ≥ 45% — дешевше схоже на шахрая)
MIN_REF_N = 10                 # p25 з меншої кількості оголошень — ненадійна база
PER_DAY, GAP_MIN = 8, 25
QUEUE_TTL = timedelta(hours=2)  # кандидат у черзі довше — уже не свіжий
TRACK = timedelta(hours=48)     # скільки стежимо, чи лот зник
CHECK_EVERY = 600               # с, перевірка «зник?» (bulk getItems — окрема квота 5 000)
SCAN_EVERY = 120                # с, одна модель за раз
FRESH = timedelta(hours=6)

# Наш бізнес — у публічний канал не потрапляє ніколи (14.12; консолі користувач дозволив)
_OURS = re.compile(r"\b(?:ram|ddr[345]|so-?dimm|udimm|arbeitsspeicher)\b", re.I)


def load_cfg(path: str = CFG_PATH) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


# 14.12 (пробний прогін): правила сторожа (must/excl) годяться для p25 сотні оголошень, але не для поштучного поста —
# «PS5 Disc + Samsung 980 Pro» пройшла як PS5 Pro, фігурки Tonies — як Toniebox. Тож для каналу — суворе правило назви
# на кожну модель: (обов'язково, виключити). Моделі без правила (Toniebox, AirPods — підробки, «NVMe 4TB» — будь-яка,
# iPad 10 — плутанина поколінь) у канал не йдуть.
_GPU_X = r"defekt|laptop|notebook|\bpc\b|rechner|komplett|system|kühler|backplate|wasserkühl|bracket|halterung"
_CPU_X = r"\bpc\b|rechner|bundle|mainboard|\bset\b|\bkit\b|aufrüst|kühler only"
RULES = {
    "PS5 Pro": (r"(?:ps5|playstation\s*5)\s*pro\b", r"\bps4\b|nur\s*controller|controller\s*only|dualsense\s*edge"),
    "Xbox Series S": (r"\bseries\s*s\b", r"series\s*x(?!\s*[|/]\s*s)|controller\s*only|nur\s*controller"),
    "Switch OLED": (r"\bswitch\b.*\boled\b|\boled[- ]?modell", r"switch\s*2|\blite\b|nur\s*(?:dock|joy)"),
    "Steam Deck OLED": (r"steam\s*deck.*\boled\b", r"\bdock\b only|nur\s*dock"),
    "Steam Deck LCD": (r"steam\s*deck", r"\boled\b|nur\s*dock|\bdock\b only"),
    "ROG Ally": (r"\brog\s*ally\b", r"ally\s*x\b"),
    "PlayStation Portal": (r"playstation\s*portal|\bps\s*portal", r""),
    "Meta Quest 3": (r"quest\s*3\b(?!\s*s)", r"quest\s*3s"),
    "RTX 3060 12GB": (r"rtx\s*3060(?!\s*ti).*12\s*gb|12\s*gb.*rtx\s*3060(?!\s*ti)", _GPU_X),
    "RTX 4060": (r"rtx\s*4060(?!\s*ti)", _GPU_X),
    "RTX 4060 Ti": (r"rtx\s*4060\s*ti", _GPU_X),
    "RTX 4070": (r"rtx\s*4070(?!\s*(?:ti|super))", _GPU_X),
    "RTX 4070 Super": (r"rtx\s*4070\s*super", _GPU_X + r"|ti\s*super"),
    "RTX 3080": (r"rtx\s*3080(?!\s*ti)", _GPU_X),
    "RTX 3090": (r"rtx\s*3090(?!\s*ti)", _GPU_X),
    "RTX 5060 Ti 16GB": (r"rtx\s*5060\s*ti.*16\s*gb|16\s*gb.*rtx\s*5060\s*ti", _GPU_X),
    "RTX 5070": (r"rtx\s*5070(?!\s*ti)", _GPU_X),
    "RTX 5070 Ti": (r"rtx\s*5070\s*ti", _GPU_X),
    "RX 6700 XT": (r"rx\s*6700\s*xt", _GPU_X),
    "RX 7800 XT": (r"rx\s*7800\s*xt", _GPU_X),
    "RX 9070 XT": (r"rx\s*9070\s*xt", _GPU_X),
    "Ryzen 7 7800X3D": (r"7800\s*x3d", _CPU_X),
    "Ryzen 7 5800X3D": (r"5800\s*x3d", _CPU_X),
    "Samsung 990 Pro 2TB": (r"990\s*pro.*2\s*tb|2\s*tb.*990\s*pro", r"1\s*tb|4\s*tb"),
    "iPad Air M2": (r"ipad\s*air.*\bm2\b", r"hülle|case|cover|tastatur only|\bm1\b|\bm3\b"),
    "MacBook Air M1": (r"macbook\s*air.*\bm1\b", r"\bm2\b|\bm3\b|\bm4\b|\bpro\b|hülle|case|tasche"),
    "MacBook Air M2": (r"macbook\s*air.*\bm2\b", r"\bm1\b|\bm3\b|\bm4\b|\bpro\b|15|hülle|case|tasche"),
    "Mac mini M4": (r"mac\s*mini.*\bm4\b", r"m4\s*pro"),
    "DJI Mini 4 Pro": (r"mini\s*4\s*pro", r"\bnur\b|akku|propeller|fernbedienung only|controller only|ersatz"),
    "GoPro Hero 12": (r"hero\s*12\b", r"akku|gehäuse|halterung|case|\bnur\b"),
    "Dyson V15": (r"\bv15\b", r"akku|zubehör|aufsatz|düse|ersatz|filter|bürste|\bnur\b"),
    "Raspberry Pi 5 8GB": (r"pi\s*5\b.*8\s*gb|8\s*gb.*pi\s*5\b", r"gehäuse only|case only|\bnur\b"),
}
# Для всіх: несправне, «лише коробка», пошук / обмін, заблоковане
_ALL_X = re.compile(r"defekt|ersatzteil|bastler|kaputt|gesperrt|icloud|blacklist|leerkarton|nur\s*(?:die\s*)?(?:ovp|karton|box|hülle)"
                    r"|\bovp\s*only|\bsuche\b|\btausch|attrappe|dummy", re.I)


def models(watch: list) -> list:
    """Моделі сторожа дефіциту, для яких є суворе правило назви, і без наших категорій (RAM)."""
    return [e for e in watch if e[0] in RULES and not _OURS.search(e[0]) and not _OURS.search(e[1])]


def title_ok(name: str, title: str) -> bool:
    inc, exc = RULES.get(name, ("", ""))
    t = str(title or "")
    return bool(inc) and bool(re.search(inc, t, re.I)) and not (exc and re.search(exc, t, re.I)) and not _ALL_X.search(t) \
        and not _OURS.search(t)


def ref_price(hist: dict, name: str, today: datetime) -> float | None:
    """p25 вживаних оголошень моделі з останнього заміру сторожа (не старшого за 14 днів, ≥ MIN_REF_N оголошень)."""
    h = (hist or {}).get(name) or []
    if not h:
        return None
    d, p25, _med, n = h[-1][:4]
    if n < MIN_REF_N or (today.date() - datetime.fromisoformat(d).date()).days > 14:
        return None
    return float(p25)


# ------------------------------------------------------------------------------------------------ відбір
def candidate(entry: tuple, lst: dict, ref: float | None) -> float | None:
    """→ знижка (0.2 = на 20% нижче звичайних оголошень) або None."""
    name, _q, _cat, lo, hi, _must, _excl = entry
    if ref is None or lst.get("price") is None or lst.get("ship") is None or lst.get("group"):
        return None
    if not title_ok(name, lst.get("title")):
        return None
    if int(lst.get("fb") or 0) < 5 or (lst.get("pct") is not None and float(lst["pct"]) < 95):   # публічно — лише перевірені продавці
        return None
    cost = float(lst["price"]) + float(lst["ship"])
    if not lo <= cost <= hi or not FLOOR * ref <= cost <= SHARE * ref:
        return None
    return round(1 - cost / ref, 3)


def _num(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


def post_text(name: str, lst: dict, ref: float, disc: float) -> str:
    title = html.escape(str(lst.get("title") or "")[:90])
    ship = float(lst.get("ship") or 0)
    cost = float(lst["price"]) + ship
    lines = [f"🔥 <b>{title}</b>",
             f"💶 <b>{_num(cost)} €</b> inkl. Versand" + (f" ({_num(lst['price'])} € + {ship:.2f} € Versand)".replace(f"{ship:.2f}", f"{ship:.2f}".replace(".", ",")) if ship else ""),
             f"📉 {html.escape(name)} gebraucht sonst meist ab ~{_num(ref)} € → <b>{disc * 100:.0f} % günstiger</b>"]
    who = []
    if lst.get("fb") is not None:
        who.append(f"Verkäufer: {int(lst['fb'])} Bewertungen" + (f", {float(lst['pct']):.0f} % positiv" if lst.get("pct") else ""))
    if lst.get("offer"):
        who.append("Preisvorschlag möglich")
    if who:
        lines.append("👤 " + " · ".join(who))
    lines.append("🛡 eBay-Käuferschutz · Einzelstück – wer zuerst kommt")
    return "\n".join(lines)


def keyboard(url: str) -> str:
    return json.dumps({"inline_keyboard": [[{"text": "🔗 Zum Angebot auf eBay", "url": url}]]}, ensure_ascii=False)


def enqueue(state: dict, lst: dict, name: str, ref: float, disc: float, now: datetime):
    q = state.setdefault("ch_queue", {})
    if lst["id"] in q or lst["id"] in state.get("ch_posted", {}):
        return
    q[lst["id"]] = {"at": now.isoformat(), "disc": disc, "url": lst.get("url"), "created": lst.get("created"),
                    "text": post_text(name, lst, ref, disc), "lst": {k: v for k, v in lst.items() if k != "images"}, "quick": ref}


def _today_posts(state: dict, now: datetime) -> int:
    return sum(1 for p in state.get("ch_posted", {}).values() if now - datetime.fromisoformat(p["at"]) < timedelta(hours=24))


def publish_due(state: dict, now: datetime, send, check=None) -> str | None:
    """Найбільша знижка з черги, якщо можна (пауза, ліміт за 24 год). check(item_id, entry) → True, якщо лот можна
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
    """fetch_avail([item_id…]) → {item_id: True (ще є) / False}; лоти, яких немає у відповіді, — зникли.
    edit(message_id, text) — дописати «✅ weg». → скільки постів позначено."""
    posted = state.get("ch_posted", {})
    live = [k for k, p in posted.items() if not p.get("gone") and now - datetime.fromisoformat(p["at"]) < TRACK]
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


INTRO = ("👋 <b>Willkommen bei den Technik-Deals!</b>\n\n"
         "Hier landen gebrauchte Technik-Angebote auf eBay.de, die <b>deutlich unter dem üblichen Preis</b> liegen – "
         "Grafikkarten, Konsolen, Prozessoren, SSDs, Apple, Steam Deck, Drohnen, Kopfhörer und mehr.\n\n"
         "🤖 Ein Bot prüft rund um die Uhr jedes neue Angebot: Preis gegen den Markt, Beschreibung, Verkäuferbewertungen. "
         "Fakes und Betrugsversuche werden aussortiert.\n"
         "✅ Ist ein Angebot weg, steht es am Post – oft nach wenigen Minuten. Benachrichtigungen an lassen lohnt sich.\n\n"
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


def next_model(state: dict, ms: list) -> tuple | None:
    if not ms:
        return None
    i = state.get("ch_i", 0) % len(ms)
    state["ch_i"] = i + 1
    return ms[i]


def fresh(lst: dict, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(str(lst.get("created")).replace("Z", "+00:00")) <= FRESH
    except ValueError:
        return False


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
