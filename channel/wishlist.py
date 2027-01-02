"""19.12.2026: #wunschliste на Discord-сервері Tech Snipe.

Людина пише в канал «RTX 4070 bis 400 €» → бот відповідає «✅ Notiert» і запам'ятовує. Коли канал публікує угоду
цієї моделі не дорожче за її межу — бот пінгує її в #wunschliste з посиланням. Пінг лише на угоди, що вже пройшли
повну перевірку каналу (назва, опис, продавець, ШІ) — нічого неперевіреного людям не шлемо.

Команди: «liste» — мої побажання, «stopp» / «löschen» — видалити всі мої. Не більше MAX_PER_USER на людину,
побажання живе TTL днів. Моделі — лише ті, які бот справді сканує (deal_channel.RULES ∩ сторож).

Користувач 19.12: у відповідях адмінам / людям — без подробиць відбору (жодних порогів і правил).
Потрібен секрет DISCORD_BOT_TOKEN і «Message Content Intent» у налаштуваннях бота (увімкнено 19.12).
"""
import os
import re
from datetime import datetime, timedelta

import deal_channel

API = "https://discord.com/api/v10"
CHANNEL_NAME = "wunschliste"
MAX_PER_USER = 5
TTL = timedelta(days=60)
CHECK_EVERY = 60          # с, як часто читаємо канал
INTRO = ("📝 **So funktioniert die Wunschliste**\n\n"
         "Schreib einfach hier rein, was du suchst – Modell und Höchstpreis, z. B.:\n"
         "`RTX 4070 bis 400 €` oder `Steam Deck OLED bis 450`\n\n"
         "Sobald ein passender, geprüfter Deal auftaucht, pinge ich dich hier. 🔔\n"
         "`liste` – deine Wünsche anzeigen · `stopp` – alle löschen")

_N = r"(\d{1,2}\.\d{3}|\d{2,5})(?:,\d{1,2})?"   # «1.200» — тисячі через крапку
_PRICE = re.compile(r"(?:bis|max\.?|maximal|höchstens|unter|<=?)\s*" + _N + r"|" + _N + r"\s*(?:€|eur\b|euro\b)", re.I)
_STOP = re.compile(r"^\W*(?:stopp?|löschen|loeschen|delete|entfernen)\W*$", re.I)
_LIST = re.compile(r"^\W*(?:liste|list|meine\s+wünsche)\W*$", re.I)


# ------------------------------------------------------------------------------------------------ розбір тексту
def parse(text: str, names: list[str]) -> tuple[str | None, int | None]:
    """«Suche RTX 4070 bis 400€» → ("RTX 4070", 400). Моделі не знайшли → (None, None). Ціни немає → (модель, None)."""
    t = str(text or "")
    hits = []
    for n in names:
        inc, exc = deal_channel.RULES.get(n, ("", ""))
        m = re.search(inc, t, re.I) if inc else None
        if m:
            hits.append((n, m, exc))
    if len(hits) > 1:   # «Steam Deck OLED» підходить і під LCD (r"steam deck") — у LCD «oled» у винятках
        hits = [h for h in hits if not (h[2] and re.search(h[2], t, re.I))] or hits
    if not hits:   # «ROG Ally», «DJI Mini 4 Pro» — назва зі списку, хоч правило для оголошень суворіше
        for n in sorted(names, key=len, reverse=True):
            m = re.search(r"\s*".join(re.escape(w) for w in n.split()), t, re.I)
            if m:
                hits = [(n, m, "")]
                break
    if not hits:
        return None, None
    name, m, _ = max(hits, key=lambda h: h[1].end() - h[1].start())
    rest = t[:m.start()] + " " + t[m.end():]   # «4070», «990», «2 TB» — не ціна
    p = _PRICE.search(rest)
    price = int((p.group(1) or p.group(2)).replace(".", "")) if p else None
    return name, (price if price and price >= 10 else None)


def _fmt(w: dict) -> str:
    return f"**{w['model']}**" + (f" bis **{w['max']} €**" if w.get("max") else " (ohne Preisgrenze)")


def handle(state: dict, msg: dict, names: list[str], now: datetime) -> str | None:
    """Одне повідомлення з каналу → текст відповіді (або None — не відповідаємо)."""
    a = msg.get("author") or {}
    if a.get("bot") or msg.get("type") not in (0, 19, None):
        return None
    uid, text = str(a.get("id") or ""), str(msg.get("content") or "").strip()
    if not uid or not text:
        return None
    wishes = state.setdefault("wishes", {})
    mine = {k: w for k, w in wishes.items() if w["uid"] == uid}
    if _STOP.match(text):
        for k in mine:
            del wishes[k]
        return "🗑️ Alle deine Wünsche sind gelöscht." if mine else "Du hast gerade keine Wünsche gespeichert."
    if _LIST.match(text):
        if not mine:
            return "Du hast gerade keine Wünsche gespeichert. Schreib z. B. `RTX 4070 bis 400 €`."
        return "📝 Deine Wünsche:\n" + "\n".join(f"• {_fmt(w)}" for w in mine.values())
    model, mx = parse(text, names)
    if not model:
        unk = state.setdefault("wish_unknown", [])   # що люди хочуть, а ми не скануємо — підказка, що додати
        unk.append({"at": now.isoformat(), "text": text[:120]})
        state["wish_unknown"] = unk[-50:]
        return ("🤔 Das Modell beobachten wir (noch) nicht. Gerade dabei: " + ", ".join(sorted(names)) +
                ".\nSchreib z. B. `RTX 4070 bis 400 €`.")
    for k, w in mine.items():   # та сама модель — оновлюємо межу
        if w["model"] == model:
            del wishes[k]
            break
    else:
        if len(mine) >= MAX_PER_USER:
            return f"Du hast schon {MAX_PER_USER} Wünsche. Mit `stopp` kannst du sie löschen und neu anlegen."
    w = {"uid": uid, "model": model, "max": mx, "at": now.isoformat()}
    wishes[str(msg.get("id") or now.timestamp())] = w
    return f"✅ Notiert: {_fmt(w)}. Sobald ein passender Deal auftaucht, pinge ich dich hier. 🔔"


def expire(state: dict, now: datetime):
    cut = (now - TTL).isoformat()
    state["wishes"] = {k: w for k, w in (state.get("wishes") or {}).items() if w["at"] >= cut}


def matches(state: dict, model: str, cost: float, iid: str) -> list[str]:
    """Кого пінгнути про угоду: та сама модель, ціна в межі, про цей лот ще не пінгували."""
    out = []
    for w in (state.get("wishes") or {}).values():
        if w["model"] == model and (not w.get("max") or cost <= w["max"]) and iid not in w.setdefault("sent", []):
            w["sent"] = (w["sent"] + [iid])[-20:]
            if w["uid"] not in out:
                out.append(w["uid"])
    return out


def ping_text(uids: list[str], model: str, cost: float, url: str) -> str:
    who = " ".join(f"<@{u}>" for u in uids)
    return f"🔔 {who} – passend zu deinem Wunsch: **{model}** für **{deal_channel._num(cost)} €** inkl. Versand\n{url}"


# ------------------------------------------------------------------------------------------------ Discord REST
def _req(method: str, path: str, **kw):
    import requests
    tok = os.getenv("DISCORD_BOT_TOKEN", "")
    if not tok:
        return None
    try:
        r = requests.request(method, API + path, headers={"Authorization": f"Bot {tok}"}, timeout=15, **kw)
        if r.status_code in (200, 201, 204):
            return r.json() if r.content else {}
        print(f"   [wunschliste] {method} {path.split('?')[0].rsplit('/', 1)[-1]}: {r.status_code}")
    except Exception as e:
        print(f"   [wunschliste] {e.__class__.__name__}")
    return None


def find_channel(state: dict, name: str = CHANNEL_NAME, key: str = "wish_ch") -> str | None:
    """ID текстового каналу за назвою на нашому сервері (раз знайшли — пам'ятаємо в state[key])."""
    if state.get(key):
        return state[key]
    for g in _req("GET", "/users/@me/guilds") or []:
        state["guild"] = g["id"]
        for c in _req("GET", f"/guilds/{g['id']}/channels") or []:
            if c.get("type") in (0, 5) and name in str(c.get("name") or ""):   # 5 — канал оголошень (#deals-de)
                state[key] = c["id"]
                return c["id"]
    return None


def send(cid: str, text: str, reply_to: str | None = None, uids: list[str] | None = None) -> str | None:
    body = {"content": text[:1990], "allowed_mentions": {"parse": [], "users": (uids or [])[:100], "replied_user": bool(reply_to)}}
    if reply_to:
        body["message_reference"] = {"message_id": reply_to, "fail_if_not_exists": False}
    js = _req("POST", f"/channels/{cid}/messages", json=body)
    return (js or {}).get("id")


def round_(state: dict, names: list[str], now: datetime) -> int:
    """Прочитати нові повідомлення #wunschliste і відповісти. → скільки оброблено."""
    if not os.getenv("DISCORD_BOT_TOKEN"):
        return 0
    cid = find_channel(state)
    if not cid:
        return 0
    if not state.get("wish_intro"):
        mid = send(cid, INTRO)
        if mid:
            state["wish_intro"] = mid
            _req("PUT", f"/channels/{cid}/pins/{mid}")   # немає права закріплювати — не біда
    last = state.get("wish_last")
    msgs = _req("GET", f"/channels/{cid}/messages", params={"limit": 50, **({"after": last} if last else {})}) or []
    n = 0
    for m in sorted(msgs, key=lambda m: int(m["id"])):
        state["wish_last"] = m["id"]
        reply = handle(state, m, names, now)
        if reply:
            send(cid, reply, reply_to=m["id"])
            n += 1
    expire(state, now)
    return n


def notify(state: dict, model: str, cost: float, url: str, iid: str) -> int:
    """Угоду опубліковано → пінг тим, хто її чекав. → скільки людей."""
    uids = matches(state, model, cost, iid)
    cid = state.get("wish_ch")
    if uids and cid and os.getenv("DISCORD_BOT_TOKEN"):
        send(cid, ping_text(uids, model, cost, url), uids=uids)
    return len(uids)


# ------------------------------------------------------------------------------------------------ зведення для власника (19.12)
# Користувач: «роби зведену в moderator-only». Раз на добу о 21:00 за Берліном — лише для нього (канал модераторів):
# учасники, побажання, що просили, а ми не скануємо, питання в #chat без відповіді, угоди за добу. Бот ні з ким не говорить.
DIGEST_HOUR = 21
MOD_CHANNEL, CHAT_CHANNEL = "moderator-only", "chat"


def open_questions(msgs: list[dict], owner: str | None, now: datetime) -> list[dict]:
    """Питання людей у #chat за добу, після яких ніхто інший (не бот) не написав."""
    cut = now - timedelta(hours=24)
    ms = sorted((m for m in msgs if not (m.get("author") or {}).get("bot")), key=lambda m: int(m["id"]))
    out = []
    for i, m in enumerate(ms):
        uid = str((m.get("author") or {}).get("id") or "")
        if uid == owner or "?" not in str(m.get("content") or ""):
            continue
        try:
            at = datetime.fromisoformat(str(m.get("timestamp")).replace("Z", "+00:00"))
        except ValueError:
            continue
        if at < cut:
            continue
        if any(str((x.get("author") or {}).get("id")) != uid for x in ms[i + 1:]):
            continue
        out.append(m)
    return out


def digest_text(state: dict, now: datetime, members: int | None, questions: list[dict], guild: str | None, chat: str | None) -> str:
    cut = (now - timedelta(hours=24)).isoformat()
    loc = now.astimezone(deal_channel._BERLIN)
    lines = [f"📋 **Зведення за добу ({loc:%d.%m})**"]
    if members is not None:
        prev = state.get("dg_members")
        lines.append(f"👥 Учасників: {members}" + (f" ({members - prev:+d})" if prev is not None else ""))
        state["dg_members"] = members
    ws = list((state.get("wishes") or {}).values())
    new = [w for w in ws if w["at"] >= cut]
    if ws:
        cnt: dict[str, int] = {}
        for w in ws:
            cnt[w["model"]] = cnt.get(w["model"], 0) + 1
        top = ", ".join(f"{m} ×{n}" if n > 1 else m for m, n in sorted(cnt.items(), key=lambda x: -x[1])[:6])
        lines.append(f"📝 Побажання: нових {len(new)}, усього {len(ws)} — {top}")
    else:
        lines.append("📝 Побажань поки немає")
    unk = [u["text"] for u in state.get("wish_unknown") or [] if u["at"] >= cut]
    if unk:
        lines.append("🤷 Просили, але не скануємо: " + "; ".join(f"«{t[:50]}»" for t in unk[:8]))
    posts = [p for p in (state.get("ch_posted") or {}).values() if p["at"] >= cut]
    if posts:
        lines.append(f"🔥 Угод за добу: {len(posts)}, розібрали {sum(1 for p in posts if p.get('gone'))}")
    if questions:
        lines.append("💬 Питання в #chat без відповіді:")
        for m in questions[:5]:
            link = f" https://discord.com/channels/{guild}/{chat}/{m['id']}" if guild and chat else ""
            lines.append(f"• {(m.get('author') or {}).get('username')}: «{str(m.get('content'))[:120]}»{link}")
    return "\n".join(lines)


def digest_due(state: dict, now: datetime) -> bool:
    """Раз на добу після DIGEST_HOUR за Берліном — зведення в #moderator-only. → True, якщо надіслано."""
    loc = now.astimezone(deal_channel._BERLIN)
    if loc.hour < DIGEST_HOUR or state.get("dg_day") == loc.date().isoformat() or not os.getenv("DISCORD_BOT_TOKEN"):
        return False
    state["dg_day"] = loc.date().isoformat()   # одна спроба на добу: немає прав — не смітимо помилками щохвилини
    mod = find_channel(state, MOD_CHANNEL, "mod_ch")
    if not mod:
        return False
    guild = state.get("guild")
    g = _req("GET", f"/guilds/{guild}", params={"with_counts": "true"}) if guild else None
    chat = find_channel(state, CHAT_CHANNEL, "chat_ch")
    msgs = (_req("GET", f"/channels/{chat}/messages", params={"limit": 100}) or []) if chat else []
    qs = open_questions(msgs, str((g or {}).get("owner_id") or ""), now)
    return bool(send(mod, digest_text(state, now, (g or {}).get("approximate_member_count"), qs, guild, chat)))
