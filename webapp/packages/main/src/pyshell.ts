import {alasPath, pythonPath} from '/@/config';
import logger from '/@/logger';

const {PythonShell} = require('python-shell');
const treeKill = require('tree-kill');

export class PyShell extends PythonShell {
  private readonly supervised: boolean;
  private readonly closed: Promise<void>;

  constructor(script: string, args: Array<string> = [], supervised = false) {
    const options = {
      mode: 'text',
      args: supervised ? [script, ...args] : args,
      pythonOptions: supervised ? ['-I', '-B', '-X', 'utf8'] : [],
      pythonPath: pythonPath,
      cwd: alasPath,
      scriptPath: alasPath,
    };
    logger.info(`${pythonPath} ${script} ${args}`);
    super(supervised ? 'deploy/Windows/desktop_service.py' : script, options);
    this.supervised = supervised;
    this.closed = new Promise<void>(resolve => this.childProcess.once('close', () => resolve()));
    this.childProcess.stdin?.on('error', (error: Error) => logger.error(error.message));
  }

  // PythonShell.end() closes stdin immediately. Keep the supervisor's
  // lifetime pipe open until the desktop has actually requested shutdown.
  finished(callback: (error: Error | null, code: number | null, signal: string | null) => void) {
    this.once('close', () => callback(null, this.exitCode, this.exitSignal));
  }

  async stop() {
    if (this.supervised) this.childProcess.stdin?.end();
    else this.kill(() => {});
    await this.closed;
  }

  on(event: string, listener: (...args: any[]) => void): this {
    this.removeAllListeners(event);
    super.on(event, listener);
    return this;
  }

  kill(callback: (...args: any[]) => void): this {
    if (this.terminated || !this.childProcess?.pid || this.childProcess.exitCode !== null) return this;
    treeKill(this.childProcess.pid, 'SIGTERM', callback);
    return this;
  }
}
