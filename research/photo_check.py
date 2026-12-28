"""Перевірка фото оголошення через Gemini (безкоштовний рівень Google AI Studio, ключ GEMINI_API_KEY).

29.09: «Corsair Dominator DDR4 32 GB» за €80 — на фото наклейки «8GB (2x4GB)», тобто 4×4 = 16 ГБ; назва брехала.
Картка йде в Telegram одразу, як і раніше; через кілька секунд бот дописує в неї рядок «📷 …» (editMessageText).
Немає ключа, ліміт вичерпано, модель не відповіла — рядка просто не буде, картка лишається як є.

Ручна перевірка:
    python research/photo_check.py https://www.kleinanzeigen.de/s-anzeige/... "назва" ціна
"""
from __future__ import annotations

import base64
import json
import os
import re
import time

# Модель — найновіша Flash за псевдонімом; якщо псевдонім зникне, пробуємо конкретні
MODELS = [m for m in [os.getenv("GEMINI_MODEL"), "gemini-flash-lite-latest", "gemini-flash-latest"] if m]   # решту — discover_models()
API = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MAX_IMAGES = 3
TIMEOUT = 20
_working = {}

_KA_IMG = re.compile(r"img\.kleinanzeigen\.de/api/v1/prod-ads/images/([0-9a-f]{2}/[0-9a-f-]{36})")


def ka_images(page: str) -> list[str]:
    """Фото з HTML сторінки оголошення KA, у порядку галереї (перше — головне), великий розмір.
    Лише до блоку «схожі оголошення» (srpimagebox): 04.10 у G.Skill з одним фото бот узяв ще два чужі (Timetec,
    Corsair Dominator) — перевірка фото порівнювала б назву з чужими планками."""
    page = page or ""
    cuts = [i for i in (page.find('id="vap-smlrads"'), page.find('class="ad-listitem'), page.find("srpimagebox")) if i > 0]
    ids = list(dict.fromkeys(_KA_IMG.findall(page[:min(cuts)] if cuts else page)))
    return [f"https://img.kleinanzeigen.de/api/v1/prod-ads/images/{i}?rule=$_57.JPG" for i in ids[:MAX_IMAGES]]


def ebay_images(item: dict) -> list[str]:
    urls = [(item.get("image") or {}).get("imageUrl")] + [x.get("imageUrl") for x in item.get("additionalImages") or []]
    urls = [re.sub(r"/s-l\d+\.", "/s-l800.", u) for u in urls if u]   # 1600 px не потрібні — швидше відповідь моделі
    return list(dict.fromkeys(urls))[:MAX_IMAGES]


# ----------------------------------------------------------------------------- що ми очікуємо (з нашої оцінки)
def expectation(res: dict) -> dict:
    t = res.get("type", "")
    if "total" in res:   # оперативка: «DDR4 UDIMM 32 ГБ (2×16) кіт», «DDR5 SO-DIMM 16 ГБ (одна планка)»
        m = re.search(r"\((\d)×(\d+)\)", t)
        modules, per = (int(m.group(1)), int(m.group(2))) if m else (1, res["total"])
        if res.get("kit_unknown"):
            modules, per = 2, res["total"] // 2
        return dict(kind="ram", gen=t[:4].upper(), laptop="SO-DIMM" in t, total=res["total"], modules=modules, per=per)
    for key, name in [("Series X", "xbox series x"), ("Switch 2", "switch 2"), ("OLED", "switch oled"), ("Lite", "switch lite"),
                      ("V1/V2", "switch v1/v2"), ("Digital", "ps5 digital"), ("PS5", "ps5 disc")]:
        if key in t:
            return dict(kind="console", model=name)
    return dict(kind="other")


PROMPT = """You inspect photos of a used item from a German classifieds listing. Title: "{title}".
Look ONLY at the photos (not the title) and answer with JSON:
{{"shown": "short description of what the photos show",
  "label_text": "exact text you can read on RAM module stickers (part number, capacity line like 8GB (2x4GB)), else empty",
  "ram_modules_visible": number of distinct RAM sticks visible in one photo (max over photos) or null,
  "ram_sticks_total": number of DIFFERENT physical RAM sticks shown across ALL photos together (front and back of the same
      stick = 1; two close-ups of two different sticks = 2) or null if you cannot tell,
  "ram_gb_per_module": capacity of ONE stick in GB or null. A Corsair/G.Skill kit sticker like "8GB (2x4GB)" or "32GB (2x16GB)"
      is printed on every stick of the kit and means per-stick = the number inside the parentheses (4 or 16),
  "ram_form": "desktop" (long DIMM, 288/240 pins) or "laptop" (short SO-DIMM) or null,
  "ram_gen": "DDR3" | "DDR4" | "DDR5" | null,
  "ram_server": true ONLY for server Registered modules (RDIMM/LRDIMM): sticker codes like "PC4-2666V-RE1", "PC4-2133P-RA0",
      "PC3-10600R", "2Rx4", "REG", part numbers like HMA82GR7…, M393A…, MTA18ASF…72PDZ, KSM…R…, or a small register
      chip (marked e.g. IDT / Renesas / Montage "4RCD…") in the MIDDLE of the stick between the memory chips;
      false for normal desktop/laptop RAM (codes like "-UA2", "-SA1", "-U", "-S") and false for UNBUFFERED ECC sticks
      (codes "-EE1", "-EB2", part numbers HMA…U7…, M391A…, MTA…72AZ — they have a 9th memory chip but no register chip);
      null if you cannot tell,
  "ram_ecc_unbuffered": true if the stickers show unbuffered ECC (codes "-E…" like "PC4-2666V-EE1", HMA…U7…, M391A…), else false,
  "console_model": one of "xbox series x", "xbox series s", "xbox one", "ps5 disc", "ps5 digital", "ps5 pro", "ps4",
      "switch 2", "switch oled", "switch v1/v2", "switch lite", "other", or null if no console is visible.
      PS5 disc = has a disc slot/drive bulge; Series X = tall black tower, Series S = small white box,
  "only_box_or_accessory": true if the photos show only packaging, a video game, a controller, a headset, a camera or another
      accessory but no console itself / no RAM stick (a console's own box next to the console does not count),
  "visible_damage": true if cracks, burn marks, missing parts or bent pins are clearly visible,
  "confidence": "high" | "medium" | "low"{desc_fields}}}"""

# 19.10 (користувач: «бот пропустив зламане / шахрая як вигідно — сам прочитав в описі»): той самий запит читає ще й
# назву, ціну, ринкову ціну й опис — як людина, а не регулярними виразами. Суворо: лише те, що прямо написано.
DESC_BLOCK = """

Also read the listing TEXT below (German). Price asked: {price} EUR. Typical used selling price of this item on eBay: about {market} EUR.
Title: "{title}"
Seller info: {seller}
Description (may be cut): <<<{desc}>>>
"""
DESC_FIELDS = """,
  "desc_problem": "" or one of:
      "defect" — the seller states the item itself is broken, faulty or unstable (crashes, bluescreens, memory errors, one stick
          not working, freezes, no picture, overheating, "für Bastler", "defekt"). NOT a defect: negations ("keine Probleme",
          "nie Abstürze", "0 Fehler"), legal boilerplate ("Privatverkauf, keine Garantie / Gewährleistung / Rücknahme",
          "ohne Gewähr"), cosmetic scratches, a broken accessory that is not the item;
      "not_the_item" — sold is something else than the title suggests (only box, only one stick when the title implies a kit —
          e.g. the title says "2x 32GB" / "64GB Kit" but the text speaks of "dieses Modul", "der Riegel ist", "ein Modul",
          or the price is for one stick only,
          an accessory, a wanted/search ad, a swap request, a different capacity or generation);
      "price_per_unit" — the price is per stick / per piece, the full set costs more;
      "scam" — clear fraud signals: asks to pay or chat outside the platform (WhatsApp, e-mail, PayPal Freunde, Vorkasse,
          bank transfer), copy-paste stock text with "new" items at far below the typical price, or similar,
  "desc_quote": the exact short German phrase (max 120 chars) from the description or title that proves desc_problem, else "",
  "desc_untested": true only if the seller says it is untested / cannot test / does not know if it works,
  "desc_note_uk": one short sentence in Ukrainian (max 100 chars) with what a buyer must know, else "",
  "desc_confidence": "high" | "medium" | "low" for desc_problem,
  "price_covers_modules": how many RAM sticks the asking price buys according to the TEXT (read every sentence about the price,
      e.g. "Der Preis gilt für ein 32gb Ram", "Preis pro Riegel", "einzeln abzugeben", "beide zusammen"); null if the text
      does not say or the item is not RAM"""
DESC_PROBLEM_UK = {"defect": "продавець пише про несправність", "not_the_item": "продається не те, що в назві",
                   "price_per_unit": "ціна за одну планку / штуку", "scam": "ознаки шахрайства"}


def _download(url: str) -> bytes | None:
    import requests
    try:
        r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
        return r.content if r.status_code == 200 and len(r.content) > 1000 else None
    except Exception:
        return None


def discover_models(key: str) -> list[str]:
    """Доступні цьому ключу Flash-моделі з підтримкою зображень (29.09: 2.5/2.0 уже «no longer available to new users»).
    Найновіші — першими; без TTS/image-generation/live/embedding."""
    if "list" in _working:
        return _working["list"]
    import requests
    names = []
    try:
        r = requests.get("https://generativelanguage.googleapis.com/v1beta/models", headers={"x-goog-api-key": key},
                         params={"pageSize": 200}, timeout=10)
        for m in r.json().get("models", []):
            n = m.get("name", "").split("/")[-1]
            if ("flash" in n and "generateContent" in (m.get("supportedGenerationMethods") or [])
                    and not re.search(r"tts|image|live|embed|audio|thinking-exp|native", n)):
                names.append(n)
    except Exception as e:
        print(f"   [фото] список моделей: {e.__class__.__name__}")

    def ver(n):
        v = re.search(r"(\d+(?:\.\d+)?)", n)
        return (float(v.group(1)) if v else 0, "lite" not in n, "preview" not in n and "exp" not in n)
    _working["list"] = sorted(names, key=ver, reverse=True)
    return _working["list"]


def ask_gemini(images: list[bytes], prompt: str, key: str | None = None, allow_text: bool = False, budget: float = 50,
               temperature: float = 0) -> dict | None:
    """allow_text — запит без фото (тексти продавцям, seller_msg.py); budget — скільки секунд чекати разом."""
    import requests
    key = key or os.getenv("GEMINI_API_KEY")
    if not key or not (images or allow_text):
        return None
    parts = [{"text": prompt}] + [{"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(b).decode()}}
                                  for b in images]
    body = {"contents": [{"parts": parts}],
            "generationConfig": {"temperature": temperature, "responseMimeType": "application/json"}}
    order = ([_working["m"]] if "m" in _working else []) + [m for m in MODELS + discover_models(key)
                                                            if m != _working.get("m")]
    order = list(dict.fromkeys(order))[:8]
    t_end = time.time() + budget   # картка вже в Telegram; довше за ~40 с рядок «📷» не чекаємо
    for i, model in enumerate(order + order[:2]):   # 503 «high demand» (29.09) — інша модель, потім ще раз перші дві
        if i == len(order) and time.time() + 20 < t_end:   # 28.10: усі перевантажені — пауза перед другою спробою
            time.sleep(10)
        if time.time() > t_end:
            break
        try:
            r = requests.post(API.format(model), headers={"x-goog-api-key": key}, json=body, timeout=min(TIMEOUT, budget))
        except Exception as e:
            print(f"   [фото] {model}: {e.__class__.__name__}")
            continue
        if r.status_code in (400, 404, 500, 503):   # моделі немає / перевантажена — наступна
            print(f"   [фото] {model}: {r.status_code} {r.text[:120]}")
            time.sleep(1)
            continue
        if r.status_code != 200:   # 429 — ліміт безкоштовного рівня; картка лишається без рядка
            print(f"   [фото] {model}: {r.status_code} {r.text[:160]}")
            return None
        _working["m"] = model
        try:
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(re.sub(r"^```(?:json)?|```$", "", text.strip()).strip())
        except Exception:
            print(f"   [фото] {model}: не JSON: {r.text[:160]}")
            return None
    return None


# ----------------------------------------------------------------------------- порівняння
def compare(exp: dict, ph: dict) -> tuple[list[str], list[str]]:
    """→ (розбіжності, попередження)."""
    bad, warn = [], []
    if not ph:
        return bad, warn
    prob = ph.get("desc_problem") or ""
    if prob in DESC_PROBLEM_UK and ph.get("desc_confidence") != "low":   # 19.10: опис — окремо від упевненості щодо фото
        q = (ph.get("desc_quote") or "").strip()
        bad.append("в описі: " + (ph.get("desc_note_uk") or DESC_PROBLEM_UK[prob]).strip().rstrip(".")
                   + (f" — «{q[:120]}»" if q else ""))
    elif ph.get("desc_untested"):
        warn.append("продавець не тестував — бери лише з поправкою на ризик")
    pcm = ph.get("price_covers_modules")
    if (exp["kind"] == "ram" and isinstance(pcm, int) and 0 < pcm < exp["modules"] and prob not in DESC_PROBLEM_UK
            and ph.get("desc_confidence") != "low"):   # 28.10: «Der Preis gilt für ein 32gb Ram!» при «2x 32GB» у назві
        bad.append(f"в описі: ціна за {pcm} планку з {exp['modules']} — увесь набір у {exp['modules'] // pcm} рази дорожчий")
    if ph.get("confidence") == "low" or ph.get("_text_only"):
        return bad, warn
    if ph.get("only_box_or_accessory"):
        bad.append("на фото лише коробка / аксесуар, самого товару не видно")
    if ph.get("visible_damage"):
        warn.append("на фото видно пошкодження")
    if exp["kind"] == "ram":
        from ram_parse import ECC_UDIMM, SERVER_PART
        label = ph.get("label_text") or ""
        ecc_u = ph.get("ram_ecc_unbuffered") is True or bool(ECC_UDIMM.search(label))
        if re.search(SERVER_PART, label, re.I) or (ph.get("ram_server") is True and not ecc_u):
            bad.append(SERVER_MSG + " — у звичайний ПК не піде, продається дешево")
        per, vis = ph.get("ram_gb_per_module"), ph.get("ram_modules_visible")
        if isinstance(per, int) and per and per != exp["per"]:
            n = vis if isinstance(vis, int) and vis > 1 else None
            bad.append(f"на наклейці {per} GB на планку" + (f", планок видно {n} → разом {n * per} GB" if n else "")
                       + f" (у назві {exp['total']} GB, ми рахували {exp['modules']}×{exp['per']})")
        elif only_one_shown(exp, ph):
            bad.append(ONE_STICK_MSG + f" з {exp['modules']} — решти може й не бути")
        elif isinstance(vis, int) and vis > exp["modules"] and exp["modules"] >= 1 and not per:
            warn.append(f"на фото {vis} планки, а ми рахували {exp['modules']} — уточни, що продається")
        form = ph.get("ram_form")
        if form == "laptop" and not exp["laptop"]:
            bad.append("на фото ноутбучні планки (SO-DIMM), а не настільні")
        elif form == "desktop" and exp["laptop"]:
            bad.append("на фото настільні планки, а не ноутбучні (SO-DIMM)")
        gen = (ph.get("ram_gen") or "").upper()
        if gen in ("DDR3", "DDR4", "DDR5") and gen != exp["gen"]:
            bad.append(f"на наклейці {gen}, а не {exp['gen']}")
    elif exp["kind"] == "console":
        m = (ph.get("console_model") or "").lower()
        if m and m not in ("other", exp["model"]) and not (exp["model"] == "switch v1/v2" and m.startswith("switch")
                                                           and m != "switch 2"):
            bad.append(f"на фото, схоже, {m}, а не {exp['model']}")
    return bad, warn


STATS = {"ok": 0, "fail": 0}
SERVER_MSG = "на фото серверна пам'ять (Registered ECC)"
ONE_STICK_MSG = "на фото лише 1 планка"


def only_one_shown(exp: dict, ph: dict) -> bool:
    """28.12 (користувач: «тільки 1 планка з 4, яких може і не бути — пропускаємо»): Micron 4×32 ГБ за 470 € з одним фото
    однієї планки пройшов як «торгуйся». На всіх фото разом одна планка, а продають кілька → картки не буде."""
    shown = [n for n in (ph.get("ram_modules_visible"), ph.get("ram_sticks_total")) if isinstance(n, int)]
    return exp["modules"] > 1 and bool(shown) and max(shown) == 1


AI_FAILED = "⚠️ ШІ не відповів — опис і фото НЕ перевірені: прочитай опис сам (скільки планок і за що ціна)"

# 30.10 (користувач: «G.Skill 64 GB за 200 € — на фото 4×16, а бот лише „фото не збігається“, замість перерахувати, чи
# все одно вигідно; і дай текст продавцю „ціна за всі 4 планки?“»). Той самий обсяг, інша розкладка (4×16 замість 2×32,
# 2×16 замість 1×32) — не розбіжність, а уточнення: оцінюємо заново за фото.
_CONTEXT_KEYS = ("desc", "risk_lines", "buy_now", "ai_seller", "link", "pickup_hint")


def relayout(exp: dict, ph: dict, res: dict, title: str) -> dict | None:
    """Фото: той самий обсяг, інша кількість планок → нова оцінка (ram_alert.evaluate) з контекстом картки; None — ні."""
    if exp.get("kind") != "ram" or ph.get("confidence") == "low" or ph.get("_text_only"):
        return None
    per, vis = ph.get("ram_gb_per_module"), ph.get("ram_modules_visible")
    if not (isinstance(per, int) and isinstance(vis, int) and vis in (1, 2, 4) and per != exp["per"]
            and per * vis == exp["total"]):
        return None
    import ram_alert
    r2 = ram_alert.evaluate(f"{title} {vis}x{per}GB", res.get("price") or 0, res.get("ship_in"), vb=bool(res.get("vb")))
    if "net_q" not in r2:
        return None
    if res.get("pickup"):
        r2 = ram_alert.apply_pickup(r2)
    for k in _CONTEXT_KEYS:
        if k in res and k not in r2:
            r2[k] = res[k]
    r2.update(title=res.get("title") or title, layout=(vis, per), was=(exp["modules"], exp["per"]))
    return r2


def seller_question(r2: dict) -> str:
    """Людський текст продавцю німецькою: за скільки планок ціна (опис мовчить)."""
    vis, per = r2["layout"]
    if vis == 1:
        return f"Hallo! Auf den Fotos sehe ich einen Riegel mit {per} GB – ist das ein einzelnes Modul? Danke!"
    return (f"Hallo! Auf den Fotos sehe ich {vis} Riegel à {per} GB – gilt der Preis von {r2['price']:.0f} € "
            f"für alle {vis} zusammen? Danke!")


def photo_line(res: dict, title: str, image_urls: list[str], budget: float = 50) -> tuple[str, bool] | None:
    """→ (рядок для картки, чи є розбіжність) або None (немає ключа / фото / опису).
    28.10: Gemini не відповів (503 / таймаут) — не мовчимо: рядок AI_FAILED (користувач ледь не купив планку «за кіт»)."""
    from html import escape
    desc = (res.get("desc") or "").strip()
    if not os.getenv("GEMINI_API_KEY") or not (image_urls or desc):
        return None
    exp = expectation(res)
    if exp["kind"] == "other":
        return None
    t0 = time.time()
    imgs = [b for b in (_download(u) for u in image_urls[:MAX_IMAGES]) if b]
    prompt = PROMPT.format(title=title.replace('"', "'")[:120], desc_fields=DESC_FIELDS if desc else "")
    if desc:
        market = res.get("median_sale") or res.get("quick_sale") or 0
        prompt += DESC_BLOCK.format(price=f"{res.get('price') or 0:.0f}", market=f"{market:.0f}", title=title.replace('"', "'")[:150],
                                    seller=res.get("ai_seller") or " · ".join(res.get("risk_lines") or []) or "—", desc=desc[:2500].replace(">>>", ">"))
    ph = ask_gemini(imgs, prompt, allow_text=bool(desc), budget=budget)
    if ph is not None and not imgs:
        ph["_text_only"] = True   # без фото — висновки лише з тексту
    if imgs:   # для сторожа: чи відповідає Gemini (research/health.py)
        STATS["ok" if ph else "fail"] += 1
    print(f"   [фото] {len(imgs)} фото, {time.time() - t0:.1f} с: {json.dumps(ph, ensure_ascii=False)[:300] if ph else '—'}")
    if not ph:
        return (AI_FAILED, False) if (imgs or desc) else None
    bad, warn = compare(exp, ph)
    label = (ph.get("label_text") or "").strip()
    lbl = f" · наклейка «{escape(label[:60])}»" if label else ""
    r2 = relayout(exp, ph, res, title)
    if r2:
        bad = [b for b in bad if not b.startswith("на наклейці")]
    if r2 and not bad:
        res["_relayout"] = r2
        vis, per = r2["layout"]
        what = f"на фото {vis} {'планка' if vis == 1 else 'планки'} по {per} ГБ (а не {exp['modules']}×{exp['per']})"
        if r2.get("verdict") == "SKIP":
            import ram_alert
            cap = ram_alert.item_for(r2, r2["cap"]) if r2.get("cap") else None
            return ("📷 <b>⛔ НЕ БЕРИ:</b> " + escape(what) + f" — як {vis}×{per} ГБ не вигідно"
                    + (f": бери до {cap:.0f} €" if cap and cap > 0 else "") + lbl, True)
        return ("📷 🔄 <b>Перерахував за фото:</b> " + escape(what) + lbl
                + ("\n📷 ⚠️ " + escape("; ".join(warn)) if warn else ""), True)
    if bad:
        head = "⛔ НЕ БЕРИ:" if any(b.startswith("в описі") for b in bad) else "⛔ ФОТО НЕ ЗБІГАЄТЬСЯ З НАЗВОЮ:"
        return ("📷 <b>" + head + "</b> " + escape("; ".join(bad)) + lbl
                + ("\n📷 ⚠️ " + escape("; ".join(warn)) if warn else "") + "\nНе купуй, поки продавець не пояснить.", True)
    if ph.get("_text_only"):
        return ("📝 Опис прочитано ✓" + ("\n📝 ⚠️ " + escape("; ".join(warn)) if warn else ""), False)
    if ph.get("confidence") == "low":
        return "📷 Фото нечіткі — модель не впевнена, глянь сам" + lbl, False
    return "📷 Фото збігається з назвою ✓" + lbl + ("\n📷 ⚠️ " + escape("; ".join(warn)) if warn else ""), False


def add_to_card(message_id: int | None, html_text: str, reply_markup: str | None, res: dict, title: str,
                image_urls: list[str], collapse_server: bool = False) -> bool:
    """Дописує рядок «📷 …» у вже надіслану картку. Розбіжність — угору картки, «✓» — вниз.
    collapse_server (картки з підписок KA): серверна пам'ять на фото — картку згортаємо в один рядок без кнопок."""
    if not message_id:
        return False
    got = photo_line(res, title, image_urls, budget=90)   # картка вже в Telegram — можна чекати довше (503 «high demand»)
    if not got:
        return False
    line, bad = got
    if line == AI_FAILED:   # 28.10: не перевірено — угору картки, щоб не прочитати «ВИГІДНО» і не купити наосліп
        bad = True
    import requests

    import config
    from html import escape
    from ram_alert import add_check
    text = (line + "\n\n" + html_text) if bad else add_check(html_text, line)   # 14.10: у блок перевірок картки
    r2 = res.get("_relayout")
    if r2 and "НЕ БЕРИ" not in line:   # 30.10: інша розкладка за фото — уся картка заново (вердикт, межі, заробіток)
        from ram_alert import format_html
        text = line + "\n\n" + format_html(r2)
    if r2:   # опис не каже, скільки планок, — питання продавцю однією кнопкою (копіюється)
        from ram_alert import desc_facts
        if not desc_facts(res.get("desc"), r2).get("kit_ok"):
            try:
                kb = json.loads(reply_markup) if reply_markup else {"inline_keyboard": []}
                kb["inline_keyboard"].insert(0, [{"text": "📋 Питання продавцю: за скільки планок ціна?",
                                                  "copy_text": {"text": seller_question(r2)}}])
                reply_markup = json.dumps(kb, ensure_ascii=False)
            except (ValueError, KeyError, TypeError):
                pass
    why_folded = next((m for m in (SERVER_MSG, ONE_STICK_MSG) if escape(m) in line), None) if collapse_server and bad else None
    folded = why_folded is not None
    if folded:   # 03.10: користувач хоче, щоб такі картки відсіювались, а не висіли з ⛔
        note = "у звичайний ПК не піде" if why_folded == SERVER_MSG else "решти може й не бути, пропускаємо"
        text = (f"🗑 <b>Відсіяно: {escape(why_folded)}</b> — {note}\n"
                f"<i>{escape(title[:90])}</i> · {res.get('price', 0):.0f} €")
    elif bad and "НЕ БЕРИ" in line:   # 19.10: дефект / не той товар з опису — «вигідно» з картки геть, кнопки лишаються
        text = line.replace("📷 ", "", 1) + f"\n\n<i>{escape(title[:90])}</i> · {res.get('price', 0):.0f} €"
    data = {"chat_id": config.TELEGRAM_CHAT_ID, "message_id": message_id, "text": text[:4096], "parse_mode": "HTML",
            "disable_web_page_preview": "true"}
    if reply_markup and not folded:   # без reply_markup Telegram прибирає кнопки
        data["reply_markup"] = reply_markup
    try:
        r = requests.post(f"{config.TELEGRAM_API_BASE}/bot{config.TELEGRAM_BOT_TOKEN}/editMessageText", data=data, timeout=15)
        if r.status_code != 200:
            print(f"   [фото] editMessageText {r.status_code}: {r.text[:160]}")
        return r.status_code == 200
    except Exception as e:
        print(f"   [фото] editMessageText: {e.__class__.__name__}")
        return False


if __name__ == "__main__":
    import sys

    sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.dirname(os.path.abspath(__file__))]
    import requests

    from console_alert import evaluate_console
    from ram_alert import evaluate
    url, title, price = sys.argv[1], sys.argv[2], float(sys.argv[3])
    res = evaluate_console(title, price) or evaluate(title, price)
    if "kleinanzeigen" in url:
        imgs = ka_images(requests.get(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "de-DE"}, timeout=15).text)
    else:
        from ebay_watch import _client, ebay_item_id
        from main import _request_with_backoff
        c = _client()
        it = _request_with_backoff("GET", "https://api.ebay.com/buy/browse/v1/item/get_item_by_legacy_id",
                                   headers=c._headers(), params={"legacy_item_id": ebay_item_id(url)})
        imgs = ebay_images(it)
    print("моделі:", discover_models(os.getenv("GEMINI_API_KEY", "")))
    print("очікуємо:", expectation(res), "\nфото:", imgs)
    print(photo_line(res, title, imgs))
