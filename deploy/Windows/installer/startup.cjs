'use strict';
const path = require('node:path');

function openStartup(BrowserWindow, version) {
  const window = new BrowserWindow({
    width: 496, height: 230, show: false, resizable: false, autoHideMenuBar: true,
    title: 'AES', webPreferences: {
      preload: path.join(__dirname, 'startup-preload.cjs'), sandbox: true,
      nodeIntegration: false, contextIsolation: true,
    },
  });
  let cancelled = false;
  let rendered = false;
  let reveal = false;
  let stage = '正在检查本地安装…';
  let percent = 0;
  let lastPaint = 0;
  const paint = () => {
    if (!rendered || window.isDestroyed()) return;
    lastPaint = Date.now();
    window.webContents.send('aes-startup-progress', {stage, percent, version});
  };
  const show = () => { if (reveal && rendered && !window.isDestroyed()) window.show(); };
  const timer = setTimeout(() => { reveal = true; show(); }, 240);
  window.on('close', () => { cancelled = true; });
  window.on('closed', () => clearTimeout(timer));
  window.once('ready-to-show', () => { rendered = true; paint(); show(); });
  window.webContents.once('did-finish-load', paint);
  void window.loadFile(path.join(__dirname, 'startup.html')).catch(error => console.error(error));

  return {
    get cancelled() { return cancelled; },
    get stage() { return stage; },
    focus() {
      reveal = true;
      show();
      if (!window.isDestroyed() && window.isVisible()) window.focus();
    },
    update(nextStage, nextPercent) {
      const changedStage = nextStage !== stage;
      stage = nextStage;
      percent = Math.max(percent, Math.min(100, Math.round(nextPercent)));
      if (changedStage || Date.now() - lastPaint >= 100 || percent === 100) paint();
    },
    close() {
      clearTimeout(timer);
      // destroy() closes the completed window without firing its cancel handler.
      if (!window.isDestroyed()) window.destroy();
    },
  };
}

module.exports = {openStartup};
