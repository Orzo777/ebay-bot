"""20.12.2026: Discord-сервер Tech Snipe — ролі за інтересами з пінгами і нагадування про bump.

Ролі. Користувач створює на сервері ролі з назвами з ROLES (люди беруть їх через онбординг Discord). Коли в #deals-de
виходить угода, бот окремим коротким повідомленням пінгує роль її категорії: «🔔 @Konsolen PS5 Pro für 640 €».
Окремим — бо сам пост угоди розсилається на сервери-підписники («Folgen»), а там чужа роль показувалась би як
«@unknown-role». Ролі немає на сервері — просто не пінгуємо.

Bump. DISBOARD дозволяє /bump раз на 2 год. Бот дивиться, коли DISBOARD востаннє відповів «Bump» у #moderator-only
(або #chat), і коли знову можна — один раз пінгує власника в #moderator-only. Нічого не знайшов — нагадує не частіше,
ніж раз на REMIND_EVERY. Уночі (23–9 за Берліном) мовчить.
"""
import re
from datetime import datetime, timedelta

import deal_channel
import wishlist

ROLES = {   # роль на сервері → моделі каналу (deal_channel.RULES)
    "Grafikkarten": r"^(?:RTX|RX) ",
    "Konsolen": r"^(?:PS5 Pro|Xbox Series S|Switch OLED|PlayStation Portal)$",
    "Handhelds": r"^(?:Steam Deck|ROG Ally)",
    "Apple": r"^(?:iPad|MacBook|Mac mini)",
    "PC-Teile": r"^(?:Ryzen|Samsung 990)",
    "VR & Kameras": r"^(?:Meta Quest|DJI|GoPro)",
}
COOLDOWN = timedelta(hours=2)
REMIND_EVERY = timedelta(hours=6)
ROLE_REFRESH = timedelta(hours=6)


def role_of(model: str) -> str | None:
    return next((r for r, rx in ROLES.items() if re.search(rx, model or "")), None)


def guild(state: dict) -> str | None:
    if not state.get("guild"):
        gs = wishlist._req("GET", "/users/@me/guilds") or []
        if gs:
            state["guild"] = gs[0]["id"]
    return state.get("guild")


def role_ids(state: dict, now: datetime) -> dict:
    """Назва ролі → id (кеш на ROLE_REFRESH; ролі можуть з'явитися пізніше)."""
    c = state.get("dx_roles") or {}
    if c.get("at") and now - datetime.fromisoformat(c["at"]) < ROLE_REFRESH:
        return c.get("ids") or {}
    roles = wishlist._req("GET", f"/guilds/{guild(state)}/roles") if guild(state) else None
    if roles is None:
        return c.get("ids") or {}
    ids = {r["name"]: r["id"] for r in roles if r.get("name") in ROLES}
    state["dx_roles"] = {"at": now.isoformat(), "ids": ids}
    return ids


def ping_text(role_id: str, model: str, cost: float) -> str:
    return f"🔔 <@&{role_id}> {model} für {deal_channel._num(cost)} €"


def ping_deal(state: dict, channel_id: str | None, model: str, cost: float, now: datetime) -> str | None:
    """Після поста угоди в #deals-de — пінг ролі її категорії. → id повідомлення, якщо надіслано."""
    role = role_of(model)
    if not (role and channel_id and cost):
        return None
    rid = role_ids(state, now).get(role)
    if not rid:
        return None
    js = wishlist._req("POST", f"/channels/{channel_id}/messages",
                       json={"content": ping_text(rid, model, cost), "allowed_mentions": {"parse": [], "roles": [rid]}})
    return (js or {}).get("id")


# ------------------------------------------------------------------------------------------------ bump
BUMP_CMD = "</bump:947088344167366698>"   # клікабельна команда DISBOARD: клік вставляє її в поле вводу


def last_bump(msgs: list[dict]) -> datetime | None:
    """Час останньої успішної відповіді DISBOARD на /bump серед повідомлень."""
    best = None
    for m in msgs or []:
        a = m.get("author") or {}
        if not a.get("bot") or "disboard" not in str(a.get("username") or "").lower():
            continue
        text = " ".join([str(m.get("content") or "")] + [str(e.get("description") or "") for e in m.get("embeds") or []])
        if not re.search(r"bump (?:erfolgreich|done)|bumped", text, re.I):
            continue
        try:
            t = datetime.fromisoformat(str(m.get("timestamp")).replace("Z", "+00:00"))
        except ValueError:
            continue
        best = max(best, t) if best else t
    return best


def bump_due(state: dict, now: datetime, bumped: datetime | None) -> bool:
    """Чи пора нагадати: від останнього bump минуло ≥ 2 год і про цей цикл ще не нагадували; далі (чи bump не видно) — раз на 6 год.
    Сам bump бот не робить: Disboard і Discord забороняють автоматичний."""
    if not 9 <= now.astimezone(deal_channel._BERLIN).hour < 23:
        return False
    last = state.get("dx_bump_reminded")
    last = datetime.fromisoformat(last) if last else None
    if bumped:
        return now - bumped >= COOLDOWN and (last is None or last < bumped or now - last >= REMIND_EVERY)
    return last is None or now - last >= REMIND_EVERY


def bump_round(state: dict, now: datetime) -> bool:
    mod = wishlist.find_channel(state, wishlist.MOD_CHANNEL, "mod_ch")
    if not mod:
        return False
    msgs = list(wishlist._req("GET", f"/channels/{mod}/messages", params={"limit": 30}) or [])
    chat = wishlist.find_channel(state, wishlist.CHAT_CHANNEL, "chat_ch")
    if chat:
        msgs += list(wishlist._req("GET", f"/channels/{chat}/messages", params={"limit": 30}) or [])
    if not bump_due(state, now, last_bump(msgs)):
        return False
    state["dx_bump_reminded"] = now.isoformat()
    owner = state.get("dx_owner")
    if not owner and guild(state):
        owner = str((wishlist._req("GET", f"/guilds/{guild(state)}") or {}).get("owner_id") or "") or None
        state["dx_owner"] = owner
    text = (f"<@{owner}> " if owner else "") + f"⏰ Можна bump'нути: натисни {BUMP_CMD} і Enter (або напиши `/bump`)."
    js = wishlist._req("POST", f"/channels/{mod}/messages",
                       json={"content": text, "allowed_mentions": {"parse": [], "users": [owner] if owner else []}})
    return bool(js)
