"""Run the unchanged offline suite in an isolated Windows job."""

import ctypes
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TIMEOUT = 5400


def run_bounded(command, destination, timeout=TIMEOUT):
    """Release the worker only after job assignment, including under spawn."""
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    handle = ctypes.c_void_p
    kernel.CreateJobObjectW.restype = handle
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    job = handle(job)
    try:
        # The worker cannot import the suite or create children before GO.
        # This private, unnamed job never contains the parent or other runs.
        with subprocess.Popen(command, cwd=ROOT, stdin=subprocess.PIPE) as proc:
            if not kernel.AssignProcessToJobObject(job, handle(int(proc._handle))):
                error = ctypes.WinError(ctypes.get_last_error())
                proc.stdin.close()
                raise error
            try:
                proc.stdin.write(b'GO\n')
                proc.stdin.close()
                return proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                destination.mkdir(parents=True, exist_ok=True)
                (destination / 'timeout.txt').write_text(
                    f'Offline suite exceeded {timeout} seconds\n', encoding='utf-8', newline='\n',
                )
                print(f'离线测试超时：{timeout} 秒；报告：{destination}', file=sys.stderr)
                return 1
            finally:
                if not kernel.TerminateJobObject(job, 1):
                    raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel.CloseHandle(job)


def limit_inference():
    import psutil

    psutil.Process().nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)
    for key in ('OMP_NUM_THREADS', 'OPENBLAS_NUM_THREADS', 'MKL_NUM_THREADS',
                'OPENCV_FOR_THREADS_NUM', 'NUMEXPR_NUM_THREADS'):
        os.environ[key] = '1'
    import onnxruntime as ort

    original = ort.InferenceSession.__init__

    def limited(session, path_or_bytes, sess_options=None, *args, **kwargs):
        options = sess_options if sess_options is not None else ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        return original(session, path_or_bytes, options, *args, **kwargs)

    ort.InferenceSession.__init__ = limited


def main():
    if sys.argv[1:2] == ['--worker']:
        if sys.stdin.buffer.readline() != b'GO\n':
            return 2
        os.environ['AES_ALASIO_OFFLINE_WORKER'] = '1'
        limit_inference()
        sys.path.insert(0, str(ROOT))
        from dev_tools.testing.run_offline_tests import main as run_suite

        sys.argv[1] = '--child'
        return run_suite()
    if len(sys.argv) != 2:
        raise SystemExit('Specify a new output directory')
    destination = Path(sys.argv[1]).resolve()
    if destination.exists():
        raise SystemExit('Existing destination')
    command = [sys.executable, '-B', str(Path(__file__).resolve()), '--worker',
               '--suite', 'all', '--coverage', '--out', str(destination)]
    return run_bounded(command, destination)


if __name__ == '__mp_main__' and os.environ.get('AES_ALASIO_OFFLINE_WORKER') == '1':
    # Spawned workers inherit the resource policy, never the suite invocation.
    limit_inference()
elif __name__ == '__main__':
    raise SystemExit(main())
