"""Exercise both archive callers with original data and synthetic tiny distributions."""
import hashlib
import sys
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archive_cases import fixture
from offline_inputs import archive, ledger, record, sha


def main(folder, flat):
    if not __debug__:
        raise RuntimeError('Assertions required')
    folder.mkdir()
    commit = '1' * 40

    def check(label, items, reason='', complete=False):
        path = folder / (label + '.zip')
        if complete:
            fixture(path, commit)
        with ZipFile(path, 'a' if complete else 'x') as z:
            for name, data in items:
                z.writestr(name, data)
        print('INPUT', label, hashlib.sha256(path.read_bytes()).hexdigest())
        for side, roots in [('build', [folder]), ('upload', [])]:
            try:
                archive.validate(path, roots, commit if complete else None)
            except ValueError as error:
                if not reason or str(error) != reason:
                    raise
                print('REJECT', side, label, reason)
            else:
                assert not reason, (side, label)
                print('PASS', side, label)

    site = archive.SITE
    wheel, = flat.glob('adbutils-1.2.9-*.whl')
    assert sha(wheel.read_bytes()) == ledger.inputs()['flat'][wheel.name]['sha256']
    with ZipFile(wheel) as z:
        for key in ('__main__.py', '_device.py'):
            data = z.read('adbutils/' + key)
            name = site + 'adbutils/' + key
            check(key, [(name, data)])
            check('moved-' + key, [(name + '.bak', data)], 'Moved upstream member')
            for label, raw in [('edit', data[:-1] + b'!'), ('shift', b' ' + data), ('add', data + b'Z:/file')]:
                check(label + key, [(name, raw)], 'Changed drive reference or positions')
    key = 'AES-alas/generated.bin'
    for i, text in enumerate(('file.txt: description\ncommand:\n\tmore', 'https://example.invalid/build-info/a',
                              'HTTPS://example.invalid/a?b=true', '说明：请从菜单打开文件')):
        check('safe' + str(i), [(key, text.encode())])
    for i, text in enumerate(('X:/leaf', r'"x:\file.txt"', 'binaryZ:/other/log', 'string\nQ:/a\n',
                              r'M:\\build root\\obj', 'https://example.invalid/path/Q:/other',
                              'x%3A%5Cfile', 'z%3a%2Fsome%20dir%2Fresult', 'C:/leaf\nsecond line',
                              'prefixhttps://foreign/root', 'XYZ:/machine', 'fooQ:/a.txt')):
        for enc in ('utf-8', 'utf-16le', 'utf-16be'):
            payload = b'\x80\xff' + text.encode(enc) + b'\0'
            check(f'foreign-{i}-{enc}', [(key, payload)], 'Embedded workstation path')
    for enc in ('utf-8', 'utf-16le', 'utf-16be'):
        check('split-' + enc, [(key, b'x' * (archive.CHUNK - 2) + 'P:/file'.encode(enc))],
              'Embedded workstation path')
    other = site.replace('Lib', 'lib')
    for i, prefix in enumerate((other, site.replace('toolkit', 'Toolkit'), site.replace('packages', 'PACKAGES'))):
        check('unique' + str(i), [(prefix + 'solo', b'a')], 'Noncanonical installation root')
    check('mixed', [(site + 'a', b'a'), (other + 'b', b'b')], 'Noncanonical installation root')
    check('alias', [(site + 'a', b'a'), (site + 'A', b'b')], 'Ambiguous ZIP metadata')
    md = 'demo-1.dist-info'
    rec = md + '/RECORD'
    raw = {'demo/a': b'a', md + '/METADATA': b'Name: demo\nVersion: 1\n'}
    pinned = ledger.digest({k: [len(v), sha(v)] for k, v in raw.items()})
    data = ledger.inputs()
    data['distributions'] = {md: dict(all=pinned, selected=pinned, special={rec: 'RECORD'})}
    files = {site + k: v for k, v in raw.items()}
    files[site + rec] = record(raw, rec)
    # Isolate the record verifier. The small distribution intentionally has
    # no runtime, and cannot pass release validation outside this fixture.
    with patch.object(ledger, 'inputs', return_value=data), patch.object(archive, 'check_runtime') as runtime:
        check('missing', [(k, v) for k, v in files.items() if not k.endswith('/a')],
              'Selection differs from installed record', True)
        check('additional', [*files.items(), (site + 'extra', b'x')], 'Unowned installation file', True)
        check('badroot', [*files.items(), (other + 'extra', b'x')], 'Noncanonical installation root', True)
        check('complete-subset', list(files.items()), complete=True)
        assert runtime.call_count == 6


if __name__ == '__main__':
    main(Path(sys.argv[1]), Path(sys.argv[2]))
