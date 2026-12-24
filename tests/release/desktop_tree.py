"""Windows-only, loopback fixture. Run from the checkout with python -B."""

import multiprocessing as mp
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

SUPERVISOR = Path('deploy/Windows/desktop_service.py').resolve()


def bind(port):
    server = socket.socket()
    server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    server.bind(('127.0.0.1', port))
    server.listen()
    return server


def backend(port, first):
    with bind(port):
        print('owned', os.getpid(), port, flush=True)
        if not first:
            time.sleep(20)


def child(mode, port):
    if mode == 'before-bind':
        print('waiting', flush=True)
        time.sleep(20)
        return
    if mode == 'failed':
        sys.exit(3)
    for first in (True, False):
        p = mp.Process(target=backend, args=(port, first))
        p.start()
        if not first and mode == 'crash':
            time.sleep(0.6)
            os._exit(7)
        p.join()
        if p.exitcode:
            sys.exit(2)


def check(mode, port):
    args = [sys.executable, '-I', '-B', str(SUPERVISOR), __file__, mode, str(port)]
    p = subprocess.Popen(args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        if mode in ('normal', 'reopen', 'owner-lost'):
            lines = [p.stdout.readline() for _ in range(2)]
            assert all(line.startswith(b'owned ') for line in lines) and lines[0] != lines[1], lines
        elif mode == 'before-bind':
            assert p.stdout.readline().startswith(b'waiting')
        if mode == 'owner-lost':
            p.kill()  # retained handle of this test's supervisor
        if mode in ('failed', 'conflict', 'crash'):
            p.wait(12)
        output, error = p.communicate(timeout=12)
        if mode in ('normal', 'reopen', 'before-bind'):
            assert p.returncode == 0, (p.returncode, error)
        if mode in ('failed', 'conflict', 'crash'):
            assert p.returncode == {'failed': 3, 'conflict': 2, 'crash': 7}[mode], (p.returncode, error)
        if mode == 'conflict':
            assert b'owned' not in output and b'10048' in error, error
        else:
            with bind(port):
                pass
        print('PASS', mode, 'port', port, 'supervisor exit', p.returncode)
    finally:
        if p.poll() is None:
            p.stdin.close()
            p.wait(12)


if __name__ == '__main__':
    if len(sys.argv) > 1:
        child(sys.argv[1], int(sys.argv[2]))
    else:
        with bind(0) as external:
            port = external.getsockname()[1]
            check('conflict', port)
            external.settimeout(0.1)
            try:
                external.accept()
            except TimeoutError:
                pass
            else:
                raise AssertionError('External service received a connection')
            assert external.getsockname()[1] == port
        for scenario in ('normal', 'reopen', 'before-bind', 'failed', 'crash', 'owner-lost'):
            check(scenario, port)
