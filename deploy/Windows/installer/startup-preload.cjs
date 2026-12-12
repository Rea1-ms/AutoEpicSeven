'use strict';
const { contextBridge, ipcRenderer } = require('electron');

contextBridge.exposeInMainWorld('aesStartup', {
  onProgress(show) {
    ipcRenderer.on('aes-startup-progress', (_event, status) => show(status));
  },
});
