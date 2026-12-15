"""Compare installed records with the independently reviewed wheel inventories."""
import base64
import csv
import hashlib
import io
import json
import re
from pathlib import Path

REFERENCE = '973978251ea8f36fc6fd0a97b036336e3b82822563e521d49fed604d99a09cd6'


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def inputs():
    data = json.loads(Path(__file__).with_name('alas_inputs.json').read_bytes())
    if digest(data) != REFERENCE:
        raise ValueError('Unrecognized offline inventory')
    return data


def generated(kind, data, archived):
    if kind == 'uv_cache.json':
        # Only the source timestamp varies. Do not accept arbitrary JSON values.
        if len(data) > 256:
            raise ValueError('Oversized cache marker')
        obj = json.loads(data)
        time = obj.get('timestamp') if isinstance(obj, dict) else None
        if (not isinstance(time, dict) or set(time) != {'secs_since_epoch', 'nanos_since_epoch'}
                or any(type(n) is not int or n < 0 for n in time.values())
                or time['nanos_since_epoch'] >= 10**9 or time['secs_since_epoch'] >= 10**11
                or obj != dict(timestamp=time, commit=None, tags=None, env={}, directories={})
                or json.dumps(obj, separators=(',', ':')).encode() != data):
            raise ValueError('Unexpected cache provenance')
    elif kind == 'wrapper':
        if archived or not data.startswith(b'MZ'):
            raise ValueError('Unexpected console wrapper')
    elif kind in ('INSTALLER', 'REQUESTED', 'uv_build.json'):
        if data != {'INSTALLER': b'uv', 'REQUESTED': b'', 'uv_build.json': b'{}'}[kind]:
            raise ValueError('Unexpected installer metadata')
    elif (archived or not data.startswith(b'#!') or b'\n' not in data or
          hashlib.sha256(data.partition(b'\n')[2]).hexdigest() != kind):
        raise ValueError('Unexpected rewritten script')


def verify(files, read, excluded, *, archived, bootstrap=True):
    """files maps site-relative path to (length, hex digest). No discovery by filename."""
    pinned = inputs()['distributions']
    expected = {key: row for key, row in pinned.items() if bootstrap or row['special']}
    records = {p[:-7] for p in files if p.count('/') == 1 and p.endswith('.dist-info/RECORD')}
    if records != expected.keys():
        raise ValueError('Unexpected or missing distribution')
    claimed = set()
    for md, row in expected.items():
        record = md + '/RECORD'
        special = row['special']
        fixed, seen = {}, set()
        if files[record][0] > 4_000_000:
            raise ValueError('Oversized installation record')
        for name, code, length in csv.reader(io.StringIO(read(record).decode('utf8')), strict=True):
            if name in seen or name in claimed:
                raise ValueError('Duplicate ownership')
            seen.add(name)
            claimed.add(name)
            included = not archived or not excluded('toolkit/Lib/site-packages/' + name)
            if included != (name in files):
                raise ValueError('Selection differs from installed record')
            kind = special.get(name)
            if name == record:
                if code or length:
                    raise ValueError('Invalid RECORD self entry')
                if not special:
                    fixed[name] = files[name]
                continue
            if not re.fullmatch('sha256=[a-zA-Z0-9_-]{43}', code) or not length.isdecimal():
                raise ValueError('Incomplete installed hash')
            pair = [int(length), base64.urlsafe_b64decode(code[7:] + '=').hex()]
            if (base64.urlsafe_b64encode(bytes.fromhex(pair[1])).decode().rstrip('=') != code[7:]
                    or str(pair[0]) != length):
                raise ValueError('Noncanonical installation record')
            if included and pair != list(files[name]):
                raise ValueError('Installed content changed')
            if kind is None:
                fixed[name] = pair
            elif included:
                if pair[0] > 2_000_000:
                    raise ValueError('Oversized generated entry')
                generated(kind, read(name), archived)
        selected = {p: v for p, v in fixed.items() if not excluded('toolkit/Lib/site-packages/' + p)}
        if (record not in seen or not special.keys() <= seen or digest(fixed) != row['all']
                or digest(selected) != row['selected']):
            raise ValueError('Distribution differs from reviewed wheel')
    if files.keys() - claimed:
        raise ValueError('Unowned installation file')
