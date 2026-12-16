"""Decode presentation timestamps and preserve HUD edges at every aspect ratio."""

import math
from dataclasses import dataclass
from itertools import chain, islice
from pathlib import Path

import cv2
import numpy as np

HEIGHT = 384


@dataclass(frozen=True)
class Layout:
    left: int
    top: int
    right: int
    bottom: int

    @property
    def width(self):
        return max(
            1, round(HEIGHT * (self.right - self.left) / (self.bottom - self.top))
        )

    def normalize(self, image):
        return cv2.resize(
            image[self.top : self.bottom, self.left : self.right],
            (self.width, HEIGHT),
            interpolation=cv2.INTER_AREA,
        )


def _margins(samples):
    # Temporal maximum keeps short dark transitions from looking like letterbox bars.
    # Ignore sparse logos. A blurred filler strip has a sharp symmetric seam.
    size = samples.shape[1]
    lit = np.median(samples.max(axis=0), axis=1) > 27
    if not lit.any():
        return 0, 0
    a, b = int(lit.argmax()), int(lit[::-1].argmax())
    if max(a, b) > size * 0.30:
        return 0, 0
    if max(a, b) >= 3:
        return a, b
    edges = np.mean(np.abs(np.diff(samples.astype(np.int16), axis=1)), axis=(0, 2))
    limit = size // 7
    if limit < 10:
        return 0, 0
    score = np.minimum(edges[:limit], edges[::-1][:limit])
    i = int(score.argmax())
    if (
        i >= 6
        and score[i] > 4
        and all(
            e[i] > 3 * max(1, np.median(e[:i])) and np.median(e[:i]) < 2.5
            for e in (edges, edges[::-1])
        )
    ):
        return i + 1, i + 1
    return 0, 0


def detect_layout(samples):
    """Return exclusive source coordinates from a series of grayscale frames."""
    h, w = samples[0].shape
    if not h or not w:
        raise ValueError("视频画面为空")
    im = np.stack(samples)
    t, b = _margins(im[:, :, ::3])
    l, r = _margins(im.transpose(0, 2, 1)[:, :, ::3])
    # Compression can shift the black boundary by a couple of pixels.
    nominal = round((w - l - r) * 9 / 16)
    if (
        t
        and b
        and 0 < nominal <= h
        and abs((h - t - b) - nominal) <= max(7, h * 0.01)
        and abs(t - b) < 6
    ):
        t = (h - nominal) // 2
        b = h - nominal - t
    left = min(max(0, l), w - 1)
    top = min(max(0, t), h - 1)
    return Layout(left, top, min(w, max(left + 1, w - r)), min(h, max(top + 1, h - b)))


def _image(frame, layout):
    # Convert only the scaled HUD for common YUV420 streams. Respect padded strides.
    if frame.format.name == "yuv420p" and layout.width >= 2:
        width = layout.width + layout.width % 2
        planes = []
        for plane, scale in zip(frame.planes, (1, 2, 2)):
            # A one-pixel crop still covers one chroma sample (4:2:0).
            if not plane.line_size or not plane.buffer_size:
                raise ValueError("视频色彩平面为空")
            raw = np.frombuffer(plane, np.uint8).reshape(-1, plane.line_size)
            raw = raw[
                layout.top // scale : max(
                    layout.top // scale + 1, layout.bottom // scale
                ),
                layout.left // scale : max(
                    layout.left // scale + 1, layout.right // scale
                ),
            ]
            if not raw.size:
                raise ValueError("视频裁剪区域为空")
            planes.append(
                cv2.resize(
                    raw, (width // scale, HEIGHT // scale), interpolation=cv2.INTER_AREA
                ).ravel()
            )
        return cv2.cvtColor(
            np.concatenate(planes).reshape(-1, width), cv2.COLOR_YUV2BGR_I420
        )
    return layout.normalize(frame.to_ndarray(format="bgr24"))


def frames(path, start, end, metadata):
    import av

    validate_range(start, end)
    path = Path(path)
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("请输入非空本地视频文件")
    try:
        with av.open(str(path)) as src:
            yield from _decode(src, start, end, metadata, av.time_base)
    except (av.error.FFmpegError, OSError, EOFError, cv2.error) as exc:
        raise ValueError(f"无法读取或解码视频，请检查文件和时间范围（{exc}）") from exc


def validate_range(start, end):
    # PyAV's default seek offset is a signed int64 number of microseconds.
    limit = (2**63 - 1) // 1_000_000
    if (
        not math.isfinite(start)
        or not 0 <= start <= limit
        or (end is not None and (not math.isfinite(end) or not start < end <= limit))
    ):
        raise ValueError("秒数须为可表示的有限值，起点非负且小于终点")


def _decode(src, start, end, metadata, time_base):
    v = next(
        (
            stream
            for stream in src.streams.video
            if not stream.disposition.attached_pic & stream.disposition
        ),
        None,
    )
    if v is None:
        raise ValueError("文件中没有可解码的视频流")
    v.thread_count = 3
    if start:
        src.seek(int(start * time_base))

    def sample():
        due = start
        for f in src.decode(v):
            if f.time is None or f.time + 1e-5 < due:
                continue
            if end is not None and f.time >= end:
                break
            due = max(due + 0.1, f.time + 0.06)
            yield f

    it = sample()
    prefix = list(islice(it, 24))
    if not prefix:
        raise ValueError("指定区间没有带时间戳的视频帧")
    layout = detect_layout([z.to_ndarray(format="gray") for z in prefix[::2]])
    if not 330 <= layout.width <= 8192:
        raise ValueError("有效画面比例异常，无法定位技能栏")
    metadata.update(
        width=v.width,
        height=v.height,
        aspect=v.width / v.height,
        content=vars(layout),
        content_aspect=(layout.right - layout.left) / (layout.bottom - layout.top),
        fps=float(v.average_rate) if v.average_rate else None,
        codec=v.codec_context.name,
    )
    for f in chain(prefix, it):
        if (f.width, f.height) != (v.width, v.height):
            raise ValueError("视频尺寸发生变化，请分段解析")
        yield round(f.time, 4), _image(f, layout)
