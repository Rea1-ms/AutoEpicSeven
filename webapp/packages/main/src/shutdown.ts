import type {App, BrowserWindow, Event} from 'electron';
import type {CoreService} from './coreService';
import logger from '/@/logger';

export function installShutdown(app: App, window: BrowserWindow, service: Pick<CoreService, 'stop'>) {
  let done = false;
  let closing = false;
  const close = (event: Event) => {
    if (done) return;
    event.preventDefault();
    if (closing) return;
    closing = true;
    void service.stop().then(() => {
      done = true;
      app.quit();
    }).catch(error => {
      logger.error('本机服务尚未安全退出。' + String(error));
      closing = false;
    });
  };
  window.on('close', close);
  app.on('before-quit', close);
}
