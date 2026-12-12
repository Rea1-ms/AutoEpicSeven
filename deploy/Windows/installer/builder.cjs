'use strict';
const path = require('node:path');
const work = path.dirname(process.env.AES_INSTALL_OUT);
const icon = path.resolve(__dirname,'../../../webapp/buildResources/icon.ico');
const url = new URL(process.env.AES_UPDATE_URL || 'https://github.com/Rea1-ms/AutoEpicSeven/releases/download/aes-windows/');
if (url.protocol !== 'https:' || url.username || url.password || url.search || url.hash) throw Error('AES_UPDATE_URL must be an HTTPS release directory without credentials.');
if (!url.pathname.endsWith('/')) url.pathname += '/';
module.exports = {
  appId:'org.autoepicseven.installed', productName:'AutoEpicSeven', asar:true,
  directories:{output:process.env.AES_INSTALL_OUT},
  electronDist:path.dirname(require('electron')),
  files:['main.cjs','runtime.cjs','install-guard.cjs','startup.cjs','startup-preload.cjs','startup.html','startup-renderer.js','package.json',
    {from:'../../../webapp/buildResources',to:'.',filter:['icon.png']}],
  afterPack(context) { require('./wizard/manifest.cjs')(context,path.join(work,'wizard-generated.nsh')); },
  extraResources:[{from:process.env.AES_INSTALL_PAYLOAD,to:'payload'}, 'wait_for_window.py'],
  publish:[{provider:'generic',url:url.href,channel:'aes-installed',useMultipleRangeRequest:false}],
  win:{target:[{target:'nsis',arch:['x64']}],icon:path.resolve(__dirname,'../../../webapp/buildResources/icon.ico'),signExecutable:false},
  nsis:{artifactName:'AutoEpicSeven-${version}-x64-setup.${ext}',oneClick:false,perMachine:false,
    include:path.join(work,'wizard-generated.nsh'), license:path.resolve(__dirname,'../../../LICENSE'),
    installerIcon:icon,uninstallerIcon:icon,installerSidebar:path.join(work,'aes-sidebar.bmp'),uninstallerSidebar:path.join(work,'aes-sidebar.bmp'),
    allowElevation:true,allowToChangeInstallationDirectory:false,runAfterFinish:true,deleteAppDataOnUninstall:false,
    differentialPackage:true,createDesktopShortcut:true},
};
