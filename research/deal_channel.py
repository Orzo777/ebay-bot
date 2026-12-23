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

try:
    from zoneinfo import ZoneInfo
    _BERLIN = ZoneInfo("Europe/Berlin")
except Exception:   # Windows без tzdata — лише для локальних запусків
    _BERLIN = timezone(timedelta(hours=1))

CFG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "channel.json")
SHARE, FLOOR = 0.85, 0.50      # повна ціна ≤ 85% p25 вживаних оголошень моделі (і ≥ 50% — дешевше схоже на шахрая)
MIN_REF_N = 10                 # p25 з меншої кількості оголошень — ненадійна база
PER_DAY, GAP_MIN = 8, 25
QUEUE_TTL = timedelta(hours=2)  # кандидат у черзі довше — уже не свіжий
TRACK = timedelta(days=7)       # скільки стежимо, чи лот зник (23.12: було 48 год — далі пост висів «живим» назавжди)
STALE_H = (4, 24)               # 23.12 (користувач): дешеве, а не купують — через стільки годин повна перевірка ще раз
CHECK_EVERY = 300               # с, як часто дивимось, кого час перевірити на «зник?» (сам лот — next_check)
CHECK_V = 3                     # версія повної перевірки; живі пости зі старою — перевіряємо знову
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
# 16.12 (користувач: «змоделюй усі ситуації»): прогін 2 006 справжніх оголошень усіх моделей → правила нижче. Типи помилок:
# аксесуари й запчастини в назві з моделлю, неповні комплекти, дешевший варіант моделі проти бази дорожчого.
_GPU_X = (r"defekt|laptop|notebook|\bpc\b|rechner|komplett|system|kühler\b|backplate|wasser|water|\bwb\b|\bekwb?\b|bracket|halterung"
          r"|bridge|nvlink|\bsli\b|\boem\b|\bdell\b|\blenovo\b|\bhp\b|\btray\b|lüfter\s*für|nur\s*(?:der\s*)?lüfter|riser")
_CPU_X = r"\bpc\b|rechner|bundle|mainboard|\bset\b|\bkit\b|aufrüst|kühler only|\btray\b"
_MAC_X = r"\bpro\b|hülle|case|tasche|folio|qwerty\b|azerty|teclado|englisch|\bus\b[- ]?(?:layout|tastatur)"
RULES = {
    "PS5 Pro": (r"(?:ps5|playstation\s*5)\s*pro\b", r"\bps4\b|nur\s*controller|controller\s*only|dualsense\s*edge|nur\s*laufwerk"),
    # Kinect до Series S не підключається — це Xbox One S (15.12: «Xbox Series S, 1 TB … & Kinekt» −43%)
    "Xbox Series S": (r"\bseries\s*s\b", r"series\s*x(?!\s*[|/]\s*s)|controller\s*only|nur\s*controller|\bkine[ck]t|\bone\s*s\b"
                      r"|s\s*[/&]\s*x\b|\belite\b|expansion|erweiterung|monitor|koffer|race\s*controller"),
    "Switch OLED": (r"\bswitch\b.*\boled\b|\boled[- ]?modell", r"switch\s*2|\blite\b|nur\s*(?:dock|joy)|non[- ]?oled|1st\s*gen|\bv[12]\b"
                    r"|\b2x\b|joy-?con\s*(?:set|wireless)|dock(?:ing)?\s*station\s*heg|split\s*pad|gamepad|ersatz"),
    "Steam Deck OLED": (r"steam\s*deck.*\boled\b", r"\bdock\b only|nur\s*dock|gemoddet|\bmod\b"),
    # 64 ГБ — найдешевший варіант, а база — з 256/512 ГБ
    "Steam Deck LCD": (r"steam\s*deck", r"\boled\b|nur\s*dock|\bdock\b only|docking|\b64\s*gb\b|gemoddet|tasche\b(?!.*gb)|hardcase"),
    # звичайний Z1 помітно дешевший за Z1 Extreme — без «Extreme» не порівнюємо
    "ROG Ally": (r"\brog\s*ally\b.*\bextrem|\bextrem.*\brog\s*ally\b", r"ally\s*x\b|display\s*für"),
    "PlayStation Portal": (r"playstation\s*portal|\bps\s*portal", r"hülle|tasche|case\b|schutz"),
    "Meta Quest 3": (r"quest\s*3\b(?!\s*s)", r"quest\s*3s|/\s*3s|elite\s*strap|kopfband|head\s*strap|ladestation|riemen|fit\s*kit|zubehör\s*[–-]"
                     r"|controller\s*(?:links|rechts)"),
    "RTX 3060 12GB": (r"rtx\s*3060(?!\s*ti).*12\s*gb|12\s*gb.*rtx\s*3060(?!\s*ti)", _GPU_X),
    "RTX 4060": (r"rtx\s*4060(?!\s*ti)", _GPU_X),
    # RTX 4060 Ti прибрано: 8 і 16 ГБ — різні ціни, а база спільна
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
    "Samsung 990 Pro 2TB": (r"990\s*pro.*\b2\s*tb|\b2\s*tb.*990\s*pro", r"\b1\s*tb|\b4\s*tb"),
    "iPad Air M2": (r"ipad\s*air.*\bm2\b", r"hülle|case|cover|tastatur only|keyboard|combo\s*touch|folio|gehäuse|\bm1\b|\bm3\b"),
    "MacBook Air M1": (r"macbook\s*air.*\bm1\b", r"\bm2\b|\bm3\b|\bm4\b|" + _MAC_X),
    "MacBook Air M2": (r"macbook\s*air.*\bm2\b", r"\bm1\b|\bm3\b|\bm4\b|\b15\b|" + _MAC_X),
    "Mac mini M4": (r"mac\s*mini.*\bm4\b", r"m4\s*pro"),
    # база — з пультом RC 2 (з екраном); без пульта чи з RC-N2 дрон дешевший і виглядав би «−25%»
    "DJI Mini 4 Pro": (r"mini\s*4\s*pro\b.*\brc\s*-?2\b", r"\bnur\b|propeller|controller only|ersatz|rc-?\s*n\d|fernsteuerung\s*für|/\s*dji"),
    "GoPro Hero 12": (r"hero\s*12\b", r"gehäuse|halterung|case|\bnur\b|usb-?c[- ]port"),
    "Dyson V15": (r"\bv15\b", r"zubehör|aufsatz|düse|ersatz|filter|bürste|\bnur\b|gehäuse|motor|dok\b|akku\s*für|\bv11\b|sv22"),
}
# Категорія eBay, де лежить сам пристрій (аксесуари, плати, екрани й водоблоки — в інших)
_C = {"konsole": r"^Konsolen$", "gpu": r"^Grafik-/Videokarten$", "cpu": r"^CPUs/Prozessoren$", "mac": r"^Apple Notebooks$"}
CATS = {"ROG Ally": r"^Konsolen$|^PC Notebooks", "Meta Quest 3": r"VR Brillen$", "Samsung 990 Pro 2TB": r"^Solid State Drives",
        "iPad Air M2": r"^Tablets", "MacBook Air M1": _C["mac"], "MacBook Air M2": _C["mac"], "Mac mini M4": r"^Apple Desktops",
        "DJI Mini 4 Pro": r"^Kamera-Drohnen$", "GoPro Hero 12": r"^Camcorder$|^Digitalkameras$", "Dyson V15": r"^Staubsauger$"}
CATS.update({n: _C["konsole"] for n in ("PS5 Pro", "Xbox Series S", "Switch OLED", "Steam Deck OLED", "Steam Deck LCD", "PlayStation Portal")})
CATS.update({n: _C["gpu"] for n in RULES if re.match(r"R[TX]X? ", n)})
CATS.update({n: _C["cpu"] for n in RULES if n.startswith("Ryzen")})
# Для всіх: несправне, неповне, «лише коробка», запчастини, пошук / обмін, заблоковане, лише самовивіз
_ALL_X = re.compile(
    r"defekt|bastler|kaputt|gesperrt|icloud|blacklist|leerkarton|attrappe|dummy|\bsuche\b|\btausch|kontogebunden|gebunden\b"
    r"|ersatzteil|ersatzgerät|\bersatz\b|logic\s*-?board|mainboard|motherboard|display\s*assembly|handauflage|palmrest|bodenplatte"
    r"|headless|screenless|\bb-?ware\b|akzeptabel|zustand\s*:?\s*naja|\bnaja\b"
    r"|(?:geht|funktioniert|reagiert|lädt|läuft)\s*(?:leider\s*)?(?:nicht|nur)|doesn'?t\s*work|not\s*working|\bfaulty\b|for\s*parts|teildefekt"
    r"|nur\s*(?:die\s*|der\s*|das\s*)?(?:ovp|karton|box|hülle|oled\s*tablet|tablet|konsole\b(?=\s*ohne))|\b(?:ovp|tablet|box|console)\s*only"
    r"|ohne\s*(?:das\s*|die\s*|den\s*)?(?:controller|konsole|tablet|zubehör|kabel|alles|netzteil|ladegerät|akku|display|fernsteuerung|joy|ssd|festplatte)"
    r"|no\s*controller|zubehör[- ]?set|(?<!mit )(?<!inkl )(?<!inkl\. )(?<!inklusive )(?<!\+ )(?<!& )(?<!und )zubehör[- ]?paket|\babholung\b|selbstabhol|\banzahlung\b|\bmiete|\bvermiet", re.I)
_FOR = re.compile(r"\b(?:für|fuer|for|passend\s*zu|kompatibel\s*mit)\b", re.I)   # «Hülle für PS5 Pro» — модель після «für»


def models(watch: list) -> list:
    """Моделі сторожа дефіциту, для яких є суворе правило назви, і без наших категорій (RAM)."""
    return [e for e in watch if e[0] in RULES and not _OURS.search(e[0]) and not _OURS.search(e[1])]


def title_ok(name: str, title: str) -> bool:
    inc, exc = RULES.get(name, ("", ""))
    t = str(title or "")
    m = re.search(inc, t, re.I) if inc else None
    if not m or (exc and re.search(exc, t, re.I)) or _ALL_X.search(t) or _OURS.search(t):
        return False
    f = _FOR.search(t)
    return not (f and f.start() < m.start())   # спершу «für …», потім модель — це аксесуар


def cat_ok(name: str, cats) -> bool:
    """Хоч одна з категорій лота — та, де лежить сам пристрій. Категорія невідома — ні."""
    rx = CATS.get(name)
    return bool(rx) and any(re.search(rx, str(c or "").strip()) for c in (cats or []))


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
    if not title_ok(name, lst.get("title")) or not cat_ok(name, lst.get("cats")):
        return None
    if int(lst.get("fb") or 0) < 5 or (lst.get("pct") is not None and float(lst["pct"]) < 95):   # публічно — лише перевірені продавці
        return None
    cost = float(lst["price"]) + float(lst["ship"])
    if not lo <= cost <= hi or not FLOOR * ref <= cost <= SHARE * ref:
        return None
    return round(1 - cost / ref, 3)


def _num(x: float) -> str:
    return f"{x:,.0f}".replace(",", ".")


SINGLE = "Einzelstück – wer zuerst kommt"


def fix_stock(text: str, d: dict) -> str:
    """23.12: у магазину кілька штук (Dyson V15 — 8) — тоді не «Einzelstück»."""
    n = ((d or {}).get("estimatedAvailabilities") or [{}])[0].get("estimatedAvailableQuantity")
    return text.replace(SINGLE, f"{n} Stück verfügbar") if isinstance(n, int) and n > 1 else text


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
    lines.append("🛡 eBay-Käuferschutz · " + SINGLE)
    return "\n".join(lines)


def keyboard(url: str) -> str:
    return json.dumps({"inline_keyboard": [[{"text": "🔗 Zum Angebot auf eBay", "url": url}]]}, ensure_ascii=False)


def enqueue(state: dict, lst: dict, name: str, ref: float, disc: float, now: datetime):
    q = state.setdefault("ch_queue", {})
    if lst["id"] in q or lst["id"] in state.get("ch_posted", {}):
        return
    q[lst["id"]] = {"name": name, "at": now.isoformat(), "disc": disc, "url": lst.get("url"), "created": lst.get("created"),
                    "text": post_text(name, lst, ref, disc), "lst": {k: v for k, v in lst.items() if k != "images"}, "quick": ref,
                    "img": (lst.get("images") or [None])[0]}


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
    # 15.12 (користувач: «щоб Gemini не впав»): не більше ОДНОЇ повної перевірки за коло — інакше пошук RAM чекав би;
    # немає відповіді — наступна спроба через 15 хв, усього до 4 разів
    ready = [k for k in q if q[k].get("next", "") <= now.isoformat()]
    for iid in sorted(ready, key=lambda k: -q[k]["disc"])[:1]:
        e = q.pop(iid)
        ok = check(iid, e) if check is not None else True
        if ok is None:
            e["tries"] = e.get("tries", 0) + 1
            if e["tries"] < 4:
                e["next"] = (now + timedelta(minutes=15)).isoformat()
                q[iid] = e
            return None
        if not ok:
            return None
        mid = send(e["text"], keyboard(e["url"]))
        if not mid:
            return None
        state.setdefault("ch_posted", {})[iid] = {"m": mid, "at": now.isoformat(), "text": e["text"], "url": e["url"],
                                                  "created": e.get("created"), "disc": e.get("disc"), "img": e.get("img"),
                                                  "v": CHECK_V, "name": e.get("name"),   # 19.12: для #wunschliste
                                                  "cost": float((e.get("lst") or {}).get("price") or 0) + float((e.get("lst") or {}).get("ship") or 0)}
        state["ch_last"] = now.isoformat()
        return iid
    return None


# ------------------------------------------------------------------------------------------------ «✅ weg nach X Min»
def ended_at(d: dict, now: datetime) -> datetime | None:
    """Коли лот завершився (продано / знято), або None — ще продається. 16.12: для завершених eBay далі віддає
    «IN_STOCK» — справжня ознака itemEndDate у минулому (4 угоди в каналі висіли як живі)."""
    try:
        end = datetime.fromisoformat(str(d.get("itemEndDate")).replace("Z", "+00:00"))
    except ValueError:
        end = None
    if end and end <= now:
        return end
    av = (d.get("estimatedAvailabilities") or [{}])[0].get("estimatedAvailabilityStatus")
    return now if av == "OUT_OF_STOCK" else None


def total(d: dict) -> float | None:
    """Ціна з пересилкою з відповіді getItem."""
    try:
        so = d.get("shippingOptions") or [{}]
        return float(d["price"]["value"]) + float((so[0].get("shippingCost") or {}).get("value") or 0)
    except (KeyError, TypeError, ValueError):
        return None


CHANGED = {"auction": "gibt es jetzt nur noch als Auktion", "price": "der Preis ist inzwischen gestiegen"}


def changed_text(p: dict, why: str) -> str:
    return f"ℹ️ <b>Nicht mehr aktuell</b> – {CHANGED[why]}.\n\n" + p["text"]


def gone_minutes(p: dict, now: datetime) -> int:
    try:
        t0 = datetime.fromisoformat(str(p.get("created") or p["at"]).replace("Z", "+00:00"))
    except ValueError:
        t0 = datetime.fromisoformat(p["at"])
    return max(1, round((now - t0).total_seconds() / 60))


def gone_text(p: dict, now: datetime) -> str:
    mins = gone_minutes(p, now)
    span = f"{mins} Min" if mins < 120 else f"{mins // 60} Std"
    return f"✅ <b>Weg nach ~{span}</b> – verkauft oder vom Verkäufer beendet.\n\n" + p["text"]


def next_check(p: dict, now: datetime) -> str:
    """Наступна перевірка «зник?»: перші 6 год — раз на 30 хв, далі — раз на 3 год, після 2 діб — раз на 6 (кожна = 1 запит із спільного ліміту)."""
    age = now - datetime.fromisoformat(p["at"])
    return (now + (timedelta(minutes=30) if age < timedelta(hours=6) else timedelta(hours=3 if age < timedelta(hours=48) else 6))).isoformat()


def update_gone(state: dict, now: datetime, fetch_one, edit) -> int:
    """fetch_one(item_id) → True (ще продається) / datetime (коли завершився) / False (зник) / None (не знаємо).
    edit(p, text) — дописати «✅ weg» у пост (Telegram і Discord). → скільки постів позначено.
    Пости, позначені до 16.12, раз уточнюємо: час був не продажу, а нашої перевірки («~24 Std»)."""
    posted = state.get("ch_posted", {})
    n = 0
    for iid, p in list(posted.items()):
        redo = p.get("gone") and not p.get("ge")
        if not redo and (p.get("gone") or now - datetime.fromisoformat(p["at"]) >= TRACK or p.get("nc", "") > now.isoformat()):
            continue
        p["nc"] = next_check(p, now)
        res = fetch_one(iid)
        if redo:
            p["ge"] = 1
            if isinstance(res, datetime) and abs(gone_minutes(p, res) - p.get("gone_min", 0)) > 5:
                p["gone_min"] = gone_minutes(p, res)
                edit(p, gone_text(p, res))
            continue
        if res is True and p.get("cost") and (getattr(fetch_one, "total", {}).get(iid) or 0) > p["cost"] * 1.04:
            res = "price"
        if res is None or res is True:
            continue
        if isinstance(res, str):   # 23.12: Xbox Series S 350 € стала аукціоном, а пост 3 доби висів як жива угода
            edit(p, changed_text(p, res))
            p.update(gone=now.isoformat(), ge=1, why=res)   # без gone_min — у «розібрали» не рахуємо
            n += 1
            continue
        end = res if isinstance(res, datetime) else now
        edit(p, gone_text(p, end))
        p.update(gone=now.isoformat(), gone_min=gone_minutes(p, end), ge=1)
        n += 1
    cut = now - timedelta(days=7)
    for k in [k for k, p in posted.items() if datetime.fromisoformat(p["at"]) < cut]:
        del posted[k]
    return n


# ------------------------------------------------------------------------------------------------ статистика (14.12)
# Користувач: «вести статистику, як у мене в акаунт-сейлс». Підписники — раз на добу (getChatMemberCount) у state
# «ch_subs»; пости й «розібрали» — з ch_posted. Перегляди й кліки Bot API не віддає (статистика каналу в самому
# Telegram — з 50+ підписників).
def subs_due(state: dict, now: datetime, count) -> int | None:
    today = now.date().isoformat()
    h = state.setdefault("ch_subs", [])
    if h and h[-1][0] == today:
        return None
    n = count()
    if n is None:
        return None
    h.append([today, int(n)])
    del h[:-60]
    return int(n)


def summary(state: dict, now: datetime, hours: int = 24) -> dict | None:
    """→ {subs, subs_d, posts, gone, gone_med} за останні `hours` годин або None, якщо каналу ще немає."""
    subs = state.get("ch_subs") or []
    posted = state.get("ch_posted") or {}
    if not subs and not posted:
        return None
    cut = now - timedelta(hours=hours)
    posts = [p for p in posted.values() if datetime.fromisoformat(p["at"]) >= cut]
    gone = sorted(p["gone_min"] for p in posted.values() if p.get("gone") and datetime.fromisoformat(p["gone"]) >= cut and p.get("gone_min"))
    old = [x for x in subs if (now.date() - datetime.fromisoformat(x[0]).date()).days >= max(1, hours // 24)]
    cur = subs[-1][1] if subs else None
    return {"subs": cur, "subs_d": (cur - old[-1][1]) if cur is not None and old else None, "posts": len(posts),
            "gone": len(gone), "gone_med": gone[len(gone) // 2] if gone else None}


def summary_line(s: dict | None, period: str = "за добу") -> str | None:
    if not s:
        return None
    parts = []
    if s.get("subs") is not None:
        parts.append(f"підписників {s['subs']}" + (f" ({s['subs_d']:+d} {period})" if s.get("subs_d") is not None else ""))
    parts.append(f"постів {s['posts']}")
    if s["gone"]:
        parts.append(f"розібрали {s['gone']} (медіана {s['gone_med']} хв)")
    return "📣 Tech Snipe: " + " · ".join(parts)


DISCORD = "https://discord.gg/FZfxF558DY"   # безстрокове запрошення (23.12; старе uuhGTYmd5G видалено)
INTRO = ("👋 <b>Willkommen bei den Technik-Deals!</b>\n\n"
         "Hier landen gebrauchte Technik-Angebote auf eBay.de, die <b>deutlich unter dem üblichen Preis</b> liegen – "
         "Konsolen, Apple, Steam Deck, VR, Drohnen, Grafikkarten und mehr.\n\n"
         "🤖 Ein Bot prüft rund um die Uhr jedes neue Angebot: Preis gegen den Markt, Beschreibung, Verkäuferbewertungen. "
         "Fakes und Betrugsversuche werden aussortiert.\n"
         "✅ Ist ein Angebot weg, steht es am Post – oft nach wenigen Minuten. Benachrichtigungen an lassen lohnt sich.\n\n"
         "Alle Käufe laufen direkt über eBay mit Käuferschutz. Kein Affiliate, keine Werbung.\n\n"
         f"💬 Fragen, Wünsche, Austausch: <a href=\"{DISCORD}\">unser Discord</a>")


def intro_due(state: dict, send, pin, edit=None) -> bool:
    if state.get("ch_intro"):
        if edit and state.get("ch_intro_link") != DISCORD:   # запрошення змінилось -> переписати закріплений пост
            try:
                js = edit(state["ch_intro"], INTRO) or {}
            except Exception as e:
                print(f"   [канал] оновити вступ: {e.__class__.__name__}")
                return False
            if js.get("ok") or "not modified" in str(js.get("description") or ""):
                state["ch_intro_link"] = DISCORD
                print("   [канал] закріплений пост: посилання на Discord оновлено")
        return False
    mid = send(INTRO, None)
    if mid:
        state["ch_intro"] = mid
        state["ch_intro_link"] = DISCORD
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


def member_counter(chat: str):
    def count() -> int | None:
        return tg("getChatMemberCount", {"chat_id": chat}).get("result")
    return count


def sender(chat: str):
    def send(text: str, markup: str | None) -> int | None:
        data = {"chat_id": chat, "text": text, "parse_mode": "HTML", "disable_web_page_preview": "true"}
        if markup:
            data["reply_markup"] = markup
        return (tg("sendMessage", data).get("result") or {}).get("message_id")
    return send


def editor(chat: str):
    def edit(mid: int, text: str):
        return tg("editMessageText", {"chat_id": chat, "message_id": mid, "text": text[:4096], "parse_mode": "HTML",
                                      "disable_web_page_preview": "true"})
    return edit


def pinner(chat: str):
    def pin(mid: int):
        tg("pinChatMessage", {"chat_id": chat, "message_id": mid, "disable_notification": "true"})
    return pin


def auction_only(d: dict) -> bool:
    opts = d.get("buyingOptions") or []
    return bool(opts) and "FIXED_PRICE" not in opts


def avail_fetcher(client, item_url: str, calls: dict):
    """Один лот — один getItem (масовий getItems eBay нам не дозволяє: 403, 15.12)."""
    import requests

    def fetch(iid: str) -> "bool | datetime | None":
        calls["n"] = calls.get("n", 0) + 1
        try:
            r = requests.get(item_url + iid, headers=client._headers(), timeout=20)
            if r.status_code == 404:
                return False
            if r.status_code != 200:
                return None
            d = r.json()
            end = ended_at(d, datetime.now(timezone.utc))
            if end:
                return end
            if auction_only(d):
                return "auction"
            fetch.total[iid] = total(d)
            return True
        except Exception as e:
            print(f"   [канал] перевірка «зник?»: {e.__class__.__name__}")
            return None
    fetch.total = {}
    return fetch


# ------------------------------------------------------------------------------------------------ повна перевірка (15.12)
# Користувач: «логіку як у нас з оперативками, повністю, без виключення». Для RAM картка йде лише після назви, опису,
# характеристик, продавця і фото через ШІ. Тут — так само: будь-яке «ні» або «не впевнений» — пост не виходить;
# ШІ не відповів — лот лишається в черзі й пробуємо ще (без перевірки не публікуємо).
def models_in(text: str) -> dict[str, set]:
    """Усі моделі, згадані в тексті, за родинами: «Microsoft Xbox One S» → {"xbox": {"one s"}}, «RTX 4060 Ti» → {"gpu": …}."""
    t = re.sub(r"\s+", " ", str(text or "").lower())
    out: dict[str, set] = {}
    for br, num, suf in re.findall(r"\b(rtx|gtx|rx)\s*(\d{4})\s*(ti super|ti|super|xtx|xt|gre)?\b", t):
        out.setdefault("gpu", set()).add(f"{br}{num}{suf}".replace(" ", ""))
    for x in re.findall(r"xbox (one x|one s|one|series x ?[|/] ?s|series s|series x|360)", t):
        for y in (["series x", "series s"] if re.search(r"[|/]", x) else [x]):
            out.setdefault("xbox", set()).add(y)
    for n in re.findall(r"\b(?:ps ?|playstation ?)(\d)\b", t):
        out.setdefault("ps", set()).add(n)
    for n in re.findall(r"\b(\d{4}x3d)\b", t):
        out.setdefault("x3d", set()).add(n)
    for n in re.findall(r"\bm([1-5])\b", t):
        out.setdefault("apple", set()).add(n)
    return out


_ASPECT_KEYS = re.compile(r"modell|plattform|chipsatz|gpu|prozessor|produktlinie|serie|grafik", re.I)


def aspect_conflict(name: str, aspects: dict) -> str | None:
    """Характеристики eBay називають іншу модель, ніж ми шукаємо (Xbox One S, RTX 4060 Ti замість 4060) → причина."""
    want = models_in(name)
    for k, v in (aspects or {}).items():
        if not _ASPECT_KEYS.search(k):
            continue
        got = models_in(v)
        for fam, w in want.items():
            if fam in got and not (w & got[fam]):
                return f"характеристики: {k} = {str(v)[:60]}"
    return None


# Опис: прямі слова про несправність, неповний комплект чи блокування (назва про це мовчить). Заперечення
# («keine Defekte», «nicht gesperrt») не чіпаємо — шукаємо лише ствердні форми.
_PART = (r"(?:docking[- ]?station|dock|netzteil|ladegerät|ladekabel|controller|fernsteuerung|fernbedienung|joy-?cons?|akku|rückseite|display)")
_TRAP = re.compile(
    # частина пристрою + несправність
    r"(?:display|bildschirm|akku|lüfter|laufwerk|hdmi|anschluss|controller|joy-?con|stick|taste\w*|tastatur|lautsprecher|kamera|touch\w*|gerät|"
    r"konsole|karte|gimbal|button|port)\s+(?:[\w-]+\s+){0,4}?(?:defekt|kaputt|gebrochen|klemm\w*|häng\w*|hak\w*|prell\w*|(?:geht|funktioniert|"
    r"reagiert|reagieren|gehen)\s+(?:leider\s+)?nicht|reagier\w*\s+nur)\b"
    r"|(?:stick[- ]?drift|hat\s+(?:einen\s+|leichten\s+)?drift|driftet)\b|bildfehler|artefakte|pixelfehler|tote\w*\s+pixel|burn-?\s?in|eingebrannt"
    r"|haarriss\w*|displaybruch|sprung\s+im|glasbruch|gesprungen|gerissen|wasserschaden|sturzschaden|riss\s+(?:im|am)\s+(?:display|glas|bildschirm)"
    r"|linsen\s+(?:[\w-]+\s+){0,4}?kratzer|kratzer\s+(?:auf|an)\s+(?:den\s+|der\s+|beiden\s+)?linse"
    r"|(?:online|psn|account|konto)[- ]?(?:ban\b|gebannt|gesperrt)|mdm\b|aktivierungssperre(?!\s+(?:ist|wurde)\s+(?:deaktiv|aufgehob|entfern))|bios[- ]?passwort|firmware[- ]?passwort"
    r"|(?:muss|müsste|sollte)\s+(?:[\w-]+\s+){0,6}?(?:ausgetauscht|getauscht|repariert|ersetzt)"
    r"|akku\w*\s*(?:[\w-]+\s+){0,3}?\(?:?\s*[1-7]\d\s?%|\b[1-7]\d\s?%\s*\)?\s*(?:battery|akku)|\b1[01]\d\s?°\s?c\b|beim\s+ersten\s+(?:drücken|tastendruck)"
    r"|nur\s+die\s+konsole\b|einrastfunktion|wackelkontakt"
    r"|für\s+bastler|als\s+ersatzteil|nur\s+(?:das\s+)?tablet\b", re.I)
# чогось потрібного немає: «ohne Hülle, Kabel, Netzteil», «keine Docking Station», «Controller ist nicht dabei»
_MISS = re.compile(r"\bohne\s+(?:\w[\w-]*,?\s+(?:und\s+|oder\s+)?){0,3}?" + _PART + r"\b|\bkein\w*\s+(?:[\w-]+\s+)?" + _PART +
                   r"\b(?!\s*-?(?:drift|fehler|problem|schaden|schäden|bruch|kratzer|riss))|" + _PART +
                   r"\s+(?:ist\s+|sind\s+|wird\s+|werden\s+)?(?:leider\s+)?(?:nicht\s+(?:dabei|enthalten|vorhanden|mitgeliefert|im\s+lieferumfang)|fehlt|fehlen)", re.I)
_NEG = re.compile(r"\b(?:kein\w*|nicht|ohne|weder|noch|nie|niemals|frei\s+von|null|0)\W+(?:[\w-]+\W+){0,3}$", re.I)
# чого не стосується «немає частини»: відеокарті й процесору не потрібні ні зарядка, ні док
_NO_PARTS = re.compile(r"^(?:RTX|RX|Ryzen|Samsung|Mac mini)")


def clean(desc: str) -> str:
    """Опис без розмітки й стилів магазину (десятки КБ CSS витісняли з запиту до ШІ сам текст)."""
    t = re.sub(r"(?is)<(style|script)\b.*?</\1\s*>", " ", desc or "")
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def text_trap(name: str, desc: str) -> str | None:
    """Перша ствердна фраза про ваду чи неповний комплект в описі → вона ж, або None."""
    t = clean(desc)
    for m in _TRAP.finditer(t):
        if m.group(0).lower().startswith("nur ") or not _NEG.search(t[:m.start()]):   # «kein Stick-Drift», «keine Pixelfehler»
            return m.group(0)[:80]
    if not _NO_PARTS.match(name):
        for m in _MISS.finditer(t):
            w = m.group(0).lower()
            # PS5 Pro завжди без дисковода, «ohne Disc-Laufwerk» — норма; зарядка Quest / Dyson — лише кабель, не критично
            if "display" in w or ("netzteil" in w and name.startswith("iPad")) or ("kabel" in w and "netzteil" not in w and "ohne" not in w):
                continue
            return m.group(0)[:80]
    return None


def stale_prompt(age_h: float | None) -> str:
    """23.12: дешева угода висить годинами — можливо, люди бачать те, чого не побачив бот."""
    if not age_h:
        return ""
    return f"""
IMPORTANT: this offer is clearly below the market price and has been online for about {age_h:.0f} hours, but nobody bought it.
Look again for a concrete reason buyers may avoid it. Add one more field to the JSON:
"suspicious": true | false - true ONLY for concrete evidence in the photos or text: stock or screenshot photos passed off as the
real item, photos that contradict the text, contact or payment outside eBay, wording that only an image, box, voucher or
"as described" item is sold, a hidden lock or ban. Slow sale alone, a plain text or a missing box is NOT evidence.
If true, name the evidence in "problem_de"."""


def ai_prompt(name: str, title: str, desc: str, aspects: dict) -> str:
    asp = "; ".join(f"{k}: {v}" for k, v in list((aspects or {}).items())[:25])
    return f"""You check one used-tech listing before it is posted in a public deals channel. Be strict: a wrong post is worse than no post.
Expected product: {name}
Listing title: {title}
Item specifics: {asp[:1500]}
Description (German): {clean(desc)[:3500]}

Look at the photos AND the text. Reply with JSON only:
{{"product_seen": "<exact model you see, with generation and variant>",
 "is_expected_product": "yes" | "no" | "unsure",
 "complete_and_working": "yes" | "no" | "unsure",
 "only_accessory_box_or_part": true | false,
 "missing_essential_part": true | false,
 "cheaper_variant": true | false,
 "flaw_mentioned_or_visible": true | false,
 "reserved_sold_or_exchange": true | false,
 "price_is_for_something_else": true | false,
 "problem_de": "<one short German sentence, or empty>"}}
"is_expected_product" is "no" for another generation or variant (Xbox One S is not Series S, PS5 is not PS5 Pro,
RTX 4060 Ti is not RTX 4060, Switch is not Switch OLED, M2 is not M1) or for an accessory of it.
"missing_essential_part": something normally needed is not included - controller for a home console, dock for a Nintendo
Switch, remote control for a drone, charger for a laptop or handheld (a missing original box is fine).
"cheaper_variant": a clearly cheaper variant than the usual one - drone without the RC 2 remote, 64GB Steam Deck,
non-Extreme ROG Ally, foreign keyboard layout on a MacBook, very weak battery, heavy damage.
"flaw_mentioned_or_visible": the text admits or the photos show ANY functional flaw or real damage, even if the seller plays it
down or says it still works: sticking keys, drift, cracks, scratched lenses, dead pixels, worn-out battery, replaced or
missing parts, loose port. Normal light signs of use are fine. Read the description to the very end - flaws are often there.
"price_is_for_something_else": price per piece, deposit, rent, starting price, or only part of what the title names."""


AI_PER_DAY = 40                  # запитів до Gemini від каналу на добу; решта — для оперативки


RAM_FAIL_RUN = 3                 # 20.12: стільки збоїв Gemini поспіль в оперативки — тоді канал Gemini не чіпає


def ai_pause(state: dict | None, now: datetime, minutes: int = 20):
    """Gemini не відповів каналу — канал чекає 20 хв (було 60: лот у черзі живе лише 2 год, і свіжа угода пропадала)."""
    if state is not None:
        state["ch_ai_off"] = (now + timedelta(minutes=minutes)).isoformat()


def ai_allowed(state: dict | None, now: datetime) -> bool:
    """Добовий ліміт каналу на Gemini (рахує й цей запит). Пріоритет — оперативка (користувач 15.12): якщо в основного
    бота Gemini лежить (RAM_FAIL_RUN збоїв поспіль) або сам канал щойно не отримав відповіді — канал Gemini не чіпає."""
    if state is None:
        return True
    # 20.12 (користувач): раніше один випадковий 503 у фото-перевірці RAM вимикав канал на 2 год — так пропав Switch OLED −28%.
    # Тепер — лише коли Gemini в оперативки справді лежить (RAM_FAIL_RUN збоїв поспіль без жодної успішної відповіді).
    if state.get("ch_ai_off", "") > now.isoformat() or state.get("photo_fail_run", 0) >= RAM_FAIL_RUN:
        return False
    d, c = now.date().isoformat(), state.setdefault("ch_ai", {"d": "", "n": 0})
    if c["d"] != d:
        c["d"], c["n"] = d, 0
    if c["n"] >= AI_PER_DAY:
        return False
    c["n"] += 1
    return True


def ai_verdict(js: dict | None) -> str | None:
    """→ причина відмови або None, якщо все гаразд. (js=None — ШІ не відповів, це вирішує той, хто викликає.)"""
    js = js or {}
    if str(js.get("is_expected_product")).lower() != "yes":
        return f"ШІ: інша модель — {js.get('product_seen') or '?'}"
    if str(js.get("complete_and_working")).lower() == "no":
        return f"ШІ: несправне / неповне — {js.get('problem_de') or ''}"
    for k, why in (("only_accessory_box_or_part", "лише аксесуар / коробка"), ("missing_essential_part", "неповний комплект"),
                   ("cheaper_variant", "дешевший варіант"), ("flaw_mentioned_or_visible", "вада"), ("reserved_sold_or_exchange", "зарезервовано / обмін"),
                   ("price_is_for_something_else", "ціна не за весь товар")):
        if js.get(k) is True:
            return f"ШІ: {why} — {js.get('problem_de') or ''}"
    if js.get("suspicious") is True and js.get("problem_de"):   # лише повторна перевірка (stale_prompt); без доказу — не чіпаємо
        return f"ШІ: підозріло — {js['problem_de']}"
    return None


# ------------------------------------------------------------------------------------------------ Discord (15.12)
# Дзеркало каналу на Discord-сервері: вебхуки (адреси — у секретах GitHub, у лог не потрапляють). Угоди й «✅ weg» —
# у канал країни (DISCORD_WEBHOOK_DE), ціни / поради / шахрайство — у спільний (DISCORD_WEBHOOK_INFO).
AVATAR = "https://raw.githubusercontent.com/Orzo777/ebay-bot/main/docs/channel/avatar.jpg"
COLORS = {"deal": 0x22C55E, "gone": 0x6B7280, "info": 0x3B82F6}


def to_md(text: str) -> str:
    """Наш HTML для Telegram → розмітка Discord."""
    t = re.sub(r"([\\*_~`|])", r"\\\1", text)   # «|| SEHR GUT ||» у назві Discord ховав як спойлер (15.12)
    t = re.sub(r"</?b>", "**", t)
    t = re.sub(r"</?i>", "*", t)
    return html.unescape(re.sub(r"<[^>]+>", "", t))


def discord_payload(text: str, kind: str, url: str | None = None, img: str | None = None) -> dict:
    # у Discord угоди — в окремому каналі, а не «тут» (15.12)
    lines = to_md(text).replace("landet hier im Kanal", "landet in #deals-de").split("\n")
    if kind == "deal":   # перший рядок — назва лота: робимо її заголовком-посиланням
        title, body = lines[0].replace("**", "").strip().replace("\\|\\|", "|"), "\n".join(lines[1:])
    else:
        title, body = "", "\n".join(lines)
    emb = {"description": body[:4000], "color": COLORS.get(kind, COLORS["info"])}
    if title:
        emb["title"] = title[:250]
    if url:
        emb["url"] = url
        emb["description"] += f"\n\n🔗 **[Zum Angebot auf eBay]({url})**"
    if img:
        emb["image"] = {"url": img}
    return {"username": "Tech Snipe", "avatar_url": AVATAR, "embeds": [emb]}


def stale_stage(p: dict, now: datetime) -> int:
    """Скільки повторних перевірок пост уже мав пройти за віком (STALE_H)."""
    age = (now - datetime.fromisoformat(p["at"])).total_seconds() / 3600
    return sum(1 for h in STALE_H if age >= h)


def to_recheck(state: dict, now: datetime) -> tuple[str, dict] | None:
    """Наступний живий пост, який публікувався до поточної повної перевірки або довго не продається."""
    for iid, p in (state.get("ch_posted") or {}).items():
        stage = stale_stage(p, now)
        if (p.get("v") != CHECK_V or p.get("rc", 0) < stage) and not p.get("gone") and p.get("rt", "") <= now.isoformat() and now - datetime.fromisoformat(p["at"]) < TRACK:
            m = re.search(r"📉 (.+?) gebraucht sonst", p.get("text") or "")
            t = re.search(r"🔥 <b>(.+?)</b>", p.get("text") or "")
            if m and t:
                return iid, {"name": html.unescape(m.group(1)), "lst": {"title": html.unescape(t.group(1))},
                             "age_h": (now - datetime.fromisoformat(p["at"])).total_seconds() / 3600 if stage else None}
    return None


def outdated(state: dict) -> list[str]:
    """Опубліковані угоди, назва яких більше не проходить поточні правила моделі (правила стали суворішими) — прибрати."""
    out = []
    for iid, p in (state.get("ch_posted") or {}).items():
        m = re.search(r"📉 (.+?) gebraucht sonst", p.get("text") or "")
        t = re.search(r"🔥 <b>(.+?)</b>", p.get("text") or "")
        if m and t and html.unescape(m.group(1)) in RULES and not title_ok(html.unescape(m.group(1)), html.unescape(t.group(1))):
            out.append(iid)
    return out


def discord_delete(hook: str, mid: str):
    import requests
    try:
        requests.delete(f"{hook}/messages/{mid}", timeout=15)
    except Exception as e:
        print(f"   [discord] {e.__class__.__name__}")


def backfill(state: dict, now: datetime, limit: int = 5) -> list[dict]:
    """Угоди, які вже є в Telegram, ще продаються і яких немає в Discord («d» ще не пробували), — найстаріші першими."""
    live = [p for p in (state.get("ch_posted") or {}).values()
            if "d" not in p and not p.get("gone") and p.get("url") and now - datetime.fromisoformat(p["at"]) < timedelta(hours=48)]
    return sorted(live, key=lambda p: p["at"])[:limit]


def discord_send(hook: str, payload: dict) -> str | None:
    import requests
    try:
        r = requests.post(hook, params={"wait": "true"}, json=payload, timeout=15)
        if r.status_code in (200, 204):
            js = (r.json() or {}) if r.content else {}
            discord_publish(js.get("channel_id"), js.get("id"))
            return js.get("id")
        print(f"   [discord] {r.status_code}")
    except Exception as e:
        print(f"   [discord] {e.__class__.__name__}")
    return None


def discord_publish(channel_id: str | None, mid: str | None) -> bool:
    """16.12: «опублікувати» пост каналу оголошень — тоді він сам з'являється на всіх серверах, що натиснули «Folgen».
    Потрібен бот на нашому сервері (секрет DISCORD_BOT_TOKEN; права: бачити канал, писати, керувати повідомленнями).
    Немає токена або канал звичайний — просто нічого не робимо: пост на нашому сервері вже є."""
    import requests
    tok = os.getenv("DISCORD_BOT_TOKEN", "")
    if not (tok and channel_id and mid):
        return False
    try:
        r = requests.post(f"https://discord.com/api/v10/channels/{channel_id}/messages/{mid}/crosspost",
                          headers={"Authorization": f"Bot {tok}"}, timeout=15)
        if r.status_code == 200:
            return True
        print(f"   [discord] розсилка серверам, що стежать: {r.status_code} {str((r.json() or {}).get('message') or '')[:80]}")
    except Exception as e:
        print(f"   [discord] розсилка: {e.__class__.__name__}")
    return False


def discord_edit(hook: str, mid: str, payload: dict):
    import requests
    try:
        r = requests.patch(f"{hook}/messages/{mid}", json={"embeds": payload["embeds"]}, timeout=15)
        if r.status_code != 200:
            print(f"   [discord] правка: {r.status_code}")
    except Exception as e:
        print(f"   [discord] {e.__class__.__name__}")


# ------------------------------------------------------------------------------------------------ спільний ліміт eBay (15.12)
def quota_ok(remaining: int | None, reset_iso: str | None, now: datetime) -> bool:
    """Канали шукають лише тоді, коли до скидання ліміту (8:00 UTC) основному боту вистачить: ~90 запитів/год + 300 запас.
    Не знаємо залишку — не шукаємо (основний бот важливіший)."""
    if remaining is None or not reset_iso:
        return False
    hours = max(0.0, (datetime.fromisoformat(reset_iso.replace("Z", "+00:00")) - now).total_seconds() / 3600)
    return remaining > 300 + 90 * hours


def fetch_quota(client) -> tuple[int | None, str | None]:
    """Скільки запитів buy.browse лишилось (Developer Analytics — цей запит у ліміт не входить)."""
    import requests
    h = dict(client._headers())
    h.pop("X-EBAY-C-MARKETPLACE-ID", None)
    try:
        r = requests.get("https://api.ebay.com/developer/analytics/v1_beta/rate_limit/", params={"api_name": "browse"},
                         headers=h, timeout=20)
        for a in r.json().get("rateLimits") or []:
            for res in a.get("resources") or []:
                if res.get("name") == "buy.browse" and res.get("rates"):
                    q = res["rates"][0]
                    return int(q.get("remaining")), q.get("reset")
    except Exception as e:
        print(f"   [канал] ліміт eBay: {e.__class__.__name__}")
    return None, None


# ------------------------------------------------------------------------------------------------ контент каналу (14.12)
# Користувач: «багато різних плюшок, щоб це були не тільки вигідні повідомлення — бо це був би бот, а більше як канал».
# Розклад (за Берліном), по одному додатковому посту за раз, у ліміт угод не входять:
#   щодня ≥20:00 — «Tagesbilanz» (якщо сьогодні були угоди); пн ≥10:00 — «Preis-Check» (ціни популярних моделей,
#   тренд за ~2 тижні); ср ≥18:00 — «Kauf-Tipp» (по черзі з TIPS); пт ≥18:00 — «Betrugsmasche der Woche» (що бот
#   відсіяв, без посилання; якщо нічого — порада); нд ≥12:00 — опитування «що ще стежити».
TIPS = [
    ("Gebrauchte Grafikkarte prüfen",
     "Lass dir vor dem Kauf ein kurzes Video vom Stresstest (z. B. 3DMark oder FurMark, 10 Min) mit Temperaturanzeige schicken. "
     "Nach Erhalt sofort selbst 30 Min testen: Temperaturen über ~85 °C, Artefakte oder Abstürze → direkt über eBay reklamieren."),
    ("Konsole: Sperre ausschließen",
     "Bei PS5 und Xbox nach dem Kauf sofort auf Werkseinstellungen zurücksetzen und mit dem eigenen Konto anmelden. "
     "Kommt eine Sperre oder ein Netzwerkfehler, innerhalb der eBay-Frist reklamieren – dafür ist der Käuferschutz da."),
    ("Nur über eBay bezahlen",
     "Der Käuferschutz gilt nur bei Zahlung über die eBay-Kasse. PayPal „Freunde & Familie“, Überweisung oder ein Link "
     "per WhatsApp/E-Mail = kein Schutz. Verlangt ein Verkäufer das, Finger weg."),
    ("„Neu & OVP“ zum halben Preis",
     "Neuware weit unter Marktpreis von einem Konto ohne Bewertungen ist fast immer Betrug – oft gehackte Konten. "
     "Unser Bot sortiert solche Angebote aus, aber prüf bei jedem Kauf trotzdem kurz das Verkäuferprofil."),
    ("MacBook: Aktivierungssperre",
     "Vor dem Kauf fragen, ob „Wo ist?“/iCloud abgemeldet ist. Nach Erhalt: Systemeinstellungen prüfen, Akku-Zykluszahl "
     "unter Systeminformationen → Stromversorgung ansehen. Unter ~300 Zyklen ist der Akku meist gut."),
    ("Steam Deck & ROG Ally",
     "Beide Sticks auf Drift testen, Akku einmal voll laden und Laufzeit schätzen, Display auf Pixelfehler prüfen. "
     "Bei Problemen sofort melden – nicht erst nach Wochen."),
    ("Gebrauchte SSD",
     "Mit CrystalDiskInfo (Windows) Gesundheitszustand und geschriebene TB prüfen. Unter 90 % Gesundheit sollte der Preis "
     "deutlich niedriger sein."),
    ("Drohne von DJI",
     "Der Verkäufer muss die Drohne aus seinem DJI-Konto lösen, sonst kannst du sie nicht aktivieren. Nach Absturzspuren "
     "an Armen und Gimbal fragen und Fotos davon verlangen."),
    ("Preisvorschlag richtig nutzen",
     "Bei „Preisvorschlag“ 10–15 % unter dem Preis anbieten, freundlich und schnell. Viele Verkäufer haben eine "
     "automatische Annahme-Grenze – wer zuerst bietet, gewinnt."),
    ("Abholung statt Versand",
     "Bei Abholung immer vor Ort testen und erst danach bar zahlen. Kein Strom/Bildschirm vor Ort? Dann lieber Versand "
     "mit Käuferschutz."),
]
PRICE_MODELS = ["RTX 4060", "RTX 4070", "RTX 3080", "RX 7800 XT", "PS5 Pro", "Xbox Series S", "Switch OLED",
                "Steam Deck OLED", "MacBook Air M1", "DJI Mini 4 Pro"]
POLL = ("Welche Technik sollen wir zusätzlich beobachten?",
        ["Grafikkarten", "Konsolen", "Apple (iPhone, iPad, Mac)", "Gaming-Handhelds", "Kameras & Drohnen", "Smartwatches & Kopfhörer"])
_WHY_DE = [(r"whatsapp|телефон|e-mail|поза eBay", "Kontakt außerhalb von eBay (WhatsApp/E-Mail) verlangt"),
           (r"переказ|paypal", "Zahlung außerhalb von eBay verlangt"),
           (r"новий акаунт|без відгуків", "neues Konto ohne Bewertungen"),
           (r"негативний", "negative Bewertungen"),
           (r"скаржились|не прийшов|не отримав", "Käufer beschwerten sich: Ware nicht erhalten / nicht wie beschrieben"),
           (r"дефект", "Defekt nur versteckt in der Beschreibung"),
           (r"ціна|нижче", "Preis unrealistisch niedrig")]


def why_de(reasons: list[str]) -> str:
    t = " ".join(reasons).lower()
    for rx, de in _WHY_DE:
        if re.search(rx, t):
            return de
    return "mehrere Warnzeichen"


def block(state: dict, now: datetime, title: str, cost: float, ref: float, why: str):
    """Що бот відсіяв (для «Betrugsmasche der Woche»); 14 днів."""
    b = state.setdefault("ch_blocked", [])
    b.append({"at": now.isoformat(), "title": str(title)[:90], "cost": round(cost), "ref": round(ref), "why": why})
    cut = (now - timedelta(days=14)).isoformat()
    state["ch_blocked"] = [x for x in b if x["at"] >= cut][-50:]


def recap_text(state: dict, now: datetime) -> str | None:
    loc = now.astimezone(_BERLIN).date()
    posts = [p for p in (state.get("ch_posted") or {}).values() if datetime.fromisoformat(p["at"]).astimezone(_BERLIN).date() == loc]
    if not posts:
        return None
    gone = sorted(p["gone_min"] for p in posts if p.get("gone_min"))
    best = max((p.get("disc") or 0) for p in posts)
    lines = [f"🌙 <b>Tagesbilanz {loc:%d.%m.}</b>", f"• {len(posts)} Deal{'s' if len(posts) != 1 else ''} gepostet"
             + (f", bis zu <b>{best * 100:.0f} %</b> unter dem üblichen Preis" if best else "")]
    if gone:
        lines.append(f"• {len(gone)} davon schon weg – der schnellste nach <b>{gone[0]} Min</b>")
    lines.append("Benachrichtigungen an lassen – die besten Angebote sind oft in Minuten verkauft. 🔔")
    return "\n".join(lines)


def price_text(hist: dict, now: datetime) -> str | None:
    rows = []
    for name in PRICE_MODELS:
        h = (hist or {}).get(name) or []
        if not h or h[-1][3] < MIN_REF_N or (now.date() - datetime.fromisoformat(h[-1][0]).date()).days > 14:
            continue
        cur = h[-1][1]
        old = [x for x in h[:-1] if 10 <= (datetime.fromisoformat(h[-1][0]) - datetime.fromisoformat(x[0])).days <= 24]
        tr = ""
        if old and old[0][1]:
            ch = (cur - old[0][1]) / old[0][1]
            tr = f" ↗️ +{ch * 100:.0f} %" if ch >= 0.05 else f" ↘️ {ch * 100:.0f} %" if ch <= -0.05 else " ➡️"
        rows.append(f"• {html.escape(name)}: ab ~<b>{_num(cur)} €</b>{tr}")
    if len(rows) < 3:
        return None
    return "\n".join(["📊 <b>Preis-Check der Woche</b>", "<i>So viel kosten gebrauchte Geräte gerade auf eBay.de (übliche Angebote, "
                      "inkl. Versand), Trend zu vor ~2 Wochen:</i>", "", *rows, "",
                      "Alles deutlich darunter landet hier im Kanal."])


def tip_text(state: dict) -> str:
    i = state.get("ch_tip_i", 0) % len(TIPS)
    state["ch_tip_i"] = i + 1
    t, body = TIPS[i]
    return f"💡 <b>Kauf-Tipp: {html.escape(t)}</b>\n\n{html.escape(body)}"


def scam_text(state: dict, now: datetime) -> str | None:
    cut = (now - timedelta(days=7)).isoformat()
    b = [x for x in state.get("ch_blocked") or [] if x["at"] >= cut and x.get("ref")]
    if not b:
        return None
    x = min(b, key=lambda x: x["cost"] / x["ref"])
    return "\n".join([f"🚨 <b>Betrugsmasche der Woche</b>", "",
                      f"„{html.escape(x['title'])}“ für <b>{_num(x['cost'])} €</b> – üblich ab ~{_num(x['ref'])} €.",
                      f"Warum unser Bot es aussortiert hat: <b>{html.escape(x['why'])}</b>.", "",
                      f"Diese Woche hat der Bot <b>{len(b)}</b> verdächtige Angebote nicht gepostet.",
                      "💡 Faustregel: zu billig + wenig Bewertungen + Kontakt außerhalb von eBay = Finger weg."])


def extra_due(state: dict, now: datetime, hist: dict, send, poll=None, mirror=None) -> str | None:
    """Не більше одного додаткового поста за виклик. mirror(key, text) — копія в Discord. → ключ опублікованого або None."""
    loc = now.astimezone(_BERLIN)
    d, wd, h = loc.date().isoformat(), loc.weekday(), loc.hour
    done = state.setdefault("ch_extra", {})
    plan = []
    if wd == 0 and h >= 10:
        plan.append(("prices", lambda: price_text(hist, now)))
    if wd == 2 and h >= 18:
        plan.append(("tip", lambda: tip_text(state)))
    if wd == 4 and h >= 18:
        plan.append(("scam", lambda: scam_text(state, now) or tip_text(state)))
    if wd == 6 and h >= 12 and poll is not None:
        plan.append(("poll", None))
    if h >= 20:
        plan.append(("recap", lambda: recap_text(state, now)))
    for key, make in plan:
        if done.get(key) == d:
            continue
        done[key] = d
        if key == "poll":
            return key if poll(*POLL) else None
        text = make()
        if text and send(text, None):
            if mirror:
                mirror(key, text)
            return key
    return None


def poller(chat: str):
    def poll(question: str, options: list[str]) -> int | None:
        return (tg("sendPoll", {"chat_id": chat, "question": question, "options": json.dumps(options, ensure_ascii=False),
                                "is_anonymous": "true", "allows_multiple_answers": "true"}).get("result") or {}).get("message_id")
    return poll
