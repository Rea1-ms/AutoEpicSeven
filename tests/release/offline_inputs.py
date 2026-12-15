"""Synthetic data only. Exercise the producer and consumer without invoking installers."""
import base64
import hashlib
import io
import json
import sys
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from deploy import alas_archive as archive
from deploy import alas_inventory as ledger
from deploy import alas_stage, prepare_alas as prepare


def sha(b):
    return hashlib.sha256(b).hexdigest()


def expect(label, fn, message):
    try:
        fn()
    except (ValueError, FileExistsError) as error:
        if message not in str(error):
            raise
        print('REJECT', label, message)
        return
    raise AssertionError(label)


def provision(out):
    kit = out / 'kit'
    content = {'flat/dep.whl': b'dep', 'flat/build.whl': b'build', 'portable/git.7z.exe': b'git',
               'originals/cpython-mini.tar.gz': b'py', 'originals/uv-mini.whl': b'uv',
               'pnpm/files/id': b'index', 'builder/tool': b'builder', 'electron/runtime': b'chrome',
               'bin/pnpm.exe': b'pm', 'pnpm/nodejs/24.23.0/node.exe': b'node'}
    rows = {p: sha(v) for p, v in content.items()}
    flat = {p[5:]: dict(sha256=h, origin='https://fixture.invalid/' + p[5:],
                       name='setuptools', version='79.0.1', kind='build-only' if 'build' in p else 'wheel')
            for p, h in rows.items() if p.startswith('flat/')}
    reference = {'origins': {h: 'https://fixture.invalid/' + p.split('/')[-1]
                             for p, h in rows.items() if p.startswith(('flat/', 'originals/', 'portable/'))}}
    lock = '\n'.join(v['origin'] + ' sha256:' + v['sha256'] for v in flat.values()).encode()
    fixture = dict(flat=flat, locks={'uv.lock': sha(lock)}, tools=dict(node=sha(b'node'), pnpm=sha(b'pm')),
                   frontend={p.split('/')[0]: ledger.digest({p: h}) for p, h in rows.items()
                             if p in ('pnpm/files/id', 'builder/tool', 'electron/runtime')})

    def run(label):
        job = out / label
        job.mkdir()
        (job / 'webapp').mkdir()
        (job / 'webapp/pnpm-workspace.yaml').write_bytes((ROOT / 'webapp/pnpm-workspace.yaml').read_bytes())
        (job / 'uv.lock').write_bytes(lock if label != 'version' else b'bad')
        source = kit / label
        files = content.copy()
        if label == 'missing':
            del files['portable/git.7z.exe']
        if label == 'digest':
            files['flat/dep.whl'] = b'bad'
        if label == 'mixed':
            files['flat/new.whl'] = b'bad'
        if label == 'foreign':
            files['pnpm/unbound'] = b'bad'
        if label == 'reuse':
            (job / '.cache-alas').mkdir()
        for p, b in files.items():
            file = source / p
            file.parent.mkdir(exist_ok=True, parents=True)
            with file.open('xb') as stream:
                stream.write(b)
        cache = prepare.stage(job, source)
        env = prepare.environment(cache)
        for k, rel in (('UV_FIND_LINKS', 'flat'), ('AES_ALAS_ORIGINALS', 'originals'),
                       ('AES_BUILD_CACHE', 'portable'), ('UV_BUILD_CONSTRAINT', 'build-constraint.txt')):
            assert Path(env[k]) == cache / rel
        assert env['UV_OFFLINE'] == 'true' and env['UV_PYTHON_DOWNLOADS'] == 'never'
        assert env['UV_LINK_MODE'] == 'copy' and not any((cache / 'uv').iterdir())
        (out / 'plan.json').write_text(json.dumps(env), encoding='utf8')
        print('PASS staged-and-bound', sorted(env))
        dirty = out / 'dirty'
        (dirty / 'uv').mkdir(parents=True)
        (dirty / 'uv/foreign').touch()
        expect('cache', lambda: prepare.environment(dirty), 'Nonempty resolver')

    with patch.object(ledger, 'inputs', return_value=fixture), patch.object(archive, 'reviewed_paths',
                                                                         return_value=reference):
        run('clean')
        for label, reason in [('version', 'Wrong source'), ('missing', 'Missing or unexpected'),
                              ('digest', 'Wrong offline'), ('mixed', 'Foreign input'),
                              ('foreign', 'Missing or unexpected'), ('reuse', 'cache-alas')]:
            expect(label, lambda: run(label), reason)


def record(files, record_name):
    def line(p, b):
        h = base64.urlsafe_b64encode(hashlib.sha256(b).digest()).decode().rstrip('=')
        return f'{p},sha256={h},{len(b)}\n'
    return (''.join(line(k, v) for k, v in files.items()) + record_name + ',,\n').encode()


def distribution(out):
    md = 'demo-1.dist-info'
    rec = md + '/RECORD'
    normal = {'demo/a': b'ok', md + '/METADATA': b'Name: demo\nVersion: 1\n'}
    omit = {'demo/tests/x': b'test'}
    fixed = normal | omit
    special = {rec: 'RECORD', md + '/INSTALLER': 'INSTALLER'}
    def pairs(files):
        return {p: [len(b), sha(b)] for p, b in files.items()}
    pinned = {md: dict(all=ledger.digest(pairs(fixed)), selected=ledger.digest(pairs(normal)), special=special)}

    def run(label, archived):
        files = fixed | {md + '/INSTALLER': b'uv'}
        if label == 'tamper':
            files['demo/a'] = b'changed'
        if label == 'extra':
            files['demo/b'] = b'new'
        if label == 'missing':
            del files['demo/a']
        if label == 'generated':
            files[md + '/INSTALLER'] = b'other'
        if label == 'filtered':
            files['demo/tests/x'] = b'other'
        files[rec] = record(files, rec)
        if label == 'owner':
            other = 'self-1.dist-info/RECORD'
            files['new'] = b'x'
            files[other] = record({'new': b'x'}, other)
        if archived:
            del files['demo/tests/x']
            ledger.verify(pairs(files), files.__getitem__, archive.excluded, archived=True)
        else:
            folder = out / ('stage-' + label)
            folder.mkdir()
            def install(root):
                for k, v in files.items():
                    (root / k).parent.mkdir(exist_ok=True, parents=True)
                    (root / k).write_bytes(v)
            root, stamp = alas_stage.install_into(folder, install)
            alas_stage.inventory(root, stamp, bootstrap=True)
    with patch.object(ledger, 'inputs', return_value={'distributions': pinned}):
        for side in (False, True):
            run('ok', side)
            print('PASS inventory', side)
            for label in ('tamper', 'extra', 'missing', 'generated', 'owner', 'filtered'):
                reason = {'owner': 'Unexpected or missing', 'generated': 'Unexpected installer'}.get(
                    label, 'Distribution differs')
                expect(f'inventory-{side}-{label}', lambda: run(label, side), reason)


def bootstrap(out):
    expected = {'one.whl': sha(b'one'), 'two.whl': sha(b'two')}
    for label in ('missing', 'extra', 'init', 'tamper', 'ok'):
        source = out / ('bootstrap-' + label)
        source.mkdir()
        for file in expected:
            (source / file).write_bytes(b'bad' if label == 'tamper' else file[:-4].encode())
        if label != 'missing':
            (source / '__init__.py').write_bytes(b'bad' if label == 'init' else b'')
        if label == 'extra':
            (source / 'third.whl').touch()
        if label == 'ok':
            assert list(alas_stage.bundled_inputs(source, expected)) == [b'one', b'two']
            print('PASS bootstrap')
        else:
            expect('bootstrap-' + label, lambda: list(alas_stage.bundled_inputs(source, expected)), 'bootstrap')


def paths(out):
    folder = out / 'paths'
    folder.mkdir()
    roots = [Path('Q:/isolated/drop')]
    inner = io.BytesIO()
    with ZipFile(inner, 'x') as z:
        z.writestr('demo.dist-info/WHEEL', 'changed')
    samples = {'wheel': inner.getvalue() + b'changed'}
    samples['padded'] = b'padding' + inner.getvalue()
    for i, text in enumerate((r'q:\IsOlAtEd\DROP\entry', 'Q:/isolated/drop/entry',
                              'Q%3a%5Cisolated%5cDROP%5Centry', 'q%3A%2fisolated%2fdrop%2fentry',
                              r'Q:\\Isolated\\Drop\\entry', 'Z:/foreign/work/result')):
        for encoding in ('utf-8', 'utf-16le', 'utf-16be'):
            samples[f'root-{i}-{encoding}'] = b'x' * (archive.CHUNK - 3) + text.encode(encoding)
    samples['safe'] = b'https://example.invalid/path/and/file'
    for label, body in samples.items():
        path = folder / (label + '.zip')
        with ZipFile(path, 'x') as z:
            z.writestr('AES-alas/generated.dat', body)
        for side, supplied in (('build', roots), ('upload', [])):
            if label == 'safe':
                archive.validate(path, supplied)
                print('PASS', side, label)
            else:
                expect(side + '-' + label, lambda: archive.validate(path, supplied),
                       'Disguised' if label in ('wheel', 'padded') else 'Embedded workstation')


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Assertions required')
    folder = Path(sys.argv[1]).resolve()
    folder.mkdir()
    assert len(ledger.inputs()['distributions']) == 83
    provision(folder)
    distribution(folder)
    bootstrap(folder)
    paths(folder)
