"""Run with -I -B -S. No packaging, account output, or external requests."""
import hashlib
import io
import os
from pathlib import Path
import sys
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'deploy'))
import alas_archive as guard


def reject(test, reason):
    try:
        test()
    except ValueError as exc:
        if str(exc) != reason:
            raise
    else:
        raise AssertionError('Expected rejection')


def regression():
    if not __debug__:
        raise RuntimeError('Assertions required')
    home = Path('X:/profiles/Pilot')
    job = Path('Q:/work/jobs/run-407')
    output = Path('S:/separate/out-507')
    with patch.object(guard, 'user_profile', return_value=home), patch.object(
            os, 'getlogin', return_value='Pilot', create=True):
        check = guard.ContentCheck((job, output))
    sample = 'AES-alas/toolkit/sample.exe'
    reason = 'Embedded workstation path'
    for text in ('Pilot', 'CoPilot', 'library/Pilotage.dll', 'https://example.invalid/Pilot/repo'):
        check.metadata(text.encode())
        check.member(sample, io.BytesIO(text.encode()))
    paths = [home.as_posix(), 'Users/PILOT', 'home/pilot', 'Documents and Settings/Pilot',
             job.as_posix(), output.as_posix()]
    count = 0
    for base in paths:
        for sep in ('/', '\\', '\\\\', '%5C', '%2f', '\\/'):
            text = (base.upper() + '/item').replace('/', sep).replace(':', '%3a').replace(' ', '%20')
            for enc in ('utf-8', 'utf-16le', 'utf-16be'):
                payload = text.encode(enc)
                reject(lambda: check.metadata(payload), reason)
                reject(lambda: check.member(sample, io.BytesIO(payload)), reason)
                reject(lambda: check.inspect(payload, pinned=True), reason)
                count += 3
    reject(lambda: check.metadata(b'AES-alas/Users/Pilot/bin/file'), reason)
    reject(lambda: check.member(sample, io.BytesIO(b'_' * (guard.CHUNK - 6) + b'Users/Pilot/test')), reason)
    for name in ('.env', 'config/local.json', 'config/live.db', 'state.sqlite', 'app.log', '../escape'):
        reject(lambda: check.member('AES-alas/' + name, io.BytesIO()), 'Disallowed archive entry')
    token = 'gh' + 'p_' + 'Z' * 36
    for enc in ('ascii', 'utf-16le', 'utf-16be'):
        reject(lambda: check.metadata(token.encode(enc)), 'Credential in archive metadata')
        reject(lambda: check.member(sample, io.BytesIO(token.encode(enc))), 'Unreviewed credential pattern')
    reject(lambda: check.member('AES-alas/deploy/Windows/git.py', io.BytesIO(b'change')),
           'Changed public update client')
    print('rule-tests safe=8 paths=%d forbidden=13' % (count + 2))


def originals(source, positions, aggregate):
    """Read the same reviewed originals, never use the sample list as an allowance."""
    check = guard.ContentCheck()
    names = sorted(check.reviewed.keys() | check.drives.keys() | check.examples.keys()
                   | guard.LAUNCHERS.keys() | guard.NOTICES.keys())
    rows = [int(i) for i in positions.split(',')]
    assert rows == sorted(set(rows)) and len(rows) == 55 and 606 in rows and len(names) == 1329
    hashes = []
    for index in rows:
        name = names[index]
        data = source(name)
        check.metadata(name.encode())
        _, digest = check.member(name, io.BytesIO(data))
        hashes.append(digest)
    assert hashlib.sha256('\n'.join(hashes).encode()).hexdigest() == aggregate
    print('verified-originals=55 names=55 contents=55')


if __name__ == '__main__':
    regression()
    if len(sys.argv) == 4:
        path = Path(sys.argv[1])
        if path.is_dir():
            originals(lambda name: (path / name.removeprefix('AES-alas/')).read_bytes(), *sys.argv[2:])
        else:
            with ZipFile(path) as archive:
                originals(archive.read, *sys.argv[2:])
    elif len(sys.argv) != 1:
        raise ValueError('Invalid test arguments')
