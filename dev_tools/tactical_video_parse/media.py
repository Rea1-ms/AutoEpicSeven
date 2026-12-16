"""Decode presentation timestamps and preserve HUD edges at every aspect ratio."""

from dataclasses import dataclass
from itertools import chain, islice

import av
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
        return round(HEIGHT * (self.right - self.left) / (self.bottom - self.top))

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
    im = np.stack(samples)
    t, b = _margins(im[:, :, ::3])
    l, r = _margins(im.transpose(0, 2, 1)[:, :, ::3])
    # Compression can shift the black boundary by a couple of pixels.
    nominal = round((w - l - r) * 9 / 16)
    if t and b and abs((h - t - b) - nominal) <= max(7, h * 0.01) and abs(t - b) < 6:
        t = (h - nominal) // 2
        b = h - nominal - t
    return Layout(l, t, w - r, h - b)


def _image(frame, layout):
    # Convert only the scaled HUD for common YUV420 streams. Respect padded strides.
    if frame.format.name == "yuv420p" and layout.width >= 2:
        width = layout.width + layout.width % 2
        planes = []
        for plane, scale in zip(frame.planes, (1, 2, 2)):
            raw = np.frombuffer(plane, np.uint8).reshape(-1, plane.line_size)
            raw = raw[
                layout.top // scale : layout.bottom // scale,
                layout.left // scale : layout.right // scale,
            ]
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
    with av.open(str(path)) as src:
        v = next(
            v
            for v in src.streams.video
            if not v.disposition.attached_pic & v.disposition
        )
        v.thread_count = 3
        if start:
            src.seek(int(start * av.time_base))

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
            raise ValueError("No timed frames in selected range")
        layout = detect_layout([z.to_ndarray(format="gray") for z in prefix[::2]])
        if layout.width < 330:
            raise ValueError(
                "The playable area is too narrow to contain both skill panels"
            )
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
                raise ValueError("Split clips when dimensions change")
            yield round(f.time, 4), _image(f, layout)
