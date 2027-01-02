// Листи eBay про продаж → бот (node tools/test_ebay_mail.js): питання, пропозиції, повернення, виплати
const fs = require('fs');
const vm = require('vm');
const store = { TELEGRAM_CHAT_ID: '7', LEDGER_ID: 'L', OFFICE_BOT_TOKEN: 'O', GEMINI_API_KEY: 'G' };
const sent = [];
let gemini = [], mails = [];
const pad = (x) => ('0' + x).slice(-2);
function sheet() {
  const cells = {};
  const s = { cells, last: 4, rows: [], getLastRow: () => s.last, appendRow: (r) => { s.rows.push(r); } };
  s.getRange = (r, c, n, w) => {
    n = n || 1; w = w || 1;
    const rng = new Proxy({}, { get: (_, k) => {
      if (k === 'setValue') return (v) => { cells[r + ':' + c] = v; s.last = Math.max(s.last, r); return rng; };
      if (k === 'getValue') return () => (cells[r + ':' + c] !== undefined ? cells[r + ':' + c] : '');
      if (k === 'getValues') return () => Array.from({ length: n }, (_, i) => Array.from({ length: w }, (_, j) => {
        const v = cells[(r + i) + ':' + (c + j)]; return v === undefined ? '' : v; }));
      return () => rng;
    } });
    return rng;
  };
  return s;
}
const deals = sheet(), log = sheet();
[['Corsair Vengeance LPX 32GB (2x16GB) DDR4-3200', 'Продано', 164.49, '2026-10-12'], ['OWC 32GB DDR4 SO-DIMM', 'Продано', 120, '2026-10-01'],
 ['SK Hynix 2x16GB ECC UDIMM', 'Перевірено', '', '']].forEach((v, i) => {
  const r = 5 + i;
  deals.cells[r + ':2'] = new Date('2026-09-28T10:00:00Z'); deals.cells[r + ':3'] = v[0]; deals.cells[r + ':11'] = v[1];
  deals.cells[r + ':14'] = v[2]; deals.cells[r + ':12'] = v[3] ? new Date(v[3] + 'T10:00:00Z') : ''; deals.last = r;
});
const msg = (id, subject, body, html) => ({ getId: () => id, getFrom: () => 'eBay <ebay@ebay.de>', getSubject: () => subject,
  getPlainBody: () => body, getBody: () => html || body, getDate: () => new Date('2026-10-13T10:00:00Z') });
const ctx = {
  console: { log: () => {} },
  Utilities: { formatDate: (d, tz, f) => ({ 'yyyy-MM-dd': d.getUTCFullYear() + '-' + pad(d.getUTCMonth() + 1) + '-' + pad(d.getUTCDate()) }[f]) },
  PropertiesService: { getScriptProperties: () => ({ getProperty: (k) => (k in store ? store[k] : null), setProperty: (k, v) => { store[k] = v; } }) },
  GmailApp: { search: () => mails.map((m) => ({ getMessages: () => [m] })) },
  UrlFetchApp: { fetch: (u) => {
    const g = gemini.shift();
    return { getResponseCode: () => (g ? 200 : 503), getContentText: () => JSON.stringify({ candidates: [{ content: { parts: [{ text: JSON.stringify(g) }] } }] }) };
  } },
};
vm.createContext(ctx);
vm.runInContext(['gmail_trigger.gs', 'ledger.gs', 'kafilter.gs'].map((f) => fs.readFileSync(__dirname + '/' + f, 'utf8')).join('\n'), ctx);
vm.runInContext(`ledger_ = function () { return { getSheetByName: () => __deals }; };
  notify_ = function (t, mk, mode) { __sent.push([t, mk, mode]); };`, Object.assign(ctx, { __deals: deals, __sent: sent }));
let bad = 0;
const check = (name, got, want) => { if (JSON.stringify(got) !== JSON.stringify(want)) { bad++; console.log('!!', name, JSON.stringify(got)); } };

// питання покупця → переклад + чернетка відповіді + кнопка в eBay
mails = [msg('q1', 'Frage zu Ihrem Artikel: Corsair Vengeance LPX 32GB', 'Hallo, laufen die Riegel mit XMP auf 3200? Gruß Tom',
  '<a href="https://www.ebay.de/mesg/ViewMessageDetail?id=1&amp;x=2">Antworten</a>')];
gemini = [{ kind: 'question', role: 'seller', item: 'Corsair Vengeance LPX 32GB', who: 'Tom', message: 'Laufen die Riegel mit XMP auf 3200?',
  uk: 'Питає, чи працює пам\'ять на 3200 з XMP.', reply_de: 'Hallo Tom, ja, die Module laufen mit XMP auf 3200 MHz. Viele Grüße' }];
const done = {};
check('one mail processed', ctx.processEbayMail_(log, done), 1);
let t = sent[sent.length - 1];
check('question card', [/❓ <b>Питання покупця<\/b>/.test(t[0]), /Tom: «Laufen/.test(t[0]), /🇺🇦 Питає/.test(t[0]), /<code>Hallo Tom, ja/.test(t[0]), t[2]],
      [true, true, true, true, 'HTML']);
check('button to eBay message (unescaped &)', t[1].inline_keyboard[0][0].url, 'https://www.ebay.de/mesg/ViewMessageDetail?id=1&x=2');
check('not twice', ctx.processEbayMail_(log, done), 0);

// пропозиція ціни (продавець)
mails = [msg('o1', 'Sie haben einen Preisvorschlag erhalten', 'Preisvorschlag: EUR 140,00 für Corsair ...')];
gemini = [{ kind: 'offer', role: 'seller', item: 'Corsair Vengeance LPX 32GB', amount: 140, uk: 'Покупець пропонує 140 €.' }];
ctx.processEbayMail_(log, done);
check('offer card', /🤝 <b>Пропозиція ціни<\/b>[\s\S]*Пропозиція покупця: <b>140 €<\/b>[\s\S]*eBay прийме \/ відхилить сам/.test(sent[sent.length - 1][0]), true);

// 10.10: користувач — покупець; продавець відповів зустрічною 110 на 90: обидві суми, без переказу свого листа
mails = [msg('o2', 'Der Verkäufer hat Ihnen ein Gegenangebot gemacht', 'Ihr Preisvorschlag: EUR 90,00. Gegenangebot: EUR 110,00')];
gemini = [{ kind: 'counter', role: 'buyer', item: 'Crucial 32GB Kit - 2 x 16GB DDR4', who: 'd-flipflop', message_from: 'me',
  message: 'Hallo! Ich nehme den RAM für 90 €', uk: 'Ви надіслали продавцю цінову пропозицію 90 €.', my_amount: 90, their_amount: 110,
  listing_price: 119, deadline: 'So, 11. Okt 13:45' }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('buyer counter: both amounts, listing price', [/Твоя пропозиція: <b>90 €<\/b>/.test(t), /Відповідь продавця: <b>110 €<\/b> \(\+20 € до твоєї\)/.test(t),
  /Ціна в оголошенні: 119 €/.test(t), /⏰ Строк: So, 11/.test(t)], [true, true, true, true]);
check('buyer counter: no own message, no recap', [/Ich nehme/.test(t), /🇺🇦/.test(t)], [false, false]);
// покупець, продавець ще не відповів
mails = [msg('o3', 'Ihr Preisvorschlag wurde gesendet', 'Preisvorschlag EUR 90,00')];
gemini = [{ kind: 'offer', role: 'buyer', item: 'Crucial 32GB', amount: 90, uk: 'Ви надіслали пропозицію 90 €.' }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('buyer offer pending', [/Твоя пропозиція: <b>90 €<\/b>/.test(t), /ще не відповів/.test(t), /🇺🇦/.test(t)], [true, true, false]);

// 10.10: пропозицію відхилено / прострочено / прийнято — одним рядком, без «відповідай» і ціни-старту аукціону
mails = [msg('o4', 'Ihr Preisvorschlag wurde abgelehnt', 'Anscheinend konnte der Verkäufer Ihnen nicht rechtzeitig antworten.')];
gemini = [{ kind: 'offer', role: 'buyer', item: '32GB DDR4 RAM (2x16GB) für Laptop', who: 'pulvertoast-man', message_from: 'them',
  message: 'Ihr Preisvorschlag wurde abgelehnt. Anscheinend konnte der Verkäufer Ihnen nicht rechtzeitig antworten.', my_amount: 65,
  listing_price: 1, offer_status: 'declined' }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('declined offer: one line', [/❌ Пропозицію 65 € відхилено\./.test(t), /ще не відповів|Відповідай|Ціна в оголошенні|Ihr Preisvorschlag/.test(t), t.split('\n').length], [true, false, 2]);
mails = [msg('o5', 'Ihr Preisvorschlag ist abgelaufen', 'Der Verkäufer hat nicht rechtzeitig geantwortet.')];
gemini = [{ kind: 'offer', role: 'buyer', item: 'RAM', my_amount: 70 }];   // без offer_status — за словами eBay
ctx.processEbayMail_(log, done);
check('expired offer from wording', /⌛ Пропозиція 70 € прострочена/.test(sent[sent.length - 1][0]), true);
mails = [msg('o6', 'Ihr Preisvorschlag wurde angenommen', 'Bitte bezahlen Sie jetzt.')];
gemini = [{ kind: 'offer', role: 'buyer', item: 'RAM', my_amount: 60, offer_status: 'accepted' }];
ctx.processEbayMail_(log, done);
check('accepted offer', /✅ Пропозицію 60 € прийнято — оплати в eBay/.test(sent[sent.length - 1][0]), true);

// 02.01: кнопка вела на головну eBay (логотип листа: «/?…&mesgId=…») — має відкривати саме оголошення, і на відхиленій теж
const logo = '<a href="https://www.ebay.de/?plmtId=1100001&amp;mesgId=5738668841163306011&amp;mkpid=0"><img alt="eBay"></a>';
const btnUrl = () => ((sent[sent.length - 1][1] || {}).inline_keyboard || [[{}]])[0][0].url;
const offer = (id, html, body, g) => { mails = [msg(id, 'Ihr Preisvorschlag', body || 'Preisvorschlag EUR 56,00', html)];
  gemini = [Object.assign({ kind: 'offer', role: 'buyer', item: 'RAM 2x 16GB DDR4-2400', my_amount: 56, offer_status: 'declined' }, g || {})];
  ctx.processEbayMail_(log, done); return btnUrl(); };
const main = '<a href="https://www.ebay.de/itm/147753884976?_trksid=p2380424&amp;mesgId=5">RAM 2x 16GB DDR4-2400</a>';
const other = '<a href="https://www.ebay.de/itm/287714173973?x=1">Samsung 16GB DDR4-3200 ECC</a>';
const deal = 'https://www.ebay.de/itm/147753884976';
check('declined offer → listing, not home page', offer('k1', logo + main + other), deal);
check('pending offer → listing', offer('k2', logo + main + other, '', { offer_status: 'pending' }), deal);
check('similar item first in mail → still ours (by title)', offer('k3', logo + other + main), deal);
check('article number in text wins', offer('k4', logo + other, 'Artikelnummer: 147753884976'), deal);
check('redirect link (encoded)', offer('k5', logo + '<a href="https://rover.ebay.com/rover/0/?mpre=https%3A%2F%2Fwww.ebay.de%2Fitm%2F147753884976%3Fa%3D1">Ansehen</a>'), deal);
check('no number → offers page, not home', offer('k6', logo), 'https://www.ebay.de/mye/myebay/bidsoffers');
check('seller offer without number → no button to home', offer('k7', logo, '', { role: 'seller', amount: 50 }), undefined);
mails = [msg('k8', 'Frage zu Ihrem Artikel', 'Hallo', logo + main)];
gemini = [{ kind: 'question', role: 'seller', item: 'RAM 2x 16GB DDR4-2400', who: 'Tom', message: 'Hallo' }];
ctx.processEbayMail_(log, done);
check('question without message link → listing', btnUrl(), deal);

// повернення → що робити й строк
mails = [msg('r1', 'Der Käufer möchte einen Artikel zurückgeben', 'Grund: Artikel defekt. Bitte innerhalb von 3 Werktagen antworten.')];
gemini = [{ kind: 'return', role: 'seller', item: 'OWC 32GB', uk: 'Покупець каже, що несправна.', deadline: '3 робочі дні' }];
ctx.processEbayMail_(log, done);
check('return card', /↩️ <b>Повернення<\/b>[\s\S]*⏰ Строк: 3 робочі дні[\s\S]*3 робочих днів/.test(sent[sent.length - 1][0]), true);
// 19.10: ми покупець (повертаємо DDR5 №7) — без поради продавцю; Gemini помилився з роллю → за товаром з обліку (не продаємо)
mails = [msg('r2', 'Ihre Rücksendung ist unterwegs', 'Der Verkäufer erhält den Artikel bald.')];
gemini = [{ kind: 'return', role: 'buyer', item: 'SK Hynix 32GB DDR5', who: 'ong-werner', uk: 'Повернення їде до продавця.' }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('buyer return card', [/Твоє повернення \(ти покупець\)/.test(t), /Продавець: ong-werner/.test(t), /Товар справний/.test(t), /eBay einschalten/.test(t)],
  [true, true, false, true]);
mails = [msg('r3', 'Rückgabe: Artikel unterwegs', 'Artikel unterwegs zum Verkäufer.')];
gemini = [{ kind: 'return', role: 'seller', item: 'SK Hynix 2x16GB ECC UDIMM', who: 'x' }];
ctx.processEbayMail_(log, done);
check('role fixed by ledger (our purchase, not for sale)', /Твоє повернення/.test(sent[sent.length - 1][0]), true);

// виплата → до останнього проданого без виплати; комісія ≈ 0% → підказка
mails = [msg('p1', 'Ihre Auszahlung wurde gesendet', 'Wir haben Ihre Auszahlung in Höhe von EUR 164,49 gesendet.')];
gemini = [{ kind: 'payout', role: 'seller', amount: 164.49, uk: 'Виплата 164,49 €.' }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('payout matched to latest sale', [/164\.49 € — за №1 «Corsair/.test(t), /Більше нічого не знято: ні комісії, ні реклами/.test(t)], [true, true]);
check('note written + event', [/виплата eBay 164\.49/.test(deals.cells['5:22']), JSON.parse(store.LEDGER_EVENTS)[1].payout], [true, 164.49]);
// друга виплата → наступний продаж (OWC), реальна комісія 6,5%
mails = [msg('p2', 'Auszahlung', 'Auszahlung EUR 112,20')];
gemini = [];   // Gemini недоступний — сума з тексту, тип з теми
ctx.processEbayMail_(log, done);
store.LISTINGS_WATCH_AT = '1';   // 31.12: різниця — «найімовірніше реклама», без «скажи Claude»; розбивку візьме найближча звірка
const ev0 = JSON.parse(store.LEDGER_EVENTS); delete ev0[2].payout; store.LEDGER_EVENTS = JSON.stringify(ev0);
mails = [msg('p2b', 'Auszahlung', 'Auszahlung EUR 112,20')];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('fallback payout w/o Gemini → next sale, held shown', [/112\.20 € — за №2 «OWC[\s\S]*<b>7\.80 €<\/b> \(6\.5%\) — найімовірніше реклама/.test(t),
  /Claude|Реальна комісія/.test(t), store.LISTINGS_WATCH_AT], [true, false, '0']);
// розбивка вже є у звіті eBay: реклама — просто реклама; комісія з продажу — попередження
[[7.8, 7.8, /Знято: реклама 7,80 €\./, false], [7.8, 3.8, /реклама 3,80 € · ⚠️ комісія з продажу 4,00 €/, true]].forEach((c, i) => {
  store.FEES_ORDER = JSON.stringify({ 'o-2': [2, 0, c[0], c[1]] });
  const e2 = JSON.parse(store.LEDGER_EVENTS); delete e2[2].payout; store.LEDGER_EVENTS = JSON.stringify(e2);
  mails = [msg('p2c' + i, 'Auszahlung', 'Auszahlung EUR 112,20')];
  ctx.processEbayMail_(log, done);
  t = sent[sent.length - 1][0];
  check('payout with known split ' + i, [c[2].test(t), /Claude/.test(t)], [true, c[3]]);
});
delete store.FEES_ORDER;

// не наше (реклама з «Anfrage» у темі, Gemini каже other) — без повідомлення, але в лог
const n0 = sent.length;
mails = [msg('x1', 'Ihre Anfrage zu eBay Plus', 'Werbung')];
gemini = [{ kind: 'other' }];
ctx.processEbayMail_(log, done);
check('other → silent, logged', [sent.length, log.rows.some((r) => r[0] === 'x1')], [n0, true]);
// етикетка доставки → «Моя пересилка покупцю» останнього проданого без неї
mails = [msg('l1', 'Ihr Versandetikett', 'DHL Paket. Betrag: EUR 5,49')];
gemini = [{ kind: 'label', role: 'seller', amount: 5.49 }];
ctx.processEbayMail_(log, done);
check('label → sship of latest sale', [deals.cells['5:15'], /5\.49 € — записав у №1/.test(sent[sent.length - 1][0])], [5.49, true]);
mails = [msg('l2', 'Versandetikett gekauft', 'Betrag: EUR 6,19')];
gemini = [];
ctx.processEbayMail_(log, done);
check('second label → next sale (fallback w/o Gemini)', deals.cells['6:15'], 6.19);
// 10.10: виплата за мінусом етикетки (eBay віднімає її з виплати) — це не комісія: 120 − 6,19 = 113,81 → 0%
const ev = JSON.parse(store.LEDGER_EVENTS); delete ev[2].payout; store.LEDGER_EVENTS = JSON.stringify(ev);
mails = [msg('p3', 'Ihre Auszahlung wurde gesendet', 'Auszahlung EUR 113,81')];
gemini = [{ kind: 'payout', role: 'seller', amount: 113.81 }];
ctx.processEbayMail_(log, done);
t = sent[sent.length - 1][0];
check('payout minus label → nothing held', [/мінус етикетка 6\.19 €/.test(t), /Більше нічого не знято/.test(t)], [true, true]);
console.log(bad ? 'FAILED ' + bad : 'OK');
process.exit(bad ? 1 : 0);
