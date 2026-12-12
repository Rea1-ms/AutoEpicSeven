'use strict';
const { app, dialog, BrowserWindow } = require('electron');
const { autoUpdater } = require('electron-updater');
const path = require('node:path');
const { execFile, spawn } = require('node:child_process');
const { prepare } = require('./runtime.cjs');

let startup;
let desktopRoot;

if (!app.requestSingleInstanceLock()) app.quit();
else {
  app.on('second-instance', (_event, argv) => {
    if (argv.includes('--check-updates')) {
      void dialog.showMessageBox({message:'请关闭正在运行的 AES，再检查更新。'});
    } else if (desktopRoot) {
      // The existing desktop receives the open request through Electron's
      // single-instance lock. The new process exits without starting Python.
      startDesktop(desktopRoot).once('error', error => {
        dialog.showErrorBox('无法显示 AES 窗口', error.message);
      });
    } else {
      startup?.focus();
    }
  });
  app.on('window-all-closed', () => {});
  app.whenReady().then(start).catch(fatal);
}
function fatal(err) {
  startup?.close();
  dialog.showErrorBox('AutoEpicSeven 启动失败', err.message || String(err));
  app.quit();
}

function startDesktop(root) {
  const exe = path.join(root, 'aes-desktop', 'AES.exe');
  // On Windows a hidden launch can swallow Electron's first ShowWindow call.
  return spawn(exe, [], {cwd: root, stdio: 'ignore', windowsHide: false});
}

function showDesktop(root) {
  const child = startDesktop(root);
  desktopRoot = root;
  let probe;
  let stopped = false;
  child.once('spawn', () => {
    const helper = path.join(process.resourcesPath, 'wait_for_window.py');
    probe = execFile(path.join(root, 'toolkit', 'python.exe'), ['-I', helper, String(child.pid)],
      {windowsHide: true, timeout: 27000}, error => {
        if (stopped) return;
        startup.close();
        if (error) {
          // The desktop may still be working. Leave it available so another
          // launch can bring up its window without starting a second backend.
          void dialog.showMessageBox({
            type: 'warning', title: 'AES', message: '桌面窗口未能显示',
            detail: '请再打开一次 AutoEpicSeven，尝试显示已有的窗口。',
          });
        }
      });
  });
  function stopProbe() {
    stopped = true;
    probe?.kill();
    desktopRoot = undefined;
    startup.close();
  }
  child.once('error', error => { stopProbe(); fatal(error); });
  child.once('exit', (code, signal) => {
    stopProbe();
    if (code !== 0) fatal(new Error('桌面进程退出：' + (signal || code)));
    else app.quit();
  });
}
async function check() {
  autoUpdater.autoDownload = false;
  autoUpdater.autoInstallOnAppQuit = false;
  autoUpdater.disableWebInstaller = true;
  autoUpdater.installDirectory = path.dirname(process.execPath);
  const result = await autoUpdater.checkForUpdates();
  if (!result?.isUpdateAvailable) {
    await dialog.showMessageBox({message:'当前已是最新版本。'}); return false;
  }
  const choice=await dialog.showMessageBox({message:'发现新版本 '+result.updateInfo.version,buttons:['下载并安装','暂不更新'],cancelId:1});
  if(choice.response!==0) return false;
  const progress = new BrowserWindow({width:460,height:165,resizable:false,autoHideMenuBar:true,title:'下载更新',webPreferences:{sandbox:true,nodeIntegration:false,contextIsolation:true}});
  await progress.loadURL('data:text/html;charset=utf-8,'+encodeURIComponent('<meta charset="utf-8"><meta name="color-scheme" content="light dark"><style>body{font:15px system-ui;margin:24px}progress{width:100%;accent-color:#8266bc}</style><p role="status">正在读取更新索引…</p><progress aria-label="下载更新"></progress>'));
  const token=result.cancellationToken;
  let cancelled=false;
  const cancel=()=>{cancelled=true;token?.cancel();};
  progress.on('closed',cancel);
  const update=({transferred,total})=>{
    if(progress.isDestroyed() || !Number.isFinite(total) || !Number.isFinite(transferred) || total<=0) return;
    const ratio=Math.max(0,Math.min(1,transferred/total));
    const label='已下载 '+(transferred/1048576).toFixed(1)+' / '+(total/1048576).toFixed(1)+' MiB';
    progress.setProgressBar(ratio);
    void progress.webContents.executeJavaScript('document.querySelector("progress").value='+ratio+';document.querySelector("p").textContent='+JSON.stringify(label)).catch(()=>{});
  };
  autoUpdater.on('download-progress',update);
  try { await autoUpdater.downloadUpdate(token); }
  catch(err){if(cancelled)return false;throw err;}
  finally {
    autoUpdater.removeListener('download-progress',update);
    progress.removeListener('closed',cancel);
    if(!progress.isDestroyed())progress.destroy();
  }
  if(cancelled)return false;
  await new Promise((resolve,reject)=>{
    const fail=err=>{app.removeListener('before-quit',ok);reject(err);};
    const ok=()=>{autoUpdater.removeListener('error',fail);resolve();};
    autoUpdater.once('error',fail);app.once('before-quit',ok);
    autoUpdater.quitAndInstall(false,true);
  });
  return true;
}
async function start() {
  if (process.argv.includes('--check-updates')) {
    require('./install-guard.cjs').guardInstallerLaunch(autoUpdater,spawn);
    autoUpdater.on('error',err=>console.error('Update:',err.message));
    try { if(await check()) return; }
    catch(err){await dialog.showMessageBox({type:'warning',message:'未能完成更新。当前版本仍可使用。',detail:err.message});}
    app.quit();return;
  }
  startup = require('./startup.cjs').openStartup(BrowserWindow, app.getVersion());
  let root;
  try {
    root = await prepare(path.join(process.resourcesPath, 'payload'), path.join(app.getPath('userData'), 'game'),
      (stage, percent) => startup.update(stage, Math.min(percent, 98)));
  } catch (error) {
    if (startup.cancelled) { app.quit(); return; }
    throw new Error(startup.stage + '\n' + (error.message || error), {cause: error});
  }
  if (startup.cancelled) { app.quit(); return; }
  showDesktop(root);
}
