"""Validate a fresh portable tree, then optionally migrate a stopped installation."""

import ctypes
import hashlib
import json
import os
import re
import shutil
import stat
import sys
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INDEX = 'AES-alasio.sha256'
TAG = re.compile(r'AES-alasio-v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)')
TEMPLATES = {'deploy.template.yaml', 'deploy.template-cn.yaml', 'template.json'}


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def ordinary(path):
    if getattr(path.lstat(), 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError('Links and junctions cannot be migrated')


def version(root):
    for file in (root, root / 'config', root / 'release-manifest.json'):
        ordinary(file)
    info = json.loads((root / 'release-manifest.json').read_text('utf-8-sig'))
    match = TAG.fullmatch(info['tag'])
    if (not match or info['project'] != 'AutoEpicSeven' or info['channel'] != 'AES-alasio'
            or info['python_distribution'] != 'portable' or info['webapp_executable'] != 'AES.exe'):
        raise ValueError('Not an AES-alasio portable release')
    return tuple(map(int, match.groups()))


def inventory():
    version(ROOT)
    for required in ('toolkit/WebApp/AES.exe', 'toolkit/python.exe', 'gui.py',
                     'config/deploy.template.yaml', 'module/main.py', 'assets/cn', 'assets/global_cn'):
        if not (ROOT / required).exists():
            raise ValueError(f'Missing {required}')
    entries = []
    for file in ROOT.rglob('*'):
        ordinary(file)
        if file.is_dir():
            continue
        name = file.relative_to(ROOT).as_posix()
        if name == INDEX:
            continue
        if (file.name.lower().startswith('.env') or re.search(r'\.(db(-.*)?|sqlite3?|pfx|key|log)$', name, re.IGNORECASE)
                or name.startswith(('tests/', 'screenshots/', 'log/', '.git/', 'testing_records/'))
                or (name.startswith('config/') and name[7:] not in TEMPLATES)):
            raise ValueError(f'Unexpected runtime data: {name}')
        entries.append(f'{digest(file)}  {name}\n')
    return ''.join(sorted(entries)).encode()


def security_descriptor(path):
    ordinary(path)
    security = b''
    if os.name == 'nt':
        # Compare owner, group and DACL. Never relax a custom policy to
        # make a migration succeed on a differently protected volume.
        read = ctypes.WinDLL('advapi32', use_last_error=True).GetFileSecurityW
        read.argtypes = [ctypes.c_wchar_p, ctypes.c_ulong, ctypes.c_void_p,
                         ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
        read.restype = ctypes.c_int
        size = ctypes.c_ulong()
        read(str(path), 7, None, 0, ctypes.byref(size))
        if not size.value:
            raise ctypes.WinError(ctypes.get_last_error())
        buffer = ctypes.create_string_buffer(size.value)
        if not read(str(path), 7, buffer, len(buffer), ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        security = buffer.raw
    else:
        raise OSError('Migration requires Windows file security checks')
    return security


def file_state(path):
    security = security_descriptor(path)
    info = path.stat()
    return digest(path), info.st_file_attributes, security


def require_protection(original, target):
    if security_descriptor(original) != security_descriptor(target):
        raise PermissionError('Different permissions. Keep the original installation and choose a matching location.')


def user_files(folder):
    result = {}
    for file in folder.rglob('*'):
        ordinary(file)
        relative = file.relative_to(folder)
        if not file.is_dir() and str(relative).lower() not in TEMPLATES:
            result[relative] = file_state(file)
    return result


def migrate(source):
    source = source.resolve(strict=True)
    if source == ROOT or ROOT in source.parents or source in ROOT.parents or version(source) > version(ROOT):
        raise ValueError('Choose a separate, same-channel installation, no downgrades')
    # Copy to a sibling first. Neither the old installation nor a partially
    # populated config directory should ever become the new running instance.
    folder = ROOT / 'config'
    stage = ROOT / f'pending-{uuid.uuid4().hex}'
    previous = ROOT / f'templates-{uuid.uuid4().hex}'
    original = source / 'config'
    seen = user_files(original)
    if not seen:
        raise ValueError('No user data to migrate')
    require_protection(original, folder)
    stage.mkdir()
    require_protection(original, stage)
    # Check every directory and empty file before the first user byte.
    # A custom DACL on even the last sidecar must abort the whole copy.
    # A same-parent rename preserves the preflighted directory and ACLs.
    for directory in sorted(original.rglob('*')):
        ordinary(directory)
        if directory.is_dir():
            destination = stage / directory.relative_to(original)
            destination.mkdir()
            require_protection(directory, destination)
    for relative in seen:
        target = stage / relative
        target.touch(exist_ok=False)
        require_protection(original / relative, target)
    for name in TEMPLATES:
        shutil.copy2(folder / name, stage / name)
    for relative, state in seen.items():
        file = original / relative
        target = stage / relative
        require_protection(file.parent, target.parent)
        require_protection(file, target)
        if security_descriptor(target) != state[2] or target.stat().st_nlink != 1:
            raise PermissionError('Destination changed during migration')
        with file.open('rb') as incoming, target.open('r+b') as outgoing:
            if not os.path.samestat(os.fstat(outgoing.fileno()), target.stat()) or target.stat().st_size:
                raise PermissionError('Expected an empty staging file')
            shutil.copyfileobj(incoming, outgoing)
        shutil.copystat(file, target)
    if user_files(stage) != seen or user_files(original) != seen or user_files(folder):
        raise ValueError('Data or permissions changed. Close both applications and check the new directory.')
    folder.rename(previous)
    try:
        stage.rename(folder)
    except OSError:
        previous.rename(folder)
        raise
    print(f'Migrated {len(seen)} files; original installation retained')


def main(action, *args):
    index = ROOT / INDEX
    if action == 'seal':
        tag, = args
        if tag != json.loads((ROOT / 'release-manifest.json').read_text('utf-8-sig'))['tag']:
            raise ValueError('Unexpected release tag')
        payload = inventory()
        with index.open('xb') as out:
            out.write(payload)
        return
    if inventory() != index.read_bytes():
        raise ValueError('Expected a fresh, unmodified AES-alasio package')
    if action == 'migrate':
        source, = args
        migrate(Path(source))
    elif action != 'verify' or args:
        raise ValueError('Expected verify or migrate <old directory>')
    print('Verification passed')


if __name__ == '__main__':
    main(*sys.argv[1:])
