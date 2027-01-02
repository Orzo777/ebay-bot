"""Коло публічного каналу «Tech Snipe» (Telegram + Discord): пошук → повна перевірка → пост → «weg».

Запускає research/ebay_watch.py останнім у своєму колі (channel_round). `ew` — сам сторож: спільні лічильники запитів
(CALLS), перевірка продавця, розбір оголошення. Оперативки тут немає й не має бути. 02.01: винесено зі сторожа.
"""
import json
import os
from datetime import datetime, timedelta, timezone

import config
import deal_channel
import discord_extras
import wishlist

PRICES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "research", "ram_prices.json")


def check(ew, client, iid: str, e: dict, state: dict | None = None) -> bool | None:
    """15.12: повна перевірка перед постом, як для RAM: наявність → характеристики → опис → продавець → фото й текст через ШІ.
    True — публікувати; False — ні; None — eBay чи ШІ не відповіли (спробуємо пізніше, без перевірки не публікуємо)."""
    import photo_check
    import requests
    lst, name = e.get("lst") or {}, e.get("name") or ""
    ew.CALLS["n"] += 1
    try:
        r = requests.get(ew.ITEM_URL + iid, headers=client._headers(), timeout=20)
        if r.status_code not in (200, 404):
            return None
        d = r.json() if r.status_code == 200 else {}
    except Exception as ex:
        print(f"   [канал] перевірка {iid}: {ex.__class__.__name__}")
        return None
    title = d.get("title") or lst.get("title") or ""
    desc = d.get("description") or d.get("shortDescription") or ""
    aspects = {a.get("name"): a.get("value") for a in d.get("localizedAspects") or []}
    ew._DETAILS[str(iid)] = ew._details(d)
    fresh_lst = dict(lst, **{k: v for k, v in ew.listing_of(dict(d, itemId=iid)).items() if v is not None}) if d else lst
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
    elif ew.broken_reason(desc) or ew.broken_reason(title):
        why = [f"дефект: {ew.broken_reason(desc) or ew.broken_reason(title)}"]
    else:
        fb = ew.seller_feedback(fresh_lst.get("seller"))
        why = ew.risk_of(fresh_lst, desc, e.get("quick", 0))["hard"] or ew.feedback_risk(fb)["hard"]
        # 16.12: відгуків не видно — публікуємо лише від продавця з великою й чистою історією (цифри дає API), решта чекає
        if not why and fb is None and not (int(fresh_lst.get("fb") or 0) >= 50 and float(fresh_lst.get("pct") or 0) >= 99):
            print(f"   [канал] відгуки не відкрились, продавець малий ({fresh_lst.get('fb')}) — «{title[:50]}» чекає")
            return None
    if not why:
        if not deal_channel.ai_allowed(state, datetime.now(timezone.utc)):
            print("   [канал] Gemini лишаємо оперативці (ліміт каналу або збої) — лот чекає")
            return None
        imgs = [b for b in (photo_check._download(u) for u in ew.ebay_images(d)[:2]) if b]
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


def scan(ew, client, state: dict, now: datetime):
    """14.12: одна модель техніки за раз — найновіші вживані «Sofort-Kaufen» з Німеччини → кандидати в канал."""
    import shortage_watch
    from main import _request_with_backoff
    e = deal_channel.next_model(state, deal_channel.models(shortage_watch.WATCH))
    if not e:
        return
    try:
        with open(PRICES, encoding="utf-8") as fh:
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
    ew.CALLS["n"] += 1
    d = _request_with_backoff("GET", config.EBAY_BROWSE_SEARCH_URL, headers=dict(client._headers(), **ew.HAMBURG_CTX), params=params)
    seen = state.setdefault("ch_seen", {})
    for it in d.get("itemSummaries") or []:
        lst = ew.listing_of(it)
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


def allowed_now(ew, client, state: dict, now: datetime) -> bool:
    """15.12: ліміт 5 000/добу спільний — канали шукають лише тоді, коли основному боту до скидання вистачить."""
    if ew.due(state, "ch_quota_at", 600, now):
        rem, reset = deal_channel.fetch_quota(client)
        if rem is not None:
            state["ch_quota"] = [rem, reset]
    rem, reset = (state.get("ch_quota") or [None, None])[:2]
    ok = deal_channel.quota_ok(rem, reset, now)
    if not ok and ew.due(state, "ch_quota_log", 3600, now):
        print(f"   [канал] пауза: ліміт eBay ({rem} до {reset}) — основний бот важливіший")
    return ok


def round_(ew, client, state: dict, now: datetime, chat: str):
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
    allowed = allowed_now(ew, client, state, now)
    old = deal_channel.to_recheck(state, now) if allowed else None   # 15.12: живі пости — через повну перевірку
    if old:
        iid, e0 = old
        p = state["ch_posted"][iid]
        if deal_channel.avail_fetcher(client, ew.ITEM_URL, ew.CALLS)(iid) not in (True, None):   # уже продано — не видаляти, а «✅ Weg»
            p["v"], p["nc"], v = deal_channel.CHECK_V, "", None
        else:
            v = check(ew, client, iid, e0, state)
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
    if allowed and ew.due(state, "ch_scan_at", deal_channel.SCAN_EVERY, now):
        scan(ew, client, state, now)
    # одна повна перевірка за коло: або старий пост, або новий лот
    iid = deal_channel.publish_due(state, now, send, lambda i, e: check(ew, client, i, e, state)) if allowed and not old else None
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
    if ew.due(state, "wish_at", wishlist.CHECK_EVERY, now):   # 19.12: читаємо #wunschliste (лише Discord, без eBay-запитів)
        try:
            import shortage_watch
            n = wishlist.round_(state, [e[0] for e in deal_channel.models(shortage_watch.WATCH)], now)
            if n:
                print(f"   [wunschliste] відповідей: {n}")
            if wishlist.digest_due(state, now):   # 19.12: раз на добу — зведення власнику в #moderator-only
                print("   [wunschliste] зведення в #moderator-only")
        except Exception as ex:
            print(f"   [wunschliste] {ex.__class__.__name__}")
    if os.getenv("DISCORD_BOT_TOKEN") and ew.due(state, "dx_bump_at", 600, now):   # 20.12: нагадування про /bump
        try:
            if discord_extras.bump_round(state, now):
                print("   [discord] нагадав про bump")
        except Exception as ex:
            print(f"   [wunschliste] {ex.__class__.__name__}")
    try:
        with open(PRICES, encoding="utf-8") as fh:
            hist = (json.load(fh).get("shortage") or {}).get("hist") or {}
    except (OSError, ValueError):
        hist = {}

    if hook_de:   # 15.12: щойно підключений Discord — не порожній: угоди з Telegram, що ще продаються
        one = deal_channel.avail_fetcher(client, ew.ITEM_URL, ew.CALLS)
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
    if allowed and ew.due(state, "ch_gone_at", deal_channel.CHECK_EVERY, now):
        n = deal_channel.update_gone(state, now, deal_channel.avail_fetcher(client, ew.ITEM_URL, ew.CALLS), edit)
        if n:
            print(f"   [канал] позначено «weg»: {n}")
