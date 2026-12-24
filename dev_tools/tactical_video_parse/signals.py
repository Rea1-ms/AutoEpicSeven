"""Temporal candidates. An isolated banner or a skill icon alone never advances the plan."""

from collections import deque
from dataclasses import dataclass

import cv2
import numpy as np


def hud(image):
    """All offsets use a 384-high canvas. Preserve independently docked panels."""
    mid = image.shape[1] // 2
    return {
        "timeline": image[60:305, :48],
        "banner": image[18:62, 44:111],
        "current": image[335:358, 90:223],
        "hero": image[26:41, 45:128],
        "title": image[39:55, 45:139],
        "skills": image[-55:, -160:],
        "flash": image[298:380, -163:],
        "top": image[:58, mid - 107 : mid + 107],
        "result": image[50:165, mid - 116 : mid + 116],
        "prompt": image[331:361, mid - 27 : mid + 75],
        "meter": image[326:379, mid - 77 : mid + 135],
    }


def sharpness(region):
    return float(
        cv2.Laplacian(cv2.cvtColor(region, cv2.COLOR_BGR2GRAY), cv2.CV_32F).var()
    )


def is_banner(image):
    g = cv2.cvtColor(hud(image)["banner"], cv2.COLOR_BGR2GRAY)
    h = g[8:37, 3:41]
    return bool(
        (h < 91).mean() > 0.43
        # A short gold name may have very few bright pixels in a compressed stream.
        and (
            (h[:14] > 110).sum() > 10
            or ((h < 45).mean() > 0.5 and (h[:14] > 80).sum() >= 4)
        )
        and (h[14:] > 145).sum() > 10
        and (h < 45).mean() > 0.3
    )


@dataclass
class Sample:
    time: float
    image: np.ndarray
    edge: float
    banner: bool


def windows(frames, stats):
    buf = deque(maxlen=22)
    last = -10
    stats.update(frames=0, bar_frames=0, banner_frames=0, windows=0)

    def collect():
        for t, image in frames:
            bar = hud(image)["skills"]
            edge = sharpness(bar)
            flag = is_banner(image)
            stats["frames"] += 1
            stats["bar_frames"] += int(edge > 1800)
            stats["banner_frames"] += int(flag)
            buf.append(Sample(t, image, edge, flag))
            if len(buf) >= 19:
                yield list(buf), 16
        # Flush short trailing casts without duplicating the final sample.
        for n in range(min(15, len(buf) - 3), 3, -1):
            yield list(buf), n

    for samples, n in collect():
        # A group of readable controls followed by a sustained collapse.
        before = samples[-n - 6 : -n]
        after = samples[-n:]
        tick = after[0].time
        if tick - last < 1.25 or after[-1].time - before[0].time > 2.45:
            continue
        strength = np.median([x.edge for x in before[-3:]])
        if (
            strength < 1500
            or after[0].edge > 0.64 * strength
            or np.median([s.edge for s in after[:4]]) > 0.5 * strength
        ):
            continue
        visible = [x for x in after if x.banner]
        if len(visible) < 2 or visible[0].time - tick > 1.2:
            continue
        # A restored bar before the actual banner indicates a cancelled selection.
        if any(
            s.edge >= 0.85 * strength for s in after[4:] if s.time < visible[0].time
        ):
            continue
        last = tick
        stats["windows"] += 1
        yield before, after


def _orb(sample):
    b, _, r = cv2.split(hud(sample.image)["meter"][:44, :23].astype("f"))
    return int((b - r > 100).sum())


def soul(sample):
    """Estimate full orbs and partial bar cells only for an intact bottom rail."""
    meter = hud(sample.image)["meter"]
    b, g, r = cv2.split(meter.astype("f"))
    if not (g[43:46, 10:164].mean() < 125 and g[49:52, 10:164].mean() < 125):
        return None
    cells = [10 + 19 * i for i in range(10)]
    filled = [
        (b[45:49, x : x + 7] - r[45:49, x : x + 7] > 62).mean() > 0.26 for x in cells
    ]
    orbs = [
        (b[11:37, x : x + 13] - r[11:37, x : x + 13] > 95).sum() > 100 for x in cells
    ]
    if any(filled[sum(filled) :]) or any(orbs[sum(orbs) :]):
        return None
    if not any(filled) and not any(orbs) and g[42:52, 10:164].std() < 6:
        return None
    return int(10 * sum(orbs) + sum(filled))


def stable(samples):
    values = [soul(s) for s in samples]
    return next((v for v in values if v is not None and values.count(v) >= 2), None)


def burn(before, after, k, read):
    pre = stable(before[-3:])
    post = stable(after[-3:])
    count = int(np.median([_orb(s) for s in before[-3:]]))

    def blue(s):
        b, g, r = cv2.split(hud(s.image)["flash"].astype("f"))
        return int(((b > 218) & (g > 147) & (b - r > 25)).sum())

    flash = max(blue(s) for s in after[: k + 1])
    spent = count >= 180 and sum(_orb(s) < 110 for s in after[k : k + 3]) >= 2
    prompt = ""
    if count >= 150:
        for sample in reversed(before[-3:]):
            prompt = read(hud(sample.image)["prompt"])[0].lower()
            if "burn" in prompt or "cancel" in prompt or "取消" in prompt:
                break
    cancelled = "cancel" in prompt or "取消" in prompt
    net_drop = pre is not None and post is not None and pre - post >= 10
    if count >= 180 and (
        (flash > 2400 and k >= 4) or (cancelled and (spent or net_drop))
    ):
        value = True
    elif spent or cancelled or (flash > 2400 and k >= 4):
        value = "unknown"
    else:
        value = False
    return value, {
        "soul_before": pre,
        "soul_after": post,
        "soul_delta": post - pre if pre is not None and post is not None else None,
        "prompt": prompt,
        "flash": flash,
        "orb_pixels": count,
        "orb_drop": spent,
    }


def tap(before, after, side):
    """Find a compact transient blue highlight near a unique formation slot."""
    positions = {
        "front": (108, 206),
        "upper": (190, 145),
        "lower": (195, 260),
        "back": (267, 202),
    }

    def field(s):
        im = s.image
        mid = im.shape[1] // 2
        sign = 1 if side == "enemy" else -1
        b, g, r = cv2.split(im[80:296, mid : mid + sign * 313 : sign].astype("f"))
        return np.minimum(np.minimum(b - r, b - g) * 2, b - 140).clip(0, 120)

    if len(before) < 4 or before[0].image.shape[1] < 630:
        return None, {"tap_sec": None}
    scores = {}
    for old, new in zip(before[-4:-1], before[-2:] + after[:1]):
        rise = cv2.blur(field(new) - field(old), (12, 12))
        if (rise > 40).sum() > 1900:
            continue
        for slot, (x, y) in positions.items():
            score = float(rise[y - 80 - 25 : y - 80 + 25, x - 26 : x + 26].max())
            if score > scores.get(slot, (0, None))[0]:
                scores[slot] = (score, new.time)
    ranking = sorted(scores, key=lambda k: scores[k][0], reverse=True)
    if ranking:
        best = ranking[0]
        peak, when = scores[best]
        if peak >= 54 and (len(ranking) == 1 or peak - scores[ranking[1]][0] > 14):
            return side + "_" + best, {"tap_sec": when, "peak": round(peak, 1)}
    return None, {"tap_sec": None}
