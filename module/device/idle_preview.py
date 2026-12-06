"""Capture the display of an already connected device, without starting automation."""

import os
import sqlite3
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from time import monotonic

import anyio
import httpx2
import msgspec
import numpy as np
from alasio.base.image.impreview import image_preview
from alasio.config.table.scan import validate_config_name
from alasio.device.serialstr import SerialStr
from anyio.streams.buffered import BufferedByteReceiveStream
from PIL import Image

from module.exception import RequestHumanTakeover

CAPTURE_TIMEOUT = 2.0
MAX_SCREENSHOT_BYTES = 32 * 1024 * 1024
CAPTURE_ERRORS = (OSError, EOFError, ValueError, sqlite3.Error, httpx2.HTTPError, httpx2.InvalidURL,
                  anyio.IncompleteRead, anyio.BrokenResourceError, msgspec.DecodeError,
                  Image.DecompressionBombError, RequestHumanTakeover)


class _EmulatorTarget(msgspec.Struct):
    Serial: str = 'auto'


def _configured_serial(root, config_name, deadline):
    if validate_config_name(config_name):
        return None
    path = Path(root, 'config', f'{config_name}.db').resolve()
    # Opening a task configuration may migrate rows and save autodetected settings.
    # A preview only needs one field and must never create a missing profile.
    timeout = max(0, min(0.2, deadline - monotonic()))
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=timeout)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='config'").fetchone():
            return 'auto'
        row = db.execute('SELECT value FROM config WHERE task=? AND "group"=?',
                         ('Device', 'Emulator')).fetchone()
    serial = msgspec.msgpack.decode(row[0], type=_EmulatorTarget).Serial if row else 'auto'
    return SerialStr.revise_serial(serial)


def _online_target(serial, listing):
    entries = (line.partition('\t') for line in listing.decode().splitlines())
    online = {name for name, _, state in entries if state == 'device'}
    # MuMu 12 can advertise both its old 7555 alias and its instance port.
    mumu = [name for name in online if name.startswith('127.0.0.1:')
            and name[10:].isdigit() and 16384 <= int(name[10:]) <= 17408]
    if serial.startswith('wsa'):
        serial = '127.0.0.1:58526'
    elif serial.startswith(('bluestacks4-hyperv', 'bluestacks5-hyperv')):
        if os.name != 'nt':
            return None
        # These resolvers read the registry and BlueStacks' configuration only.
        from module.device.connection_attr import ConnectionAttr
        if serial.startswith('bluestacks4-hyperv'):
            serial = ConnectionAttr.find_bluestacks4_hyperv(serial)
        else:
            serial = ConnectionAttr.find_bluestacks5_hyperv(serial)
    if serial == 'auto':
        if len(online) == 2 and '127.0.0.1:7555' in online and len(mumu) == 1:
            return mumu[0]
        return next(iter(online)) if len(online) == 1 else None
    if serial == '127.0.0.1:7555' and len(mumu) == 1:
        return mumu[0]
    if serial in online:
        return serial
    if serial.startswith('127.0.0.1:') and serial[10:].isdigit():
        port = int(serial[10:])
        if 16384 <= port <= 17408:
            shifted = [name for name in mumu if abs(int(name[10:]) - port) <= 2]
            return shifted[0] if len(shifted) == 1 else None
    return next((alias for alias in SerialStr.get_serial_pair(serial) if alias in online), None)


async def _adb_read(port, commands, *, stream=False):
    # adbutils starts an ADB server on connection failure. The preview may
    # only use a running server, so speak its two read-only services directly.
    async with await anyio.connect_tcp('127.0.0.1', port) as socket:
        reader = BufferedByteReceiveStream(socket)
        for command in commands:
            raw = command.encode()
            await socket.send(f'{len(raw):04x}'.encode() + raw)
            if await reader.receive_exactly(4) != b'OKAY':
                raise OSError('ADB service unavailable')
        if not stream:
            size = int(await reader.receive_exactly(4), 16)
            return await reader.receive_exactly(size)
        return await _read_image(reader)


async def _read_image(stream):
    output = bytearray()
    async for chunk in stream:
        if len(output) + len(chunk) > MAX_SCREENSHOT_BYTES:
            raise ValueError('Preview image exceeds size limit')
        output.extend(chunk)
    return output


async def _device_request(serial, deadline, capture, expected_key):
    # The same deadline covers DNS, handshakes and slow/incomplete responses.
    with anyio.fail_after(max(0, deadline - monotonic())):
        if serial.startswith(('http://', 'https://')):
            url = httpx2.URL(serial.rstrip('/') + '/screenshot/0')
            if not url.host or url.query or url.fragment:
                return None
            # Account credentials are not part of a device's identity and
            # must not be exposed to framework diagnostics or other profiles.
            identity = url.copy_with(userinfo=b'')
            key = 'atx:' + sha256(str(identity).encode()).hexdigest()
            if not capture:
                return key
            if expected_key is not None and key != expected_key:
                return None
            auth = (url.username, url.password) if url.userinfo else None
            async with (
                httpx2.AsyncClient(trust_env=False, follow_redirects=False, auth=auth) as client,
                client.stream('GET', identity) as response,
            ):
                response.raise_for_status()
                return await _read_image(response.aiter_raw())
        try:
            port = int(os.environ.get('ANDROID_ADB_SERVER_PORT', '5037'))
        except ValueError:
            port = 5037
        if not 0 < port < 65536:
            return None
        listing = await _adb_read(port, ['host:devices'])
        target = _online_target(serial, listing)
        if target is None:
            return None
        port_alias, _ = SerialStr.get_serial_pair(target)
        key = 'adb:' + (port_alias or target)
        if not capture:
            return key
        if expected_key is not None and key != expected_key:
            return None
        return await _adb_read(port, [f'host:transport:{target}', 'exec:screencap -p'], stream=True)


def preview_device_key(root, config_name):
    """Resolve the currently selected device for arbitration across profiles."""
    deadline = monotonic() + CAPTURE_TIMEOUT
    try:
        serial = _configured_serial(root, config_name, deadline)
        if serial:
            return anyio.run(_device_request, serial, deadline, False, None, backend='trio')
    except CAPTURE_ERRORS:
        pass
    return None


def capture_idle_preview(root, config_name, expected_device_key=None):
    """Return an Alasio preview packet for this profile, or None when unavailable."""
    deadline = monotonic() + CAPTURE_TIMEOUT
    try:
        serial = _configured_serial(root, config_name, deadline)
        if not serial:
            return None
        # This synchronous hook runs in a backend worker thread.
        data = anyio.run(_device_request, serial, deadline, True, expected_device_key, backend='trio')
        if data:
            with Image.open(BytesIO(data), formats=['PNG', 'JPEG']) as screenshot:
                if min(screenshot.size) < 2 or screenshot.width * screenshot.height > 16_777_216:
                    return None
                packet = image_preview(np.asarray(screenshot.convert('RGB')))
            if _configured_serial(root, config_name, deadline) == serial and monotonic() <= deadline:
                return packet
    except CAPTURE_ERRORS:
        # An absent emulator, a locked profile or a partial frame is temporary.
        # The next requested frame retries from the current profile selection.
        return None
    return None
