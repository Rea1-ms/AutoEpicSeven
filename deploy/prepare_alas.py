"""Provision one fresh Windows ALAS job from a read-only, reviewed offline kit."""
import argparse
import hashlib
import stat
import sys
import tarfile
from pathlib import Path
from urllib.parse import unquote
from zipfile import ZipFile

if __package__:
    from . import alas_archive, alas_inventory
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import alas_archive
    import alas_inventory

MANAGED = 'cpython-3.10.19-windows-x86_64-none'


def regular(path, directory=False):
    info = path.lstat()
    if (getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not (stat.S_ISDIR if directory else stat.S_ISREG)(info.st_mode)
            or not directory and info.st_nlink != 1):
        raise ValueError('Unsafe offline input')


def tree(root):
    regular(root, True)
    for item in root.iterdir():
        if item.is_dir():
            yield from tree(item)
        else:
            regular(item)
            yield item


def write(path, stream):
    path.parent.mkdir(exist_ok=True, parents=True)
    h = hashlib.sha256()
    with path.open('xb') as dest:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            dest.write(chunk)
            h.update(chunk)
    return h.hexdigest()


def check(path, expected):
    regular(path)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise ValueError('Wrong offline digest')


def stage(job, kit):
    for directory in (job, kit):
        if not directory.is_absolute() or directory.resolve(strict=True) != directory:
            raise ValueError('Use distinct absolute paths without aliases')
        for folder in [directory, *directory.parents]:
            regular(folder, True)
    if job.is_relative_to(kit) or kit.is_relative_to(job):
        raise ValueError('Input and job roots overlap')
    data = alas_inventory.inputs()
    workspace = (job / 'webapp/pnpm-workspace.yaml').read_bytes().replace(b'\r\n', b'\n')
    if hashlib.sha256(workspace).hexdigest() != '342be9e0445b89e24ce4f08710e09042fe70683e56267c2e958e2a946b9bc69b':
        raise ValueError('Wrong frontend workspace')
    for name, digest in data['locks'].items():
        if hashlib.sha256((job / name).read_bytes().replace(b'\r\n', b'\n')).hexdigest() != digest:
            raise ValueError('Wrong source lock')
    lock = (job / 'uv.lock').read_text(encoding='utf8')
    expected = {'bin/pnpm.exe': data['tools']['pnpm'], 'pnpm/nodejs/24.23.0/node.exe': data['tools']['node']}
    for name, item in data['flat'].items():
        if not any(item['origin'] in line and 'sha256:' + item['sha256'] in line for line in lock.splitlines()):
            raise ValueError('Unbound locked file')
        expected['flat/' + name] = item['sha256']
    for digest, url in alas_archive.reviewed_paths()['origins'].items():
        name = unquote(url.rsplit('/', 1)[1])
        if name.endswith('.7z.exe'):
            expected['portable/' + name] = digest
        elif name.startswith(('cpython-', 'uv-')):
            expected['originals/' + name] = digest
        elif expected.get('flat/' + name) != digest:
            raise ValueError('Inconsistent offline kit')
    cache = job / '.cache-alas'
    cache.mkdir()
    for name in ('uv', 'home', 'tmp', 'managed', 'pybin'):
        (cache / name).mkdir()
    groups = {name: {} for name in data['frontend']}
    for item in tree(kit):
        key = item.relative_to(kit).as_posix()
        group = key.partition('/')[0]
        if key not in expected and (group not in groups or key.startswith('pnpm/nodejs/')):
            raise ValueError('Foreign input in offline kit')
        with item.open('rb') as source:
            value = write(cache / key, source)
        if key in expected:
            if value != expected.pop(key):
                raise ValueError('Wrong offline digest')
        else:
            groups[group][key] = value
    if expected or any(alas_inventory.digest(v) != data['frontend'][k] for k, v in groups.items()):
        raise ValueError('Missing or unexpected offline input')
    alas_archive.check_sources(cache / 'flat', cache / 'originals', cache / 'portable', lock)
    tool, = [v for v in data['flat'].values() if v['kind'] == 'build-only']
    if (tool['name'], tool['version']) != ('setuptools', '79.0.1'):
        raise ValueError('Wrong build constraint')
    with (cache / 'build-constraint.txt').open('xb') as f:
        f.write(('setuptools==79.0.1 --hash=sha256:' + tool['sha256'] + '\n').encode())
    return cache


def materialize(cache):
    # Both archives have already been checked. No extraction of original site-packages.
    tools = alas_inventory.inputs()['tools']
    target = cache / 'managed' / MANAGED
    with tarfile.open(next((cache / 'originals').glob('cpython-*.tar.gz')), 'r:gz') as archive:
        for member in archive:
            parts = Path(member.name).parts
            if (not parts or parts[0] != 'python' or '..' in parts or ':' in member.name
                    or '\\' in member.name or not (member.isdir() or member.isfile())):
                raise ValueError('Unexpected interpreter input')
            if (member.isdir() or 'site-packages' in parts or '__pycache__' in parts
                    or member.name.endswith(('.pyc', '.pyo'))):
                continue
            if ((len(parts) == 2 and (parts[1] in ('python.exe', 'pythonw.exe', 'LICENSE.txt')
                                     or parts[1].endswith('.dll')))
                    or parts[1] in ('Lib', 'DLLs', 'tcl', 'include', 'libs')):
                with archive.extractfile(member) as stream:
                    write(target.joinpath(*parts[1:]), stream)
    check(target / 'python.exe', tools['python'])
    for name, digest in alas_archive.BUNDLED.items():
        check(target / 'Lib/ensurepip/_bundled' / name, digest)
    with ZipFile(next((cache / 'originals').glob('uv-*.whl'))) as wheel:
        with wheel.open('uv-0.13.12.data/scripts/uv.exe') as stream:
            write(cache / 'bin/uv.exe', stream)
    check(cache / 'bin/uv.exe', tools['uv'])


def environment(cache):
    if any((cache / 'uv').iterdir()):
        raise ValueError('Nonempty resolver cache')
    home = cache / 'home'
    variables = dict(
        HOME=home, USERPROFILE=home, APPDATA=home/'Roaming', LOCALAPPDATA=home/'Local',
        TEMP=cache/'tmp', TMP=cache/'tmp', TMPDIR=cache/'tmp', XDG_CONFIG_HOME=home/'config',
        XDG_CACHE_HOME=home/'cache', PNPM_HOME=cache/'pnpm', UV_CACHE_DIR=cache/'uv',
        AES_BUILD_CACHE=cache/'portable', UV_FIND_LINKS=cache/'flat',
        AES_ALAS_ORIGINALS=cache/'originals', UV_BUILD_CONSTRAINT=cache/'build-constraint.txt',
        UV_PYTHON_INSTALL_DIR=cache/'managed', UV_PYTHON_BIN_DIR=cache/'pybin',
        AES_ALAS_PYTHON=cache/'managed'/MANAGED/'python.exe', UV_NO_CONFIG='true',
        UV_OFFLINE='true', UV_PYTHON_DOWNLOADS='never', UV_LINK_MODE='copy',
        UV_CONCURRENT_INSTALLS='1', UV_CONCURRENT_BUILDS='1', UV_CONCURRENT_DOWNLOADS='1',
        RAYON_NUM_THREADS='1', GOMAXPROCS='1', COREPACK_ENABLE_NETWORK='0',
        npm_config_manage_package_manager_versions='false', npm_config_offline='true',
        npm_config_update_notifier='false', npm_config_userconfig=home/'blank.npmrc',
        npm_config_globalconfig=home/'global.npmrc', NO_UPDATE_NOTIFIER='1',
        CSC_IDENTITY_AUTO_DISCOVERY='false', GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL='NUL',
        GIT_TERMINAL_PROMPT='0', GIT_ALLOW_PROTOCOL='file', PYTHONDONTWRITEBYTECODE='1')
    return {key: str(value) for key, value in variables.items()}


if __name__ == '__main__':
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument('kit', type=Path)
    args = parser.parse_args()
    root = stage(Path(__file__).resolve().parents[1], args.kit)
    materialize(root)
    print(json.dumps(environment(root)))
