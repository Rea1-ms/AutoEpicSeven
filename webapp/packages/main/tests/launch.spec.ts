import {EventEmitter} from 'node:events';
import {beforeEach, expect, test, vi} from 'vitest';
import {ALAS_READY} from '@common/constant/eventNames';

const processes: Shell[] = [];
class Shell extends EventEmitter {
  childProcess = Object.assign(new EventEmitter(), {exitCode: null, signalCode: null});
  stop = vi.fn(async () => {});
  finish!: (error: Error | null, code: number, signal: string | null) => void;
  constructor() {
    super();
    processes.push(this);
  }
  finished(callback: Shell['finish']) {
    this.finish = callback;
  }
}
const ipc = Object.assign(new EventEmitter(), {handle: vi.fn()});
const tray = Object.assign(new EventEmitter(), {setToolTip: vi.fn(), setContextMenu: vi.fn()});
const menu = {setApplicationMenu: vi.fn(), buildFromTemplate: vi.fn(entries => entries)};
const desktop = Object.assign(new EventEmitter(), {quit: vi.fn()});
const contents = {mainFrame: {}, send: vi.fn()};
const frame = Object.assign(new EventEmitter(), {
  webContents: contents, isDestroyed: () => false, hide: vi.fn(), minimize: vi.fn(),
  close: vi.fn(() => frame.emit('close', {preventDefault: vi.fn()})),
});
vi.doMock('electron', () => ({
  BrowserWindow: {getAllWindows: () => []}, app: desktop, ipcMain: ipc,
  Tray: vi.fn(() => tray), Menu: menu, nativeImage: {createFromPath: () => ({resize: vi.fn()})},
}));
vi.doMock('/@/createMainWindow', () => ({createMainWindow: async register => {
  register(frame);
  return frame;
}}));
vi.doMock('/@/e7Login', () => ({}));
vi.doMock('@common/utils', () => ({isMacintosh: false}));
vi.doMock('/@/logger', () => ({default: {info: vi.fn(), error: vi.fn()}}));
vi.doMock('/@/pyshell', () => ({PyShell: Shell}));
vi.doMock('/@/config', () => ({
  webuiUrl: 'http://127.0.0.1:22669',
  webuiPath: 'gui.py',
  webuiArgs: [],
  installerPath: 'installer.py',
  installerArgs: [],
}));
const {CoreService} = await import('/@/coreService');
const {installShutdown} = await import('/@/shutdown');
const {createApp} = await import('/@/createApp');
const send = vi.fn();
const running = 'INFO:     Uvicorn running on http://127.0.0.1:22669 (Press CTRL+C to quit)';

function launch() {
  const service = new CoreService({
    mainWindow: {isDestroyed: () => false, webContents: {send}} as unknown as Electron.BrowserWindow,
  });
  service.start();
  service.start();
  expect(processes).toHaveLength(1);
  return service;
}

beforeEach(() => {
  send.mockClear();
  processes.length = 0;
});

for (const route of ['close', 'before-quit']) {
  test(route + ' waits for the owned tree, ignores repeats and rejects late installation', async () => {
    const service = launch();
    const app = Object.assign(new EventEmitter(), {quit: vi.fn()});
    const window = new EventEmitter();
    installShutdown(app as unknown as Electron.App, window as Electron.BrowserWindow, service);
    let release!: () => void;
    let started!: () => void;
    const stopping = new Promise<void>(resolve => { started = resolve; });
    const gate = new Promise<void>(resolve => { release = resolve; });
    processes[0].stop.mockImplementation(() => {
      started();
      return gate;
    });
    const event = {preventDefault: vi.fn()};
    window.emit('minimize');
    window.emit('hide');
    expect(processes[0].stop).not.toHaveBeenCalled();
    (route === 'close' ? window : app).emit(route, event);
    app.emit('before-quit', event);
    processes[0].finish(null, 0, null);
    service.start();
    await stopping;
    expect(processes).toHaveLength(1);
    expect(event.preventDefault).toHaveBeenCalledTimes(2);
    expect(app.quit).not.toHaveBeenCalled();
    expect(processes[0].stop).toHaveBeenCalledTimes(1);
    release();
    await service.stop();
    expect(app.quit).toHaveBeenCalledTimes(1);
    window.emit('close', event);
    expect(event.preventDefault).toHaveBeenCalledTimes(2);
  });
}

test('Closing before bind suppresses late readiness and stops the backend only once', async () => {
  const service = launch();
  processes[0].finish(null, 0, null);
  const closed = service.stop();
  processes[1].emit('stderr', running);
  await Promise.all([closed, service.stop()]);
  expect(processes[1].stop).toHaveBeenCalledTimes(1);
  expect(send).not.toHaveBeenCalledWith(ALAS_READY);
});

for (const route of ['button', 'tray', 'system']) {
  test(route + ' goes through the same close barrier', async () => {
    desktop.removeAllListeners();
    frame.removeAllListeners();
    ipc.removeAllListeners();
    vi.clearAllMocks();
    desktop.quit.mockImplementation(() => desktop.emit('before-quit', {preventDefault: vi.fn()}));
    const {coreService} = await createApp();
    coreService.start();
    processes[0].finish(null, 0, null);
    ipc.emit('window-close', {sender: {}});
    ipc.emit('window-minimize');
    ipc.emit('window-tray');
    expect(frame.close).not.toHaveBeenCalled();
    expect(frame.minimize).toHaveBeenCalledOnce();
    expect(frame.hide).toHaveBeenCalledOnce();
    expect(processes[1].stop).not.toHaveBeenCalled();
    if (route === 'button') ipc.emit('window-close', {sender: contents, senderFrame: contents.mainFrame});
    if (route === 'tray') tray.setContextMenu.mock.calls[0][0].find(item => item.label === 'Exit').click();
    if (route === 'system') frame.close();
    await new Promise(resolve => setImmediate(resolve));
    expect(processes[1].stop).toHaveBeenCalledOnce();
    expect(desktop.quit).toHaveBeenCalledTimes(route === 'tray' ? 2 : 1);
  });
}

test('An unsuccessful installer cannot start the backend, even after a progress log', () => {
  const service = launch();
  processes[0].emit('message', 'Process: [ 100% ]');
  processes[0].finish(new Error('failed'), 1, null);
  service.start();
  expect(processes).toHaveLength(1);
  expect(send).not.toHaveBeenCalledWith(ALAS_READY);
});

test('Only the current child listening on the configured port opens the page', () => {
  const service = launch();
  processes[0].finish(null, 0, null);
  const backend = processes[1];
  backend.emit('stderr', 'INFO:     Application startup complete.');
  backend.emit('stderr', running.replace('22669', '22670'));
  backend.emit('message', running);
  service.start();
  expect(send).not.toHaveBeenCalledWith(ALAS_READY);
  backend.emit('stderr', running);
  backend.emit('stderr', running);
  expect(send.mock.calls.filter(([key]) => key === ALAS_READY)).toHaveLength(1);
  expect(processes).toHaveLength(2);
});

for (const reason of ['bind on address', 'early exit']) {
  test(reason + ' does not attach to an existing server', () => {
    const service = launch();
    processes[0].finish(null, 0, null);
    const backend = processes[1];
    if (reason === 'early exit') backend.finish(null, 0, null);
    else backend.emit('stderr', 'ERROR: [Errno 10048] error while attempting to bind on address');
    backend.emit('stderr', running);
    service.start();
    expect(send).not.toHaveBeenCalledWith(ALAS_READY);
    expect(processes).toHaveLength(2);
  });
}
