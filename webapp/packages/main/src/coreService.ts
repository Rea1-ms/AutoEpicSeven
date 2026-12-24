import type {PyShell} from '/@/pyshell';
import {createAlas, createInstaller} from '/@/serviceLogic';
import {ALAS_LOG, ALAS_READY} from '@common/constant/eventNames';
import {BrowserWindow} from 'electron';
import logger from '/@/logger';

export interface CoreServiceOption {
  appABSPath?: string;
  isFirstRun?: boolean;
  theme?: 'light' | 'dark';
  mainWindow: Electron.BrowserWindow | null;
}

const defOptions = {
  appABSPath: '',
  theme: 'light',
  isFirstRun: false,
  mainWindow: BrowserWindow.getAllWindows()[0] || null,
};

export type CallbackFun<T = any> = (
  coreService: CoreService,
  next: (...args: any[]) => Promise<PyShell | null>,
  ...args1: (any | T)[]
) => Promise<PyShell | null>;

export class CoreService {
  public appABSPath: string;
  public theme = 'light';
  public mainWindow: Electron.BrowserWindow | null = null;
  private currentService: PyShell | null = null;
  private eventQueue: Array<CallbackFun> = [createInstaller, createAlas];
  private stepIndex = 0;

  constructor(options?: CoreServiceOption) {
    const {appABSPath, theme, mainWindow} = Object.assign(defOptions, options || {});
    this.appABSPath = appABSPath;
    this.theme = theme;
    this.mainWindow = mainWindow;
  }

  private listening = false;
  private stopping = false;
  private pending = new Set<Promise<PyShell | null>>();
  private shutdown?: Promise<void>;

  start() {
    if (this.stopping) return;
    // Renderer reloads may repeat the handshake while installation is still in flight.
    if (this.stepIndex === 0) void this.run();
    else if (this.listening) this.backendReady();
  }

  backendReady() {
    if (this.stopping) return;
    this.listening = true;
    if (this.mainWindow && !this.mainWindow.isDestroyed()) {
      this.mainWindow.webContents.send(ALAS_READY);
    }
  }

  backendStopped(message: string) {
    this.listening = false;
    this.sendLaunchLog(message);
  }

  async run(...rags: any[]) {
    if (this.stopping) return null;
    logger.info('---------------run---------------');
    logger.info('stepIndex:' + this.stepIndex);
    const cb = this.eventQueue[this.stepIndex++];
    const next = (...rags1: any[]) => {
      return this.run(...rags1);
    };
    try {
      if (cb) {
        const pending = cb(this, next, ...rags).catch(error => {
          this.onError(error);
          return null;
        });
        this.pending.add(pending);
        const service = await pending;
        this.currentService = service;
        // Retain even the installer until its stdio and job are closed.
        if (service) service.childProcess.once('close', () => this.pending.delete(pending));
        else this.pending.delete(pending);
      }
    } catch (e) {
      /**
       * 1. 事件执行失败，记录日志
       */
      logger.error('currentService:' + (e as unknown as any).toString());
    }
    return this.curService;
  }

  async next(...rags: any[]) {
    return this.run(...rags);
  }

  get curService() {
    return this.currentService;
  }

  onError(e: Error | any) {
    logger.error(`currentServiceIndex:${this.stepIndex}` + (e as unknown as any).toString());
  }

  reset() {
    this.stepIndex = 0;
  }

  sendLaunchLog(message: string) {
    if (this.stopping || !this.mainWindow || this.mainWindow.isDestroyed()) return;
    logger.info(`pyShellLaunch:   ${message}`);
    this.mainWindow?.webContents.send(ALAS_LOG, message);
  }

  stop() {
    this.stopping = true;
    this.listening = false;
    return (this.shutdown ??= Promise.all(
      [...this.pending].map(async pending => (await pending)?.stop()),
    ).then(() => undefined));
  }
}
