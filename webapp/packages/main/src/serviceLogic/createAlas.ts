import {webuiArgs, webuiPath, webuiUrl} from '/@/config';
import {PyShell} from '/@/pyshell';
import type {CallbackFun} from '/@/coreService';

export const createAlas: CallbackFun = async ctx => {
  let alas: PyShell;
  try {
    alas = new PyShell(webuiPath, webuiArgs, process.platform === 'win32');
  } catch (error) {
    ctx.onError(error);
    ctx.backendStopped('无法启动本机服务，请检查运行环境。');
    return null;
  }

  let state: 'waiting' | 'ready' | 'failed' = 'waiting';
  function fail(reason: string) {
    if (state === 'failed') return;
    state = 'failed';
    ctx.backendStopped(reason);
  }
  alas.on('error', error => fail(String(error)));
  alas.on('pythonError', error => fail(String(error)));
  alas.finished(() => fail('本机服务已退出，请检查日志后重新启动。'));
  alas.on('message', message => {
    if (state === 'waiting') ctx.sendLaunchLog(message);
  });
  alas.on('stderr', (message: string) => {
    if (state !== 'waiting') return;
    ctx.sendLaunchLog(message);
    // Uvicorn logs lifespan startup BEFORE binding. Only this child's post-bind
    // line for the configured loopback URL is a positive readiness signal.
    if (/bind on address|Errno 10048|WinError 10048/i.test(message)) {
      fail('本机服务端口被占用，未连接已有服务。请更换端口后重启。');
    } else if (message.trim().replace(/^INFO:\s+/, '') === 'Uvicorn running on ' + webuiUrl + ' (Press CTRL+C to quit)' &&
               alas.childProcess.exitCode === null && alas.childProcess.signalCode === null) {
      state = 'ready';
      ctx.backendReady();
    }
  });
  return alas;
};
