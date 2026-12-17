(() => {
  'use strict';
  if (window.top !== window || document.getElementById('codex-account-helper-panel')) return;
  let panel, root, codeNode, timerNode, labelNode, noticeNode, fillButton, stepNode;
  let busy = false, polling = false, lastNotice = 0, noticeTimer;
  const authHosts = new Set(['auth.openai.com', 'auth0.openai.com', 'login.openai.com']);
  const pause = ms => new Promise(resolve => setTimeout(resolve, ms));
  function make(tag, text, className) {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  }
  function visible(input) {
    const style = getComputedStyle(input);
    return input.isConnected && !input.disabled && !input.readOnly && input.type !== 'hidden' &&
      input.getClientRects().length > 0 && style.display !== 'none' && style.visibility !== 'hidden' && style.opacity !== '0';
  }
  function describe(input) {
    return [input.type, input.name, input.id, input.autocomplete, input.placeholder,
      input.getAttribute('aria-label'), ...(input.labels ? [...input.labels].map(x => x.textContent) : [])].join(' ').toLowerCase();
  }
  function detect() {
    const inputs = [...document.querySelectorAll('input')].filter(visible);
    const text = (document.querySelector('main') || document.body).innerText.toLowerCase();
    const authenticator = /authenticator|authentication app|authentication code|two.factor|2fa|身份验证器|身份验证应用|双重验证|两步验证|验证器/.test(text);
    const mailCode = /check your (?:email|inbox)|email (?:verification )?code|(?:sent|send).{0,50}(?:code).{0,50}(?:email|e-mail)|(?:code).{0,40}sent to|邮箱验证码|邮件.{0,25}验证码|验证码.{0,25}邮件/.test(text);
    const otpHint = authenticator || /verification code|security code|one.time (?:code|password)|验证码|动态口令|安全代码/.test(text);
    const split = inputs.filter(input => input.maxLength === 1 &&
      (input.inputMode === 'numeric' || /[0-9]|\\d/.test(input.pattern) || /code|otp/.test(describe(input))));
    const otp = inputs.find(input => input.autocomplete === 'one-time-code' ||
      (/otp|totp|verification.?code|auth.?code|security.?code|验证码/.test(describe(input)) && input.type !== 'password') ||
      (input.maxLength === 6 && (input.inputMode === 'numeric' || otpHint)) ||
      (otpHint && /^(text|tel|number)$/.test(input.type) && /\bcode\b|\btoken\b/.test(describe(input))));
    if ((split.length === 6 && otpHint) || otp) {
      if (mailCode && !authenticator) return {kind: 'mail', label: '邮箱验证码需到邮箱中查看', inputs: []};
      return {kind: 'code', label: '2FA 验证码', inputs: split.length === 6 && otpHint ? split : [otp]};
    }
    const password = inputs.find(input => input.type === 'password' && input.autocomplete !== 'new-password');
    if (password) return {kind: 'password', label: '密码', inputs: [password]};
    const email = inputs.find(input => input.type === 'email' || input.autocomplete === 'username' ||
      /(?:^|[\s_-])(?:email|username)(?:$|[\s_-])|邮箱|电子邮件/.test(describe(input)));
    if (email) return {kind: 'email', label: '邮箱', inputs: [email]};
    return {kind: 'none', label: '等待登录输入框', inputs: []};
  }
  async function request(action) {
    const result = await chrome.runtime.sendMessage({action});
    if (!result?.ok) throw new Error(result?.error || '插件连接中断，请刷新登录页。');
    return result.data;
  }
  function notice(message, error = false) {
    if (!noticeNode) return;
    noticeNode.textContent = message;
    noticeNode.className = error ? 'notice error' : 'notice';
    lastNotice = Date.now();
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { if (noticeNode) noticeNode.textContent = '填入后，请在页面上点“继续”或确认授权。'; }, 6000);
  }
  async function copy(value) {
    try { await navigator.clipboard.writeText(value); }
    catch {
      const input = make('textarea');
      input.value = value; input.style.cssText = 'position:fixed;left:0;top:0;width:1px;height:1px;opacity:0';
      root.append(input); input.focus(); input.select();
      const ok = document.execCommand('copy'); input.remove();
      if (!ok) throw new Error('无法复制，请使用本地管理页的复制按钮。');
    }
  }
  function setNativeValue(input, value) {
    input.focus();
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
    setter.call(input, value);
    input.dispatchEvent(new InputEvent('input', {bubbles: true, composed: true, inputType: 'insertText', data: value}));
    input.dispatchEvent(new Event('change', {bubbles: true, composed: true}));
  }
  async function freshCode() {
    let item = await request('code');
    if (item.remaining <= 2 && item.period > 2) {
      notice('验证码即将刷新，正在等下一组…');
      await pause(Math.max(150, (item.expires_at - item.server_time) * 1000 + 150));
      item = await request('code');
    }
    return item.code;
  }
  async function fill() {
    const step = detect(), href = location.href;
    if (!step.inputs.length) throw new Error(step.kind === 'mail' ? '这里需要邮箱收到的验证码，TOTP 不适用。' : '尚未识别到登录输入框，可使用下方复制按钮。');
    const value = step.kind === 'code' ? await freshCode() : (await request(step.kind)).value;
    const current = detect();
    if (href !== location.href || current.kind !== step.kind || step.inputs.some(input => !visible(input))) {
      throw new Error('页面已切换，请再点一次填入。');
    }
    if (step.inputs.length === 6) {
      step.inputs.forEach((input, index) => setNativeValue(input, value[index]));
    } else setNativeValue(step.inputs[0], value);
    notice(step.label + '已填入，请在官方页面继续。');
  }
  function actionButton(text, action, className) {
    const button = make('button', text, className);
    button.type = 'button';
    button.addEventListener('click', async event => {
      if (!event.isTrusted || busy) return;
      event.preventDefault(); event.stopPropagation(); busy = true; button.disabled = true;
      try { await action(); }
      catch (e) { notice(e.message || '操作失败，请刷新页面或使用本地复制按钮。', true); }
      finally { busy = false; button.disabled = false; }
    });
    return button;
  }
  function createPanel() {
    panel = make('div'); panel.id = 'codex-account-helper-panel';
    panel.style.cssText = 'all:initial!important;position:fixed!important;right:20px!important;bottom:20px!important;z-index:2147483647!important;display:block!important';
    root = panel.attachShadow({mode: 'closed'});
    const style = make('style');
    style.textContent = `:host{all:initial;font-family:"Segoe UI","Microsoft YaHei",sans-serif;color:#23314a}*{box-sizing:border-box}.box{width:274px;background:#fff;border:1px solid #dce3ef;border-radius:15px;box-shadow:0 10px 45px #15284030;padding:17px;font-size:12px;line-height:1.5}.head{display:flex;align-items:center;justify-content:space-between;margin-bottom:13px;gap:8px}.brand{font-size:10px;letter-spacing:1.2px;color:#8793a8}.label{font-weight:700;font-size:15px;color:#23314a}.mini{padding:2px 8px!important;background:#f2f4f8!important;color:#738197!important;border:none!important}.code{font-family:Consolas,monospace;font-size:32px;letter-spacing:6px;color:#2457df;font-weight:700;line-height:1.25}.count{font-size:10px;color:#7b899e;margin:4px 0 14px}.step{font-size:11px;color:#5f6c80;margin-bottom:8px}button{font:inherit;cursor:pointer;border-radius:8px;border:1px solid #dce3ef;background:#fff;color:#354359;padding:8px;font-size:11px}button:hover{background:#eff3fc}button:disabled{opacity:.5;cursor:wait}.primary{display:block;width:100%;padding:10px;background:#2457df;color:#fff;border-color:#2457df;font-size:13px;font-weight:600}.primary:hover{background:#1b49bd}.copies{display:grid;grid-template-columns:1fr 1fr 1fr;gap:5px;margin-top:8px}.notice{font-size:10px;color:#7b899e;margin:12px 0 0;line-height:1.7;overflow-wrap:anywhere}.error{color:#b13c3c}.collapsed .body{display:none}.collapsed .head{margin:0}.collapsed{width:220px}@media(max-width:480px){.box{width:240px;padding:13px}}`;
    const box = make('section', undefined, 'box'), head = make('div', undefined, 'head'), title = make('div');
    title.append(make('div', 'LOCAL · CODEX', 'brand')); labelNode = make('div', '正在绑定…', 'label'); title.append(labelNode);
    const toggle = make('button', '−', 'mini'); toggle.type = 'button'; toggle.setAttribute('aria-label', '收起或展开账号面板');
    toggle.addEventListener('click', () => {box.classList.toggle('collapsed'); toggle.textContent = box.classList.contains('collapsed') ? '+' : '−';});
    head.append(title, toggle);
    const body = make('div', undefined, 'body');
    codeNode = make('div', '------', 'code'); timerNode = make('div', '正在读取验证码…', 'count');
    stepNode = make('div', '', 'step');
    fillButton = actionButton('一键自动填入', fill, 'primary');
    const copies = make('div', undefined, 'copies');
    for (const [kind, label] of [['email', '复制邮箱'], ['password', '复制密码'], ['code', '复制验证码']]) {
      copies.append(actionButton(label, async () => {
        const value = kind === 'code' ? await freshCode() : (await request(kind)).value;
        await copy(value); notice(label.replace('复制', '') + '已复制。');
      }));
    }
    noticeNode = make('p', '填入后，请在页面上点“继续”或确认授权。', 'notice');
    body.append(codeNode, timerNode, stepNode, fillButton, copies, noticeNode);
    box.append(head, body); root.append(style, box); document.documentElement.append(panel);
  }
  function reconcile() {
    const step = detect();
    const show = authHosts.has(location.hostname) || /\/(auth|login|log-in|signin|sign-in)(\/|$)/i.test(location.pathname) || step.kind !== 'none';
    if (show && !panel) {createPanel(); poll();}
    if (panel) {
      panel.style.setProperty('display', show ? 'block' : 'none', 'important');
      stepNode.textContent = '当前步骤：' + step.label;
    }
  }
  async function poll() {
    if (!panel || panel.style.display === 'none' || document.hidden || polling) return;
    polling = true;
    try {
      const data = await request('status');
      labelNode.textContent = data.label;
      codeNode.textContent = data.code;
      timerNode.textContent = data.remaining + ' 秒后刷新 · 每 ' + data.period + ' 秒一组';
    } catch (e) {
      codeNode.textContent = '------'; timerNode.textContent = '本地服务未连接';
      if (Date.now() - lastNotice > 5000) notice(e.message, true);
    } finally {polling = false;}
  }
  let scheduled;
  new MutationObserver(() => {clearTimeout(scheduled); scheduled = setTimeout(reconcile, 120);})
    .observe(document.documentElement, {childList: true, subtree: true});
  addEventListener('popstate', reconcile);
  document.addEventListener('visibilitychange', () => {reconcile(); poll();});
  reconcile();
  setInterval(() => {reconcile(); poll();}, 1000);
})();
