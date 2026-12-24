"""Small synthetic samples only. Pass a fresh evidence directory."""

import hashlib
import json
import os
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deploy.alas_archive import CHUNK, excluded, validate


def fixture(path, commit, payload=b'safe', branch='master'):
    with ZipFile(path, 'x') as archive:
        for name in ('AutoEpicSeven.cmd', 'desktop/AES-alas.exe', 'toolkit/python.exe',
                     'toolkit/Git/cmd/git.exe', 'toolkit/portable.pack', 'deploy/Windows/desktop_service.py'):
            # This member is now pinned even for an otherwise synthetic fixture.
            data = (Path(sys.base_prefix) / 'python.exe').read_bytes() if name == 'toolkit/python.exe' else payload
            if name == 'toolkit/Git/cmd/git.exe':
                data = Path(os.environ['ALAS_TEST_GIT_MEMBER']).read_bytes()
                if hashlib.sha256(data).hexdigest() != 'eb67dcd0f977339831558d5cbd0e8896c3b3b78eef50f707df403830e2c6e696':
                    raise ValueError('Missing verified PortableGit test bytes')
            archive.writestr('AES-alas/' + name, data)
        archive.writestr('AES-alas/toolkit/portable.json', json.dumps({'commit': commit, 'branch': branch}))


def main(root):
    root.mkdir()
    profile = 'X:' + '/Users/' + 'fixture' + '/stage/file'
    paths = [profile, profile.replace('/', '\\'), profile.replace('/', '\\\\'), profile.replace('/', '%2F'),
             '//host/Users/fixture/file', 'Z:/build/AES-alas/random', '/home/fixture/workspaces/sample']
    cases = [('AES-alas/model.unknown', b'x' + s.encode(enc), '')
             for s in paths for enc in ('utf-8', 'utf-16le', 'utf-16be')]
    cases += [('AES-alas/other.dat', b'x' * (CHUNK - 4) + profile.encode(), ''),
              ('AES-alas/toolkit/user.exe', profile.encode(), ''),
              ('AES-alas/data/.env', b'', ''), ('AES-alas/../escape', b'', ''),
              ('AES-alas/config/me.json', b'', ''), ('AES-alas/db.sqlite', b'', ''),
              ('AES-alas/data/file', b'', 'local'), ('AES-alas/data/file', b'', 'archive'),
              ('AES-alas/data/file', b'', 'extra'), ('AES-alas/data/file', b'', 'trailer'),
              ('AES-alas/data/file', b'', 'case'), ('AES-alas/foo.bin', b'gh' + b'p_' + b'z' * 36, ''),
              ('AES-alas/toolkit/uv.exe', b'sk' + b'-' + b'Z' * 30, ''),
              ('AES-alas/file.dat', b'-----BEGIN ' + b'PRIVATE KEY-----', ''),
              ('AES-alas/file.txt', b'https:' + b'//example:synthetic@host', '')]
    for name in ('toolkit/Scripts/pip3.exe', 'toolkit/Lib/site-packages/bin/foo.exe',
                 'toolkit/Lib/site-packages/tornado/test/test.key', 'toolkit/Lib/site-packages/Crypto/SelfTest/x.py',
                 'toolkit/Lib/__pycache__/a', 'toolkit/Lib/other.pyc'):
        assert excluded(name)
        cases.append(('AES-alas/' + name, b'x', ''))
    assert len(cases) == 42
    for i, (name, data, meta) in enumerate(cases):
        path = root / f'{i}.zip'
        with ZipFile(path, 'x') as z:
            info = ZipInfo(name)
            if meta == 'archive':
                z.comment = profile.encode()
            if meta == 'local':
                info.comment = profile.encode()
            if meta == 'extra':
                info.extra = b'\x01\x12\x01\x00Z'
            if meta == 'case':
                z.writestr(name.upper().replace('AES-ALAS/', 'AES-alas/'), b'x')
            z.writestr(info, data)
        if meta == 'trailer':
            with path.open('ab') as stream:
                stream.write(profile.encode())
        try:
            validate(path)
        except ValueError as exc:
            print('REJECT', i, name, str(exc))
            continue
        raise AssertionError(i)
    print('PASS rejected', len(cases))
    good = root / 'good.zip'
    fixture(good, '1' * 40)
    validate(good)
    try:
        validate(good, commit='1' * 40)
    except ValueError as exc:
        assert str(exc) == 'Incomplete portable dependencies'
        print('PASS reject missing runtime')
    else:
        raise AssertionError('missing runtime accepted')
    try:
        validate(good, commit='2' * 40)
    except ValueError as exc:
        assert str(exc) == 'Portable update seed does not match release'
        print('PASS reject changed seed')
    else:
        raise AssertionError('wrong seed accepted')
    legacy = root / 'legacy.zip'
    fixture(legacy, '1' * 40, branch='release/alas')
    try:
        validate(legacy, commit='1' * 40)
    except ValueError as exc:
        assert str(exc) == 'Portable update seed does not match release'
        print('PASS reject obsolete update branch')
    else:
        raise AssertionError('obsolete release channel accepted')
    for name in ('Lib/site-packages/pponnxcr/model/m.onnx', 'Lib/site-packages/adbutils/binaries/adb.exe',
                 'Lib/site-packages/pip/__main__.py', 'Lib/site-packages/scipy/stats/_page_trend_test.py',
                 'Git/cmd/git.exe', 'uv.exe'):
        assert not excluded('toolkit/' + name)
    print('PASS retained six runtime paths')


if __name__ == '__main__':
    if len(sys.argv) == 4:
        fixture(Path(sys.argv[1]), sys.argv[2], sys.argv[3].encode())
    else:
        main(Path(sys.argv[1]))
