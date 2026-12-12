"""Validate the files users will download, including the differential map."""
import base64
import gzip
import hashlib
import json
import sys
from pathlib import Path

import yaml

out = Path(sys.argv[1])
meta = yaml.safe_load((out / 'aes-installed.yml').read_bytes())
name = f'AutoEpicSeven-{meta["version"]}-x64-setup.exe'
exe = out / name
entry, = meta['files']
assert entry['url'] == name == meta['path']
assert exe.stat().st_size == entry['size'] > 0
digest = hashlib.sha512()
with exe.open('rb') as stream:
    assert stream.read(2) == b'MZ'
    stream.seek(0)
    for chunk in iter(lambda: stream.read(1 << 20), b''):
        digest.update(chunk)
assert base64.b64encode(digest.digest()).decode() == entry['sha512'] == meta['sha512']
with gzip.open(out / (name + '.blockmap')) as stream:
    bm = json.load(stream)
assert bm['version'] == '2' and bm['files']
end = 0
for part in bm['files']:
    assert part['offset'] == end and len(part['sizes']) == len(part['checksums']) > 0
    assert all(size > 0 for size in part['sizes'])
    end += sum(part['sizes'])
assert end == exe.stat().st_size
print(f'Installer, SHA-512 and block map verified: {exe}')
