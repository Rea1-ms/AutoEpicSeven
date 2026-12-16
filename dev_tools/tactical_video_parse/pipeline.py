"""Extract candidate steps without loading any live automation modules."""

import math
from contextlib import closing
from itertools import chain

import cv2

from .media import frames
from .rules import SINGLE, identify, resolve
from .signals import burn, hud, tap, windows


def reader():
    from pponnxcr import TextSystem

    engine = TextSystem("zhs")

    def read(image):
        text, score = engine.ocr_single_line(
            cv2.resize(image, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
        )
        return text, round(float(score), 3) if math.isfinite(score) else 0.0

    return read


def recognize(before, after, rules, read):
    focus = read(hud(before[-3].image)["current"])
    first = next(i for i, s in enumerate(after) if s.banner)
    best = None
    for offset in (2, 1, 0, 4, 6):
        if first + offset >= len(after):
            continue
        panel = hud(after[first + offset].image)
        name, title = read(panel["hero"]), read(panel["title"])
        found = identify(rules, focus[0], name[0], title[0])
        if found and (best is None or found[0] > best[0]):
            best = (*found, first, [focus, name, title])
            if found[0] >= 0.90:
                break
    return best


def extract(samples, rules, read, stats, review=None):
    steps = []
    stats.update(unmatched=0, duplicates=0)
    for before, after in windows(samples, stats):
        found = recognize(before, after, rules, read)
        if not found:
            stats["unmatched"] += 1
            continue
        score, rule, k, text = found
        t = after[k].time
        if (
            steps
            and t - steps[-1]["video_ts_sec"] < 2.2
            and steps[-1]["actor"] == rule.actor
            and steps[-1]["skill"] == rule.skill
        ):
            stats["duplicates"] += 1
            continue
        value, energy = burn(before, after, k, read)
        observed, point = None, {}
        if rule.target_scope in SINGLE:
            observed, point = tap(before, after, SINGLE[rule.target_scope])
        target = resolve(rule, observed)
        flags = []
        if target["target_resolution"] == "unresolved_single":
            flags.append("unresolved_single")
        if (
            (not text[0][0] and text[1][1] < 0.85)
            or score < 0.86
            or max(text[0][1], text[1][1]) < 0.6
            or text[2][1] < 0.6
        ):
            flags.append("low_ocr")
        if value == "unknown":
            flags.append("uncertain_burn")
        step = dict(
            step_index=len(steps) + 1,
            video_ts_sec=t,
            t_ms=round(t * 1000),
            actor=rule.actor,
            form=rule.form,
            skill=rule.skill,
            soulburn=value,
            **target,
            confirmed=[],
            require=[],
            review_flags=flags,
            evidence=dict(
                actor_label=rule.names[0],
                title=rule.titles[0],
                ocr=text,
                match=round(score, 3),
                control_end=after[0].time,
                **energy,
                **point,
            ),
        )
        steps.append(step)
        if flags and review:
            review(
                step,
                before[-3],
                after[max(0, k - 1)],
                after[min(k + 2, len(after) - 1)],
            )
    stats["casts"] = len(steps)
    return steps


def parse(path, stage, start, end, source, rules, review=None):
    stats = {}
    data = dict(source, path=str(path.resolve()), start=start, end=end)
    # Decode a real frame before loading the OCR models.
    with closing(frames(path, start, end, data)) as samples:
        first = next(samples, None)
        if first is None:
            raise ValueError("指定区间没有视频帧")
        steps = extract(chain((first,), samples), rules, reader(), stats, review)
    return {
        "schema_version": 1,
        "stage": stage,
        "source": data,
        "reviewed": False,
        "executable": False,
        "lineup": {"allies": [], "enemies": []},
        "stats": stats,
        "steps": steps,
    }
