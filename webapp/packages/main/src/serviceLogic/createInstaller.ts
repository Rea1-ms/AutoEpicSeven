import type {CallbackFun} from '/@/coreService';
import {PyShell} from '/@/pyshell';
import {installerArgs, installerPath} from '/@/config';
import logger from '/@/logger';
export const createInstaller: CallbackFun = async (ctx, next) => {
  let installer: PyShell | null = null;
  try {
    installer = new PyShell(installerPath, installerArgs, process.platform === 'win32');
  } catch (err) {
    ctx.onError(err);
    ctx.sendLaunchLog('无法启动安装检查，请重新解压完整包。');
  }

  installer?.on('error', function (err: string) {
    if (!err) return;
    logger.error('installer.error:' + err);
    ctx.sendLaunchLog(err);
  });
  installer?.finished((err: Error | null, code: number | null, signal: string | null) => {
    if (err || code !== 0 || signal) {
      ctx.sendLaunchLog('安装或更新失败，未启动服务。请将完整包解压到新目录，保留原配置备份。');
      return;
    }
    void next();
  });
  installer?.on('stdout', function (message) {
    ctx.sendLaunchLog(message);
  });
  installer?.on('message', function (message) {
    ctx.sendLaunchLog(message);
  });
  installer?.on('stderr', function (message: string) {
    ctx.sendLaunchLog(message);
  });

  installer?.on('pythonError', err => {
    ctx.onError('alas pythonError :' + err);
  });

  return installer;
};
