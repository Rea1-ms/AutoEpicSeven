"""Validate a fresh portable tree, then optionally migrate a stopped installation."""

import hashlib
import json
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


def migrate(source):
    source = source.resolve(strict=True)
    if source == ROOT or ROOT in source.parents or source in ROOT.parents or version(source) > version(ROOT):
        raise ValueError('Choose a separate, same-channel installation, no downgrades')
    # Copy to a sibling first. Neither the old installation nor a partially
    # populated config directory should ever become the new running instance.
    folder = ROOT / 'config'
    stage = ROOT / f'pending-{uuid.uuid4().hex}'
    previous = ROOT / f'templates-{uuid.uuid4().hex}'
    stage.mkdir()
    for name in TEMPLATES:
        shutil.copy2(folder / name, stage / name)
    seen = {}
    for file in (source / 'config').rglob('*'):
        ordinary(file)
        relative = file.relative_to(source / 'config')
        if file.is_dir() or str(relative).lower() in TEMPLATES:
            continue
        target = stage / relative
        target.parent.mkdir(exist_ok=True, parents=True)
        seen[file] = digest(file)
        shutil.copy2(file, target)
        if digest(target) != seen[file]:
            raise ValueError('Configuration copy failed')
    if not seen or any(digest(file) != before for file, before in seen.items()):
        raise ValueError('Missing or changing data. Close both applications first.')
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
