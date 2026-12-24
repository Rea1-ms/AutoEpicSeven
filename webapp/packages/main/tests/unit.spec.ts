import {EventEmitter} from 'node:events';
import {beforeAll, beforeEach, expect, test, vi} from 'vitest';

vi.doMock('electron', () => {
  const app = Object.assign(new EventEmitter(), {
    commandLine: {appendSwitch: vi.fn()},
    getAppPath: () => '',
    requestSingleInstanceLock: () => true,
    setAppUserModelId: vi.fn(),
    disableHardwareAcceleration: vi.fn(),
    whenReady: () => Promise.resolve(),
  });
  const BrowserWindow = Object.assign(
    vi.fn(() => ({
      setMinimumSize: vi.fn(),
      webContents: {on: vi.fn()},
      on: vi.fn(),
      loadURL: vi.fn(),
      isMinimized: vi.fn(),
      isVisible: vi.fn(),
      restore: vi.fn(),
      show: vi.fn(),
      focus: vi.fn(),
    })),
    {getAllWindows: vi.fn()},
  );
  return {app, BrowserWindow, nativeTheme: {}};
});

vi.doMock('/@/config', () => ({dpiScaling: true}));
vi.doMock('/@/logger', () => ({default: {info: vi.fn()}}));
vi.doMock('/@/createApp', () => ({createApp: vi.fn()}));
vi.doMock('/@/runtimeIpc', () => ({installRuntimeIpc: vi.fn()}));

const {app, BrowserWindow} = await import('electron');
const {createApp} = await import('/@/createApp');
const {createMainWindow} = await import('/@/createMainWindow');

beforeAll(async () => {
  await import('../src/index');
});

beforeEach(() => {
  vi.clearAllMocks();
});

test('A new main window loads the desktop renderer', async () => {
  const register = vi.fn();
  const window = await createMainWindow(register);
  expect(register).toHaveBeenCalledWith(window);
  expect(register.mock.invocationCallOrder[0]).toBeLessThan(vi.mocked(window.loadURL).mock.invocationCallOrder[0]);
  expect(BrowserWindow).toHaveBeenCalledOnce();
  expect(window.loadURL).toHaveBeenCalledWith(
    expect.stringMatching(/\/renderer\/dist\/index\.html$/),
  );
});

test('Opening a second instance restores and focuses the existing window', async () => {
  const window = await createMainWindow();
  vi.mocked(window.isMinimized).mockReturnValue(true);
  vi.mocked(window.isVisible).mockReturnValue(false);
  vi.mocked(BrowserWindow.getAllWindows).mockReturnValue([window]);

  app.emit('second-instance');

  expect(window.restore).toHaveBeenCalledOnce();
  expect(window.show).toHaveBeenCalledOnce();
  expect(window.focus).toHaveBeenCalledOnce();
  expect(createApp).not.toHaveBeenCalled();
});

test('Opening a second instance creates a window when the previous one has closed', () => {
  vi.mocked(BrowserWindow.getAllWindows).mockReturnValue([]);
  app.emit('second-instance');
  expect(createApp).toHaveBeenCalledOnce();
});
