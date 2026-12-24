import argparse
import os
from io import BytesIO

import numpy as np
from PIL import Image

DEFAULT_FRAME_RATE = 30

SCREENSHOT_METHODS = {
    'auto': 'auto',
    'adb': 'ADB',
    'adbnc': 'ADB_nc',
    'adb_nc': 'ADB_nc',
    'uiautomator': 'uiautomator2',
    'uiautomator2': 'uiautomator2',
    'ascreencap': 'aScreenCap',
    'ascreencap_nc': 'aScreenCap_nc',
    'droidcast': 'DroidCast',
    'droidcast_raw': 'DroidCast_raw',
    'scrcpy': 'scrcpy',
    'nemu': 'nemu_ipc',
    'nemu_ipc': 'nemu_ipc',
    'ldopengl': 'ldopengl',
}

CONTROL_METHODS = {
    'adb': 'ADB',
    'uiautomator': 'uiautomator2',
    'uiautomator2': 'uiautomator2',
    'minitouch': 'minitouch',
    'maatouch': 'MaaTouch',
    'scrcpy': 'scrcpy',
    'nemu': 'nemu_ipc',
    'nemu_ipc': 'nemu_ipc',
    'hermit': 'Hermit',
}


def parse_frame_rate(value):
    """Validate a positive whole-number capture rate before connecting."""
    try:
        frame_rate = int(str(value))
    except (TypeError, ValueError) as exc:
        raise argparse.ArgumentTypeError('帧率必须是正整数') from exc
    if frame_rate <= 0:
        raise argparse.ArgumentTypeError('帧率必须是正整数')
    return frame_rate


def _normalize_method(value, methods, option_name):
    key = str(value or '').strip().lower()
    try:
        return methods[key]
    except KeyError as exc:
        choices = ', '.join(sorted(methods))
        raise argparse.ArgumentTypeError(
            f'{option_name} must be one of: {choices}'
        ) from exc


def parse_screenshot_method(value):
    return _normalize_method(value, SCREENSHOT_METHODS, '截图方式')


def parse_control_method(value):
    return _normalize_method(value, CONTROL_METHODS, '操控方式')


def handle_sensitive_info(image: np.ndarray, copy=True) -> np.ndarray:
    """Return a writable screenshot copy.

    Internal raw pixels only. Asset generation and scene recognition need
    the original pixels. Public previews and exports use sensitive_info.redact.
    """
    if copy:
        image = image.copy()
    return image


def encode_export(image, *, compress_level=6):
    """Validate the exact, metadata-free RGB payload before writing any bytes."""
    encoded = BytesIO()
    Image.fromarray(image).save(encoded, format="PNG", compress_level=compress_level)
    data = encoded.getvalue()
    if not data.endswith(b"\x00\x00\x00\x00IEND\xaeB\x60\x82"):
        raise OSError("incomplete_png")
    with Image.open(BytesIO(data)) as check:
        if check.format != "PNG" or check.mode != "RGB" or check.size != image.shape[1::-1]:
            raise OSError("encoding_mismatch")
        check.verify()
    # Reject extra data, including text chunks after IDAT. Matching
    # decoded pixels alone would not rule out out-of-band disclosure.
    offset = 8
    while offset < len(data):
        kind = data[offset + 4:offset + 8]
        if kind not in (b"IHDR", b"IDAT", b"IEND"):
            raise OSError("unexpected_png_chunk")
        offset += 12 + int.from_bytes(data[offset:offset + 4], "big")
        if kind == b"IEND":
            break
    if offset != len(data):
        raise OSError("unexpected_png_data")
    with Image.open(BytesIO(data)) as check:
        if not np.array_equal(np.asarray(check), image):
            raise OSError("encoding_mismatch")
    return data


def publish_export(target, staged, data, *, replace=False):
    """Publish verified bytes only. Never clean up another writer's staging file."""
    stream = staged.open("xb")
    try:
        with stream:
            if stream.write(data) != len(data):
                raise OSError("short_write")
            stream.flush()
            os.fsync(stream.fileno())
        if staged.read_bytes() != data:
            raise OSError("staged_mismatch")
        if replace:
            staged.replace(target)
            return
        if os.name == "nt":
            staged.rename(target)
            return
        # POSIX rename would silently overwrite an existing capture.
        os.link(staged, target)
    except BaseException:
        staged.unlink(missing_ok=True)
        raise
    staged.unlink()
