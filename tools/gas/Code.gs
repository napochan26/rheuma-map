/**
 * 全国専門医アトラス  掲載の訂正・削除依頼 受付窓口（Google Apps Script）
 *
 * 流れ
 *  1. サイトのフォームから依頼が届く（op=request）→ 名簿と照合し、確認メールを送る
 *  2. 医師がメール内のリンクを開き「依頼を確定する」を押す（op=confirm）
 *  3. 自動反映できる依頼は GitHub に送り、数分でサイトに反映される
 *     自動反映できない依頼は運営者にメールで知らせる（承認リンク付き）
 *  すべての申請はこのスプレッドシートの「申請歴」シートに記録する。
 *
 * 自動反映の基準
 *  - 削除：メールアドレスの確認ができれば反映（個人のメールでも可）
 *  - 所属先の変更・氏名の訂正：所属施設（または移動先の施設）のドメインのメールで確認できた場合に反映
 *  - その他・一覧にない施設への変更：運営者に知らせる
 *
 * スクリプト プロパティ（プロジェクトの設定 → スクリプト プロパティ）
 *  GITHUB_TOKEN  … GitHub の fine-grained トークン（rheuma-map の Contents: Read and write）
 *  ※ そのほか ADMIN_KEY は setup() が自動で作る
 */

const CONFIG = {
  SITE_URL: 'https://napochan26.github.io/rheuma-map/',
  REPO: 'napochan26/rheuma-map',
  SITE_NAME: '全国専門医アトラス',
  CONTACT: 'garapiko314@gmail.com',      // 返信先・運営者への通知先
  PERSONAL_DELETE: true,                 // 個人メールでの削除依頼も自動反映する
  TOKEN_HOURS: 24,                       // 確認リンクの有効時間
  PER_EMAIL_PER_DAY: 3,
  TOTAL_PER_DAY: 80,
};

const SHEET = '申請歴';
const HEAD = ['受付日時', '依頼番号', '状態', '種別', '確認方法', '医師名', '施設', '都道府県', '依頼内容', 'メールアドレス',
  '確認日時', '反映日時', '反映結果', 'メモ', 'tokenHash', 'payload'];
const C = Object.fromEntries(HEAD.map((h, i) => [h, i + 1]));
const ACT = { delete: '掲載の削除', move: '所属先の変更', rename: '氏名の表記の訂正', other: 'その他' };
const PREFS = ["北海道","青森県","岩手県","宮城県","秋田県","山形県","福島県","茨城県","栃木県","群馬県","埼玉県","千葉県","東京都","神奈川県","新潟県","富山県","石川県","福井県","山梨県","長野県","岐阜県","静岡県","愛知県","三重県","滋賀県","京都府","大阪府","兵庫県","奈良県","和歌山県","鳥取県","島根県","岡山県","広島県","山口県","徳島県","香川県","愛媛県","高知県","福岡県","佐賀県","長崎県","熊本県","大分県","宮崎県","鹿児島県","沖縄県"];

/* ---------- 初回設定：エディタでこの関数を1回実行する ---------- */
function setup() {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(SHEET);
  if (!sh) sh = ss.insertSheet(SHEET, 0);
  if (sh.getLastRow() === 0) {
    sh.appendRow(HEAD);
    sh.setFrozenRows(1);
    sh.getRange(1, 1, 1, HEAD.length).setFontWeight('bold').setBackground('#E2F0EF');
    sh.hideColumns(C.tokenHash, 2);
  }
  const pr = PropertiesService.getScriptProperties();
  if (!pr.getProperty('ADMIN_KEY')) pr.setProperty('ADMIN_KEY', Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, ''));
  if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === 'syncResults')) {
    ScriptApp.newTrigger('syncResults').timeBased().everyHours(1).create();
  }
  // 権限の確認のため、各サービスに一度触れておく
  MailApp.getRemainingDailyQuota();
  UrlFetchApp.fetch(CONFIG.SITE_URL + 'requests/overrides.json', { muteHttpExceptions: true });
  Logger.log('準備ができました。GITHUB_TOKEN: ' + (pr.getProperty('GITHUB_TOKEN') ? '設定済み' : '未設定'));
}

/* ---------- サイトからの依頼 ---------- */
function doPost(e) {
  let out;
  try {
    const q = JSON.parse((e && e.postData && e.postData.contents) || '{}');
    if (q.op === 'request') out = handleRequest(q);
    else if (q.op === 'confirm') out = handleConfirm(q);
    else out = { ok: false, message: '不正な依頼です。' };
  } catch (err) {
    console.error(err && err.stack || err);
    try { MailApp.sendEmail({ to: CONFIG.CONTACT, name: CONFIG.SITE_NAME + ' 受付', subject: '【アトラス】受付でエラーが起きました', body: String(err && err.stack || err) + '\n\nGitHub のトークンの期限切れなどが考えられます。設定手順の「うまくいかないとき」をご覧ください。' }); } catch (e2) {}
    out = { ok: false, message: '受付でエラーが起きました。時間をおいてもう一度お試しいただくか、メールでご連絡ください。' };
  }
  return ContentService.createTextOutput(JSON.stringify(out)).setMimeType(ContentService.MimeType.JSON);
}

/* ---------- 運営者用：承認・却下リンク ---------- */
function doGet(e) {
  const p = (e && e.parameter) || {};
  if (!p.op) return page('受付窓口は稼働中です。');
  if (p.k !== PropertiesService.getScriptProperties().getProperty('ADMIN_KEY')) return page('リンクが正しくありません。');
  const lock = LockService.getScriptLock(); lock.waitLock(20000);
  try {
    const sh = sheet(), r = findRow(sh, C['依頼番号'], p.id);
    if (!r) return page('依頼が見つかりません。');
    const st = sh.getRange(r, C['状態']).getValue();
    if (st !== '要確認') return page('この依頼はすでに処理済みです（状態：' + st + '）。');
    if (p.op === 'approve') {
      const payload = JSON.parse(sh.getRange(r, C.payload).getValue() || 'null');
      if (!payload) return page('この依頼は自動では反映できません。内容を確認して、Claude に反映を依頼してください。');
      payload.level = 'admin';
      dispatch(payload);
      setRow(sh, r, { '状態': '反映依頼済', '反映日時': new Date(), 'メモ': '運営者が承認' });
      return page('承認しました。数分でサイトに反映されます。');
    }
    if (p.op === 'reject') {
      setRow(sh, r, { '状態': '却下', 'メモ': '運営者が却下' });
      return page('却下として記録しました。必要に応じて申請者に連絡してください。');
    }
    return page('不明な操作です。');
  } finally { lock.releaseLock(); }
}

function handleRequest(q) {
  if (q.hp) return { ok: true, message: '確認メールを送信しました。' };          // ボット対策（隠し項目）
  const action = String(q.action || '');
  if (!ACT[action]) return { ok: false, message: '依頼の種類を選んでください。' };
  if (!q.ack) return { ok: false, message: 'ご本人であることの確認にチェックを入れてください。' };
  const email = String(q.email || '').trim().toLowerCase();
  if (!/^[^\s@]+@[a-z0-9.-]+\.[a-z]{2,}$/.test(email)) return { ok: false, message: 'メールアドレスを確認してください。' };

  const site = loadSite();
  const fi = Number(q.fi), fr = site.m.f[fi], dr = site.d[fi];
  if (!fr || fr[0] !== q.facName) return { ok: false, message: 'サイトのデータが更新されています。ページを再読み込みしてからお試しください。' };
  const person = dr[1].find(x => norm(x[0]) === norm(q.name));
  if (!person) return { ok: false, message: 'この施設の掲載にお名前が見つかりません。ページを再読み込みしてからお試しください。' };
  const fac = { n: fr[0], a: fr[1], p: fr[2] };
  const emailDom = email.split('@')[1];

  let to = null, toUrl = '', detail = '';
  if (action === 'move') {
    if (q.toFi !== undefined && q.toFi !== null && q.toFi !== '') {
      const tr = site.m.f[Number(q.toFi)];
      if (!tr || tr[0] !== q.toName) return { ok: false, message: '移動先の施設を選び直してください。' };
      to = { n: tr[0], a: tr[1], p: tr[2] }; toUrl = site.d[Number(q.toFi)][0];
      detail = '移動先: ' + tr[0] + '（' + tr[1] + '）';
    } else {
      const t = String(q.toText || '').trim().slice(0, 300);
      if (!t) return { ok: false, message: '移動先の施設を入力してください。' };
      detail = '移動先（一覧にない施設）: ' + t;
    }
  } else if (action === 'rename') {
    const nn = String(q.newName || '').trim();
    if (!nn || norm(nn).length > 30) return { ok: false, message: '正しいお名前を入力してください。' };
    detail = '正しい表記: ' + nn;
  } else if (action === 'other') {
    detail = String(q.note || '').trim().slice(0, 1000);
    if (!detail) return { ok: false, message: 'ご依頼の内容を入力してください。' };
  }
  if (q.note && action !== 'other') detail += (detail ? '\n' : '') + '補足: ' + String(q.note).trim().slice(0, 500);

  const domOK = domainMatches(emailDom, dr[0]) || (toUrl && domainMatches(emailDom, toUrl));
  const level = domOK ? 'domain' : 'email';
  const auto = action === 'delete' ? (domOK || CONFIG.PERSONAL_DELETE)
    : (action === 'move' ? domOK && !!to : action === 'rename' ? domOK : false);

  const lock = LockService.getScriptLock(); lock.waitLock(20000);
  try {
    const sh = sheet(), now = new Date();
    const rows = sh.getLastRow() > 1 ? sh.getRange(2, 1, sh.getLastRow() - 1, HEAD.length).getValues() : [];
    const day = rows.filter(r => now - new Date(r[0]) < 864e5);
    if (day.length >= CONFIG.TOTAL_PER_DAY || MailApp.getRemainingDailyQuota() < 5)
      return { ok: false, message: '現在、受付が混み合っています。時間をおいてお試しいただくか、メールでご連絡ください。' };
    if (day.filter(r => r[C['メールアドレス'] - 1] === email).length >= CONFIG.PER_EMAIL_PER_DAY)
      return { ok: false, message: 'このメールアドレスからの依頼は1日の上限に達しました。' };

    const id = 'R' + Utilities.formatDate(now, 'Asia/Tokyo', 'yyyyMMdd') + '-' + Utilities.getUuid().replace(/-/g, '').slice(0, 6).toUpperCase();
    const token = Utilities.getUuid().replace(/-/g, '') + Utilities.getUuid().replace(/-/g, '');
    const payload = action === 'other' || (action === 'move' && !to) ? null : {
      id, action, name_h: nameHash(person[0]), fac, to: to || undefined,
      new_name: action === 'rename' ? String(q.newName).trim() : undefined, level, received: iso(now),
    };
    sh.appendRow([now, id, '確認待ち', ACT[action], level === 'domain' ? '施設ドメインのメール' : 'メール（施設ドメイン以外）',
      person[0], fac.n, PREFS[fac.p - 1] || '', detail, email, '', '', '', auto ? '' : '確認後に運営者が判断',
      sha(token), payload ? JSON.stringify(payload) : '']);

    const link = CONFIG.SITE_URL + '?rq=' + token;
    MailApp.sendEmail({
      to: email, name: CONFIG.SITE_NAME, replyTo: CONFIG.CONTACT,
      subject: '【' + CONFIG.SITE_NAME + '】掲載の' + (action === 'delete' ? '削除' : '訂正') + 'のご依頼の確認（' + id + '）',
      body: [
        person[0] + ' 様', '',
        CONFIG.SITE_NAME + ' への掲載について、次のご依頼を受け付けました。',
        '', '依頼番号: ' + id, '施設: ' + fac.n, 'ご依頼: ' + ACT[action] + (detail ? '\n' + detail : ''), '',
        'ご本人からのご依頼であれば、' + CONFIG.TOKEN_HOURS + '時間以内に次のリンクを開き「依頼を確定する」を押してください。',
        link, '',
        auto ? '確定後、通常は数分でサイトに反映されます。' : '確定後、内容を確認のうえ反映します。',
        '', 'お心当たりのない場合は、このメールを破棄してください。依頼は確定されません。',
        'ご不明な点は、このメールにご返信ください。', '', '― ' + CONFIG.SITE_NAME, CONFIG.SITE_URL,
      ].join('\n'),
    });
    return { ok: true, id, message: '確認メールを ' + email + ' に送りました。メール内のリンクを開いて依頼を確定してください（' + CONFIG.TOKEN_HOURS + '時間以内）。' };
  } finally { lock.releaseLock(); }
}

function handleConfirm(q) {
  const tok = String(q.token || '');
  if (!/^[0-9a-f]{64}$/.test(tok)) return { ok: false, message: 'リンクが正しくありません。' };
  const lock = LockService.getScriptLock(); lock.waitLock(20000);
  try {
    const sh = sheet(), r = findRow(sh, C.tokenHash, sha(tok));
    if (!r) return { ok: false, message: 'リンクが正しくないか、すでに使われています。' };
    const row = sh.getRange(r, 1, 1, HEAD.length).getValues()[0];
    const st = row[C['状態'] - 1], id = row[C['依頼番号'] - 1];
    if (st !== '確認待ち') return { ok: true, id, status: st, message: 'この依頼はすでに確定しています（依頼番号 ' + id + '）。' };
    if (new Date() - new Date(row[0]) > CONFIG.TOKEN_HOURS * 36e5) {
      setRow(sh, r, { '状態': '期限切れ' });
      return { ok: false, message: 'リンクの有効期限が切れています。お手数ですが、もう一度依頼してください。' };
    }
    const payload = JSON.parse(row[C.payload - 1] || 'null');
    const auto = !row[C['メモ'] - 1];
    setRow(sh, r, { '確認日時': new Date() });
    if (auto && payload) {
      dispatch(payload);
      setRow(sh, r, { '状態': '反映依頼済', '反映日時': new Date() });
      notifyAdmin(row, '自動で反映しました', null);
      return { ok: true, id, status: 'applied', message: 'ご本人確認ができました。通常は数分〜10分ほどでサイトに反映されます（依頼番号 ' + id + '）。' };
    }
    setRow(sh, r, { '状態': '要確認' });
    notifyAdmin(row, '確認をお願いします', payload ? id : null);
    return { ok: true, id, status: 'review', message: 'ご依頼を確定しました。内容を確認のうえ反映します（依頼番号 ' + id + '）。' };
  } finally { lock.releaseLock(); }
}

/* ---------- 反映結果をサイト側の記録から取り込む（1時間ごと） ---------- */
function syncResults() {
  const res = UrlFetchApp.fetch('https://raw.githubusercontent.com/' + CONFIG.REPO + '/main/requests/log.jsonl?t=' + Date.now(), { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) return;
  const log = {};
  res.getContentText().split('\n').filter(Boolean).forEach(l => { try { const o = JSON.parse(l); log[o.id] = o; } catch (e) {} });
  const sh = sheet(); if (sh.getLastRow() < 2) return;
  const vals = sh.getRange(2, 1, sh.getLastRow() - 1, HEAD.length).getValues();
  vals.forEach((v, k) => {
    const o = log[v[C['依頼番号'] - 1]];
    if (o && v[C['状態'] - 1] === '反映依頼済') {
      const msg = { applied: '反映しました', already: 'すでに反映済み', none: '該当なし（すでに掲載なし）', not_found: '該当の掲載が見つかりません', target_not_found: '移動先の施設が見つかりません' }[o.result] || o.result;
      setRow(sh, k + 2, { '状態': o.result === 'applied' || o.result === 'already' || o.result === 'none' ? '反映済' : '要確認', '反映結果': msg + '（' + o.applied + '）' });
    }
  });
}

/* ---------- 補助 ---------- */
function dispatch(payload) {
  const tok = PropertiesService.getScriptProperties().getProperty('GITHUB_TOKEN');
  if (!tok) throw new Error('GITHUB_TOKEN が未設定です');
  const p = JSON.parse(JSON.stringify(payload));
  const r = UrlFetchApp.fetch('https://api.github.com/repos/' + CONFIG.REPO + '/dispatches', {
    method: 'post', contentType: 'application/json', muteHttpExceptions: true,
    headers: { Authorization: 'Bearer ' + tok, Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' },
    payload: JSON.stringify({ event_type: 'listing-request', client_payload: p }),
  });
  if (r.getResponseCode() !== 204) throw new Error('GitHub への送信に失敗: ' + r.getResponseCode() + ' ' + r.getContentText().slice(0, 200));
}

function notifyAdmin(row, what, approveId) {
  const url = ScriptApp.getService().getUrl(), k = PropertiesService.getScriptProperties().getProperty('ADMIN_KEY');
  const lines = [
    '掲載の訂正・削除依頼：' + what, '',
    '依頼番号: ' + row[C['依頼番号'] - 1], '種別: ' + row[C['種別'] - 1], '確認方法: ' + row[C['確認方法'] - 1],
    '医師名: ' + row[C['医師名'] - 1], '施設: ' + row[C['施設'] - 1] + '（' + row[C['都道府県'] - 1] + '）',
    '内容: ' + (row[C['依頼内容'] - 1] || '（なし）'), 'メール: ' + row[C['メールアドレス'] - 1], '',
  ];
  if (what !== '自動で反映しました') {
    if (approveId) lines.push('反映する: ' + url + '?op=approve&id=' + approveId + '&k=' + k, '却下する: ' + url + '?op=reject&id=' + approveId + '&k=' + k);
    else lines.push('この依頼は自動では反映できません。内容を確認して、Claude に反映を依頼してください。');
  }
  lines.push('', '申請歴: ' + SpreadsheetApp.getActiveSpreadsheet().getUrl());
  MailApp.sendEmail({ to: CONFIG.CONTACT, name: CONFIG.SITE_NAME + ' 受付', subject: '【アトラス】' + what + '（' + row[C['依頼番号'] - 1] + '）', body: lines.join('\n') });
}

function loadSite() {
  const get = f => JSON.parse(UrlFetchApp.fetch(CONFIG.SITE_URL + f + '?t=' + Date.now()).getContentText());
  return { m: get('map.json'), d: get('doctors.json') };
}

// メールのドメインが施設サイトのドメインと一致するか（大学病院の www.hosp.xxx-u.ac.jp と xxx-u.ac.jp なども一致とみなす）
const FREE_MAIL = /(^|\.)(gmail\.com|googlemail\.com|yahoo\.co\.jp|yahoo\.com|ymail\.ne\.jp|icloud\.com|me\.com|mac\.com|outlook\.(com|jp)|hotmail\.(com|co\.jp)|live\.(jp|com)|msn\.com|docomo\.ne\.jp|ezweb\.ne\.jp|au\.com|softbank\.ne\.jp|i\.softbank\.jp|nifty\.com|biglobe\.ne\.jp|ocn\.ne\.jp|so-net\.ne\.jp|ybb\.ne\.jp|plala\.or\.jp|aol\.com|proton\.me|protonmail\.com|gmx\.com|zoho\.com)$/;
const SHARED = ['hosp.go.jp', 'myclinic.ne.jp'];   // 複数の病院が共用するドメイン：サブドメインまで一致が必要
const PORTAL = /(^|\.)(jimdo\.com|jimdofree\.com|jimdosite\.com|wixsite\.com|wix\.com|ameblo\.jp|fc2\.com|google\.com|facebook\.com|instagram\.com|note\.com|hatenablog\.com|goo\.ne\.jp|byoinnavi\.jp|caloo\.jp|hospita\.jp|qlife\.jp|doctorsfile\.jp|epark\.jp|github\.io|webnode\.jp|studio\.site|peraichi\.com)$/;
function siteDomain(url) {
  let h;
  try { h = String(url).match(/^https?:\/\/([^\/:?#]+)/i)[1].toLowerCase(); } catch (e) { return null; }
  h = h.replace(/^www\d*\./, '');
  if (PORTAL.test(h)) return null;
  for (const s of SHARED) if (h === s || h.endsWith('.' + s)) return h === s ? null : h;
  const L = h.split('.');
  const sl = L.slice(-2).join('.');
  let n = 2;
  if (/^(ac|co|or|ne|go|ed|gr|ad|lg)\.jp$/.test(sl)) n = sl === 'lg.jp' ? 4 : 3;
  else if (L.length >= 3 && L[L.length - 1] === 'jp' && /^(hokkaido|aomori|iwate|miyagi|akita|yamagata|fukushima|ibaraki|tochigi|gunma|saitama|chiba|tokyo|kanagawa|niigata|toyama|ishikawa|fukui|yamanashi|nagano|gifu|shizuoka|aichi|mie|shiga|kyoto|osaka|hyogo|nara|wakayama|tottori|shimane|okayama|hiroshima|yamaguchi|tokushima|kagawa|ehime|kochi|fukuoka|saga|nagasaki|kumamoto|oita|miyazaki|kagoshima|okinawa)$/.test(L[L.length - 2])) n = 3;
  return L.length >= n ? L.slice(-n).join('.') : null;
}
function domainMatches(emailDom, url) {
  if (!emailDom || FREE_MAIL.test(emailDom)) return false;
  const sd = siteDomain(url);
  return !!sd && (emailDom === sd || emailDom.endsWith('.' + sd));
}

function norm(s) { return String(s || '').replace(/[\s　]+/g, ''); }
function sha(s) {
  return Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, s, Utilities.Charset.UTF_8)
    .map(b => ('0' + ((b + 256) % 256).toString(16)).slice(-2)).join('');
}
function nameHash(name) { return sha('atlas:' + norm(name)).slice(0, 24); }   // tools/listing_requests.py と同じ
function iso(d) { return Utilities.formatDate(d, 'Asia/Tokyo', "yyyy-MM-dd'T'HH:mm:ss'+09:00'"); }
function sheet() { return SpreadsheetApp.getActiveSpreadsheet().getSheetByName(SHEET); }
function findRow(sh, col, val) {
  if (sh.getLastRow() < 2) return 0;
  const v = sh.getRange(2, col, sh.getLastRow() - 1, 1).getValues();
  for (let i = v.length - 1; i >= 0; i--) if (String(v[i][0]) === String(val)) return i + 2;
  return 0;
}
function setRow(sh, r, o) { Object.keys(o).forEach(k => sh.getRange(r, C[k]).setValue(o[k])); }
function page(msg) {
  return HtmlService.createHtmlOutput('<meta name="viewport" content="width=device-width,initial-scale=1"><div style="font-family:sans-serif;max-width:520px;margin:40px auto;padding:0 16px;line-height:1.8"><h2 style="font-size:18px">' + CONFIG.SITE_NAME + ' 受付</h2><p>' + msg + '</p></div>').setTitle(CONFIG.SITE_NAME + ' 受付');
}
