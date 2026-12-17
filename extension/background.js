'use strict';
importScripts('config.js');
const allowedHosts = new Set(['auth.openai.com', 'auth0.openai.com', 'login.openai.com',
  'chatgpt.com', 'chat.openai.com', 'platform.openai.com']);
const endpoints = Object.freeze({status: '/ext/status', email: '/ext/email', password: '/ext/password', code: '/ext/code'});
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  let allowed = false;
  try {
    const origin = new URL(sender.url);
    allowed = sender.id === chrome.runtime.id && sender.frameId === 0 &&
      origin.protocol === 'https:' && allowedHosts.has(origin.hostname) &&
      (!origin.port || origin.port === '443');
  } catch {}
  if (!allowed || !message || !Object.hasOwn(endpoints, message.action)) {
    sendResponse({ok: false, error: '当前页面不在登录页面白名单中。'});
    return false;
  }
  fetch(BINDING.origin + endpoints[message.action], {
    headers: {'Authorization': 'Bearer ' + BINDING.token},
    cache: 'no-store', credentials: 'omit', redirect: 'error',
    signal: AbortSignal.timeout(5000)
  }).then(async response => {
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || '本地服务拒绝请求');
    sendResponse({ok: true, data});
  }).catch(() => sendResponse({ok: false, error: '本地服务未连接，请双击“一键启动.bat”后刷新。'}));
  return true;
});
