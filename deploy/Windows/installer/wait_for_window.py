"""Wait for a visible top-level window owned by the desktop process."""

import ctypes
import sys
import time
from ctypes import wintypes


def wait_for_window(pid: int, timeout: float = 25) -> bool:
    user32 = ctypes.WinDLL('user32')
    callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    user32.EnumWindows.argtypes = (callback_type, wintypes.LPARAM)
    user32.GetWindowThreadProcessId.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.DWORD))
    user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
    user32.IsWindowVisible.argtypes = (wintypes.HWND,)
    user32.IsIconic.argtypes = (wintypes.HWND,)

    visible = False

    @callback_type
    def check(hwnd, _):
        nonlocal visible
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value != pid or not user32.IsWindowVisible(hwnd) or user32.IsIconic(hwnd):
            return True
        # Chromium creates untitled helper windows, including one for the tray.
        # Their presence does not mean the desktop can be used yet.
        visible = user32.GetWindowTextLengthW(hwnd) > 0
        return not visible

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        user32.EnumWindows(check, 0)
        if visible:
            return True
        time.sleep(0.1)
    return False


if __name__ == '__main__':
    sys.exit(0 if wait_for_window(int(sys.argv[1])) else 1)
