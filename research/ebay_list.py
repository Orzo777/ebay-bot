"""Публікація оголошення на eBay.de з бота «Облік і продаж» (09.10).

Потік: «ebay вхід» у боті → посилання на сторінку дозволу eBay → користувач входить і тисне «Agree» →
адресу сторінки, куди eBay перекинув (з ?code=…), вставляє в бот → тут код міняємо на ключ (refresh token, 18 міс.),
ключ шифровано повертаємо в Apps Script (Script Properties) — у GitHub і в журналах його немає.
Далі кнопка «🚀 Виставити» на картці «продати N»: фото з обліку → eBay (Media API) →
VerifyAddFixedPriceItem (помилки — у бот, нічого не публікуємо) → AddFixedPriceItem → посилання + «Виставлено» в обліку.
Trading API (XML): доставка й повернення задаються прямо в оголошенні, без окремих «Rahmenbedingungen».
Мережа — лише через переданий post (у тестах — заглушка).
"""
import base64
import html
import re
import xml.etree.ElementTree as ET
from urllib.parse import parse_qs, unquote, urlencode, urlparse

AUTH_URL = "https://auth.ebay.com/oauth2/authorize"
TOKEN_URL = "https://api.ebay.com/identity/v1/oauth2/token"
TRADING_URL = "https://api.ebay.com/ws/api.dll"
MEDIA_URL = "https://apim.ebay.com/commerce/media/v1_beta/image/create_image_from_file"
SCOPES = ["https://api.ebay.com/oauth/api_scope", "https://api.ebay.com/oauth/api_scope/sell.inventory",
          "https://api.ebay.com/oauth/api_scope/sell.account", "https://api.ebay.com/oauth/api_scope/sell.fulfillment"]
# 31.10: фактичні витрати по продажах (етикетка, реклама) — research/finances.py. У дозвіл («ebay вхід») — разом з
# рештою; ключ звичайних викликів — без нього, щоб старий дозвіл (без sell.finances) далі працював для всього іншого.
FIN_SCOPE = "https://api.ebay.com/oauth/api_scope/sell.finances"
SITE_DE, COMPAT = "77", "1311"
NS = "{urn:ebay:apis:eBLBaseComponents}"
CATEGORY = {"ram": "170083", "console": "139971"}   # Taxonomy API 09.10: «Arbeitsspeicher (RAM)», «Konsolen»
CONDITION_USED = "3000"                              # «Gebraucht» — дозволено в обох категоріях (Metadata API 09.10)
SHIP_SERVICE = "DE_DHLPaket"
MAX_PHOTOS = 12
LOCATION = "Hamburg"


class EbayError(Exception):
    pass


class AuthError(EbayError):
    """Ключ недійсний / прострочений — треба «ebay вхід» ще раз."""


class MaybePublished(EbayError):
    """17.12: останній крок (Add) відправлено, а відповідь незрозуміла — оголошення могло з'явитися."""


def _basic(app_id: str, cert_id: str) -> str:
    return "Basic " + base64.b64encode(f"{app_id}:{cert_id}".encode()).decode()


def consent_url(app_id: str, runame: str, state: str = "ebaybot") -> str:
    return AUTH_URL + "?" + urlencode({"client_id": app_id, "redirect_uri": runame, "response_type": "code",
                                       "scope": " ".join(SCOPES + [FIN_SCOPE]), "state": state})


def code_from(text: str) -> str | None:
    """Код дозволу з адреси, яку користувач вставив у бот (або сам код «v^1.1#…»)."""
    text = (text or "").strip()
    m = re.search(r"https?://\S+", text)
    if m:
        q = parse_qs(urlparse(m.group(0)).query)
        if q.get("code"):
            return q["code"][0]
    m = re.search(r"(?:^|[?&\s])code=([^&\s]+)", text)
    if m:
        return unquote(m.group(1))
    m = re.search(r"\bv\^1\.1#\S+", text)
    return m.group(0) if m else None


def _token_call(data: dict, app_id: str, cert_id: str, post) -> dict:
    r = post(TOKEN_URL, headers={"Content-Type": "application/x-www-form-urlencoded", "Authorization": _basic(app_id, cert_id)},
             data=data, timeout=20)
    try:
        j = r.json()
    except ValueError:
        j = {}
    if r.status_code != 200:
        msg = j.get("error_description") or j.get("error") or f"HTTP {r.status_code}"
        raise (AuthError if j.get("error") in ("invalid_grant", "invalid_request") else EbayError)(msg)
    return j


def exchange_code(code: str, app_id: str, cert_id: str, runame: str, post) -> tuple[str, int]:
    """Код (дійсний 5 хв) → (refresh token, скільки секунд дійсний)."""
    j = _token_call({"grant_type": "authorization_code", "code": code, "redirect_uri": runame}, app_id, cert_id, post)
    if not j.get("refresh_token"):
        raise EbayError("eBay не дав ключ (refresh_token)")
    return j["refresh_token"], int(j.get("refresh_token_expires_in") or 0)


def access_token(refresh: str, app_id: str, cert_id: str, post, scopes: list | None = None) -> str:
    j = _token_call({"grant_type": "refresh_token", "refresh_token": refresh, "scope": " ".join(scopes or SCOPES)}, app_id, cert_id, post)
    return j["access_token"]


# ----------------------------------------------------------------------------- Trading API
def _headers(call: str, token: str) -> dict:
    return {"X-EBAY-API-SITEID": SITE_DE, "X-EBAY-API-COMPATIBILITY-LEVEL": COMPAT, "X-EBAY-API-CALL-NAME": call,
            "X-EBAY-API-IAF-TOKEN": token}


def _request(call: str, body: str) -> str:
    return (f'<?xml version="1.0" encoding="utf-8"?><{call}Request xmlns="urn:ebay:apis:eBLBaseComponents">'
            f"<ErrorLanguage>en_US</ErrorLanguage><WarningLevel>High</WarningLevel>{body}</{call}Request>")


def _parse(r) -> ET.Element:
    try:
        return ET.fromstring(r.content)
    except ET.ParseError:
        raise EbayError(f"eBay відповів не XML (HTTP {r.status_code})")


def problems(root: ET.Element) -> tuple[list[str], list[str]]:
    """→ (помилки, попередження) з відповіді Trading API."""
    errs, warns = [], []
    for e in root.iter(NS + "Errors"):
        text = (e.findtext(NS + "LongMessage") or e.findtext(NS + "ShortMessage") or "").strip()
        code = e.findtext(NS + "ErrorCode") or ""
        (errs if e.findtext(NS + "SeverityCode") == "Error" else warns).append(f"{text} [{code}]")
    return errs, warns


def _token_problem(errs: list[str]) -> bool:   # 21916984 / 21917053 / 931 / 932 — недійсний або відкликаний ключ
    return any(re.search(r"\[(?:931|932|21916984|21917053|21916013)\]", e) for e in errs)


def trading(call: str, body: str, token: str, post) -> ET.Element:
    h = dict(_headers(call, token), **{"Content-Type": "text/xml; charset=utf-8"})
    root = _parse(post(TRADING_URL, headers=h, data=_request(call, body).encode("utf-8"), timeout=60))
    errs, _ = problems(root)
    if _token_problem(errs):
        raise AuthError("; ".join(errs))
    return root


def upload_picture(data: bytes, name: str, token: str, post) -> str:
    """Фото → сховище eBay, повертає посилання для PictureURL. 17.12: старий UploadSiteHostedPictures eBay вимкнув
    (оголошено на 30.09.2026, з 17.12 — 404 на кожне фото) → Media API createImageFromFile; дозвіл той самий (sell.inventory)."""
    png, webp = data[:4] == b"\x89PNG", data[8:12] == b"WEBP"
    ext, mime = ("png", "image/png") if png else ("webp", "image/webp") if webp else ("jpg", "image/jpeg")
    r = post(MEDIA_URL, headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
             files={"image": (f"{name}.{ext}", data, mime)}, timeout=60)
    try:
        js = r.json() or {}
    except ValueError:
        js = {}
    if r.status_code in (200, 201) and js.get("imageUrl"):
        return js["imageUrl"]
    e = (js.get("errors") or [{}])[0]
    msg = e.get("longMessage") or e.get("message") or f"HTTP {r.status_code}"
    if r.status_code == 401:
        raise AuthError(msg)
    raise EbayError("фото не прийнято: " + str(msg)[:200])


def is_image(data: bytes) -> bool:
    return data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n" or data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def _x(v) -> str:
    return html.escape(str(v), quote=False)


def description_html(desc: str) -> str:
    return ('<div style="font-family:Arial,sans-serif;font-size:14px;line-height:1.5">'
            + "<br>".join(_x(line) for line in desc.split("\n")) + "</div>")


def specifics(tx: dict) -> list[tuple[str, str]]:
    out = []
    for k, v in list(tx["required"]) + list(tx["more"]):
        if v and v != "—" and k not in dict(out):
            out.append((k, v))
    return out


def item_xml(kind: str, tx: dict, prices: dict, pics: list[str], sku: str, duration: str = "GTC", offers: bool = True) -> str:
    """prices: item (ціна товару без доставки), accept (автоприйняти від), decline (відхиляти нижче) — як у картці."""
    eur = lambda tag, v: f'<{tag} currencyID="EUR">{float(v):.2f}</{tag}>'   # noqa: E731
    spec = "".join(f"<NameValueList><Name>{_x(k)}</Name><Value>{_x(v)}</Value></NameValueList>" for k, v in specifics(tx))
    best = ""
    if offers and prices.get("accept") and prices.get("decline") and prices["decline"] < prices["accept"] < prices["item"]:
        best = ("<BestOfferDetails><BestOfferEnabled>true</BestOfferEnabled></BestOfferDetails>"
                f"<ListingDetails>{eur('BestOfferAutoAcceptPrice', prices['accept'])}{eur('MinimumBestOfferPrice', prices['decline'])}</ListingDetails>")
    return ("<Item>"
            f"<Title>{_x(tx['title'][:80])}</Title>"
            f"<Description>{_x(description_html(tx['desc']))}</Description>"
            f"<PrimaryCategory><CategoryID>{CATEGORY[kind]}</CategoryID></PrimaryCategory>"
            f"{eur('StartPrice', prices['item'])}"
            f"<ConditionID>{CONDITION_USED}</ConditionID><ConditionDescription>{_x(tx['cond'][:1000])}</ConditionDescription>"
            f"<Country>DE</Country><Currency>EUR</Currency><Location>{LOCATION}</Location><Site>Germany</Site>"
            f"<DispatchTimeMax>2</DispatchTimeMax><ListingDuration>{duration}</ListingDuration><ListingType>FixedPriceItem</ListingType>"
            f"<Quantity>1</Quantity><SKU>{_x(sku)}</SKU>"
            "<PictureDetails>" + "".join(f"<PictureURL>{_x(u)}</PictureURL>" for u in pics[:MAX_PHOTOS]) + "</PictureDetails>"
            f"<ItemSpecifics>{spec}</ItemSpecifics>{best}"
            "<ShippingDetails><ShippingType>Flat</ShippingType><ShippingServiceOptions><ShippingServicePriority>1</ShippingServicePriority>"
            f"<ShippingService>{_x(tx.get('ship_service') or SHIP_SERVICE)}</ShippingService>{eur('ShippingServiceCost', tx['ship'])}"
            + ("<FreeShipping>true</FreeShipping>" if tx.get("ship_free") else "") + "</ShippingServiceOptions></ShippingDetails>"
            "<ReturnPolicy><ReturnsAcceptedOption>ReturnsNotAccepted</ReturnsAcceptedOption></ReturnPolicy>"
            "</Item>")


def add_quantity(item_id: str, token: str, post, n: int = 1) -> dict:
    """18.10 (користувач: однакові товари — одним оголошенням з кількістю): +n шт до живого оголошення.
    GetItem → доступно = Quantity − QuantitySold → ReviseInventoryStatus. → {ok, qty (доступно після), errors}."""
    root = trading("GetItem", f"<ItemID>{_x(item_id)}</ItemID><DetailLevel>ReturnAll</DetailLevel>", token, post)
    errs, _ = problems(root)
    it = root.find(NS + "Item")
    if errs or it is None:
        return {"ok": False, "qty": 0, "errors": errs or ["оголошення не знайдено"]}
    total = int(it.findtext(NS + "Quantity") or 1)
    sold = int(it.findtext(f"{NS}SellingStatus/{NS}QuantitySold") or 0)
    qty = max(total - sold, 0) + n
    root = trading("ReviseInventoryStatus", f"<InventoryStatus><ItemID>{_x(item_id)}</ItemID><Quantity>{qty}</Quantity></InventoryStatus>",
                   token, post)
    errs, _ = problems(root)
    return {"ok": not errs, "qty": qty, "errors": errs}


def reduce_or_end(item_id: str, token: str, post) -> dict:
    """22.10 (продано на KA): кількість −1 на eBay; остання штука — завершити оголошення. → {ok, left, errors}."""
    root = trading("GetItem", f"<ItemID>{_x(item_id)}</ItemID><DetailLevel>ReturnAll</DetailLevel>", token, post)
    errs, _ = problems(root)
    it = root.find(NS + "Item")
    if errs or it is None:
        return {"ok": False, "left": 0, "errors": errs or ["оголошення не знайдено"]}
    avail = max(int(it.findtext(NS + "Quantity") or 1) - int(it.findtext(f"{NS}SellingStatus/{NS}QuantitySold") or 0), 0)
    if avail > 1:
        root = trading("ReviseInventoryStatus", f"<InventoryStatus><ItemID>{_x(item_id)}</ItemID><Quantity>{avail - 1}</Quantity>"
                       "</InventoryStatus>", token, post)
        errs, _ = problems(root)
        return {"ok": not errs, "left": avail - 1, "errors": errs}
    res = end_item(item_id, token, post)
    return {"ok": res["ok"], "left": 0, "errors": res["errors"]}


def shipping_of(item_id: str, token: str, post) -> dict | None:
    """20.10 (користувач увімкнув безкоштовну доставку на лотах): доставка живого оголошення — щоб «♻️ Перевиставити»
    її зберіг. → {service, cost, free} або None."""
    root = trading("GetItem", f"<ItemID>{_x(item_id)}</ItemID><DetailLevel>ReturnAll</DetailLevel>", token, post)
    opt = root.find(f"{NS}Item/{NS}ShippingDetails/{NS}ShippingServiceOptions")
    if opt is None or not opt.findtext(NS + "ShippingService"):
        return None
    free = (opt.findtext(NS + "FreeShipping") or "").lower() == "true"
    try:
        cost = 0.0 if free else float(opt.findtext(NS + "ShippingServiceCost") or 0)
    except ValueError:
        return None
    return {"service": opt.findtext(NS + "ShippingService"), "cost": cost, "free": free or cost == 0}


def end_item(item_id: str, token: str, post) -> dict:
    """18.10 (крок 6 плану): завершити оголошення (для «♻️ Перевиставити» — новий старт у пошуку). Уже завершене — теж ок."""
    root = trading("EndFixedPriceItem", f"<ItemID>{_x(item_id)}</ItemID><EndingReason>NotAvailable</EndingReason>", token, post)
    errs, warns = problems(root)
    already = [e for e in errs if re.search(r"bereits beendet|already (?:been )?(?:ended|closed)|\b1047\b", e, re.I)]
    return {"ok": not errs or len(already) == len(errs), "errors": [e for e in errs if e not in already], "warnings": warns}


def revise_listing(item_id: str, tx: dict, prices: dict, pics: list[str], token: str, post, parts=None) -> dict:
    """16.10 (користувач: «🔁 правки в живе оголошення замість перевиставлення»): назва, опис, ціна, пороги Preisvorschlag,
    стан, характеристики й фото (якщо є) — ReviseFixedPriceItem; оголошення лишається тим самим (перегляди, спостерігачі).
    17.10 (користувач: «змінити тільки фото, а не ціле оголошення»): parts — лише змінене ({"price", "title", "desc",
    "photos"}); решта на eBay лишається як є. None — усе.
    → {ok, errors, warnings}."""
    has = (lambda k: True) if parts is None else (lambda k: k in parts)   # noqa: E731
    eur = lambda tag, v: f'<{tag} currencyID="EUR">{float(v):.2f}</{tag}>'   # noqa: E731
    spec = "".join(f"<NameValueList><Name>{_x(k)}</Name><Value>{_x(v)}</Value></NameValueList>" for k, v in specifics(tx))
    best = ""
    if prices.get("accept") and prices.get("decline") and prices["decline"] < prices["accept"] < prices["item"]:
        best = ("<BestOfferDetails><BestOfferEnabled>true</BestOfferEnabled></BestOfferDetails>"
                f"<ListingDetails>{eur('BestOfferAutoAcceptPrice', prices['accept'])}{eur('MinimumBestOfferPrice', prices['decline'])}</ListingDetails>")
    body = (f"<Item><ItemID>{_x(item_id)}</ItemID>"
            + (f"<Title>{_x(tx['title'][:80])}</Title>" if has("title") else "")
            + (f"<Description>{_x(description_html(tx['desc']))}</Description>" if has("desc") else "")
            + (f"{eur('StartPrice', prices['item'])}{best}" if has("price") else "")
            + ("<ShippingDetails><ShippingType>Flat</ShippingType><ShippingServiceOptions><ShippingServicePriority>1"
               f"</ShippingServicePriority><ShippingService>{_x(tx.get('ship_service') or SHIP_SERVICE)}</ShippingService>"
               f"{eur('ShippingServiceCost', tx['ship'])}" + ("<FreeShipping>true</FreeShipping>" if tx.get("ship_free") else "")
               + "</ShippingServiceOptions></ShippingDetails>" if parts is not None and "ship" in parts else "")
            + (f"<ConditionDescription>{_x(tx['cond'][:1000])}</ConditionDescription><ItemSpecifics>{spec}</ItemSpecifics>"
               if parts is None else "")
            + ("<PictureDetails>" + "".join(f"<PictureURL>{_x(u)}</PictureURL>" for u in pics[:MAX_PHOTOS]) + "</PictureDetails>"
               if pics and has("photos") else "")
            + "</Item>")
    root = trading("ReviseFixedPriceItem", body, token, post)
    errs, warns = problems(root)
    return {"ok": not errs, "errors": errs, "warnings": warns}


def listing_fee(root: ET.Element) -> float:
    for f in root.iter(NS + "Fee"):
        if f.findtext(NS + "Name") == "ListingFee":
            try:
                return float(f.findtext(NS + "Fee") or 0)
            except ValueError:
                return 0.0
    return 0.0


def fee_parts(root: ET.Element) -> dict:
    """Ненульові складові комісій (ListingFee — їхня сума, тому без неї)."""
    out = {}
    for f in root.iter(NS + "Fee"):
        name = f.findtext(NS + "Name") or ""
        try:
            v = float(f.findtext(NS + "Fee") or 0)
        except ValueError:
            continue
        if v and name != "ListingFee":
            out[name] = v
    return out


# відомі попередження eBay → коротко українською (решта — як є)
KNOWN_WARN = [(r"\[21920376\]|Final Value Fee waived", "✅ комісія з продажу (Verkaufsprovision) — 0 €: eBay її знімає"),
              (r"einbehalten|pending", "ℹ️ гроші за перші продажі eBay може притримати, поки покупець не отримає товар "
                                         "(звично для нових продавців)")]


def explain(warns: list[str]) -> list[str]:
    out = []
    for w in warns:
        hit = next((ua for rx, ua in KNOWN_WARN if re.search(rx, w, re.I)), None)
        if (hit or w) not in out:
            out.append(hit or w)
    return out


VARIANTS = [("30 днів замість безстрокового", {"duration": "Days_30"}), ("без Preisvorschlag", {"offers": False}),
            ("30 днів і без Preisvorschlag", {"duration": "Days_30", "offers": False})]


def verify_and_add(kind: str, tx: dict, prices: dict, pics: list[str], sku: str, token: str, post, dry: bool) -> dict:
    """→ {ok, errors, warnings, fee, item_id}. Спершу Verify; Add — лише якщо Verify без помилок і не dry."""
    body = item_xml(kind, tx, prices, pics, sku)
    root = trading("VerifyAddFixedPriceItem", body, token, post)
    errs, warns = problems(root)
    res = {"ok": not errs, "errors": errs, "warnings": warns, "fee": listing_fee(root), "fees": fee_parts(root), "item_id": None}
    if errs:
        return res
    if dry:
        if res["fee"]:   # 09.10: InsertionFee 0,50 € — від чого залежить (Verify безкоштовний, нічого не публікує)
            res["variants"] = {}
            for label, kw in VARIANTS:
                try:
                    r2 = trading("VerifyAddFixedPriceItem", item_xml(kind, tx, prices, pics, sku, **kw), token, post)
                except EbayError:
                    continue
                e2, _ = problems(r2)
                res["variants"][label] = None if e2 else listing_fee(r2)
        return res
    try:
        root = trading("AddFixedPriceItem", body, token, post)
    except AuthError:
        raise
    except Exception as e:   # не XML / обрив зв'язку — невідомо, чи eBay встиг опублікувати
        raise MaybePublished(str(e) or e.__class__.__name__)
    errs, warns2 = problems(root)
    res.update(ok=not errs and bool(root.findtext(NS + "ItemID")), errors=errs, warnings=warns + warns2,
               item_id=root.findtext(NS + "ItemID"), fee=listing_fee(root) or res["fee"], fees=fee_parts(root) or res["fees"])
    return res
