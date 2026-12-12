function guardInstallerLaunch(updater, spawn) {
  const launches = new Set();
  let failed = false;
  let confirmed = false;
  const quit = updater.app.quit.bind(updater.app);
  const install = updater.quitAndInstall.bind(updater);
  updater.quitAndInstall = (...args) => { failed = false; confirmed = false; return install(...args); };
  updater.on('error', () => {
    failed = true;
    updater.quitAndInstallCalled = false;
  });
  updater.spawnLog = (command, args = [], env, stdio = 'ignore') => {
    const pending = new Promise((resolve, reject) => {
      try {
        const visibleUpdate = args.includes('--updated') && !args.includes('/S');
        const child = spawn(command, args, { env, stdio, detached: true, windowsHide: !visibleUpdate });
        child.once('error', error => {
          // NsisUpdater 对 ENOENT 会尝试 shell.openPath；其失败返回的是字符串，
          // 无法保证触发 error。不存在的安装器直接报错，保留当前程序。
          if (error.code === 'ENOENT') error.code = 'AES_INSTALLER_NOT_FOUND';
          reject(error);
        });
        child.once('spawn', () => { confirmed = true; child.unref(); resolve(true); });
      } catch (error) { reject(error); }
    });
    launches.add(pending);
    void pending.then(() => launches.delete(pending), () => launches.delete(pending));
    return pending;
  };
  updater.app.quit = async () => {
    // 提权重试可能在前一次启动失败后新建另一个进程。
    do { await Promise.allSettled([...launches]); await Promise.resolve(); } while (launches.size);
    if (!failed && confirmed) quit();
    else if (!failed) updater.emit('error', new Error('安装器未能启动，已取消退出'));
  };
}


module.exports={guardInstallerLaunch};
