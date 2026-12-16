"""Offline checks only. Supply a fresh output, flat wheels, originals and Git archive directory."""

import base64
import hashlib
import io
import json
import os
import sys
import tarfile
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from deploy import alas_archive as guard
from deploy import alas_stage as stage


def reject(label, operation, errors=(ValueError,)):
    try:
        operation()
    except errors as exc:
        print('REJECT', label, type(exc).__name__, str(exc) if isinstance(exc, ValueError) else '')
        return
    raise AssertionError(label)


def exercise_stage(folder):
    def fixture(kind):
        work = folder / kind
        work.mkdir()
        if kind == 'already':
            (work / 'wheel-stage').mkdir()
            (work / 'wheel-stage/.lock').touch()

        def install(root):
            data = b'sample'
            (root / '.kept').write_bytes(data)
            md = root / 'demo.dist-info'
            md.mkdir()
            digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip('=')
            line = f'.kept,sha256={digest},6\n'
            if kind == 'duplicate':
                line += line
            if kind == 'hash':
                line = line.replace(digest, 'wrong')
            if kind == 'escape':
                line = line.replace('.kept', '../.kept')
            (md / 'RECORD').write_text(line + 'demo.dist-info/RECORD,,\n', encoding='utf-8')
            if kind in ('empty', 'changed'):
                (root / '.lock').touch()
            if kind == 'nonempty':
                (root / '.lock').write_bytes(b'x')
            if kind == 'alias':
                (root / '.LOCK').touch()
            if kind == 'directory':
                (root / '.lock').mkdir()
            if kind == 'nested':
                (md / '.lock').touch()
            if kind == 'hardlink':
                (work / 'other').touch()
                os.link(work / 'other', root / '.lock')
            if kind == 'unknown':
                (root / 'other').touch()

        root, stamp = stage.install_into(work, install)
        if kind == 'late':
            (root / '.lock').touch()
        if kind == 'changed':
            (root / '.lock').write_bytes(b'x')
        assert set(stage.inventory(root, stamp)) == {'.kept', 'demo.dist-info/RECORD'}

    for case in ('clean', 'empty'):
        fixture(case)
        print('PASS', case)
    reject('already', lambda: fixture('already'), (FileExistsError,))
    for case in ('alias', 'directory', 'nested', 'nonempty', 'unknown', 'changed', 'late',
                 'hardlink', 'duplicate', 'hash', 'escape'):
        reject(case, lambda: fixture(case))
    with patch.object(Path, 'lstat') as mock:
        mock.return_value.st_file_attributes = 0x400
        reject('reparse', lambda: stage.identity(folder))


def main(folder, wheels, originals, portable):
    if not __debug__:
        raise RuntimeError('Assertions required')
    folder.mkdir()
    exercise_stage(folder)
    lock = (ROOT / 'uv.lock').read_text(encoding='utf-8')
    guard.check_sources(wheels, originals, portable, lock)
    print('PASS original distributions')
    drives = guard.drive_references(guard.reviewed_paths()['origins'])
    required = set(guard.reviewed_paths()['entries']) | drives.keys() | guard.example_references().keys() | guard.LAUNCHERS.keys() | {
        guard.SITE + 'pip/__main__.py', guard.SITE + 'pip-23.0.1.dist-info/LICENSE.txt',
        guard.SITE + 'setuptools-79.0.1.dist-info/licenses/LICENSE',
    }
    required.update(guard.NOTICES)
    guard.check_runtime(required, guard.reviewed_paths()['entries'])
    for missing in sorted(guard.NOTICES.keys() | guard.LAUNCHERS.keys() | {guard.SITE + 'pip-23.0.1.dist-info/LICENSE.txt',
                                                  'AES-alas/desktop/icudtl.dat'}):
        reject('missing-' + missing, lambda: guard.check_runtime(required - {missing},
                                                                guard.reviewed_paths()['entries']))
    reject('no source', lambda: guard.check_sources(wheels, None, portable, lock))
    reject('wrong lock', lambda: guard.check_sources(wheels, originals, portable, ''))
    bad = folder / 'wrong'
    bad.mkdir()
    (bad / next(originals.glob('uv-*.whl')).name).write_bytes(b'wrong')
    reject('wrong distribution', lambda: guard.check_sources(wheels, bad, portable, lock))

    def check(label, name, data, positive=False):
        path = folder / (label + '.zip')
        with ZipFile(path, 'x') as z:
            z.writestr(name, data)
        print('INPUT', label, hashlib.sha256(path.read_bytes()).hexdigest())
        if positive:
            guard.validate(path)
            print('PASS', label)
        else:
            reject(label, lambda: guard.validate(path))

    bundle = folder / 'AES-alas'
    (bundle / 'toolkit').mkdir(parents=True)
    guard.write_notices(ROOT, bundle)
    for name, (source, expected) in guard.NOTICES.items():
        payload = (folder / name).read_bytes()
        assert payload == (ROOT / source).read_bytes().replace(b'\r\n', b'\n')
        assert hashlib.sha256(payload).hexdigest() == expected
        label = Path(name).name
        check('notice-' + label, name, payload, True)
        check('truncated-' + label, name, payload[:-1])
        check('moved-' + label, 'AES-alas/' + label, payload)
    with patch.object(Path, 'read_bytes', return_value=b'incomplete'):
        (folder / 'altered/toolkit').mkdir(parents=True)
        reject('changed-source', lambda: guard.write_notices(ROOT, folder / 'altered'))

    name = guard.SITE + 'click/utils.py'
    row = guard.reviewed_paths()['entries'][name]
    with ZipFile(next(wheels.glob('click-*.whl'))) as z:
        good = z.read(row['member'])
    check('example', name, good, True)
    check('one-byte', name, good[:-1] + bytes([good[-1] ^ 1]))
    check('move', name + '.other', good)
    check('offset', name, b' ' + good)
    check('extra', name, good + good)
    wrong = dict(row, hits=row['hits'][1:])
    reject('partial list', lambda: guard.compare_member(good, wrong))
    altered = guard.reviewed_paths()
    altered['origins'][row['archive']] = 'unknown'
    with patch.object(Path, 'read_bytes', return_value=json.dumps(altered).encode()):
        reject('altered origin', guard.reviewed_paths)
    # Reach the membership check after a valid table digest, too.
    del altered['origins'][row['archive']]
    encoded = json.dumps(altered, sort_keys=True, separators=(',', ':')).encode()
    with patch.object(Path, 'read_bytes', return_value=encoded), \
            patch.object(guard, 'REFERENCE', hashlib.sha256(encoded).hexdigest()):
        reject('unbound origin', guard.reviewed_paths)
    for i, text in enumerate(('Q:/AES99X9/src/file', r'Q:\build\wheel-stage\file',
                              'Q%3A%2FAES99X9%2Fsrc%2Ffile', 'Q:/src/artifacts/build-sample/name',
                              'Q:/repo/.cache-alas/uv/file', 'Q%3a%5cUsers%5csample%5cx')):
        for encoding in ('utf-8', 'utf-16le', 'utf-16be'):
            check(f'cross-{i}-{encoding}', 'AES-alas/model.bin',
                  b'x' * (guard.CHUNK - 6) + text.encode(encoding))
    for i, suffix in enumerate(('.lock', '.LOCK', 'nested/.lock')):
        check(f'lock-{i}', guard.SITE + suffix, b'')
    check('other-lock', 'AES-alas/elsewhere/.lock', b'', True)
    check('marker', guard.EMPTY_MARKER, b'', True)
    check('marker-invalid', guard.EMPTY_MARKER, b'x')
    for i, key in enumerate(sorted(guard.TRACE_DOCS)):
        assert guard.excluded(key)
        check(f'trace-{i}', 'AES-alas/' + key, b'x')
    assert not guard.excluded('toolkit/Git/usr/share/licenses/mintty/LICENSE')
    with tarfile.open(next(originals.glob('cpython-*.tar.gz'))) as archive:
        key = 'DLLs/_asyncio.pyd'
        check('extension', 'AES-alas/toolkit/' + key, archive.extractfile('python/' + key).read(), True)
        for filename, digest in guard.BUNDLED.items():
            relative = 'Lib/ensurepip/_bundled/' + filename
            raw = archive.extractfile('python/' + relative).read()
            assert hashlib.sha256(raw).hexdigest() == digest
            assert guard.excluded('toolkit/' + relative)
            check('nested-' + filename, 'AES-alas/toolkit/' + relative, raw)
            check('renamed-' + filename, 'AES-alas/other.bin', raw)
            if filename.startswith('pip-'):
                with ZipFile(io.BytesIO(raw)) as z:
                    for path in sorted(guard.LAUNCHERS):
                        assert not guard.excluded(path.removeprefix('AES-alas/'))
                        content = z.read(path.removeprefix(guard.SITE))
                        guard.check_launcher(path, content)
                        print('ORIGINAL', path, hashlib.sha256(content).hexdigest())
                        label = path.split('/')[-1]
                        check(label, path, content, True)
                        reject('changed-' + label, lambda: guard.check_launcher(path, content + b'x'))
                        check('changed-' + label, path, content + b'x')
                        check('moved-' + label, path + '.exe', content)
    check('vendor-drive', 'AES-alas/toolkit/sample.dll', b'X:/example', True)
    check('code-home', 'AES-alas/module/demo.py', b'X:/Users/tester/key.py')
    check('generated-drive', 'AES-alas/config/template.json', b'Q:/file')
    check('example-changed', 'AES-alas/module/logger/logger.py', b'changed')
    check('vendor-home', 'AES-alas/toolkit/sample.dll', b'C:/Users/sample/file')
    check('secret-name', 'AES-alas/' + 'gh' + 'p_' + 'z' * 36, b'')
    check('secret-wide', 'AES-alas/input.txt', ('gh' + 'p_' + 'z' * 36).encode('utf-16le'))
    if os.name == 'nt':
        with patch.object(os, 'getlogin', return_value='samplelogin77'):
            check('login', 'AES-alas/toolkit/sample.dll', b'SAMPLELOGIN77')
    print('PASS final')


if __name__ == '__main__':
    main(*(Path(item).resolve() for item in sys.argv[1:]))
