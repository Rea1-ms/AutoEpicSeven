"""Windows desktop supervisor. Own one installer or GUI tree, including reloads."""

import ctypes
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path


class Accounting(ctypes.Structure):
    _fields_ = [
        ('times', ctypes.c_longlong * 4), ('faults', wintypes.DWORD),
        ('total', wintypes.DWORD), ('active', wintypes.DWORD), ('terminated', wintypes.DWORD),
    ]


class Limits(ctypes.Structure):
    _fields_ = [
        ('times', ctypes.c_longlong * 2), ('flags', wintypes.DWORD),
        ('min_ws', ctypes.c_size_t), ('max_ws', ctypes.c_size_t), ('active', wintypes.DWORD),
        ('affinity', ctypes.c_size_t), ('priority', wintypes.DWORD), ('scheduling', wintypes.DWORD),
        ('io', ctypes.c_ulonglong * 6), ('memory', ctypes.c_size_t * 4),
    ]


def supervise(script, args):
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    handle, word, pointer = wintypes.HANDLE, wintypes.DWORD, ctypes.c_void_p

    def checked(value, function, arguments):
        if not value:
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    def api(name, result, *types):
        func = getattr(kernel, name)
        func.argtypes, func.restype, func.errcheck = types, result, checked
        return func

    create = api('CreateJobObjectW', handle, pointer, pointer)
    configure = api('SetInformationJobObject', wintypes.BOOL, handle, word, pointer, word)
    assign = api('AssignProcessToJobObject', wintypes.BOOL, handle, handle)
    terminate = api('TerminateJobObject', wintypes.BOOL, handle, word)
    query = api('QueryInformationJobObject', wintypes.BOOL, handle, word, pointer, word, pointer)
    close = api('CloseHandle', wintypes.BOOL, handle)
    job = create(None, None)
    try:
        # The handle is private and non-inheritable. Losing the supervisor
        # (including a crash) must not orphan the GUI's reload subprocess.
        limits = Limits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        configure(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
        stop = threading.Event()

        def watch_desktop():
            try:
                os.read(0, 1)  # EOF on normal close or loss of the desktop
            finally:
                stop.set()

        threading.Thread(target=watch_desktop, daemon=True).start()
        # No application code runs before membership is confirmed. The gate
        # also sees EOF if this process fails between spawn and assignment.
        child = subprocess.Popen([sys.executable, '-I', '-B', '-X', 'utf8', __file__, '--child', script, *args],
                                 stdin=subprocess.PIPE)
        try:
            assign(job, int(child._handle))  # the retained Popen handle, never a PID lookup
            if not stop.is_set():
                child.stdin.write(b'1')
            child.stdin.close()
            while child.poll() is None and not stop.wait(0.05):
                pass
        finally:
            terminate(job, 1)
            if not child.stdin.closed:
                child.stdin.close()
            child.wait()
            counts = Accounting()
            while True:
                query(job, 1, ctypes.byref(counts), ctypes.sizeof(counts), None)
                if not counts.active:
                    break
                time.sleep(0.025)
        return 0 if stop.is_set() else child.returncode
    finally:
        close(job)


if __name__ == '__main__':
    if sys.argv[1] == '--child':
        if os.read(0, 1) != b'1':
            sys.exit(1)
        import runpy
        sys.argv = sys.argv[2:]
        sys.path.insert(0, str(Path.cwd()))
        runpy.run_path(sys.argv[0], run_name='__main__')
    else:
        sys.exit(supervise(sys.argv[1], sys.argv[2:]))
