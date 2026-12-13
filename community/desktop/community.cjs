'use strict';

const fs = require('node:fs');
const path = require('node:path');
const { app, BrowserWindow } = require('electron');

const HOME = 'https://epic7-community.zlongame.com/';

function official(url) {
  try { return new URL(url).origin === new URL(HOME).origin; }
  catch { return false; }
}

// Runs in the official page. Only a fixed outcome is returned to the app.
// Never read form values, browser storage, network traffic or account details.
function pageStep(mode, previous) {
  if (location.origin !== 'https://epic7-community.zlongame.com') return 'wait';
  const visible = node => node && node.getClientRects().length && getComputedStyle(node).visibility === 'visible';
  const find = (selector, pattern) => [...document.querySelectorAll(selector)]
    .find(node => pattern.test(node.textContent.trim()) && visible(node));
  const click = (node, state) => { node.click(); return state; };
  const notice = find('.van-toast__text,[role="status"],[role="alert"]', /^(登录成功|签到成功|今日已签到|今天已签到|需要登录)/);
  const loginForm = find('.phone-login .title', /^手机号登录$/);
  if (mode === 'login') {
    if (notice && /登录成功/.test(notice.innerText)) return 'ready';
    if (loginForm) return 'form';
    const prompt = find('.personal_information_right', /^登录\/注册$/);
    if (prompt) {
      if (previous !== 'form' && previous !== 'open') {
        return click(prompt, 'open');
      }
      return 'wait';
    }
    if (find('.personal_information_right, .personal button, .personal a', /^(退出登录|编辑资料|个人设置|修改资料)$/)) {
      return 'ready';
    }
    if (!previous) {
      const mine = find('a,button,span,div:not(:has(*))', /^我的$/);
      if (mine) return click(mine, 'mine');
    }
    return 'wait';
  }

  if (loginForm || (notice && /需要登录/.test(notice.innerText))) return 'expired';
  if (!previous) {
    const daily = find('.nav_con .nav_btn', /^每日签到$/);
    return daily ? click(daily, 'daily') : 'wait';
  }
  // Only accept a site confirmation or a signed state in the check-in
  // panel. Text in a post, the navigation item or a click isn't a receipt.
  if (notice && /签到成功|今日已签到|今天已签到/.test(notice.innerText)) return 'signed';
  const panel = '[role="dialog"],.van-popup,[class*="sign" i],[class*="check-in" i]';
  const nodes = [...document.querySelectorAll('button,[role="button"],span,div,p')]
    .filter(n => n.closest(panel) && visible(n) && !n.closest('.nav_con,article,.post'));
  if (nodes.some(n => /^(今日已签到|今天已签到|签到成功)[！!。]?$/.test(n.innerText.trim())
      || (n.innerText.trim() === '已签到' && n.closest('button,[role="button"],.sign-btn,.sign_btn')))) {
    return 'signed';
  }
  if (previous === 'daily') {
    // A popup wrapper may have exactly the same text as its button. Click
    // the innermost matching control so the click reaches the handler.
    const button = nodes.reverse().find(n => /^(立即签到|点击签到|签到|今日签到)$/.test(n.innerText.trim())
      && !n.closest('[disabled],[aria-disabled="true"]'));
    if (button) return click(button, 'requested');
  }
  return 'wait';
}

function start(mode, id) {
  const login = mode === 'login';
  const root = path.join(process.env.APPDATA || app.getPath('appData'), 'aes', 'community-browser', id);
  const profile = path.join(root, 'browser');
  fs.mkdirSync(profile, {recursive: true});
  app.setPath('userData', profile);
  if (!app.requestSingleInstanceLock()) return app.exit(3);

  let win, timer, finished = false, previous = '';
  const deadline = Date.now() + (login ? 600000 : 90000);
  const save = state => {
    // The panel only needs a status. The browser owns the entire profile.
    const file = path.join(root, 'state');
    fs.writeFileSync(file + '.tmp', state, 'utf8');
    fs.renameSync(file + '.tmp', file);
  };
  function finish(state) {
    if (finished) return;
    finished = true;
    clearTimeout(timer);
    save(state);
    app.quit();
  }
  app.on('second-instance', () => {
    if (login && win && !win.isDestroyed()) { win.show(); win.focus(); }
  });
  app.on('window-all-closed', () => finish(login ? 'unconfirmed' : 'retry'));
  async function poll() {
    if (finished || !win || win.isDestroyed()) return;
    if (Date.now() >= deadline) return finish(login ? 'unconfirmed' : 'retry');
    const page = win.webContents;
    if (official(page.getURL()) && !page.isLoadingMainFrame()) {
      const script = '(' + pageStep.toString() + ')(' + JSON.stringify(mode) + ',' + JSON.stringify(previous) + ')';
      try {
        const state = await page.executeJavaScript(script);
        if (finished) return;
        if (login && state === 'ready') return finish('ready');
        if (!login && ['signed','expired'].includes(state)) return finish(state);
        if (['mine','form','open','daily','requested'].includes(state)) previous = state;
      } catch {
        // A page replacement can invalidate an in-flight UI read. Recheck
        // login, but never resubmit a check-in with an ambiguous result.
        if (!login) return finish('retry');
      }
    }
    if (!finished) timer = setTimeout(poll, 450);
  }
  app.whenReady().then(() => {
    win = new BrowserWindow({
      title: '国服社区登录', width: 1200, height: 780, show: login, autoHideMenuBar: true,
      webPreferences: {sandbox: true, nodeIntegration: false, contextIsolation: true, devTools: false},
    });
    const page = win.webContents;
    page.setWindowOpenHandler(() => ({action:'deny'}));
    page.on('will-navigate', (event,url) => { if (!official(url)) event.preventDefault(); });
    page.on('will-redirect', (event,url) => { if (!official(url)) event.preventDefault(); });
    page.session.setPermissionRequestHandler((_wc,_permission,callback) => callback(false));
    page.session.setPermissionCheckHandler(() => false);
    page.session.on('will-download', event => event.preventDefault());
    if (login) save('opening');
    page.on('render-process-gone', () => finish(login ? 'unconfirmed' : 'retry'));
    win.loadURL(HOME).catch(() => finish(login ? 'unconfirmed' : 'retry'));
    void poll();
  }).catch(() => app.exit(4));
}

module.exports = {start};
