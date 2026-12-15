"""Only copy files accounted for by a fresh, successful installation."""

import base64
import csv
import hashlib
import os
import stat
from pathlib import Path


def identity(path, directory=False):
    info = path.lstat()
    if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
            not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode) or
            not directory and info.st_nlink != 1):
        raise ValueError('Unsafe staging entry')
    return info.st_dev, info.st_ino, info.st_ctime_ns, info.st_size


def lock_stamp(root):
    locks = [p for p in root.iterdir() if p.name.casefold() == '.lock']
    if not locks:
        return None
    lock, = locks
    stamp = identity(lock)
    if lock.name != '.lock' or stamp[-1]:
        raise ValueError('Unexpected staging lock')
    return stamp


def bundled_inputs(source, expected):
    identity(source, directory=True)
    if {p.name for p in source.iterdir()} != set(expected) | {'__init__.py'}:
        raise ValueError('Unexpected interpreter bootstrap input')
    if identity(source / '__init__.py')[-1]:
        raise ValueError('Modified bootstrap initializer')
    for filename, digest in expected.items():
        item = source / filename
        identity(item)
        data = item.read_bytes()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Changed interpreter bootstrap input')
        yield data


def install_into(work, install):
    # Only this invocation may create the directory and its installer lock.
    root = work / 'wheel-stage'
    identity(work, directory=True)
    root.mkdir()
    original = identity(root, directory=True)[:2]
    if any(root.iterdir()):
        raise ValueError('Non-empty staging directory')
    install(root)
    if identity(root, directory=True)[:2] != original:
        raise ValueError('Staging root changed')
    return root, (original, lock_stamp(root))


def check_record(path, digest, size):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024 * 1024), b''):
            h.update(block)
        if str(f.tell()) != size or digest != 'sha256=' + base64.urlsafe_b64encode(
                h.digest()).decode().rstrip('='):
            raise ValueError('Installed file differs from RECORD')


def inventory(root, stamp, *, bootstrap=None):
    if (root.name != 'wheel-stage' or identity(root, directory=True)[:2] != stamp[0] or
            lock_stamp(root) != stamp[1]):
        raise ValueError('Unexpected installer residue')
    files = {}

    def fail(error):
        raise error

    for parent, dirs, names in os.walk(root, onerror=fail):
        folder = Path(parent)
        for directory in dirs:
            identity(folder / directory, directory=True)
        if not dirs and not names:
            raise ValueError('Unaccounted staging directory')
        for name in names:
            file = folder / name
            key = file.relative_to(root).as_posix()
            identity(file)
            if key == '.lock' and stamp[1] is not None:
                continue
            if name.casefold() == '.lock':
                raise ValueError('Misplaced staging lock')
            files[key] = file

    records = [k for k in files if k.count('/') == 1 and k.endswith('.dist-info/RECORD')]
    claimed = set()
    for record in records:
        self_recorded = False
        with files[record].open(encoding='utf-8', newline='') as f:
            for key, digest, size in csv.reader(f, strict=True):
                if key not in files or key in claimed:
                    raise ValueError('Missing or multiply claimed staging file')
                claimed.add(key)
                if key == record and not digest and not size:
                    self_recorded = True
                    continue
                check_record(files[key], digest, size)
        if not self_recorded:
            raise ValueError('Missing RECORD self entry')
    if not records or claimed != files.keys() or lock_stamp(root) != stamp[1]:
        raise ValueError('Incomplete installation records')
    if bootstrap is not None:
        if __package__:
            from . import alas_inventory, alas_archive
        else:
            import alas_inventory, alas_archive
        actual = {name: (path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest())
                  for name, path in files.items()}
        alas_inventory.verify(actual, lambda key: files[key].read_bytes(), alas_archive.excluded,
                              archived=False, bootstrap=bootstrap)
    return files
