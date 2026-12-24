"""Bounded, process-safe storage for the Rich file console."""
import datetime
import gzip
import io
import logging
import os
import re
import shutil
import stat
import sys
import threading
import time
from pathlib import Path

from filelock import FileLock, Timeout

SEGMENT_BYTES = 20 * 1024**2
VOLUME_BYTES = 10 * 1024**2
ARCHIVE_BYTES = 300 * 1024**2
ARCHIVE_COUNT = 100
MAX_AGE = 14 * 86400
ERROR_BYTES = 500 * 1024**2
ERROR_COUNT = 20
_ARCHIVE = re.compile(r'\d{4}-\d{2}-\d{2}_[^/\\]+\.txt\.\d{19}\.gz')
_FRAME = re.compile(r'\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}-\d{6}\.png')


class LogRate(logging.Filter):
    """Warn before compression and before dispatch to the file, WebUI and console."""

    def __init__(self, logger):
        super().__init__()
        self.logger = logger
        self.lock = threading.Lock()
        self.start = time.monotonic()
        self.size = self.repeats = 0
        self.previous = None

    def filter(self, record):
        if getattr(record, 'log_rate_notice', False):
            return True
        message = record.getMessage()
        key = None
        if record.levelno >= logging.WARNING and not record.exc_info:
            key = (record.levelno, record.pathname, record.lineno, message)
        with self.lock:
            now = time.monotonic()
            if now - self.start >= 60:
                self.start, self.size, self.repeats = now, 0, 0
            before = self.size
            self.size += len(message.encode('utf-8', 'replace'))
            burst = before < VOLUME_BYTES <= self.size
            self.repeats = self.repeats + 1 if key and key == self.previous else 1
            self.previous = key
            count = self.repeats
        if burst:
            self.logger.warning('Log volume reached 10 MiB within one minute; check task progress',
                                extra={'log_rate_notice': True})
        if count == 100 or count % 1000 == 0:
            self.logger.warning('Repeated warning or error %d times within one minute; coalescing duplicates',
                                count, extra={'log_rate_notice': True})
        return count < 100


def _regular(path):
    info = path.lstat()
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise OSError('Unsafe log path')
    return info


def _archive(path):
    # The directory lock serializes all writers. Never remove the source until
    # the complete gzip has been published in the same directory.
    info = _regular(path)
    dest = path.with_suffix(f'.txt.{time.time_ns()}.gz')
    temp = path.with_suffix('.txt.gz.tmp')
    if temp.exists():
        _regular(temp)
        temp.unlink()
    try:
        with (path.open('rb') as src, temp.open('xb') as dst,
              gzip.GzipFile(fileobj=dst, mode='wb', compresslevel=1) as gz):
            shutil.copyfileobj(src, gz, 256 * 1024)
        os.utime(temp, (info.st_mtime, info.st_mtime))
        temp.replace(dest)
        path.unlink()
    finally:
        temp.unlink(missing_ok=True)


def _prune_archives(root):
    now = time.time()
    files = []
    for path in root.iterdir():
        if _ARCHIVE.fullmatch(path.name):
            try:
                info = _regular(path)
            except OSError:
                continue
            files.append((info.st_mtime_ns, path, info.st_size))
    remaining = ARCHIVE_BYTES
    for index, (modified, path, size) in enumerate(sorted(files, reverse=True)):
        if index >= ARCHIVE_COUNT or now - modified / 1e9 > MAX_AGE or size > remaining:
            path.unlink()
        else:
            remaining -= size


class LogStream(io.TextIOBase):
    """Open only during writes so another Windows worker can rotate the same log."""

    def __init__(self, root, name, logger):
        self.root = Path(root).absolute()
        self.root.mkdir(exist_ok=True, parents=True)
        self.name_part = Path(name).name
        self.logger = logger
        self.lock = FileLock(self.root / '.writer.lock', timeout=5)
        self.day = None
        self.last_error = None
        self.logger.log_file = str(self._path(datetime.date.today()))

    def _path(self, day):
        return self.root / f'{day}_{self.name_part}.txt'

    def _change_day(self, day):
        # Only migrate files for this instance. Other instances may still be
        # writing their own logs, and log/ also contains unrelated user files.
        for path in self.root.iterdir():
            if not re.fullmatch(r'\d{4}-\d{2}-\d{2}_' + re.escape(self.name_part) + r'\.txt', path.name):
                continue
            if path.name[:10] < str(day):
                _archive(path)
        _prune_archives(self.root)
        self.day = day

    def write(self, text):
        data = text.encode('utf-8', 'replace')
        if len(data) > SEGMENT_BYTES:
            marker = b'... [oversized log entry truncated]\n'
            data = data[:SEGMENT_BYTES - len(marker)].decode('utf-8', 'ignore').encode() + marker
        try:
            with self.lock:
                day = datetime.date.today()
                if day != self.day:
                    self._change_day(day)
                path = self._path(day)
                self.logger.log_file = str(path)
                if path.exists() and _regular(path).st_size + len(data) > SEGMENT_BYTES:
                    _archive(path)
                    _prune_archives(self.root)
                with path.open('ab' if path.exists() else 'xb') as stream:
                    stream.write(data)
        except (OSError, Timeout) as exc:
            # Calling the logger from Rich's write callback would recurse.
            now = time.monotonic()
            if self.last_error is None or now - self.last_error >= 60:
                self.last_error = now
                if sys.stderr:
                    sys.stderr.write(f'AES log write failed: {type(exc).__name__}\n')
        return len(text)


def error_context(log_file, limit=256 * 1024):
    """Read a bounded tail across a rotation, including a just-archived failure."""
    path = Path(log_file)
    with FileLock(path.parent / '.writer.lock', timeout=5):
        with path.open('rb') as stream:
            size = stream.seek(0, os.SEEK_END)
            stream.seek(max(0, size - limit))
            data = stream.read()
        if size < limit and ('═' * 15).encode() not in data:
            # An instance can cross midnight while collecting screenshots.
            archives = [file for file in path.parent.iterdir()
                        if _ARCHIVE.fullmatch(file.name) and file.name[10:].startswith(path.name[10:] + '.')]
            if archives:
                previous = max(archives, key=lambda file: file.name.rsplit('.', 2)[1])
                try:
                    _regular(previous)
                    with gzip.open(previous, 'rb') as stream:
                        tail = b''
                        while chunk := stream.read(limit):
                            tail = (tail + chunk)[-(limit - size):]
                    data = tail + data
                except (OSError, EOFError):
                    # A damaged archive must not hide the current failure.
                    return ['[Previous log archive unavailable]\\n', data.decode('utf-8', 'replace')]
    return data.decode('utf-8', 'replace').splitlines(keepends=True)


def _snapshot_size(folder):
    # Do not delete a directory containing user-added files or linked paths.
    total = 0
    for path in folder.iterdir():
        if path.name == 'tracking' and path.is_dir() and path.resolve() == path.absolute():
            for frame in path.iterdir():
                if not _FRAME.fullmatch(frame.name):
                    return None
                total += _regular(frame).st_size
        elif path.name == 'log.txt' or _FRAME.fullmatch(path.name):
            total += _regular(path).st_size
        else:
            return None
    return total


def prune_snapshots(root):
    root = Path(root)
    remaining = ERROR_BYTES
    count = 0
    for folder in sorted(root.iterdir(), reverse=True):
        if (not re.fullmatch(r'\d{13}', folder.name) or folder.resolve() != folder.absolute()
                or not (folder / 'log.txt').is_file()):
            continue
        try:
            size = _snapshot_size(folder)
            if size is None:
                continue
            if count >= ERROR_COUNT or size > remaining:
                shutil.rmtree(folder)
            else:
                remaining -= size
                count += 1
        except OSError:
            continue
