"""Read only saved bindings. Never instantiate a config or contact a device."""

import hashlib
import json
from ipaddress import IPv4Address
from pathlib import Path

from module.config.utils import alas_instance, filepath_config
from module.device.method.utils import get_serial_pair


def read_profile(name):
    path = Path(filepath_config(name))
    if path.is_symlink() or name not in alas_instance(include_default=False):
        raise ValueError("unavailable profile")
    stat = path.stat()
    data = path.read_bytes()
    emulator = json.loads(data)["Alas"]["Emulator"]
    serial = emulator["Serial"]
    if emulator.get("GameClient", "android") != "android" or not isinstance(serial, str):
        serial = None
    # Atomic replacement or a save followed by a revert also invalidates a receipt.
    version = (stat.st_ino, stat.st_mtime_ns, hashlib.sha256(data).hexdigest())
    return serial, version


def launch_binding(name):
    try:
        return read_profile(name)[0]
    except (OSError, ValueError, TypeError, KeyError, RecursionError):
        return None


def endpoints(serial):
    """Conservative overlap of explicit ADB addresses and known emulator aliases."""
    if not serial:
        return set()
    paired, _ = get_serial_pair(serial)
    address = paired or serial
    try:
        host, port = address.split(":")
        ip = IPv4Address(host)
        number = int(port)
    except ValueError:
        return set()
    if ip.is_unspecified or ip.is_multicast or not 0 < number <= 65535 or str(number) != port:
        return set()
    if ip.is_loopback:
        host = "127.0.0.1"
        if number == 7555:  # May redirect to any MuMu12 instance.
            return set()
    # Connection.detect_device compares MuMu candidates by port alone, even
    # across hosts. Two configured ports may converge on a third available one.
    if 16384 <= number <= 17408:
        return {(None, n) for n in range(number - 2, number + 3) if 16384 <= n <= 17408}
    return {(host, number)}
