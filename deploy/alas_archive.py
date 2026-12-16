"""Fail closed on non-portable ALAS release files, including binary contents."""

import argparse
import hashlib
import json
import os
import re
import stat
import struct
from pathlib import Path, PurePosixPath
from urllib.parse import unquote
from zipfile import ZipFile

if __package__:
    from . import alas_inventory
else:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import alas_inventory


BUNDLED = {
    'pip-23.0.1-py3-none-any.whl': '236bcb61156d76c4b8a05821b988c7b8c35bf0da28a4b614e8d6ab5212c25c6f',
    'setuptools-79.0.1-py3-none-any.whl': 'e147c0549f27767ba362f9da434eab9c5dc0045d5304feb602a0af001089fc51',
}
TRACE_DOCS = {
    'toolkit/git/ucrt64/share/doc/git-doc/technical/api-trace2.' + extension
    for extension in ('adoc', 'html')
}
EMPTY_MARKER = 'AES-alas/toolkit/Lib/site-packages/scipy-1.10.1-cp310-cp310-win_amd64.whl'
SITE = 'AES-alas/toolkit/Lib/site-packages/'
# pip 23.0.1, vendored distlib 0.3.6 from the pinned ensurepip wheel.
LAUNCHERS = {SITE + 'pip/_vendor/distlib/' + key + '.exe': digest for key, digest in {
    't32': '6b4195e640a85ac32eb6f9628822a622057df1e459df7c17a12f97aeabc9415b',
    't64': '81a618f21cb87db9076134e70388b6e9cb7c2106739011b6a51772d22cae06b7',
    't64-arm': 'ebc4c06b7d95e74e315419ee7e88e1d0f71e9e9477538c00a93a9ff8c66a6cfc',
    'w32': '47872cc77f8e18cf642f868f23340a468e537e64521d9a3a416c8b84384d064b',
    'w64': '7a319ffaba23a017d7b1e18ba726ba6c54c53d6446db55f92af53c279894f8ad',
    'w64-arm': 'c5dc9884a8f458371550e09bd396e5418bf375820a31b9899f6499bf391c7b2e',
}.items()}
LAUNCHER_KEYS = {name.casefold() for name in LAUNCHERS}


def excluded(relative, alas=True):
    name = relative.replace('\\', '/').casefold()
    parts = PurePosixPath(name).parts
    if alas and (name in TRACE_DOCS or any(name == 'toolkit/lib/ensurepip/_bundled/' + key for key in BUNDLED)):
        return True
    if '__pycache__' in parts or name.endswith(('.pyc', '.pyo')):
        return True
    # Console wrappers refer to staging interpreters. Keep python -m pip,
    # vendor launcher templates, native modules, adb, Git, uv and OCR models.
    if name.startswith(('toolkit/scripts/', 'toolkit/lib/site-packages/bin/')):
        return True
    return (name.startswith('toolkit/lib/') and
            (bool({'test', 'tests', 'selftest', 'idle_test'} & set(parts[:-1])) or
             name.endswith(('/onnxruntime_test.py', '/bert_perf_test.py', '/annotated_types/test_cases.py'))))


def reject_name(name):
    normal = name.casefold()
    if (normal == SITE[:-1].casefold() or
            normal.startswith(SITE.casefold()) and not name.startswith(SITE)):
        raise ValueError('Noncanonical installation root')
    parts = normal.split('/')
    if (not name.startswith('AES-alas/') or '\\' in name or ':' in name or
            any(not item or item in ('.', '..') or item.endswith((' ', '.')) for item in parts) or
            any(item in ('.git', '.git-home', 'git-home', 'screenshots', 'desktop-data', 'logs', '.env')
                or item.startswith('.env.') for item in parts) or
            normal.endswith(('.db', '.sqlite', '.sqlite3', '.log', '.key', '.pfx', '.p12')) or
            normal.startswith('aes-alas/config/') and normal != 'aes-alas/config/template.json' or
            normal.startswith('aes-alas/toolkit/lib/site-packages/') and '.lock' in parts or
            normal.endswith('.whl') and name != EMPTY_MARKER or
            excluded(name.split('/', 1)[1])):
        raise ValueError('Disallowed archive entry')


# Fixed third-party examples, format strings and binary coincidences reviewed
# against the pinned inputs. Neither filenames alone nor hashes alone suffice.
# Path checks still apply to every file. New signatures require fresh review.
VENDOR = {
    'AES-alas/desktop/locales/nb.pak':
        'd565c6c95dad89d3f2b7210de4ec3fc437633de4dcfc994fde0704b92bb53ff8',
    'AES-alas/toolkit/Git/ucrt64/bin/git-credential-manager.exe':
        '755a236781824ad273be325762f83319a608dee9f7d443b91c8253f10481de73',
    'AES-alas/toolkit/Git/ucrt64/bin/libssh2-1.dll':
        '8830effd69f3e758ab992e7139495454e44a70720144578acc7f0e16020bec5b',
    'AES-alas/toolkit/Git/ucrt64/bin/libunistring-5.dll':
        'dfa746de2174d9471be54dd64c8ac478f981abf434d3c95c0e6b500ef78e63e7',
    'AES-alas/toolkit/Git/ucrt64/libexec/git-core/libssh2-1.dll':
        '8830effd69f3e758ab992e7139495454e44a70720144578acc7f0e16020bec5b',
    'AES-alas/toolkit/Git/ucrt64/libexec/git-core/libunistring-5.dll':
        'dfa746de2174d9471be54dd64c8ac478f981abf434d3c95c0e6b500ef78e63e7',
    'AES-alas/toolkit/Git/ucrt64/share/doc/git-doc/howto/setup-git-server-over-http.adoc':
        'eb9e47b73ed52ffaedad720f42c8aae7b3916d1df513a514ac73ed34b036cacf',
    'AES-alas/toolkit/Git/ucrt64/share/doc/git-doc/howto/setup-git-server-over-http.html':
        'ac156782064d88fd6965f47579dae0751d09824cd84aa6b9cfc6542eccdc682c',
    'AES-alas/toolkit/Git/usr/bin/msys-gnutls-30.dll':
        'ff7133ca13723511853a483dfb54cbff060b94c77fa2499ec68659323835aeb7',
    'AES-alas/toolkit/Git/usr/bin/msys-unistring-5.dll':
        '85b07305faaaa54314553c36071c1c1cd7f27c29ee6a83bc47bda4955db53806',
    'AES-alas/toolkit/Git/usr/bin/ssh-add.exe':
        '2611c4ab53b81dcd9cab653258da44c1eea25bb0354b7be63cc19e187fd31244',
    'AES-alas/toolkit/Git/usr/bin/ssh-agent.exe':
        '835d50c9b1ed0d6345081394a13ba02a47b024ad348f476662bc98c9b5e16e46',
    'AES-alas/toolkit/Git/usr/bin/ssh-keygen.exe':
        'b4f37bdf770156ac4aff3fd5b940e97d282074a392b0e79871e5258fbc66b9a6',
    'AES-alas/toolkit/Git/usr/bin/ssh-keyscan.exe':
        '0c6ab26ab2ad7ca63c948bfb36fbff955f274c3d2a368c14a2b3abcee13080ec',
    'AES-alas/toolkit/Git/usr/bin/ssh.exe':
        '820074025806692b298a46ed34dab02f92d925a12726ee7dc5ce0b31907bfe5f',
    'AES-alas/toolkit/Git/usr/lib/ssh/ssh-keysign.exe':
        'a8c7d75ec31932fb235f70b04ddc366154d8797407a96e657c8125a1d501c013',
    'AES-alas/toolkit/Git/usr/lib/ssh/ssh-pkcs11-helper.exe':
        '83b66ac2f2124dbc24861148f979082015652a689aba913f14849e1222f71d74',
    'AES-alas/toolkit/Git/usr/lib/ssh/ssh-sk-helper.exe':
        '66b87fcb333cb8ecf7fcbcb56a46d74b8b7be4da1f066d2a0292d7f5ff82d85d',
    'AES-alas/toolkit/Git/usr/share/misc/magic.mgc':
        '2890a88db4288586bb290e0f1a5ae68c9421b4c80ede526e1bd0b1e2d6542795',
    'AES-alas/toolkit/Git/usr/share/perl5/vendor_perl/LWP/Protocol/http.pm':
        '180b41362fa89fb96d0f14a93debf1b13ed7fc2eee3d97576df8dfd124bc1f05',
    'AES-alas/toolkit/Git/usr/share/vim/vim92/syntax/sshconfig.vim':
        '05240db39aef6612d34c245643104d74945df2daa6a23a991d32e956ebd0baf2',
    'AES-alas/toolkit/Git/usr/share/vim/vim92/syntax/sshdconfig.vim':
        'c796e0f8b5c21ce477745499acf8344b9c768fc913603e62261e6bc16091f72f',
    'AES-alas/toolkit/Lib/site-packages/pip/_vendor/urllib3/util/url.py':
        '1cb08b10ab7c0fe40c8a84cd6e77994b31931b25249ece30fe54893f55331361',
    'AES-alas/toolkit/Lib/site-packages/psutil/_pslinux.py':
        '020bc3b48e86aec5690147ad2e9a3173916eb59c083a39b4679fc3d55ccc778e',
    'AES-alas/toolkit/Lib/site-packages/setuptools/_vendor/packaging/licenses/_spdx.py':
        'a009b5ced3c5c25b2608a7bb94002cbff38839f4b57160eef5b34191ebbeda7b',
    'AES-alas/toolkit/Lib/site-packages/uiautomator2/ext-archived/aircv/README.md':
        'e224101f40284452380940ef12150b32a69d13f4e5c03ea0fd189d1eea57eaa1',
    'AES-alas/toolkit/Lib/site-packages/urllib3/util/url.py':
        '59187e4cc617a2c9a0a7c9bc953e07e6ca681f0e7252395c3027d4e77024a00b',
    'AES-alas/toolkit/uv.exe':
        'e7dda63e9ff3a853ccc9fab500cd76ee5d1d9b33565ffc51f0d29561c23e3be3',
}
SECRET = re.compile(rb'-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----'
                    rb'|gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[A-Z0-9]{16}'
                    rb'|sk-[A-Za-z0-9_-]{24,}|https?://[A-Za-z0-9._-]+:[\w!%+./_-]{8,}@')
PROFILE = re.compile(rb'(?:[a-z]:/+|//[^/\x00\r\n]{1,80}/+)(?:users|documents and settings)/+[^/:\x00\r\n]{1,100}/'
                     rb'|/(?:home|users)/[^/\x00\r\n]{1,100}/(?:\.|orca/|workspaces/|appdata/)'
                     rb'|/artifacts/build-[a-z0-9_-]+/aes-alas/|[a-z]:/+build/+aes-alas/+')
CHUNK = 1024 * 1024
BUILD_PATH = re.compile(
    rb'[a-z]:/+(?:[^/\r\n]{1,100}/+){0,12}(?:aes\d+[a-z]\d+|\.cache-alas|wheel-stage|'
    rb'build-[a-z0-9_-]+|aes-alas-v001-release|autoepicseven-global-cn-update)(?:/|$)'
    rb'|/(?:artifacts/build-[a-z0-9_-]+|\.cache-alas|wheel-stage)/'
)
# The producer can be on a different volume. Do not infer its root from
# untrusted ZIP metadata, the upload checkout, or the reviewer's home.
JOB_ROOT = re.compile(rb'[a-z]:/+build/+aes-alas(?:/+|$)')
REFERENCE = '90417a546227011b7b4f92fa672281f1f5b2bc2a9912256c0e90b66684fec639'


def reviewed_paths():
    # This file belongs to the reviewed checkout, never to the incoming ZIP.
    data = json.loads(Path(__file__).with_name('alas_paths.json').read_bytes())
    encoded = json.dumps(data, sort_keys=True, separators=(',', ':')).encode()
    if hashlib.sha256(encoded).hexdigest() != REFERENCE:
        raise ValueError('Unknown distribution reference')
    for row in data['entries'].values():
        if not data['origins'].get(row['archive']):
            raise ValueError('Unbound upstream distribution')
    return data


def example_references():
    # Frozen source examples and assets plus the independently reproduced
    # renderer archive. Never infer approval from the release under test.
    data = json.loads(Path(__file__).with_name('alas_examples.json').read_bytes())
    if alas_inventory.digest(data) != 'fa1b6eb528e16bc769d1d09a330955942696d3d7d64f0fd55a3d99705b35877e':
        raise ValueError('Unknown source examples')
    return data


def has_secret(data):
    if SECRET.search(data):
        return True
    # Preserve string boundaries. Stripping arbitrary binary NULs produces
    # false positives by joining unrelated tokens.
    if b'\0' in data:
        for match in SECRET.finditer(data.replace(b'\0', b'')):
            token = match[0].decode('ascii')
            if any(token.encode(enc) in data for enc in ('utf-16le', 'utf-16be')):
                return True
    return False


def normalized(data):
    return (data.lower().replace(b'\\', b'/').replace(b'%5c', b'/')
            .replace(b'%2f', b'/').replace(b'%3a', b':').replace(b'%20', b' '))


def profile_marks(data):
    """Map normalized matches to byte intervals without guessing the encoding."""
    raw = data.lower().replace(b'\\', b'/')
    buf = normalized(raw.replace(b'\0', b''))
    if not PROFILE.search(buf):
        return []
    marks = []
    # Binary strings can be unaligned. Preserve the exact original span,
    # including internal NULs, even across scanner block boundaries.
    cursor = previous = 0

    def advance(count):
        nonlocal cursor
        for _ in range(count):
            while raw[cursor] == 0:
                cursor += 1
            if raw[cursor] == 37:
                probe = cursor + 1
                for _ in range(2):
                    while probe < len(raw) and raw[probe] == 0:
                        probe += 1
                    probe += 1
                if raw[cursor:probe].replace(b'\0', b'') in (b'%5c', b'%2f', b'%3a', b'%20'):
                    cursor = probe - 1
            cursor += 1

    for match in PROFILE.finditer(buf):
        advance(match.start() - previous)
        while raw[cursor] == 0:
            cursor += 1
        start = cursor
        advance(len(match[0]))
        previous = match.end()
        marks.append([start, cursor - start, hashlib.sha256(data[start:cursor]).hexdigest()])
    return marks


def compare_member(data, row):
    if hashlib.sha256(data).hexdigest() != row['sha256'] or profile_marks(data) != row['hits']:
        raise ValueError('Changed upstream member or path positions')


def check_sources(wheels, originals, portable, lock):
    """Require the original inputs, not a provenance file supplied by the build."""
    for digest, url in reviewed_paths()['origins'].items():
        filename = unquote(url.rsplit('/', 1)[1])
        if filename.endswith('.7z.exe'):
            root = portable
        elif filename.endswith('.tar.gz') or filename.startswith('uv-'):
            root = originals
        else:
            root = wheels
            if not any(url in line and 'sha256:' + digest in line for line in lock.splitlines()):
                raise ValueError('Distribution not in runtime lock')
        if not root or not Path(root).is_absolute():
            raise ValueError('Missing original distribution root')
        path = Path(root) / filename
        if path.resolve() != path or not stat.S_ISREG(path.lstat().st_mode):
            raise ValueError('Invalid distribution source')
        h = hashlib.sha256()
        with path.open('rb') as file:
            for block in iter(lambda: file.read(CHUNK), b''):
                h.update(block)
        if h.hexdigest() != digest:
            raise ValueError('Wrong source distribution')


NOTICE_ROOT = 'AES-alas/toolkit/notices/'
NOTICES = {
    NOTICE_ROOT + 'webapp-LICENSE.txt':
        ('webapp/LICENSE', 'ac76bfd52440815cb3e8ec5ea00f1f9b82c9b404219814f2f05c3fe44a9446c5'),
    NOTICE_ROOT + 'distlib-launcher.txt':
        ('deploy/alas_notices/distlib-launcher.txt', 'c93bfb92300329876463990117fc1649b3295bd0bc00b081e82716ba9b0dd7e6'),
    NOTICE_ROOT + 'distlib-LICENSE.txt':
        ('deploy/alas_notices/distlib-LICENSE.txt', '808e10c8a6ab8deb149ff9b3fb19f447a808094606d712a9ca57fead3552599d'),
    NOTICE_ROOT + 'README.txt':
        ('deploy/alas_notices/README.txt', 'a0b7d799bcb57f9b6e7776c8b7af52b37f5bf1c6c62985180b9e897b1144a3e0'),
}


def write_notices(root, bundle):
    # These belong to the installed runtime, outside the sparse script update.
    folder = bundle / 'toolkit/notices'
    folder.mkdir()
    for name, (source, expected) in NOTICES.items():
        data = (root / source).read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError('Changed distribution notice source')
        with (folder / Path(name).name).open('xb') as stream:
            stream.write(data)


def check_inputs(bundle, roots=()):
    """Check every selected member before writing, including the required originals."""
    check = ContentCheck((*roots, bundle.parent, bundle.parent.parent))
    required = check.reviewed.keys() | check.drives.keys() | check.examples.keys() | LAUNCHERS.keys() | NOTICES.keys()
    for path in sorted(bundle.rglob('*')):
        relative = path.relative_to(bundle).as_posix()
        if not path.is_file() or excluded(relative):
            continue
        name = 'AES-alas/' + relative
        info = path.lstat()
        if (not stat.S_ISREG(info.st_mode) or
                getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or
                not path.resolve().is_relative_to(bundle.resolve())):
            raise ValueError('Unsafe reference member')
        check.metadata(name.encode())
        with path.open('rb') as source:
            check.member(name, source)
        required.discard(name)
    if required:
        raise ValueError('Missing required release member')


def check_launcher(name, data):
    if hashlib.sha256(data).hexdigest() != LAUNCHERS.get(name):
        raise ValueError('Unverified installation template')


def check_runtime(exact, reviewed):
    required = set(reviewed) | NOTICES.keys() | example_references().keys() | LAUNCHERS.keys() | drive_references(reviewed_paths()['origins']).keys() | {
        SITE + 'pip/__main__.py', SITE + 'pip-23.0.1.dist-info/LICENSE.txt',
        SITE + 'setuptools-79.0.1.dist-info/licenses/LICENSE',
    }
    if not required <= exact:
        raise ValueError('Incomplete portable dependencies')


DRIVE_REFERENCE = 'c581f0e9e65ba24524ea40a06a14039c1ad36554caaf0d6f1da0b72d136f6348'
SCHEME = re.compile(rb'(?<![a-z0-9_])(?:https?|ftp|wss?)\Z')
URL_START = re.compile(rb'(?<![a-z0-9_])(?:https?|ftp|wss?)://')
# Two fixed source directory labels in the upstream PortableGit compiler.
# This check is additional to the name, origin, whole-file and marks checks.
GIT_BUILD_LABELS = {
    'AES-alas/toolkit/Git/ucrt64/' + path: digest
    for paths, digest in (
        (('bin/curl.exe', 'bin/libcurl-4.dll', 'libexec/git-core/libcurl-4.dll'),
         '4a1319c7be2bc37ee9f33e842171eab2bb8b158ad14153bc84f0242f8f8a1049'),
        (('bin/libcurl-openssl-4.dll', 'libexec/git-core/libcurl-openssl-4.dll'),
         '37677f622a51e15a1e51f0f1eb2357d9ca02bf575f66ec096e7606fddd6fbeab'),
    ) for path in paths
}


def drive_references(origins):
    # Exact file, upstream archive, count and ordered context digest. Never
    # derive these from the submitted bundle or a manifest supplied with it.
    data = json.loads(Path(__file__).with_name('alas_drive.json').read_bytes())
    if alas_inventory.digest(data) != DRIVE_REFERENCE:
        raise ValueError('Unknown drive reference')
    sources = {row['sha256'] for row in alas_inventory.inputs()['flat'].values()}
    sources.update(origins)
    # The same Electron distribution occurs twice in the independently
    # locked frontend store. The generated executable is not an original.
    sources.add('bcca3b79159a78ce03773bbb7751aa321b0eea32d22d7597f4cdd21d5e4ab7e7')
    if any(row[1] not in sources for row in data.values()):
        raise ValueError('Unbound drive reference')
    return data


def drive_marks(buf, base):
    # Do not infer a word boundary from the preceding byte. A drive can follow
    # arbitrary binary data. Skip only the scheme itself, never the URL body.
    if b':/' not in buf:
        return
    for match in re.finditer(b':/', buf):
        i = match.start() - 1
        if i < 0 or not 97 <= buf[i] <= 122:
            continue
        prefix = buf[max(0, i - 22):i + 1]
        rest = buf[i + 2:i + 140]
        if rest.startswith(b'//') and SCHEME.search(prefix):
            continue
        yield [base, i, hashlib.sha256(prefix + rest).hexdigest()]


def user_profile():
    """The isolated build sets HOME and USERPROFILE to a temporary directory."""
    if os.name != 'nt':
        import pwd
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    import ctypes
    from ctypes import wintypes
    lookup = ctypes.WinDLL('shell32').SHGetFolderPathW
    lookup.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR)
    lookup.restype = ctypes.c_long
    profile = ctypes.create_unicode_buffer(260)
    # CSIDL_PROFILE, current token. Never log account details.
    if lookup(None, 0x28, None, 0, profile) != 0 or not Path(profile.value).is_absolute():
        raise ValueError('Cannot determine user profile')
    return Path(profile.value)


def path_markers(roots):
    profile = user_profile()
    accounts = {profile.name}
    if os.name == 'nt':
        accounts.add(os.getlogin())
    # Match directory components even without a volume or in a relative ZIP name.
    paths = {f'{folder}/{account}' for account in accounts if account
             for folder in ('users', 'home', 'documents and settings')}
    for root in (*roots, profile, Path.home(), Path(__file__).resolve().parents[1]):
        path = Path(root).absolute()
        for candidate in (path, path.resolve()):
            if candidate != candidate.parent:
                paths.add(candidate.as_posix())
    markers = set()
    for path in paths:
        # Match the same encodings used by inspect(), including wide non-ASCII names.
        for spelling in {path, path.lower(), path.upper()}:
            for encoding in ('utf-8', 'utf-16le', 'utf-16be'):
                marker = normalized(spelling.encode(encoding).replace(b'\0', b''))
                markers.add(re.sub(rb'/{2,}', b'/', marker))
    return markers


class ContentCheck:
    """One reader for loose release inputs and both archive validation paths."""

    def __init__(self, roots=()):
        references = reviewed_paths()
        self.reviewed = references['entries']
        self.drives = drive_references(references['origins'])
        self.bound = {r['sha256'] for r in self.reviewed.values()} | {r[0] for r in self.drives.values()}
        self.examples = example_references()
        self.bound.update(self.examples.values())
        self.markers = path_markers(roots)

    def inspect(self, data, pinned=False, base=0, label=None):
        buf = normalized(data.replace(b'\0', b''))
        flat = URL_START.sub(b'://', buf).replace(b'//', b'/') if b'://' in buf else buf.replace(b'//', b'/')
        paths = re.sub(rb'/{2,}', b'/', flat) if b'//' in flat else flat
        if any(marker in paths for marker in self.markers) or b':/' in buf and JOB_ROOT.search(buf):
            raise ValueError('Embedded workstation path')
        if any(part in flat for part in (b':/', b'/artifacts/', b'/.cache-alas/', b'/wheel-stage/')):
            for match in BUILD_PATH.finditer(flat):
                if not label or hashlib.sha256(match[0]).hexdigest() != label:
                    raise ValueError('Embedded workstation path')
        if pinned:
            return []
        marks = list(drive_marks(buf, base))
        patterns = (b'users/', b'/home/', b'build', b'documents and settings')
        if any(part in buf for part in patterns) and PROFILE.search(buf):
            raise ValueError('Embedded workstation path' if marks else 'Embedded user or staging directory')
        return marks

    def metadata(self, data):
        if has_secret(data):
            raise ValueError('Credential in archive metadata')
        if self.inspect(data):
            raise ValueError('Embedded workstation path')

    def member(self, name, source):
        reject_name(name)
        row = self.reviewed.get(name)
        expected = self.drives.get(name)
        public_client = name == 'AES-alas/deploy/Windows/git.py'
        template = name.casefold() in LAUNCHER_KEYS
        vendor_binary = (name.startswith(('AES-alas/toolkit/', 'AES-alas/desktop/'))
                         and name.endswith(('.exe', '.dll', '.pyd', '.pak', '.bin', '.onnx', '.dat', '.so')))
        digest = hashlib.sha256()
        content = bytearray()
        marks = []
        size = 0
        tail = b''
        zip_header = wheel_record = suspect = False
        while chunk := source.read(CHUNK):
            digest.update(chunk)
            data = tail + chunk
            zip_header |= b'PK\x03\x04' in data
            wheel_record |= b'.dist-info/WHEEL' in data or b'.dist-info/RECORD' in data
            label = GIT_BUILD_LABELS.get(name) if expected else None
            marks.extend(self.inspect(data, row is not None or template, size - len(tail), label))
            size += len(chunk)
            if row:
                if size > 40 * CHUNK:
                    raise ValueError('Invalid reference member size')
                content.extend(chunk)
            suspect |= has_secret(data)
            tail = data[-8192:]
        value = digest.hexdigest()
        if name.casefold().startswith(NOTICE_ROOT.casefold()):
            if name not in NOTICES or value != NOTICES[name][1]:
                raise ValueError('Unexpected or changed distribution notice')
        elif value in {expected for _, expected in NOTICES.values()}:
            raise ValueError('Misplaced distribution notice')
        if public_client and value != '473824a092b52b89a4ebf471258981446975809dc2ff6001d5c58c180a743ee1':
            raise ValueError('Changed public update client')
        if template:
            if value != LAUNCHERS.get(name):
                raise ValueError('Unverified installation template')
        elif value in LAUNCHERS.values():
            raise ValueError('Moved installation template')
        if name == EMPTY_MARKER and size:
            raise ValueError('Unexpected nested wheel')
        if value in BUNDLED.values():
            raise ValueError('Embedded bootstrap archive')
        if zip_header and wheel_record and not row:
            raise ValueError('Disguised embedded distribution')
        if row:
            compare_member(bytes(content), row)
        elif expected:
            if (value != expected[0] or len(marks) != expected[2] or
                    alas_inventory.digest(marks) != expected[3]):
                raise ValueError('Changed drive reference or positions')
        elif name in self.examples:
            if self.examples[name] != value:
                raise ValueError('Changed source example')
        elif value in self.bound:
            raise ValueError('Moved upstream member')
        elif marks and not vendor_binary:
            raise ValueError('Embedded workstation path')
        if suspect and VENDOR.get(name) != value:
            raise ValueError('Unreviewed credential pattern')
        return [size, value]


def validate(path, roots=(), commit=None):
    check = ContentCheck((*roots, Path(path).resolve().parent))
    reviewed = check.reviewed
    names = set()
    exact = set()
    installed = {}
    with ZipFile(path) as archive, Path(path).open('rb') as raw:
        # Our writer does not emit comments, extra fields, data descriptors,
        # directory records, prepended or trailing data. Reject them on intake.
        if archive.comment or not archive.filelist:
            raise ValueError('Unexpected ZIP metadata')
        offset = 0
        for entry in archive.infolist():
            name = entry.filename
            reject_name(name)
            if (entry.header_offset != offset or name.casefold() in names or entry.orig_filename != name or
                    entry.extra or entry.comment or entry.flag_bits & ~0x800 or
                    stat.S_ISLNK(entry.external_attr >> 16)):
                raise ValueError('Ambiguous ZIP metadata')
            names.add(name.casefold())
            exact.add(name)
            raw.seek(offset)
            header = raw.read(30)
            nlen, extra = struct.unpack_from('<HH', header, 26)
            if (extra or struct.unpack_from('<HH', header, 6) != (entry.flag_bits, entry.compress_type)
                    or struct.unpack_from('<III', header, 14) != (entry.CRC, entry.compress_size, entry.file_size)):
                raise ValueError('Unexpected local ZIP metadata')
            check.metadata(raw.read(nlen))
            offset = raw.tell() + entry.compress_size
            with archive.open(entry) as source:
                pair = check.member(name, source)
            if pair[0] != entry.file_size:
                raise ValueError('Wrong member size')
            if name.startswith(SITE):
                installed[name[len(SITE):]] = pair
        if offset != archive.start_dir:
            raise ValueError('Unexpected archive layout')
        raw.seek(offset)
        directory = raw.read()
        # Names are independently inspected above. Scan metadata for local
        # paths too, even when it is not part of a member's content.
        check.metadata(directory)
        if (len(directory) != 22 + sum(46 + len(x.filename.encode('utf-8')) for x in archive.infolist())
                or directory[-22:-18] != b'PK\x05\x06'):
            raise ValueError('Unexpected central directory')
        if commit is not None:
            for item in ('AutoEpicSeven.cmd', 'desktop/AES-alas.exe', 'toolkit/python.exe',
                         'toolkit/Git/cmd/git.exe', 'toolkit/portable.pack', 'deploy/Windows/desktop_service.py'):
                if not archive.getinfo('AES-alas/' + item).file_size:
                    raise ValueError('Missing portable runtime file')
            seed = json.loads(archive.read('AES-alas/toolkit/portable.json'))
            if seed['commit'] != commit or seed['branch'] != 'release/alas':
                raise ValueError('Portable update seed does not match release')
            check_runtime(exact, reviewed)
            alas_inventory.verify(installed, lambda key: archive.read(SITE + key), excluded, archived=True)
    print(f'Validated {len(names)} ALAS entries and their contents')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    parser.add_argument('commit')
    args = parser.parse_args()
    validate(args.archive, commit=args.commit)
