import {EventEmitter} from 'node:events';
import {beforeEach, expect, test, vi} from 'vitest';
import {ALAS_READY} from '@common/constant/eventNames';

const processes: Shell[] = [];
class Shell extends EventEmitter {
  childProcess = {exitCode: null, signalCode: null};
  finish!: (error: Error | null, code: number, signal: string | null) => void;
  constructor() {
    super();
    processes.push(this);
  }
  end(callback: Shell['finish']) {
    this.finish = callback;
  }
}
vi.doMock('electron', () => ({BrowserWindow: {getAllWindows: () => []}}));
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
