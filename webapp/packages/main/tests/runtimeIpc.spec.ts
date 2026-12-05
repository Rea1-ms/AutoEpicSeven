import {EventEmitter} from 'node:events';
import {expect, test, vi} from 'vitest';
import {RUNTIME_CAPABILITIES, RUNTIME_NOTIFY, RUNTIME_PROGRESS} from '@common/runtime';

const webContents = Object.assign(new EventEmitter(), {
  mainFrame: {url: ''},
  isDestroyed: () => false,
});
const window = Object.assign(new EventEmitter(), {
  webContents,
  isDestroyed: () => false,
  setMinimumSize: vi.fn(),
  setProgressBar: vi.fn(),
  loadURL: vi.fn((url: string) => {
    webContents.mainFrame.url = url;
  }),
});
const sender = {sender: webContents, senderFrame: webContents.mainFrame};
type Handler = (event: typeof sender, payload?: unknown) => unknown;
const handlers = new Map<string, Handler>();
const ipcMain = Object.assign(new EventEmitter(), {
  handle: (channel: string, handler: Handler) => handlers.set(channel, handler),
  removeHandler: (channel: string) => handlers.delete(channel),
});
const getPath = vi.fn(() => {
  throw new Error('Failed to get appData path');
});
const Notification = Object.assign(vi.fn(), {isSupported: () => true});

vi.doMock('electron', () => ({
  app: {isPackaged: true, getAppPath: () => '', getPath},
  BrowserWindow: vi.fn(() => window),
  nativeTheme: {},
  ipcMain,
  Notification,
}));
vi.doMock('/@/logger', () => ({default: {warn: vi.fn()}}));

const {createMainWindow} = await import('/@/createMainWindow');

test('An unavailable Windows appData path only affects notification delivery', async () => {
  const platform = process.platform;
  Object.defineProperty(process, 'platform', {value: 'win32'});
  try {
    expect(await createMainWindow()).toBe(window);
    expect(window.loadURL).toHaveBeenCalledOnce();
    expect(getPath).not.toHaveBeenCalled();
    expect(handlers.get(RUNTIME_CAPABILITIES)?.(sender)).toEqual({notificationSupported: true});
    expect(getPath).not.toHaveBeenCalled();

    expect(handlers.get(RUNTIME_NOTIFY)?.(sender, {id: '1', title: 'Ready', content: ''})).toBe(
      false,
    );
    expect(getPath).toHaveBeenCalledOnce();
    expect(getPath).toHaveBeenCalledWith('appData');
    expect(Notification).not.toHaveBeenCalled();

    ipcMain.emit(RUNTIME_PROGRESS, sender, {
      config_name: 'test',
      state: 'running',
      completed: 1,
      total: 2,
      task: 'test',
    });
    expect(window.setProgressBar).toHaveBeenCalledWith(0.5, {mode: 'normal'});
  } finally {
    Object.defineProperty(process, 'platform', {value: platform});
    window.emit('closed');
  }
});
