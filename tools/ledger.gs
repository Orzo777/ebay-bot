/**
 * Облік перепродажу — сам заповнює Google-таблицю з листів eBay і Kleinanzeigen (Google Apps Script,
 * працює у ВАШОМУ Google-акаунті, у тому ж проєкті, що й gmail_trigger.gs).
 *
 * Що робить:
 *  • кожні 15 хв читає в Gmail листи eBay/KA про покупки, продажі, відправлення, доставку, скасування;
 *  • покупка → новий рядок у «Угоди»; «відправлено/доставлено» → статус; продаж → ціна й дата продажу
 *    в рядку того самого товару (шукає за словами з назви), прибуток рахує таблиця;
 *  • незрозумілі транзакційні листи → аркуш «Лог листів» (нічого не губиться, видно, що дописати вручну);
 *  • команди в Telegram-боті (лише з вашого чату): «купив 45 OWC 2x16 DDR4», «продав 110 OWC», «облік».
 *
 * Установка (один раз, ~5 хв):
 *   1. script.google.com → ваш проєкт → «+» → «Скрипт» → назва ledger → вставити цей файл → 💾.
 *   2. (Для відповідей у Telegram) ⚙ «Налаштування проєкту» → «Властивості скрипту» → додати
 *      TELEGRAM_BOT_TOKEN і TELEGRAM_CHAT_ID (ті самі, що в секретах GitHub). Без них облік працює, але бот мовчить
 *      і команди «купив/продав» вимкнені (захист: писати в таблицю може лише ваш чат).
 *   3. Угорі вибрати функцію setupLedger → «Виконати» → дозволити доступ (Gmail + Таблиці) → у журналі буде посилання.
 *   4. Щоб команди «купив/продав» працювали, оновіть і Code.gs (gmail_trigger.gs з репозиторію) та
 *      «Розгорнути» → «Керування розгортаннями» → ✏ → «Версія: нова» → «Розгорнути».
 *   5. (Окремий бот «Облік і продаж», щоб не змішувати з картками покупок) BotFather → /newbot → токен у властивість
 *      OFFICE_BOT_TOKEN → у новому боті натиснути «Start» → функція connectOfficeBot → «Виконати».
 */

const VER_LEDGER = '2027-01-02a';   // версія файлу: сторож порівнює з GitHub і нагадує оновити (при зміні файлу — підняти)
const LEDGER_TITLE = 'Облік перепродажу';
const LEDGER_FIRST = 5;          // перший рядок даних в «Угоди»
const EUR_FMT = '#,##0.00 "€";-#,##0.00 "€";"–"';
const PCT_FMT = '0.0%;-0.0%;"–"';
const HEADERS = ['№', 'Дата купівлі', 'Товар (що саме)', 'Категорія', 'Де купив', 'Посилання / продавець', 'Ціна купівлі, €',
  'Пересилка / дорога, €', 'Збір (Sicher bezahlen), €', 'Витрачено разом, €', 'Статус', 'Дата продажу', 'Де продав',
  'Ціна продажу (з пересилкою від покупця), €', 'Моя пересилка покупцю, €', 'Пакування, €', 'Комісія eBay, €',
  'Чистими з продажу, €', 'Прибуток, €', 'Маржа', 'Днів до продажу', 'Нотатки', 'ID (службове)'];
const COL = { n: 1, date: 2, title: 3, cat: 4, src: 5, link: 6, price: 7, ship: 8, fee: 9, spent: 10, status: 11,
  sdate: 12, sto: 13, sprice: 14, sship: 15, pack: 16, comm: 17, net: 18, profit: 19, margin: 20, days: 21, note: 22, id: 23 };

// ------------------------------------------------------------------ створення таблиці
// ------------------------------------------------------------------ перехід на окрему пошту (docs/plan-transition.md)
// Старий проєкт: transferExport — усі «Властивості скрипту» (ключі ботів, eBay, фото, стани) → тимчасовий аркуш
// «_перенесення» у таблиці обліку. Новий проєкт (LEDGER_ID вписано вручну): transferImport — назад у властивості,
// аркуш видаляється (у ньому ключі — довго не тримаємо). setupAll — усі тригери одним запуском.
const TRANSFER_SHEET = '_перенесення';

function transferExport() {
  const props = PropertiesService.getScriptProperties().getProperties();
  const ss = ledger_();
  const old = ss.getSheetByName(TRANSFER_SHEET);
  if (old) ss.deleteSheet(old);
  const sh = ss.insertSheet(TRANSFER_SHEET);
  const rows = Object.keys(props).sort().map(function (k) { return [k, props[k]]; });
  if (rows.length) sh.getRange(1, 1, rows.length, 2).setNumberFormat('@').setValues(rows);
  console.log('Записав ' + rows.length + ' властивостей в аркуш «' + TRANSFER_SHEET + '». Тепер — transferImport у НОВОМУ проєкті.');
  return rows.length;
}

function transferImport() {
  const p = PropertiesService.getScriptProperties();
  if (!p.getProperty('LEDGER_ID')) throw new Error('Спершу впиши LEDGER_ID (з адреси таблиці обліку) у «Властивості скрипту».');
  const ss = ledger_(), sh = ss.getSheetByName(TRANSFER_SHEET);
  if (!sh || sh.getLastRow() < 1) throw new Error('Немає аркуша «' + TRANSFER_SHEET + '» — спершу transferExport у СТАРОМУ проєкті.');
  const vals = {};
  sh.getRange(1, 1, sh.getLastRow(), 2).getValues().forEach(function (r) { if (r[0]) vals[String(r[0])] = String(r[1]); });
  delete vals.LEDGER_ID;   // той самий — вже вписаний
  ['TG_SEEN', 'TG_SEEN_OFFICE', 'TG_SEEN_ASSIST'].forEach(function (k) { delete vals[k]; });
  p.setProperties(vals, false);
  ss.deleteSheet(sh);
  console.log('Перенесено ' + Object.keys(vals).length + ' властивостей, аркуш «' + TRANSFER_SHEET + '» видалено. Тепер — setupAll.');
  return Object.keys(vals).length;
}

/** Старий проєкт у день переходу (одразу після transferExport): вимкнути всі тригери — два проєкти не працюють разом. */
function uninstallAll() {
  const t = ScriptApp.getProjectTriggers();
  t.forEach(function (x) { ScriptApp.deleteTrigger(x); });
  console.log('Вимкнено тригерів: ' + t.length + '. Старий проєкт більше нічого не робить сам.');
  return t.length;
}

/** Новий проєкт: усі тригери (пошта щохвилини, облік, фільтр KA, сторож, щоденний звіт) одним запуском. */
function setupAll() {
  install();
  installKaFilter();
  installWatchdog();
  setupLedger();
  console.log('Тригери встановлено: ' + ScriptApp.getProjectTriggers().map(function (t) { return t.getHandlerFunction(); }).join(', '));
}

function setupLedger() {
  const props = PropertiesService.getScriptProperties();
  let ss = null;
  if (props.getProperty('LEDGER_ID')) {
    try { ss = SpreadsheetApp.openById(props.getProperty('LEDGER_ID')); } catch (e) { ss = null; }
  }
  if (!ss) {
    ss = SpreadsheetApp.create(LEDGER_TITLE);
    props.setProperty('LEDGER_ID', ss.getId());
    buildLedger_(ss);
  }
  ScriptApp.getProjectTriggers().forEach(function (t) {
    if (t.getHandlerFunction() === 'processLedger') ScriptApp.deleteTrigger(t);
  });
  ScriptApp.newTrigger('processLedger').timeBased().everyMinutes(15).create();
  expensesSheet_(ss);
  processLedger();
  console.log('Облік готовий: ' + ss.getUrl());
}

// 13.10: перемикач «комерційний акаунт eBay» (Kleingewerbe) — ПОКИ ВИМКНЕНО; вмикати разом з BUSINESS_SELLER
// у research/ram_alert.py. Комісія (5% вживане ×1,19 + 0,95 €) пишеться лише в нові продажі — старі приватні не міняються;
// «облік» показує податок на прибуток (~30%).
const BUSINESS_SELLER = false, BIZ_FEE_PCT = 0.0595, BIZ_FEE_FIXED = 0.95, TAX_RATE = 0.30;
function business_() { return BUSINESS_SELLER; }

/** Продаж записано → з комерційним акаунтом комісія eBay саме цього рядка (без «Налаштування», щоб не чіпати старі). */
function saleFee_(sh, row, src) {
  if (!business_() || !/ebay/i.test(String(src || ''))) return;   // KA / самовивіз — без комісії eBay
  sh.getRange(row, COL.comm).setFormula('=IF(N' + row + '="","",ROUND(N' + row + '*' + BIZ_FEE_PCT + '+' + BIZ_FEE_FIXED + ',2))');
}

const FEE_NOTE = 'Приватний продавець на eBay.de: продаж у Німеччині без комісії (довідка eBay, 09.10.2026). ' +
  'Якщо виплата буде менша за ціну — впиши реальну комісію.';

const PACK_NOTE = 'Підставляється, коли «Пакування» в «Угоди» порожнє. 1 € — коробка з дому, пакет від планок, скотч (10.10).';

function buildLedger_(ss) {
  const deals = ss.getSheets()[0];
  deals.setName('Угоди');
  const sum = ss.insertSheet('Підсумок');
  const set = ss.insertSheet('Налаштування');
  const log = ss.insertSheet('Лог листів');

  // Налаштування
  set.getRange('A1').setValue('Налаштування розрахунку').setFontSize(14).setFontWeight('bold');
  set.getRange('A3:C5').setValues([
    ['Комісія eBay за продаж, % від суми', 0, FEE_NOTE],
    ['Фіксований збір eBay за замовлення, €', 0, FEE_NOTE],
    ['Пакування за замовчуванням, €', 1, PACK_NOTE]]);
  set.getRange('B3').setNumberFormat(PCT_FMT);
  set.getRange('B4:B5').setNumberFormat(EUR_FMT);
  set.getRange('B3:B5').setBackground('#FFF2CC').setFontColor('#0000FF');
  set.getRange('A8').setValue('Списки для меню (можна дописувати):').setFontWeight('bold');
  const lists = [['Категорія', 'Де купив / продав', 'Статус'], ['RAM', 'Kleinanzeigen', 'Оплачено'], ['Консоль', 'eBay', 'В дорозі'],
    ['ПК', 'Самовивіз Гамбург', 'Отримано'], ['Запчастини', 'Інше', 'Перевірено'], ['Інше', '', 'Виставлено'], ['', '', 'Продано'],
    ['', '', 'Повернено'], ['', '', 'Скасовано'], ['', '', 'Проблема']];
  set.getRange(9, 1, lists.length, 3).setValues(lists);
  set.getRange('A9:C9').setFontWeight('bold');
  set.setColumnWidth(1, 330); set.setColumnWidth(2, 140); set.setColumnWidth(3, 560);

  // Угоди
  deals.getRange('A1').setValue('Облік перепродажу — купівлі, продажі, прибуток').setFontSize(14).setFontWeight('bold');
  deals.getRange('A2').setValue('Заповнюється сам із листів eBay/KA (кожні 15 хв) і з команд боту «купив … / продав …». ' +
    'Жовті клітинки можна правити, сірі рахує таблиця.').setFontStyle('italic').setFontColor('#595959');
  deals.getRange(4, 1, 1, HEADERS.length).setValues([HEADERS]).setFontWeight('bold').setFontColor('#FFFFFF')
    .setBackground('#1F3864').setWrap(true).setVerticalAlignment('middle');
  deals.setRowHeight(4, 48);
  const widths = [40, 90, 300, 90, 110, 200, 90, 90, 90, 100, 95, 90, 100, 110, 90, 80, 90, 100, 90, 70, 70, 260, 110];
  widths.forEach(function (w, i) { deals.setColumnWidth(i + 1, w); });
  deals.hideColumns(COL.id);
  deals.setFrozenRows(4);
  deals.setFrozenColumns(3);
  const rule = function (col, from) {
    return SpreadsheetApp.newDataValidation().requireValueInRange(set.getRange(from + '10:' + from + '30'), true)
      .setAllowInvalid(true).build();
  };
  deals.getRange('D5:D1000').setDataValidation(rule(COL.cat, 'A'));
  deals.getRange('E5:E1000').setDataValidation(rule(COL.src, 'B'));
  deals.getRange('M5:M1000').setDataValidation(rule(COL.sto, 'B'));
  deals.getRange('K5:K1000').setDataValidation(rule(COL.status, 'C'));
  const cf = deals.getConditionalFormatRules();
  cf.push(SpreadsheetApp.newConditionalFormatRule().whenNumberGreaterThan(0).setFontColor('#006100')
    .setRanges([deals.getRange('S5:S1000')]).build());
  cf.push(SpreadsheetApp.newConditionalFormatRule().whenNumberLessThan(0).setFontColor('#9C0006')
    .setRanges([deals.getRange('S5:S1000')]).build());
  cf.push(SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo('Продано').setBackground('#C6EFCE')
    .setRanges([deals.getRange('K5:K1000')]).build());
  cf.push(SpreadsheetApp.newConditionalFormatRule().whenFormulaSatisfied('=OR($K5="Проблема",$K5="Повернено")')
    .setBackground('#FFC7CE').setRanges([deals.getRange('K5:K1000')]).build());
  deals.setConditionalFormatRules(cf);

  // Підсумок
  const R = function (c) { return "'Угоди'!" + c + '5:' + c; };
  sum.getRange('A1').setValue('Підсумок').setFontSize(14).setFontWeight('bold');
  const rows = [
    ['Угод усього', '=COUNTA(' + R('C') + ')', '0'],
    ['Продано', '=COUNTIF(' + R('K') + ',"Продано")', '0'],
    ['Ще не продано', '=B3-B4-COUNTIF(' + R('K') + ',"Повернено")-COUNTIF(' + R('K') + ',"Скасовано")', '0'],
    ['Витрачено на всі купівлі, €', '=SUM(' + R('J') + ')', EUR_FMT],
    ['Гроші в товарі зараз, €', '=SUMIFS(' + R('J') + ',' + R('C') + ',"<>",' + R('K') + ',"<>Продано",' + R('K') +
      ',"<>Повернено",' + R('K') + ',"<>Скасовано")', EUR_FMT],
    ['Виручка з продажів (чистими), €', '=SUM(' + R('R') + ')', EUR_FMT],
    ['Прибуток з проданого, €', '=SUM(' + R('S') + ')', EUR_FMT],
    ['Середня маржа проданого', '=IFERROR(B9/SUMIFS(' + R('J') + ',' + R('K') + ',"Продано"),0)', PCT_FMT],
    ['Середньо днів до продажу', '=IFERROR(AVERAGE(' + R('U') + '),0)', '0.0']];
  rows.forEach(function (r, i) {
    sum.getRange(3 + i, 1).setValue(r[0]);
    sum.getRange(3 + i, 2).setFormula(r[1]).setNumberFormat(r[2]).setFontWeight('bold').setBackground('#F2F2F2');
  });
  sum.getRange('A14:E14').setValues([['Категорія', 'Угод', 'Продано', 'Витрачено, €', 'Прибуток, €']])
    .setFontWeight('bold').setFontColor('#FFFFFF').setBackground('#1F3864');
  ['RAM', 'Консоль', 'ПК', 'Запчастини', 'Інше'].forEach(function (c, i) {
    const r = 15 + i;
    sum.getRange(r, 1).setValue(c);
    sum.getRange(r, 2).setFormula('=COUNTIF(' + R('D') + ',A' + r + ')');
    sum.getRange(r, 3).setFormula('=COUNTIFS(' + R('D') + ',A' + r + ',' + R('K') + ',"Продано")');
    sum.getRange(r, 4).setFormula('=SUMIFS(' + R('J') + ',' + R('D') + ',A' + r + ')').setNumberFormat(EUR_FMT);
    sum.getRange(r, 5).setFormula('=SUMIFS(' + R('S') + ',' + R('D') + ',A' + r + ')').setNumberFormat(EUR_FMT);
  });
  sum.getRange('A22:D22').setValues([['Де купив', 'Угод', 'Витрачено, €', 'Прибуток, €']])
    .setFontWeight('bold').setFontColor('#FFFFFF').setBackground('#1F3864');
  ['Kleinanzeigen', 'eBay', 'Самовивіз Гамбург', 'Інше'].forEach(function (c, i) {
    const r = 23 + i;
    sum.getRange(r, 1).setValue(c);
    sum.getRange(r, 2).setFormula('=COUNTIF(' + R('E') + ',A' + r + ')');
    sum.getRange(r, 3).setFormula('=SUMIFS(' + R('J') + ',' + R('E') + ',A' + r + ')').setNumberFormat(EUR_FMT);
    sum.getRange(r, 4).setFormula('=SUMIFS(' + R('S') + ',' + R('E') + ',A' + r + ')').setNumberFormat(EUR_FMT);
  });
  sum.setColumnWidth(1, 300);

  // Лог листів
  log.getRange('A1:G1').setValues([['ID листа', 'Дата', 'Від кого', 'Тема', 'Що зроблено', 'Рядок', 'Уривок']])
    .setFontWeight('bold');
  log.setFrozenRows(1);
  log.setColumnWidth(4, 360); log.setColumnWidth(7, 500);
}

function ledger_() {
  return SpreadsheetApp.openById(PropertiesService.getScriptProperties().getProperty('LEDGER_ID'));
}

// ------------------------------------------------------------------ рядки
function writeFormulas_(sh, r) {
  sh.getRange(r, COL.n).setFormula('=IF(C' + r + '="","",ROW()-4)');
  sh.getRange(r, COL.spent).setFormula('=IF(C' + r + '="","",N(G' + r + ')+N(H' + r + ')+N(I' + r + '))');
  const S = "'Налаштування'!";
  sh.getRange(r, COL.comm).setFormula('=IF(N' + r + '="","",ROUND(N' + r + '*' + S + '$B$3+' + S + '$B$4,2))');
  sh.getRange(r, COL.net).setFormula('=IF(N' + r + '="","",N' + r + '-Q' + r + '-N(O' + r + ')-IF(P' + r + '="",' + S + '$B$5,P' + r + '))');
  sh.getRange(r, COL.profit).setFormula('=IF(OR(N' + r + '="",C' + r + '=""),"",R' + r + '-J' + r + ')');
  sh.getRange(r, COL.margin).setFormula('=IF(S' + r + '="","",IF(J' + r + '=0,"",S' + r + '/J' + r + '))');
  sh.getRange(r, COL.days).setFormula('=IF(OR(B' + r + '="",L' + r + '=""),"",L' + r + '-B' + r + ')');
  sh.getRange(r, COL.date).setNumberFormat('dd.mm.yyyy');
  sh.getRange(r, COL.sdate).setNumberFormat('dd.mm.yyyy');
  [COL.price, COL.ship, COL.fee, COL.spent, COL.sprice, COL.sship, COL.pack, COL.comm, COL.net, COL.profit]
    .forEach(function (c) { sh.getRange(r, c).setNumberFormat(EUR_FMT); });
  sh.getRange(r, COL.margin).setNumberFormat(PCT_FMT);
  [COL.n, COL.spent, COL.comm, COL.net, COL.profit, COL.margin, COL.days]
    .forEach(function (c) { sh.getRange(r, c).setBackground('#F2F2F2'); });
}

function nextRow_(sh) {
  const vals = sh.getRange(LEDGER_FIRST, COL.title, Math.max(sh.getLastRow() - LEDGER_FIRST + 1, 1), 1).getValues();
  for (let i = vals.length - 1; i >= 0; i--) if (vals[i][0] !== '') return LEDGER_FIRST + i + 1;
  return LEDGER_FIRST;
}

function addPurchase_(d) {
  const sh = ledger_().getSheetByName('Угоди');
  const r = nextRow_(sh);
  sh.getRange(r, COL.date).setValue(d.date || new Date());
  sh.getRange(r, COL.title).setValue(d.title || '(без назви)');
  sh.getRange(r, COL.cat).setValue(category_(d.title));
  sh.getRange(r, COL.src).setValue(d.src || '');
  if (d.link) sh.getRange(r, COL.link).setValue(d.link);
  if (d.price != null) sh.getRange(r, COL.price).setValue(d.price);
  sh.getRange(r, COL.ship).setValue(d.ship != null ? d.ship : '');
  sh.getRange(r, COL.fee).setValue(d.fee != null ? d.fee : (d.src === 'eBay' ? 0 : ''));
  sh.getRange(r, COL.status).setValue(d.status || 'Оплачено');
  if (d.id) sh.getRange(r, COL.id).setValue(d.id);
  if (d.note) sh.getRange(r, COL.note).setValue(d.note);
  writeFormulas_(sh, r);
  return r;
}

function words_(s) {
  return (String(s || '').toLowerCase().match(/[a-zа-яіїєäöüß0-9]{3,}/g) || [])
    .filter(function (w) { return ['mit', 'und', 'für', 'neu', 'ram', 'the', 'купив', 'продав'].indexOf(w) < 0; });
}

// Рядок того самого товару: за ID (відправлення/доставка) або за спільними словами назви (продаж власного лота)
/** Рядок (номер у таблиці) непроданого товару з цим номером оголошення eBay у нотатках, або 0. */
function rowByListing_(itemId) {
  const r = openRowsNotes_().filter(function (x) { return listingId_(x.note) === String(itemId); })[0];
  return r ? r.n + LEDGER_FIRST - 1 : 0;
}

/** 17.10 (користувач: «щоб не відправити не ту пару»): після продажу — фото проданого (наклейка, якщо є), номер з наклейки
 *  і схожі товари на руках. */
function packCheck_(n) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID'), r = rowByN_(n);
  if (!r) return;
  const st = JSON.parse(props.getProperty('PHS_' + n) || '{}');
  const photos = cleanPhotos_(n).filter(function (x) { return x.t === 'photo'; });
  const pick = (st.lf && photos.filter(function (x) { return x.id === st.lf; })[0]) ||
    photos.filter(function (x) { return x.id !== st.mf; })[0] || null;
  const pn = st.pn || (titleSpec_(r.title).parts || [])[0] || '';
  const want = words_(r.title);
  const similar = openRows_().filter(function (o) {
    return o.n !== n && want.filter(function (w) { return words_(o.title).indexOf(w) >= 0; }).length >= 3;
  }).map(function (o) { return '№' + o.n; });
  const cap = '📦 <b>Запакуй ось цю: №' + n + '</b>\n«' + esc_(String(r.title).slice(0, 80)) + '»' +
    (pn ? '\n🏷 На наклейці має бути: <code>' + esc_(pn) + '</code> — звір, перш ніж заклеїти' : '') +
    (similar.length ? '\n⚠️ Схожі на руках: ' + similar.join(', ') + ' — не переплутай' : '');
  if (pick) tgOffice_('sendPhoto', { chat_id: chat, photo: pick.id, caption: cap, parse_mode: 'HTML' });
  else notify_(cap, null, 'HTML');
}

/** 31.10: продаж за назвою — лише якщо один відкритий рядок явно схожіший (≥ 2 слова відриву), інакше кандидати. */
// 03.11: продаж оголошення X не може бути рядком, прив'язаним до іншого оголошення Y (лист про продаж №6 за назвою влучив
// у №4: Corsair LPX 2400 і 2133, №4 щойно повернувся в продаж з власним лотом 336873413243)
function saleRowByTitle_(title, ids) {
  const want = words_(title);
  ids = (ids || []).filter(Boolean).map(String);
  const scored = openRowsNotes_().filter(function (r) { return ['Отримано', 'Перевірено', 'Виставлено'].indexOf(r.status) >= 0 &&
      !(ids.length && listingId_(r.note) && ids.indexOf(listingId_(r.note)) < 0); })
    .map(function (r) { const have = words_(r.title); return [want.filter(function (w) { return have.indexOf(w) >= 0; }).length, r.n]; })
    .filter(function (x) { return x[0] >= 2; }).sort(function (a, b) { return b[0] - a[0]; });
  if (!scored.length) return { row: 0, cands: [] };
  if (scored.length === 1 || scored[0][0] - scored[1][0] >= 2) return { row: scored[0][1] + LEDGER_FIRST - 1, cands: [] };
  return { row: 0, cands: scored.filter(function (x) { return x[0] >= scored[0][0] - 1; }).map(function (x) { return x[1]; }) };
}

function findRow_(id, title, openOnly) {
  const sh = ledger_().getSheetByName('Угоди');
  const n = Math.max(sh.getLastRow() - LEDGER_FIRST + 1, 0);
  if (!n) return 0;
  const data = sh.getRange(LEDGER_FIRST, 1, n, COL.id).getValues();
  if (id) for (let i = 0; i < n; i++) if (String(data[i][COL.id - 1]) === String(id)) return LEDGER_FIRST + i;
  const want = words_(title);
  let best = 0, bestScore = 0;
  for (let i = 0; i < n; i++) {
    const st = data[i][COL.status - 1];
    if (!data[i][COL.title - 1] || (openOnly && ['Продано', 'Повернено', 'Скасовано'].indexOf(st) >= 0)) continue;
    const have = words_(data[i][COL.title - 1]);
    const score = want.filter(function (w) { return have.indexOf(w) >= 0; }).length;
    if (score > bestScore) { best = LEDGER_FIRST + i; bestScore = score; }
  }
  return bestScore >= 2 || (bestScore === 1 && want.length === 1) ? best : 0;
}

function category_(t) {
  t = String(t || '');
  if (/ddr\s?[345]|\bram\b|so-?dimm|arbeitsspeicher|\bdimm\b/i.test(t)) return 'RAM';
  if (/ps\s?5|playstation|xbox|switch|konsole/i.test(t)) return 'Консоль';
  if (/\bpc\b|computer|rechner|optiplex|thinkcentre|prodesk/i.test(t)) return 'ПК';
  return 'Інше';
}

/** 17.12 (користувач: «нахера бот записав покупку шини, яку я собі замовив»): з листів eBay/KA в облік іде лише те, чим
 *  торгуємо — RAM, консолі, ПК і комплектуючі. Решта — особисте: мовчки пропускаємо. Виняток — командою «купив 45 назва». */
function isGoods_(t) {
  t = String(t || '');
  if (/ssd|nvme|festplatte|tastatur|keyboard|\bmaus\b|mouse|headset|kopfhörer|reifen|felge/i.test(t) && !/ddr\s?[345]/i.test(t)) return false;
  if (category_(t) !== 'Інше') return true;
  return /\b\d\s*[x×]\s*\d{1,2}\s*gb|\b\d{1,2}\s*gb\s*[x×]\s*\d\b|\bpc[345]l?-\d|\bl?[ur]?dimm/i.test(t) ||   // кіти без слова RAM
    /vengeance|dominator|ballistix|hyperx|\bfury\b|trident|ripjaws|\baegis\b|\bviper\b|t-force|\bcm[khtw]\d|\bM[34]\d\d[A-Z]\d|\bowc\b/i.test(t) ||
    /mainboard|motherboard|\bryzen\b|\bcore\s?i[3579]\b|\bi[3579]-\d{4,5}|grafikkarte|geforce|radeon|\b[rg]tx\s?\d|\brx\s?\d{3,4}|elitedesk|esprimo/i.test(t);
}

// ------------------------------------------------------------------ розбір листів
// Лише листи-угоди (у темі), а не сповіщення підписок KA — їх сотні на день
// 11.10: KA «Direkt kaufen» — лист KA «Dein Kauf wurde bestätigt!» без ціни; ціна, пересилка й Käuferschutz — лише в листі
// PayPal «You authorized a payment» (Payment to: kleinanzeigen.de GmbH). PayPal-листи про інші покупки пропускаємо.
const LEDGER_QUERY = '(from:ebay OR from:kleinanzeigen OR from:paypal) newer_than:45d subject:(bestellbestätigung ' +
  'OR bestellung OR gekauft OR verkauft OR versandt OR versendet OR verschickt OR unterwegs OR zugestellt OR geliefert OR storniert ' +
  'OR abgebrochen OR erstattet OR rückerstattung OR gewonnen OR bestätigt OR zahlung OR authorized OR autorisiert OR payment) ' +
  '-subject:"Suchauftrag" -subject:"neue Anzeigen"';
const KINDS = [   // порядок важливий: скасування раніше за «куплено»
  ['cancel', /storniert|abgebrochen|rückerstattung|erstattet|zurückerstattet|cancel+ed|refund/i],
  ['delivered', /zugestellt|geliefert|delivered/i],
  ['shipped', /versandt|verschickt|versendet|ist unterwegs|auf dem weg|shipped/i],
  ['sale', /(?:wurde|haben|hast|ist)\s+verkauft|artikel verkauft|wurde gekauft|hat .{0,60}gekauft|sold/i],
  ['purchase', /bestellbestätigung|bestellung .{0,20}bestätigt|(?:sie haben|du hast) .{0,80}(?:gekauft|gewonnen)|kauf (?:wurde )?bestätigt|zahlung (?:bestätigt|erfolgreich)|order confirmed|you (?:bought|won)|authori[sz]ed a payment|zahlung autorisiert/i]];

function money_(s) {
  const m = String(s).match(/([\d.]{1,7},\d{2})/);
  return m ? Number(m[1].replace(/\./g, '').replace(',', '.')) : null;
}

// Мітка — цілим словом («Summe» не в «Zwischensumme», «Versand» не в «Versandt»); сума — на тому ж або наступному рядку
// («Preis:\nEUR 64,44» у листі eBay 03.10), але не через іншу мітку («Gesamtbetrag:\nZwischensumme EUR 64,44» — це не разом).
// 03.10: «Summe» спіймало Zwischensumme 64,44 як «разом», ціна вийшла 64,44 − 6,19 = 58,25 замість 64,44.
function amountAfter_(body, labels) {
  const re = new RegExp('(?:^|[^a-zäöüß])(?:' + labels + ')(?![a-zäöüß])' +
                        '(?:(?!zwischensumme|versand|preis|summe|gebühr|gesamt)[^\\d]){0,40}?(?:EUR\\s*)?([\\d.]{1,7},\\d{2})', 'i');
  const m = body.match(re);
  return m ? money_(m[1]) : null;
}

function parseMail_(msg) {
  const subject = msg.getSubject() || '';
  const from = msg.getFrom() || '';
  const body = msg.getPlainBody() || '';
  const html = msg.getBody() || '';
  const pp = /paypal/i.test(from);
  if (pp && !/kleinanzeigen\.de\s*gmbh/i.test(body + ' ' + html)) return { skip: true };   // PayPal — лише оплати на KA
  const src = /ebay/i.test(from) ? 'eBay' : /kleinanzeigen/i.test(from) || pp ? 'Kleinanzeigen' : 'Інше';
  let kind = null;
  for (let i = 0; i < KINDS.length; i++) if (KINDS[i][1].test(subject)) { kind = KINDS[i][0]; break; }
  if (!kind) return { skip: true };   // реклама, повідомлення, «Preisvorschlag» тощо — не угода
  // назва товару в тексті: KA «Kauf des Artikels "…"», PayPal — рядок «назва   90,00 € EUR» над «Item no: 1»
  const kaItem = body.match(/Kauf des Artikels\s+["„“]([^"“”\n]{4,150})["“”]/i);
  const ppItem = pp ? body.match(/(?:^|\n)[ \t]*([^\n\t]{4,150}?)[ \t\n]+([\d.]{1,7},\d{2})\s*€?\s*EUR\s*\n\s*(?:Item no|Artikel)/i) : null;
  const idm = (html + ' ' + body).match(/\/itm\/(?:[^\/\s"'<>]*\/)?(\d{10,14})/) ||
              body.match(/(?:Artikelnummer|Artikel-?Nr\.?|Item number)[:\s#]*(\d{10,14})/i);
  const kam = (html + ' ' + body).match(/https?:\/\/(?:www\.)?kleinanzeigen\.de\/s-anzeige\/[^\s"'<>]+/);
  let title = (subject.match(/[„"«]([^“"»]{4,})[“"»]/) || [])[1] ||
              (subject.indexOf(':') >= 0 ? subject.slice(subject.indexOf(':') + 1)
               : subject.replace(/^.*?(?:bestätigung|bestätigt|verkauft|gekauft|versandt|versendet|zugestellt|storniert)\s+(?:für\s+)?/i, ''));
  if (kaItem || ppItem) title = (kaItem || ppItem)[1];
  title = title.replace(/\s+/g, ' ').trim().slice(0, 150);
  // eBay обрізає назву в темі («Corsair Vengeance LP...», 03.10 — без «DDR4» категорія вийшла «Інше», а «продати N» не
  // впізнав би товар): повна назва — рядок тексту листа, що починається так само
  const cut = title.match(/^(.{8,}?)\s*(?:\.\.\.|…)$/);
  if (cut) {
    const full = body.split('\n').map(function (s) { return s.replace(/\s+/g, ' ').trim(); })
      .filter(function (s) { return s.length > cut[1].length && s.indexOf(cut[1]) === 0; })[0];
    if (full) title = full.slice(0, 150);
  }
  const total = amountAfter_(body, 'Gesamtbetrag|Gesamtsumme|Bestellsumme|Gesamt|Summe|Total');
  const ship = amountAfter_(body, 'Verpackung und Versand|Versandkosten|Versand');
  // 11.10: лист eBay про продаж — «Verkauft:\nEUR 149,00» (мітки «Preis» там немає, ціна продажу лишалась порожня)
  let price = ppItem ? money_(ppItem[2]) : amountAfter_(body, 'Artikelpreis|Kaufpreis|Verkaufspreis|Sofort-Kaufen-Preis|Preis|Verkauft');
  const fee = amountAfter_(body, 'Käuferschutz|Servicegebühr|Gebühr');
  if (price == null && total != null) price = Math.round((total - (ship || 0) - (fee || 0)) * 100) / 100;
  const ids = ((html + ' ' + body).match(/\/itm\/(?:[^\/\s"'<>]*\/)?\d{10,14}/g) || [])   // 31.10: у листі буває кілька посилань
    .map(function (x) { return x.match(/(\d{10,14})$/)[1]; });
  return { kind: kind, src: src, title: title, id: idm ? idm[1] : '', ids: ids, link: idm ? 'https://www.ebay.de/itm/' + idm[1] : (kam ? kam[0] : ''),
           price: price, ship: ship, fee: fee, total: total, date: msg.getDate(), subject: subject, from: from,
           track: kind === 'shipped' || kind === 'delivered' ? trackFrom_(subject + '\n' + body) : null,
           order: ((subject + '\n' + body).match(/\b(\d{2}-\d{5}-\d{5})\b/) || [])[1] || '',   // 03.11: номер замовлення eBay
           snippet: body.replace(/\s+/g, ' ').slice(0, 300) };
}

function processLedger() {
  const ss = ledger_();
  const log = ss.getSheetByName('Лог листів');
  const deals = ss.getSheetByName('Угоди');
  const done = {};
  if (log.getLastRow() > 1) log.getRange(2, 1, log.getLastRow() - 1, 1).getValues().forEach(function (r) { done[r[0]] = 1; });
  const msgs = [];
  // Перший прохід — 45 днів; далі лише розмови з листами за останні 2 доби (Gmail-ліміт Google, 01.10)
  const props = PropertiesService.getScriptProperties();
  const full = !props.getProperty('LEDGER_SCANNED');
  mailSearch_(LEDGER_QUERY + (full ? '' : ' newer_than:2d'), 0, full ? 100 : 30, 'ledger', Date.now() - (full ? 45 : 2) * 86400e3).forEach(function (th) {
    th.getMessages().forEach(function (m) { if (!done[m.getId()]) msgs.push(m); });
  });
  msgs.sort(function (a, b) { return a.getDate() - b.getDate(); });   // спершу давніші: купівля раніше за доставку
  msgs.forEach(function (m) {
    const p = parseMail_(m);
    let what = 'пропущено (не угода)', row = '';
    if (!p.skip) {
      if (p.kind === 'purchase') {
        row = findRow_(p.id, null, false);
        if (!row && !p.id) {   // без номера — той самий товар за назвою, куплений протягом 3 днів (другий лист про те саме замовлення)
          const r2 = findRow_(null, p.title, true);
          const d2 = r2 ? deals.getRange(r2, COL.date).getValue() : null;
          if (d2 && Math.abs(p.date - new Date(d2)) < 3 * 86400000) row = r2;
        }
        if (row) { what = 'купівля вже є'; }
        else if (!isGoods_(p.title)) { what = 'пропущено (особиста покупка)'; row = ''; }
        else {
          row = addPurchase_({ date: p.date, title: p.title, src: p.src, link: p.link, price: p.price, ship: p.ship,
                               fee: p.fee, id: p.id, status: 'Оплачено' });
          what = 'купівля записана';
          const adId = kaAdId_(p.link);
          if (p.src === 'Kleinanzeigen' && adId) kaCloseDispatch_([adId], 'куплено');   // переписку з продавцем — з чату (06.10)
          const pn = row - LEDGER_FIRST + 1;
          const ptext = '📒 Записав покупку №' + pn + ': ' + p.title + (p.price != null ? ' — ' + p.price + ' €' : '') +
                  (p.price == null ? '\n⚠️ Суму не знайшов у листі — впиши в таблиці.' : '');
          const pkb = btns_([['отримав', pn]]);
          planAfter_(notify_(ptext, pkb), pn, p.title, p.price, ptext, pkb);
        }
      } else if ((p.kind === 'shipped' || p.kind === 'delivered') && p.track && rowByTrack_(p.track.num, 'outTrack')) {
        const on = rowByTrack_(p.track.num, 'outTrack');   // наша посилка покупцю, а не купівля (06.10)
        row = on + LEDGER_FIRST - 1;
        what = outParcel_(on, p.kind === 'delivered' ? 'delivered' : 'transit', p.date);
      } else if (p.kind === 'shipped' || p.kind === 'delivered' || p.kind === 'cancel') {
        row = findRow_(p.id, null, false);
        if (!row) {   // за назвою; 17.12: посилка з особистою покупкою не може бути нашим товаром
          row = findRow_(null, p.title, true);
          if (row && !isGoods_(p.title) && isGoods_(deals.getRange(row, COL.title).getValue())) row = 0;
        }
        const st = p.kind === 'shipped' ? 'В дорозі' : p.kind === 'delivered' ? 'Отримано' : 'Скасовано';
        if (row) {
          const cur = deals.getRange(row, COL.status).getValue();
          if (cur !== 'Продано' && !(p.kind === 'shipped' && cur === 'Отримано')) {
            deals.getRange(row, COL.status).setValue(st);
            if (p.kind !== 'cancel') markEvent_(row - LEDGER_FIRST + 1, p.kind === 'shipped' ? 'shipped' : 'got', iso_(p.date));
            if (p.track) setEvents_(row - LEDGER_FIRST + 1, { track: p.track.num, carrier: p.track.carrier });
            if (p.kind === 'shipped' && cur !== 'В дорозі') shippedNotice_(row, p.track);
            if (p.kind === 'delivered' && cur !== 'Отримано') gotNotice_(row);
          }
          what = 'статус → ' + st;
        } else { what = 'не знайшов рядок для «' + st + '»'; }
      } else if (p.kind === 'sale') {
        // 17.10: спершу номер оголошення eBay. 31.10: продаж №5 (Corsair 2400) записався на №4 (Corsair 2133) — за словами назви;
        // тепер — усі номери з листа, а за назвою лише однозначно, інакше питаємо кнопками
        // 03.11: звірка з eBay уже записала цей продаж (лист прийшов пізніше) — вдруге не записуємо (лот на 2 штуки: інакше
        // лист узяв би другу, ще не продану штуку)
        const dupN = syncedSale_([p.id].concat(p.ids || []), p.date) || knownSale_(p);
        row = dupN ? 0 : ([p.id].concat(p.ids || []).filter(Boolean).map(rowByListing_).filter(Boolean)[0] || 0);
        let cands = [];
        if (!row && !dupN) { const f = saleRowByTitle_(p.title, [p.id].concat(p.ids || [])); row = f.row; cands = f.cands; }
        if (!row && cands.length) {
          const pend = JSON.parse(props.getProperty('SALE_PENDING') || '{}');
          pend.last = { date: iso_(p.date), src: p.src, price: p.total != null ? p.total : p.price, title: p.title };
          props.setProperty('SALE_PENDING', JSON.stringify(pend));
          notify_('💰 Продано на ' + p.src + ': «' + h_(p.title) + '»' + (pend.last.price ? ' — ' + pend.last.price + ' €' : '') +
                  '\n🤔 Не впевнений, який це номер у таблиці — натисни потрібний:', btns_(cands.slice(0, 4).map(function (n) { return ['продано', n]; })), 'HTML');
          what = 'продаж: питаю, який номер (' + cands.join(', ') + ')';
        }
        if (row) {
          const was = deals.getRange(row, COL.status).getValue();
          deals.getRange(row, COL.sdate).setValue(p.date);
          deals.getRange(row, COL.sto).setValue(p.src);
          if (p.total != null || p.price != null) deals.getRange(row, COL.sprice).setValue(p.total != null ? p.total : p.price);
          saleFee_(deals, row, p.src || 'eBay');
          deals.getRange(row, COL.status).setValue('Продано');
          if (/ebay/i.test(String(p.src || ''))) rememberListTitle_(row - LEDGER_FIRST + 1, p.title);
          what = 'продаж записано';
          notify_('💰 Продано №' + (row - LEDGER_FIRST + 1) + ': ' + p.title + (p.total || p.price ? ' — ' + (p.total || p.price) + ' €' : '') +
                  '\n📮 Відправ за 1–3 робочі дні, потім «відправив ' + (row - LEDGER_FIRST + 1) + ' трек» або фото квитанції з підписом «' +
                  (row - LEDGER_FIRST + 1) + '»' + (/ebay/i.test(String(p.src || '')) ? ' — трек піде в eBay, покупцю — подяка.' : '.'),
                  btns_([['відправив', row - LEDGER_FIRST + 1]].concat(/ebay/i.test(String(p.src || '')) ? [['відгук', row - LEDGER_FIRST + 1]] : [])));
          try { packCheck_(row - LEDGER_FIRST + 1); } catch (e) { console.log('запакуй: ' + e); }
          try { soldElsewhere_(row - LEDGER_FIRST + 1, p.src, true, was === 'Виставлено'); } catch (e) { console.log('зняти: ' + e); }
          // 31.10: відгук покупцю — не сам, а кнопкою «⭐ Відгук покупцю» (у повідомленні про продаж)
        } else if (dupN) { what = 'продаж уже записано зі звірки eBay (№' + dupN + ')'; }
        else { what = 'продаж: не знайшов, що це за товар — впиши вручну'; }
      }
    }
    log.appendRow([m.getId(), m.getDate(), p.from || m.getFrom(), m.getSubject(), what, row || '', p.snippet || '']);
  });
  try { processCarriers_(log, done); } catch (e) { console.log('перевізники: ' + e); }
  try { parcelsWatch_(); } catch (e) { console.log('посилки: ' + e); }
  try { listingsWatch_(); } catch (e) { console.log('лоти: ' + e); }
  try { processEbayMail_(log, done); } catch (e) { console.log('листи eBay: ' + e); }
  try { photoPendingCheck_(); } catch (e) { console.log('фото: ' + e); }
  try { pruneProps_(); } catch (e) { console.log('прибирання: ' + e); }
  try { photoRetry_(); } catch (e) { console.log('фото ще раз: ' + e); }
  try { summaryNoCancelled1011_(); } catch (e) { console.log('summaryNoCancelled1011_: ' + e); }
  try { moneyBlock1011_(); } catch (e) { console.log('moneyBlock1011_: ' + e); }
  try { summaryNoReturned2111_(); } catch (e) { console.log('summaryNoReturned2111_: ' + e); }
  try { tidySheet1013_(); } catch (e) { console.log('tidySheet1013_: ' + e); }
  try { fix1103_(); fix1103b_(); fix1106_(); fix1217_(); } catch (e) { console.log('fix1103_: ' + e); }
  try { assistConnect_(); } catch (e) { console.log('assistConnect_: ' + e); }
  try { enableButtons_(); } catch (e) { console.log('кнопки: ' + e); }
  if (full) props.setProperty('LEDGER_SCANNED', '1');
  if (!props.getProperty('EXPENSES_V1')) { expensesSheet_(ss); props.setProperty('EXPENSES_V1', '1'); }   // аркуш одразу видно
  props.setProperty('LEDGER_OK', String(Date.now()));   // 09.10: сторож бачить, що облік живий (раніше падав би мовчки)
  weeklyIfDue_(props, new Date());
  remindersIfDue_(props, new Date());
}

// Щопонеділка з 9:00 за Берліном — один раз на тиждень (ключ — дата понеділка)
function weeklyIfDue_(props, now) {
  const day = Utilities.formatDate(now, 'Europe/Berlin', 'u'), hour = Number(Utilities.formatDate(now, 'Europe/Berlin', 'H'));
  const key = Utilities.formatDate(now, 'Europe/Berlin', 'yyyy-MM-dd');
  if (day !== '1' || hour < 9 || props.getProperty('WEEKLY_SENT') === key) return false;
  if (weeklyReport()) props.setProperty('WEEKLY_SENT', key);
  return true;
}

// ------------------------------------------------------------------ Telegram
// Облік і продаж — в окремому боті «Облік і продаж» (OFFICE_BOT_TOKEN), щоб не змішувати з картками покупок.
// Поки другого бота немає — пише в основний, як раніше.
// 13.10 (крок 8 — простіше): головний екран — те, чим користувач користується найчастіше (посилки, облік, продати, звіт);
// замість довідки на 20 рядків — «☰ Меню» з розділами кнопками, у кожному 3–5 рядків і кнопки дій. Текстові команди — ті самі.
// 16.10: + «🏷 Виставлено» — що зараз на продажу, з посиланнями
const OFFICE_KEYBOARD = { keyboard: [[{ text: '📦 Посилки' }, { text: '🏷 Виставлено' }, { text: '📒 Облік' }],
  [{ text: '💶 Продати' }, { text: '🗂 На руках' }, { text: '📊 Звіт' }, { text: '☰ Меню' }]],
  resize_keyboard: true,
  is_persistent: true };
const KEY_ALIAS = { '📦 посилки': 'посилки', '🏷 виставлено': 'виставлено', '📒 облік': 'облік', '💶 продати': 'продати', '📊 звіт': 'звіт',
  '🗂 на руках': 'на руках', '☰ меню': 'меню' };
// кнопки дій у меню: k|<команда> (лише ці)
const MENU_ACTIONS = { 'посилки': '📦 Посилки', 'виставлено': '🏷 Виставлено', 'облік': '📒 Облік', 'продати': '💶 Продати', 'звіт': '📊 Звіт', 'на руках': '🗂 На руках',
  'нагадування': '⏰ Нагадування', 'звірити': '🔄 Звірити з eBay' };
const MENU = {
  buy: ['🛒 Купівля', 'Картки угод — в ebay_bot (ПК — у pc_bot); покупки з листів eBay / KA записуються самі.\n' +
    '• купив 45 OWC 2x16 DDR4 — записати вручну (додай «ebay» або «самовивіз», якщо не KA)\n' +
    '• отримав 3 — посилка №3 прийшла\n' +
    '• фото з підписом 3 (або «фото 3») — наклейки й екран MemTest86; без помилок і наклейка збігається → «Перевірено» сам\n' +
    '• фото чи PDF чека з підписом «чек 3» — документ покупки для податкової (аркуш «Документи»), показати — «документи 3»\n' +
    '• перевірив 3 / проблема 3 — протестовано / щось не так (підкажу, як заявити)\n' +
    '• назад 3 — скасувати останню зміну статусу (натиснув не те); статус 3 Оплачено — поставити будь-який статус\n' +
    '• межі — межі цін у підписках KA', ['на руках']],
  sell: ['💶 Продаж', '• продати — що вже можна продавати; продати 3 — готове оголошення (ціна, назва, опис німецькою) ' +
    'і кнопка «🚀 Виставити на eBay»; ✏️ — змінити ціну, назву, опис чи фото («ціна 3 145»); уже виставлене — 🔁 Оновити на eBay\n' +
    '• відправив 3 трек — трек піде в eBay сам, покупцю — подяка\n' +
    '• виставив 3 124 — якщо виставив сам; виставив 3 ka 129 — лот ще й на Kleinanzeigen (продасться там — з eBay зніму сам)\n' +
    '• зняти 3 — зняти лот з eBay (кількість −1 або завершити)\n' +
    '• продати 3 ka — готове оголошення для Kleinanzeigen: назва, опис, ціна, пороги пропозицій, фото; своя ціна — продати 3 ka 159\n' +
    '• виставлено — що зараз на продажу: eBay (ціна, дні, перегляди, спостерігачі) і KA (ціна з оголошення, зняте), посилання\n' +
    '• звірити — звірити eBay з таблицею зараз (саме — раз на 3 години): нові оголошення, ціни, завершені\n' +
    '• спостерігачам 3 155 — пропозиція ціни всім, хто спостерігає лот №3; безкоштовна 3 / платна 3 — доставка\n' +
    '• питання й пропозиції ціни від покупців приходять сюди з кнопками відповіді', ['продати', 'виставлено', 'звірити']],
  parcels: ['📦 Посилки', '• посилки — де кожна посилка до тебе й від тебе, коли очікується, чи дійшла\n' +
    '• сам напишу, коли посилка чекає у відділенні або доставлена (перевіряю раз на 3 години, 8–21)\n' +
    '• трек 3 номер — додати трек (KA шле трек лише в чат)', ['посилки']],
  money: ['📒 Гроші', '• облік — прибуток, гроші зараз, товар на руках і посилання на таблицю\n' +
    '• продав 9 — №9 продано з рук за ціною з оголошення (продав 9 20 — за 20 €); продав 110 OWC — за назвою; продажі eBay записуються самі\n' +
    '• витрата 14 перехідник DDR4 — витрата не на товар\n' +
    '• звіт — тижневий звіт (сам приходить щопонеділка)', ['облік', 'звіт']],
  other: ['⚙️ Інше', '• нагадай 20.10 текст — нагадаю того дня; нагадування — список\n' +
    '• фото 3 — показати фото №3; перенеси фото 1 2 — якщо потрапили не туди\n' +
    '• ebay вхід — підключити eBay (ключ діє ~18 місяців)\n' +
    '• щодня о 10:00 — «☀️ Ранковий огляд»: гроші, посилки й що зробити сьогодні\n' +
    'Боти: ebay_bot — угоди RAM · pc_bot — ПК на розбір · retail_helper — питання й поради · цей — облік і продаж.',
    ['нагадування']] };
const MENU_ORDER = ['buy', 'sell', 'parcels', 'money', 'other'];
const OFFICE_HELP = '☰ Меню — обери розділ. Найчастіше потрібне — на кнопках унизу.';

function menuMarkup_() {
  const b = MENU_ORDER.map(function (k) { return { text: MENU[k][0], callback_data: 'm|' + k }; });
  return { inline_keyboard: [[b[0], b[1]], [b[2], b[3]], [b[4]]] };
}

function sectionMarkup_(key) {
  const acts = MENU[key][2].map(function (c) { return { text: MENU_ACTIONS[c], callback_data: 'k|' + c }; });
  return { inline_keyboard: [acts, [{ text: '← Меню', callback_data: 'm|menu' }]] };
}

/** m|розділ — показати розділ меню в тому ж повідомленні; k|команда — виконати дію з меню. */
function menuCallback_(cq, chat) {
  const m = String(cq.data || '').match(/^([mk])\|(.+)$/);
  if (!m) return false;
  const from = cq.message && cq.message.chat ? cq.message.chat.id : '';
  tgOffice_('answerCallbackQuery', { callback_query_id: cq.id });
  if (!chat || String(from) !== String(chat)) return true;
  if (m[1] === 'k') {
    if (MENU_ACTIONS[m[2]]) officeMessage({ text: m[2], chat: { id: from }, message_id: 0 });
    return true;
  }
  const key = MENU[m[2]] ? m[2] : 'menu';
  tgOffice_('editMessageText', { chat_id: chat, message_id: cq.message.message_id,
    text: key === 'menu' ? OFFICE_HELP : MENU[key][0] + '\n\n' + MENU[key][1],
    reply_markup: JSON.stringify(key === 'menu' ? menuMarkup_() : sectionMarkup_(key)) });
  return true;
}

function officeToken_(props) {
  return props.getProperty('OFFICE_BOT_TOKEN') || props.getProperty('TELEGRAM_BOT_TOKEN');
}

function notify_(text, markup, mode) {
  const props = PropertiesService.getScriptProperties();
  const tok = officeToken_(props), chat = props.getProperty('TELEGRAM_CHAT_ID');
  if (!tok || !chat) return null;
  text = String(text);
  if (text.length > 3900) {   // 18.10 (аудит): Telegram — до 4096; довше відхиляє цілком. Ріжемо між абзацами, кнопки — під останнім
    const parts = [];
    let cur = '';
    text.split('\n\n').forEach(function (b) {
      if (cur && cur.length + b.length + 2 > 3900) { parts.push(cur); cur = ''; }
      cur = cur ? cur + '\n\n' + b : b;
    });
    if (cur) parts.push(cur);
    let last = null;
    parts.forEach(function (x, i) { last = notify_(x.slice(0, 3900), i === parts.length - 1 ? markup : null, mode); });   // ≤3900 — без рекурсії
    return last;
  }
  const payload = { chat_id: chat, text: text, disable_web_page_preview: 'true' };
  if (mode) payload.parse_mode = mode;
  if (markup) payload.reply_markup = JSON.stringify(markup);
  return UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/sendMessage', {
    method: 'post', payload: payload, muteHttpExceptions: true });
}

// 14.10: «Забрав 2» не спрацювало — синоніми першого слова → команда (у всіх ботах, де приймаємо команди обліку)
const CMD_SYNONYMS = { 'забрав': 'отримав', 'забрала': 'отримав', 'забрали': 'отримав', 'прийшло': 'отримав', 'прийшла': 'отримав',
  'прийшов': 'отримав', 'дійшло': 'отримав', 'дійшла': 'отримав', 'отримала': 'отримав', 'отримали': 'отримав',
  'протестував': 'перевірив', 'протестувала': 'перевірив', 'перевірила': 'перевірив', 'тест': 'перевірив',
  'надіслав': 'відправив', 'надіслала': 'відправив', 'відіслав': 'відправив', 'відправила': 'відправив',
  // 01.11 (користувач: «продано 9 Patriot…» → «не впевнений: продати чи продав?»): «продано» з назвою / ціною — це «продав»
  'продано': 'продав', 'продали': 'продав' };

// 16.10 (користувач: «міні-хелпер — розумів, що я мав на увазі, і мовчки виконував»): без ШІ й без запитів — описки
// (відстань Левенштейна 1–2 до слова команди) і звичайні фрази → команда. Лише коли інакше було б «Не зрозумів»;
// дві можливі команди («продат 3»: продати / продав) — не вгадуємо, перепитуємо.
const CMD_WORDS = ['посилки', 'виставлено', 'облік', 'продати', 'звіт', 'меню', 'нагадування', 'межі', 'отримав', 'перевірив',
  'проблема', 'відправив', 'трек', 'виставив', 'ціна', 'назва', 'опис', 'скинути', 'змінити', 'фото', 'купив', 'продав',
  'витрата', 'нагадай', 'кроки', 'допомога'];
const CMD_PHRASES = [[/^(?:що|які|покажи)?\s*(?:на\s+продаж[^\s?]*|виставлен[^\s?]*|мої\s+лоти|лоти|мої\s+оголошення)\??$/i, 'виставлено'],
  [/^(?:де|що\s+з)\s+(?:мої\s+)?(?:посилк[^\s?]*|пакунк[^\s?]*|парсел[^\s?]*)\??$|^трекінг$/i, 'посилки'],
  [/^(?:скільки\s+(?:я\s+)?(?:заробив|заробила|грошей)|гроші|баланс|прибуток|фінанси)\??$/i, 'облік'],
  [/^(?:що\s+(?:в\s+мене|є|на\s+руках)|склад|залишки)\??$/i, 'на руках'],
  [/^(?:статистика|тижневий\s+звіт)\??$/i, 'звіт'],
  [/^(?:що\s+ти\s+вмієш|команди|що\s+вмієш|help me)\??$/i, 'меню']];

function lev_(a, b) {
  const m = a.length, n = b.length;
  if (Math.abs(m - n) > 2) return 9;
  // відстань з переставленими сусідніми літерами як однією помилкою («назав» → «назва»)
  const d = [];
  for (let i = 0; i <= m; i++) { d[i] = [i]; for (let j = 1; j <= n; j++) d[i][j] = i ? 0 : j; }
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
      if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
    }
  }
  return d[m][n];
}

/** Описка / фраза → {text: виправлена команда} або {ambiguous: [команди]}; null — не схоже на команду. */
function fuzzyCmd_(text) {
  const o = String(text || '').trim().replace(/\s+/g, ' '), t = o.toLowerCase();   // регістр решти тексту (назва, опис) — як написав
  if (!t || t.length > 120) return null;
  for (let i = 0; i < CMD_PHRASES.length; i++) if (CMD_PHRASES[i][0].test(t)) return { text: CMD_PHRASES[i][1] };
  const parts = t.match(/^\/?(\S+)(?:\s+(\S+))?([\s\S]*)$/);
  if (!parts) return null;
  const two = parts[2] ? parts[1] + ' ' + parts[2] : '';
  if (two && !/\d/.test(two) && lev_(two, 'на руках') <= 2) return { text: 'на руках' + parts[3] };
  const w = parts[1], rest = o.slice(t.indexOf(w) + w.length);
  if (w.length < 4 || CMD_WORDS.indexOf(w) >= 0) return null;
  const words = CMD_WORDS.concat(Object.keys(CMD_SYNONYMS));
  const hits = {};
  words.forEach(function (c) {
    if (lev_(w, c) <= (c.length > 5 ? 2 : 1)) hits[CMD_SYNONYMS[c] || c] = 1;
  });
  const list = Object.keys(hits);
  if (list.length === 1) return { text: list[0] + rest };
  return list.length > 1 ? { ambiguous: list.map(function (c) { return c + rest; }) } : null;
}

/** «Забрав 2» → «отримав 2»; решта тексту без змін. */
function canonCmd_(text) {
  const t = String(text || '').trim(), m = t.match(/^\/?(\S+)([\s\S]*)$/);
  const syn = m && CMD_SYNONYMS[m[1].toLowerCase()];
  if (syn === 'продав' && /^\s+\d{1,4}\s*$/.test(m[2])) return t;   // «продано N» без нічого — кнопка «💰 Це №N» (продаж з листа)
  return syn && /^\s+\d{1,4}(?=\s|$)/.test(m[2]) ? syn + m[2] : t;   // лише з номером: «прийшло 3», не «прийшло щось»
}

/** Усе, що пишуть боту «Облік і продаж» (doPost у Code.gs з ?bot=office). Посилання тут не оцінюються. */
function officeMessage(msg) {
  const chat = PropertiesService.getScriptProperties().getProperty('TELEGRAM_CHAT_ID');
  if (!chat || String(msg.chat.id) !== String(chat)) return;   // чужий чат — мовчки
  const alias = KEY_ALIAS[String(msg.text || '').trim().toLowerCase()];   // кнопки клавіатури з емодзі → команда
  if (alias) msg = Object.assign({}, msg, { text: alias });
  else if (canonCmd_(msg.text) !== String(msg.text || '').trim()) msg = Object.assign({}, msg, { text: canonCmd_(msg.text) });
  if (wantedPhoto_(msg) || docMessage_(msg) || docShowCommand_(msg) ||
      memtestReport_(msg) || photoMessage_(msg) || photoNumber_(msg) || photoShowCommand_(msg) || photoMoveCommand_(msg) ||
      photoDeleteCommand_(msg) ||
      onHandCommand_(msg)) return;
  if (parcelsCommand_(msg) || listingsCommand_(msg) || editCommand_(msg) || ebayCommand_(msg) || boundsCommand_(msg) || stepsCommand_(msg) || sellCommand_(msg) || listedCommand_(msg) || delistCommand_(msg) || unsoldCommand_(msg) || undoCommand_(msg) || statusCommand_(msg) || todoCommand_(msg) || ledgerCommand(msg)) return;
  if (/^\/?(звіт|report)(?=\s|$)/i.test(String(msg.text || '').trim())) {
    notify_(weeklyReport() ? '⏳ Готую звіт — приблизно хвилина.' : '⚠️ Не зміг запустити звіт (GitHub).');
    return;
  }
  if (/^\/?(допомога|help|start|меню|menu)$/i.test(String(msg.text || '').trim())) {
    notify_('🔘 Кнопки внизу — головне.', OFFICE_KEYBOARD);   // оновити постійну клавіатуру
    notify_(OFFICE_HELP, menuMarkup_());
    return;
  }
  const fx = msg._fixed ? null : fuzzyCmd_(msg.text);
  if (fx && fx.text) { officeMessage(Object.assign({}, msg, { text: fx.text, _fixed: true })); return; }   // мовчки — як точна команда
  if (fx && fx.ambiguous) {
    notify_('🤔 Не впевнений, що саме: ' + fx.ambiguous.map(function (c) { return '«' + c.trim() + '»'; }).join(' чи ') +
            '? Напиши ще раз точно — тут різні дії.');
    return;
  }
  if (!msg._ai && aiSuggest_(msg)) return;
  notify_('Не зрозумів 🙂 Натисни «☰ Меню» — там усе, що вміє бот. Оголошення для оцінки — в ebay_bot, питання — в retail_helper.',
          OFFICE_KEYBOARD);
}

// 30.10 (користувач: «щоб боти розуміли контекст не тільки по ключових словах, а загалом, що я хочу — я не пам'ятаю всі
// команди»; «пропозиція 8 160 євро» → «Не зрозумів»). Не впізнали команду — Gemini за списком команд (меню + AI_EXTRA) і
// товарами з таблиці перекладає фразу в команду. Лише показ (облік, посилки…) — виконуємо одразу; усе, що змінює таблицю,
// eBay чи гроші, — кнопкою «▶️ Виконати» (і далі звичайне підтвердження команди, де воно є).
const AI_EXTRA = '• спостерігачам 8 155 — пропозиція ціни всім, хто спостерігає лот №8 на eBay (155 € за товар)\n' +
  '• ціна 8 155 — своя ціна в оголошенні №8; назва 8 текст; опис 8 текст (дописати німецькою); скинути 8 — як порахував бот\n' +
  '• безкоштовна 8 / платна 8 — доставка в оголошенні №8 (ціна перерахується)\n' +
  '• оновити 8 — внести зміни в живе оголошення eBay; перевиставити 8 — завершити й виставити заново\n' +
  '• на руках — усе непродане; кроки 8 — покроково виставити вручну; фото 8 — показати фото\n' +
  '• статус 8 Продано — поставити статус; назад 8 — скасувати останню зміну; трек 8 номер; відправив 8 номер\n' +
  '• продав 8 140 — записати продаж №8 за 140 € вручну; купив 45 назва — записати покупку';
const AI_SAFE = /^(?:облік|на руках|посилки|виставлено|звірити|звіт|меню|нагадування|межі|продати(?:\s+\d{1,4}(?:\s+ka)?)?|кроки\s+\d{1,4}|фото\s+\d{1,4}|документи\s+\d{1,4})$/i;

function aiSuggest_(msg) {
  const text = String(msg.text || '').trim();
  if (!text || text.length > 300 || /^https?:\/\//i.test(text)) return false;
  let rows = [];
  try { rows = ledgerRows_().filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; }); } catch (e) {}
  const goods = rows.slice(-40).map(function (r) { return '№' + r.n + ' ' + String(r.title).slice(0, 50) + ' (' + r.status + ')'; }).join('; ');
  const menu = MENU_ORDER.map(function (k) { return MENU[k][1]; }).join('\n');
  const res = geminiJson_('Ти — помічник Telegram-бота обліку перепродажу оперативної пам\'яті. Користувач написав боту: «' + text + '».\n' +
    'Команди бота (точний синтаксис, N — номер товару в таблиці):\n' + menu + '\n' + AI_EXTRA + '\n' +
    'Товари в таблиці (не продані): ' + (goods || '—') + '\n' +
    'Поверни JSON: {"command": ОДНА команда точно за синтаксисом вище, з підставленими номером і числами (без «€», без «євро»), ' +
    'або "" якщо це не команда чи неясно, що саме; "confidence": "high" | "medium" | "low"; "explain": коротко українською, ' +
    'що зробить команда}. Номер товару бери лише з таблиці (за номером або назвою, яку назвав користувач); не вигадуй.');
  if (!res || !res.command || res.confidence === 'low') return false;
  const cmd = String(res.command).replace(/^\//, '').trim();
  if (!cmd || cmd.length > 200 || cmd.toLowerCase() === text.toLowerCase()) return false;
  if (AI_SAFE.test(cmd) && res.confidence === 'high') {
    notify_('🤖 Зрозумів як «' + cmd + '»');
    officeMessage(Object.assign({}, msg, { text: cmd, _fixed: true, _ai: true }));
    return true;
  }
  const props = PropertiesService.getScriptProperties(), saved = JSON.parse(props.getProperty('AI_CMD') || '{}');
  const id = Utilities.getUuid().replace(/-/g, '').slice(0, 10);
  saved[id] = cmd;
  props.setProperty('AI_CMD', JSON.stringify(capKeys_(saved, 20)));
  notify_('🤖 Мабуть, ти мав на увазі:\n<code>' + h_(cmd) + '</code>' + (res.explain ? '\n' + h_(String(res.explain).slice(0, 200)) : '') +
          '\n(точна команда на майбутнє — натисни на неї, скопіюється)',
          { inline_keyboard: [[{ text: '▶️ Виконати', callback_data: 'x|' + id }]] }, 'HTML');
  return true;
}

/** «▶️ Виконати» під підказкою ШІ — та сама команда, ніби написав її сам. */
function aiCallback_(cq, chat) {
  const m = String(cq.data || '').match(/^x\|(\w{6,16})$/);
  if (!m) return false;
  const from = cq.message && cq.message.chat ? cq.message.chat.id : '';
  tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: '▶️' });
  if (!chat || String(from) !== String(chat)) return true;
  const props = PropertiesService.getScriptProperties(), saved = JSON.parse(props.getProperty('AI_CMD') || '{}'), cmd = saved[m[1]];
  tgOffice_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: [] }) });
  if (!cmd) { notify_('Підказка застаріла — напиши ще раз.'); return true; }
  delete saved[m[1]];
  props.setProperty('AI_CMD', JSON.stringify(saved));
  officeMessage({ text: cmd, chat: { id: from }, message_id: 0, _fixed: true, _ai: true });
  return true;
}

/** Gemini, лише текст → JSON або null (ключ — GEMINI_API_KEY у властивостях скрипту). */
function geminiJson_(prompt) {
  const key = PropertiesService.getScriptProperties().getProperty('GEMINI_API_KEY');
  if (!key) return null;
  const models = ['gemini-flash-latest', 'gemini-flash-lite-latest'];
  for (let i = 0; i < models.length; i++) {
    let r;
    try {
      r = UrlFetchApp.fetch('https://generativelanguage.googleapis.com/v1beta/models/' + models[i] + ':generateContent', {
        method: 'post', contentType: 'application/json', muteHttpExceptions: true, headers: { 'x-goog-api-key': key },
        payload: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0, responseMimeType: 'application/json' } }) });
    } catch (e) { console.log('Gemini текст: ' + e); continue; }
    if (r.getResponseCode() !== 200) { console.log('Gemini текст ' + models[i] + ': ' + r.getResponseCode()); continue; }
    try { return JSON.parse(JSON.parse(r.getContentText()).candidates[0].content.parts[0].text.replace(/^```(?:json)?|```$/g, '')); }
    catch (e) { console.log('Gemini текст: не JSON'); }
  }
  return null;
}

/**
 * Один раз після створення бота «Облік і продаж»: прив'язує його до цього ж вебзастосунку (адресу бере
 * з основного бота, нічого копіювати не треба) і надсилає вітання з кнопками.
 */
function connectOfficeBot() {
  const props = PropertiesService.getScriptProperties();
  const main = props.getProperty('TELEGRAM_BOT_TOKEN'), office = props.getProperty('OFFICE_BOT_TOKEN');
  if (!office) throw new Error('Додай у «Властивості скрипту» OFFICE_BOT_TOKEN — токен нового бота від BotFather.');
  if (office === main) throw new Error('OFFICE_BOT_TOKEN збігається з основним — потрібен токен НОВОГО бота.');
  const info = JSON.parse(UrlFetchApp.fetch('https://api.telegram.org/bot' + main + '/getWebhookInfo').getContentText());
  const base = String((info.result || {}).url || '').split('?')[0];
  if (!/^https:\/\/script\.google\.com\/macros\/s\/.+\/exec$/.test(base)) throw new Error('Основний бот не прив\'язаний до вебзастосунку: ' + base);
  const r = UrlFetchApp.fetch('https://api.telegram.org/bot' + office + '/setWebhook', {
    method: 'post', muteHttpExceptions: true,
    payload: { url: base + '?bot=office', allowed_updates: '["message"]', drop_pending_updates: 'true' } });
  console.log('webhook: ' + r.getContentText());
  const s = notify_('✅ Бот «Облік і продаж» підключено. Головне — на кнопках унизу, решта — у «☰ Меню».', OFFICE_KEYBOARD);
  if (s && s.getResponseCode() === 403) console.log('Бот не може написати першим: відкрий його в Telegram і натисни «Start», потім запусти ще раз.');
  else console.log('готово — перевір Telegram');
}

/**
 * Команди з Telegram (викликає doPost у Code.gs). true — команду оброблено, в GitHub не пересилати.
 *   купив 45 OWC 2x16 DDR4 [ebay|ka|самовивіз]   продав 110 OWC [ebay|ka]   облік
 */
function ledgerCommand(msg) {
  const props = PropertiesService.getScriptProperties();
  const chat = props.getProperty('TELEGRAM_CHAT_ID');
  const text = String(msg.text || '').trim();
  // \b у JS не працює з кирилицею — межа слова через (?=\s|$)
  const m = text.match(/^\/?(купив|купила|продав|продала|облік|витрата|витратив|витратила)(?=\s|$)\s*([\s\S]*)$/i);
  if (!m) return false;
  if (!chat || String(msg.chat.id) !== String(chat) || !props.getProperty('LEDGER_ID')) return true;   // чужий чат — мовчки
  const cmd = m[1].toLowerCase(), rest = m[2] || '';
  if (cmd === 'облік') {
    notify_(ledgerSummary_(ledgerRows_(), expenseRows_()) + '\n\n<a href="' + ledger_().getUrl() + '">📊 Таблиця</a>', null, 'HTML');
    return true;
  }
  if (cmd.indexOf('прода') === 0) {
    const byN = saleByNumber_(rest);
    if (byN) return byN === true || recordManualSale_(byN.row, byN.price, byN.src, byN.text, byN.known);
  }
  // сума — першим словом («купив 45 OWC 2x16») або після «за» («купив OWC 2x16 за 45»), а не «2» з «2x16»
  const pm = rest.match(/^(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur\w*|євро)?(?=\s|$)/i) ||
             rest.match(/(?:^|\s)(?:за|for|für)\s+(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur\w*|євро)?(?=\s|$)/i);
  if (!pm) { notify_('Напиши так: «' + cmd + ' 45 OWC 2x16 DDR4» — спершу сума, далі назва.'); return true; }
  const amount = Number(pm[1].replace(',', '.'));
  let title = (rest.slice(0, pm.index) + ' ' + rest.slice(pm.index + pm[0].length)).replace(/\s+/g, ' ').trim();
  const src = /\bebay\b/i.test(title) ? 'eBay' : /самовивіз|abhol/i.test(title) ? 'Самовивіз Гамбург' : 'Kleinanzeigen';
  title = title.replace(/(^|\s)(ebay|ka|kleinanzeigen|самовивіз)(?=\s|$)/ig, ' ').replace(/\s+/g, ' ').trim();
  if (cmd.indexOf('витрат') === 0) {
    const what = (rest.slice(0, pm.index) + ' ' + rest.slice(pm.index + pm[0].length)).replace(/\s+/g, ' ').trim() || '(без назви)';
    const cat = expenseCategory_(what);
    addExpense_({ title: what, amount: amount, cat: cat });
    notify_('🧾 Записав витрату: ' + what + ' — ' + amount + ' € (' + cat + ').\nУсього витрат: ' + expenseTotal_().toFixed(2) +
            ' € — у «Підсумку» прибуток після витрат.');
    return true;
  }
  if (cmd.indexOf('купи') === 0) {
    const r = addPurchase_({ title: title || '(без назви)', src: src, price: amount, fee: src === 'Kleinanzeigen' ? '' : 0,
                             status: src === 'Самовивіз Гамбург' ? 'Отримано' : 'Оплачено', note: 'з Telegram' });
    const ctext = '📒 Записав покупку №' + (r - 4) + ': ' + title + ' — ' + amount + ' €' +
            (src === 'Kleinanzeigen' ? '\nПересилку й збір Sicher bezahlen допиши в таблиці, якщо були.' : '');
    const ckb = btns_([['отримав', r - 4]]);
    planAfter_(notify_(ctext, ckb), r - 4, title, amount, ctext, ckb);
  } else {
    const row = findRow_(null, title, true);
    if (!row) { notify_('Не знайшов у обліку непроданий товар зі словами «' + title + '». Уточни назву або впиши вручну.'); return true; }
    recordManualSale_(row, amount, src, rest, false);
  }
  return true;
}

/** 01.11 (користувач: «продав 9 Patriot Viper 4» записало 9 € — а «9» це номер; ціна на KA була 20 €): «продав N [ціна]
 *  [назва]» — перше число — номер рядка, якщо такий непроданий рядок є і назва (коли написана) про нього. Ціни немає —
 *  беремо з KA («виставив N ka 20» або сторінка оголошення) / з виставленої на eBay; не знаємо — питаємо.
 *  → {row, price, src, text, known} | true (уже відповіли) | null (не номер — далі як «продав ціна назва»). */
function saleByNumber_(rest) {
  const m = String(rest || '').match(/^(\d{1,4})(?=\s|$)\s*(?:(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur\w*|євро)?(?=\s|$))?\s*([\s\S]*)$/i);
  if (!m) return null;
  const n = Number(m[1]), r = rowByN_(n);
  if (!r || ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) >= 0) return null;
  const tail = m[3].replace(/(^|\s)(ebay|ka|ка|kleinanzeigen|самовивіз|з рук|готівкою|abholung)(?=\s|$)/ig, ' ').trim();
  const want = words_(tail), have = words_(r.title);
  const hit = want.filter(function (w) { return have.indexOf(w) >= 0; }).length;
  if (want.length && hit < Math.min(2, want.length)) return null;   // «продав 110 OWC»: 110 — ціна, а не №110
  let price = m[2] ? Number(m[2].replace(',', '.')) : 0, known = false;
  if (!price) { price = knownPrice_(n); known = !!price; }
  if (!price) {
    notify_('№' + n + ' «' + r.title + '» — за скільки продав? Напиши «продав ' + n + ' ЦІНА», наприклад «продав ' + n + ' 20».');
    return true;
  }
  const src = /\bebay\b/i.test(m[3]) ? 'eBay' : 'Kleinanzeigen';
  return { row: n + LEDGER_FIRST - 1, price: price, src: src, text: m[3], known: known };
}

/** Ціна, за якою №n виставлено: KA («виставив N ka 20» / сторінка оголошення), інакше eBay. */
function knownPrice_(n) {
  const ev = events_()[n] || {};
  if (Number(ev.kaPrice)) return Number(ev.kaPrice);
  if (ev.ka && /^\d{6,}$/.test(String(ev.ka)) && typeof kaAdInfo_ === 'function') {
    const p = Number(kaAdInfo_(String(ev.ka)).price);
    if (p) return p;
  }
  return Number(JSON.parse(PropertiesService.getScriptProperties().getProperty('LISTED_PRICE') || '{}')[n]) || 0;
}

/** Продаж не з eBay, записаний вручну, — передача з рук (готівкою, самовивіз): листа KA про «Direkt kaufen» немає, отже й
 *  пересилки немає. Інакше лише, якщо в команді — пошта / відправка. Оголошення KA «Nur Abholung» — теж з рук. */
const SHIP_WORDS = /відправ|пошт|versand|verschick|dhl|hermes|dpd|gls|трек/i;
function handedOver_(n, src, text) {
  if (/ebay/i.test(String(src || '')) || SHIP_WORDS.test(String(text || ''))) return false;
  return true;
}

function recordManualSale_(row, amount, src, text, known) {
  const sh = ledger_().getSheetByName('Угоди'), n = row - LEDGER_FIRST + 1;
  const was = sh.getRange(row, COL.status).getValue();
  const handed = handedOver_(n, src, text);
  snapshot_(n, was);
  sh.getRange(row, COL.sdate).setValue(new Date());
  sh.getRange(row, COL.sto).setValue(src);
  sh.getRange(row, COL.sprice).setValue(amount);
  if (handed) {   // з рук: ні етикетки, ні коробки
    sh.getRange(row, COL.sship).setValue(0);
    sh.getRange(row, COL.pack).setValue(0);
    const today = iso_(new Date());
    setEvents_(n, { sent: today, outDelivered: today, handed: 1 });
  }
  saleFee_(sh, row, src);
  sh.getRange(row, COL.status).setValue('Продано');
  SpreadsheetApp.flush();
  const profit = sh.getRange(row, COL.profit).getValue();
  notify_('💰 Записав продаж №' + n + ': ' + sh.getRange(row, COL.title).getValue() + ' — ' + amount + ' €' +
          (known ? ' (ціна з оголошення; інша — «продав ' + n + ' ЦІНА»)' : '') +
          (profit !== '' ? '\nПрибуток ≈ ' + Number(profit).toFixed(2) + ' €' : '') +
          (handed ? '\n🤝 З рук — пакувати й відправляти нічого не треба. Відправляв поштою — «відправив ' + n + ' трек».' : ''));
  if (!handed) { try { packCheck_(n); } catch (e) { console.log('запакуй: ' + e); } }
  try { soldElsewhere_(n, src, false, was === 'Виставлено'); } catch (e) { console.log('зняти: ' + e); }
  return true;
}


// ------------------------------------------------------------------ «продати N» (01.10)
// Ціну купівлі передаємо в GitHub зашифрованою: репозиторій публічний, а параметри запуску видно в журналі.
// Ключ — токен бота «Облік і продаж» (той самий є в секретах GitHub як OFFICE_BOT_TOKEN). Пара — research/sell.py.
function hmacHex_(key, msg) {
  return Utilities.computeHmacSha256Signature(msg, key, Utilities.Charset.UTF_8)
    .map(function (b) { return ('0' + (b & 255).toString(16)).slice(-2); }).join('');
}

function seal_(data, key, nonce) {
  const raw = Utilities.newBlob(JSON.stringify(data)).getBytes();
  let ks = [];
  for (let i = 0; ks.length < raw.length; i++) ks = ks.concat(Utilities.computeHmacSha256Signature(nonce + ':' + i, key, Utilities.Charset.UTF_8));
  const blob = Utilities.base64Encode(raw.map(function (b, i) { return b ^ ks[i]; }));
  return { blob: blob, mac: hmacHex_(key, 'mac:' + nonce + ':' + blob).slice(0, 32), nonce: nonce };
}

function sellCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?(?:продати|продаж)(?=\s|$)\s*(\d{1,4})?(?=\s|$)\s*([\s\S]*)$/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID')) || !props.getProperty('LEDGER_ID')) return true;
  const sh = ledger_().getSheetByName('Угоди');
  const last = sh.getLastRow();
  const rows = last >= LEDGER_FIRST ? sh.getRange(LEDGER_FIRST, 1, last - LEDGER_FIRST + 1, COL.id).getValues() : [];
  const open = function (v) { return v[COL.title - 1] && ['Продано', 'Повернено', 'Скасовано'].indexOf(v[COL.status - 1]) < 0; };
  let idx = -1;
  let extra = (m[2] || '').trim();
  const km = extra.match(/^(?:ka|ка|kleinanzeigen)(?:\s+(\d{1,5}))?$/i);   // 24.10: «продати 6 ka [159]» — картка для Kleinanzeigen
  const ka = !!km, kaPrice = km && km[1] ? Number(km[1]) : null;
  if (ka) extra = '';
  if (m[1]) idx = Number(m[1]) - 1;
  else if (extra) idx = findRow_(null, extra, true) - LEDGER_FIRST;
  if (!m[1] && !extra) {
    const list = rows.map(function (v, i) { return open(v) ? '№' + (i + 1) + ' ' + v[COL.title - 1] + ' — ' + v[COL.status - 1] : ''; })
      .filter(Boolean);
    notify_(list.length ? 'Що продаємо? Напиши «продати N»:\n' + list.slice(-15).join('\n') : 'На руках нічого немає — усе продано.');
    return true;
  }
  if (idx < 0 || idx >= rows.length || !rows[idx][COL.title - 1]) {
    notify_(m[1] ? 'У таблиці немає №' + m[1] + '. Напиши «продати» — покажу список.' : 'Не знайшов «' + extra + '» серед непроданого.');
    return true;
  }
  const v = rows[idx];
  if (!open(v)) { notify_('№' + (idx + 1) + ' «' + v[COL.title - 1] + '» — статус «' + v[COL.status - 1] + '», не продаю.'); return true; }
  const title = m[1] && extra ? extra : String(v[COL.title - 1]);
  const cost = Number(v[COL.spent - 1]) || Number(v[COL.price - 1]) || null;
  if (m[1] && extra) {   // назва, з якої зроблена картка, — її ж візьме автопублікація («🚀»)
    const t = JSON.parse(props.getProperty('SELL_TITLES') || '{}');
    t[idx + 1] = title.slice(0, 150);
    props.setProperty('SELL_TITLES', JSON.stringify(t));
  }
  if (ka) {
    const kc = sellDispatch_({ row: idx + 1, title: title, cost: cost, photos: cleanPhotos_(idx + 1), ka: 1, ka_price: kaPrice });
    notify_(kc === 204 ? '⏳ Готую оголошення для Kleinanzeigen №' + (idx + 1) + ' — приблизно хвилина.' : '⚠️ Не зміг запустити (GitHub ' + kc + ').');
    return true;
  }
  const liveId = v[COL.status - 1] === 'Виставлено' ? listingId_(v[COL.note - 1]) : '';
  const code = sellDispatch_({ row: idx + 1, title: title, cost: cost, photos: cleanPhotos_(idx + 1), ebay: !!props.getProperty('EBAY_RT'),
    edits: sellEdits_()[idx + 1] || null, item_id: liveId,
    rt: liveId ? props.getProperty('EBAY_RT') || '' : '' });   // 26.10: картка виставленого — з доставкою, що зараз на eBay
  notify_(code === 204
    ? '⏳ Готую оголошення для №' + (idx + 1) + ' «' + title + '» — приблизно хвилина.'
    : '⚠️ Не зміг запустити підготовку оголошення (GitHub ' + code + ').');
  return true;
}

/** Номер eBay-оголошення з нотаток рядка («виставлено … (eBay 123456789012)») — останній. */
function listingId_(note) {
  const all = String(note || '').match(/eBay (\d{9,15})/g);
  return all ? all[all.length - 1].replace(/\D/g, '') : '';
}

/** 16.10: «🔁 Оновити на eBay» → GitHub (sell.yml, режим revise): правки в живе оголошення (назва, опис, ціна, пороги, фото). */
function reviseCommand_(n) {
  const props = PropertiesService.getScriptProperties(), rt = props.getProperty('EBAY_RT');
  if (!rt) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return; }
  const r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return; }
  const note = String(ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.note).getValue() || '');
  const itemId = listingId_(note);
  if (r.status !== 'Виставлено' || !itemId) {
    notify_('№' + n + ' ще не виставлено автоматично на eBay (немає номера оголошення) — спершу 🚀 або «виставив ' + n + '».'); return;
  }
  const title = JSON.parse(props.getProperty('SELL_TITLES') || '{}')[n] || r.title, ed = sellEdits_()[n] || null;
  const parts = changedParts_(ed);
  if (!parts.length) { notify_('✏️ У №' + n + ' нічого не змінено — спершу ✏️ (ціна / назва / опис / фото), потім 🔁.'); return; }
  const code = sellDispatch_({ mode: 'revise', row: n, title: String(title), cost: r.spent, photos: cleanPhotos_(n), rt: rt,
    edits: ed, item_id: itemId, parts: parts });
  notify_(code === 204 ? '⏳ Оновлюю №' + n + ' на eBay — 1–2 хвилини.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
}

/** 17.10: що змінено через ✏️ — лише це й іде на eBay (решта оголошення як є). */
function changedParts_(ed) {
  ed = ed || {};
  return ['price', 'title', 'desc', 'photos', 'ship'].filter(function (k) { return !!ed[k]; });
}
const PART_UA = { price: 'ціна', title: 'назва', desc: 'опис', photos: 'фото', ship: 'доставка' };

/** Фото №N змінились (надіслав / прибрав / переніс) — для «🔁» виставленого товару. */
function photosChanged_(n) {
  const r = rowByN_(n);
  if (!r || r.status !== 'Виставлено') return;   // 18.10: «🔁» — лише для виставленого; решту фото й так іде при 🚀
  const props = PropertiesService.getScriptProperties(), ed = sellEdits_();
  ed[n] = Object.assign(ed[n] || {}, { photos: true });
  props.setProperty('SELL_EDITS', JSON.stringify(ed));
}

/** «видали фото N» — прибрати всі фото №N (надіслати нові з підписом «N»). */
function photoDeleteCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?(?:видали|очисти|прибери)\s+фото\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), had = photosOf_(n).length;
  savePhotos_(n, []);
  if (had) photosChanged_(n);
  notify_(had ? '🗑 Прибрав ' + had + ' фото №' + n + '. Надішли нові з підписом «' + n + '».' : 'У №' + n + ' фото не було.');
  return true;
}

// 14.10 (користувач): підправити оголошення з телефона перед «🚀» — ціна, назва на eBay, дописати в опис. Правки живуть
// до публікації (SELL_EDITS), застосовуються однаково до картки, покрокових і автопублікації; після кожної — нова картка.
function sellEdits_() { return JSON.parse(PropertiesService.getScriptProperties().getProperty('SELL_EDITS') || '{}'); }

function editCommand_(msg) {
  const t = String(msg.text || '').trim();
  const sh = t.match(/^\/?(?:доставка\s+(\d{1,4})\s+(безкоштовна|платна)|(безкоштовна|платна)\s+(\d{1,4}))$/i);
  if (sh) return shipEdit_(msg, Number(sh[1] || sh[4]), (sh[2] || sh[3]).toLowerCase() === 'безкоштовна');
  const m = t.match(/^\/?(змінити|ціна|назва|опис|скинути|оригінали|обробити)\s+(\d{1,4})(?:\s+([\s\S]+))?$/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID'))) return true;
  const cmd = m[1].toLowerCase(), n = Number(m[2]), arg = (m[3] || '').trim(), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const ed = sellEdits_(), cur = ed[n] || {};
  if (cmd === 'оригінали' || cmd === 'обробити') {   // 16.10: фото на eBay — без обробки / знову з білим фоном
    ed[n] = Object.assign(cur, { raw: cmd === 'оригінали' });
    if (!ed[n].raw) delete ed[n].raw;
    props.setProperty('SELL_EDITS', JSON.stringify(ed));
    if (cmd === 'оригінали') notify_('📸 №' + n + ': на eBay підуть фото як є, без обробки. Повернути білий фон — «обробити ' + n + '».');
    else sellCommand_({ text: 'продати ' + n, chat: msg.chat });   // 17.10: одразу картка й альбом оброблених фото
    return true;
  }
  if (cmd === 'змінити' || (!arg && cmd !== 'скинути')) {
    const has = [cur.price ? 'ціна ' + cur.price + ' €' : '', cur.title ? 'назва «' + h_(cur.title) + '»' : '', cur.desc ? 'опис дописано' : '']
      .filter(Boolean);
    notify_('✏️ <b>Змінити оголошення №' + n + '</b>' + (has.length ? '\nЗараз: ' + has.join(' · ') : '') +
      '\n\nНатисни команду — скопіюється, допиши й надішли:\n<blockquote>' +
      '<code>ціна ' + n + ' </code>— ціна товару без доставки, напр. «ціна ' + n + ' 145»\n' +
      '<code>назва ' + n + ' </code>— назва на eBay (до 80 знаків)\n' +
      '<code>опис ' + n + ' </code>— дописати в опис (німецькою)\n' +
      '<code>безкоштовна ' + n + '</code> / <code>платна ' + n + '</code> — доставка (ціна перерахується)\n' +
      '<code>скинути ' + n + '</code> — повернути, як порахував бот\n' +
      'фото — надішли з підписом «' + n + '»; старі прибрати — <code>видали фото ' + n + '</code></blockquote>\n' +
      'Після кожної правки пришлю оновлену картку — тоді 🚀 (уже виставлене — 🔁: на eBay піде лише змінене).', null, 'HTML');
    return true;
  }
  if (cmd === 'скинути') delete ed[n];
  else if (cmd === 'ціна') {
    const p = Number(arg.replace(/€/g, '').replace(',', '.').trim());
    if (!(p >= 1 && p <= 5000)) { notify_('Ціна — числом, без доставки: «ціна ' + n + ' 145».'); return true; }
    ed[n] = Object.assign(cur, { price: Math.round(p) });
    if (cur.ship) ed[n].pship = cur.ship; else delete ed[n].pship;   // 26.10: ціна — при якій доставці (для 🚚 / 📦)
  } else if (cmd === 'назва') {
    ed[n] = Object.assign(cur, { title: arg.slice(0, 80) });
    if (arg.length > 80) notify_('✂️ eBay приймає до 80 знаків — обрізав: «' + arg.slice(0, 80) + '».');
  } else {
    ed[n] = Object.assign(cur, { desc: arg.slice(0, 1000) });
  }
  props.setProperty('SELL_EDITS', JSON.stringify(ed));
  sellCommand_({ text: 'продати ' + n, chat: msg.chat });   // оновлена картка з правками
  return true;
}

/** 26.10 (користувач: «при виставленні — кнопка: безкоштовна чи платна доставка; ціна перераховується, навіть якщо я
 *  задав свою»). «Разом» для покупця лишається тим самим: безкоштовна — доставка в ціні товару. Своя ціна запам'ятовує, при якій
 *  доставці її задано (pship), — і перераховується під нову. Виставлене — далі «🔁 Оновити» (ціна, опис і доставка). */
function shipEdit_(msg, n, free) {
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID'))) return true;
  const r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const ed = sellEdits_(), cur = ed[n] || {}, want = free ? 'free' : 'paid';
  if (cur.price && !cur.pship) cur.pship = free ? 'paid' : 'free';   // ціну задали до перемикання — при протилежній доставці
  cur.ship = want;
  ed[n] = cur;
  props.setProperty('SELL_EDITS', JSON.stringify(ed));
  sellCommand_({ text: 'продати ' + n, chat: msg.chat });   // картка з новою ціною й доставкою
  return true;
}

/** 10.10: після «📒 Записав покупку» — GitHub дописує в те саме повідомлення план: за скільки продати й прибуток. */
function planAfter_(resp, n, title, cost, text, markup) {
  try {
    const mid = resp ? ((JSON.parse(resp.getContentText() || '{}') || {}).result || {}).message_id : null;
    if (mid && title) sellDispatch_({ mode: 'plan', row: n, title: String(title), cost: cost, mid: mid, text: text, markup: markup });
  } catch (e) { console.log('planAfter_: ' + e); }
}

/** «📋 Покроково» під карткою «продати N» → покрокова інструкція для форми eBay і фото альбомом. */
function stepsCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?кроки\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const props = PropertiesService.getScriptProperties();
  const title = JSON.parse(props.getProperty('SELL_TITLES') || '{}')[n] || r.title;
  const code = sellDispatch_({ row: n, title: String(title), cost: r.spent, photos: cleanPhotos_(n), steps: true, ebay: !!props.getProperty('EBAY_RT'),
    edits: sellEdits_()[n] || null });
  if (code !== 204) notify_('⚠️ Не зміг запустити (GitHub ' + code + ').');
  return true;
}

/** Дані → зашифровано → GitHub sell.yml (research/sell.py). → код відповіді GitHub (204 — запущено). */
function sellDispatch_(data) {
  const props = PropertiesService.getScriptProperties();
  const sealed = seal_(data, officeToken_(props), Utilities.getUuid().replace(/-/g, ''));
  if (JSON.stringify(sealed).length > 60000) { console.log('sellDispatch_: завеликі дані — ' + JSON.stringify(sealed).length); return 413; }
  const token = props.getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/sell.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
    payload: JSON.stringify({ ref: 'main', inputs: sealed }) });
  return r.getResponseCode();
}

function unseal_(s, key) {
  if (!s || !s.blob || !s.nonce || hmacHex_(key, 'mac:' + s.nonce + ':' + s.blob).slice(0, 32) !== s.mac) throw new Error('підпис не збігається');
  const raw = Utilities.base64Decode(s.blob);
  let ks = [];
  for (let i = 0; ks.length < raw.length; i++) ks = ks.concat(Utilities.computeHmacSha256Signature(s.nonce + ':' + i, key, Utilities.Charset.UTF_8));
  return JSON.parse(Utilities.newBlob(raw.map(function (b, i) { return b ^ ks[i]; })).getDataAsString());
}


// ------------------------------------------------------------------ автопублікація на eBay (09.10)
// «ebay вхід» → GitHub шле посилання на дозвіл eBay → користувач вставляє адресу з ?code=… → GitHub міняє код на ключ
// і повертає його сюди зашифрованим (sealedPost, підпис токеном бота) → Script Properties EBAY_RT (18 місяців).
// Кнопка «🚀» на картці «продати N» → підтвердження → GitHub: фото → eBay, перевірка, публікація → «Виставлено» тут.
function ebayCommand_(msg) {
  const t = String(msg.text || '').trim();
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  let m;
  if (/^\/?(?:ebay|ебей|ібей)\s*(?:вхід|підключити|login|connect)$/i.test(t)) {
    notify_(sellDispatch_({ mode: 'auth_url' }) === 204 ? '⏳ Готую посилання для входу в eBay — до хвилини.'
      : '⚠️ Не зміг запустити підключення eBay (GitHub).');
    return true;
  }
  if (/[?&]code=v(?:%5E|\^)1/i.test(t) || (/ebay/i.test(t) && /[?&]code=/.test(t))) {
    if (msg.message_id) tgOffice_('deleteMessage', { chat_id: chat, message_id: msg.message_id });   // код у чаті не лишаємо
    notify_(sellDispatch_({ mode: 'auth_code', code: t.slice(0, 3000) }) === 204 ? '⏳ Підключаю eBay — до хвилини.'
      : '⚠️ Не зміг запустити підключення eBay (GitHub).');
    return true;
  }
  if (/isAuthSuccessful=false/i.test(t)) { notify_('eBay: дозвіл не надано. Спробуй ще раз — «ebay вхід».'); return true; }
  if ((m = t.match(/^\/?авто\s+(\d{1,4})$/i))) {
    if (!props.getProperty('EBAY_RT')) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return true; }
    notify_('🚀 Виставити №' + m[1] + ' на eBay автоматично?\nНазва, опис, ціна й пороги — як у картці вище, фото — збережені для №' +
            m[1] + '. Спершу eBay перевірить оголошення: якщо щось не так — нічого не опублікую й напишу, що саме.',
            { inline_keyboard: [[{ text: '✅ Так, виставити №' + m[1], callback_data: 'c|так-авто|' + m[1] }]] });
    return true;
  }
  if ((m = t.match(/^\/?(?:так-авто|опублікувати)\s+(\d{1,4})$/i))) { publishCommand_(Number(m[1]), false); return true; }
  if ((m = t.match(/^\/?оновити\s+(\d{1,4})$/i))) {   // 16.10: правки в живе оголошення — з підтвердженням
    // 17.10: лише змінене через ✏️ (змінив фото — міняються тільки фото), решта на eBay як є
    const parts = changedParts_(sellEdits_()[m[1]]);
    if (!parts.length) { notify_('✏️ У №' + m[1] + ' нічого не змінено — спершу ✏️ (ціна / назва / опис / фото), потім 🔁.'); return true; }
    notify_('🔁 Оновити №' + m[1] + ' на eBay: ' + parts.map(function (k) { return PART_UA[k]; }).join(', ') +
            ' — як у картці вище. Решта оголошення як є; перегляди й спостерігачі зберігаються.',
            { inline_keyboard: [[{ text: '✅ Так, оновити №' + m[1], callback_data: 'c|так-оновити|' + m[1] }]] });
    return true;
  }
  if ((m = t.match(/^\/?так-оновити\s+(\d{1,4})$/i))) { reviseCommand_(Number(m[1])); return true; }
  if ((m = t.match(/^\/?перевиставити\s+(\d{1,4})$/i))) {   // 18.10: новий старт у пошуку — з підтвердженням
    const lp = JSON.parse(PropertiesService.getScriptProperties().getProperty('LISTED_PRICE') || '{}')[m[1]];
    notify_('♻️ Перевиставити №' + m[1] + '? Старе оголошення завершу, нове виставлю з тими самими фото' + (lp ? ' за ' + lp + ' €' : '') +
            ' (інша ціна — спершу «ціна ' + m[1] + ' X»). Перегляди й спостерігачі обнуляться, зате лот знову «новий» у пошуку.',
            { inline_keyboard: [[{ text: '✅ Так, перевиставити №' + m[1], callback_data: 'c|так-перевист|' + m[1] }]] });
    return true;
  }
  if ((m = t.match(/^\/?так-перевист\s+(\d{1,4})$/i))) { relistCommand_(Number(m[1])); return true; }
  if ((m = t.match(/^\/?спостерігачам\s+(\d{1,4})\s+(\d{1,5})$/i))) { watchersAsk_(Number(m[1]), Number(m[2])); return true; }
  if ((m = t.match(/^\/?додати-до\s+(\d{1,4})$/i))) { mergeCommand_(Number(m[1])); return true; }
  if ((m = t.match(/^\/?окремо\s+(\d{1,4})$/i))) { publishCommand_(Number(m[1]), false, true); return true; }
  if (counterCommand_(msg)) return true;
  if ((m = t.match(/^\/?так-спостер\s+(\d{1,4})$/i))) {
    const props = PropertiesService.getScriptProperties(), pend = JSON.parse(props.getProperty('OFFER_PENDING') || '{}');
    const n = Number(m[1]), price = pend[n], r = rowByN_(n);
    if (!price || !r) { notify_('Ця кнопка застаріла — натисни «🏷 Виставлено» ще раз.'); return true; }
    delete pend[n];
    props.setProperty('OFFER_PENDING', JSON.stringify(pend));
    const code = ebayAct_({ action: 'watchers', row: n, title: String(r.title), item_id: itemIdOf_(n), price: price });
    if (code) notify_(code === 204 ? '💌 Надсилаю пропозицію ' + price + ' € — до 2 хвилин.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
    return true;
  }
  if ((m = t.match(/^\/?(?:ebay|ебей|ібей)\s+тест\s+(\d{1,4})$/i))) { publishCommand_(Number(m[1]), true); return true; }
  return false;
}

// ------------------------------------------------------------------ дії в eBay кнопками (10.10)
// Трек у замовлення, нова ціна, відповідь покупцю, відповідь на пропозицію — research/ebay_actions.py. Дані для кнопки
// (чернетка відповіді, сума пропозиції) — у EBAY_ACT за коротким номером: callback_data Telegram — до 64 байт.
function actPut_(obj) {
  const props = PropertiesService.getScriptProperties(), all = JSON.parse(props.getProperty('EBAY_ACT') || '{}');
  const id = String((Number(props.getProperty('EBAY_ACT_N')) || 0) + 1);
  props.setProperty('EBAY_ACT_N', id);
  all[id] = obj;
  Object.keys(all).sort(function (a, b) { return Number(a) - Number(b); }).slice(0, -30).forEach(function (k) { delete all[k]; });
  props.setProperty('EBAY_ACT', JSON.stringify(all));
  return id;
}

function ebayAct_(data) {
  const rt = PropertiesService.getScriptProperties().getProperty('EBAY_RT');
  if (!rt) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return 0; }
  return sellDispatch_(Object.assign({ mode: 'ebay', rt: rt }, data));
}

function itemIdOf_(n) {   // 18.10: останній номер (після перевиставлення / синхронізації в нотатках їх кілька)
  return listingId_(ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.note).getValue());
}

/** Номери моделі товару: з назви (CMK32GX4M2A2400C16 …) і з наклейки (Gemini). */
function partsOf_(n, title) {
  const st = JSON.parse(PropertiesService.getScriptProperties().getProperty('PHS_' + n) || '{}');
  return titleSpec_(title).parts.concat(st.pn ? [String(st.pn).toUpperCase().replace(/[^A-Z0-9]/g, '')] : [])
    .filter(function (p) { return p.length >= 8; });
}

/** 18.10: виставлений на eBay рядок з тим самим номером моделі → {n, id, pn, price} або null. */
function twinListing_(n) {
  const rows = openRowsNotes_(), me = rows.filter(function (r) { return r.n === n; })[0];
  if (!me) return null;
  const mine = partsOf_(n, me.title);
  if (!mine.length) return null;
  const lp = JSON.parse(PropertiesService.getScriptProperties().getProperty('LISTED_PRICE') || '{}');
  for (let i = 0; i < rows.length; i++) {
    const r = rows[i], id = listingId_(r.note);
    if (r.n === n || r.status !== 'Виставлено' || !id) continue;
    const pn = partsOf_(r.n, r.title).filter(function (p) { return mine.indexOf(p) >= 0; })[0];
    if (pn) return { n: r.n, id: id, pn: pn, price: lp[r.n] || null };
  }
  return null;
}

/** «➕ Додати до оголошення» — +1 шт до живого оголошення близнюка (GitHub, режим merge). */
function mergeCommand_(n) {
  const props = PropertiesService.getScriptProperties(), rt = props.getProperty('EBAY_RT');
  if (!rt) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return; }
  const twin = twinListing_(n);
  if (!twin) { notify_('Такого самого товару на eBay вже немає — виставляй №' + n + ' звичайно (🚀).'); return; }
  const code = sellDispatch_({ mode: 'merge', row: n, item_id: twin.id, twin: twin.n, price: twin.price, rt: rt });
  notify_(code === 204 ? '➕ Додаю №' + n + ' до оголошення №' + twin.n + ' — до хвилини.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
}

/** 18.10 (крок 6 плану): «♻️ Перевиставити» — завершити й виставити заново з тими самими фото й поточною ціною. */
function relistCommand_(n) {
  const props = PropertiesService.getScriptProperties(), rt = props.getProperty('EBAY_RT');
  if (!rt) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return; }
  const r = rowByN_(n), itemId = r ? itemIdOf_(n) : '';
  if (!r || r.status !== 'Виставлено' || !itemId) { notify_('№' + n + ' не виставлено на eBay (немає номера оголошення) — перевиставляти нічого.'); return; }
  const shared = openRowsNotes_().filter(function (x) { return x.n !== n && x.status === 'Виставлено' && listingId_(x.note) === itemId; });
  if (shared.length) {   // 18.10: оголошення з кількістю — спільне з іншими номерами
    notify_('♻️ Оголошення №' + n + ' спільне з №' + shared.map(function (x) { return x.n; }).join(', ') +
            ' (кількість > 1) — перевиставляю лише вручну в eBay, щоб не загубити інші номери.'); return;
  }
  const photos = cleanPhotos_(n);
  if (!photos.length) { notify_('📸 Для №' + n + ' немає фото в боті — надішли з підписом «' + n + '», потім ще раз.'); return; }
  const ed = Object.assign({}, sellEdits_()[n] || {}), lp = JSON.parse(props.getProperty('LISTED_PRICE') || '{}')[n];
  if (!ed.price && lp) ed.price = lp;   // ціна — як зараз на eBay (а не знову розрахована)
  const title = JSON.parse(props.getProperty('SELL_TITLES') || '{}')[n] || r.title;
  const code = sellDispatch_({ mode: 'relist', row: n, title: String(title), cost: r.spent, photos: photos, rt: rt, edits: ed, item_id: itemId });
  notify_(code === 204 ? '♻️ Перевиставляю №' + n + ' — 1–2 хвилини.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
}

/** Трек проданого на eBay → у замовлення eBay (якщо eBay підключено). 31.10 (користувач: «автоматично не надсилати жодних
 *  повідомлень — лише після згоди»; подяка пішла чужому покупцю): подяку GitHub лише пропонує кнопкою «💌» з ніком покупця. */
function shipToEbay_(n, title, t) {
  if (!t || !PropertiesService.getScriptProperties().getProperty('EBAY_RT')) return '';
  const sto = String(ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.sto).getValue() || '');
  if (sto && !/ebay/i.test(sto)) return '';
  const ok = ebayAct_({ action: 'ship', row: n, title: String(title), track: t.num, carrier: t.carrier || 'DHL', item_id: itemIdOf_(n) }) === 204;
  return ok ? '\n⏳ Передаю трек в eBay (подяку покупцю — лише кнопкою, після твого «так»).' : '';
}

/** 10.10: фото квитанції відправки з номером товару → як «відправив N трек». → рядок у підсумок фото. */
function receiptShipped_(n, g) {
  const rc = g.receipt || {}, r = rowByN_(n);
  const t = rc.track ? trackArg_(String(rc.track).replace(/\s+/g, '') + ' ' + (rc.carrier || '')) : null;
  if (!t) return '🧾 Квитанцію бачу, але трек не прочитав — напиши «відправив ' + n + ' трек».';
  if (!r || r.status !== 'Продано') {
    return '🧾 Квитанція з треком ' + t.num + ', але №' + n + ' не позначений проданим — якщо це інший товар: «перенеси фото ' + n + ' N».';
  }
  setEvents_(n, { sent: iso_(new Date()), outTrack: t.num, outCarrier: t.carrier });
  return '🧾 Квитанція: ' + (t.carrier ? t.carrier + ' ' : '') + t.num + ' → «відправлено»' + shipToEbay_(n, r.title, t).replace(/^\n/, ' · ');
}

/** Позитивний відгук покупцю. 31.10: лише кнопкою «⭐ Відгук покупцю» / «відгук N» (раніше — сам після оплати). */
function feedbackToEbay_(n, title) {
  if (!PropertiesService.getScriptProperties().getProperty('EBAY_RT')) return;
  ebayAct_({ action: 'feedback', row: n, title: String(title), item_id: itemIdOf_(n) });
}

/** e|id|send/acc/cnt/dec — питання і пропозиції з листів eBay; p|N|ціна — «⬇️ Знизити» з тижневого звіту. */
function ebayCallback_(cq, chat) {
  const data = String(cq.data || ''), from = cq.message && cq.message.chat ? cq.message.chat.id : '';
  const ex = data.match(/^e\|(\d{1,6})\|(send|acc|cnt|dec|c\d{1,5})$/), pc = data.match(/^p(p?)\|(\d{1,4})\|(\d{1,5})$/);
  const wc = data.match(/^w\|(\d{1,4})\|(\d{1,5})$/), gc = data.match(/^g\|(\d{1,4})$/);
  if (gc) {   // 31.10: «💌 Надіслати подяку» — лише після натискання; один раз на продаж
    tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: '💌 Подяка' });
    if (!chat || String(from) !== String(chat)) return true;
    tgOffice_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: [] }) });
    const n = Number(gc[1]), e = events_()[n] || {}, r = rowByN_(n);
    if (e.thanked) { notify_('💌 №' + n + ': подяку вже надсилали ' + e.thanked + '.'); return true; }
    const code = ebayAct_({ action: 'thanks', row: n, title: String(r ? r.title : ''), item_id: itemIdOf_(n), track: e.outTrack || '',
      carrier: e.outCarrier || '' });
    if (code === 204) setEvents_(n, { thanked: iso_(new Date()) });
    else notify_('⚠️ Не зміг запустити (GitHub ' + code + ').');
    return true;
  }
  if (wc) {   // 18.10: «💌 спостерігачам X €» — спершу підтвердження (прийняту пропозицію скасувати не можна)
    tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: '💌 Пропозиція' });
    if (chat && String(from) === String(chat)) watchersAsk_(Number(wc[1]), Number(wc[2]));
    return true;
  }
  if (!ex && !pc) return false;
  const label = ex ? ({ send: '📨 Надсилаю', acc: '✅ Приймаю', cnt: '🔁 Рахую зустрічну', dec: '✖️ Відхиляю' }[ex[2]] || '🔁 Надсилаю зустрічну')
    : pc[1] ? '⬇️ Знижую' : '⬇️ Ціна';
  tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: label });
  if (!chat || String(from) !== String(chat)) return true;
  if (ex && ex[2] === 'cnt') {   // 19.10: «🔁 Зустрічна» — спершу ціна (показує бот), надсилає лише «✅ Надіслати X €» / «зустрічна X»
    const a = JSON.parse(PropertiesService.getScriptProperties().getProperty('EBAY_ACT') || '{}')[ex[1]];
    if (!a) { notify_('Ця кнопка застаріла — відповідай в eBay.'); return true; }
    PropertiesService.getScriptProperties().setProperty('OFFER_LAST', ex[1]);
    const code = ebayAct_(Object.assign({}, a, { op: 'cntq', act: ex[1] }));
    if (code && code !== 204) notify_('⚠️ Не зміг запустити (GitHub ' + code + ').');
    return true;
  }
  if (ex) {   // відповідь — одна: кнопки з картки прибираємо (посилання лишаємо)
    const kb = ((cq.message.reply_markup || {}).inline_keyboard || [])
      .map(function (row) { return row.filter(function (b) { return !b.callback_data; }); }).filter(function (row) { return row.length; });
    tgOffice_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: kb }) });
    const a = JSON.parse(PropertiesService.getScriptProperties().getProperty('EBAY_ACT') || '{}')[ex[1]];
    if (!a) { notify_('Ця кнопка застаріла — відповідай в eBay.'); return true; }
    const cm = ex[2].match(/^c(\d{1,5})$/);
    const code = ebayAct_(Object.assign({}, a, cm ? { op: 'cnt', counter: Number(cm[1]) } : { op: ex[2] }));
    if (code) notify_(code === 204 ? label + ' в eBay — до 2 хвилин.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
    return true;
  }
  const n = Number(pc[2]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  if (!pc[1]) {   // 19.10: «⬇️ №N → X €» — спершу підтвердження з ціною; інша ціна — «ціна N X» → 🔁
    notify_('⬇️ Знизити ціну №' + n + ' на eBay до <b>' + pc[3] + ' €</b>? Пороги пропозицій перерахуються.\n' +
            'Інша ціна — напиши <code>ціна ' + n + ' ' + pc[3] + '</code> (зміни число) → «🔁 Оновити».',
            { inline_keyboard: [[{ text: '✅ Так, ' + pc[3] + ' €', callback_data: 'pp|' + n + '|' + pc[3] }]] }, 'HTML');
    return true;
  }
  const code = ebayAct_({ action: 'revise', row: n, title: r.title, price: Number(pc[3]), item_id: itemIdOf_(n) });
  if (code) notify_(code === 204 ? '⬇️ Знижую ціну №' + n + ' до ' + pc[3] + ' € на eBay — до 2 хвилин.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
  return true;
}

/** 19.10: «зустрічна 170» — своя ціна зустрічної на останню пропозицію, для якої натиснуто «🔁 Зустрічна». */
function counterCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?зустрічна\s+(\d{1,5})(?:\s*€)?$/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties(), id = props.getProperty('OFFER_LAST');
  const a = id ? JSON.parse(props.getProperty('EBAY_ACT') || '{}')[id] : null;
  if (!a) { notify_('Спершу натисни «🔁 Зустрічна» під пропозицією покупця — тоді «зустрічна 170».'); return true; }
  const code = ebayAct_(Object.assign({}, a, { op: 'cnt', counter: Number(m[1]) }));
  if (code) notify_(code === 204 ? '🔁 Надсилаю зустрічну ' + m[1] + ' € — до 2 хвилин.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
  return true;
}

/** 18.10: пропозиція спостерігачам — підтвердження з ціною й тим, за скільки куплено. */
function watchersAsk_(n, price) {
  const r = rowByN_(n);
  if (!r || !itemIdOf_(n)) { notify_('№' + n + ' не на eBay (немає номера оголошення).'); return; }
  const props = PropertiesService.getScriptProperties(), pend = JSON.parse(props.getProperty('OFFER_PENDING') || '{}');
  pend[n] = price;
  props.setProperty('OFFER_PENDING', JSON.stringify(pend));
  notify_('💌 Надіслати всім зацікавленим у №' + n + ' пропозицію <b>' + price + ' €</b>?' + (r.spent ? ' (куплено за ' + r.spent + ' €)' : '') +
          '\nДіє 48 год. Якщо приймуть — це продаж за ' + price + ' €, скасувати не можна.',
          { inline_keyboard: [[{ text: '✅ Так, надіслати ' + price + ' €', callback_data: 'c|так-спостер|' + n }]] }, 'HTML');
}

/** Кнопки під листом eBay: питання → «📨 Надіслати відповідь»; пропозиція покупця → прийняти / зустрічна / відхилити. */
function ebayMailButtons_(g, markup) {
  if (!PropertiesService.getScriptProperties().getProperty('EBAY_RT') || g.role === 'buyer') return markup;
  let rows = [];
  if ((g.kind === 'question' || g.kind === 'message') && g.reply_de) {
    rows = [[{ text: '📨 Надіслати відповідь (як вище)', callback_data: 'e|' + actPut_({ action: 'answer', text: String(g.reply_de).slice(0, 1500),
      question: String(g.message || '').slice(0, 400), title: String(g.item || '').slice(0, 120) }) + '|send' }]];
  } else if ((g.kind === 'offer' || g.kind === 'counter') && Number(g.amount) > 0) {
    const id = actPut_({ action: 'offer', amount: Number(g.amount), title: String(g.item || '').slice(0, 120) });
    rows = [[{ text: '✅ Прийняти ' + Number(g.amount).toFixed(0) + ' €', callback_data: 'e|' + id + '|acc' },
             { text: '🔁 Зустрічна', callback_data: 'e|' + id + '|cnt' }, { text: '✖️ Відхилити', callback_data: 'e|' + id + '|dec' }]];
  }
  if (!rows.length) return markup;
  return { inline_keyboard: rows.concat((markup || {}).inline_keyboard || []) };
}

// ------------------------------------------------------------------ «📦 Де посилки» (12.10)
// Посилки до нас (куплене, ще не отримане) і від нас (продане, відправлене; доставлене — ще 3 дні) → GitHub (sell.yml,
// режим parcels: eBay GetOrders + живий статус DHL) → одне повідомлення: де посилка, коли очікується, чи дійшла.
const PARCELS_BTN = { text: '📦 Де посилки', callback_data: 'c|посилки|0' };

function parcelsData_() {
  const ev = events_(), today = iso_(new Date()), rows = ledgerRows_();
  let links = [];   // 16.10: посилання на оголошення — для головного фото посилки (не вийшло — посилки й без фото)
  try { if (rows.length) links = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.link, rows[rows.length - 1].n, 1).getValues(); }
  catch (e) { console.log('посилання: ' + e); }
  let notes = [];
  try { if (rows.length) notes = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.note, rows[rows.length - 1].n, 1).getValues(); }
  catch (e) { console.log('нотатки: ' + e); }
  const orders = orderRows_();
  const incoming = rows.filter(function (r) { return ['Оплачено', 'В дорозі'].indexOf(r.status) >= 0; }).map(function (r) {
    const e = ev[r.n] || {};
    return { n: r.n, title: r.title, src: r.src, id: r.id, track: e.track || '', carrier: e.carrier || '', date: r.date,
      link: String((links[r.n - 1] || [''])[0] || '') };
  });
  const outgoing = rows.filter(function (r) {
    const e = ev[r.n] || {};
    return r.status === 'Продано' && e.sent && !e.handed && (!e.outDelivered || days_(e.outDelivered, today) <= 3);
  }).map(function (r) {
    const e = ev[r.n] || {};
    // 06.11: точні ознаки замовлення (parcels._match_out) — за назвою №4 брав доставку чужого Corsair LPX
    const order = Object.keys(orders).filter(function (o) { return orders[o] && orders[o][0] === r.n; }).pop() || '';
    return { n: r.n, title: r.title, src: r.src, id: r.id, track: e.outTrack || '', carrier: e.outCarrier || '', delivered: e.outDelivered || '',
      order: order, listing: listingId_((notes[r.n - 1] || [''])[0]) };
  });
  return { incoming: incoming, outgoing: outgoing };
}

/** 13.10: події з GitHub (17TRACK / DHL / eBay) → як листи перевізників: статус «Отримано» і одне сповіщення. */
function parcelEvents_(list) {
  const rows = ledgerRows_();
  list.forEach(function (x) {
    const n = Number(x.n), r = rows.filter(function (y) { return y.n === n; })[0];
    if (!r || ['delivered', 'ready'].indexOf(x.kind) < 0) return;
    const date = /^\d{4}-\d\d-\d\d$/.test(String(x.date)) ? new Date(x.date + 'T12:00:00') : new Date();
    if (x.dir === 'out') { if (r.status === 'Продано') outParcel_(n, x.kind, date); }
    else if (['Оплачено', 'В дорозі'].indexOf(r.status) >= 0) inParcel_(n, x.kind, date);
  });
}

/** 13.10: сповіщення без кнопки — раз на 3 години (8–21 за Берліном) і лише коли щось у дорозі. */
function parcelsWatch_() {
  const props = PropertiesService.getScriptProperties(), now = Date.now();
  const h = Number(new Date().toLocaleString('en-GB', { timeZone: 'Europe/Berlin', hour: '2-digit', hour12: false }));
  if (!(h >= 8 && h <= 21) || now - Number(props.getProperty('PARCELS_WATCH_AT') || 0) < 3 * 3600 * 1000) return false;
  const d = parcelsData_();
  d.incoming = d.incoming.filter(function (r) { return r.track || /ebay/i.test(String(r.src || '')); });
  d.outgoing = d.outgoing.filter(function (r) { return !r.delivered; });
  if (!d.incoming.length && !d.outgoing.length) return false;
  props.setProperty('PARCELS_WATCH_AT', String(now));
  return sellDispatch_(Object.assign({ mode: 'parcels', watch: true, rt: props.getProperty('EBAY_RT') || '' }, d)) === 204;
}

/** 18.10 (аудит): у GitHub — лише номер оголошення eBay з нотаток (Python більше нічого з них не бере); повні нотатки
 *  з часом ростуть, а вхідні дані запуску GitHub обмежені (~65 000 символів — інакше «GitHub 422»). */
function rowsForGithub_(rows) {
  const ev = events_();   // 26.10: ka — оголошення KA (для перевірки оголошень, research/audit.py)
  return rows.map(function (r) { const id = listingId_(r.note); return { n: r.n, title: r.title, status: r.status, note: id ? '(eBay ' + id + ')' : '', spent: r.spent,
    ka: (ev[r.n] || {}).ka || '' }; });
}

/** Відкриті рядки (не продані / не повернені) з нотатками — для зіставлення з лотами eBay. */
function openRowsNotes_() {
  const rows = ledgerRows_().filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; });
  if (!rows.length) return [];
  const notes = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.note, rows[rows.length - 1].n, 1).getValues();
  return rows.map(function (r) { return { n: r.n, title: r.title, status: r.status, note: String((notes[r.n - 1] || [''])[0] || ''), spent: r.spent }; });
}

/** 17.10 (користувач: «бот сам відслідковує зміни в оголошеннях і заносить в облік»): раз на 3 години (8–21) — активні лоти
 *  eBay → облік (нове оголошення, зміна ціни, завершене). KA — без API, лише вручну. */
/** 31.10: ключ підпису eBay (research/ebay_sign.py) для запиту звірки — або null (GitHub створить і пришле). */
function signKey_() {
  try { return JSON.parse(PropertiesService.getScriptProperties().getProperty('EBAY_SIGN') || 'null'); } catch (e) { return null; }
}

function recentEbaySale_(days) {
  const from = dayNum_(iso_(new Date())) - days;
  return ledgerRows_().some(function (r) { return r.status === 'Продано' && r.sdate && dayNum_(r.sdate) >= from; });
}

function listingsWatch_() {
  const props = PropertiesService.getScriptProperties(), now = Date.now(), rt = props.getProperty('EBAY_RT');
  const h = Number(new Date().toLocaleString('en-GB', { timeZone: 'Europe/Berlin', hour: '2-digit', hour12: false }));
  if (!rt || !(h >= 8 && h <= 21) || now - Number(props.getProperty('LISTINGS_WATCH_AT') || 0) < 3 * 3600 * 1000) return false;
  const rows = openRowsNotes_();
  // 31.12: усе продано — звірка однаково потрібна (етикетка, реклама, трек, скасування останніх продажів)
  if (!rows.length && !recentEbaySale_(21)) return false;
  props.setProperty('LISTINGS_WATCH_AT', String(now));
  // 19.10: раз на добу (після 10:00) — ще й ціни наших лотів проти конкурентів
  const day = iso_(new Date()), market = h >= 10 && props.getProperty('MARKET_CHECK_DAY') !== day;
  if (market) props.setProperty('MARKET_CHECK_DAY', day);
  return sellDispatch_({ mode: 'sync', rt: rt, rows: rowsForGithub_(rows), market: market ? 1 : 0, sign: signKey_() }) === 204;
}

/** Зміни з eBay → облік: lots — відомі рядки (записати «Виставлено» / нову ціну), ask — спитати кнопками, ended — повідомити. */
function syncApply_(d) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  const prices = JSON.parse(props.getProperty('LISTED_PRICE') || '{}'), asked = JSON.parse(props.getProperty('SYNC_ASKED') || '{}');
  const out = [];
  // 03.11: продажі й скасування з eBay — раніше за все (відправки й витрати нижче — вже за рядком замовлення)
  const soldNow = salesFromEbay_(d.sales || []);
  cancelledFromEbay_(d.cancelled || [], out);
  soldActive_(d.sold_active || [], asked);
  const rows = openRowsNotes_();
  (d.lots || []).forEach(function (x) {
    const r = rows.filter(function (y) { return y.n === Number(x.n); })[0];
    if (!r || !x.id) return;
    if (x.title) rememberListTitle_(r.n, x.title);   // 31.10: у повідомленнях — назва нашого оголошення
    const price = Number(x.price) || 0, nice = price ? (Math.round(price * 100) / 100) : 0;
    if (r.status !== 'Виставлено' || listingId_(r.note) !== String(x.id)) {
      listedCommand_({ text: 'виставив ' + r.n + (nice ? ' ' + nice : ''), chat: { id: chat }, _auto: true }, String(x.id));
      if (nice) prices[r.n] = nice;
      out.push('🏷 №' + r.n + ' ' + h_(String(r.title).slice(0, 40).trim()) + ' — бачу на eBay' + (nice ? ' за ' + nice + ' €' : '') +
               (x.twin_of ? ' (друга штука лота №' + x.twin_of + ', його продано)' : '') + ', записав');   // 31.10: лот на 2 штуки
    } else if (nice && prices[r.n] && Math.abs(prices[r.n] - nice) >= 0.5) {
      const sh = ledger_().getSheetByName('Угоди'), row = r.n + LEDGER_FIRST - 1;
      sh.getRange(row, COL.note).setValue(r.note + '; ціна на eBay → ' + nice + ' € ' + Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM'));
      out.push('✏️ №' + r.n + ': ціна на eBay ' + prices[r.n] + ' → ' + nice + ' €, записав');
      prices[r.n] = nice;
    } else if (nice && !prices[r.n]) prices[r.n] = nice;   // перший раз — лише запам'ятати
  });
  (d.ended || []).forEach(function (x) {
    const k = 'E' + x.n + ':' + x.id;
    // 03.11: щойно записаний продаж або той самий рядок уже з новим (перевиставленим) лотом — не «більше не активне»
    if (asked[k] || soldNow[x.n] || (d.lots || []).some(function (l) { return Number(l.n) === Number(x.n); })) return;
    asked[k] = 1;
    out.push('⏹ №' + x.n + ': оголошення на eBay більше не активне. Продав — запишу сам за даними eBay (до 3 год); виставиш знову — бот побачить сам.');
  });
  props.setProperty('LISTED_PRICE', JSON.stringify(prices));
  shippedFromEbay_(d.shipped || [], out);
  kaLinks_(d.ka_links || [], out);
  feesFromEbay_(d.fees || [], out);
  if (d.tidy && !props.getProperty('TIDY_SHOWN')) {   // 31.10: повідомлення eBay розкладено по папках — сказати один раз
    props.setProperty('TIDY_SHOWN', '1');
    const names = { ebay: 'eBay', sold: 'Verkauft – erledigt', bought: 'Gekauft – erledigt', other: 'Sonstiges' };
    out.push('📬 Розклав повідомлення eBay по папках: ' + Object.keys(d.tidy).map(function (k) { return '«' + names[k] + '» ' + d.tidy[k]; }).join(' · ') +
             '. У «Posteingang» — лише активні покупці, продавці й неоплачені покупки; решта — у «Ordner» зліва. Далі — тихо, раз на 3 год.');
  }
  if (d.fees_auth && !props.getProperty('FIN_AUTH_ASKED')) {   // 31.10: старий дозвіл eBay — без фінансового звіту
    props.setProperty('FIN_AUTH_ASKED', '1');
    out.push('🔑 Щоб у таблицю йшли фактичні витрати eBay (етикетка, реклама) по кожному продажу, один раз підключи eBay ' +
             'заново: напиши «ebay вхід». Решта працює як було.');
  }
  if (out.length) notify_(out.join('\n'), null, 'HTML');
  marketTips_(d.market || [], rows);
  const audited = auditReport_(d.audit, !!d.manual);
  if (!out.length && d.manual && !(d.ask || []).length) notify_('✅ Звірив з eBay: активних лотів ' + (d.count || 0) + ' — таблиця збігається, нічого не міняв.' +
    (audited === 0 ? '\n🔎 Оголошення eBay і KA перевірив — назва, номер, частота, обсяг, опис і доставка збігаються.' : ''));
  const lots = JSON.parse(props.getProperty('SYNC_LOTS') || '{}');
  (d.ask || []).forEach(function (a) {
    if (!a.id || asked[a.id] || !(a.cands || []).length) return;
    asked[a.id] = 1;
    lots[a.id] = { price: a.price || 0 };
    const kb = (a.cands || []).slice(0, 4).map(function (n) {
      const r = rows.filter(function (y) { return y.n === Number(n); })[0];
      return [{ text: '№' + n + (r ? ' ' + String(r.title).slice(0, 28).trim() : ''), callback_data: 'L|' + a.id + '|' + n }];
    });
    kb.push([{ text: 'Ні, не з обліку', callback_data: 'L|' + a.id + '|0' }]);
    notify_('🏷 Нове оголошення на eBay: «' + h_(a.title) + '»' + (a.price ? ' — ' + a.price + ' €' : '') + '.\nЦе який номер з обліку?',
            { inline_keyboard: kb }, 'HTML');
  });
  props.setProperty('SYNC_ASKED', JSON.stringify(capKeys_(asked, 200)));
  props.setProperty('SYNC_LOTS', JSON.stringify(capKeys_(lots, 50)));
}

/** 26.10 (користувач: «бот сам перевіряв, чи все збігається з фактичними даними планки, і писав одразу; і KA так само»):
 *  розбіжності в оголошеннях (research/audit.py) — раз на кожну нову; виправлене зникає саме. manual («звірити») — усі.
 *  → скільки оголошень з розбіжностями (undefined — перевірки не було). */
function auditReport_(list, manual) {
  if (!list) return undefined;
  const props = PropertiesService.getScriptProperties(), seen = JSON.parse(props.getProperty('AUDIT_SEEN') || '{}'), now = {};
  const fresh = list.filter(function (a) {
    const k = a.where + ':' + a.id;
    now[k] = a.key;
    return manual || seen[k] !== a.key;
  });
  props.setProperty('AUDIT_SEEN', JSON.stringify(now));   // виправлене (немає в списку) — забуваємо
  if (fresh.length) {
    notify_('🔎 <b>Перевірка оголошень</b> — не збігається:\n\n' + fresh.map(function (a) {
      return (a.n ? '№' + a.n + ' ' : '') + a.where + ' «' + h_(a.title) + '»\n<blockquote>' +
        a.issues.map(function (s) { return '• ' + h_(s); }).join('\n') + '</blockquote>';
    }).join('\n') + '\nВиправ в оголошенні (eBay — «✏️» / «🔁» у «продати N» або «Bearbeiten»; KA — «Bearbeiten»).',
    { inline_keyboard: fresh.slice(0, 6).map(function (a) {
      return [{ text: '🔗 ' + (a.n ? '№' + a.n + ' ' : '') + a.where, url: a.url }]; }) }, 'HTML');
  }
  return list.length;
}

/** 31.10 (користувач: «фактичні мінуси в таблиці робимо»): етикетка й комісії eBay (реклама Basis з ПДВ) по кожному
 *  замовленню (research/finances.py) → «Моя пересилка покупцю» і «Комісія eBay» проданого рядка; прибуток таблиця рахує
 *  сама. Рядок — за SKU «ledger-N» або номером оголошення в нотатках; лот на кілька штук — кожне замовлення свій рядок
 *  (FEES_ORDER: замовлення → №). Повідомлення — лише коли суми нові / змінились. */
function feesText_(fees, ads) {   // 31.12 (користувач: «бот не розрізняє комісію eBay від реклами»)
  if (!fees) return '';
  const e = function (x) { return x.toFixed(2).replace('.', ',') + ' €'; };
  if (ads == null) return 'реклама / комісія ' + e(fees);
  const rest = Math.round((fees - ads) * 100) / 100;
  return [ads ? 'реклама ' + e(ads) : '', rest > 0.01 ? '⚠️ комісія з продажу ' + e(rest) + ' (бот рахує без неї — скажи Claude)' : '']
    .filter(Boolean).join(' · ');
}
function feesFromEbay_(list, out) {
  if (!list.length) return;
  const props = PropertiesService.getScriptProperties(), done = JSON.parse(props.getProperty('FEES_ORDER') || '{}');
  const rows = ledgerRows_().filter(function (r) { return r.status === 'Продано'; });
  if (!rows.length) return;
  const sh = ledger_().getSheetByName('Угоди');
  const notes = sh.getRange(LEDGER_FIRST, COL.note, rows[rows.length - 1].n, 1).getValues();
  const taken = {}, map = orderRows_();
  Object.keys(done).forEach(function (o) { taken[done[o][0]] = o; });
  list.forEach(function (x) {
    const prev = done[x.order_id], m = map[x.order_id];
    if (m && !m[0]) return;   // 03.11: скасоване замовлення — витрат на рядок немає
    let r = m ? rows.filter(function (y) { return y.n === m[0]; })[0] : prev ? rows.filter(function (y) { return y.n === prev[0]; })[0] : null;
    if (!r && !m) {
      const sku = (String(x.sku || '').match(/^ledger-(\d{1,4})$/) || [])[1];
      const cands = rows.filter(function (y) {
        return !taken[y.n] && ((sku && y.n === Number(sku)) || (x.item_id && String((notes[y.n - 1] || [''])[0]).indexOf(String(x.item_id)) >= 0));
      });
      r = cands.filter(function (y) { return sku && y.n === Number(sku); })[0] || cands[cands.length - 1];
    }
    if (!r) return;
    const label = Math.round((Number(x.label) || 0) * 100) / 100, fees = Math.round((Number(x.fees) || 0) * 100) / 100;
    const ads = x.ads == null ? null : Math.round((Number(x.ads) || 0) * 100) / 100;
    if (prev && prev[0] === r.n && prev[1] === label && prev[2] === fees) return;
    const row = r.n + LEDGER_FIRST - 1;
    if (label) sh.getRange(row, COL.sship).setValue(label);
    if (fees && !sh.getRange(row, COL.comm).getFormula()) sh.getRange(row, COL.comm).setValue(fees);
    done[x.order_id] = [r.n, label, fees, ads];
    taken[r.n] = x.order_id;
    const profit = num_(sh.getRange(row, COL.profit).getValue());
    out.push('🧾 №' + r.n + ' ' + h_(String(listTitle_(r.n, r.title)).slice(0, 34).trim()) + ': фактично eBay — ' +
             [label ? 'етикетка ' + label.toFixed(2).replace('.', ',') + ' €' : '', feesText_(fees, ads)]
               .filter(Boolean).join(' · ') + ', записав' + (profit != null ? ' → прибуток ' + (profit >= 0 ? '+' : '') + profit.toFixed(2).replace('.', ',') + ' €' : ''));
  });
  props.setProperty('FEES_ORDER', JSON.stringify(capKeys_(done, 300)));
}

/** 31.10 (користувач: «при продажі навіщо мені назва, з якою я купував? у ТГ — назва нашого оголошення на eBay, у таблиці
 *  теж має бути»): назва нашого оголошення eBay для №N (зі звірки й листа про продаж); у нотатки рядка — один раз. */
function listTitle_(n, fallback) {
  const t = JSON.parse(PropertiesService.getScriptProperties().getProperty('LIST_TITLES') || '{}')[n];
  return t || fallback || '';
}
function rememberListTitle_(n, title) {
  title = String(title || '').replace(/\s+/g, ' ').trim().slice(0, 80);
  if (!n || !title) return;
  const props = PropertiesService.getScriptProperties(), m = JSON.parse(props.getProperty('LIST_TITLES') || '{}');
  if (m[n] === title) return;
  m[n] = title;
  props.setProperty('LIST_TITLES', JSON.stringify(capKeys_(m, 300)));
  try {
    const sh = ledger_().getSheetByName('Угоди'), row = Number(n) + LEDGER_FIRST - 1;
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    if (note.indexOf(title) < 0) sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'на eBay: «' + title + '»');
  } catch (e) { console.log('назва оголошення в нотатки: ' + e); }
}

/** 31.10: «відгук N» (кнопка «⭐ Відгук покупцю» під продажем) — позитивний відгук, лише за згодою. */
function feedbackCommand_(t) {
  const m = t.match(/^\/?відгук\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), r = rowByN_(n);
  if (!r || r.status !== 'Продано') { notify_('№' + n + ' не «Продано» — відгук ставлять лише покупцю.'); return true; }
  if (!PropertiesService.getScriptProperties().getProperty('EBAY_RT')) { notify_('🔑 eBay не підключено — «ebay вхід».'); return true; }
  feedbackToEbay_(n, r.title);
  notify_('⭐ Ставлю позитивний відгук покупцю №' + n + ' — до 2 хвилин.');
  return true;
}

/** 31.10: «продано N» (кнопка «💰 Це №N» під «не впевнений, який номер») — записати продаж з листа на рядок N. */
function pendingSaleCommand_(t) {
  const m = t.match(/^\/?продано\s+(\d{1,4})$/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties(), pend = JSON.parse(props.getProperty('SALE_PENDING') || '{}').last;
  const n = Number(m[1]), r = rowByN_(n);
  if (!pend || !r) { notify_('Немає продажу, який чекає номера, або немає №' + n + '.'); return true; }
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1, was = r.status;
  snapshot_(n, was);
  sh.getRange(row, COL.sdate).setValue(new Date(pend.date));
  sh.getRange(row, COL.sto).setValue(pend.src);
  if (pend.price != null) sh.getRange(row, COL.sprice).setValue(pend.price);
  saleFee_(sh, row, pend.src || 'eBay');
  sh.getRange(row, COL.status).setValue('Продано');
  props.setProperty('SALE_PENDING', '{}');
  notify_('💰 Записав продаж на №' + n + ' «' + h_(r.title) + '»' + (pend.price ? ' — ' + pend.price + ' €' : '') +
          '.\n📮 Відправ, потім «відправив ' + n + ' трек».', btns_([['відправив', n]]), 'HTML');
  try { soldElsewhere_(n, pend.src, true, was === 'Виставлено'); } catch (e) { console.log('зняти: ' + e); }
  return true;
}

/** 31.10 (продаж №5 записався на №4): «перенести продаж 4 5» — дата, де, ціна, пересилка, комісія й трек з A на B; A —
 *  назад у «Виставлено» (є номер eBay) або «Перевірено». */
function moveSaleCommand_(t) {
  const m = t.match(/^\/?перенес(?:ти|и)\s+продаж\s+(\d{1,4})\s+(?:на\s+)?(\d{1,4})$/i);
  if (!m) return false;
  const a = Number(m[1]), b = Number(m[2]), ra = rowByN_(a), rb = rowByN_(b);
  if (!ra || !rb || a === b) { notify_('Напиши так: «перенести продаж 4 5» — з якого номера на який.'); return true; }
  if (ra.status !== 'Продано') { notify_('№' + a + ' не «Продано» (статус «' + ra.status + '») — нічого переносити.'); return true; }
  const sh = ledger_().getSheetByName('Угоди'), rowA = a + LEDGER_FIRST - 1, rowB = b + LEDGER_FIRST - 1;
  [COL.sdate, COL.sto, COL.sprice, COL.sship, COL.comm].forEach(function (c) {
    const v = sh.getRange(rowA, c).getValue();
    if (v !== '' && v != null && !(c === COL.comm && sh.getRange(rowA, c).getFormula())) sh.getRange(rowB, c).setValue(v);
    if (!(c === COL.comm && sh.getRange(rowA, c).getFormula())) sh.getRange(rowA, c).setValue('');
  });
  saleFee_(sh, rowB, sh.getRange(rowB, COL.sto).getValue() || 'eBay');
  const note = String(sh.getRange(rowA, COL.note).getValue() || '');
  snapshot_(b, rb.status);
  sh.getRange(rowA, COL.status).setValue(listingId_(note) ? 'Виставлено' : 'Перевірено');
  sh.getRange(rowB, COL.status).setValue('Продано');
  const out = {};
  updEvent_(a, function (e) {
    ['sent', 'outTrack', 'outCarrier', 'outDelivered'].forEach(function (k) { if (e[k] !== undefined) { out[k] = e[k]; delete e[k]; } });
    return e;
  });
  if (Object.keys(out).length) setEvents_(b, out);
  notify_('↔️ Продаж перенесено: №' + a + ' → №' + b + ' «' + h_(rb.title) + '». №' + a + ' знову «' +
          (listingId_(note) ? 'Виставлено' : 'Перевірено') + '»' + (out.outTrack ? '; трек ' + h_(out.outTrack) + ' тепер у №' + b : '') + '.', null, 'HTML');
  return true;
}

/** 26.10: оголошення KA, якого бот не знав (виставив без «виставив N ka …»), — за назвою знайшов рядок обліку: записав,
 *  щоб продаж на одному майданчику знімав товар з іншого. */
function kaLinks_(links, out) {
  links.forEach(function (x) {
    const e = events_()[x.n] || {};
    if (e.ka) return;
    setEvents_(x.n, { ka: String(x.id) });
    out.push('🔗 №' + x.n + ' — бачу на Kleinanzeigen (оголошення ' + h_(x.id) + '), записав');
  });
}

// ------------------------------------------------------------------ продажі з eBay без листа (03.11)
// Користувач: «продаж на eBay не записався» — лист eBay не дійшов (пошту блокували 02–03.11). Звірка (раз на 3 год) і так бере
// з eBay замовлення (GetOrders) — тепер записує продаж сама, якщо рядок ще не «Продано». ORDER_ROW — яке замовлення який
// рядок: у лота на 2 штуки (№5 і №6, SKU ledger-5) обидва замовлення з тим самим номером оголошення, тож трек, етикетка й
// реклама кожного — свого рядка. [0, …] — скасоване замовлення.
const SALES_FROM = '2026-11-02';   // давніші продажі вже записані з листів — їх не чіпаємо
function orderRows_() { return JSON.parse(PropertiesService.getScriptProperties().getProperty('ORDER_ROW') || '{}'); }
function dayNum_(s) { return Math.round(new Date(String(s).slice(0, 10) + 'T00:00:00Z').getTime() / 86400e3); }

/** Номер рядка, якщо звірка з eBay уже записала продаж цього оголошення в ці ±2 дні (лист прийшов пізніше). */
function syncedSale_(ids, date) {
  const map = orderRows_(), want = ids.filter(Boolean).map(String), d = dayNum_(iso_(date || new Date()));
  const hit = Object.keys(map).filter(function (o) {
    const m = map[o];
    return m && m[0] && m[3] === 'sync' && want.indexOf(String(m[2] || '')) >= 0 && Math.abs(dayNum_(m[1]) - d) <= 2;
  })[0];
  return hit ? map[hit][0] : 0;
}

/** 03.11: лист про продаж, уже записаний: замовлення знає звірка (ORDER_ROW), або оголошення з листа — лише в проданих
 *  рядках (жодного відкритого з ним) → номер рядка (-1 — скасоване замовлення), інакше 0. */
function knownSale_(p) {
  const m = p.order ? orderRows_()[p.order] : null;
  if (m) return m[0] || -1;
  const ids = [p.id].concat(p.ids || []).filter(Boolean).map(String);
  if (!ids.length) return 0;
  const all = ledgerRows_();
  if (!all.length) return 0;
  const notes = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.note, all[all.length - 1].n, 1).getValues();
  const withId = all.filter(function (r) {
    const note = String((notes[r.n - 1] || [''])[0] || '');
    return ids.some(function (id) { return note.indexOf(id) >= 0; });
  });
  if (!withId.length || withId.some(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; })) return 0;
  const sold = withId.filter(function (r) { return r.status === 'Продано'; });
  return sold.length ? sold[sold.length - 1].n : 0;
}

// ------------------------------------------------------------------ запасна пошта → Apps Script (03.11)
// Друге блокування Google вимкне й цей проєкт. Запасний план — старий проєкт на основному акаунті, а пошта не з його Gmail
// (там особиста пошта користувача!), а з запасної скриньки: GitHub (research/backup_mail.py, коло eBay-сторожа) пересилає
// сюди зашифровано листи eBay / KA / PayPal / перевізників, адресовані боту. Вони лежать у кеші (6 год) і ДОДАЮТЬСЯ до пошуку
// кожного обробника (mailSearch_) — той самий розбір, що й для Gmail. «Властивості скрипту» MAIL_SOURCE = relay — Gmail цього
// акаунта не читаємо взагалі. Без пересланих листів і без MAIL_SOURCE — рівно як було.
function relayWords_(words) { return new RegExp('(^|[^a-zäöüß0-9])(' + words + ')(?=$|[^a-zäöüß0-9])', 'i'); }
const RELAY_KINDS = {   // ті самі умови, що в запитах Gmail (LEDGER_QUERY, CARRIER_QUERY, EBAY_MAIL_QUERY, KA_MSG_QUERY, WD_KA_QUERY)
  ledger: function (m) {
    return /ebay|kleinanzeigen|paypal/i.test(m.from) && !relayWords_('suchauftrag|neue anzeigen').test(m.subject) &&
      relayWords_('bestellbestätigung|bestellung|gekauft|verkauft|versandt|versendet|verschickt|unterwegs|zugestellt|geliefert|' +
        'storniert|abgebrochen|erstattet|rückerstattung|gewonnen|bestätigt|zahlung|authorized|autorisiert|payment').test(m.subject);
  },
  carrier: function (m) {
    return /dhl\.de|dhl\.com|deutschepost\.de|myhermes\.de|hermesworld\.com|hermes-europe\.de|dpd\.de|dpd\.com|gls-pakete\.de|gls-group\.eu|gls-group\.com|ups\.com/i.test(m.from);
  },
  ebaymail: function (m) {
    return /ebay/i.test(m.from) && !relayWords_('bestellbestätigung').test(m.subject) &&
      relayWords_('frage|nachricht|preisvorschlag|gegenangebot|rückgabe|zurückgeben|rücksendung|fall|anfrage|auszahlung|garantie|' +
        'nicht erhalten|versandetikett').test(m.subject);
  },
  kamsg: function (m) {
    return /kleinanzeigen/i.test(m.from) && relayWords_('nachricht|antwort|anfrage|geschrieben|schrieb|preisvorschlag').test(m.subject) &&
      !relayWords_('gekauft|verkauft|bestellung|zahlung|versand|suchauftrag').test(m.subject);
  },
  ka: function (m) {
    return /noreply@kleinanzeigen\.de/i.test(m.from) && !relayWords_('nachricht|antwort|anfrage|geschrieben|schrieb').test(m.subject);
  }
};

function gmailOff_() { return PropertiesService.getScriptProperties().getProperty('MAIL_SOURCE') === 'relay'; }

/** Пошук листів для обробника: Gmail (як було) + переслані з запасної скриньки (kind — умова з RELAY_KINDS, sinceMs — як
 *  newer_than / after у запиті). Пересланих немає — той самий масив, що від GmailApp.search. */
function mailSearch_(query, start, max, kind, sinceMs) {
  const own = gmailOff_() ? [] : GmailApp.search(query, start, max);
  let relay = [];
  try { relay = relayThreads_(kind, sinceMs); } catch (e) { console.log('запасна пошта: ' + e); }
  return relay.length ? own.concat(relay) : own;
}

/** {kind: 'mail', mails: [{id, from, to, subject, date, text, html}]} → у кеш (6 год), індекс — у властивостях. */
function relayStore_(mails) {
  const props = PropertiesService.getScriptProperties(), cache = CacheService.getScriptCache();
  const idx = JSON.parse(props.getProperty('RELAY_IDX') || '[]');
  let seq = Number(props.getProperty('RELAY_SEQ') || 0), n = 0;
  (mails || []).forEach(function (x) {
    if (!x || !x.id || idx.some(function (e) { return e.id === String(x.id); })) return;
    const m = { id: String(x.id), from: String(x.from || ''), to: String(x.to || ''), subject: String(x.subject || ''),
      date: String(x.date || new Date().toISOString()), text: String(x.text || '').slice(0, 30000), html: String(x.html || '').slice(0, 60000) };
    const k = 'RLY_' + (++seq);
    try { cache.put(k, JSON.stringify(m), 21600); } catch (e) {   // > 100 КБ — без HTML (розбір бере текст)
      m.html = '';
      cache.put(k, JSON.stringify(m), 21600);
    }
    idx.push({ id: m.id, k: k, d: m.date });
    n++;
  });
  props.setProperty('RELAY_IDX', JSON.stringify(idx.slice(-150)));
  props.setProperty('RELAY_SEQ', String(seq));
  if (n) props.setProperty('RELAY_AT', String(Date.now()));
  return { relay: n };
}

/** Переслані листи (новіші — першими) як «розмови» Gmail: getMessages / getLastMessageDate; «в кошик» — більше не бачимо. */
function relayThreads_(kind, sinceMs) {
  if (typeof CacheService === 'undefined') return [];
  const props = PropertiesService.getScriptProperties(), idx = JSON.parse(props.getProperty('RELAY_IDX') || '[]');
  if (!idx.length) return [];
  const trashed = JSON.parse(props.getProperty('RELAY_TRASH') || '[]'), pred = RELAY_KINDS[kind];
  const live = idx.filter(function (e) { return trashed.indexOf(e.id) < 0 && (!sinceMs || new Date(e.d).getTime() >= sinceMs); });
  if (!live.length) return [];
  const got = CacheService.getScriptCache().getAll(live.map(function (e) { return e.k; })) || {};
  return live.map(function (e) { return got[e.k] ? JSON.parse(got[e.k]) : null; })
    .filter(function (m) { return m && (!pred || pred(m)); })
    .sort(function (a, b) { return new Date(b.date) - new Date(a.date); })
    .map(relayThread_);
}

function relayThread_(m) {
  const d = new Date(m.date), text = m.text || String(m.html || '').replace(/<[^>]+>/g, ' ');
  const msg = { getId: function () { return 'relay:' + m.id; }, getFrom: function () { return m.from; }, getTo: function () { return m.to; },
    getSubject: function () { return m.subject; }, getDate: function () { return d; }, getPlainBody: function () { return text; },
    getBody: function () { return m.html || m.text; }, getAttachments: function () { return []; } };
  return { relay: true, getMessages: function () { return [msg]; }, getLastMessageDate: function () { return d; },
    getFirstMessageSubject: function () { return m.subject; }, addLabel: function () { return this; },
    moveToTrash: function () {
      const props = PropertiesService.getScriptProperties(), t = JSON.parse(props.getProperty('RELAY_TRASH') || '[]');
      if (t.indexOf(m.id) < 0) t.push(m.id);
      props.setProperty('RELAY_TRASH', JSON.stringify(t.slice(-150)));
      return this;
    } };
}

/** 17.12: особисті шини, записані як №13, — прибрати з обліку (раз). Формули рядка лишаються: без назви вони порожні. */
function fix1217_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('FIX1217') || !props.getProperty('LEDGER_ID')) return;
  const r = rowByN_(13);
  if (r && /^MINERVA Ganzjahresreifen/i.test(r.title)) {
    const sh = ledger_().getSheetByName('Угоди');
    [COL.title, COL.date, COL.cat, COL.src, COL.link, COL.price, COL.ship, COL.fee, COL.status, COL.note, COL.id]
      .forEach(function (c) { sh.getRange(13 + LEDGER_FIRST - 1, c).setValue(''); });
    updEvent_(13, function () { return {}; });
    notify_('🗑 Прибрав з обліку №13 (шини) — це особиста покупка. Надалі записую лише RAM, консолі, ПК і комплектуючі.');
  }
  props.setProperty('FIX1217', '1');
}

/** 06.11: №4 щойно відправлено, а посилки за схожою назвою взяли доставку іншого Corsair LPX — зняти хибне «доставлено». */
function fix1106_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('FIX1106') || !props.getProperty('LEDGER_ID')) return;
  props.setProperty('FIX1106', '1');
  const r = rowByN_(4), e = events_()[4] || {};
  if (!r || r.status !== 'Продано' || !e.outDelivered || String(r.sdate) < '2026-11-05') return;
  setEvents_(4, { outDelivered: undefined });
  notify_('🛠 №4: «доставлено» було помилкове — бот узяв статус іншого, вже доставленого Corsair LPX. Прибрав: посилка в дорозі, ' +
          'напишу, коли покупець справді отримає. Посилки покупцям тепер звіряються лише за замовленням і треком, не за назвою.');
}

/** 03.11 (вечір): перший запуск обліку після 39 год простою взяв старий лист про продаж №6 і за назвою записав №4; №9 (з рук,
 *  виправлено в таблиці вручну) нагадував «відправ». */
function fix1103b_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('FIX1103B') || !props.getProperty('LEDGER_ID')) return;
  props.setProperty('FIX1103B', '1');
  const out = [], r4 = rowByN_(4);
  if (r4 && r4.status === 'Продано' && Math.abs((r4.sprice || 0) - 169) < 0.01 && r4.sdate === '2026-11-03' &&
      unsell_(4, { id: '336873413243', price: 163 })) {
    out.push('№4: лист eBay про продаж №6 (169 €, замовлення 03-15393-72038) бот за назвою записав на №4 — повернув «Виставлено» ' +
             '(лот 336873413243, 163 €). «Запакуй №4» і «Відправ №4» — не зважай, пакувати нічого не треба');
  }
  const r9 = rowByN_(9), e9 = events_()[9] || {};
  if (r9 && r9.status === 'Продано' && !e9.sent) {
    setEvents_(9, { sent: r9.sdate || '2026-11-01', outDelivered: r9.sdate || '2026-11-01', handed: 1 });
    out.push('№9 Patriot — продано з рук, нагадування «відправ» прибрав');
  }
  if (out.length) notify_('🛠 Виправив:\n• ' + out.join('\n• ') + '\nЛист про вже записаний продаж більше не шукає рядок за назвою.');
}

/** sales: [{order_id, item_id, sku, price, qty, buyer, date, title}] → записані зараз {n: 1}. */
function salesFromEbay_(list) {
  const done = {};
  if (!list.length) return done;
  const props = PropertiesService.getScriptProperties(), map = orderRows_();
  const sh = ledger_().getSheetByName('Угоди'), all = ledgerRows_();
  if (!all.length) return done;
  const notes = sh.getRange(LEDGER_FIRST, COL.note, all[all.length - 1].n, 1).getValues();
  const used = {};
  Object.keys(map).forEach(function (o) { if (map[o] && map[o][0]) used[map[o][0]] = o; });
  const skuOf = function (x) { return Number((String(x.sku || '').match(/^ledger-(\d{1,4})$/) || [])[1]) || 0; };
  const has = function (r, x) {
    return (skuOf(x) && r.n === skuOf(x)) || (x.item_id && String((notes[r.n - 1] || [''])[0]).indexOf(String(x.item_id)) >= 0);
  };
  list.slice().sort(function (a, b) { return String(a.date).localeCompare(String(b.date)); }).forEach(function (x) {
    if (!x.order_id || map[x.order_id] || String(x.date || '') < SALES_FROM) return;
    // уже записано (лист eBay або «продав N») — лише запам'ятати рядок замовлення
    const sold = all.filter(function (r) {
      return r.status === 'Продано' && !used[r.n] && has(r, x) && r.sdate && dayNum_(r.sdate) - dayNum_(x.date) >= -1 &&
        dayNum_(r.sdate) - dayNum_(x.date) <= 5;
    });
    if (sold.length) {
      const pick = sold.filter(function (r) { return r.n === skuOf(x); })[0] || sold[0];
      map[x.order_id] = [pick.n, x.date, String(x.item_id || '')];
      used[pick.n] = x.order_id;
      return;
    }
    const amount = Math.round((Number(x.price) || 0) * 100) / 100;
    const open = all.filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0 && !used[r.n] && has(r, x); });
    const r = Number(x.qty) > 1 ? null : open.filter(function (y) { return y.n === skuOf(x); })[0] || (open.length === 1 ? open[0] : null);
    map[x.order_id] = [r ? r.n : 0, x.date, String(x.item_id || ''), r ? 'sync' : 'ask'];
    if (!r) {
      notify_('💰 Продано на eBay: «' + String(x.title || '').slice(0, 70) + '» — ' + amount + ' €' + (Number(x.qty) > 1 ? ' (' + x.qty + ' шт.)' : '') +
        ' (замовлення ' + x.order_id + ').\n🤔 Не знаю, який це рядок у таблиці' + (open.length ? ' (схожі: ' + open.map(function (y) { return '№' + y.n; }).join(', ') + ')' : '') +
        ' — запиши: «продав N ' + amount + ' ebay».');
      return;
    }
    const row = r.n + LEDGER_FIRST - 1;
    snapshot_(r.n, r.status);
    sh.getRange(row, COL.sdate).setValue(new Date(String(x.date) + 'T12:00:00Z'));
    sh.getRange(row, COL.sto).setValue('eBay');
    if (amount) sh.getRange(row, COL.sprice).setValue(amount);
    saleFee_(sh, row, 'eBay');
    sh.getRange(row, COL.status).setValue('Продано');
    if (x.title) rememberListTitle_(r.n, x.title);
    used[r.n] = x.order_id;
    done[r.n] = 1;
    const was = r.status;
    r.status = 'Продано';
    notify_('💰 Продано на eBay №' + r.n + ': ' + String(x.title || r.title).slice(0, 80) + ' — ' + amount + ' €' +
            (x.buyer ? ' (покупець ' + x.buyer + ', замовлення ' + x.order_id + ')' : '') +
            '\nЛиста від eBay не було — записав за даними eBay.\n📮 Відправ за 1–3 робочі дні, потім «відправив ' + r.n +
            ' трек» — трек піде в eBay, покупцю — подяка. Етикетка eBay — запишу сама.', btns_([['відправив', r.n], ['відгук', r.n]]));
    try { packCheck_(r.n); } catch (e) { console.log('запакуй: ' + e); }
    try { soldElsewhere_(r.n, 'eBay', true, was === 'Виставлено'); } catch (e) { console.log('зняти: ' + e); }
  });
  props.setProperty('ORDER_ROW', JSON.stringify(capKeys_(map, 300)));
  return done;
}

/** 03.11 (№4: купили, а потім попросили повернути гроші — «не побачив частоту»): скасоване замовлення eBay → рядок назад у
 *  продаж. Лише той рядок, чий продаж — саме це замовлення: та сама дата (±1 день) і ціна. */
function cancelledFromEbay_(list, out) {
  if (!list.length) return;
  const props = PropertiesService.getScriptProperties(), map = orderRows_(), fees = JSON.parse(props.getProperty('FEES_ORDER') || '{}');
  const all = ledgerRows_();
  if (!all.length) return;
  const notes = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.note, all[all.length - 1].n, 1).getValues();
  const used = {};
  Object.keys(map).forEach(function (o) { if (map[o] && map[o][0]) used[map[o][0]] = o; });
  list.forEach(function (x) {
    const m = map[x.order_id];
    if (!x.order_id || (m && !m[0])) return;
    const sku = Number((String(x.sku || '').match(/^ledger-(\d{1,4})$/) || [])[1]) || 0, price = Number(x.price) || 0;
    const r = m ? all.filter(function (y) { return y.n === m[0]; })[0] : all.filter(function (y) {
      return !used[y.n] && y.status === 'Продано' && y.sdate && Math.abs(dayNum_(y.sdate) - dayNum_(x.date)) <= 1 &&
        ((sku && y.n === sku) || (x.item_id && String((notes[y.n - 1] || [''])[0]).indexOf(String(x.item_id)) >= 0)) &&
        (!price || Math.abs((y.sprice || 0) - price) < 0.01 || Math.abs((y.sprice || 0) - (Number(x.total) || 0)) < 0.01);
    })[0];
    map[x.order_id] = [0, x.date, String(x.item_id || ''), 'x'];
    delete fees[x.order_id];
    if (r && r.status === 'Продано' && unsell_(r.n)) {
      out.push('↩️ №' + r.n + ' ' + h_(String(listTitle_(r.n, r.title)).slice(0, 40).trim()) + ': продаж на eBay скасовано (замовлення ' +
               h_(x.order_id) + ', гроші повернуто) — очистив продаж, рядок знову в продажу');
    }
  });
  props.setProperty('ORDER_ROW', JSON.stringify(capKeys_(map, 300)));
  props.setProperty('FEES_ORDER', JSON.stringify(capKeys_(fees, 300)));
}

/** 03.11: у таблиці «Продано», а лот (SKU цього рядка) на eBay живий — один раз спитати кнопкою. */
function soldActive_(list, asked) {
  list.forEach(function (x) {
    const r = rowByN_(Number(x.n)), k = 'A' + x.n + ':' + x.id;
    if (!r || r.status !== 'Продано' || asked[k]) return;
    asked[k] = 1;
    notify_('⚠️ №' + r.n + ' «' + String(r.title).slice(0, 50) + '» у таблиці «Продано», але на eBay цей лот ще активний' +
            (x.price ? ' за ' + x.price + ' €' : '') + ' (' + x.id + '). Якщо продаж скасовано — натисни «↩️ Не продано»: очищу продаж, ' +
            'звірка поверне «Виставлено».', btns_([['непродано', r.n]]));
  });
}

/** Продаж не відбувся (скасовано / повернуто гроші): дата, де, ціна, пересилка, пакування, комісія — порожні; статус —
 *  «Виставлено» з новим лотом (o.id) або «Перевірено» (звірка сама поверне «Виставлено», якщо лот живий). */
function unsell_(n, o) {
  o = o || {};
  const r = rowByN_(n);
  if (!r || r.status !== 'Продано') return false;
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1, props = PropertiesService.getScriptProperties();
  snapshot_(n, r.status);
  [COL.sdate, COL.sto, COL.sprice, COL.sship, COL.pack].forEach(function (c) { sh.getRange(row, c).setValue(''); });
  if (!sh.getRange(row, COL.comm).getFormula()) sh.getRange(row, COL.comm).setValue('');
  if (o.id) {
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    if (note.indexOf(String(o.id)) < 0) {
      sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'перевиставлено' + (o.price ? ' за ' + o.price + ' €' : '') + ' ' +
        Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + ' (eBay ' + o.id + ')');
    }
    if (o.price) {
      const prices = JSON.parse(props.getProperty('LISTED_PRICE') || '{}');
      prices[n] = o.price;
      props.setProperty('LISTED_PRICE', JSON.stringify(prices));
    }
  }
  sh.getRange(row, COL.status).setValue(o.id ? 'Виставлено' : 'Перевірено');
  updEvent_(n, function (e) {
    ['sent', 'outTrack', 'outCarrier', 'outDelivered', 'handed'].forEach(function (k) { delete e[k]; });
    return e;
  });
  const fees = JSON.parse(props.getProperty('FEES_ORDER') || '{}');
  Object.keys(fees).forEach(function (k) { if (fees[k][0] === n) delete fees[k]; });
  props.setProperty('FEES_ORDER', JSON.stringify(fees));
  return true;
}

/** «не продано 4» / кнопка «↩️ Не продано» — продаж скасовано. */
function unsoldCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?(?:не\s*продано|непродано|не\s*продав)\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  if (!unsell_(n)) { notify_('№' + n + ' не «Продано» (зараз «' + r.status + '») — нічого не міняв.'); return true; }
  notify_('↩️ №' + n + ' «' + r.title + '»: продаж очистив (дата, ціна, пересилка, комісія), статус «Перевірено». ' +
          'Лот на eBay живий — звірка сама поставить «Виставлено». Помилився — «назад ' + n + '».');
  return true;
}

// 03.11 (користувач: «звір усе з eBay і уточни таблицю»): за фінансовим звітом eBay (Zahlungen → Alle Transaktionen) — ціна
// з пересилкою від покупця (так у колонці «Ціна продажу»), етикетка, реклама. №4: купили 01.11, покупець скасував (не
// побачив частоту) — гроші й реклама повернуті, eBay перевиставив лот 336873413243 за 163 €.
const FIX1103 = [
  { n: 2, order: '23-15251-01403', date: '2026-10-09', price: 155.49, label: 6.19, fees: 0 },
  { n: 1, order: '27-15296-80094', date: '2026-10-22', price: 109.49, label: 6.19, fees: 0 },
  { n: 5, order: '12-15361-67725', date: '2026-10-30', price: 160, label: 5.79, fees: 9.52 },
  { n: 6, order: '03-15393-72038', date: '2026-11-03', price: 169, label: 5.79, fees: 10.06, track: '02307144017733', carrier: 'Hermes' }];
function fix1103_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('FIX1103') || !props.getProperty('LEDGER_ID')) return;
  props.setProperty('FIX1103', '1');
  const sh = ledger_().getSheetByName('Угоди'), map = orderRows_(), fees = JSON.parse(props.getProperty('FEES_ORDER') || '{}');
  const eur = function (x) { return num_(x) == null ? '—' : num_(x).toFixed(2).replace('.', ','); }, out = [];
  FIX1103.forEach(function (f) {
    const r = rowByN_(f.n);
    if (!r || r.status !== 'Продано') { out.push('№' + f.n + ': у таблиці не «Продано» — не чіпав'); return; }
    const row = f.n + LEDGER_FIRST - 1, ch = [];
    const p = sh.getRange(row, COL.sprice).getValue(), l = sh.getRange(row, COL.sship).getValue(), c = sh.getRange(row, COL.comm).getValue();
    if (num_(p) == null || Math.abs(num_(p) - f.price) > 0.005) {
      sh.getRange(row, COL.sprice).setValue(f.price);
      ch.push('ціна ' + eur(p) + ' → ' + eur(f.price) + ' €' + (f.price !== 160 && f.price !== 169 ? ' (з пересилкою від покупця)' : ''));
    }
    if (num_(l) == null || Math.abs(num_(l) - f.label) > 0.005) {
      sh.getRange(row, COL.sship).setValue(f.label);
      ch.push('етикетка ' + eur(l) + ' → ' + eur(f.label) + ' €');
    }
    if (Math.abs((num_(c) || 0) - f.fees) > 0.005) {
      sh.getRange(row, COL.comm).setValue(f.fees);
      ch.push('реклама ' + eur(c) + ' → ' + eur(f.fees) + ' €');
    }
    if (iso_(sh.getRange(row, COL.sdate).getValue()) !== f.date) {
      sh.getRange(row, COL.sdate).setValue(new Date(f.date + 'T12:00:00Z'));
      ch.push('дата продажу → ' + f.date.split('-').reverse().join('.'));
    }
    if (f.track && !(events_()[f.n] || {}).sent) setEvents_(f.n, { sent: f.date, outTrack: f.track, outCarrier: f.carrier });
    map[f.order] = [f.n, f.date, ''];
    fees[f.order] = [f.n, f.label, f.fees];
    out.push('№' + f.n + ': ' + (ch.length ? ch.join(', ') : 'усе збігається'));
  });
  props.setProperty('ORDER_ROW', JSON.stringify(map));
  props.setProperty('FEES_ORDER', JSON.stringify(fees));
  const r4 = rowByN_(4);
  if (r4 && r4.status === 'Продано' && Math.abs((r4.sprice || 0) - 163) < 0.01 && unsell_(4, { id: '336873413243', price: 163 })) {
    const m2 = orderRows_();
    m2['13-15365-55108'] = [0, '2026-11-01', '336844624233', 'x'];
    props.setProperty('ORDER_ROW', JSON.stringify(m2));
    out.push('№4: продаж 01.11 покупець скасував (гроші й реклама 9,70 € повернуті) — продаж очистив, статус «Виставлено» ' +
             '(eBay перевиставив за 163 €, лот 336873413243)');
  }
  SpreadsheetApp.flush();
  notify_('🧾 Звірив таблицю з eBay (фінансовий звіт, усі 5 замовлень):\n• ' + out.join('\n• ') +
          '\nДалі звірка робить це сама: продажі без листа, скасування, етикетка й реклама кожного замовлення.');
}

// ------------------------------------------------------------------ стан Apps Script ззовні (03.11)
// Після розблокування акаунта Google таймери (пошта KA щохвилини, облік, сторож, ранковий звіт) мовчали, а вебхук ботів
// працював — сторож усередині сам про себе сказати не міг. GitHub (research/as_health.py, щогодини) питає стан; давно не
// працювали — перевстановлюємо тригери тут (не частіше разу на 2 год) і пишемо в бот.
const HEAL_EVERY = [['check', 1], ['kaFilter', 5], ['processLedger', 15], ['watchdog', 10]];
/** 11.11 (користувач: «листи КА не обробляються, хоча пошта приходить»): які листи KA (крім підписок) були за 3 дні і що
 *  з ними зробив бот. Репозиторій публічний, тож у відповідь іде лише знеособлене: у темі лишаються тільки слова шаблонів KA
 *  (решта — «•»), адреса відправника — лише домен і службова частина, без імен і текстів. */
const PROBE_WORDS = ('nachricht nachrichten neue neuer neues neuen antwort anfrage anfragen zu zur zum deiner deine deinem deinen dein ' +
  'anzeige anzeigen von hat haben dir dich du hast geschrieben geantwortet schrieb preisvorschlag angebot kleinanzeigen ist sind online ' +
  'jetzt wurde wurden veröffentlicht aktiviert gelöscht deaktiviert abgelaufen läuft bald ab verlängert verlängern gekauft verkauft ' +
  'bestellung zahlung bezahlt versand versendet sicher bezahlen artikel erhalten bestätigt bestätige ihre re aw fwd wg für den die das ' +
  'der ein eine einen suchauftrag und mit interesse reserviert bewertung bewerte nutzer mitglied konto bitte wichtig hinweis sicherheit ' +
  'im auf an über noch mehr gemerkt merkliste preis gesenkt reduziert kaufen gebot vorschlag gesendet dein deiner').split(' ');
function mailProbe_() {
  const props = PropertiesService.getScriptProperties(), now = Date.now();
  const mask = function (s) {
    return String(s || '').split(/\s+/).map(function (w) {
      const k = w.toLowerCase().replace(/[^a-zäöüß]/g, '');
      return /^\d+$/.test(w) ? '#' : k && PROBE_WORDS.indexOf(k) >= 0 ? w.replace(/[„“"«»]/g, '') : '•';
    }).join(' ').replace(/•(?: •)+/g, '•…').slice(0, 90);
  };
  const ids = function (q) { return GmailApp.search(q, 0, 40).map(function (t) { return t.getId(); }); };
  const msgQ = typeof KA_MSG_QUERY === 'string' ? ids(KA_MSG_QUERY + ' newer_than:3d') : [];
  const ledQ = ids(LEDGER_QUERY.replace('newer_than:45d', 'newer_than:3d'));
  const seen = JSON.parse(props.getProperty('KA_DIGESTED') || '[]');
  // 13.12: «Neue Treffer zu deiner Suche» (підписки) займали всі 25 місць — листи про повідомлення в чаті не було видно
  const list = GmailApp.search('from:kleinanzeigen in:anywhere newer_than:3d -subject:Suchauftrag -subject:"neue Anzeigen" -subject:Treffer', 0, 25).map(function (th) {
    const ms = th.getMessages(), m = ms[ms.length - 1];
    const addr = (String(m.getFrom()).match(/<([^>]+)>/) || [0, String(m.getFrom())])[1].toLowerCase();
    const at = addr.split('@');
    return { h: Math.round((now - m.getDate().getTime()) / 3600e3), from: (/\d|^.{17,}$/.test(at[0]) ? '*' : at[0]) + '@' + (at[1] || ''),
      subj: mask(m.getSubject()), n: ms.length, msgq: msgQ.indexOf(th.getId()) >= 0, ledger: ledQ.indexOf(th.getId()) >= 0,
      digested: seen.indexOf(m.getId()) >= 0, inbox: th.isInInbox(), spam: th.isInSpam(), trash: th.isInTrash() };
  });
  return { list: list, filterTs: Math.round((now - Number(props.getProperty('KA_FILTER_TS') || 0)) / 60000),
    digested: seen.length, gmailOff: gmailOff_(), gemini: !!props.getProperty('GEMINI_API_KEY'),
    // 13.12: скільки за 7 днів листів про повідомлення в чаті KA (чесних і прибраних фільтром шахраїв) і коли останній
    msgs7: typeof KA_MSG_QUERY === 'string' ? GmailApp.search(KA_MSG_QUERY + ' in:anywhere newer_than:7d', 0, 50).length : -1,
    scam7: GmailApp.search('label:"KA скам" in:anywhere newer_than:7d', 0, 50).length,
    lastMsgH: (function () {
      const t = GmailApp.search('from:kleinanzeigen in:anywhere subject:(nachricht OR antwort OR anfrage) newer_than:60d', 0, 1)[0];
      return t && t.getLastMessageDate ? Math.round((now - t.getLastMessageDate().getTime()) / 3600e3) : -1;
    })() };
}

function healthCheck_(heal) {
  const props = PropertiesService.getScriptProperties(), now = Date.now();
  const age = function (ms) { return ms ? Math.round((now - ms) / 60000) : -1; };
  let wd = {};
  try { wd = JSON.parse(props.getProperty('WD_STATE') || '{}'); } catch (e) { wd = {}; }
  const have = ScriptApp.getProjectTriggers().map(function (t) { return t.getHandlerFunction(); });
  const names = HEAL_EVERY.map(function (t) { return t[0]; }).concat(['dailyReport']);
  const missing = names.filter(function (f) { return have.indexOf(f) < 0; });
  const res = { triggers: have, check: age(Number(props.getProperty('LAST_CHECK_OK')) || 0),
    ledger: age(Number(props.getProperty('LEDGER_OK')) || 0), watchdog: age(Number(wd.at) || 0), healed: [],
    slow: JSON.parse(props.getProperty('SLOW_POSTS') || '[]').filter(function (x) { return now - x[0] < 86400e3; }) };   // 04.11
  res.stale = missing.length > 0 || res.check > 15 || res.ledger > 60 || res.watchdog > 40;
  if (!res.stale) { props.deleteProperty('HEAL_N'); return res; }
  if (!heal || now - Number(props.getProperty('HEAL_AT') || 0) < 2 * 3600e3) return res;
  props.setProperty('HEAL_AT', String(now));
  try {
    ScriptApp.getProjectTriggers().forEach(function (t) { if (names.indexOf(t.getHandlerFunction()) >= 0) ScriptApp.deleteTrigger(t); });
    HEAL_EVERY.forEach(function (t) { ScriptApp.newTrigger(t[0]).timeBased().everyMinutes(t[1]).create(); });
    ScriptApp.newTrigger('dailyReport').timeBased().atHour(9).nearMinute(0).everyDays(1).inTimezone('Europe/Berlin').create();
    res.healed = names;
  } catch (e) {
    res.error = String(e).slice(0, 160);
  }
  const k = Number(props.getProperty('HEAL_N') || 0) + 1;
  props.setProperty('HEAL_N', String(k));
  const mins = function (x) { return x < 0 ? '—' : x + ' хв'; };
  notify_('🔧 Таймери Apps Script не спрацьовували (пошта KA — ' + mins(res.check) + ', облік — ' + mins(res.ledger) + ', сторож — ' +
          mins(res.watchdog) + (missing.length ? '; не було: ' + missing.join(', ') : '') + '). ' +
          (res.error ? 'Перевстановити не вдалося: ' + res.error : 'Перевстановив усі тригери — за ~15 хв має запрацювати.') +
          (k > 1 || res.error ? '\nЦе вже ' + k + '-й раз — відкрий script.google.com → проєкт → «Тригери» і «Виконання», скинь скріншот Claude.' : ''));
  return res;
}

/** 24.10: продане, яке eBay показує «Versendet», → «відправлено» + трек в обліку (без «відправив N»). Рядок — за SKU
 *  «ledger-N» або номером оголошення в нотатках серед проданих. Уже позначене відправленим — не чіпаємо. */
function shippedFromEbay_(list, out) {
  if (!list.length) return;
  const rows = ledgerRows_().filter(function (r) { return r.status === 'Продано'; });
  if (!rows.length) return;
  const notes = ledger_().getSheetByName('Угоди').getRange(LEDGER_FIRST, COL.note, rows[rows.length - 1].n, 1).getValues();
  const ev = events_(), today = iso_(new Date()), map = orderRows_();
  list.forEach(function (x) {
    const m = map[x.order_id];   // 03.11: замовлення → рядок (лот на 2 штуки: SKU ledger-5, а продано №6)
    if (m && !m[0]) return;      // скасоване
    const bySku = (String(x.sku || '').match(/^ledger-(\d{1,4})$/) || [])[1];
    const r = m ? rows.filter(function (y) { return y.n === m[0]; })[0] : rows.filter(function (y) { return bySku ? y.n === Number(bySku)
      : x.item_id && String((notes[y.n - 1] || [''])[0]).indexOf(String(x.item_id)) >= 0; })[0];
    if (!r) return;
    // 11.11 (користувач: «щодня одне і те саме»): ранковий огляд стирає події продажу, старшого за 30 днів, а eBay ще
    // віддає це замовлення як «Versendet» — і щодня знову «записав відправку», «доставлено». Старий продаж закрито — не чіпаємо.
    if (r.sdate && days_(r.sdate, today) > 30) return;
    const e = ev[r.n] || {};
    if (e.sent) {   // 06.11: натиснув «відправив» раніше за звірку — відправка є, а трек візьмемо з eBay (етикетка eBay)
      if (!x.track || e.outTrack || e.outDelivered || e.handed) return;
      setEvents_(r.n, { outTrack: x.track, outCarrier: x.carrier || '' });
      out.push('📮 №' + r.n + ' ' + h_(String(listTitle_(r.n, r.title)).slice(0, 40).trim()) + ' — трек з eBay: ' + h_(x.track) +
               (x.carrier ? ' (' + h_(x.carrier) + ')' : '') + ', записав; коли покупець отримає — напишу');
      return;
    }
    setEvents_(r.n, x.track ? { sent: x.date || today, outTrack: x.track, outCarrier: x.carrier || '' } : { sent: x.date || today });
    out.push('📮 №' + r.n + ' ' + h_(String(listTitle_(r.n, r.title)).slice(0, 40).trim()) + ' — в eBay «Versendet»' +
             (x.track ? ' (трек ' + h_(x.track) + ')' : '') + ', записав відправку' + (x.track ? '; коли покупець отримає — напишу' : ''));
  });
}

/** 19.10: лоти дорожчі за трьох найдешевших конкурентів → порада з ціною й кнопкою «⬇️» (з підтвердженням). Та сама порада
 *  (№ і ціна) — один раз; нова (ринок зсунувся) — знову. */
function marketTips_(list, rows) {
  if (!list.length) return;
  const props = PropertiesService.getScriptProperties(), seen = JSON.parse(props.getProperty('MARKET_TIP') || '{}');
  const eur = function (x) { return String(Math.round(Number(x) * 100) / 100).replace('.', ','); };
  const fresh = list.filter(function (m) { return seen[m.n] !== m.item; });
  if (!fresh.length) return;
  const lines = fresh.map(function (m) {
    seen[m.n] = m.item;
    const r = rows.filter(function (y) { return y.n === Number(m.n); })[0];
    return '• №' + m.n + (r ? ' ' + h_(String(r.title).slice(0, 34).trim()) : '') + ': твоя ' + eur(m.price) + ' € + доставка ' + eur(m.ship) +
      ' € = <b>' + eur(m.price + m.ship) + ' €</b>' + (m.total ? ' (' + m.place + '-й за ціною з ' + m.total + ' схожих)' : '') +
      ', три найдешевші — ' + m.comp.join(', ') + ' € → постав <b>' + m.item + ' €</b>' +
      (m.ship ? ' + доставка' : '') + (m.profit != null ? ' (прибуток ще ≈ ' + m.profit + ' €)' : '') +
      (m.floor ? ' — це мінімум, нижче замало прибутку; дешевших конкурентів так не обженеш' : '');
  });
  props.setProperty('MARKET_TIP', JSON.stringify(seen));
  notify_('📉 <b>Ціни конкурентів</b> (щоденна перевірка): покупці бачать дешевші схожі лоти — тому мало переглядів.\n' +
    lines.join('\n') + '\nНатисни — спершу спитаю підтвердження.',
    { inline_keyboard: fresh.map(function (m) { return [{ text: '⬇️ №' + m.n + ' → ' + m.item + ' €', callback_data: 'p|' + m.n + '|' + m.item }]; }) }, 'HTML');
}

/** Кнопка під «Нове оголошення на eBay … це який номер?» — L|<eBay id>|<№> (0 — не з обліку). */
function syncCallback_(cq, chat) {
  const m = String(cq.data || '').match(/^L\|(\d{9,15})\|(\d{1,4})$/);
  if (!m) return false;
  tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: m[2] === '0' ? 'Не з обліку' : '№' + m[2] });
  if (!cq.message || String(cq.message.chat.id) !== String(chat)) return true;
  tgOffice_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: [] }) });
  if (m[2] === '0') { notify_('Ок, це оголошення не з обліку — більше не питаю.'); return true; }
  const lots = JSON.parse(PropertiesService.getScriptProperties().getProperty('SYNC_LOTS') || '{}');
  syncApply_({ lots: [{ n: Number(m[2]), id: m[1], price: (lots[m[1]] || {}).price || 0 }] });
  return true;
}

/** 16.10: «🏷 Виставлено» → GitHub (sell.yml, режим listings): активні лоти eBay + рядки «Виставлено» з обліку. */
function listingsCommand_(msg) {
  const props = PropertiesService.getScriptProperties();
  if (/^\/?(?:звірити|звір|синхронізуй|sync)$/i.test(String(msg.text || '').trim())) {   // 19.10: звірка з eBay на вимогу
    const rt0 = props.getProperty('EBAY_RT') || '';
    if (!rt0) { notify_('eBay не підключено — «ebay вхід».'); return true; }
    const c = sellDispatch_({ mode: 'sync', rt: rt0, rows: rowsForGithub_(openRowsNotes_()), manual: 1, sign: signKey_() });
    notify_(c === 204 ? '⏳ Звіряю eBay з таблицею — до хвилини.' : '⚠️ Не зміг запустити (GitHub ' + c + ').');
    return true;
  }
  if (!/^\/?(?:виставлено|мої лоти|лоти)$/i.test(String(msg.text || '').trim())) return false;
  const rows = openRowsNotes_();
  const rt = props.getProperty('EBAY_RT') || '';
  if (!rt && !rows.some(function (r) { return r.status === 'Виставлено'; })) { notify_('🏷 Нічого не виставлено. Продати — «💶 Продати».'); return true; }
  const code = sellDispatch_({ mode: 'listings', rt: rt, rows: rowsForGithub_(rows) });
  notify_(code === 204 ? '⏳ Дивлюся виставлене — до хвилини.' : '⚠️ Не зміг запустити (GitHub ' + code + ').');
  return true;
}

function parcelsCommand_(msg) {
  if (!/^\/?(?:посилки|де посилки|трекінг|трекинг)(?:\s+0)?$/i.test(String(msg.text || '').trim())) return false;
  const d = parcelsData_();
  if (!d.incoming.length && !d.outgoing.length) {
    notify_('📦 Посилок у дорозі немає: усе куплене вже в тебе, а продане — доставлено.');
    return true;
  }
  const rt = PropertiesService.getScriptProperties().getProperty('EBAY_RT') || '';
  const code = sellDispatch_(Object.assign({ mode: 'parcels', rt: rt }, d));
  notify_(code === 204 ? '⏳ Дивлюся посилки (' + d.incoming.length + ' до тебе, ' + d.outgoing.length + ' від тебе) — до хвилини.'
                       : '⚠️ Не зміг запустити (GitHub ' + code + ').');
  return true;
}

/** «✅ Межі оновив» з тижневого звіту → GitHub записує рекомендовані межі підписок KA як поточні. */
function boundsCommand_(msg) {
  const mm = String(msg.text || '').trim().match(/^\/?межі(?:\s+(1))?$/i);   // «межі» — показати; «межі 1» (кнопка) — записати
  if (!mm) return false;
  const token = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/ka_bounds.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
    payload: JSON.stringify({ ref: 'main', inputs: { mode: mm[1] ? 'accept' : 'show' } }) });
  notify_(r.getResponseCode() !== 204 ? '⚠️ Не зміг запустити (GitHub ' + r.getResponseCode() + ').'
    : mm[1] ? '⏳ Записую нові межі підписок KA — до хвилини.' : '⏳ Рахую межі підписок KA за сьогоднішніми цінами — до хвилини.');
  return true;
}

// ------------------------------------------------------------------ бот «Помічник» (10.10)
// Питання з Telegram (оголошення, фото, «чи вигідно за 160?») → GitHub assist.yml → Claude Code у репозиторії
// (research/assist.py) → відповідь редагує «🤔 Думаю…». Альбом фото збираємо ~15 с (підпис — на одному з фото).
const ASSIST_HELP = '🤖 Я помічник з перепродажу — знаю весь проєкт і рахую тими самими оцінювачами, що й картки.\n' +
  'Кидай посилання на оголошення KA / eBay, текст чи фото з питанням, наприклад:\n' +
  '«ПК за 160 €: DDR4 2x8 і SSD 250 — дешеві, а процесор хтось купує окремо?»\n' +
  'Відповідь — за 1–2 хвилини. Пам\'ятаю кілька останніх повідомлень; «нове» — почати розмову спочатку.\n' +
  'Нічого не змінюю і продавцям не пишу — лише рахую й раджу.';

function tgAssist_(method, payload) {
  const tok = PropertiesService.getScriptProperties().getProperty('ASSIST_BOT_TOKEN');
  if (!tok) return { code: 0, json: {} };
  const r = UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/' + method, { method: 'post', payload: payload, muteHttpExceptions: true });
  let j = {};
  try { j = JSON.parse(r.getContentText() || '{}'); } catch (e) { j = {}; }
  return { code: r.getResponseCode(), json: j };
}

function assistMessage(msg) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  if (!chat || String(msg.chat.id) !== String(chat)) return;   // лише власник
  const urls = [].concat(msg.entities || [], msg.caption_entities || []).map(function (en) { return en.url || ''; }).filter(Boolean);
  const text = [msg.text, msg.caption].concat(urls).filter(Boolean).join(' ').trim();
  if (/^\/?(?:start|допомога|help)$/i.test(text)) { tgAssist_('sendMessage', { chat_id: chat, text: ASSIST_HELP }); return; }
  // 14.10: «отримав 3» машинально в помічника — це команда обліку, а не питання: виконуємо, відповідь — у боті обліку
  const fz = /^\S+\s+\d{1,4}(?=\s|$)/.test(text) ? fuzzyCmd_(text) : null;   // «забарв 3» — описка в команді з номером
  const asCmd = fz && fz.text ? fz.text : canonCmd_(text);
  if (/^\/?(отримав|отримала|перевірив|перевірила|проблема|відправив|відправила|трек|виставив|виставила|нагадай|нагадування)(?=\s|$)/i.test(asCmd)) {
    msg = Object.assign({}, msg, { text: asCmd });
    officeMessage(msg);
    tgAssist_('sendMessage', { chat_id: chat, text: '📒 Це команда обліку — виконав, відповідь у боті «Облік і продаж».' });
    return;
  }
  if (/^\/?(?:нове|забудь|reset|new)$/i.test(text)) {
    props.deleteProperty('ASSIST_HIST');
    tgAssist_('sendMessage', { chat_id: chat, text: '🆕 Почали з чистого аркуша.' });
    return;
  }
  const f = photoFile_(msg);
  const buf = JSON.parse(props.getProperty('ASSIST_BUF') || '{"photos":[],"q":""}');
  if (Date.now() - (buf.ts || 0) > 10 * 60000) { buf.photos = []; buf.q = ''; }   // старі фото без питання — забуваємо
  if (f) buf.photos.push(f.id);
  if (text) buf.q = (buf.q ? buf.q + '\n' : '') + text;
  buf.ts = Date.now();
  if (msg.media_group_id) {   // альбом: зачекати решту фото (підпис може бути на будь-якому)
    props.setProperty('ASSIST_BUF', JSON.stringify(buf));
    if (!ScriptApp.getProjectTriggers().some(function (t) { return t.getHandlerFunction() === 'assistFlush'; })) {
      ScriptApp.newTrigger('assistFlush').timeBased().after(15000).create();
    }
    return;
  }
  if (!buf.q) {   // лише фото — чекаємо питання
    props.setProperty('ASSIST_BUF', JSON.stringify(buf));
    tgAssist_('sendMessage', { chat_id: chat, text: '📸 Фото є (' + buf.photos.length + '). Напиши питання — або надішли ще фото.' });
    return;
  }
  props.deleteProperty('ASSIST_BUF');
  assistAsk_(buf.q, buf.photos);
}

/** Тригер через ~15 с після альбому: є питання — питаємо з усіма фото; немає — просимо написати. */
function assistFlush() {
  ScriptApp.getProjectTriggers().forEach(function (t) { if (t.getHandlerFunction() === 'assistFlush') ScriptApp.deleteTrigger(t); });
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  const buf = JSON.parse(props.getProperty('ASSIST_BUF') || '{"photos":[],"q":""}');
  if (!buf.photos.length && !buf.q) return;
  if (!buf.q) {
    tgAssist_('sendMessage', { chat_id: chat, text: '📸 Фото є (' + buf.photos.length + '). Напиши питання — або надішли ще фото.' });
    return;
  }
  props.deleteProperty('ASSIST_BUF');
  assistAsk_(buf.q, buf.photos);
}

function assistAsk_(q, photos) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  tgAssist_('sendChatAction', { chat_id: chat, action: 'typing' });
  const wait = tgAssist_('sendMessage', { chat_id: chat, text: '🤔 Думаю… (1–2 хв)' });
  const waitId = ((wait.json || {}).result || {}).message_id || null;
  let rows = [];
  try {
    if (props.getProperty('LEDGER_ID')) {
      rows = ledgerRows_().filter(function (r) { return r.title; }).slice(-25)
        .map(function (r) { return { n: r.n, title: String(r.title).slice(0, 70), status: r.status, spent: r.spent, sprice: r.sprice, profit: r.profit }; });
    }
  } catch (e) { console.log('assist rows: ' + e); }
  const data = { q: String(q).slice(0, 3500), photos: (photos || []).slice(0, 6), hist: JSON.parse(props.getProperty('ASSIST_HIST') || '[]'),
    rows: rows, wait: waitId, today: iso_(new Date()) };
  const sealed = seal_(data, officeToken_(props), Utilities.getUuid().replace(/-/g, ''));
  const token = props.getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/assist.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
    payload: JSON.stringify({ ref: 'main', inputs: sealed }) });
  if (r.getResponseCode() !== 204 && waitId) {
    tgAssist_('editMessageText', { chat_id: chat, message_id: waitId, text: '⚠️ Не зміг запустити помічника (GitHub ' + r.getResponseCode() + ').' });
  }
}

/** Із processLedger: з'явився ASSIST_BOT_TOKEN (новий бот) → вебхук на цей же вебзастосунок (?bot=assist) і вітання. */
function assistConnect_() {
  const props = PropertiesService.getScriptProperties(), tok = props.getProperty('ASSIST_BOT_TOKEN');
  if (!tok || props.getProperty('ASSIST_HOOK') === tok.slice(-8)) return;
  const main = props.getProperty('TELEGRAM_BOT_TOKEN');
  const info = JSON.parse(UrlFetchApp.fetch('https://api.telegram.org/bot' + main + '/getWebhookInfo', { muteHttpExceptions: true }).getContentText() || '{}');
  const base = String(((info || {}).result || {}).url || '').split('?')[0];
  if (!/^https:\/\/script\.google\.com\/macros\/s\/.+\/exec$/.test(base)) return;
  const r = UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/setWebhook', { method: 'post', muteHttpExceptions: true,
    payload: { url: base + '?bot=assist', allowed_updates: '["message"]', drop_pending_updates: 'true' } });
  if (r.getResponseCode() !== 200) { console.log('assist webhook: ' + r.getResponseCode()); return; }
  props.setProperty('ASSIST_HOOK', tok.slice(-8));
  const hi = tgAssist_('sendMessage', { chat_id: props.getProperty('TELEGRAM_CHAT_ID'), text: '✅ Помічник підключений.\n\n' + ASSIST_HELP });
  if (hi.code !== 200) notify_('🤖 Бот «Помічник» підключено. Відкрий його в Telegram і натисни «Start» — він не може написати першим.');
}

function publishCommand_(n, dry, separate) {
  const props = PropertiesService.getScriptProperties(), rt = props.getProperty('EBAY_RT');
  if (!rt) { notify_('🔑 eBay ще не підключено — напиши «ebay вхід».'); return; }
  const r = ledgerRows_().filter(function (x) { return x.n === n; })[0];
  if (!r || !r.title) { notify_('У таблиці немає №' + n + '.'); return; }
  if (!dry && ['Продано', 'Повернено', 'Скасовано', 'Виставлено'].indexOf(r.status) >= 0) {
    notify_('№' + n + ' — статус «' + r.status + '», автоматично не виставляю.'); return;
  }
  const photos = cleanPhotos_(n);
  if (!photos.length) { notify_('📸 Для №' + n + ' немає фото — надішли фото з підписом «' + n + '», потім натисни ще раз.'); return; }
  const pub = JSON.parse(props.getProperty('EBAY_PUB') || '{}'), now = Date.now();
  if (!dry && pub[n] && now - pub[n] < 15 * 60 * 1000) { notify_('⏳ №' + n + ' уже виставляється — дочекайся відповіді.'); return; }
  const title = JSON.parse(props.getProperty('SELL_TITLES') || '{}')[n] || r.title;
  const twin = dry || separate ? null : twinListing_(n);
  if (twin) {   // 18.10: окреме оголошення на той самий товар — дубль (eBay ховає / попереджає); додаємо кількість
    notify_('🧩 №' + n + ' — такий самий товар, як №' + twin.n + ' (' + twin.pn + '), що вже на eBay' + (twin.price ? ' за ' + twin.price + ' €' : '') +
            '.\nОкреме оголошення eBay вважає дублем — краще додати №' + n + ' до того самого (стане на 1 шт більше).',
            { inline_keyboard: [[{ text: '➕ Додати до оголошення №' + twin.n, callback_data: 'c|додати-до|' + n }],
              [{ text: '🚀 Це інший товар — окремим оголошенням', callback_data: 'c|окремо|' + n }]] });
    return;
  }
  const code = sellDispatch_({ mode: 'publish', dry: !!dry, row: n, title: title, cost: r.spent, photos: photos, rt: rt,
    edits: sellEdits_()[n] || null });
  if (code === 204 && !dry) { pub[n] = now; props.setProperty('EBAY_PUB', JSON.stringify(pub)); }
  notify_(code !== 204 ? '⚠️ Не зміг запустити (GitHub ' + code + ').'
    : dry ? '🧪 Перевіряю оголошення №' + n + ' на eBay (без публікації) — 1–2 хвилини.' : '⏳ Виставляю №' + n + ' на eBay — 1–2 хвилини.');
}

/** Зашифроване з GitHub (doPost: {"sealed": …}) — лише з підписом токеном бота «Облік і продаж». */
function sealedPost(s) {
  const props = PropertiesService.getScriptProperties();
  let d;
  try { d = unseal_(s, officeToken_(props)); } catch (e) { console.log('sealedPost: ' + e.message); return; }
  try { fix1103_(); fix1103b_(); fix1106_(); } catch (e) { console.log('fix1103_: ' + e); }
  if (d.kind === 'health') {   // 03.11: відповідь — у GitHub (research/as_health.py)
    const res = healthCheck_(d.heal);
    if (d.mail) { try { res.mail = mailProbe_(); } catch (e) { res.mail = { error: String(e).slice(0, 160) }; } }
    return res;
  }
  if (d.kind === 'mail') return relayStore_(d.mails);    // 03.11: листи з запасної скриньки (research/backup_mail.py)
  if (d.kind === 'ebay_rt' && d.rt) {
    props.setProperty('EBAY_RT', d.rt);
    props.setProperty('EBAY_RT_DATE', iso_(new Date()));
    const ready = ledgerRows_().filter(function (r) {
      return ['Перевірено', 'Отримано'].indexOf(r.status) >= 0 && photosOf_(r.n).length;
    })[0];
    notify_('✅ eBay підключено (ключ діє ~18 місяців).\nТепер на картці «продати N» є кнопка «🚀 Виставити на eBay автоматично».' +
            (ready ? '\n🧪 Для перевірки проганяю №' + ready.n + ' через eBay без публікації.' : ''));
    if (ready) publishCommand_(ready.n, true);
  } else if (d.kind === 'repriced' && d.row) {
    const sh = ledger_().getSheetByName('Угоди'), row = Number(d.row) + LEDGER_FIRST - 1;
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'ціна знижена до ' + d.price + ' € ' +
      Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + (d.item_id && note.indexOf(d.item_id) < 0 ? ' (eBay ' + d.item_id + ')' : ''));
  } else if (d.kind === 'assist') {   // відповідь помічника — в історію розмови (6 останніх)
    const h = JSON.parse(props.getProperty('ASSIST_HIST') || '[]');
    h.push({ q: String(d.q || '').slice(0, 400), a: String(d.a || '').slice(0, 1200) });
    props.setProperty('ASSIST_HIST', JSON.stringify(h.slice(-6)));
  } else if (d.kind === 'ebay_bad') {
    props.deleteProperty('EBAY_RT');
  } else if (d.kind === 'revised' && d.row) {
    const sh = ledger_().getSheetByName('Угоди'), row = Number(d.row) + LEDGER_FIRST - 1;
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'оновлено на eBay ' +
      Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + (d.price ? ' (' + d.price + ' €)' : ''));
    const ed = sellEdits_();
    if (ed[d.row]) { delete ed[d.row]; props.setProperty('SELL_EDITS', JSON.stringify(ed)); }
    if (d.price) {
      const lp = JSON.parse(props.getProperty('LISTED_PRICE') || '{}');
      lp[d.row] = Number(d.price);
      props.setProperty('LISTED_PRICE', JSON.stringify(lp));
    }
  } else if (d.kind === 'merged' && d.row && d.item_id) {   // 18.10: +1 шт до оголошення близнюка — рядок «Виставлено»
    const chat = props.getProperty('TELEGRAM_CHAT_ID');
    listedCommand_({ text: 'виставив ' + d.row + (d.price ? ' ' + d.price : ''), chat: { id: chat }, _auto: true }, String(d.item_id));
  } else if (d.kind === 'pub_failed' && d.row) {   // 17.12: eBay точно нічого не опублікував — можна пробувати одразу
    const pub = JSON.parse(props.getProperty('EBAY_PUB') || '{}');
    delete pub[d.row];
    props.setProperty('EBAY_PUB', JSON.stringify(pub));
  } else if (d.kind === 'sign_key' && d.k && d.p) {   // 31.10: ключ підпису eBay (Finances API для продавців з ЄС) — лише тут
    PropertiesService.getScriptProperties().setProperty('EBAY_SIGN', JSON.stringify({ k: d.k, p: d.p, id: d.id || '' }));
  } else if (d.kind === 'carrier' && d.row && d.carrier) {   // 31.10: перевізник з замовлення eBay (Hermes / DPD — однакові номери)
    setEvents_(Number(d.row), { outCarrier: String(d.carrier).slice(0, 20) });
  } else if (d.kind === 'offer_sent' && d.row) {   // 18.10: пропозиція спостерігачам — у нотатки
    const sh = ledger_().getSheetByName('Угоди'), row = Number(d.row) + LEDGER_FIRST - 1;
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'пропозиція спостерігачам ' + d.price + ' € ' +
      Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM'));
  } else if (d.kind === 'ended' && d.row) {   // 18.10: «♻️ Перевиставити» — старе завершено, нове виставляється
    const sh = ledger_().getSheetByName('Угоди'), row = Number(d.row) + LEDGER_FIRST - 1;
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    sh.getRange(row, COL.status).setValue('Перевірено');
    sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'завершено ' + Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + ' (перевиставлення)');
    const asked = JSON.parse(props.getProperty('SYNC_ASKED') || '{}');
    asked['E' + d.row + ':' + d.item_id] = 1;   // «оголошення більше не активне» — не писати, ми самі завершили
    props.setProperty('SYNC_ASKED', JSON.stringify(capKeys_(asked, 200)));
  } else if (d.kind === 'sync') {   // 17.10: зміни на eBay → облік
    syncApply_(d);
  } else if (d.kind === 'parcels' && Array.isArray(d.events)) {
    parcelEvents_(d.events);
  } else if (d.kind === 'listed' && d.row) {
    const chat = props.getProperty('TELEGRAM_CHAT_ID');
    const ed = sellEdits_();
    if (ed[d.row]) { delete ed[d.row]; props.setProperty('SELL_EDITS', JSON.stringify(ed)); }
    listedCommand_({ text: 'виставив ' + d.row + (d.price ? ' ' + d.price : ''), chat: { id: chat }, _auto: true }, d.item_id);
  }
}


// ------------------------------------------------------------------ тижневий звіт (01.10)
// Рядки обліку → зашифровано (як «продати») → GitHub weekly_report.yml → research/weekly_report.py → бот «Облік і продаж».
function iso_(v) { return Object.prototype.toString.call(v) === '[object Date]' ? Utilities.formatDate(v, 'Europe/Berlin', 'yyyy-MM-dd') : (v || ''); }
function num_(v) { return v === '' || v == null || isNaN(Number(v)) ? null : Math.round(Number(v) * 100) / 100; }

function ledgerRows_() {
  const sh = ledger_().getSheetByName('Угоди');
  const last = sh.getLastRow();
  if (last < LEDGER_FIRST) return [];
  return sh.getRange(LEDGER_FIRST, 1, last - LEDGER_FIRST + 1, COL.id).getValues()
    .map(function (v, i) {
      return { n: i + 1, date: iso_(v[COL.date - 1]), title: String(v[COL.title - 1]).slice(0, 90), cat: v[COL.cat - 1],
        src: v[COL.src - 1], spent: num_(v[COL.spent - 1]) != null ? num_(v[COL.spent - 1]) : num_(v[COL.price - 1]),
        status: v[COL.status - 1], sdate: iso_(v[COL.sdate - 1]), sprice: num_(v[COL.sprice - 1]), net: num_(v[COL.net - 1]),
        profit: num_(v[COL.profit - 1]), id: String(v[COL.id - 1] || '') };
    })
    .filter(function (r) { return r.title; });
}

function weeklyReport() {
  const props = PropertiesService.getScriptProperties();
  if (!props.getProperty('LEDGER_ID')) return false;
  let rows = ledgerRows_();
  // вхідні параметри GitHub ≤ 65 000 символів: усі непродані + останні продажі
  while (rows.length > 20 && JSON.stringify(rows).length > 40000) {
    const i = rows.findIndex(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) >= 0; });
    if (i < 0) break;
    rows.splice(i, 1);
  }
  let docs = {};   // 18.10: до яких покупок є документ (самовивіз за готівку без чека — нагадати)
  try { docs = docRows_(); } catch (e) { console.log('документи: ' + e); }
  rows.forEach(function (r) { if (docs[r.n]) r.doc = true; });
  const photos = {};   // 17.10: фото непроданого — аркуш «що зробити з товаром»
  rows.forEach(function (r) {
    if (['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0) {
      const ids = cleanPhotos_(r.n).filter(function (x) { return x.t === 'photo'; }).map(function (x) { return x.id; }).slice(0, 3);
      if (ids.length) photos[r.n] = ids;
    }
  });
  const sealed = seal_({ rows: rows, today: iso_(new Date()), ebay: !!props.getProperty('EBAY_RT'), photos: photos }, officeToken_(props),
    Utilities.getUuid().replace(/-/g, ''));
  const token = props.getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/weekly_report.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
    payload: JSON.stringify({ ref: 'main', inputs: sealed }) });
  console.log('тижневий звіт: GitHub ' + r.getResponseCode());
  return r.getResponseCode() === 204;
}

// «виставив 3 124» → статус «Виставлено» (+ ціна в нотатки) — для тижневого звіту: що на продажу, а що лежить
function listedCommand_(msg, itemId) {
  const m = String(msg.text || '').trim().match(/^\/?(?:виставив|виставила)(?=\s|$)\s*(\d{1,4})?(?:\s+(\d+(?:[.,]\d{1,2})?))?/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID')) || !props.getProperty('LEDGER_ID')) return true;
  if (!m[1]) { notify_('Напиши так: «виставив 3 124» — номер у таблиці і ціна (ціну можна не писати).'); return true; }
  if (/(?:^|\s)(?:ka|ка|kleinanzeigen)(?=\s|$)|kleinanzeigen\.de\/s-anzeige/i.test(String(msg.text || ''))) return listedKa_(Number(m[1]), String(msg.text));
  // 16.10: виставив вручну — номер оголошення з посилання («виставив 4 168 https://www.ebay.de/itm/123…») → працює «🔁 Оновити»
  const link = String(msg.text || '').match(/ebay\.[a-z.]+\/itm\/(?:[^\s\/]+\/)?(\d{9,15})|(?:^|\s)(\d{12})(?:\s|$)/i);
  if (!itemId && link) itemId = link[1] || link[2];
  const sh = ledger_().getSheetByName('Угоди');
  const row = Number(m[1]) + LEDGER_FIRST - 1;
  const title = row <= sh.getLastRow() ? sh.getRange(row, COL.title).getValue() : '';
  if (!title) { notify_('У таблиці немає №' + m[1] + '.'); return true; }
  const st = sh.getRange(row, COL.status).getValue();
  if (['Продано', 'Повернено', 'Скасовано'].indexOf(st) >= 0) { notify_('№' + m[1] + ' — статус «' + st + '», не змінюю.'); return true; }
  sh.getRange(row, COL.status).setValue('Виставлено');
  if (m[2] && !(itemId && m[2] === itemId)) {   // 17.10: ціна, з якою виставлено, — щоб помітити зміну на eBay
    const lp = JSON.parse(props.getProperty('LISTED_PRICE') || '{}');
    lp[m[1]] = Number(m[2].replace(',', '.'));
    props.setProperty('LISTED_PRICE', JSON.stringify(lp));
  }
  if (m[2] || itemId) {
    const note = String(sh.getRange(row, COL.note).getValue() || '');
    sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'виставлено' + (m[2] && !(itemId && m[2] === itemId) ? ' за ' +
      m[2].replace(',', '.') + ' €' : '') + ' ' + Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + (itemId ? ' (eBay ' + itemId + ')' : ''));
  }
  if (!link && !msg._auto) notify_('🏷 №' + m[1] + ' «' + title + '» — виставлено' + (m[2] ? ' за ' + m[2] + ' €' : '') + '. Продаж на eBay чи через «Direkt kaufen» на KA запишу сам; продаси інакше (готівкою) — «продав ' +
          (m[2] || 'ціна') + ' ' + String(title).split(' ').slice(0, 2).join(' ') + '».');   // 18.10: де виставлено — неважливо (eBay бот знайде сам)
  else if (link) notify_('🏷 №' + m[1] + ' — виставлено, оголошення eBay ' + itemId + ' запам\'ятав: «продати ' + m[1] + '» → ✏️ правки → 🔁 Оновити.');
  return true;
}


/** 22.10 (користувач: «продаватимемо й на KA; продалось там — з eBay знімається само, і навпаки»): «виставив 5 ka 179
 *  [посилання KA]» — лот висить і на Kleinanzeigen. Ціну eBay (LISTED_PRICE) не чіпаємо. */
function listedKa_(n, text) {
  const r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  if (['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) >= 0) { notify_('№' + n + ' — статус «' + r.status + '», не змінюю.'); return true; }
  const ad = (text.match(/kleinanzeigen\.de\/s-anzeige\/(?:[^\/\s]+\/)?(\d{8,12})/i) || [])[1] || '';
  const price = ((text.replace(/https?:\/\/\S+/g, ' ').match(/(?:^|\s)(?:ka|ка|kleinanzeigen)\s+(\d+(?:[.,]\d{1,2})?)(?=\s|$)/i) || [])[1] || '').replace(',', '.');
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1;
  if (r.status !== 'Виставлено') sh.getRange(row, COL.status).setValue('Виставлено');
  setEvents_(n, price ? { ka: ad || 1, kaPrice: Number(price) } : { ka: ad || 1 });
  const note = String(sh.getRange(row, COL.note).getValue() || '');
  sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'на KA' + (price ? ' за ' + price + ' €' : '') + ' ' +
    Utilities.formatDate(new Date(), 'Europe/Berlin', 'dd.MM') + (ad ? ' (KA ' + ad + ')' : ''));
  notify_('🏷 №' + n + ' «' + r.title + '» — на Kleinanzeigen' + (price ? ' за ' + price + ' €' : '') + '.\n' +
    (itemIdOf_(n) ? 'Продасться на KA (Direkt kaufen) — з eBay зніму сам; продасться на eBay — нагадаю зняти з KA.'
      : 'Продав без листа KA (готівкою, самовивіз) — «продав ціна назва».'));
  return true;
}

/** «зняти 5» / кнопка «⏹ Зняти з eBay» — оголошення eBay: кількість −1, остання штука — завершити. */
function delistCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?зняти\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const id = itemIdOf_(n);
  if (!id) { notify_('Для №' + n + ' не знаю оголошення eBay — зніми вручну (Mein eBay → Verkaufen → Aktiv → «Beenden»).'); return true; }
  delist_(n, id, r.title);
  return true;
}

function delist_(n, id, title) {
  const props = PropertiesService.getScriptProperties(), asked = JSON.parse(props.getProperty('SYNC_ASKED') || '{}');
  asked['E' + n + ':' + id] = 1;   // «оголошення більше не активне» — не писати, ми самі зняли
  props.setProperty('SYNC_ASKED', JSON.stringify(capKeys_(asked, 200)));
  const code = ebayAct_({ action: 'delist', row: n, item_id: id, title: String(title || '') });
  if (code && code !== 204) notify_('⚠️ Не зміг зняти №' + n + ' з eBay (GitHub ' + code + ') — зніми вручну: Mein eBay → Verkaufen → Aktiv → «Beenden».');
}

/** Продаж записано: продано не на eBay, а лот висить на eBay — зняти (з листа KA — одразу; вручну «продав» — кнопкою, бо
 *  там могли записати й продаж з eBay); продано на eBay, а лот є на KA — нагадати зняти з KA. */
function soldElsewhere_(n, src, auto, wasListed) {
  const ev = events_()[n] || {};
  if (/ebay/i.test(String(src || ''))) {
    if (ev.ka) notify_('🟢 №' + n + ' продано на eBay — зніми оголошення на Kleinanzeigen, щоб не продати двічі.',
      { inline_keyboard: [[{ text: '📋 Мої оголошення KA', url: 'https://www.kleinanzeigen.de/m-meine-anzeigen.html' }]] });
    return;
  }
  const id = wasListed ? itemIdOf_(n) : '';
  if (!id) return;
  if (auto) { notify_('⏹ №' + n + ' продано на ' + (src || 'KA') + ' — знімаю з eBay.'); delist_(n, id, (rowByN_(n) || {}).title); }
  else notify_('№' + n + ' ще висить на eBay. Продав деінде — зніми, щоб не продати двічі:', btns_([['зняти', n]]));
}


// ------------------------------------------------------------------ захист покупок і нагадування (04.10)
// Посилка не йде → вчасно відкрити запит; прийшла → протестувати ДО підтвердження отримання (KA) і відгуку; продано →
// відправити; плюс заплановані справи. Строки: KA «Sicher bezahlen» — проблему можна заявити лише 10 днів від відправки,
// через 14 днів гроші самі йдуть продавцю; eBay — запит «Artikel nicht erhalten» / «nicht wie beschrieben» до 30 днів
// після останньої очікуваної дати доставки. Дати подій і що вже нагадано — у властивості LEDGER_EVENTS (рядок → {...}).
const LEDGER_TODO = [   // [дата, текст, повторювати кожні N днів]
  ['2026-10-15', 'HDD: повторний замір цін (8 ТБ росли +15–18% за тиждень на 03.10). Напиши Claude: «заміряй HDD».'],
  ['2026-10-17', 'ПК-бот: два тижні з 03.10 — перевірити живі картки (розбір, ціни деталей). Напиши Claude: «перевір ПК-бот».'],
  ['2026-10-25', 'Звірити базові ціни з реальними продажами (замір Terapeak 23–26.09 старіє, сторож бачить лише оголошення). ' +
    'Увійди в eBay у вбудованому браузері й напиши Claude: «звір ціни з продажами».', 30],
  ['2026-11-15', 'Thule-кріплення: сезонний замір (листопад–грудень). Напиши Claude: «заміряй Thule».']];
const SALES_UP = 8;   // продажів за 30 днів → час для варіанта А (бот публікує оголошення) і податкових порогів

function days_(from, to) { return Math.round((Date.parse(to) - Date.parse(from)) / 86400000); }
function addDays_(iso, n) {
  const d = new Date(Date.parse(iso) + n * 86400000);
  return ('0' + d.getUTCDate()).slice(-2) + '.' + ('0' + (d.getUTCMonth() + 1)).slice(-2);
}
// 18.10 (аудит): події всіх товарів були ОДНИМ записом LEDGER_EVENTS (~250 символів на товар), а межа Google — 9 КБ на
// запис: ~35 товарів — і «отримав», «відправив», нагадування перестали б працювати. Тепер — запис на товар (EV_<№>);
// старий спільний розкладається при першому збереженні. Без getProperties (прості заглушки в тестах) — як раніше.
function events_() {
  const p = PropertiesService.getScriptProperties();
  if (!p.getProperties) return JSON.parse(p.getProperty('LEDGER_EVENTS') || '{}');
  const all = p.getProperties(), ev = {};
  if (all.LEDGER_EVENTS) { try { Object.assign(ev, JSON.parse(all.LEDGER_EVENTS)); } catch (e) { console.log('LEDGER_EVENTS: ' + e); } }
  Object.keys(all).forEach(function (k) {
    if (k.indexOf('EV_') === 0) { try { ev[k.slice(3)] = JSON.parse(all[k]); } catch (e) { console.log(k + ': ' + e); } }
  });
  return ev;
}
function saveEvents_(ev, keys) {
  const p = PropertiesService.getScriptProperties();
  if (!p.getProperties) { p.setProperty('LEDGER_EVENTS', JSON.stringify(ev)); return; }
  const cur = p.getProperties(), out = {};
  (keys || Object.keys(ev)).forEach(function (n) {
    if (keys && ev[n] === undefined) { if (cur['EV_' + n] !== undefined) p.deleteProperty('EV_' + n); return; }
    const v = JSON.stringify(ev[n] || {});
    if (cur['EV_' + n] !== v) out['EV_' + n] = v;
  });
  if (Object.keys(out).length) p.setProperties(out, false);
  if (cur.LEDGER_EVENTS) p.deleteProperty('LEDGER_EVENTS');
}

/** 24.10 (користувач: «додав трек №1, а ранковий огляд знову „відправ №1“»): запис подій одного товару — свіжим читанням
 *  саме його й записом лише його. Раніше кожна зміна перезаписувала ВСІ змінені записи зі знімка, прочитаного на початку:
 *  команда в боті й щохвилинна обробка листів, що йшли одночасно, затирали одна одній щойно записане («трек» губився). */
function updEvent_(n, fn) {
  const p = PropertiesService.getScriptProperties();
  if (!p.getProperties || p.getProperty('LEDGER_EVENTS')) {   // прості заглушки / старий спільний запис — як раніше
    const ev = events_();
    ev[n] = fn(ev[n] || {}) || {};
    saveEvents_(ev);
    return ev[n];
  }
  let cur = {};
  try { cur = JSON.parse(p.getProperty('EV_' + n) || '{}') || {}; } catch (e) { console.log('EV_' + n + ': ' + e); }
  const next = fn(cur) || {};
  p.setProperty('EV_' + n, JSON.stringify(next));
  return next;
}

/** 18.10 (аудит): раз на добу — службові записи закритих угод (продано / повернено / скасовано). Правки, назви, ціни
 *  оголошень — одразу; фото, підсумок фото й події — через 90 днів після закриття (на випадок спору). Межа Google —
 *  500 КБ на всі записи разом; без прибирання фото за рік її б вичерпали. */
function pruneProps_() {
  const p = PropertiesService.getScriptProperties(), today = iso_(new Date());
  if (!p.getProperties || p.getProperty('PRUNE_DAY') === today) return 0;
  p.setProperty('PRUNE_DAY', today);
  const closed = {}, old = {};
  ledgerRows_().forEach(function (r) {
    if (['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0) return;
    closed[r.n] = 1;
    const d = r.sdate || r.date;
    if (d && days_(d, today) >= 90) old[r.n] = 1;
  });
  let n = 0;
  ['SELL_EDITS', 'SELL_TITLES', 'LISTED_PRICE', 'OFFER_PENDING'].forEach(function (k) {
    const m = JSON.parse(p.getProperty(k) || '{}'), before = Object.keys(m).length;
    Object.keys(m).forEach(function (row) { if (closed[row]) delete m[row]; });
    if (Object.keys(m).length !== before) { p.setProperty(k, JSON.stringify(m)); n += before - Object.keys(m).length; }
  });
  const pub = JSON.parse(p.getProperty('EBAY_PUB') || '{}'), now = Date.now();
  Object.keys(pub).forEach(function (row) { if (now - pub[row] > 86400000) delete pub[row]; });
  p.setProperty('EBAY_PUB', JSON.stringify(pub));
  const all = p.getProperties();
  Object.keys(all).forEach(function (k) {
    const m = k.match(/^(?:PH|PHS|EV)_(\d+)$/);
    if (m && old[m[1]]) { p.deleteProperty(k); n++; }
  });
  console.log('прибрано службових записів: ' + n);
  return n;
}

/** Об'єкт «ключ → 1» без кінця росте — лишаємо останні max ключів (порядок додавання). */
function capKeys_(obj, max) {
  const keys = Object.keys(obj);
  keys.slice(0, Math.max(0, keys.length - max)).forEach(function (k) { delete obj[k]; });
  return obj;
}
function markEvent_(n, key, val) {
  updEvent_(n, function (e) {
    if (key === 'rem') { e.rem = e.rem || {}; e.rem[val] = 1; } else e[key] = val;
    return e;
  });
}

function testTip_(cat) {
  return {
    'RAM': 'MemTest86 з флешки або TestMem5/OCCT у Windows — хоча б 1 повний прохід; наклейки = назва (обсяг, DDR, U/S, ' +
      'без R/E); у BIOS або CPU-Z — повний обсяг і частота',
    'Консоль': 'увімкни, онови систему, перевір диск (якщо є), контролер, вентилятор і шум; серійник на коробці = на консолі; ' +
      'акаунт продавця видалено',
    'ПК': 'стрес-тест 15 хв (OCCT або FurMark), температури, усі порти; збіг деталей з описом (CPU-Z, GPU-Z)'
  }[cat] || 'перевір, що все працює і відповідає опису (фото, модель, комплект)';
}

// Строк, до якого ще можна заявити проблему: KA — 10 днів від відправки (дата відправки невідома — від покупки, обережніше)
function claimLine_(r, e) {
  if (r.src === 'Kleinanzeigen') {
    return 'Проблему в «Sicher bezahlen» можна заявити лише до ' + addDays_(e.shipped || r.date, 10) +
      ' (10 днів від ' + (e.shipped ? 'відправки' : 'покупки') + '). Не підтверджуй отримання, поки не перевірив — після ' +
      'підтвердження гроші одразу йдуть продавцю.';
  }
  return 'Якщо не так — запит «nicht wie beschrieben» у Mein eBay → Käufe (до 30 днів після доставки). Відгук — лише після перевірки.';
}

function rowByN_(n) { return ledgerRows_().filter(function (r) { return r.n === n; })[0] || null; }

function gotNotice_(row) {
  const r = rowByN_(row - LEDGER_FIRST + 1);
  if (!r || r.src === 'Самовивіз Гамбург') return;
  const e = events_()[r.n] || {};
  notify_('📦 №' + r.n + ' «' + r.title + '» отримано. Протестуй протягом 1–2 днів: ' + testTip_(r.cat) + '.\n' + claimLine_(r, e) +
          '\nПеревірив — «перевірив ' + r.n + '», щось не так — «проблема ' + r.n + '».', btns_([['перевірив', r.n], ['проблема', r.n], ['назад', r.n]]));
  markEvent_(r.n, 'rem', 'test0');
  try {   // 17.10: фото з оголошення продавця — звірити, чи прийшло саме те
    const link = String(ledger_().getSheetByName('Угоди').getRange(r.n + LEDGER_FIRST - 1, COL.link).getValue() || '');
    if (/^\d{9,15}$/.test(r.id) || /kleinanzeigen\.de\/s-anzeige|ebay\.[a-z.]+\/itm\//.test(link)) {
      sellDispatch_({ mode: 'got', row: r.n, title: String(r.title), id: /^\d{9,15}$/.test(r.id) ? r.id : '', link: link,
        pn: (titleSpec_(r.title).parts || [])[0] || '', rt: PropertiesService.getScriptProperties().getProperty('EBAY_RT') || '' });
    }
  } catch (e) { console.log('фото продавця: ' + e); }
}

/** Чисті правила: рядки обліку + події → {lines, marks: [[n, ключ]], got: [n, ...] (без дати отримання — ставимо сьогодні)}. */
function dueReminders_(rows, ev, today) {
  const lines = [], marks = [], got = [];
  const once = function (n, key, text) {
    if (((ev[n] || {}).rem || {})[key]) return false;
    lines.push(text); marks.push([n, key]); return true;
  };
  rows.forEach(function (r) {
    const e = ev[r.n] || {}, rem = e.rem || {}, name = '№' + r.n + ' «' + String(r.title).slice(0, 60) + '»';
    if (!r.date || r.src === 'Самовивіз Гамбург') return;
    if (r.status === 'Оплачено' || r.status === 'В дорозі') {
      const base = e.shipped || r.date, d = days_(base, today), from = e.shipped ? 'від відправки' : 'від покупки';
      // 13.10: коротко — строк і що зробити; «отримав N» — кнопкою під оглядом
      const tail = e.track ? ' Трек: ' + trackLink_({ num: e.track, carrier: e.carrier }) : ' Трек — «трек ' + r.n + ' номер».';
      if (r.src === 'Kleinanzeigen') {
        if (d >= 8) once(r.n, 'ka8', '⚠️ ' + name + ' — ' + d + ' дн. ' + from + ', не отримано: «Problem melden» у KA до ' +
          addDays_(base, 10) + ', на 14-й день гроші самі підуть продавцю.' + tail);
        else if (d >= 5 && !rem.ka8) once(r.n, 'ka5', '📦 ' + name + ' — ' + d + ' дн. ' + from + ', посилки ще немає: напиши продавцю ' +
          '(проблему в KA — до ' + addDays_(base, 10) + ').' + tail);
      } else {
        if (d >= 20) once(r.n, 'eb20', '⚠️ ' + name + ' — ' + d + ' дн. без доставки: «Artikel nicht erhalten» у Mein eBay → Käufe ' +
          '(до 30 днів після очікуваної доставки).' + tail);
        else if (d >= 10 && !rem.eb20) once(r.n, 'eb10', '📦 ' + name + ' — ' + d + ' дн. ' + from + ', не доставлено: напиши продавцю, ' +
          'після очікуваної дати — «Artikel nicht erhalten».' + tail);
      }
    } else if (r.status === 'Отримано') {
      if (!e.got) got.push(r.n);
      const d = e.got ? days_(e.got, today) : 0, act = ' Перевірив — «перевірив ' + r.n + '», не так — «проблема ' + r.n + '».';
      if (!rem.test0) once(r.n, 'test0', '🧪 ' + name + ' отримано — протестуй: ' + testTip_(r.cat) + '. ' + claimLine_(r, e) + act);
      else if (d >= 2) once(r.n, 'test2', '🧪 ' + name + ' отримано ' + d + ' дн. тому, ще не перевірено. ' + claimLine_(r, e) + act);
    } else if (r.status === 'Продано' && e.sent && e.outTrack && !e.outDelivered) {
      if (days_(e.sent, today) >= 7) once(r.n, 'out7', '📦 ' + name + ' — посилка покупцю йде вже ' + days_(e.sent, today) +
        ' дн. і досі не доставлена. Глянь трек: ' + trackLink_({ num: e.outTrack, carrier: e.outCarrier }) + ' .');
    } else if (r.status === 'Продано' && r.sdate && !e.sent) {
      const d = days_(r.sdate, today), act = ' Відправив — «відправив ' + r.n + '».';
      if (d < 1 || d > 7) return;
      if (d >= 2 && rem.ship1) once(r.n, 'ship2', '📮 ' + name + ' продано ' + d + ' дн. тому — досі не відправлено? Запізнення = погана ' +
        'оцінка і ризик скасування.' + act);
      else if (!rem.ship1) once(r.n, 'ship1', '📮 ' + name + ' продано — відправ і завантаж трек-номер в eBay.' + act);
    }
  });
  const sold30 = rows.filter(function (r) { return r.status === 'Продано' && r.sdate && days_(r.sdate, today) <= 30; }).length;
  if (sold30 >= SALES_UP) once('_', 'salesup', '📈 Продажі пішли: ' + sold30 + ' за 30 днів. Час для двох відкладених речей — бот сам ' +
    'публікує оголошення eBay (варіант А) і податкові пороги (DAC7: 30 продажів або 2 000 € на рік). Напиши Claude.');
  return { lines: lines, marks: marks, got: got };
}

/** Заплановані справи (LEDGER_TODO + «нагадай») на сьогодні → {lines, marks}. Повторювані — раз на кожен період. */
function dueTodos_(todos, ev, today) {
  const lines = [], marks = [], done = (ev._ || {}).rem || {};
  todos.forEach(function (t) {
    const d = days_(t[0], today);
    if (d < 0 || (!t[2] && d > 14)) return;   // давнє одноразове (напр., після перерви) — не засипаємо
    const key = 'todo:' + t[0] + ':' + String(t[1]).slice(0, 24) + (t[2] ? ':' + Math.floor(d / t[2]) : '');
    if (!done[key]) { lines.push('📅 ' + t[1]); marks.push(['_', key]); }
  });
  return { lines: lines, marks: marks };
}

function userTodos_() { return JSON.parse(PropertiesService.getScriptProperties().getProperty('USER_TODO') || '[]'); }

// 13.10 (крок 8): «☀️ Ранковий огляд» замість «На сьогодні» з довгими абзацами. Зверху — стан одним поглядом (гроші,
// посилки, на руках), далі «Зробити сьогодні» коротко з кнопками (щодня, поки не зроблено: протестувати, виставити,
// відправити), «Увага» — строки, що спливають (посилка не йде, захист KA / eBay; як і раніше — раз), і нагадування.
const WARN_KEYS = ['ka5', 'ka8', 'eb10', 'eb20', 'out7', 'salesup'];

const MONTHS_UK_ = ['січень', 'лютий', 'березень', 'квітень', 'травень', 'червень', 'липень', 'серпень', 'вересень', 'жовтень',
  'листопад', 'грудень'];

function moneyNow_(rows, exps, today) {
  const sum = function (list, f) { return list.reduce(function (a, r) { return a + (Number(f(r)) || 0); }, 0); };
  const sold = rows.filter(function (r) { return r.status === 'Продано' && r.sprice != null; });
  const open = rows.filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; });
  const received = sum(sold, function (r) { return r.net != null ? r.net : r.sprice; });
  const bought = sum(rows.filter(function (r) { return ['Скасовано', 'Повернено'].indexOf(r.status) < 0; }), function (r) { return r.spent; });
  const month = sum(sold.filter(function (r) { return String(iso_(r.sdate)).slice(0, 7) === today.slice(0, 7); }),
    function (r) { return r.profit != null ? r.profit : r.sprice - (r.spent || 0); });
  return { cash: received - bought - sum(exps, function (x) { return x.amount; }), stock: sum(open, function (r) { return r.spent; }),
           month: month, open: open.length };
}

/** Чисте: рядки, події, сьогодні, попередження/нагадування (рядки), витрати → {text, markup} або null (нема що робити). */
function morningDigest_(rows, ev, today, warn, todos, exps, got) {
  const eur = function (x) { return (x < 0 ? '−' : x > 0 ? '+' : '') + Math.abs(Math.round(x)) + ' €'; };
  const name = function (r) { return '№' + r.n + ' «' + h_(String(r.title).slice(0, 34).trim()) + '»'; };
  const acts = [], btn = [];
  rows.forEach(function (r) {
    const e = ev[r.n] || {};
    if (r.status === 'Отримано') {
      const d = e.got ? days_(e.got, today) : 0;
      acts.push('🧪 Протестуй ' + name(r) + (d ? ' — ' + d + ' дн.' : '') +
                (r.src === 'Kleinanzeigen' ? ' · проблему в KA — до ' + addDays_(e.shipped || r.date, 10) : ''));
      btn.push(['перевірив', r.n]);
    } else if (r.status === 'Перевірено') {
      acts.push('💶 Виставити ' + name(r));
      btn.push(['продати', r.n]);
    } else if (r.status === 'Продано' && r.sdate && !e.sent && !e.outTrack && days_(r.sdate, today) <= 7) {
      const d = days_(r.sdate, today);
      acts.push('📮 Відправ ' + name(r) + ' — продано ' + (d === 0 ? 'сьогодні' : d === 1 ? 'вчора' : d + ' дн. тому'));
      btn.push(['відправив', r.n]);
    } else if (r.status === 'Проблема') {
      acts.push('🚩 ' + name(r) + ' — проблема: заявлено продавцю / eBay / KA?');
    }
  });
  if (!acts.length && !warn.length && !todos.length) return null;
  const m = moneyNow_(rows, exps, today);
  const pin = rows.filter(function (r) { return ['Оплачено', 'В дорозі'].indexOf(r.status) >= 0; }).length;
  const pout = rows.filter(function (r) { const e = ev[r.n] || {}; return r.status === 'Продано' && e.sent && !e.outDelivered; }).length;
  // 24.10 (користувач: «як зрозуміти „гроші зараз −577 · у товарі 632 · за місяць +134“?»): словами, що це означає
  const out = ['☀️ <b>Ранковий огляд</b> · ' + today.slice(8, 10) + '.' + today.slice(5, 7),
    '💶 ' + (m.cash < 0 ? 'Вкладено з кишені ' + Math.abs(Math.round(m.cash)) + ' €' : 'На руках грошей +' + Math.round(m.cash) + ' €') +
      ', з них у товарі ' + Math.round(m.stock) + ' € (за ціною купівлі)' +
      (m.stock ? ' → продаси за ціною купівлі — буде ' + eur(m.cash + m.stock) : ''),
    '📈 Прибуток за ' + MONTHS_UK_[Number(today.slice(5, 7)) - 1] + ': ' + eur(m.month),
    '🗂 На руках ' + m.open + (pin || pout ? ' · 📦 посилки: ' + pin + ' до тебе, ' + pout + ' від тебе' : '')];
  if (acts.length) out.push('', '<b>✅ Зробити сьогодні</b>', acts.slice(0, 8).map(function (a, i) { return (i + 1) + '. ' + a; }).join('\n') +
                            (acts.length > 8 ? '\n… ще ' + (acts.length - 8) + ' — «на руках»' : ''));
  if (warn.length) out.push('', '<b>⚠️ Увага</b>', '<blockquote>' + warn.map(h_).join('\n\n') + '</blockquote>');
  if (todos.length) out.push('', h_(todos.join('\n')));
  (got || []).forEach(function (n) { if (!btn.some(function (b) { return b[1] === n; })) btn.push(['отримав', n]); });
  const kb = btn.length ? btns_(btn.slice(0, 8)) : { inline_keyboard: [] };
  kb.inline_keyboard.push([PARCELS_BTN, { text: '📒 Облік', callback_data: 'k|облік' }]);
  return { text: out.join('\n'), markup: kb };
}

// Щодня з 10:00 за Берліном — «☀️ Ранковий огляд», лише якщо є що робити
function remindersIfDue_(props, now) {
  const key = Utilities.formatDate(now, 'Europe/Berlin', 'yyyy-MM-dd');
  if (Number(Utilities.formatDate(now, 'Europe/Berlin', 'H')) < 10 || props.getProperty('REMIND_SENT') === key) return false;
  props.setProperty('REMIND_SENT', key);   // спершу ставимо — помилка нижче не засипле повторами кожні 15 хв
  const rows = ledgerRows_().map(function (r) {   // 31.10: продане / виставлене — назвою нашого оголошення
    return ['Продано', 'Виставлено'].indexOf(r.status) >= 0 ? Object.assign({}, r, { title: listTitle_(r.n, r.title) }) : r;
  }), ev = events_();
  const a = dueReminders_(rows, ev, key), b = dueTodos_(LEDGER_TODO.concat(userTodos_()), ev, key);
  a.got.forEach(function (n) { ev[n] = updEvent_(n, function (e) { e.got = key; return e; }); });
  a.marks.concat(b.marks).forEach(function (m) {
    ev[m[0]] = updEvent_(m[0], function (e) { e.rem = e.rem || {}; e.rem[m[1]] = 1; return e; });
  });
  const gone = [];
  // закриті рядки більше не потрібні. 26.10 (користувач: «№1 давно доставлено, а щоранку „відправ №1“, потім сам
  // виправляє»): події проданого стирались одразу після доставки — і ранковий огляд того ж ранку (статус у таблиці лишається
  // «Продано») знову бачив «не відправлено», а звірка з eBay о 11:00 записувала відправку й доставку наново. Тепер подію
  // проданого тримаємо до кінця строку повернення (30 днів від продажу); запис на товар окремий (EV_<№>), місця вистачає.
  rows.forEach(function (r) {
    if (ev[r.n] && (['Повернено', 'Скасовано'].indexOf(r.status) >= 0 ||
        (r.status === 'Продано' && r.sdate && days_(r.sdate, key) > 30))) { delete ev[r.n]; gone.push(r.n); }
  });
  if (gone.length) saveEvents_(ev, gone);
  // протестувати / відправити — тепер щоденні пункти «Зробити»; у «Увага» лише строки, що спливають
  const warn = a.lines.filter(function (l, i) { return WARN_KEYS.indexOf(a.marks[i][1]) >= 0; });
  const waiting = a.marks.filter(function (m) { return ['ka5', 'ka8', 'eb10', 'eb20'].indexOf(m[1]) >= 0; })
    .map(function (m) { return m[0]; });   // посилка не йде → кнопка «📦 Отримав», якщо вже прийшла
  let exps = [];
  try { exps = expenseRows_(); } catch (e) { exps = []; }
  const d = morningDigest_(rows, ev, key, warn, b.lines, exps, waiting);
  if (d) notify_(d.text, d.markup, 'HTML');
  return !!d;
}

// «отримав 3» / «перевірив 3» / «проблема 3» / «відправив 3»
function statusCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?(отримав|отримала|перевірив|перевірила|проблема|відправив|відправила|трек)(?=\s|$)\s*(\d{1,4})?(?:\s+([\s\S]{4,80}))?/i);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID')) || !props.getProperty('LEDGER_ID')) return true;
  const cmd = m[1].toLowerCase().replace(/ла$/, 'в');
  if (!m[2]) { notify_('Напиши з номером у таблиці: «' + cmd + ' 3»' + (cmd === 'трек' ? ' і трек-номер: «трек 3 00340434…».' : '.')); return true; }
  const n = Number(m[2]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1, today = iso_(new Date());
  const e = events_()[n] || {}, name = '№' + n + ' «' + (cmd === 'відправив' || cmd === 'трек' ? listTitle_(n, r.title) : r.title) + '»';
  const t = trackArg_(m[3]);
  if (cmd === 'відправив') {
    if (r.status !== 'Продано') { notify_(name + ' — статус «' + r.status + '», а «відправив» — для проданого.'); return true; }
    if (e.handed) {   // записав «з рук», а насправді відправив — пакування за замовчуванням, доставку стежимо
      setEvents_(n, { handed: undefined, outDelivered: undefined });
      if (Number(sh.getRange(row, COL.pack).getValue()) === 0) sh.getRange(row, COL.pack).setValue('');
    }
    setEvents_(n, t ? { sent: today, outTrack: t.num, outCarrier: t.carrier } : { sent: today });
    // 06.11 (користувач: «раніше він сам підтягував трек з eBay»): продаж на eBay без треку — звірка зараз, трек із замовлення
    const rt = props.getProperty('EBAY_RT') || '';
    const pull = !t && !e.outTrack && rt && /ebay/i.test(String(sh.getRange(row, COL.sto).getValue())) &&
      sellDispatch_({ mode: 'sync', rt: rt, rows: rowsForGithub_(openRowsNotes_()), sign: signKey_() }) === 204;
    notify_('📮 ' + name + ' — відправлено, більше не нагадую.' + (t ? ' Коли покупець отримає — напишу.'
      : pull ? ' Трек візьму з eBay сам — напишу за хвилину-дві. Етикетка не з eBay — «трек ' + n + ' номер».'
      : ' Додай трек — «трек ' + n + ' номер», і я скажу, коли покупець отримає.') + shipToEbay_(n, r.title, t), t ? trackButton_(t) : null);
    return true;
  }
  if (cmd === 'трек') {
    if (!t) { notify_('Не бачу трек-номера. Напиши так: «трек ' + n + ' 00340434…» (можна з перевізником: «трек ' + n + ' hermes H100…»).'); return true; }
    if (r.status === 'Продано') {
      setEvents_(n, { outTrack: t.num, outCarrier: t.carrier, sent: e.sent || today });
      notify_('📮 ' + name + ' — трек посилки покупцю: ' + (t.carrier || '') + ' ' + t.num + '. Коли покупець отримає — напишу.' +
              shipToEbay_(n, r.title, t), trackButton_(t));
      return true;
    }
    if (['Повернено', 'Скасовано'].indexOf(r.status) >= 0) { notify_(name + ' — статус «' + r.status + '», не змінюю.'); return true; }
    setEvents_(n, { track: t.num, carrier: t.carrier, shipped: e.shipped || today });
    if (r.status === 'Оплачено') sh.getRange(row, COL.status).setValue('В дорозі');
    notify_('📦 ' + name + ' — трек ' + (t.carrier || '') + ' ' + t.num + ' записав. Листи перевізника про доставку тепер ' +
            'зараховуються самі.', trackButton_(t));
    return true;
  }
  if (['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) >= 0) { notify_(name + ' — статус «' + r.status + '», не змінюю.'); return true; }
  snapshot_(n, r.status);
  if (cmd === 'отримав') {
    sh.getRange(row, COL.status).setValue('Отримано');
    markEvent_(n, 'got', today);
    if (r.src === 'Самовивіз Гамбург') notify_('📦 ' + name + ' — отримано.', btns_([['назад', n]]));
    else { gotNotice_(row); }
  } else if (cmd === 'перевірив') {
    sh.getRange(row, COL.status).setValue('Перевірено');
    markEvent_(n, 'tested', today);
    notify_('✅ ' + name + ' перевірено. ' + (r.src === 'Kleinanzeigen' ? 'Тепер можна підтвердити отримання в KA. ' :
            'Залиш продавцю відгук на eBay (Mein eBay → Käufe → «Bewertung abgeben»). ') + 'Продати — «продати ' + n + '».',
            btns_([['продати', n], ['назад', n]]));
  } else {
    sh.getRange(row, COL.status).setValue('Проблема');
    notify_('🚩 ' + name + ' — статус «Проблема». Що робити:\n' + (r.src === 'Kleinanzeigen'
      ? '• Не підтверджуй отримання. У KA → «Sicher bezahlen» → замовлення → «Problem melden» — до ' + addDays_(e.shipped || r.date, 10) +
        ' (10 днів від ' + (e.shipped ? 'відправки' : 'покупки') + '); фото/відео дефекту, номер треку.\n• Паралельно напиши продавцю — ' +
        'часто погоджуються на повернення.'
      : '• Mein eBay → Käufe → цей товар → «Artikel zurückgeben» / «Problem melden» → «nicht wie beschrieben» (до 30 днів ' +
        'після доставки); фото/відео дефекту. Продавець має 3 робочі дні, далі можна попросити eBay втрутитися.\n' +
        '• Відгук — лише після вирішення.') + '\nЦе не юридична порада — лише як працює захист покупця.', btns_([['назад', n]]));
  }
  return true;
}

/** 19.10 (користувач: «випадково натиснув „отримав“ на №10 — як повернути? все працює тільки в один бік?»): перед
 *  кожною зміною статусу — знімок (статус і події рядка). «назад N» / «↩️ Скасувати» повертає як було (один крок). */
function snapshot_(n, status) {
  updEvent_(n, function (e) {
    const cur = Object.assign({}, e);
    delete cur.undo;
    return Object.assign(e, { undo: { st: status, ev: cur } });
  });
}

const STATUS_LIST = ['Оплачено', 'В дорозі', 'Отримано', 'Перевірено', 'Виставлено', 'Продано', 'Повернено', 'Скасовано', 'Проблема'];

/** «назад 10» — скасувати останню зміну статусу; «статус 10 оплачено» — поставити будь-який статус. */
function undoCommand_(msg) {
  const t = String(msg.text || '').trim();
  if (moveSaleCommand_(t) || pendingSaleCommand_(t) || feedbackCommand_(t)) return true;
  const m = t.match(/^\/?(?:назад|скасуй|відміни)\s+(\d{1,4})$/i), s = t.match(/^\/?статус\s+(\d{1,4})\s+(.{3,20})$/i);
  if (!m && !s) return false;
  const n = Number((m || s)[1]), r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + '.'); return true; }
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1, name = '№' + n + ' «' + r.title + '»';
  if (s) {
    const want = s[2].trim().toLowerCase(), st = STATUS_LIST.filter(function (x) { return x.toLowerCase().indexOf(want) === 0; })[0];
    if (!st) { notify_('Такого статусу немає. Можна: ' + STATUS_LIST.join(', ') + '.'); return true; }
    snapshot_(n, r.status);
    sh.getRange(row, COL.status).setValue(st);
    notify_('✏️ ' + name + ': статус «' + r.status + '» → «' + st + '».', btns_([['назад', n]]));
    return true;
  }
  const ev = events_(), u = (ev[n] || {}).undo;
  if (!u) { notify_('Для ' + name + ' немає що скасовувати. Постав статус сам: «статус ' + n + ' Оплачено» (можна: ' + STATUS_LIST.join(', ') + ').'); return true; }
  updEvent_(n, function () { return u.ev || {}; });
  sh.getRange(row, COL.status).setValue(u.st);
  notify_('↩️ ' + name + ': повернув статус «' + u.st + '» (було «' + r.status + '»). Інший — «статус ' + n + ' …».');
  return true;
}

// «нагадай 20.10 текст» → нагадування того дня о 10:00; «нагадування» — список запланованого
function todoCommand_(msg) {
  const text = String(msg.text || '').trim();
  const list = /^\/?нагадування(?=\s|$)/i.test(text);
  const m = text.match(/^\/?нагадай(?=\s|$)\s*(\d{1,2})\.(\d{1,2})(?:\.(\d{2,4}))?\s+([\s\S]{2,300})$/i);
  if (!list && !/^\/?нагадай(?=\s|$)/i.test(text)) return false;
  const props = PropertiesService.getScriptProperties();
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID'))) return true;
  const today = iso_(new Date());
  if (list) {
    const ev = events_(), done = (ev._ || {}).rem || {};
    const items = LEDGER_TODO.concat(userTodos_()).filter(function (t) { return t[2] || days_(t[0], today) <= 0; })
      .map(function (t) {
        const next = t[2] && days_(t[0], today) > 0 ? iso_(new Date(Date.parse(t[0]) + Math.ceil(days_(t[0], today) / t[2]) * t[2] * 86400000)) : t[0];
        return [next, t[1] + (t[2] ? ' (кожні ' + t[2] + ' дн.)' : '')];
      })
      .sort(function (a, b) { return a[0] < b[0] ? -1 : 1; });
    notify_(items.length ? '📅 Заплановано:\n' + items.map(function (t) { return '• ' + addDays_(t[0], 0) + ' — ' + t[1]; }).join('\n')
      : 'Нічого не заплановано. Додай: «нагадай 20.10 текст».');
    return true;
  }
  if (!m) { notify_('Напиши так: «нагадай 20.10 забрати посилку» — дата і текст.'); return true; }
  let y = m[3] ? Number(m[3].length === 2 ? '20' + m[3] : m[3]) : Number(today.slice(0, 4));
  let iso = y + '-' + ('0' + m[2]).slice(-2) + '-' + ('0' + m[1]).slice(-2);
  if (isNaN(Date.parse(iso)) || Number(m[2]) > 12 || Number(m[1]) > 31) { notify_('Не зрозумів дату «' + m[1] + '.' + m[2] + '».'); return true; }
  if (!m[3] && iso < today) iso = (y + 1) + iso.slice(4);
  const todos = userTodos_().filter(function (t) { return days_(t[0], today) > -15; });   // давні прибираємо
  todos.push([iso, m[4].trim()]);
  props.setProperty('USER_TODO', JSON.stringify(todos.slice(-40)));
  notify_('📅 Нагадаю ' + addDays_(iso, 0) + (iso.slice(0, 4) !== today.slice(0, 4) ? '.' + iso.slice(0, 4) : '') + ' о 10:00: ' + m[4].trim());
  return true;
}


// ------------------------------------------------------------------ витрати (04.10)
// Обладнання (стенд для тесту пам'яті), пакування, пересилка — не товар: окремий аркуш «Витрати», а в «Підсумку» —
// «Витрати» і «Прибуток після витрат». Команда в будь-якому з ботів: «витрата 50 стенд MSI для тесту RAM».
const EXP_SHEET = 'Витрати', EXP_FIRST = 3, EXP_LABEL = 'Витрати (обладнання, пакування, пересилка), €';

function expenseCategory_(t) {
  t = String(t || '');
  if (/пакуван|коробк|плівк|скотч|пупир|karton|luftpolster|verpack/i.test(t)) return 'Пакування';
  if (/пошт|пересил|dhl|hermes|dpd|gls|porto|марк/i.test(t)) return 'Пересилка';
  return 'Обладнання';
}

/** Аркуш «Витрати» (створює, якщо немає) + два рядки в «Підсумку» під основними цифрами. */
function expensesSheet_(ss) {
  let sh = ss.getSheetByName(EXP_SHEET);
  if (sh) return sh;
  sh = ss.insertSheet(EXP_SHEET);
  sh.getRange('A1').setValue('Витрати — обладнання, пакування, пересилка (не товар)').setFontSize(14).setFontWeight('bold');
  sh.getRange(2, 1, 1, 5).setValues([['Дата', 'Що', 'Сума, €', 'Категорія', 'Нотатки']]).setFontWeight('bold')
    .setFontColor('#FFFFFF').setBackground('#1F3864');
  [90, 320, 90, 110, 260].forEach(function (w, i) { sh.setColumnWidth(i + 1, w); });
  sh.setFrozenRows(2);
  sh.getRange('A3:A1000').setNumberFormat('dd.mm.yyyy');
  sh.getRange('C3:C1000').setNumberFormat(EUR_FMT);
  const sum = ss.getSheetByName('Підсумок');
  if (sum) {
    // одразу під «Середньо днів до продажу» (рядок 11); зайнято (таблицю правили вручну) — нижче за все
    const r = sum.getRange(12, 1).getValue() === '' && sum.getRange(13, 1).getValue() === '' ? 12 : sum.getLastRow() + 2;
    sum.getRange(r, 1).setValue(EXP_LABEL);
    sum.getRange(r, 2).setFormula("=SUM('" + EXP_SHEET + "'!C" + EXP_FIRST + ':C)').setNumberFormat(EUR_FMT)
      .setFontWeight('bold').setBackground('#F2F2F2');
    sum.getRange(r + 1, 1).setValue('Прибуток після витрат, €');
    sum.getRange(r + 1, 2).setFormula('=B9-B' + r).setNumberFormat(EUR_FMT).setFontWeight('bold').setBackground('#F2F2F2');
  }
  return sh;
}

function addExpense_(d) {
  const sh = expensesSheet_(ledger_());
  const n = Math.max(sh.getLastRow() - EXP_FIRST + 1, 1);
  const vals = sh.getRange(EXP_FIRST, 2, n, 1).getValues();
  let r = EXP_FIRST;
  for (let i = vals.length - 1; i >= 0; i--) if (vals[i][0] !== '') { r = EXP_FIRST + i + 1; break; }
  sh.getRange(r, 1, 1, 5).setValues([[d.date || new Date(), d.title, d.amount, d.cat || expenseCategory_(d.title), d.note || '']]);
  return r;
}

/** Рядки аркуша «Витрати»: [{amount, cat}] (порожні — без суми — пропускаємо). */
function expenseRows_() {
  const sh = ledger_().getSheetByName(EXP_SHEET);
  if (!sh || sh.getLastRow() < EXP_FIRST) return [];
  return sh.getRange(EXP_FIRST, 3, sh.getLastRow() - EXP_FIRST + 1, 2).getValues()
    .filter(function (r) { return Number(r[0]); })
    .map(function (r) { return { amount: Number(r[0]), cat: String(r[1] || 'Інше') }; });
}

/** «облік» (11.10): кожен продаж — куплено → продано → заробив; разом виручка, собівартість, витрати на продаж,
 *  операційні витрати по категоріях і підсумок (скільки ще до нуля, якщо в мінусі). */
function h_(x) { return String(x == null ? '' : x).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;'); }

/** «облік» (HTML). 14.10 (крок 8): блоки через порожній рядок — гроші зверху, продажі з деталями в цитаті, товар і витрати. */
function ledgerSummary_(rows, exps) {
  const e = function (x) { return (Math.round(x * 100) / 100).toFixed(2) + ' €'; };
  const sgn = function (x) { return (x >= 0 ? '+' : '−') + e(Math.abs(x)); };
  const sold = rows.filter(function (r) { return r.status === 'Продано' && r.sprice != null; });
  const open = rows.filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; });
  const sum = function (list, f) { return list.reduce(function (a, r) { return a + (Number(f(r)) || 0); }, 0); };
  const revenue = sum(sold, function (r) { return r.sprice; }), cost = sum(sold, function (r) { return r.spent; });
  const profit = sum(sold, function (r) { return r.profit != null ? r.profit : (r.net != null ? r.net : r.sprice) - (r.spent || 0); });
  const sellCosts = revenue - cost - profit;   // пересилка покупцю, пакування, комісія
  const expTotal = sum(exps, function (x) { return x.amount; });
  const net = profit - expTotal;
  // 11.10: гроші загалом — отримано з продажів мінус усі купівлі (без скасованих) мінус витрати
  const received = sum(sold, function (r) { return r.net != null ? r.net : r.sprice; });
  const bought = sum(rows.filter(function (r) { return ['Скасовано', 'Повернено'].indexOf(r.status) < 0; }), function (r) { return r.spent; });
  const stock = sum(open, function (r) { return r.spent; });
  const cash = received - bought - expTotal;
  // 24.10: як у ранковому огляді — словами («вкладено з кишені», «у товарі за ціною купівлі»)
  const money = ['💶 ' + (cash < 0 ? 'Вкладено з кишені: <b>' + e(-cash) + '</b>' : 'Грошей у плюсі: <b>' + sgn(cash) + '</b>') +
    (stock ? ' · з них у товарі ' + e(stock) + ' (за ціною купівлі) → продаси за ціною купівлі — ' + sgn(cash + stock) : ''),
    '📊 Разом: ' + (expTotal ? sgn(profit) + ' − ' + e(expTotal) + ' = ' : '') + '<b>' + sgn(net) + '</b>' +
    (net < 0 ? ' — до нуля ще ' + e(-net) : '')];
  if (business_() && net > 0) {   // 13.10: Kleingewerbe — податок на прибуток (оцінка; точна ставка — від зарплати)
    money.push('🏛 Податок на прибуток (~' + Math.round(TAX_RATE * 100) + '%): ≈ −' + e(net * TAX_RATE) + ' → лишається ≈ ' + e(net * (1 - TAX_RATE)));
  }
  let sales = '💰 Продажів ще немає';
  if (sold.length) {
    const det = [];
    if (sellCosts > 0.005) det.push('пересилка покупцям і пакування: −' + e(sellCosts));
    det.push('заробив на товарі: ' + sgn(profit) + (cost ? ' (' + (profit >= 0 ? '+' : '') + Math.round(100 * profit / cost) + '%)' : ''));
    sold.slice().sort(function (a, b) { return String(b.sdate).localeCompare(String(a.sdate)); }).slice(0, 5).forEach(function (r) {
      const p = r.profit != null ? r.profit : r.sprice - (r.spent || 0);
      const d = r.date && r.sdate ? days_(r.date, r.sdate) : null;
      det.push('• №' + r.n + ' ' + h_(String(r.title).slice(0, 36).trim()) + ': ' + e(r.spent || 0) + ' → ' + e(r.sprice) + ' = ' + sgn(p) +
               (d != null && d >= 0 ? ' · ' + d + ' дн.' : ''));
    });
    if (sold.length > 5) det.push('… ще ' + (sold.length - 5) + ' — у таблиці');
    sales = '💰 Продано: ' + sold.length + ' шт за ' + e(revenue) + ' (куплено за ' + e(cost) + ')\n<blockquote>' + det.join('\n') + '</blockquote>';
  }
  const stockLines = ['📦 На руках: ' + open.length + ' шт, у товарі ' + e(stock)];
  if (expTotal) {
    const byCat = {};
    exps.forEach(function (x) { byCat[x.cat] = (byCat[x.cat] || 0) + x.amount; });
    stockLines.push('🧾 Витрати: ' + e(expTotal) + ' (' + Object.keys(byCat).sort(function (a, b) { return byCat[b] - byCat[a]; })
      .map(function (c) { return h_(String(c).toLowerCase()) + ' ' + e(byCat[c]); }).join(' · ') + ')');
  }
  return ['📒 <b>Облік</b>', money.join('\n'), sales, stockLines.join('\n')].join('\n\n');
}

function expenseTotal_() {
  const sh = ledger_().getSheetByName(EXP_SHEET);
  if (!sh || sh.getLastRow() < EXP_FIRST) return 0;
  return Math.round(sh.getRange(EXP_FIRST, 3, sh.getLastRow() - EXP_FIRST + 1, 1).getValues()
    .reduce(function (a, r) { return a + (Number(r[0]) || 0); }, 0) * 100) / 100;
}


// ------------------------------------------------------------------ відстеження посилок (06.10)
// Трек-номер — з листа eBay/KA «відправлено» або командою «трек N номер»; листи перевізників (DHL, Hermes, DPD, GLS, UPS)
// зараховуються лише за відомим треком — особисті посилки в тій самій пошті не чіпаємо і не записуємо в лог.
// Купівля: «зараз доставлено» → «Отримано» + як протестувати; «у відділенні» → забери. Продаж («відправив N трек»):
// «доставлено» → «✅ доставлено покупцю».
const CARRIER_QUERY = 'from:(dhl.de OR dhl.com OR deutschepost.de OR myhermes.de OR hermesworld.com OR hermes-europe.de OR ' +
  'dpd.de OR dpd.com OR gls-pakete.de OR gls-group.eu OR gls-group.com OR ups.com) newer_than:3d';
const CARRIERS = [['DHL', /\bdhl\b|deutsche post/i], ['Hermes', /hermes/i], ['DPD', /\bdpd\b/i], ['GLS', /\bgls\b/i], ['UPS', /\bups\b/i]];

function carrierOf_(text) {
  for (let i = 0; i < CARRIERS.length; i++) if (CARRIERS[i][1].test(text)) return CARRIERS[i][0];
  return '';
}
function guessCarrier_(num) {
  if (/^1Z/.test(num)) return 'UPS';
  if (/^(00340|JJD)/.test(num) || /^\d{12}$|^\d{20}$/.test(num)) return 'DHL';
  if (/^H\d{19}$/.test(num)) return 'Hermes';
  if (/^[1-9]\d{13}$/.test(num)) return 'Hermes';   // 12.10: Hermes із KA — 14 цифр (53284131401093); DPD — 14 цифр з «0»
  if (/^0\d{13}$/.test(num)) return 'DPD';
  return '';
}
/** Трек-номер із тексту листа: після «Sendungsnummer / Trackingnummer / Paketnummer …» або впізнаваний формат DHL/UPS/Hermes. */
function trackFrom_(text) {
  text = String(text || '');
  const m = text.match(/(?:sendungs(?:verfolgungs)?-?nummer|tracking-?(?:nummer|number|id|code)|paketnummer|sendungs-?id)\s*(?:lautet)?\s*[:#]?\s*([A-Z]{0,4}\d[\dA-Z]{7,34})\b/i) ||
            text.match(/\b(00340\d{15}|JJD\d{14,20}|1Z[0-9A-Z]{16}|H\d{19})\b/);
  if (!m) return null;
  const num = m[1].toUpperCase();
  return { num: num, carrier: carrierOf_(text) || guessCarrier_(num) };
}
/** «00340434…», «hermes H100…» з команди → трек. */
function trackArg_(s) {
  s = String(s || '').trim();
  const num = (s.match(/[A-Z]{0,4}\d[\dA-Z]{7,34}/i) || [])[0];
  if (!num) return null;
  return { num: num.toUpperCase(), carrier: carrierOf_(s.replace(num, '')) || guessCarrier_(num.toUpperCase()) };
}
function trackLink_(t) {
  const n = encodeURIComponent(t.num);
  return { DHL: 'https://www.dhl.de/de/privatkunden/pakete-empfangen/verfolgen.html?piececode=' + n,
    Hermes: 'https://www.myhermes.de/empfangen/sendungsverfolgung/sendungsinformation#' + n,
    DPD: 'https://tracking.dpd.de/status/de_DE/parcel/' + n, GLS: 'https://gls-group.com/DE/de/paketverfolgung?match=' + n,
    UPS: 'https://www.ups.com/track?tracknum=' + n }[t.carrier] || 'https://parcelsapp.com/de/tracking/' + n;
}
function trackButton_(t) { return { inline_keyboard: [[{ text: '📦 Відстежити (' + (t.carrier || 'трек') + ')', url: trackLink_(t) }]] }; }

/** Що каже лист перевізника: 'ready' (чекає у відділенні/Packstation), 'delivered', 'transit' або null. */
function carrierKind_(subject, body) {
  const t = String(subject || '') + '\n' + String(body || '').slice(0, 1500);
  if (/abholbereit|zur abholung bereit|(?:liegt|wartet) .{0,60}(?:filiale|packstation|paketshop|abholstation|paketbox)|kann .{0,40}abgeholt werden|ready for pick-?up/i.test(t)) return 'ready';
  if (/wurde (?:erfolgreich )?(?:zugestellt|geliefert|abgegeben)|ist zugestellt|erfolgreich zugestellt|zugestellt am|has been delivered|was delivered/i.test(t)) return 'delivered';
  if (/unterwegs|auf dem weg|kommt (?:heute|morgen)|wird (?:heute|morgen|voraussichtlich) .{0,30}zugestellt|zustellung (?:heute|morgen)|angekündigt|voraussichtlich|in zustellung|out for delivery|on its way/i.test(t)) return 'transit';
  return null;
}

function setEvents_(n, obj) {
  updEvent_(n, function (e) { return Object.assign(e, obj); });
}
function rowByTrack_(num, key) {
  const ev = events_(), want = String(num || '').toUpperCase();
  const hit = Object.keys(ev).filter(function (n) { return n !== '_' && String(ev[n][key] || '').toUpperCase() === want; })[0];
  return hit ? Number(hit) : 0;
}

function shippedNotice_(row, t) {
  const r = rowByN_(row - LEDGER_FIRST + 1);
  if (!r) return;
  notify_('🚚 №' + r.n + ' «' + r.title + '» відправлено' + (t ? ' — ' + (t.carrier || 'трек') + ' ' + t.num + '. Коли перевізник ' +
          'доставить — напишу.' : '. Трек-номера в листі немає — дасть продавець, напиши «трек ' + r.n + ' номер».'),
          btns_([['отримав', r.n]], t ? trackButton_(t).inline_keyboard[0] : null));
}

/** Посилка покупцю (продаж). */
function outParcel_(n, kind, date) {
  const r = rowByN_(n), e = events_()[n] || {}, name = '№' + n + ' «' + listTitle_(n, r ? r.title : '') + '»';
  if (kind === 'delivered') {
    if (e.outDelivered) return 'покупцю: уже доставлено';
    setEvents_(n, { outDelivered: iso_(date) });
    // 23.10 (огляд очима власника): відгук на eBay бот уже поставив після оплати; на KA гроші — після підтвердження покупця
    const sto = r ? String(ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.sto).getValue() || '') : '';
    notify_('✅ ' + name + ' доставлено покупцю. ' + (/kleinanzeigen|ka\b/i.test(sto)
      ? 'Гроші KA перерахує, коли покупець підтвердить отримання (або сам через 14 днів).'
      : /ebay/i.test(sto) || !sto ? 'Гроші — за графіком виплат eBay. Строк повернення — 30 днів. Відгук покупцю — кнопкою «⭐», якщо ще не ставив.'
      : ''));
    return 'покупцю: доставлено';
  }
  if (kind === 'ready' && !(e.rem || {}).outReady) {
    markEvent_(n, 'rem', 'outReady');
    notify_('📬 Посилка покупцю ' + name + ' чекає у відділенні / Packstation — покупець має її забрати.');
    return 'покупцю: у відділенні';
  }
  return 'покупцю: в дорозі';
}

/** Посилка до нас (купівля). */
function inParcel_(n, kind, date) {
  const sh = ledger_().getSheetByName('Угоди'), row = n + LEDGER_FIRST - 1, cur = sh.getRange(row, COL.status).getValue();
  const r = rowByN_(n), e = events_()[n] || {};
  if (kind === 'delivered') {
    if (['Оплачено', 'В дорозі'].indexOf(cur) < 0) return 'перевізник: доставлено (статус «' + cur + '» не міняю)';
    snapshot_(n, cur);
    sh.getRange(row, COL.status).setValue('Отримано');
    setEvents_(n, { got: iso_(date) });
    gotNotice_(row);
    return 'перевізник: отримано';
  }
  if (kind === 'ready') {
    if (!(e.rem || {}).ready && r) {
      markEvent_(n, 'rem', 'ready');
      notify_('📬 №' + n + ' «' + r.title + '» чекає у відділенні / Packstation — забери (зазвичай лежить 7 днів). Забрав — «отримав ' + n + '».',
              btns_([['отримав', n]]));
    }
    return 'перевізник: у відділенні';
  }
  if (cur === 'Оплачено') {
    sh.getRange(row, COL.status).setValue('В дорозі');
    if (!e.shipped) setEvents_(n, { shipped: iso_(date) });
  }
  return 'перевізник: в дорозі';
}

/** Листи перевізників за відомими треками (купівлі, які ще йдуть, і наші посилки покупцям, ще не доставлені). */
function processCarriers_(log, done) {
  const ev = events_(), rows = ledgerRows_(), tracks = {};
  rows.forEach(function (r) {
    const e = ev[r.n] || {};
    if (e.track && ['Оплачено', 'В дорозі'].indexOf(r.status) >= 0) tracks[String(e.track).toUpperCase()] = [r.n, 'in'];
    if (e.outTrack && r.status === 'Продано' && !e.outDelivered) tracks[String(e.outTrack).toUpperCase()] = [r.n, 'out'];
  });
  const keys = Object.keys(tracks);
  if (!keys.length) return 0;   // нічого не чекаємо — пошту перевізників навіть не відкриваємо
  let n = 0;
  mailSearch_(CARRIER_QUERY, 0, 20, 'carrier', Date.now() - 3 * 86400e3).forEach(function (th) {
    th.getMessages().forEach(function (m) {
      if (done[m.getId()]) return;
      const body = m.getPlainBody() || '', flat = (m.getSubject() + ' ' + body).replace(/\s+/g, '').toUpperCase();
      const hit = keys.filter(function (k) { return flat.indexOf(k) >= 0; })[0];
      if (!hit) return;   // особиста чи чужа посилка — не чіпаємо
      const kind = carrierKind_(m.getSubject(), body);
      if (!kind) return;
      const t = tracks[hit];
      const what = t[1] === 'out' ? outParcel_(t[0], kind, m.getDate()) : inParcel_(t[0], kind, m.getDate());
      log.appendRow([m.getId(), m.getDate(), m.getFrom(), m.getSubject(), what, t[0] + LEDGER_FIRST - 1, '']);
      done[m.getId()] = 1;
      n++;
    });
  });
  return n;
}


// ------------------------------------------------------------------ фото до пропозиції на «Suche» (01.11)
// Картка «📥 Пропонують пам'ять» (research/ka_wanted.py): фото з чату KA в лист не потрапляє, тож користувач відповідає на
// картку фото / скріном наклейки → ka_reply.yml (mode=wanted) з file_id: Gemini читає наклейку, картка приходить заново.
function wantedPhoto_(msg) {
  const card = msg.reply_to_message, f = photoFile_(msg);
  if (!card || !f || !/^📥/.test(String(card.text || ''))) return false;
  const props = PropertiesService.getScriptProperties();
  const lines = String(card.text).split('\n');
  const de = lines.filter(function (l) { return /^🇩🇪 /.test(l); })[0] || '';
  const who = (lines[0].match(/·\s*(.+)$/) || [])[1] || '';
  const kb = (card.reply_markup && card.reply_markup.inline_keyboard) || [];
  const link = ((kb[0] || [])[0] || {}).url || '';
  const token = props.getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  const sealed = seal_({ msg: de.replace(/^🇩🇪 /, ''), who: who, link: link, photos: [f.id], item: '', price: null },
                       officeToken_(props), Utilities.getUuid().replace(/-/g, ''));
  sealed.mode = 'wanted';
  const r = token ? UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/ka_reply.yml/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
    payload: JSON.stringify({ ref: 'main', inputs: sealed }) }) : null;
  notify_(r && r.getResponseCode() === 204 ? '📷 Читаю наклейку — картка прийде заново за ~1 хв.'
                                           : '⚠️ Не зміг передати фото на перевірку (GitHub).');
  return true;
}


// ------------------------------------------------------------------ прибирання переписки з продавцем (06.10)
// Купівлю з KA записано → відповіді продавця по цьому оголошенню прибираються з чату (GitHub ka_reply.yml, mode=close).
// Номер оголошення — зашифровано, як і решта даних обліку: репозиторій публічний, а з номера видно, що саме куплено.
function kaAdId_(link) {
  const m = String(link || '').match(/\/s-anzeige\/(?:[^\/\s"'<>?#]+\/)?(\d{6,})/);
  return m ? m[1] : '';
}

function kaCloseDispatch_(ids, why) {
  const props = PropertiesService.getScriptProperties();
  const token = props.getProperty('GITHUB_TOKEN') || GITHUB_TOKEN;
  if (!token || !ids.length) return false;
  const sealed = seal_({ close: ids, why: why }, officeToken_(props), Utilities.getUuid().replace(/-/g, ''));
  try {
    const r = UrlFetchApp.fetch('https://api.github.com/repos/' + REPO + '/actions/workflows/ka_reply.yml/dispatches', {
      method: 'post', contentType: 'application/json', muteHttpExceptions: true,
      headers: { Authorization: 'Bearer ' + token, Accept: 'application/vnd.github+json' },
      payload: JSON.stringify({ ref: 'main', inputs: { blob: sealed.blob, mac: sealed.mac, nonce: sealed.nonce, mode: 'close' } }) });
    return r.getResponseCode() === 204;
  } catch (e) {
    console.log('прибирання переписки: ' + e);
    return false;
  }
}


// ------------------------------------------------------------------ фото товару (08.10)
// Фото в бот «Облік і продаж» із підписом-номером («3») → зберігаються до рядка обліку (file_id Telegram — для бота
// безстроково), повідомлення з фото прибирається з чату, а підсумок по рядку — одним повідомленням, що оновлюється.
// Gemini читає кожне фото (один запит): наклейка пам'яті → звірка з назвою покупки; екран MemTest86 з «Errors: 0» після
// завершеного проходу → статус «Перевірено» (помилки → «Проблема»). «продати N» — альбом фото слідом за оголошенням.
const PHOTO_MAX = 10;

function photosOf_(n) { return JSON.parse(PropertiesService.getScriptProperties().getProperty('PH_' + n) || '[]'); }
function savePhotos_(n, list) { PropertiesService.getScriptProperties().setProperty('PH_' + n, JSON.stringify(list.slice(-PHOTO_MAX))); }
function tgOffice_(method, payload) {
  const tok = officeToken_(PropertiesService.getScriptProperties());
  const r = UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/' + method, { method: 'post', payload: payload, muteHttpExceptions: true });
  let j = {};
  try { j = JSON.parse(r.getContentText() || '{}'); } catch (e) { j = {}; }
  return { code: r.getResponseCode(), json: j };
}

// u — file_unique_id (те саме фото, переслане ще раз); k — роздільність і розмір (те саме фото, вдруге завантажене з галереї)
function photoFile_(msg) {   // найбільший розмір фото або картинка, надіслана файлом
  if (msg.photo && msg.photo.length) {
    const p = msg.photo[msg.photo.length - 1];
    return { id: p.file_id, t: 'photo', u: p.file_unique_id || '', k: (p.width || 0) + 'x' + (p.height || 0) + ':' + (p.file_size || 0) };
  }
  if (msg.document && /^image\//.test(msg.document.mime_type || '')) {
    return { id: msg.document.file_id, t: 'document', u: msg.document.file_unique_id || '', k: 'd:' + (msg.document.file_size || 0) };
  }
  return null;
}

function samePhoto_(a, b) {
  return a.id === b.id || (a.u && a.u === b.u) || (a.k && a.k === b.k && !/^0x0:|:0$/.test(a.k));
}

/** Прибрати дублікати в рядку (08.10: фото, надіслані вдруге через зайве питання «до якого товару?»). → скільки лишилось. */
function cleanPhotos_(n) {
  const all = photosOf_(n), out = [];
  all.forEach(function (x) { if (!out.some(function (y) { return samePhoto_(x, y); })) out.push(x); });
  if (out.length !== all.length) savePhotos_(n, out);   // пишемо лише коли справді були дублі
  return out;
}

// Питання «до якого товару?» — одне повідомлення; прибирається, щойно фото прикріплені
function askPhotoNumber_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('PH_ASK')) return;
  const res = tgOffice_('sendMessage', { chat_id: props.getProperty('TELEGRAM_CHAT_ID'),
    text: '📸 До якого товару це фото? Напиши номер у таблиці (наприклад «3»).' });
  props.setProperty('PH_ASK', String(((res.json || {}).result || {}).message_id || 'x'));
}
function dropPhotoAsk_() {
  const props = PropertiesService.getScriptProperties(), mid = props.getProperty('PH_ASK');
  if (!mid) return;
  props.deleteProperty('PH_ASK');
  if (mid !== 'x') tgOffice_('deleteMessage', { chat_id: props.getProperty('TELEGRAM_CHAT_ID'), message_id: Number(mid) });
}

/** Фото альбому, що прийшли раніше за підписане, — до того ж рядка, без питань. */
// ------------------------------------------------------------------ документи покупок (18.10)
// Фото / PDF з підписом «чек 5» (рахунок, документ, beleg, rechnung) — документ покупки №5 для податкової, а не фото для
// eBay: рядок в аркуші «Документи» таблиці обліку (дата, №, товар, тип, file_id — файл лишається в Telegram, повідомлення
// в чаті не видаляємо). Альбом — за підписом будь-якого фото альбому. «документи 5» — надіслати назад.
// «квитанція» — ні: квитанцію відправки з підписом «5» бот читає як трек («відправив»)
const DOC_RE = /^\s*(?:чек|чеки|рахунок|документ|документи|beleg|rechnung|invoice)\s*№?\s*(\d{1,4})\b/i;
const DOC_SHEET = 'Документи';

function docFile_(msg) {
  if (msg.photo && msg.photo.length) {
    const p = msg.photo[msg.photo.length - 1];
    return { id: p.file_id, t: 'photo', u: p.file_unique_id || p.file_id, name: 'фото' };
  }
  if (msg.document) return { id: msg.document.file_id, t: 'document', u: msg.document.file_unique_id || msg.document.file_id,
    name: msg.document.file_name || 'файл' };
  return null;
}

function docSheet_() {
  const ss = ledger_();
  let sh = ss.getSheetByName(DOC_SHEET);
  if (!sh) {
    sh = ss.insertSheet(DOC_SHEET);
    sh.appendRow(['Дата', '№', 'Товар', 'Файл', 'Підпис', 'file_unique_id', 'file_id']);
  }
  return sh;
}

/** → true, якщо записали (дубль — false). */
function saveDoc_(n, title, f, caption) {
  const sh = docSheet_(), last = sh.getLastRow();
  if (last > 1 && sh.getRange(2, 6, last - 1, 1).getValues().some(function (r) { return String(r[0]) === String(f.u); })) return false;
  sh.appendRow([new Date(), n, String(title || '').slice(0, 90), f.name, String(caption || '').slice(0, 100), f.u, f.id]);
  return true;
}

function docMessage_(msg) {
  const f = docFile_(msg);
  if (!f) return false;
  const props = PropertiesService.getScriptProperties();
  const mgId = msg.media_group_id ? String(msg.media_group_id) : '';
  const m = String(msg.caption || '').match(DOC_RE);
  let n = m ? Number(m[1]) : 0;
  if (n && mgId) props.setProperty('MGD_' + mgId, String(n));
  if (!n && mgId) n = Number(props.getProperty('MGD_' + mgId) || 0);
  if (!n) return false;   // не документ — далі як звичайне фото
  if (String(msg.chat.id) !== String(props.getProperty('TELEGRAM_CHAT_ID'))) return true;
  const r = rowByN_(n);
  if (!r) { notify_('У таблиці немає №' + n + ' — документ не записав.'); return true; }
  let saved = saveDoc_(n, r.title, f, msg.caption) ? 1 : 0;
  if (m && mgId) {   // фото альбому без підпису, що прийшли раніше і чекають номер як фото товару, — теж документи
    const pend = JSON.parse(props.getProperty('PH_PENDING') || '[]');
    const mine = pend.filter(function (p) { return p.mg === 'MG_' + mgId; }), rest = pend.filter(function (p) { return p.mg !== 'MG_' + mgId; });
    mine.forEach(function (p) { saved += saveDoc_(n, r.title, Object.assign({ name: 'фото' }, p.f), '') ? 1 : 0; });
    if (mine.length) { if (rest.length) props.setProperty('PH_PENDING', JSON.stringify(rest)); else props.deleteProperty('PH_PENDING'); }
  }
  if (m) notify_('🧾 Документ покупки №' + n + ' «' + String(r.title).slice(0, 40) + '» записав' + (saved > 1 ? ' (' + saved + ' файли)' : '') +
                 ' — аркуш «Документи». Показати — «документи ' + n + '».');
  return true;
}

/** «документи 5» — надіслати збережені документи покупки. */
function docShowCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?(?:документи|чеки|docs)\s+(\d{1,4})$/i);
  if (!m) return false;
  const n = Number(m[1]), sh = ledger_().getSheetByName(DOC_SHEET), last = sh ? sh.getLastRow() : 0;
  const list = last > 1 ? sh.getRange(2, 1, last - 1, 7).getValues().filter(function (r) { return Number(r[1]) === n; })
    .map(function (r) { return { id: String(r[6]), t: String(r[3]) === 'фото' ? 'photo' : 'document' }; }) : [];
  if (!list.length) { notify_('🧾 До №' + n + ' документів ще немає — надішли фото чи PDF чека з підписом «чек ' + n + '».'); return true; }
  sendAlbum_(list, '🧾 №' + n + ' — документи покупки');
  return true;
}

/** Номери рядків, до яких є документ (для тижневого звіту). */
function docRows_() {
  const sh = ledger_().getSheetByName(DOC_SHEET), last = sh ? sh.getLastRow() : 0, out = {};
  if (last > 1) sh.getRange(2, 2, last - 1, 1).getValues().forEach(function (r) { if (r[0]) out[Number(r[0])] = 1; });
  return out;
}

function flushPending_(n, mg) {
  const props = PropertiesService.getScriptProperties();
  const pend = JSON.parse(props.getProperty('PH_PENDING') || '[]');
  const mine = pend.filter(function (p) { return p.mg === mg; }), rest = pend.filter(function (p) { return p.mg !== mg; });
  if (!mine.length) return;
  if (rest.length) props.setProperty('PH_PENDING', JSON.stringify(rest)); else { props.deleteProperty('PH_PENDING'); dropPhotoAsk_(); }
  mine.forEach(function (p) { attachPhoto_(n, p.f, p.m); });
}

/** Із processLedger: альбом без жодного підпису (сусід із підписом за 2 хв так і не прийшов) → єдиний товар на руках,
 *  інакше питаємо «до якого товару?». */
function photoPendingCheck_() {
  const props = PropertiesService.getScriptProperties();
  const pend = JSON.parse(props.getProperty('PH_PENDING') || '[]');
  if (!pend.some(function (p) { return Date.now() - (p.ts || 0) > 2 * 60000; })) return;
  const open = openRows_();
  if (open.length === 1 && pend.every(function (p) { return p.mg; })) {
    props.deleteProperty('PH_PENDING');
    dropPhotoAsk_();
    pend.forEach(function (p) { props.setProperty(p.mg, String(open[0].n)); attachPhoto_(open[0].n, p.f, p.m); });
    return;
  }
  askPhotoNumber_();
}

/** «перенеси фото 1 2 [k]» — останні k (або всі) фото з №1 до №2: якщо фото потрапили не до того товару. */
function photoMoveCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?перенеси\s+фото\s+(\d{1,4})\s+(?:в|до|->|→)?\s*(\d{1,4})(?:\s+(\d{1,2}))?$/i);
  if (!m) return false;
  const a = Number(m[1]), b = Number(m[2]);
  if (!rowByN_(a) || !rowByN_(b) || a === b) { notify_('Напиши так: «перенеси фото 1 2» (усі) або «перенеси фото 1 2 3» (останні 3).'); return true; }
  const moved = movePhotos_(a, b, m[3] ? Number(m[3]) : null);
  notify_(moved ? '📸 Переніс ' + moved + ' фото з №' + a + ' до №' + b + '.' : 'У №' + a + ' немає фото.');
  return true;
}

function movePhotos_(a, b, k) {
  const from = cleanPhotos_(a), take = k ? from.slice(-k) : from.slice();
  if (!take.length) return 0;
  savePhotos_(a, from.slice(0, from.length - take.length));
  const to = cleanPhotos_(b);
  take.forEach(function (f) { if (!to.some(function (x) { return samePhoto_(f, x); })) to.push(f); });
  savePhotos_(b, to);
  photosChanged_(a);
  photosChanged_(b);
  photoSummary_(a, null, photosOf_(a).length);
  photoSummary_(b, null, to.length);
  return take.length;
}

/** 11.10, один раз: скасовані купівлі (гроші повернуто) не входять у «Витрачено» в «Підсумку» — ні загалом, ні за категоріями. */
function summaryNoCancelled1011_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('SUM_NO_CANCEL_1011') === '1') return;
  const sum = ledger_().getSheetByName('Підсумок');
  if (!sum) return;
  const R = function (c) { return "'Угоди'!" + c + '5:' + c; };
  const ex = ',' + R('K') + ',"<>Скасовано"';
  if (sum.getRange('B6').getFormula() === '=SUM(' + R('J') + ')') sum.getRange('B6').setFormula('=SUMIFS(' + R('J') + ex + ')');
  for (let r = 15; r <= 19; r++) {
    const f = sum.getRange(r, 4).getFormula();
    if (f === '=SUMIFS(' + R('J') + ',' + R('D') + ',A' + r + ')') sum.getRange(r, 4).setFormula(f.slice(0, -1) + ex + ')');
  }
  for (let r = 23; r <= 26; r++) {
    const f = sum.getRange(r, 3).getFormula();
    if (f === '=SUMIFS(' + R('J') + ',' + R('E') + ',A' + r + ')') sum.getRange(r, 3).setFormula(f.slice(0, -1) + ex + ')');
  }
  props.setProperty('SUM_NO_CANCEL_1011', '1');
}

/** 21.11 (користувач: «тобто зараз ми вийшли в 0 тільки?» — «Гроші зараз +10 €», а прибуток після витрат +246 €): купівлі
 *  «Повернено» (товар повернули продавцю, гроші назад — як columbus-12) рахувались у «Витрачено», хоча вже не в товарі й не
 *  продані. Один раз: у «Підсумку» «Витрачено» без «Скасовано» І без «Повернено» — загалом, за категоріями, за майданчиками. */
function summaryNoReturned2111_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('SUM_NO_RETURN_2111') === '1') return;
  const sum = ledger_().getSheetByName('Підсумок');
  if (!sum) return;
  const R = function (c) { return "'Угоди'!" + c + '5:' + c; };
  const was = ',' + R('K') + ',"<>Скасовано"', now = was + ',' + R('K') + ',"<>Повернено"';
  const cells = ['B6'];
  for (let r = 15; r <= 19; r++) cells.push('D' + r);
  for (let r = 23; r <= 26; r++) cells.push('C' + r);
  cells.forEach(function (a) {
    const f = sum.getRange(a).getFormula();
    if (f.indexOf(was) >= 0 && f.indexOf('Повернено') < 0) sum.getRange(a).setFormula(f.replace(was, now));
  });
  const lab = sum.createTextFinder ? sum.createTextFinder('Витрачено на купівлі (без скасованих), €').findNext() : null;
  if (lab) lab.setValue('Витрачено на купівлі (без скасованих і повернених), €');
  props.setProperty('SUM_NO_RETURN_2111', '1');
}

/** 11.10 (прохання користувача): у «Підсумку» — скільки ми зараз у плюсі чи мінусі загалом: отримано з продажів мінус
 *  усі купівлі (без скасованих) мінус витрати; і те саме з урахуванням товару на руках за ціною купівлі. Один раз, під усім. */
const MONEY_FMT = '[Color10]+#,##0.00 "€";[Red]-#,##0.00 "€";0.00 "€"';
function moneyBlock1011_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('MONEY_BLOCK_1011') === '1') return;
  const ss = ledger_(), sum = ss.getSheetByName('Підсумок');
  if (!sum) return;
  expensesSheet_(ss);
  const r = sum.getLastRow() + 2;
  sum.getRange(r, 1).setValue('💶 Гроші загалом').setFontWeight('bold').setFontSize(12);
  const rows = [
    ['Отримано з продажів (чистими, після пересилки й пакування), €', '=B8', EUR_FMT],
    ['Витрачено на купівлі (без скасованих і повернених), €', '=B6', EUR_FMT],
    ['Витрати (обладнання, пакування, пересилка), €', "=IFERROR(SUM('" + EXP_SHEET + "'!C" + EXP_FIRST + ':C),0)', EUR_FMT],
    ['Гроші зараз: плюс чи мінус, €', '=B' + (r + 1) + '-B' + (r + 2) + '-B' + (r + 3), MONEY_FMT],
    ['Товар на руках (за ціною купівлі), €', '=B7', EUR_FMT],
    ['Разом з товаром на руках (якщо продати за ціною купівлі), €', '=B' + (r + 4) + '+B' + (r + 5), MONEY_FMT]];
  rows.forEach(function (x, i) {
    sum.getRange(r + 1 + i, 1).setValue(x[0]);
    sum.getRange(r + 1 + i, 2).setFormula(x[1]).setNumberFormat(x[2]).setFontWeight('bold').setBackground('#F2F2F2');
  });
  props.setProperty('MONEY_BLOCK_1011', '1');
}

// 13.10 (крок 8): таблиця читається з першого погляду — деталі згорнуті в групи «+», кожен статус свого кольору,
// службові аркуші сховані (Розкрити: «+» над колонками; аркуші — меню «Вигляд → Приховані аркуші»). Дані й формули не чіпаємо.
const STATUS_COLORS = [['Перевірено', '#E2EFDA'], ['Виставлено', '#DDEBF7'], ['Отримано', '#FFF2CC'], ['В дорозі', '#EDEDED'],
  ['Оплачено', '#EDEDED'], ['Скасовано', '#D9D9D9']];
const DETAIL_GROUPS = [[COL.link, COL.fee], [COL.sship, COL.net]];   // F–I: посилання, ціна, пересилка, збір; O–R: продаж

function tidySheet1013_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('TIDY_1013') === '1' || !props.getProperty('LEDGER_ID')) return;
  const ss = ledger_(), deals = ss.getSheetByName('Угоди');
  if (!deals) return;
  const cf = deals.getConditionalFormatRules();
  STATUS_COLORS.forEach(function (c) {
    cf.push(SpreadsheetApp.newConditionalFormatRule().whenTextEqualTo(c[0]).setBackground(c[1])
      .setRanges([deals.getRange('K5:K1000')]).build());
  });
  deals.setConditionalFormatRules(cf);
  DETAIL_GROUPS.forEach(function (g) {
    deals.getRange(1, g[0], 1, g[1] - g[0] + 1).shiftColumnGroupDepth(1);
    deals.getColumnGroup(g[0], 1).collapse();
  });
  ['Лог листів', 'Налаштування'].forEach(function (n) { const sh = ss.getSheetByName(n); if (sh) sh.hideSheet(); });
  props.setProperty('TIDY_1013', '1');
}

function openRows_() {
  return ledgerRows_().filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; });
}

/** Фото → номер рядка: з підпису, з альбому (підпис лише на першому фото), єдиний товар на руках, або «чекає номера». */
function photoMessage_(msg) {
  const f = photoFile_(msg);
  if (!f) return false;
  const props = PropertiesService.getScriptProperties();
  const mg = msg.media_group_id ? 'MG_' + msg.media_group_id : '';
  let n = Number(((msg.caption || '').match(/^\s*(?:фото\s*)?№?\s*(\d{1,4})\b/i) || [])[1] || 0);
  if (n && mg) props.setProperty(mg, String(n));
  if (!n && mg) n = Number(props.getProperty(mg) || 0);
  if (n && mg && rowByN_(n)) flushPending_(n, mg);
  if (!n && !mg) { const open = openRows_(); if (open.length === 1) n = open[0].n; }   // альбом — лише за підписом сусіда
  if (n && !rowByN_(n)) { notify_('У таблиці немає №' + n + ' — фото не зберіг.'); return true; }
  if (!n) {   // фото полежить до номера; альбом — тихо чекає сусіда з підписом (він може прийти пізніше)
    const pend = JSON.parse(props.getProperty('PH_PENDING') || '[]');
    pend.push({ f: f, m: msg.message_id, mg: mg, ts: Date.now() });
    props.setProperty('PH_PENDING', JSON.stringify(pend.slice(-PHOTO_MAX)));
    if (!mg) askPhotoNumber_();
    return true;
  }
  attachPhoto_(n, f, msg.message_id);
  return true;
}

/** Відповідь-номер на «до якого товару?» — прикріпити фото, що чекають. */
function photoNumber_(msg) {
  const m = String(msg.text || '').trim().match(/^№?\s*(\d{1,4})$/);
  if (!m) return false;
  const props = PropertiesService.getScriptProperties();
  const pend = JSON.parse(props.getProperty('PH_PENDING') || '[]');
  if (!pend.length) return false;
  const n = Number(m[1]);
  if (!rowByN_(n)) { notify_('У таблиці немає №' + n + '. Напиши інший номер.'); return true; }
  props.deleteProperty('PH_PENDING');
  dropPhotoAsk_();
  pend.forEach(function (p) { if (p.mg) props.setProperty(p.mg, String(n)); attachPhoto_(n, p.f, p.m); });
  tgOffice_('deleteMessage', { chat_id: props.getProperty('TELEGRAM_CHAT_ID'), message_id: msg.message_id });
  return true;
}

function attachPhoto_(n, f, messageId) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  const list = cleanPhotos_(n);
  tgOffice_('deleteMessage', { chat_id: chat, message_id: messageId });   // фото збережене — з чату прибираємо
  if (list.some(function (x) { return samePhoto_(f, x); })) return;     // дубль — не зберігаємо і не витрачаємо Gemini
  list.push(f);
  savePhotos_(n, list);
  photosChanged_(n);
  // 17.10: Gemini читає фото не тут, а у фоні (photoRetry_: check() щохвилини, processLedger) — вебхук відповідає Telegram
  // за секунди (з Gemini всередині Telegram не дочікувався: «Read timeout expired», а друге фото альбому губилось)
  if (props.getProperty('GEMINI_API_KEY')) photoRetryAdd_(n, f.id);
  photoSummary_(n, null, list.length, f.id);
}

/** 17.10: черга фото для Gemini (наклейка / MemTest / квитанція); кожне — до 3 спроб. Викликати під замком вебхука. */
function photoRetryAdd_(n, id) {
  const props = PropertiesService.getScriptProperties(), q = JSON.parse(props.getProperty('PH_RETRY') || '[]');
  if (!q.some(function (x) { return x.id === id; })) q.push({ n: n, id: id, k: 0 });
  props.setProperty('PH_RETRY', JSON.stringify(q.slice(-20)));
}

/** Розібрати чергу фото (не з вебхука: замок береться тут лише на зміну черги й підсумку, Gemini — без замка, щоб
 *  повідомлення в бот не чекали). Кожне фото за виклик — один раз; не вийшло — назад у чергу (до 3 спроб). */
function photoRetry_(budgetMs) {
  const props = PropertiesService.getScriptProperties(), lock = LockService.getScriptLock();
  const t0 = Date.now(), budget = budgetMs || 40000, tried = {};
  while (Date.now() - t0 < budget) {
    let x = null;
    if (!lock.tryLock(10000)) return;
    try {
      const q = JSON.parse(props.getProperty('PH_RETRY') || '[]');
      const i = q.findIndex(function (y) { return !tried[y.id]; });
      if (i >= 0) { x = q.splice(i, 1)[0]; props.setProperty('PH_RETRY', JSON.stringify(q)); }
    } finally { lock.releaseLock(); }
    if (!x) return;
    tried[x.id] = 1;
    if (!cleanPhotos_(x.n).some(function (p) { return p.id === x.id; })) continue;   // фото вже прибрали / перенесли
    let g = null;
    try { g = photoGemini_(x.id); } catch (e) { console.log('фото Gemini: ' + e); }
    if (!lock.tryLock(10000)) { if (!g) return; }
    try {
      if (g) {
        if (g.kind === 'receipt') g.line = receiptShipped_(x.n, g);   // 10.10: квитанція → «відправив N трек» + подяка покупцю
        photoSummary_(x.n, g, cleanPhotos_(x.n).length, x.id);
      } else if ((x.k || 0) < 2) {
        const q = JSON.parse(props.getProperty('PH_RETRY') || '[]');
        q.push({ n: x.n, id: x.id, k: (x.k || 0) + 1 });
        props.setProperty('PH_RETRY', JSON.stringify(q.slice(-20)));
      }
    } finally { lock.releaseLock(); }
  }
}

/** Gemini: що на фото — екран MemTest86, наклейка пам'яті чи інше. null — не вдалося. */
function photoGemini_(fileId) {
  const props = PropertiesService.getScriptProperties(), key = props.getProperty('GEMINI_API_KEY');
  if (!key) return null;
  const tok = officeToken_(props);
  const info = JSON.parse(UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/getFile?file_id=' + encodeURIComponent(fileId),
    { muteHttpExceptions: true }).getContentText() || '{}');
  const path = ((info || {}).result || {}).file_path;
  if (!path) return null;
  const blob = UrlFetchApp.fetch('https://api.telegram.org/file/bot' + tok + '/' + path, { muteHttpExceptions: true }).getBlob();
  const prompt = 'Фото для перепродажу оперативної пам\'яті або консолі. Поверни JSON без пояснень:\n' +
    '{"kind": "memtest" (екран PassMark MemTest86) | "ram_label" (наклейка на планці/коробці пам\'яті) | "receipt" (квитанція / ' +
    'чек відправки посилки: DHL Einlieferungsbeleg, Packstation, Hermes, DPD, екран Packstation з номером) | "other",\n' +
    ' "receipt": {"track": трек-номер посилки дослівно (без пробілів) або "", "carrier": "DHL" | "Hermes" | "DPD" | "GLS" | "UPS" | ""},\n' +
    ' "memtest": {"errors": число біля «Errors:» або null, "pass_done": true якщо завершено хоча б 1 повний прохід (напис PASS, ' +
    '«Pass: 2/4» або більше, підсумковий екран), "result": "PASS" | "FAIL" | null, "ram": текст рядка RAM Config або модель пам\'яті, ' +
    '"gb": обсяг пам\'яті в ГБ або null},\n' +
    ' "label": {"brand": "", "part_number": "", "gb_per_module": число або null, "modules_visible": число або null, ' +
    '"ddr": "DDR4" | "DDR5" | "DDR3" | null, "form": "desktop" | "laptop" | null (SO-DIMM = laptop; на наклейці PC4-xxxxS/SC = laptop, ' +
    'U = desktop), "registered": true якщо RDIMM / Registered (наприклад PC4-2666V-R…), "text": головний рядок наклейки дослівно}}';
  const models = ['gemini-flash-latest', 'gemini-flash-lite-latest'];
  for (let i = 0; i < models.length; i++) {
    const r = UrlFetchApp.fetch('https://generativelanguage.googleapis.com/v1beta/models/' + models[i] + ':generateContent', {
      method: 'post', contentType: 'application/json', muteHttpExceptions: true, headers: { 'x-goog-api-key': key },
      payload: JSON.stringify({ contents: [{ parts: [{ text: prompt },
        { inline_data: { mime_type: blob.getContentType() || 'image/jpeg', data: Utilities.base64Encode(blob.getBytes()) } }] }],
        generationConfig: { temperature: 0, responseMimeType: 'application/json' } }) });
    if (r.getResponseCode() !== 200) { console.log('Gemini фото ' + models[i] + ': ' + r.getResponseCode()); continue; }
    try { return JSON.parse(JSON.parse(r.getContentText()).candidates[0].content.parts[0].text.replace(/^```(?:json)?|```$/g, '')); }
    catch (e) { console.log('Gemini фото: не JSON'); }
  }
  return null;
}

/** Що каже назва покупки про пам'ять: {ddr, form, per, modules, total, parts: [номери деталей]}. */
function titleSpec_(t) {
  t = String(t || '');
  const total = Number((t.match(/(\d{1,3})\s*gb/i) || [])[1] || 0);
  const spec = { ddr: ((t.match(/ddr\s?([345])/i) || [])[1] || ''),
    form: /so-?dimm|laptop|notebook|imac|macbook|\bpc[345]-\d+[a-z]?s\b/i.test(t) ? 'laptop' : /desktop|\budimm\b|\bdimm\b|\bpc\b/i.test(t) ? 'desktop' : '',
    // 18.10: «DDR4-3200», «PC4-25600», «LPDDR5-6400» — характеристики, а не номер моделі (інакше будь-які два кіти 3200 — «той самий товар»)
    parts: (t.match(/\b[A-Z0-9][A-Z0-9-]{7,}\b/g) || []).filter(function (x) {
      return /\d/.test(x) && /[A-Z]/.test(x) && !/^(?:LP)?DDR\d|^PC\d/i.test(x); })
      .map(function (x) { return x.replace(/[^A-Z0-9]/g, ''); }) };
  const nx = t.match(/\b(\d)\s*[x×]\s*(\d{1,2})\s*gb/i), xn = t.match(/\b(\d{1,2})\s*gb\s*[x×]\s*(\d)\b/i);   // «2x16GB» / «16GB x 2»
  if (nx) { spec.modules = Number(nx[1]); spec.per = Number(nx[2]); }
  else if (xn) { spec.per = Number(xn[1]); spec.modules = Number(xn[2]); }
  spec.total = spec.modules && spec.per ? spec.modules * spec.per : total;
  spec.speed = speedOf_(t);   // 18.10: частота з назви («DDR5 5600B», «DDR4-3200», «PC5-5600B»)
  return spec;
}

/** Частота (MT/s) з назви чи наклейки: «PC5-4800B», «PC4-19200» (= 2400), «DDR4-3200», «5600 MHz». 0 — не видно. */
function speedOf_(t) {
  t = String(t || '');
  let m = t.match(/\bPC[345]-?(\d{4,5})/i);
  if (m) {   // «PC4-21300» — пропускна здатність МБ/с: ÷8 і до найближчої стандартної частоти (2662 → 2666, 2125 → 2133)
    const v = Number(m[1]);
    if (v <= 9999) return v;
    return [1600, 1866, 2133, 2400, 2666, 2933, 3200, 3600, 4000, 4400, 4800, 5200, 5600, 6000, 6400, 7200, 8000]
      .reduce(function (best, x) { return Math.abs(x - v / 8) < Math.abs(best - v / 8) ? x : best; }, 1600);
  }
  m = t.match(/ddr\s?[345]\s*[-\s]\s*(\d{4})\b/i) || t.match(/\b(\d{4})\s*(?:mhz|mt\/?s|b\b)/i);
  const v = m ? Number(m[1]) : 0;
  return v >= 1600 && v <= 9600 ? v : 0;
}

/** Наклейка vs назва покупки → {ok: [...], bad: [...]}. */
function labelCheck_(title, label) {
  const t = titleSpec_(title), ok = [], bad = [];
  label = label || {};
  const lp = String(label.part_number || label.text || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
  if (lp && t.parts.some(function (p) { return p.length >= 8 && (lp.indexOf(p) >= 0 || p.indexOf(lp) >= 0); })) ok.push('модель ' + label.part_number);
  const ls = speedOf_(String(label.text || '') + ' ' + String(label.part_number || ''));   // 18.10: прийшла 4800 замість 5600
  if (ls && t.speed) (Math.abs(ls - t.speed) < 100 ? ok : bad).push(Math.abs(ls - t.speed) < 100 ? ls + ' МГц'
    : 'на наклейці ' + ls + ' МГц, а купував ' + t.speed);
  const ddr = String(label.ddr || '').replace(/\D/g, '');
  if (ddr && t.ddr) (ddr === t.ddr ? ok : bad).push('DDR' + ddr + (ddr === t.ddr ? '' : ', а купував DDR' + t.ddr));
  if (label.form && t.form) (label.form === t.form ? ok : bad).push(label.form === t.form ? (t.form === 'laptop' ? 'для ноутбука' : 'для ПК')
    : 'на наклейці ' + (label.form === 'laptop' ? 'ноутбучна (SO-DIMM)' : 'для ПК') + ', а купував ' + (t.form === 'laptop' ? 'ноутбучну' : 'для ПК'));
  const per = Number(label.gb_per_module || 0), want = t.per || (t.modules ? t.total / t.modules : 0);
  if (per && want) (per === want ? ok : bad).push(per === want ? per + ' ГБ на планку' : 'на наклейці ' + per + ' ГБ на планку, а купував ' + want + ' ГБ');
  if (label.registered) bad.push('серверна (Registered / RDIMM) — у звичайний ПК не стане');
  return { ok: ok, bad: bad };
}

/** Один підсумок по рядку: створюється раз і далі редагується (не засмічуємо чат). */
function photoSummary_(n, g, count, fileId) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  const r = rowByN_(n);
  const st = JSON.parse(props.getProperty('PHS_' + n) || '{}');
  st.lines = st.lines || {};
  if (g && g.kind === 'memtest' && g.memtest) {
    if (fileId) st.mf = fileId;
    const t = g.memtest, errs = t.errors == null ? null : Number(t.errors);
    if (errs > 0 || t.result === 'FAIL') {
      st.lines.memtest = '⛔ MemTest86: <b>' + (errs || '') + ' помилок</b> — планка несправна → статус «Проблема». Як заявити — «проблема ' + n + '».';
      if (r && ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0) { snapshot_(n, r.status); ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.status).setValue('Проблема'); }
    } else if (errs === 0 && (t.pass_done || t.result === 'PASS')) {
      // 17.10: наклейка не збігається з покупкою — «Перевірено» не ставимо сами
      const labelBad = /^⚠️/.test(st.lines.label || '');
      const can = r && !labelBad && ['Оплачено', 'В дорозі', 'Отримано'].indexOf(r.status) >= 0;
      if (can) { snapshot_(n, r.status); ledger_().getSheetByName('Угоди').getRange(n + LEDGER_FIRST - 1, COL.status).setValue('Перевірено'); markEvent_(n, 'tested', iso_(new Date())); }
      st.lines.memtest = '✅ MemTest86: 0 помилок' + (t.ram ? ', ' + esc_(String(t.ram).slice(0, 60)) : '') + (can ? ' → статус «Перевірено»' :
        labelBad ? ' — але наклейка не збігається: глянь; усе гаразд — «перевірив ' + n + '»' : '');
    } else if (errs === 0) {
      st.lines.memtest = '⏳ MemTest86: поки 0 помилок, але прохід не завершено — пришли фото, коли внизу «Pass: 2/4» або PASS.';
    }
  } else if (g && g.kind === 'receipt' && g.line) {
    st.lines.receipt = g.line;
  } else if (g && g.kind === 'ram_label' && g.label && r) {
    if (fileId && !st.lf) st.lf = fileId;   // 17.10: для «запакуй ось цю» — фото наклейки й номер з неї
    const pn = String(g.label.part_number || '').slice(0, 40), norm = function (x) { return String(x || '').toUpperCase().replace(/[^A-Z0-9]/g, ''); };
    // 18.10: дві різні планки в наборі (прийшли 4800 і 5600 замість кіту 5600) — «не як в описі»
    const mixed = pn && st.pn && norm(pn) !== norm(st.pn) ? st.pn + ' і ' + pn : '';
    if (pn && !st.pn) st.pn = pn;
    const c = labelCheck_(r.title, g.label);
    if (mixed) c.bad.unshift('планки різні: ' + mixed + ' — це не набір з оголошення; заява продавцю — «проблема ' + n + '»');
    st.lines.label = c.bad.length ? '⚠️ Наклейка не збігається з покупкою: ' + c.bad.map(esc_).join('; ')
      : c.ok.length ? '✅ Наклейка збігається: ' + c.ok.map(esc_).join(', ') : 'ℹ️ Наклейку прочитав (' + esc_(String(g.label.text || '').slice(0, 60)) + '), але звірити нема з чим';
  }
  const text = '📸 <b>№' + n + '</b> «' + esc_(r ? String(r.title).slice(0, 60) : '') + '» — фото: ' + count +
    ['label', 'memtest', 'receipt'].filter(function (k) { return st.lines[k]; }).map(function (k) { return '\n' + st.lines[k]; }).join('') +
    (JSON.parse(props.getProperty('PH_RETRY') || '[]').some(function (x) { return x.n === n; }) ? '\n🔎 Читаю фото — до хвилини…' : '') +
    '\nПродати — «продати ' + n + '» (фото прийдуть альбомом); показати — «фото ' + n + '».';
  let done = false;
  const kb = JSON.stringify(btns_([['продати', n], ['фото', n]]));
  if (st.mid) done = tgOffice_('editMessageText', { chat_id: chat, message_id: st.mid, text: text, parse_mode: 'HTML', reply_markup: kb }).code === 200;
  if (!done) {
    const res = tgOffice_('sendMessage', { chat_id: chat, text: text, parse_mode: 'HTML', disable_web_page_preview: 'true', reply_markup: kb });
    if (st.mid) tgOffice_('deleteMessage', { chat_id: chat, message_id: st.mid });
    st.mid = ((res.json || {}).result || {}).message_id || null;
  }
  props.setProperty('PHS_' + n, JSON.stringify(st));
}

/** «фото 3» — надіслати збережені фото альбомом. */
function photoShowCommand_(msg) {
  const m = String(msg.text || '').trim().match(/^\/?фото(?=\s|$)\s*(\d{1,4})?/i);
  if (!m) return false;
  if (!m[1]) { notify_('Напиши так: «фото 3». А щоб додати фото — надішли його з підписом «3».'); return true; }
  const list = cleanPhotos_(Number(m[1]));
  if (!list.length) { notify_('До №' + m[1] + ' фото ще немає — надішли їх із підписом «' + m[1] + '».'); return true; }
  sendAlbum_(list, '📸 №' + m[1]);
  return true;
}

function sendAlbum_(list, caption) {
  const chat = PropertiesService.getScriptProperties().getProperty('TELEGRAM_CHAT_ID');
  ['photo', 'document'].forEach(function (t) {
    const part = list.filter(function (x) { return x.t === t; });
    for (let i = 0; i < part.length; i += 10) {
      const chunk = part.slice(i, i + 10);
      if (chunk.length === 1) tgOffice_(t === 'photo' ? 'sendPhoto' : 'sendDocument', { chat_id: chat, caption: caption, [t]: chunk[0].id });
      else tgOffice_('sendMediaGroup', { chat_id: chat, media: JSON.stringify(chunk.map(function (x, j) {
        return j === 0 ? { type: t, media: x.id, caption: caption } : { type: t, media: x.id }; })) });
    }
  });
}


// ------------------------------------------------------------------ кнопки в боті «Облік і продаж» (09.10)
// Кнопки виконують ті самі команди, що й текст («перевірив 3» тощо); після натискання кнопки з повідомлення зникають.
const BTN = { 'отримав': '📦 Отримав', 'перевірив': '✅ Перевірив', 'проблема': '🚩 Проблема', 'відправив': '📮 Відправив',
  'продати': '💰 Продати', 'фото': '📸 Фото', 'авто': '🚀 Виставити', 'так-авто': '✅ Виставляю', 'межі': '✅ Межі записую',
  'кроки': '📋 Покроково', 'посилки': '📦 Посилки', 'змінити': '✏️ Змінити', 'оновити': '🔁 Оновити', 'так-оновити': '✅ Оновлюю',
  'перевиставити': '♻️ Перевиставити', 'так-перевист': '✅ Перевиставляю', 'так-спостер': '✅ Надсилаю', 'додати-до': '➕ Додаю', 'окремо': '🚀 Виставляю',
  'назад': '↩️ Скасувати', 'зняти': '⏹ Зняти з eBay', 'продано': '💰 Це', 'відгук': '⭐ Відгук покупцю', 'безкоштовна': '🚚 Безкоштовна доставка', 'платна': '📦 Платна доставка',
  'непродано': '↩️ Не продано' };

/** [[команда, №], …] → inline-клавіатура (по 2 в ряд); extra — ще один ряд (наприклад, «відстежити»). */
function btns_(list, extra) {
  const rows = [];
  list.forEach(function (x, i) {
    const b = { text: BTN[x[0]] + ' №' + x[1], callback_data: 'c|' + x[0] + '|' + x[1] };
    if (i % 2 === 0) rows.push([b]); else rows[rows.length - 1].push(b);
  });
  if (extra) rows.push(extra);
  return { inline_keyboard: rows };
}

/** Натискання кнопки (doPost, ?bot=office): виконати команду, кнопки з повідомлення прибрати. */
function officeCallback(cq) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  if (ebayCallback_(cq, chat) || menuCallback_(cq, chat) || syncCallback_(cq, chat) || aiCallback_(cq, chat)) return;
  const m = String(cq.data || '').match(/^c\|([^|]+)\|(\d{1,4})$/);
  const from = cq.message && cq.message.chat ? cq.message.chat.id : '';
  tgOffice_('answerCallbackQuery', { callback_query_id: cq.id, text: m ? BTN[m[1]] + (m[1] === 'посилки' ? '' : ' №' + m[2]) : '' });
  if (!m || !chat || String(from) !== String(chat) || !BTN[m[1]]) return;
  if (['продати', 'фото', 'авто', 'кроки', 'посилки', 'змінити', 'оновити', 'перевиставити', 'безкоштовна', 'платна'].indexOf(m[1]) < 0) {   // дія виконана — кнопки більше не потрібні
    tgOffice_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: [] }) });
  }
  officeMessage({ text: m[1] + ' ' + m[2], chat: { id: from }, message_id: 0 });
}

/** «на руках» — усе непродане: статус, скільки днів, що зробити далі (кнопки — головна дія). */
function onHandCommand_(msg) {
  if (!/^\/?(?:на руках|склад|що на руках)$/i.test(String(msg.text || '').trim())) return false;
  const today = iso_(new Date()), ev = events_();
  const open = ledgerRows_().filter(function (r) { return ['Продано', 'Повернено', 'Скасовано'].indexOf(r.status) < 0; });
  if (!open.length) { notify_('На руках нічого — усе продано. 👍'); return true; }
  // 14.10 (крок 8): згруповано за наступною дією — що робити видно з заголовка групи, без «→ …» у кожному рядку
  const groups = [['🧪 Протестувати', ['Отримано'], 'перевірив', 'test', 'Протестувати'],
    ['💶 Можна продавати', ['Перевірено'], 'продати', 'sell', 'Можна продавати'],
    ['🚚 Ще йде до тебе', ['Оплачено', 'В дорозі'], 'отримав', 'way', 'Йде до тебе'],
    ['🏷 На eBay, чекає покупця', ['Виставлено'], '', 'ebay', 'На eBay, чекає покупця'],
    ['🚩 Проблема — заяви продавцю / eBay / KA', ['Проблема'], '', 'problem', 'Проблема']];
  const acts = [], blocks = [];
  groups.forEach(function (g) {
    const list = open.filter(function (r) { return g[1].indexOf(r.status) >= 0; });
    if (!list.length) return;
    blocks.push('<b>' + g[0] + '</b>\n<blockquote>' + list.map(function (r) {
      const d = r.date ? days_(r.date, today) : null, e = ev[r.n] || {};
      if (g[2]) acts.push([g[2], r.n]);
      return '№' + r.n + ' ' + h_(String(r.title).slice(0, 40).trim()) + (d != null ? ' · ' + d + ' дн.' : '') +
        (e.track && g[2] === 'отримав' ? ' · трек ' + h_(e.track) : '');
    }).join('\n') + '</blockquote>');
  });
  const rest = open.filter(function (r) { return !groups.some(function (g) { return g[1].indexOf(r.status) >= 0; }); });
  if (rest.length) blocks.push('<b>Інше</b>\n<blockquote>' + rest.map(function (r) { return '№' + r.n + ' ' + h_(String(r.title).slice(0, 40)) + ' · ' + h_(r.status); }).join('\n') + '</blockquote>');
  const spent = open.reduce(function (a, r) { return a + (Number(r.spent) || 0); }, 0);
  notify_('📦 На руках: ' + open.length + ' · у товарі ≈ ' + spent.toFixed(0) + ' €\n\n' + blocks.join('\n\n'),
          acts.length ? btns_(acts.slice(0, 10), [PARCELS_BTN]) : { inline_keyboard: [[PARCELS_BTN]] }, 'HTML');
  try { onHandSheet_(open, groups, today); } catch (e) { console.log('аркуш: ' + e); }
  return true;
}

/** 17.10 (користувач: «очі пам'ятають»): аркуш з фото — під кожним №N сама планка (GitHub, режим onhand). */
function onHandSheet_(open, groups, today) {
  const sh = ledger_().getSheetByName('Угоди'), last = open[open.length - 1].n;
  const notes = sh.getRange(LEDGER_FIRST, COL.note, last, 1).getValues(), links = sh.getRange(LEDGER_FIRST, COL.link, last, 1).getValues();
  const out = groups.map(function (g) {
    return { title: g[4], kind: g[3], items: open.filter(function (r) { return g[1].indexOf(r.status) >= 0; }).map(function (r) {
      return { n: r.n, title: String(r.title).slice(0, 90), days: r.date ? days_(r.date, today) : null,
        photos: cleanPhotos_(r.n).map(function (f) { return f.id; }).slice(0, 4),
        item_id: listingId_((notes[r.n - 1] || [''])[0]) || (/^\d{12}$/.test(r.id) ? r.id : ''), link: String((links[r.n - 1] || [''])[0] || '') };
    }) };
  }).filter(function (g) { return g.items.length; });
  if (!out.length) return;
  sellDispatch_({ mode: 'onhand', rt: PropertiesService.getScriptProperties().getProperty('EBAY_RT') || '', groups: out });
}

/** Один раз: вебхукам обох ботів дозволити натискання кнопок (callback_query); адреса й черга — без змін. */
function enableButtons_() {
  const props = PropertiesService.getScriptProperties();
  if (props.getProperty('WEBHOOK_CB') === '1') return;
  [props.getProperty('OFFICE_BOT_TOKEN'), props.getProperty('TELEGRAM_BOT_TOKEN')].filter(Boolean).forEach(function (tok) {
    const info = JSON.parse(UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/getWebhookInfo', { muteHttpExceptions: true }).getContentText() || '{}');
    const url = ((info || {}).result || {}).url;
    if (!url) return;
    UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/setWebhook', { method: 'post', muteHttpExceptions: true,
      payload: { url: url, allowed_updates: '["message","callback_query"]' } });
  });
  props.setProperty('WEBHOOK_CB', '1');
}


// ------------------------------------------------------------------ «✅ Купив (самовивіз)» на картці основного бота (09.10)
// Самовивіз готівкою: листа від KA не буде, тож облік не дізнався б про покупку. Кнопка записує рядок одразу
// (назва — з картки, ціна — з оголошення; інша — виправ у таблиці), статус «Отримано» і запускає відлік перевірки.
function tgMain_(method, payload) {
  const tok = PropertiesService.getScriptProperties().getProperty('TELEGRAM_BOT_TOKEN');
  return UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/' + method, { method: 'post', payload: payload, muteHttpExceptions: true });
}

function cardTitle_(message) {   // назва — останній курсивний фрагмент картки (<i>…</i>)
  const t = String((message || {}).text || ''), it = ((message || {}).entities || []).filter(function (e) { return e.type === 'italic'; });
  const last = it[it.length - 1];
  return (last ? t.substr(last.offset, last.length) : t.split('\n').filter(Boolean).pop() || '').trim().slice(0, 150);
}

function mainCallback(cq) {
  const props = PropertiesService.getScriptProperties(), chat = props.getProperty('TELEGRAM_CHAT_ID');
  const m = String(cq.data || '').match(/^b\|(\d{6,})\|(\d{1,5})$/);
  const from = cq.message && cq.message.chat ? cq.message.chat.id : '';
  if (!m || !chat || String(from) !== String(chat) || !props.getProperty('LEDGER_ID')) {
    tgMain_('answerCallbackQuery', { callback_query_id: cq.id });
    return;
  }
  const id = 'ka:' + m[1];
  // кнопку з картки прибираємо (решта кнопок лишається)
  const kb = ((cq.message.reply_markup || {}).inline_keyboard || [])
    .map(function (row) { return row.filter(function (b) { return !b.callback_data; }); }).filter(function (row) { return row.length; });
  tgMain_('editMessageReplyMarkup', { chat_id: chat, message_id: cq.message.message_id, reply_markup: JSON.stringify({ inline_keyboard: kb }) });
  if (findRow_(id, null, false)) { tgMain_('answerCallbackQuery', { callback_query_id: cq.id, text: 'Уже в обліку' }); return; }
  const title = cardTitle_(cq.message) || 'покупка з KA ' + m[1];
  const row = addPurchase_({ title: title, src: 'Самовивіз Гамбург', link: 'https://www.kleinanzeigen.de/s-anzeige/' + m[1],
                             price: Number(m[2]) || null, fee: '', id: id, status: 'Отримано', note: 'з кнопки «Купив»' });
  const n = row - LEDGER_FIRST + 1;
  markEvent_(n, 'got', iso_(new Date()));
  tgMain_('answerCallbackQuery', { callback_query_id: cq.id, text: '📒 Записав №' + n });
  const stext = '📒 Записав покупку №' + n + ' (самовивіз): ' + title + ' — ' + m[2] + ' €. Заплатив інакше — виправ ціну в таблиці.\n' +
          '🧪 Протестуй: ' + testTip_(category_(title)) + '.', skb = btns_([['перевірив', n], ['проблема', n]]);
  planAfter_(notify_(stext, skb), n, title, Number(m[2]) || null, stext, skb);
}


// ------------------------------------------------------------------ листи eBay про продаж → бот (09.10)
// Питання покупця, пропозиції ціни й зустрічні, повернення / запити «не отримав», виплати. Формулювання eBay різні,
// тож тип і суть визначає Gemini (як для відповідей продавців KA); для питання — ще й чернетка відповіді німецькою
// (надсилаєш сам). Виплата → нотатка в обліку й реальна комісія eBay (чи справді 6,5%, чи 0% для приватних).
const EBAY_MAIL_QUERY = 'from:ebay newer_than:3d subject:(frage OR nachricht OR preisvorschlag OR gegenangebot OR rückgabe OR ' +
  'zurückgeben OR rücksendung OR fall OR anfrage OR auszahlung OR garantie OR "nicht erhalten" OR versandetikett) -subject:bestellbestätigung';
const EBAY_KINDS = {
  question: '❓ <b>Питання покупця</b>', message: '💬 <b>Повідомлення покупця</b>', offer: '🤝 <b>Пропозиція ціни</b>',
  counter: '🔁 <b>Зустрічна пропозиція</b>',
  return: '↩️ <b>Повернення</b>', case: '⚠️ <b>Запит / суперечка</b>', payout: '💶 <b>Виплата eBay</b>' };

function ebayMailGemini_(subject, body) {
  const key = PropertiesService.getScriptProperties().getProperty('GEMINI_API_KEY');
  if (!key) return null;
  const prompt = 'Лист від eBay.de користувачу (він купує і продає вживану техніку як приватна особа). Тема: "' + subject + '".\n' +
    'Поверни JSON: {"kind": "question" (покупець питає про товар до покупки) | "message" (покупець пише вже після покупки: ' +
    'коли відправка, трек, самовивіз, оплата, адреса) | "offer" (пропозиція ціни, Preisvorschlag) | "counter" ' +
    '(зустрічна пропозиція, Gegenangebot) | "return" (повернення, Rückgabe) | "case" (запит/суперечка: nicht erhalten, eBay-Garantie, ' +
    'Fall) | "payout" (виплата, Auszahlung) | "label" (користувач купив етикетку доставки, Versandetikett) | "other", "role": "seller" якщо користувач тут продавець, "buyer" якщо покупець (для return: "buyer", коли користувач ' +
    'сам повертає куплене — Rücksendung an den Verkäufer, Erstattung an Sie), ' +
    '"item": назва товару або "", "who": ім\'я іншої сторони або "", "message": текст іншої сторони мовою оригіналу або "", ' +
    '"uk": суть українською в 1–2 реченнях — що зробила/відповіла ІНША сторона (не переказуй, що зробив сам користувач), ' +
    '"message_from": "them" якщо "message" написала інша сторона, "me" якщо це текст самого користувача (eBay цитує його лист), ' +
    '"amount": сума в євро (пропозиція покупця, коли користувач продавець / виплата) або null, ' +
    '"my_amount": сума, яку запропонував сам користувач, або null, "their_amount": сума, яку запропонувала / відповіла інша ' +
    'сторона (зустрічна, Gegenangebot), або null, "listing_price": ціна товару в оголошенні або null, ' +
    '"offer_status": для offer/counter — "pending" (чекає відповіді) | "accepted" (прийнято) | "declined" (відхилено) | ' +
    '"expired" (прострочено, не відповіли вчасно) | "countered" (зустрічна) | "", "deadline": строк відповіді ' +
    'текстом або "", (для label — "amount": ціна етикетки), "reply_de": для question і message — коротка ввічлива відповідь німецькою від продавця (по суті; якщо ' +
    'відповіді не знаєш — попроси уточнити), інакше ""}.\n\nЛист:\n' + String(body).slice(0, 6000);
  const models = ['gemini-flash-lite-latest', 'gemini-flash-latest'];
  for (let i = 0; i < models.length; i++) {
    const r = UrlFetchApp.fetch('https://generativelanguage.googleapis.com/v1beta/models/' + models[i] + ':generateContent', {
      method: 'post', contentType: 'application/json', muteHttpExceptions: true, headers: { 'x-goog-api-key': key },
      payload: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0, responseMimeType: 'application/json' } }) });
    if (r.getResponseCode() !== 200) continue;
    try { return JSON.parse(JSON.parse(r.getContentText()).candidates[0].content.parts[0].text.replace(/^```(?:json)?|```$/g, '')); }
    catch (e) { console.log('Gemini eBay: не JSON'); }
  }
  return null;
}

/** Виплата → до останнього проданого без виплати; → {n, sale, fee} або null. */
/** 31.12 (користувач: «бот не розрізняє комісію eBay від реклами»): що eBay зняв, крім етикетки. Лист про виплату причини не
 *  називає — її знає лише фінансовий звіт (feesFromEbay_); немає розбивки — звірка найближчим запуском, без «скажи Claude». */
function payoutHeld_(p) {
  if (p.held < 0.05) return '\n✅ Більше нічого не знято: ні комісії, ні реклами.';
  if (p.known && Math.abs(p.known.fees - p.held) < 0.05) return '\nЗнято: ' + feesText_(p.known.fees, p.known.ads) + '.';
  PropertiesService.getScriptProperties().setProperty('LISTINGS_WATCH_AT', '0');
  return '\nЩе знято <b>' + p.held.toFixed(2) + ' €</b> (' + (p.held / p.sale * 100).toFixed(1) + '%) — найімовірніше реклама. ' +
    'Точно, реклама це чи комісія, візьму зі звіту eBay і напишу.';
}

function payoutToSale_(amount) {
  const ev = events_();
  const sold = ledgerRows_().filter(function (r) { return r.status === 'Продано' && r.sprice && !(ev[r.n] || {}).payout; })
    .sort(function (a, b) { return String(b.sdate).localeCompare(String(a.sdate)); });
  if (!sold.length || !amount) return null;
  const r = sold[0];
  setEvents_(r.n, { payout: amount });
  const sh = ledger_().getSheetByName('Угоди'), row = r.n + LEDGER_FIRST - 1;
  const note = String(sh.getRange(row, COL.note).getValue() || '');
  sh.getRange(row, COL.note).setValue((note ? note + '; ' : '') + 'виплата eBay ' + amount.toFixed(2) + ' €');
  // 10.10: етикетку, куплену в eBay, eBay віднімає з виплати (155,49 − 6,19 = 149,30 при Transaktionsgebühren 0,00) — це не комісія
  const label = Number(sh.getRange(row, COL.sship).getValue()) || 0;
  // 31.12: різниця може бути рекламою — розбивка зі звіту eBay (FEES_ORDER: №, етикетка, усе знято, з них реклама)
  const f = JSON.parse(PropertiesService.getScriptProperties().getProperty('FEES_ORDER') || '{}');
  const k = Object.keys(f).filter(function (o) { return f[o][0] === r.n && f[o][3] != null; }).pop();
  const held = Math.round(Math.max(0, r.sprice - label - amount) * 100) / 100;
  return { n: r.n, title: r.title, sale: r.sprice, label: label, held: held, known: k ? { fees: f[k][2], ads: f[k][3] } : null };
}

/** 19.10: повернення DDR5 №7 (ми — покупець) прийшло з порадою для продавця. Хто ми: слова eBay до покупця або товар
 *  з листа — наша покупка, яку ми не продаємо (не «Виставлено» / «Продано»). */
function returnAsBuyer_(item, text) {
  if (/ihre?\s+r[üu]cksendung|sie\s+(?:erhalten|bekommen)\s+(?:ihr\s+geld|ihre\s+(?:r[üu]ck)?erstattung|eine\s+(?:r[üu]ck)?erstattung)|r[üu]ckerstattung\s+an\s+sie|sie\s+haben\s+(?:den|die|das)\s+artikel\s+zur[üu]ckgeschickt/i.test(String(text || ''))) return true;
  const words = function (x) { return String(x || '').toLowerCase().split(/[^a-zа-яіїєґ0-9]+/i).filter(function (w) { return w.length >= 3; }); };
  const want = words(item);
  if (want.length < 2) return false;
  const hit = ledgerRows_().filter(function (r) {
    const have = words(r.title);
    return want.filter(function (w) { return have.indexOf(w) >= 0; }).length >= Math.ceil(want.length * 0.6);
  });
  return hit.length > 0 && hit.every(function (r) { return ['Виставлено', 'Продано'].indexOf(r.status) < 0; });
}

/** Що з пропозицією: з відповіді Gemini, інакше — за словами eBay у темі / тексті. */
function offerStatus_(g, subject) {
  const st = String(g.offer_status || '').toLowerCase();
  if (st) return st;
  const t = String(subject || '') + ' ' + String(g.message || '') + ' ' + String(g.uk || '');
  return /nicht rechtzeitig|abgelaufen|прострочен/i.test(t) ? 'expired' : /abgelehnt|відхилен/i.test(t) ? 'declined'
    : /angenommen|прийнят/i.test(t) ? 'accepted' : /gegenangebot|зустрічн/i.test(t) ? 'countered' : 'pending';
}

function ebayMailText_(g, subject, link) {
  const kindText = EBAY_KINDS[g.kind] || '📨 <b>Лист eBay</b>';
  const lines = [kindText + (g.item ? ' · <i>' + esc_(String(g.item).slice(0, 70)) + '</i>' : '')];
  const offerKind = g.kind === 'offer' || g.kind === 'counter', buyer = g.role === 'buyer';
  const eur = function (x) { return Number(x).toFixed(2).replace(/\.00$/, '') + ' €'; };
  // 10.10: свій же лист (eBay його цитує) і переказ «ви надіслали пропозицію» не показуємо — цікава відповідь і суми
  if ((g.who || g.message) && !(g.message_from === 'me' || (buyer && offerKind && g.message_from !== 'them'))) {
    lines.push((g.who ? esc_(g.who) + ': ' : '') + (g.message ? '«' + esc_(String(g.message).slice(0, 500)) + '»' : ''));
  }
  if (buyer && (g.kind === 'return' || g.kind === 'case')) {   // 19.10: «дивне повідомлення — подумав, що мені щось повертають»
    lines[0] = (g.kind === 'return' ? '↩️ <b>Твоє повернення (ти покупець)</b>' : '⚠️ <b>Твій запит як покупця</b>') +
      (g.item ? ' · <i>' + esc_(String(g.item).slice(0, 70)) + '</i>' : '');
    lines.length = 1;
    if (g.who) lines.push('Продавець: ' + esc_(g.who));
    if (g.message && g.message_from === 'them') lines.push('«' + esc_(String(g.message).slice(0, 500)) + '»');
    if (g.uk) lines.push('🇺🇦 ' + esc_(g.uk));
    if (g.amount) lines.push('💶 Сума до повернення: ' + eur(g.amount));
    lines.push('Що робити: нічого — чекай гроші. Не прийшли в строк або продавець відмовляє — Mein eBay → Käufe → цей товар → ' +
      '«eBay einschalten» (eBay-Garantie). Квитанцію про відправку не викидай до повернення грошей.');
    return { text: lines.filter(Boolean).join('\n'), markup: link ? { inline_keyboard: [[{ text: '🔗 Відкрити в eBay', url: link }]] } : null };
  }
  if (g.uk && !(buyer && offerKind)) lines.push('🇺🇦 ' + esc_(g.uk));
  if (offerKind && buyer) {
    const mine = Number(g.my_amount) || (Number(g.their_amount) ? null : Number(g.amount)) || null;
    const theirs = Number(g.their_amount) || null;
    const status = offerStatus_(g, subject);
    // 10.10: підсумок пропозиції — одним рядком, без «відповідай в eBay» і без ціни-старту аукціону
    if (status === 'declined' || status === 'expired' || status === 'accepted') {
      const sum = mine ? eur(mine) : '';
      return { text: lines[0] + '\n' + (status === 'accepted' ? '✅ Пропозицію ' + sum + ' прийнято — оплати в eBay (Mein eBay → Käufe).'
        : status === 'expired' ? '⌛ Пропозиція ' + sum + ' прострочена — продавець не відповів вчасно.'
        : '❌ Пропозицію ' + sum + ' відхилено.'),
        markup: link ? { inline_keyboard: [[{ text: '🔗 Відкрити в eBay', url: link }]] } : null };
    }
    if (mine) lines.push('💶 Твоя пропозиція: <b>' + eur(mine) + '</b>');
    lines.push(theirs ? '🔁 Відповідь продавця: <b>' + eur(theirs) + '</b>' + (mine ? ' (+' + eur(theirs - mine) + ' до твоєї)' : '')
      : '⏳ Продавець ще не відповів.');
    if (Number(g.listing_price) > 5) lines.push('🏷 Ціна в оголошенні: ' + eur(g.listing_price));   // 1 € — лише старт аукціону
    lines.push(theirs ? 'Відповідай в eBay: прийняти, відхилити або своя зустрічна.' : '');
  } else if (offerKind && (g.amount || g.their_amount)) {
    lines.push('💶 Пропозиція покупця: <b>' + eur(g.amount || g.their_amount) + '</b>' +
      (Number(g.listing_price) ? ' (ціна в оголошенні ' + eur(g.listing_price) + ')' : '') +
      ' — якщо в оголошенні стоять пороги, eBay прийме / відхилить сам; інакше — кнопки нижче або «Annehmen», «Ablehnen», «Gegenangebot» в eBay.');
  }
  if (g.deadline) lines.push('⏰ Строк: ' + esc_(g.deadline));
  if (g.kind === 'return' || g.kind === 'case') {
    lines.push('Що робити: відповісти в eBay протягом 3 робочих днів, інакше eBay вирішить сам на користь покупця. ' +
      'Товар справний (ти тестував, є фото MemTest86) — напиши це й додай фото; «передумав» у приватного продавця — повернення ' +
      'можна не приймати. Не впевнений — напиши Claude.');
  }
  if ((g.kind === 'question' || g.kind === 'message') && g.reply_de) lines.push('✍️ Відповідь (натисни — скопіюється):\n<code>' + esc_(g.reply_de) + '</code>');
  if (!g.uk && !g.message) lines.push(esc_(subject));
  return { text: lines.filter(Boolean).join('\n'), markup: link ? { inline_keyboard: [[{ text: '🔗 Відкрити в eBay', url: link }]] } : null };
}

/** 02.01 (користувач: «кидає на пусту сторінку eBay, а не на конкретну угоду»): куди веде кнопка під листом eBay.
 *  Логотип у листі — теж посилання: «ebay.de/?…&mesgId=…», тож слово шукаємо лише в шляху, до «?».
 *  Пропозиція ціни → саме оголошення (номер із тексту, посилання з назвою товару, перше посилання на товар — далі в листі
 *  бувають «схожі товари»); номера немає → «Gebote & Preisvorschläge». Решта листів → розмова / повернення, інакше товар. */
function ebayMailLink_(g, html, body) {
  const h = String(html || '').replace(/&amp;/g, '&');
  const page = (h.match(/https:\/\/[a-z.]*ebay\.de\/[^"'\s<>?]*(?:mesg|msg|contact|return|rueckgabe|casemanagement|resolution)[^"'\s<>]*/i) || [])[0] || '';
  const ID = /(?:\/|%2F)itm(?:\/|%2F)(?:[^\/\s"'<>?%]*(?:\/|%2F))?(\d{12})(?!\d)/i;
  const norm = function (x) { return String(x || '').replace(/<[^>]+>/g, ' ').toLowerCase().replace(/[^a-zа-яіїєґäöüß0-9]+/g, ' ').trim(); };
  const want = norm(g.item).slice(0, 25).trim();
  const named = want.length < 6 ? [] : (h.match(/<a\b[^>]*>[\s\S]*?<\/a>/gi) || []).filter(function (a) {
    return ID.test(a) && norm(a + ' ' + ((a.match(/\b(?:alt|title)="([^"]*)"/i) || [])[1] || '')).indexOf(want) >= 0; });
  const id = (String(body || '').match(/(?:Artikelnummer|Artikel-?Nr\.?)[:\s#]*(\d{12})(?!\d)/i) || (named[0] || '').match(ID) ||
    (h + ' ' + String(body || '')).match(ID) || [])[1];
  const item = id ? 'https://www.ebay.de/itm/' + id : '';
  if (g.kind !== 'offer' && g.kind !== 'counter') return page || item;
  return item || (g.role === 'buyer' ? 'https://www.ebay.de/mye/myebay/bidsoffers' : page);
}

function processEbayMail_(log, done) {
  let n = 0;
  mailSearch_(EBAY_MAIL_QUERY, 0, 15, 'ebaymail', Date.now() - 3 * 86400e3).forEach(function (th) {
    th.getMessages().forEach(function (m) {
      if (done[m.getId()] || !/ebay/i.test(m.getFrom())) return;
      done[m.getId()] = 1;
      const subject = m.getSubject() || '', body = m.getPlainBody() || '', html = m.getBody() || '';
      const g = ebayMailGemini_(subject, body) || { kind: /auszahlung/i.test(subject) ? 'payout' : /preisvorschlag/i.test(subject) ? 'offer'
        : /gegenangebot/i.test(subject) ? 'counter' : /rückgabe|zurückgeben|rücksendung/i.test(subject) ? 'return'
        : /fall|garantie|nicht erhalten/i.test(subject) ? 'case' : /versandetikett/i.test(subject) ? 'label'
        : /frage|nachricht/i.test(subject) ? 'question' : 'other' };
      let what = 'eBay: ' + g.kind;
      if (g.kind === 'other') { log.appendRow([m.getId(), m.getDate(), m.getFrom(), subject, what + ' (без повідомлення)', '', '']); return; }
      if (g.kind === 'label') {   // етикетка → «Моя пересилка покупцю» останнього проданого без неї (точний прибуток)
        const amount = Number(g.amount) || money_(((body.match(/(?:betrag|preis|gesamt|summe)[^\d]{0,40}?([\d.]{1,7},\d{2})/i) || [])[1]) || '');
        const sold = ledgerRows_().filter(function (r) { return r.status === 'Продано'; })
          .sort(function (a, b) { return String(b.sdate).localeCompare(String(a.sdate)); });
        const sh = ledger_().getSheetByName('Угоди');
        const r = sold.filter(function (x) { return sh.getRange(x.n + LEDGER_FIRST - 1, COL.sship).getValue() === ''; })[0];
        if (r && amount) sh.getRange(r.n + LEDGER_FIRST - 1, COL.sship).setValue(amount);
        notify_('🏷 Етикетка доставки: ' + (amount ? amount.toFixed(2) + ' €' : 'суму не прочитав') +
                (r && amount ? ' — записав у №' + r.n + ' «' + String(r.title).slice(0, 50) + '» (колонка «Моя пересилка покупцю»).' : ''));
        log.appendRow([m.getId(), m.getDate(), m.getFrom(), subject, 'eBay: етикетка ' + (amount || '?'), r ? r.n + LEDGER_FIRST - 1 : '', '']);
        n++;
        return;
      }
      if (g.kind === 'payout') {
        const amount = Number(g.amount) || money_(((body.match(/auszahlung[^\d]{0,120}?([\d.]{1,7},\d{2})/i) || [])[1]) || '');
        const p = payoutToSale_(amount);
        notify_('💶 <b>Виплата eBay</b>: ' + (amount ? amount.toFixed(2) + ' €' : 'суму не прочитав') +
          (p ? ' — за №' + p.n + ' «' + esc_(String(p.title).slice(0, 50)) + '» (продано за ' + Number(p.sale).toFixed(2) + ' €)' +
            (p.label ? ', мінус етикетка ' + p.label.toFixed(2) + ' €' : '') +
            payoutHeld_(p) : ''), null, 'HTML');
        log.appendRow([m.getId(), m.getDate(), m.getFrom(), subject, 'eBay: виплата ' + (amount || '?'), p ? p.n + LEDGER_FIRST - 1 : '', '']);
        n++;
        return;
      }
      if ((g.kind === 'return' || g.kind === 'case') && g.role !== 'buyer' && returnAsBuyer_(g.item, subject + ' ' + body)) g.role = 'buyer';
      const t = ebayMailText_(g, subject, ebayMailLink_(g, html, body));
      notify_(t.text, ebayMailButtons_(g, t.markup), 'HTML');
      log.appendRow([m.getId(), m.getDate(), m.getFrom(), subject, what, '', '']);
      n++;
    });
  });
  return n;
}


// ------------------------------------------------------------------ звіт MemTest86 файлом (09.10)
// HTML / LOG зі флешки (MemTest86 кладе туди звіт після Esc) з номером у підписі → результат точніше, ніж з фото:
// PASS / FAIL, кількість помилок, моделі планок (SPD). Далі — як із фото: «Перевірено» або «Проблема», рядок у підсумку.
function parseMemtest_(text) {
  const t = String(text || '').replace(/<[^>]+>/g, ' ').replace(/&nbsp;/g, ' ').replace(/\s+/g, ' ');
  const res = (t.match(/(?:test\s+)?result\s*:?\s*(PASS|FAIL)/i) || [])[1];
  const errs = t.match(/(?:total\s+)?errors?\s*:?\s*(\d+)/i);
  const passes = t.match(/(?:passes?|durchl[äa]ufe)\s*(?:completed)?\s*:?\s*(\d+)/i);
  const parts = (t.match(/part\s*(?:no|number|nummer)\.?\s*:?\s*([A-Z0-9][A-Z0-9-]{5,})/gi) || [])
    .map(function (x) { return x.replace(/^.*?:?\s*([A-Z0-9][A-Z0-9-]{5,})$/i, '$1'); });
  if (!res && !errs) return null;
  return { kind: 'memtest', memtest: { errors: errs ? Number(errs[1]) : (res && res.toUpperCase() === 'PASS' ? 0 : null),
    result: res ? res.toUpperCase() : null, pass_done: !!(res || (passes && Number(passes[1]) >= 1)),
    ram: parts.filter(function (x, i, a) { return a.indexOf(x) === i; }).slice(0, 2).join(', ') } };
}

function memtestReport_(msg) {
  const d = msg.document;
  if (!d || !(/html|text|log/i.test(d.mime_type || '') || /\.(?:html?|log|txt)$/i.test(d.file_name || ''))) return false;
  if (!/memtest/i.test((d.file_name || '') + ' ' + (msg.caption || '')) && !/^\s*(?:фото\s*)?№?\s*\d{1,4}\b/i.test(msg.caption || '')) return false;
  let n = Number(((msg.caption || '').match(/^\s*(?:фото\s*)?№?\s*(\d{1,4})\b/i) || [])[1] || 0);
  if (!n) { const open = openRows_(); if (open.length === 1) n = open[0].n; }
  if (!n || !rowByN_(n)) { notify_('🧪 Звіт MemTest86 отримав — напиши номер товару в підписі до файлу (наприклад «3»).'); return true; }
  const props = PropertiesService.getScriptProperties(), tok = officeToken_(props);
  const info = JSON.parse(UrlFetchApp.fetch('https://api.telegram.org/bot' + tok + '/getFile?file_id=' + encodeURIComponent(d.file_id),
    { muteHttpExceptions: true }).getContentText() || '{}');
  const path = ((info || {}).result || {}).file_path;
  const text = path ? UrlFetchApp.fetch('https://api.telegram.org/file/bot' + tok + '/' + path, { muteHttpExceptions: true }).getContentText() : '';
  const g = parseMemtest_(text);
  if (!g) { notify_('🧪 Не знайшов у файлі результату MemTest86 (PASS / FAIL, Errors). Пришли фото екрана.'); return true; }
  tgOffice_('deleteMessage', { chat_id: props.getProperty('TELEGRAM_CHAT_ID'), message_id: msg.message_id });
  photoSummary_(n, g, photosOf_(n).length);
  return true;
}
