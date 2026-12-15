"""Fail closed on non-portable ALAS release files, including binary contents."""

import argparse
import hashlib
import json
import re
import stat
import struct
from pathlib import Path, PurePosixPath
from zipfile import ZipFile


def excluded(relative):
    name = relative.replace('\\', '/').casefold()
    parts = PurePosixPath(name).parts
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
    parts = normal.split('/')
    if (not name.startswith('AES-alas/') or '\\' in name or ':' in name or
            any(not item or item in ('.', '..') or item.endswith((' ', '.')) for item in parts) or
            any(item in ('.git', '.git-home', 'git-home', 'screenshots', 'desktop-data', 'logs', '.env')
                or item.startswith('.env.') for item in parts) or
            normal.endswith(('.db', '.sqlite', '.sqlite3', '.log', '.key', '.pfx', '.p12')) or
            normal.startswith('aes-alas/config/') and normal != 'aes-alas/config/template.json' or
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


def normalized(data):
    return data.lower().replace(b'\\', b'/').replace(b'%5c', b'/').replace(b'%2f', b'/')


def validate(path, roots=(), commit=None):
    markers = set()
    for root in (*roots, Path.home(), Path(path).resolve().parent):
        root = Path(root).resolve()
        if root != root.parent:
            for encoding in ('utf-8', 'utf-16le', 'utf-16be'):
                markers.add(normalized(str(root).encode(encoding)).replace(b'\0', b''))

    def inspect(data):
        buf = normalized(data.replace(b'\0', b''))
        flat = buf.replace(b'//', b'/')
        if any(marker in flat for marker in markers):
            raise ValueError('Embedded workstation path')
        # NUL removal covers UTF-16 LE/BE, including unaligned binary strings.
        patterns = (b'users/', b'/home/', b'build', b'documents and settings')
        if any(part in buf for part in patterns) and PROFILE.search(buf):
            raise ValueError('Embedded user or staging directory')

    names = set()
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
            raw.seek(offset)
            header = raw.read(30)
            nlen, extra = struct.unpack_from('<HH', header, 26)
            if (extra or struct.unpack_from('<HH', header, 6) != (entry.flag_bits, entry.compress_type)
                    or struct.unpack_from('<III', header, 14) != (entry.CRC, entry.compress_size, entry.file_size)):
                raise ValueError('Unexpected local ZIP metadata')
            inspect(raw.read(nlen))
            offset = raw.tell() + entry.compress_size
            digest = hashlib.sha256()
            suspect = False
            tail = b''
            with archive.open(entry) as source:
                while chunk := source.read(CHUNK):
                    digest.update(chunk)
                    data = tail + chunk
                    inspect(data)
                    suspect |= bool(SECRET.search(data))
                    tail = data[-8192:]
            if suspect and VENDOR.get(name) != digest.hexdigest():
                raise ValueError('Unreviewed credential pattern')
        if offset != archive.start_dir:
            raise ValueError('Unexpected archive layout')
        raw.seek(offset)
        directory = raw.read()
        # Names are independently inspected above. Scan metadata for local
        # paths too, even when it is not part of a member's content.
        inspect(directory)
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
    print(f'Validated {len(names)} ALAS entries and their contents')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('archive', type=Path)
    parser.add_argument('commit')
    args = parser.parse_args()
    validate(args.archive, commit=args.commit)
