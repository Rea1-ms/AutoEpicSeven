"""Independent resource fields, fresh-frame retries, and dashboard writes."""

import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np

from module.config import server
from module.config.stored.classes import StoredInt, StoredStamina
from tests.support.offline import ControlledClock, fixture_image

server.set_lang("global_cn")

from tasks.base.resource_bar import (
    RESOURCE_BAR_LAYOUT_MAIN,
    ResourceBarMixin,
    ResourceBarSpec,
    ResourceBarValue,
    get_resource_bar_segment_area,
)
from tasks.base.resource_scheduling import RESOURCE_STATE_PATH, ResourceCoordinator
from tests.support.resources import ResourceConfig, resource_values

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "tests/fixtures/arena/manifest.json"


def reader_for_image(image):
    reader = ResourceBarMixin()
    reader.config = SimpleNamespace(Emulator_GameLanguage="cn")
    reader.device = SimpleNamespace(image=image, screenshot=Mock())
    reader.image_crop = lambda area, copy=False: reader.device.image[
        area[1]:area[3], area[0]:area[2]
    ]
    return reader


def icon_set(*, missing=(), positions=None):
    positions = positions or {}
    return {
        key: SimpleNamespace(
            area=(x, 13, x + 24, 47),
            button_offset=(positions.get(key, x) - x, 0),
            load_search=Mock(),
            match_template=Mock(return_value=key not in missing),
        )
        for key, x in zip(RESOURCE_BAR_LAYOUT_MAIN, (300, 500, 700))
    }


class PartialResourceBarTests(unittest.TestCase):
    def setUp(self):
        self.reader = reader_for_image(np.zeros((720, 1280, 3), dtype=np.uint8))

    def inspect(self, *, missing=(), positions=None, texts=None, limits=None):
        texts = texts or {"arena_flag": "0/5", "stamina": "8/360", "skystone": "2122"}
        read_keys = []

        def ocr(*args, name, **kwargs):
            key = name.rsplit(".", 1)[1]
            read_keys.append(key)
            return SimpleNamespace(ocr_single_line=lambda *args, **kwargs: texts[key])

        with patch("tasks.base.resource_bar.OcrResourceBar", side_effect=ocr):
            result = self.reader.inspect_resource_bar_status(
                RESOURCE_BAR_LAYOUT_MAIN, "Main", icons=icon_set(missing=missing, positions=positions),
                segment_right_limits=limits,
            )
        return result, read_keys

    def test_missing_flag_preserves_independently_anchored_stamina_and_skystone(self):
        result, keys = self.inspect(missing=("arena_flag",))
        self.assertEqual(keys, ["stamina", "skystone"])
        self.assertEqual(set(result.final), {"stamina", "skystone"})
        self.assertEqual((result.final["stamina"].value, result.final["stamina"].total), (8, 360))
        self.assertEqual(result.final["skystone"].value, 2122)

    def test_missing_middle_icon_never_uses_default_or_later_boundary(self):
        result, keys = self.inspect(missing=("stamina",))
        self.assertEqual(keys, ["skystone"])
        self.assertEqual(set(result.final), {"skystone"})

    def test_missing_last_icon_retains_only_fields_with_complete_boundaries(self):
        result, keys = self.inspect(missing=("skystone",))
        self.assertEqual(keys, ["arena_flag"])
        self.assertEqual(set(result.final), {"arena_flag"})
        self.assertEqual(result.final["arena_flag"].value, 0)

    def test_invalid_counter_does_not_discard_other_valid_fields(self):
        result, keys = self.inspect(texts={"arena_flag": "2/6", "stamina": "8/360", "skystone": "2122"})
        self.assertEqual(keys, list(RESOURCE_BAR_LAYOUT_MAIN))
        self.assertEqual(set(result.final), {"stamina", "skystone"})

    def test_zero_and_overflow_values_remain_valid(self):
        for current in (0, 415):
            with self.subTest(current=current):
                result, _ = self.inspect(texts={"arena_flag": "0/5", "stamina": f"{current}/360", "skystone": "0"})
                self.assertEqual(result.final["stamina"].value, current)
                self.assertEqual(result.final["skystone"].value, 0)

    def test_missing_icons_never_read_from_stale_offsets(self):
        result, keys = self.inspect(missing=RESOURCE_BAR_LAYOUT_MAIN)
        self.assertIsNone(result.final)
        self.assertEqual(keys, [])

    def test_wrong_order_or_overlap_rejects_even_a_partial_frame(self):
        for sky_position in (400, 510):
            with self.subTest(sky_position=sky_position):
                result, keys = self.inspect(missing=("arena_flag",), positions={"skystone": sky_position})
                self.assertIsNone(result.final)
                self.assertEqual(keys, [])
                self.assertIn("order_violation:skystone", result.icon_matches)

    def test_explicit_partial_offsets_require_both_boundaries(self):
        icons = icon_set()
        for offsets in ({}, {"arena_flag": (0, 0)}, {"stamina": (0, 0)}):
            with self.subTest(offsets=offsets):
                self.assertIsNone(get_resource_bar_segment_area(
                    RESOURCE_BAR_LAYOUT_MAIN, "arena_flag", icon_offsets=offsets, icons=icons,
                ))

    def test_invalid_extra_boundary_does_not_discard_other_fields(self):
        result, keys = self.inspect(limits={"arena_flag": 300})
        self.assertEqual(keys, ["stamina", "skystone"])
        self.assertEqual(set(result.final), {"stamina", "skystone"})

    def test_retry_recovers_complete_frame_without_merging_old_values(self):
        frames = [resource_values(stamina=(415, 360)),
                  resource_values(arena_flag=(0, 5), stamina=(8, 360), skystone=2122)]
        with ControlledClock() as clock:
            self.reader.device.screenshot.side_effect = lambda: clock.advance(1)
            self.reader.inspect_resource_bar_status = Mock(side_effect=[
                SimpleNamespace(final=frame, icon_matches=[]) for frame in frames
            ])
            result = self.reader.ocr_resource_bar_status(RESOURCE_BAR_LAYOUT_MAIN, "Main", timeout_seconds=2, timeout_count=0)
        self.assertEqual(result["stamina"].value, 8)
        self.assertEqual(set(result), set(RESOURCE_BAR_LAYOUT_MAIN))
        self.reader.device.screenshot.assert_called_once()

    def test_timeout_returns_only_the_latest_partial_frame(self):
        for latest in (resource_values(skystone=2122), None):
            with self.subTest(latest=latest), ControlledClock() as clock:
                self.reader.device.screenshot.side_effect = lambda: clock.advance(2)
                self.reader.inspect_resource_bar_status = Mock(side_effect=[
                    SimpleNamespace(final=resource_values(stamina=(415, 360)), icon_matches=[]),
                    SimpleNamespace(final=latest, icon_matches=[]),
                ])
                result = self.reader.ocr_resource_bar_status(
                    RESOURCE_BAR_LAYOUT_MAIN, "Main", timeout_seconds=1, timeout_count=0,
                )
                self.assertEqual(result, latest)

    def test_pending_refresh_retries_missing_fields_within_frame_budget(self):
        texts = {"arena_flag": "0/5", "stamina": "357/360", "skystone": "237"}

        def make_ocr(*args, name, **kwargs):
            key = name.rsplit(".", 1)[1]
            return SimpleNamespace(ocr_single_line=Mock(return_value=texts[key]))

        for flag_returns in (False, True):
            with self.subTest(flag_returns=flag_returns):
                config = ResourceConfig()
                config.stored = SimpleNamespace(ArenaFlag=Mock(), Stamina=Mock(), Skystone=SimpleNamespace())
                self.reader.config = config
                self.reader.is_in_main = Mock(return_value=True)
                self.reader.device.screenshot.reset_mock()
                sync = ResourceCoordinator(config)
                sync.observe(resource_values(arena_flag=(3, 5), stamina=(357, 360), skystone=237), "Main")
                sync.request("Mail")

                icons = icon_set()
                icons["arena_flag"].match_template.side_effect = (False, flag_returns, False)
                with (
                    patch("tasks.base.resource_bar.RESOURCE_BAR_ICONS", icons),
                    patch("tasks.base.resource_bar.OcrResourceBar", side_effect=make_ocr) as ocr,
                    patch.object(config, "cross_set", wraps=config.cross_set) as save,
                ):
                    self.assertEqual(self.reader.sync_pending_resources(), flag_returns)

                read_keys = [call.kwargs["name"].rsplit(".", 1)[1] for call in ocr.call_args_list]
                expected = ["stamina", "skystone", "arena_flag"] if flag_returns else ["stamina", "skystone"]
                self.assertEqual(read_keys, expected)
                state_saves = [call for call in save.call_args_list if call.args[0] == RESOURCE_STATE_PATH]
                self.assertEqual(len(state_saves), 2 if flag_returns else 1)
                config.stored.Stamina.set.assert_called_once_with(357, 360)
                self.assertEqual(config.stored.Skystone.value, 237)
                self.assertEqual(sync.pending, set() if flag_returns else {"arena_flag"})
                self.assertEqual(sync.observation("stamina")["revision"], 2)
                self.assertEqual(sync.observation("skystone")["revision"], 2)
                self.assertEqual(self.reader.device.screenshot.call_count, 2 if flag_returns else 3)
                if flag_returns:
                    config.stored.ArenaFlag.set.assert_called_once_with(0, 5)
                else:
                    config.stored.ArenaFlag.set.assert_not_called()
                    observations = config.cross_get(RESOURCE_STATE_PATH)["servers"][sync.server]["observations"]
                    self.assertEqual(observations["arena_flag"]["value"], 3)
                    self.assertIsNone(sync.observation("arena_flag"))


class ResourceDashboardWriteTests(unittest.TestCase):
    def setUp(self):
        self.config = ResourceConfig()
        self.config.auto_update = False
        self.config.cross_set("DataUpdate.Dashboard.Stamina", {
            "time": datetime(2026, 10, 26, 12, 3, 12), "value": 415, "total": 360,
        })
        stamina = StoredStamina("DataUpdate.Dashboard.Stamina")
        stamina._bind(self.config)
        skystone = StoredInt("DataUpdate.Dashboard.Skystone")
        skystone._bind(self.config)
        self.config.stored = SimpleNamespace(Stamina=stamina, Skystone=skystone)
        self.reader = ResourceBarMixin()
        self.reader.config = self.config

    def test_repeat_integer_updates_stamina_without_erasing_observed_cap(self):
        for current in (8, 0):
            with self.subTest(current=current):
                value = ResourceBarValue(ResourceBarSpec("stamina", "int"), str(current), current)
                self.assertTrue(self.reader.write_resource_bar_status({"stamina": value}, source="server_repeat"))
                self.assertEqual((self.config.stored.Stamina.value, self.config.stored.Stamina.total), (current, 360))
                observed = ResourceCoordinator(self.config).observation("stamina")
                self.assertEqual((observed["value"], observed["total"]), (current, 0))
                self.assertEqual(observed["source"], "server_repeat")

    def test_integer_snapshot_maps_standard_currency_and_keeps_unknown_resource_separate(self):
        parsed = {
            "skystone": ResourceBarValue(ResourceBarSpec("skystone", "int"), "2122", 2122),
            "leif": ResourceBarValue(ResourceBarSpec("leif", "int"), "62", 62),
        }
        self.assertTrue(self.reader.write_resource_bar_status(parsed, source="pet_repeat"))
        self.assertEqual(self.config.stored.Skystone.value, 2122)
        self.assertEqual(self.config.stored.Stamina.value, 415)
        self.assertEqual(ResourceCoordinator(self.config).observation("leif")["value"], 62)


class CapturedPartialResourceBarTests(unittest.TestCase):
    def test_real_main_with_red_background_reads_flag_stamina_and_skystone(self):
        reader = reader_for_image(fixture_image(MANIFEST, "20261019-201526-416"))
        result = reader.inspect_resource_bar_status(RESOURCE_BAR_LAYOUT_MAIN, "Main")
        self.assertEqual(result.icon_offsets.get("arena_flag"), (125, 0))
        self.assertEqual(set(result.final), {"arena_flag", "stamina", "skystone"})
        self.assertEqual((result.final["arena_flag"].value, result.final["arena_flag"].total), (5, 5))
        self.assertEqual((result.final["stamina"].value, result.final["stamina"].total), (360, 360))
        self.assertEqual(result.final["skystone"].value, 902)

    def test_real_main_missing_right_anchor_does_not_guess_stamina_boundary(self):
        reader = reader_for_image(fixture_image(MANIFEST, "20261019-201526-416"))
        # Explicitly masked pixels are a negative test derived from this real
        # capture, not a second device capture or a guessed numeric field.
        reader.device.image[12:52, 887:914] = 0
        result = reader.inspect_resource_bar_status(RESOURCE_BAR_LAYOUT_MAIN, "Main")
        self.assertEqual(set(result.final), {"arena_flag"})
        self.assertIn("skystone=miss", result.icon_matches)

    def test_home_flag_zero_cn_control_and_missing_boundaries(self):
        self.addCleanup(server.set_lang, 'global_cn')
        history = ROOT / "tests/fixtures/historical/manifest.json"
        for lang, key, expected in (
            ("global_cn", "20261017-004551-316", 0),
            ("cn", "20261015-195327-585", 5),
        ):
            with self.subTest(lang=lang):
                server.set_lang(lang)
                reader = reader_for_image(fixture_image(history, key))
                result = reader.inspect_resource_bar_status(RESOURCE_BAR_LAYOUT_MAIN, "Main")
                self.assertIn("arena_flag", result.final)
                flag = result.final["arena_flag"]
                self.assertEqual((flag.value, flag.total), (expected, 5))

        server.set_lang("global_cn")
        # These are occlusions of a registered frame, not extra captures.
        for left, right, keys in ((678, 708, {"stamina", "skystone"}), (758, 786, {"skystone"})):
            reader = reader_for_image(fixture_image(MANIFEST, "20261019-201526-416"))
            reader.device.image[12:52, left:right] = 0
            result = reader.inspect_resource_bar_status(RESOURCE_BAR_LAYOUT_MAIN, "Main")
            self.assertEqual(set(result.final), keys)

    def test_arena_flag_control_and_zero(self):
        from tasks.arena.dashboard import ArenaDashboardMixin

        for key, expected in (("20261015-165556-841", 9), ("20261021-001015-030", 0)):
            reader = reader_for_image(fixture_image(MANIFEST, key))
            reader.write_resource_bar_status = Mock()
            self.assertEqual(ArenaDashboardMixin._ocr_arena_flag_status(reader), (expected, 5))
            reading = reader.write_resource_bar_status.call_args.args[0]
            self.assertEqual(set(reading), {"arena_flag"})

    def test_cn_arena_flag_requires_both_live_icons_and_digits(self):
        from tasks.arena.dashboard import ArenaDashboardMixin

        self.addCleanup(server.set_lang, server.lang)
        server.set_lang("cn")
        image = fixture_image(MANIFEST, "20261216-130658-015")
        layout = ("arena_flag", "conquest_point")
        # Only the first scenario is the device frame. Each occlusion below
        # changes one region on a fresh copy without simulating a zero count.
        for label, occlusion, anchors in (
            ("visible", None, layout),
            ("flag hidden", (447, 477), ("conquest_point",)),
            ("conquest icon hidden", (524, 553), ("arena_flag",)),
            ("digits hidden", (478, 518), layout),
        ):
            with self.subTest(label=label):
                frame = image.copy()
                if occlusion:
                    left, right = occlusion
                    frame[12:52, left:right] = 0
                reader = reader_for_image(frame)
                reader.config.Emulator_PackageName = "CN-Official"
                reader.write_resource_bar_status = Mock()
                offsets, _ = reader._match_resource_bar_icons(layout)
                expected = {"arena_flag": (-106, 0), "conquest_point": (-118, 0)}
                self.assertEqual(offsets, {key: expected[key] for key in anchors})
                bounds = get_resource_bar_segment_area(layout, "arena_flag", icon_offsets=offsets)
                self.assertEqual(bounds, (475, 12, 518, 52) if anchors == layout else None)
                result = ArenaDashboardMixin._ocr_arena_flag_status(reader)
                reader.device.screenshot.assert_not_called()
                if occlusion:
                    self.assertIsNone(result)
                    reader.write_resource_bar_status.assert_not_called()
                else:
                    self.assertEqual(result, (5, 5))
                    reader.write_resource_bar_status.assert_called_once()
                    values = reader.write_resource_bar_status.call_args.args[0]
                    self.assertEqual(set(values), {"arena_flag"})
                    self.assertEqual((values["arena_flag"].value, values["arena_flag"].total), result)
