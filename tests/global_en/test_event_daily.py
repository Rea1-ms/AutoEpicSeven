"""English-only daily event modules and the completed English Gacha templates."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2

from module.config import server

# The production page graph is built under the default language first.
import tasks.base.page  # noqa: F401,E402

from module.ocr.ocr import Ocr  # noqa: E402
from tasks.activity.assets.assets_activity_common import (  # noqa: E402
    COMMON_ACTIVITY_CHECK,
)
from tasks.activity.assets.assets_activity_epic_path import (  # noqa: E402
    EPIC_PATH_TASK_LIST,
)
from tasks.epic_road_daily.assets.assets_epic_road_daily import (  # noqa: E402
    EPIC_ROAD_DAILY_TASK_CHECK,
    EPIC_ROAD_SIDEBAR_SELECTED,
    EPIC_ROAD_TASK_CLOSE,
    EPIC_ROAD_TASK_ENTRY,
)
from tasks.epic_road_daily.epic_road_daily import EpicRoadDaily  # noqa: E402
from tasks.gacha.assets.assets_gacha import (  # noqa: E402
    GACHA_STANDARD_TAB,
    SUMMON_FREE_UNAVAILABLE,
    SUMMON_ONE_FREE,
    SUMMON_RESULT_BACK,
)
from tasks.journey_checkin.assets.assets_journey_checkin import (  # noqa: E402
    JOURNEY_CLAIMABLE,
    JOURNEY_SIDEBAR_SELECTED,
)
from tasks.journey_checkin.journey_checkin import JourneyCheckIn  # noqa: E402
from tests.support.offline import ControlledClock  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "global_en"
ROOT = Path(__file__).resolve().parents[2]


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


def ocr_row(text, box, score=0.99):
    return SimpleNamespace(ocr_text=text, box=box, score=score)


def synthetic_daily_rows(states):
    """Build OCR rows for all four tasks, with states pending/incomplete/received."""
    results = []
    for (_, top, _, bottom), identity in zip(
        EpicRoadDaily.ROW_AREAS, sorted(EpicRoadDaily.DAILY_TASKS)
    ):
        family, total = identity
        state = states[identity]
        current = total if state in ("pending", "received") else 0
        if family == "arena":
            label = f"Play Arena ({current}/{total})"
        else:
            label = (
                "Consume Energy (excluding Spectral Core purchases) "
                f"({current}/{total})"
            )
        results.append(
            ocr_row(label, (205, top + 37, 615, top + 65))
        )
        if state == "pending":
            results.append(ocr_row("Claim", (976, top + 39, 1024, top + 64)))
        elif state == "incomplete":
            results.append(ocr_row("Go", (976, top + 39, 1006, top + 64)))
    return results


class EventDailyTemplateTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")

    def test_event_page_and_sidebar_markers_are_language_specific_and_exclusive(self):
        journey, claimed, epic_home = (
            load("journey_ready"),
            load("journey_claimed"),
            load("epic_road_home"),
        )
        for image in (journey, claimed, epic_home):
            self.assertTrue(COMMON_ACTIVITY_CHECK.match_template(image))
        self.assertTrue(COMMON_ACTIVITY_CHECK.match_template_color(journey))
        self.assertTrue(COMMON_ACTIVITY_CHECK.match_template_color(epic_home))
        self.assertFalse(COMMON_ACTIVITY_CHECK.match_template(load("gacha_free_available")))

        for image in (journey, claimed):
            self.assertTrue(JOURNEY_SIDEBAR_SELECTED.match_template_color(image))
            self.assertFalse(EPIC_ROAD_SIDEBAR_SELECTED.match_template(image))
        self.assertTrue(EPIC_ROAD_SIDEBAR_SELECTED.match_template_color(epic_home))
        self.assertFalse(JOURNEY_SIDEBAR_SELECTED.match_template(epic_home))

    def test_journey_highlighted_cell_is_claimable_only_before_the_claim(self):
        ready, claimed, popup = (
            load("journey_ready"),
            load("journey_claimed"),
            load("journey_reward_popup"),
        )
        self.assertTrue(JOURNEY_CLAIMABLE.match_template_color(ready))
        self.assertTrue(JOURNEY_CLAIMABLE.match_template(ready, similarity=0.9))
        self.assertFalse(JOURNEY_CLAIMABLE.match_template(claimed))
        self.assertFalse(JOURNEY_CLAIMABLE.match_template(popup))
        # The click target follows the matched gold frame to the actual cell.
        self.assertTrue(JOURNEY_CLAIMABLE.match_template(ready))
        left, top, right, bottom = JOURNEY_CLAIMABLE.button
        self.assertEqual((left, top, right, bottom), (718, 162, 804, 283))
        self.assertTrue(JOURNEY_CLAIMABLE.match_template(ready, similarity=0.9))
        self.assertEqual(JOURNEY_CLAIMABLE.button, (718, 162, 804, 283))

    def test_epic_road_page_button_and_dialog_templates(self):
        home, daily = load("epic_road_home"), load("epic_road_daily")
        self.assertTrue(EPIC_ROAD_TASK_ENTRY.match_template_color(home))
        self.assertFalse(EPIC_ROAD_TASK_ENTRY.match_template_color(daily))
        self.assertTrue(EPIC_ROAD_DAILY_TASK_CHECK.match_template_color(daily))
        self.assertFalse(EPIC_ROAD_DAILY_TASK_CHECK.match_template(home))
        self.assertTrue(EPIC_ROAD_TASK_CLOSE.match_template_color(daily))
        self.assertFalse(EPIC_ROAD_TASK_CLOSE.match_template(home))

    def test_gacha_free_summon_templates_no_longer_use_chinese_buttons(self):
        available, used, result, featured = (
            load("gacha_free_available"),
            load("gacha_free_used"),
            load("gacha_single_result"),
            load("gacha_featured_tab"),
        )
        self.assertTrue(SUMMON_ONE_FREE.match_template_color(available))
        for image in (used, result, featured):
            self.assertFalse(SUMMON_ONE_FREE.match_template(image))
        self.assertTrue(SUMMON_FREE_UNAVAILABLE.match_template(used))
        self.assertFalse(SUMMON_FREE_UNAVAILABLE.match_template(available))
        self.assertTrue(SUMMON_RESULT_BACK.match_template_color(result))
        self.assertFalse(SUMMON_RESULT_BACK.match_template(available))
        # Selected (two different scroll positions) and unselected tabs.
        for image in (available, used, featured):
            self.assertTrue(GACHA_STANDARD_TAB.match_template_color(image))
        self.assertFalse(GACHA_STANDARD_TAB.match_template(result))


class EventDailyParsingTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")
        self.task = object.__new__(EpicRoadDaily)

    def test_live_english_ocr_reads_four_incomplete_daily_rows(self):
        results = Ocr(
            EPIC_PATH_TASK_LIST, lang="en", name="EpicRoadDailyTest"
        ).detect_and_ocr(load("epic_road_daily"))
        rows = self.task._daily_rows(results)
        self.assertIsNotNone(rows)
        self.assertEqual(set(rows), EpicRoadDaily.DAILY_TASKS)
        self.assertTrue(all(state == "incomplete" for state, _ in rows.values()))

    def test_pending_incomplete_and_received_rows_are_distinct(self):
        states = {
            ("arena", 3): "incomplete",
            ("arena", 5): "pending",
            ("stamina", 100): "received",
            ("stamina", 200): "incomplete",
        }
        rows = self.task._daily_rows(synthetic_daily_rows(states))
        self.assertIsNotNone(rows)
        self.assertEqual(
            {key: state for key, (state, _) in rows.items()}, states
        )

    def test_unknown_or_inconsistent_controls_fail_closed(self):
        states = {identity: "incomplete" for identity in EpicRoadDaily.DAILY_TASKS}
        good = synthetic_daily_rows(states)
        # A Go button on a completed task must not be treated as a claim.
        altered = [r for r in good if r.ocr_text != "Go"]
        altered.append(ocr_row("Go", (976, 228, 1006, 253)))
        self.assertIsNone(self.task._daily_rows(altered))

        missing = [r for r in good if r.box[1] >= 308]
        self.assertIsNone(self.task._daily_rows(missing))

        unknown = [
            ocr_row("Mystery action", (976, 228, 1060, 253))
            if r.ocr_text == "Go" and r.box[1] < 290 else r
            for r in good
        ]
        self.assertIsNone(self.task._daily_rows(unknown))

    def test_received_row_without_text_control_requires_completed_counter(self):
        states = {
            ("arena", 3): "received",
            ("arena", 5): "incomplete",
            ("stamina", 100): "incomplete",
            ("stamina", 200): "incomplete",
        }
        rows = self.task._daily_rows(synthetic_daily_rows(states))
        self.assertIsNotNone(rows)
        self.assertEqual(rows[("arena", 3)][0], "received")


class EventDailyFlowTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")
        self.clock = ControlledClock()
        self.clock.__enter__()
        self.addCleanup(self.clock.__exit__)

    def _journey_worker(self, frames):
        worker = object.__new__(JourneyCheckIn)
        frame_ref = {"index": -1, "frame": {}}

        class Device:
            def screenshot(self):
                frame_ref["index"] += 1
                if frame_ref["index"] >= len(frames):
                    raise AssertionError("Journey replay exhausted")
                frame_ref["frame"] = frames[frame_ref["index"]]
                self.image = None
                clock.advance(0.5)

            image = None

        worker.device = Device()
        clock = self.clock
        worker.handle_touch_to_close = lambda interval=0: bool(
            frame_ref["frame"].get("popup")
        )
        worker.handle_network_error = lambda interval=5: False
        worker.appear = lambda button, interval=0, **kwargs: bool(
            frame_ref["frame"].get("claimable")
        )
        return worker, frame_ref

    def test_journey_waits_for_popup_to_close_and_confirms_highlight_gone(self):
        frames = [
            {"claimable": True},
            {"claimable": True, "popup": True},
            {"claimable": False},
            {"claimable": False},
            {"claimable": False},
            {"claimable": False},
        ]
        worker, _ = self._journey_worker(frames)
        self.assertTrue(worker._wait_for_highlight())
        self.assertTrue(worker._wait_for_claim_confirmation())

    def test_journey_never_confirms_while_highlight_remains(self):
        worker, _ = self._journey_worker([{"claimable": True}] * 40)
        self.assertFalse(worker._wait_for_claim_confirmation())

    def test_journey_no_highlight_is_reported_as_no_available_reward(self):
        worker, _ = self._journey_worker([{"claimable": False}] * 22)
        self.assertFalse(worker._wait_for_highlight())

    def _epic_worker(self, frames):
        worker = object.__new__(EpicRoadDaily)
        state = {"index": -1, "frame": {}, "clicks": []}

        class Device:
            def screenshot(self):
                state["index"] += 1
                if state["index"] >= len(frames):
                    raise AssertionError(
                        f"EpicRoad replay exhausted: {state['clicks']}"
                    )
                state["frame"] = frames[state["index"]]
                clock.advance(0.5)

            def click(self, button):
                state["clicks"].append((state["index"], button.name))
                clock.advance(0.1)

        worker.device = Device()
        clock = self.clock
        worker.handle_touch_to_close = lambda interval=0: bool(
            state["frame"].get("popup")
        )
        worker.handle_network_error = lambda interval=5: False
        worker.match_template_color = lambda button, **kwargs: bool(
            state["frame"].get("dialog", True)
        )
        worker._read_rows = lambda: (
            {key: (value, (904, 0, 1080, 1)) for key, value in rows.items()}
            if (rows := state["frame"].get("rows")) is not None
            else None
        )
        return worker, state

    def test_epic_road_claims_only_completed_row_and_waits_for_receipt(self):
        before = {
            ("arena", 3): "incomplete",
            ("arena", 5): "incomplete",
            ("stamina", 100): "pending",
            ("stamina", 200): "incomplete",
        }
        after = {**before, ("stamina", 100): "received"}
        frames = [
            {"dialog": True, "rows": before},
            {"dialog": False, "popup": True},
            {"dialog": True, "rows": after},
            {"dialog": True, "rows": after},
        ]
        worker, state = self._epic_worker(frames)
        self.assertEqual(worker._claim_daily_rewards(), (True, False))
        self.assertEqual(
            state["clicks"], [(0, "EPIC_ROAD_CLAIM_stamina_100")]
        )

    def test_epic_road_claims_multiple_rows_and_reports_all_done(self):
        first = {
            ("arena", 3): "pending",
            ("arena", 5): "pending",
            ("stamina", 100): "pending",
            ("stamina", 200): "pending",
        }
        second = {**first, ("arena", 3): "received"}
        third = {**second, ("arena", 5): "received"}
        fourth = {**third, ("stamina", 100): "received"}
        final = {**fourth, ("stamina", 200): "received"}
        frames = [
            {"dialog": True, "rows": first},
            {"dialog": False, "popup": True},
            {"dialog": True, "rows": second},
            {"dialog": True, "rows": second},
            {"dialog": False, "popup": True},
            {"dialog": True, "rows": third},
            {"dialog": True, "rows": third},
            {"dialog": False, "popup": True},
            {"dialog": True, "rows": fourth},
            {"dialog": True, "rows": fourth},
            {"dialog": False, "popup": True},
            {"dialog": True, "rows": final},
            {"dialog": True, "rows": final},
        ]
        worker, state = self._epic_worker(frames)
        self.assertEqual(worker._claim_daily_rewards(), (True, True))
        self.assertEqual(
            [name for _, name in state["clicks"]],
            [
                "EPIC_ROAD_CLAIM_arena_3",
                "EPIC_ROAD_CLAIM_arena_5",
                "EPIC_ROAD_CLAIM_stamina_100",
                "EPIC_ROAD_CLAIM_stamina_200",
            ],
        )


class EventDailyConfigTests(unittest.TestCase):
    def test_new_tasks_have_independent_scheduler_switches_and_action_toggles(self):
        menu = json.loads(
            (ROOT / "module/config/argument/menu.json").read_text(encoding="utf-8")
        )
        tasks = menu["Daily"]["tasks"]
        self.assertIn("JourneyCheckIn", tasks)
        self.assertIn("EpicRoadDaily", tasks)
        args = json.loads(
            (ROOT / "module/config/argument/args.json").read_text(encoding="utf-8")
        )
        for task, action in (
            ("JourneyCheckIn", "ClaimDailyReward"),
            ("EpicRoadDaily", "ClaimDailyRewards"),
        ):
            with self.subTest(task=task):
                self.assertIs(args[task]["Scheduler"]["Enable"]["value"], False)
                self.assertEqual(
                    args[task]["Scheduler"]["Command"]["value"], task
                )
                self.assertIs(args[task][task][action]["value"], True)


if __name__ == "__main__":
    unittest.main()
