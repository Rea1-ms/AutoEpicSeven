"""Synthetic clips only. No live automation or OCR model is needed."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import av
import cv2
import numpy as np

from dev_tools.tactical_video_parse.__main__ import main
from dev_tools.tactical_video_parse.media import Layout, detect_layout, frames
from dev_tools.tactical_video_parse.pipeline import extract
from dev_tools.tactical_video_parse.rules import identify, load_rules, resolve
from dev_tools.tactical_video_parse.signals import Sample, burn, hud, is_banner, tap


def clip(width=682, controlled=True):
    for i in range(28):
        image = np.zeros((384, width, 3), np.uint8)
        panels = hud(image)
        if i < 8 and controlled:
            panels["skills"][::2] = 255
            panels["current"][:] = 45
        elif i >= 8:
            panels["hero"][:, ::4] = 155
            panels["title"][:, ::4] = 255
        yield i / 10, image


def read(region):
    return {23: "亚澜", 15: "亚澜", 16: "迅速打捞"}.get(region.shape[0], ""), 1.0


class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def test_letterbox_and_pillars(self):
        for width, height, margin in [
            (960, 676, 68),
            (768, 544, 56),
            (1546, 1080, 105),
            (1920, 960, 48),
        ]:
            gray = np.zeros((height, width + 24), np.uint8)
            gray[margin:-margin, 12:-12] = 122
            layout = detect_layout([gray * 0, gray])
            self.assertEqual(layout, Layout(12, margin, width + 12, height - margin))
        self.assertEqual(detect_layout([gray * 0]), Layout(0, 0, width + 24, height))

    def test_blurred_borders_and_anchors(self):
        gray = np.full((960, 1920), 83, np.uint8)
        gray[48:-48, 12:-12] = 130
        self.assertEqual(detect_layout([gray]), Layout(12, 48, 1908, 912))
        for width in (682, 844):
            image = np.zeros((384, width, 3), np.uint8)
            panels = hud(image)
            for name in (
                "banner",
                "timeline",
                "skills",
                "flash",
                "top",
                "result",
                "meter",
            ):
                panels[name][:] = 200
            for x, y in [
                (45, 32),
                (23, 165),
                (width - 1, 362),
                (width - 9, 303),
                (width // 2, 30),
                (width // 2, 112),
                (width // 2 - 61, 352),
            ]:
                self.assertEqual(image[y, x, 0], 200)

    def test_aliases_forms_and_conflict(self):
        for actor, title, form in [
            ("塔玛林尔", "大家一起唱～", "idol"),
            ("莱娅", "一起喝！", "base"),
            ("赛姬", "终渊之光", "transcendent"),
        ]:
            _, rule = identify(self.rules, actor, actor, title)
            self.assertEqual((rule.skill, rule.form), (1, form))
        self.assertIsNone(identify(self.rules, "敌方角色", "赛姬", "终焉之光"))
        self.assertIsNone(identify(self.rules, "赛姬", "赛姬", ""))
        self.assertIsNone(identify(self.rules * 2, "赛姬", "赛姬", "末日之时"))

    def test_rules_never_guess_a_single(self):
        for r in self.rules:
            row = resolve(r)
            self.assertIsNone(row["observed_tap_target"])
            if r.target_scope.startswith("single"):
                self.assertEqual(row["target_resolution"], "unresolved_single")
            elif r.target_scope == "self":
                self.assertEqual(row["target"], r.actor)
            else:
                self.assertEqual(
                    row["target"],
                    "any_ally" if r.target_scope == "all_allies" else "any_enemy",
                )
        for actor, skill in [("aram", 3), ("laia", 2)]:
            rule = next(r for r in self.rules if r.actor == actor and r.skill == skill)
            self.assertEqual(resolve(rule, "enemy_front")["target"], "unknown")
            self.assertEqual(
                resolve(rule, "ally_front")["observed_tap_target"], "ally_front"
            )

    def test_short_gold_title_and_tail(self):
        panel = np.zeros((384, 844, 3), np.uint8)
        panel[30, 54:59] = 135
        panel[45:49, 54:74] = 180
        self.assertTrue(is_banner(panel))
        panel[30, 54:59] = 0
        self.assertFalse(is_banner(panel))
        self.assertEqual(len(extract(list(clip())[:13], self.rules, read, {})), 1)
        self.assertIsNone(identify(self.rules, "亚澜", "赛姬", "迅速打捞"))

    def test_decode_presentation_range(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "timed.mkv"
            with av.open(str(path), "w") as dest:
                stream = dest.add_stream("ffv1", rate=10)
                stream.width = 384
                stream.height = 240
                stream.pix_fmt = "yuv420p"
                image = np.full((240, 384, 3), 100, np.uint8)
                image[:12] = image[-12:] = 0
                for _ in range(10):
                    dest.mux(
                        stream.encode(av.VideoFrame.from_ndarray(image, format="bgr24"))
                    )
                dest.mux(stream.encode())
            meta = {}
            data = list(frames(path, 0.2, 0.6, meta))
            self.assertEqual([t for t, _ in data], [0.2, 0.3, 0.4, 0.5])
            self.assertEqual(meta["content"]["top"], 12)
            self.assertEqual(data[0][1].shape[:2], (384, 684))

    def test_control_and_banner_pair(self):
        for width in (682, 844):
            stats = {}
            steps = extract(clip(width), self.rules, read, stats)
            self.assertEqual(stats["casts"], 1)
            self.assertEqual(steps[0]["actor"], "aram")
            self.assertEqual(steps[0]["target_resolution"], "unresolved_single")
            self.assertEqual(steps[0]["t_ms"], 800)
            self.assertFalse(extract(clip(width, False), self.rules, read, {}))

    def test_burn_needs_evidence(self):
        seq = [Sample(t, im, 0, False) for t, im in clip(controlled=False)]
        for s in seq[:6]:
            hud(s.image)["meter"][:44, :23] = [250, 155, 22]
        before, after = seq[:6], seq[6:]
        self.assertIs(burn(before, after, 1, lambda im: ("Cancel", 1))[0], True)
        self.assertEqual(burn(before, after, 1, read)[0], "unknown")
        for s in after:
            hud(s.image)["meter"][:44, :23] = [250, 155, 22]
        self.assertIs(burn(before, after, 1, read)[0], False)
        hud(after[0].image)["flash"][:] = [250, 182, 70]
        self.assertIs(burn(before, after, 6, read)[0], True)

    def test_position_evidence_and_tie(self):
        seq = [Sample(t, im, 0, False) for t, im in clip(controlled=False)]
        im = seq[5].image
        cv2.circle(im, (341 + 108, 206), 10, (255, 65, 35), -1)
        self.assertEqual(tap(seq[:5], seq[5:], "enemy")[0], "enemy_front")
        self.assertIsNone(tap(seq[:5], seq[5:], "ally")[0])
        cv2.circle(im, (341 + 195, 260), 10, (255, 65, 35), -1)
        self.assertIsNone(tap(seq[:5], seq[5:], "enemy")[0])

    def test_cli_and_review_manifest(self):
        def sample(path, start, end, metadata):
            metadata.update(
                width=844, height=384, content={}, aspect=2.198, content_aspect=2.198
            )
            return clip(844)

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            video = root / "fixture.mp4"
            video.touch()
            for actor, title, expected in [
                ("亚澜", "迅速打捞", 1),
                ("赛姬", "末日之时", 0),
            ]:
                out = root / actor

                def mock_read(region, actor=actor, title=title):
                    return (title if region.shape[0] == 16 else actor), 1.0

                with (
                    patch(
                        "dev_tools.tactical_video_parse.pipeline.reader",
                        return_value=mock_read,
                    ),
                    patch(
                        "dev_tools.tactical_video_parse.pipeline.frames",
                        side_effect=sample,
                    ),
                ):
                    main(
                        [
                            str(video),
                            "--stage",
                            "3/1",
                            "--activity",
                            "战术档案",
                            "--activity-date",
                            "2026-12",
                            "--author",
                            "作者",
                            "--url",
                            "https://example.org/source",
                            "--published",
                            "2026-12-11",
                            "--output",
                            str(out),
                            "--review",
                        ]
                    )
                plan = json.loads((out / "plan.json").read_text("utf8"))
                self.assertFalse(plan["reviewed"] or plan["executable"])
                self.assertEqual(plan["source"]["path"], str(video.resolve()))
                self.assertIn("作者", (out / "report.md").read_text("utf8"))
                review = out / "review"
                self.assertEqual(len(list(review.glob("*.jpg"))), expected)
                self.assertEqual(
                    len(
                        json.loads((review / "manifest.json").read_text("utf8"))[
                            "items"
                        ]
                    ),
                    expected,
                )
