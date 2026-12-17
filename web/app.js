'use strict';
const $ = id => document.getElementById(id);
const fragment = new URLSearchParams(location.hash.slice(1));
if (fragment.has('key')) {
  sessionStorage.setItem('cah-session', fragment.get('key'));
  history.replaceState(null, '', location.pathname);
}
// In desktop mode the native host authorizes local requests; no management key is stored in this page.
const desktopMode = location.hash === '#desktop' && Boolean(window.chrome?.webview);
const key = desktopMode ? 'desktop' : sessionStorage.getItem('cah-session') || '';
if (desktopMode) {
  $('stop').textContent = '退出账号管家';
  $('desktop-hint').hidden = false;
}
let accounts = [], accountsLoaded = false, stopped = false, toastTimer;
const drafts = new Map();
const folded = new Map(), resultFolds = new Map();
const specialTitles = {other: '其他备注', blank: '未备注', invalid: '已失效'};
let groups = [], shownGroups = [], selectedId = null;
const accountNodes = new Map();
const statusOrder = ['正常', '待授权', '已失效'];
const labelOrder = new Intl.Collator('en', {numeric: true});
const codeCache = new Map(), codeRequests = new Map();
function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
function toast(message, error = false) {
  const surface = document.querySelector('dialog[open]') || document.body;
  if ($('toast').parentNode !== surface) surface.append($('toast'));
  $('toast').textContent = message;
  $('toast').className = error ? 'show error' : 'show';
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {$('toast').className = '';}, error ? 7500 : 3500);
}
async function api(path, data, timeout = 12000) {
  const response = await fetch(path, {
    method: data === undefined ? 'GET' : 'POST',
    headers: {'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json'},
    body: data === undefined ? undefined : JSON.stringify(data),
    cache: 'no-store', credentials: 'omit', redirect: 'error', signal: AbortSignal.timeout(timeout)
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || '本地服务请求失败');
  return result;
}
async function copy(value) {
  try { await navigator.clipboard.writeText(value); }
  catch {
    const input = el('textarea', 'sr-only');
    input.value = value;
    (document.querySelector('dialog[open]') || document.body).append(input);
    input.select();
    const ok = document.execCommand('copy');
    input.remove();
    if (!ok) throw new Error('复制失败，请允许浏览器访问剪贴板后重试。');
  }
}
function button(label, className, action) {
  const node = el('button', className, label);
  node.type = 'button';
  node.addEventListener('click', async () => {
    node.disabled = true;
    try { await action(); } catch (e) { toast(e.message || '操作失败', true); }
    finally { node.disabled = false; }
  });
  return node;
}
function paintCode(id) {
  const nodes = accountNodes.get(id);
  if (!nodes?.digits) return;
  const item = codeCache.get(id);
  nodes.digits.textContent = '------';
  if (!item) { nodes.countdown.textContent = '按需生成 · 点查看或复制'; return; }
  if (item.loading) { nodes.countdown.textContent = '正在生成…'; return; }
  if (item.error) { nodes.countdown.textContent = '读取失败，点查看重试'; return; }
  const remaining = Math.max(0, Math.ceil((item.deadline - performance.now()) / 1000));
  if (!remaining) { nodes.countdown.textContent = '已过期，点查看或复制获取新码'; return; }
  nodes.digits.textContent = item.code;
  nodes.countdown.textContent = remaining + ' 秒内有效';
}
function paintCodes() {
  if (selectedId) paintCode(selectedId);
}
function readCode(id) {
  if (stopped) {
    codeCache.set(id, {error: true}); paintCode(id);
    return Promise.reject(new Error('服务已停止，请启动后点列表上方的“刷新”。'));
  }
  if (codeRequests.has(id)) return codeRequests.get(id);
  const pending = (async () => {
    codeCache.set(id, {loading: true}); paintCode(id);
    const started = performance.now();
    try {
      const data = await api('/api/code', {id}, 5000);
      if (!/^\d{6}$/.test(data.code || '') || !Number.isFinite(data.expires_at) || !Number.isFinite(data.server_time)) {
        throw new Error('验证码响应不完整，请重试。');
      }
      codeCache.set(id, {code: data.code, deadline: started + (data.expires_at - data.server_time) * 1000});
      paintCode(id);
      return data.code;
    } catch (e) {
      codeCache.set(id, {error: true}); paintCode(id);
      throw e;
    } finally {codeRequests.delete(id);}
  })();
  codeRequests.set(id, pending);
  return pending;
}

function icon(name) {
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('class', 'icon ' + name);
  svg.setAttribute('aria-hidden', 'true');
  const use = document.createElementNS(ns, 'use');
  use.setAttribute('href', '#i-' + name);
  svg.append(use);
  return svg;
}
function iconButton(name, label, run) {
  const btn = button('', 'icon-btn ' + name + '-btn', run);
  btn.title = label;
  btn.setAttribute('aria-label', label);
  btn.append(icon(name));
  return btn;
}
function normalized(value) {
  return String(value || '').normalize('NFKC').trim().toLowerCase();
}
// Derive view metadata from the saved note. Never renumber an account or change its profile.
function classify(account) {
  const text = normalized(account.note);
  const space = text.match(/(\d+)\s*号?\s*空间|空间\s*[-#:]?\s*(\d+)\s*号?/);
  const number = space ? (space[1] || space[2]).replace(/^0+(?=\d)/, '') : '';
  const role = /所有者|拥有者|\bowner\b/.test(text) ? '所有者' : /成员|\bmember\b/.test(text) ? '成员' : '';
  const key = account.status === '已失效' ? 'invalid' : number ? 'space-' + number : text ? 'other' : 'blank';
  const title = specialTitles[key] || number + '号空间';
  return {key, title, role, number};
}
function buildGroups(list) {
  const byKey = new Map();
  for (const account of list) {
    const {key, title, role, number} = classify(account);
    if (!byKey.has(key)) {
      const tone = number ? (Number(number) + 5) % 6 : 0;
      byKey.set(key, {key, title, items: [], special: key in specialTitles, tone});
    }
    byKey.get(key).items.push({account, role, number,
      search: normalized([account.label, account.email, account.note, title, role].join(' '))});
  }
  const result = [...byKey.values()];
  const order = {other: 1, blank: 2, invalid: 3};
  result.sort((a, b) => (order[a.key] || 0) - (order[b.key] || 0) || labelOrder.compare(a.title, b.title));
  for (const group of result) {
    group.items.sort((a, b) => Number(b.role === '所有者') - Number(a.role === '所有者') ||
      labelOrder.compare(a.account.label, b.account.label));
  }
  return result;
}
function makeRow({account, role}) {
  const row = el('article', 'account');
  row.dataset.id = account.id;
  row.dataset.status = account.status;
  row.dataset.role = role;
  const show = () => showAccount(account.id);
  const body = el('button', 'identity');
  body.type = 'button';
  body.title = account.note || '查看详情或编辑备注';
  body.addEventListener('click', show);
  const marker = el('span', 'role');
  const roleName = role || '未指定角色';
  marker.title = roleName;
  marker.append(icon(role === '所有者' ? 'crown' : 'member'), el('span', 'sr-only', roleName));
  const label = el('span', 'account-label', account.label);
  const email = el('span', 'email', account.email);
  const state = el('span', 'account-state', account.status);
  body.append(marker, label, email, state);
  const open = iconButton('open', '打开专属窗口 · ' + account.label, () => openWindow(account));
  const more = iconButton('more', '更多操作 · ' + account.label, show);
  more.setAttribute('aria-haspopup', 'dialog');
  row.append(body, open, more);
  row.classList.toggle('has-draft', drafts.has(account.id));
  return {row, body, label};
}
function filtersActive() {
  return Boolean($('search').value.trim() || $('filter').value);
}
function folds() {
  return filtersActive() ? resultFolds : folded;
}
function setExpanded(group, expanded) {
  group.body.hidden = !expanded;
  group.toggle.setAttribute('aria-expanded', String(expanded));
  group.panel.classList.toggle('collapsed', !expanded);
}
function syncCollapseControl() {
  const anyOpen = shownGroups.some(g => !g.body.hidden);
  $('collapse-all').textContent = anyOpen ? '全部收起' : '全部展开';
  $('collapse-all').disabled = !shownGroups.length;
}
function groupPanel(group, items) {
  const section = el('section', 'space-panel');
  section.id = 'group-' + group.key;
  section.dataset.group = group.key;
  section.dataset.tone = group.tone;
  if (group.special) section.classList.add('tray', group.key);
  const toggle = el('button', 'group-toggle');
  toggle.type = 'button';
  toggle.setAttribute('aria-controls', section.id + '-list');
  const symbol = el('span', 'group-icon');
  symbol.append(icon(group.key === 'invalid' ? 'alert' : group.special ? 'folder' : 'layers'));
  const count = items.length === group.items.length ? String(items.length) : items.length + ' / ' + group.items.length;
  toggle.append(symbol, el('span', 'group-title', group.title), el('span', 'group-count', count), icon('down'));
  const heading = el('h3');
  heading.append(toggle);
  const body = el('div', 'roster');
  body.id = section.id + '-list';
  for (const item of items) body.append(accountNodes.get(item.account.id).row);
  section.append(heading, body);
  const view = {panel: section, key: group.key, toggle, body};
  // Hide unassigned/expired rows until requested, except when they are the only section.
  const defaultClosed = group.special && group.key !== 'other' && groups.length > 1 && !filtersActive();
  setExpanded(view, !(folds().get(group.key) ?? defaultClosed));
  toggle.addEventListener('click', () => {
    const expand = body.hidden;
    folds().set(group.key, !expand);
    setExpanded(view, expand);
    syncCollapseControl();
  });
  return view;
}
function render() {
  accountNodes.clear();
  groups = buildGroups(accounts);
  $('jump').replaceChildren(new Option('跳转空间', ''));
  for (const group of groups) {
    $('jump').add(new Option(group.title + '（' + group.items.length + '）', group.key));
    for (const item of group.items) accountNodes.set(item.account.id, makeRow(item));
  }
  $('jump').disabled = !groups.length;
  $('space-count').textContent = groups.filter(g => !g.special).length + ' 个空间';
  $('count').textContent = '共 ' + accounts.length + ' 个账号';
  arrangeAccounts();
}
function arrangeAccounts() {
  const query = normalized($('search').value);
  const status = $('filter').value;
  const exact = query && accounts.find(a => normalized(a.email) === query);
  const spaceQuery = query.match(/^(\d+)\s*号?\s*空间$|^空间\s*[-#:]?\s*(\d+)\s*号?$/);
  const spaceNumber = spaceQuery && (spaceQuery[1] || spaceQuery[2]).replace(/^0+(?=\d)/, '');
  const matches = item => {
    if (status && item.account.status !== status) return false;
    if (exact) return item.account.id === exact.id;
    if (spaceQuery) return item.number === spaceNumber;
    return item.search.includes(query);
  };
  shownGroups = [];
  let total = 0;
  for (const group of groups) {
    const items = group.items.filter(matches);
    if (!items.length) continue;
    total += items.length;
    shownGroups.push(groupPanel(group, items));
  }
  $('accounts').replaceChildren(...shownGroups.map(g => g.panel));
  syncCollapseControl();
  $('clear-search').hidden = !$('search').value;
  $('results').hidden = !filtersActive();
  const result = $('email-lookup-result');
  result.replaceChildren();
  if (exact) {
    result.append(el('span', 'muted', '对应账号'), el('strong', 'lookup-label', exact.label),
      el('span', 'muted', classify(exact).title), button('定位账号', 'text-btn', () => locateAccount(exact.id)));
  } else if (filtersActive()) {
    result.textContent = '找到 ' + total + ' 个账号';
  }
  $('empty').hidden = total > 0 || !accountsLoaded;
  $('empty').querySelector('h2').textContent = accounts.length ? '没有匹配的账号' : '从第一个账号开始';
  $('empty').querySelector('p').textContent = exact ? '该账号不在当前状态筛选中，点上方「定位账号」可查看。'
    : accounts.length ? '试试其他邮箱、编号或空间，或清除筛选。' : '导入后，在账号备注里填写空间和角色，即可自动分组。';
  $('empty-action').textContent = accounts.length ? '清除筛选' : '批量导入';
}
function applyFilters() {
  resultFolds.clear();
  arrangeAccounts();
  window.scrollTo(0, 0);
}
function clearFilters() {
  $('search').value = '';
  $('filter').value = '';
  resultFolds.clear();
}
function reveal(key, id) {
  const group = shownGroups.find(g => g.key === key);
  if (!group) return;
  const target = id ? accountNodes.get(id)?.row : group.panel;
  if (!target) return;
  setExpanded(group, true);
  folds().set(key, false);
  syncCollapseControl();
  (id ? accountNodes.get(id).body : group.toggle).focus({preventScroll: true});
  document.querySelectorAll('.lookup-target').forEach(node => node.classList.remove('lookup-target'));
  target.classList.add('lookup-target');
  const top = target.getBoundingClientRect().top + window.scrollY - $('pinned').getBoundingClientRect().height - 14;
  window.scrollTo(0, Math.max(0, top));
  setTimeout(() => target.classList.remove('lookup-target'), 2200);
}
function locateAccount(id) {
  const account = accounts.find(a => a.id === id);
  if (!account) return;
  clearFilters();
  arrangeAccounts();
  reveal(classify(account).key, id);
}
function jumpTo(key) {
  if (!key) return;
  clearFilters();
  arrangeAccounts();
  reveal(key);
}


async function openWindow(account) {
  await api('/api/open', {id: account.id});
  readCode(account.id).catch(() => toast('窗口已打开，验证码读取失败时可点“查看验证码”重试。', true));
  toast(account.label + ' 专属窗口已打开 ChatGPT 首页');
}
function showAccount(id) {
  const account = accounts.find(item => item.id === id);
  if (!account) return;
  const dialog = $('account-dialog');
  const fields = drafts.get(id) || account;
  selectedId = id;
  $('account-title').textContent = account.label + ' · 账号详情';
  const email = el('p', 'detail-email', account.email);
  const form = el('form', 'account-meta');
  const noteField = el('label', 'note-field', '备注');
  const note = el('input');
  note.id = 'edit-note';
  note.value = fields.note;
  note.placeholder = '例如 7号空间所有者 或 7号空间成员';
  note.maxLength = 1000;
  note.autocomplete = 'off';
  noteField.append(note);
  const stateField = el('label', 'status-field', '状态');
  const status = el('select');
  status.id = 'edit-status';
  for (const value of statusOrder) status.add(new Option(value, value));
  status.value = fields.status;
  stateField.append(status);
  const save = el('button', 'primary', '保存');
  save.type = 'submit';
  const hint = el('p', 'draft-hint');
  hint.setAttribute('aria-live', 'polite');
  const edit = () => {
    const changed = note.value !== account.note || status.value !== account.status;
    const next = {note: note.value, status: status.value};
    if (changed) drafts.set(id, next);
    else drafts.delete(id);
    accountNodes.get(id)?.row.classList.toggle('has-draft', changed);
    const where = classify(next);
    hint.textContent = (changed ? '尚未保存，保存后归入' : '当前分区') + ' · ' + where.title +
      (where.role ? ' · ' + where.role : '');
    hint.classList.toggle('changed', changed);
  };
  note.addEventListener('input', edit);
  status.addEventListener('change', edit);
  edit();
  form.append(noteField, stateField, save);
  form.addEventListener('submit', async event => {
    event.preventDefault();
    if (save.disabled) return;
    const before = classify(account).key;
    const saved = {id, note: note.value, status: status.value};
    note.disabled = status.disabled = save.disabled = true;
    try {
      await api('/api/update', saved);
      account.note = saved.note;
      account.status = saved.status;
      drafts.delete(id);
      if (selectedId === id) dialog.close();
      const destination = classify(account);
      render();
      const row = accountNodes.get(id)?.row;
      if (before !== destination.key || !row?.isConnected) locateAccount(id);
      else if (row) accountNodes.get(id).body.focus({preventScroll: true});
      toast(account.label + ' 已保存 · ' + destination.title);
    } catch (error) {
      toast(error.message, true);
    } finally {
      note.disabled = status.disabled = save.disabled = false;
    }
  });
  const totp = el('div', 'totp');
  const digits = el('div', 'digits', '------');
  const countdown = el('div', 'countdown', '按需生成 · 点查看或复制');
  totp.append(digits, countdown);
  Object.assign(accountNodes.get(id), {digits, countdown});
  const actions = el('div', 'account-actions');
  actions.append(button('打开专属窗口', 'primary', () => openWindow(account)));
  actions.append(button('打开 Cockpit 授权', '', () => {
    dialog.close();
    showAuthorization(id);
  }));
  actions.append(button('查看验证码', '', async () => {await readCode(account.id);}));
  for (const [field, label] of [['email', '复制邮箱'], ['password', '复制密码'], ['code', '复制验证码']]) {
    actions.append(button(label, '', async () => {
      const value = field === 'code' ? await readCode(account.id) : (await api('/api/copy', {id: account.id, field})).value;
      await copy(value); toast(label.replace('复制', '') + '已复制');
    }));
  }
  const remove = button('移除账号', 'danger', async () => {
    if (!confirm('移除 ' + account.label + '？\n\n将从管理列表移除，并停用该账号的填表插件。\n本机保留恢复备份（含账号凭据）及浏览器 Cookie；不会删除官网账号。')) return;
    await api('/api/remove', {id: account.id});
    accounts = accounts.filter(item => item.id !== account.id);
    codeCache.delete(account.id);
    drafts.delete(account.id);
    if (selectedId === account.id) $('account-dialog').close();
    render();
    toast(account.label + ' 已移除，恢复备份和 Cookie 保留在本机');
  });
  const settings = el('details', 'plugin-settings');
  settings.append(el('summary', '', '插件设置'));
  settings.append(button('复制本账号插件目录', 'quiet', async () => {
    const result = await api('/api/extension-path', {id: account.id});
    await copy(result.value); toast('本账号专属插件目录已复制');
  }), document.createTextNode(' '), button('打开本账号扩展页', 'quiet', async () => {
    await api('/api/extensions', {id: account.id});
    toast('在扩展页开启开发人员模式，然后加载刚复制的目录');
  }), el('p', '', '开发人员模式 → 加载解压缩的扩展 → 选择本账号目录 → 刷新登录页。'));

  const bottom = el('div', 'detail-footer');
  bottom.append(settings, remove);
  $('account-content').replaceChildren(email, form, hint, totp, actions, bottom);
  paintCode(id);
  dialog.showModal();
  note.focus({preventScroll: true});
}
$('account-dialog').addEventListener('close', () => {
  const item = accountNodes.get(selectedId);
  if (item) { delete item.digits; delete item.countdown; }
  selectedId = null;
  $('account-content').replaceChildren();
});
function showAuthorization(preselected = '') {
  const select = $('oauth-account');
  select.replaceChildren(new Option('请选择本次授权的账号', ''));
  for (const group of groups) {
    const choices = el('optgroup');
    choices.label = group.title;
    for (const {account} of group.items) choices.append(new Option(account.label + '  ·  ' + account.email, account.id));
    select.append(choices);
  }
  select.value = preselected;
  $('oauth-dialog').showModal();
  (preselected ? $('oauth') : select).focus();
}
$('authorize').addEventListener('click', async () => {
  const account = accounts.find(a => a.id === $('oauth-account').value);
  if (!account) { $('oauth-account').focus(); toast('请先选择账号。', true); return; }
  const url = $('oauth').value.trim();
  if (!url) { $('oauth').focus(); toast('请先粘贴本次授权的完整链接。', true); return; }
  $('authorize').disabled = true;
  try {
    await api('/api/authorize', {id: account.id, url});
    readCode(account.id).catch(() => toast('授权窗口已打开，验证码读取失败时可点“查看验证码”重试。', true));
    if ($('oauth').value.trim() === url) $('oauth').value = '';
    $('oauth-dialog').close();
    toast(account.label + ' 已打开 Cockpit 授权，下一账号请使用新链接');
  } catch (e) { toast(e.message, true); }
  finally { $('authorize').disabled = false; }
});
async function refreshAccounts() {
  accounts = (await api('/api/accounts')).accounts;
  const ids = new Set(accounts.map(account => account.id));
  for (const map of [drafts, codeCache]) {
    for (const id of map.keys()) if (!ids.has(id)) map.delete(id);
  }
  accountsLoaded = true;
  stopped = false;
  render();
}
async function refreshStatus() {
  if (stopped) return;
  try {
    const status = await api('/api/status');
    $('connection-state').textContent = '127.0.0.1 · ' + (status.proxy_ready ? 'Nano 在线' : 'Nano 未启动') + ' · 验证码按需生成';
    $('show-settings').classList.toggle('warning', !status.proxy_ready);
    $('proxy-state').textContent = status.proxy_ready ? '● Nano 65532 端口在线' : '● Nano 未启动，请先打开代理';
    $('proxy-state').className = status.proxy_ready ? 'good' : 'bad';
    const auto = status.capabilities.edge_auto_extension && status.browser === 'edge';
    $('browser-state').textContent = auto ? 'Edge · 自动加载插件已验证' : '浏览器：' + status.browsers.join(' / ') + ' · 可手动加载插件';
  } catch (e) { $('connection-state').textContent = '服务未连接 · 请重新启动'; toast(e.message, true); }
}
$('import').addEventListener('click', async () => {
  $('import').disabled = true;
  $('import-result').replaceChildren();
  try {
    const result = await api('/api/import', {text: $('import-text').value});
    if (result.errors.length) {
      $('import-result').append(el('p', 'error-text', '本次未写入任何账号，请修正以下行：'));
      const list = el('ul', 'error-list');
      for (const error of result.errors) list.append(el('li', '', '第 ' + error.line + ' 行：' + error.message));
      $('import-result').append(list);
    } else {
      $('import-text').value = '';
      $('import-result').append(el('p', 'success', `已导入 ${result.imported} 个账号，跳过 ${result.duplicates} 个重复邮箱。`));
      await refreshAccounts();
      if (result.imported) {
        $('import-result').append(button('查看未备注账号', 'text-btn', () => {
          $('import-dialog').close();
          jumpTo('blank');
        }));
        clearFilters();
        folded.set('blank', false);
        arrangeAccounts();
      }
    }
  } catch (e) { toast(e.message, true); }
  finally { $('import').disabled = false; }
});
$('clear-url').addEventListener('click', () => {$('oauth').value = ''; $('oauth').focus();});

function openImport() {
  $('import-result').replaceChildren();
  $('import-dialog').showModal();
}
$('show-import').addEventListener('click', openImport);
$('show-oauth').addEventListener('click', () => showAuthorization());
for (const id of ['show-settings', 'footer-settings']) {
  $(id).addEventListener('click', () => $('settings-dialog').showModal());
}
for (const close of document.querySelectorAll('dialog .close')) {
  close.addEventListener('click', () => close.closest('dialog').close());
}
$('jump').addEventListener('change', event => {
  const key = event.target.value;
  event.target.value = '';
  jumpTo(key);
});
$('collapse-all').addEventListener('click', () => {
  const close = shownGroups.some(g => !g.body.hidden);
  for (const group of shownGroups) {
    folds().set(group.key, close);
    setExpanded(group, !close);
  }
  syncCollapseControl();
});
$('search').addEventListener('input', applyFilters);
$('filter').addEventListener('change', applyFilters);
$('clear-search').addEventListener('click', () => {
  $('search').value = '';
  applyFilters();
  $('search').focus();
});
$('reset').addEventListener('click', () => {
  clearFilters();
  applyFilters();
  $('search').focus();
});
$('empty-action').addEventListener('click', () => {
  if (accounts.length) $('reset').click();
  else openImport();
});
document.addEventListener('keydown', event => {
  if (event.isComposing || document.querySelector('dialog[open]')) return;
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    event.preventDefault();
    $('search').focus({preventScroll: true});
    $('search').select();
  } else if (event.target === $('search') && event.key === 'Escape') {
    event.preventDefault();
    $('clear-search').click();
  } else if (event.target === $('search') && event.key === 'Enter') {
    const exact = accounts.find(a => normalized(a.email) === normalized($('search').value));
    if (exact) locateAccount(exact.id);
    else if (shownGroups.length === 1) reveal(shownGroups[0].key);
  }
});
function hasPendingWork() {
  return Boolean(drafts.size || $('import-text').value.trim() || $('oauth').value.trim());
}
window.addEventListener('beforeunload', event => {
  if (hasPendingWork()) { event.preventDefault(); event.returnValue = ''; }
});
$('refresh').addEventListener('click', async () => {
  $('refresh').disabled = true;
  try { await refreshAccounts(); await refreshStatus(); toast('账号列表已刷新'); }
  catch (e) { toast(e.message, true); }
  finally { $('refresh').disabled = false; }
});
$('stop').addEventListener('click', async () => {
  if (desktopMode) {
    window.chrome.webview.postMessage('exit');
    return;
  }
  try {
    await api('/api/shutdown', {}); stopped = true;
    codeCache.clear();
    $('settings-dialog').close();
    $('proxy-state').textContent = '管理服务已停止';
    $('browser-state').textContent = '';
    $('connection-state').textContent = '已停止 · 双击桌面快捷方式重新连接'; toast('服务已停止，浏览器 Cookie 会保留');
  } catch (e) { toast(e.message, true); }
});
document.addEventListener('visibilitychange', paintCodes);
if (!key) toast('请运行桌面程序，或用项目根目录里的「一键启动.bat」打开网页版。', true);
else Promise.all([refreshAccounts(), refreshStatus()]).catch(e => {
  $('count').textContent = '读取失败，请重新启动账号管家后点刷新';
  toast(e.message, true);
});
// Only repaint an already requested code's countdown. No background TOTP requests.
setInterval(() => {if (!stopped && selectedId && codeCache.has(selectedId)) paintCodes();}, 1000);
setInterval(() => {if (!document.hidden) refreshStatus();}, 30000);
