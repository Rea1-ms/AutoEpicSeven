"""Noninteractive screenshot entry. Never import the device stack or its loggers."""

import argparse
import json
import os
import subprocess
import time
import warnings
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import numpy as np
from PIL import Image

from dev_tools.capture.capture_utils import encode_export, publish_export
from module.handler.sensitive_info import Withheld, redact


def _read(source):
    # Do not convert transparent layers to RGB: it could reveal hidden pixels.
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        with Image.open(source) as image:
            return _decode(image)


def _decode(image):
    w, h = image.size
    if h < 540 or h > 2160 or w * 9 != h * 16:
        raise Withheld("geometry")
    if (
        image.format != "PNG"
        or image.mode not in {"RGB", "RGBA"}
        or "transparency" in image.info
    ):
        raise Withheld("format")
    if image.mode == "RGBA" and image.getchannel("A").getextrema() != (255, 255):
        raise Withheld("format")
    return np.asarray(image.convert("RGB"))


def _capture(serial):
    # Read one already-connected target only. Device construction in the GUI
    # can enumerate profiles or recover the app; neither belongs in a burst.
    result = subprocess.run(
        ["adb", "-s", serial, "exec-out", "screencap", "-p"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        timeout=15,
        check=True,
    )
    return _read(BytesIO(result.stdout))


@contextmanager
def _quiet():
    # Some codecs and inference libraries write directly to the standard
    # descriptors. Isolate diagnostics during collection, including exceptions.
    with open(os.devnull, "w") as sink, redirect_stdout(sink), redirect_stderr(sink):
        saved = {}
        try:
            for fd in (1, 2):
                saved[fd] = os.dup(fd)
                os.dup2(sink.fileno(), fd)
            yield
        finally:
            for fd, previous in saved.items():
                os.dup2(previous, fd)
                os.close(previous)


def _publish(root, name, data):
    root.mkdir(parents=True, exist_ok=True)
    publish_export(root / name, root / (name + ".part"), data)


def collect(get_frame, output, count=1, interval_ms=0):
    """Get one fresh frame per attempt. No previous-frame fallback on failure."""
    if not 1 <= count <= 120 or not 0 <= interval_ms <= 60000:
        raise ValueError("limits")
    run = uuid4().hex
    frames = []
    for i in range(count):
        record = {"index": i + 1, "status": "withheld"}
        try:
            with _quiet():
                if i:
                    time.sleep(interval_ms / 1000)
                image = get_frame()
                safe = redact(image)
                data = encode_export(safe.image, compress_level=1)
                name = f"{run}-{i + 1:03}.png"
                _publish(Path(output), name, data)
            record.update(
                status="redacted", file=name, scene=safe.scene, masks=safe.masks
            )
        except KeyboardInterrupt:
            record["reason"] = "interrupted"
            frames.append(record)
            break
        except Withheld as error:
            reason = str(error)
            record["reason"] = (
                reason
                if reason
                in {"format", "geometry", "transition", "unknown", "analysis", "panel"}
                else "analysis"
            )
        except Exception:  # noqa: BLE001 - suppress arbitrary transport, decoder and filesystem details
            record["reason"] = "capture_or_write"
        frames.append(record)
    return frames


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ValueError("arguments")


def main(argv=None):
    parser = _Parser(description="只输出脱敏截图和逐帧结果", allow_abbrev=False)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", nargs="+", type=Path, help="按顺序回放本地图片")
    source.add_argument("--serial", help="已连接设备的完整地址，需要本机可用 adb")
    parser.add_argument("--count", type=int, help="设备截图数量，默认 1，上限 120")
    parser.add_argument(
        "--interval-ms", type=int, default=0, help="两次处理之间等待的毫秒数"
    )
    parser.add_argument(
        "--output", type=Path, default=Path("screenshots/dev_screenshots")
    )
    try:
        args = parser.parse_args(argv)
        if args.input:
            if args.count is not None:
                raise ValueError("arguments")
            files = iter(args.input)
            frames = collect(
                lambda: _read(next(files)),
                args.output,
                len(args.input),
                args.interval_ms,
            )
        else:
            if not args.serial.strip():
                raise ValueError("arguments")
            count = args.count if args.count is not None else 1
            frames = collect(
                lambda: _capture(args.serial), args.output, count, args.interval_ms
            )
    except ValueError:
        print(json.dumps({"status": "invalid_arguments"}))
        return 2
    print(json.dumps({"frames": frames}, separators=(",", ":")))
    return int(any(frame["status"] != "redacted" for frame in frames))
