"""Прогін каналу на справжніх оголошеннях без публікації (16.12): найдешевші лоти кожної моделі → уся перевірка, як перед постом.

Користувач: «змоделюй усі можливі ситуації і перевіряй одразу скриптом, а не чекай до вечора». Друкує для кожного лота вердикт,
причину й початок опису — щоб очима звірити, чи бот правий. Нічого не публікує.
    python channel/channel_audit.py --per 3 [--up 0.97] [--ai]     # --ai — з Gemini (у GitHub Actions: channel_audit.yml)
Gemini: не більше --max-ai запитів, пауза 5 с, дві невдачі поспіль — стоп (ліміт потрібен оперативці).
"""
import argparse
import html
import json
import os
import re
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, ".")
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "research"))
sys.path.insert(0, HERE)
import config
import channel_round
import deal_channel as dc
import ebay_watch as ew
import photo_check
import shortage_watch as sw


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per", type=int, default=3, help="скільки найдешевших лотів на модель")
    ap.add_argument("--up", type=float, default=0.97, help="до якої частки базової ціни брати (у каналі — SHARE)")
    ap.add_argument("--ai", action="store_true")
    ap.add_argument("--max-ai", type=int, default=45)
    a = ap.parse_args()
    from main import _request_with_backoff
    client, now = ew._client(), datetime.now(timezone.utc)
    rem, reset = dc.fetch_quota(client)
    print(f"ліміт eBay: {rem} до {reset}")
    if not dc.quota_ok((rem or 0) - 200, reset, now):
        print("запитів мало — оперативка важливіша, виходжу")
        return
    hist = (json.load(open(channel_round.PRICES, encoding="utf-8"))
            .get("shortage") or {}).get("hist") or {}
    real, used, last = photo_check.ask_gemini, [0, 0], {}

    def ask(images, prompt, **k):
        last.clear()
        if not a.ai:
            return {"is_expected_product": "yes", "product_seen": "(без ШІ)"}
        if used[0] >= a.max_ai or used[1] >= 2:
            return None
        time.sleep(5)
        used[0] += 1
        js = real(images, prompt, **k)
        used[1] = 0 if js else used[1] + 1
        last.update(js or {})
        return js
    photo_check.ask_gemini = ask
    ok = bad = wait = 0
    for e in dc.models(sw.WATCH):
        ref = dc.ref_price(hist, e[0], now)
        if ref is None:
            continue
        p = {"q": e[1], "limit": 200, "filter": "buyingOptions:{FIXED_PRICE},conditionIds:{3000},itemLocationCountry:DE,priceCurrency:EUR,"
             f"price:[{e[3]}..{int(ref * a.up)}]"}
        if e[2]:
            p["category_ids"] = e[2]
        d = _request_with_backoff("GET", config.EBAY_BROWSE_SEARCH_URL, headers=dict(client._headers(), **ew.HAMBURG_CTX), params=p)
        rows = []
        for it in d.get("itemSummaries") or []:
            lst = ew.listing_of(it)
            lst["cats"] = [c.get("categoryName") for c in it.get("categories") or []]
            share, dc.SHARE = dc.SHARE, a.up
            disc = dc.candidate(e, lst, ref)
            dc.SHARE = share
            if disc is not None:
                rows.append((disc, lst))
        for disc, lst in sorted(rows, key=lambda x: -x[0])[:a.per]:
            print(f"\n=== {e[0]} · {lst['price'] + lst['ship']:.0f} € (−{disc * 100:.0f}% від {ref:.0f}) · {lst['title'][:90]} · {lst['url']}")
            v = channel_round.check(ew, client, lst["id"], {"name": e[0], "lst": lst, "quick": ref}, None)
            print(f"    → {'ПОСТ' if v else 'НІ' if v is False else 'НЕ ПЕРЕВІРЕНО'}" + (f" | ШІ: {json.dumps(last, ensure_ascii=False)[:420]}" if last else ""))
            ok, bad, wait = ok + (v is True), bad + (v is False), wait + (v is None)
            if v:
                import requests
                t = requests.get(ew.ITEM_URL + lst["id"], headers=client._headers(), timeout=20).json().get("description") or ""
                t = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(style|script)\b.*?</\1\s*>", " ", t)))
                print("    опис: " + re.sub(r"\s+", " ", t)[:600])
    print(f"\nпройшло {ok}, відхилено {bad}, не перевірено {wait}; запитів Gemini {used[0]}")


if __name__ == "__main__":
    main()
