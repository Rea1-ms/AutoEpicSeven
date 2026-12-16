"""English Arena weekly reward selection and Receive button."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2

from module.config import server

import tasks.base.page  # noqa: F401,E402

from tasks.arena.assets.assets_arena_weekly_rewards import (  # noqa: E402
    WEEKLY_REWARDS_CLAIM,
    WEEKLY_REWARDS_MYSTIC,
    WEEKLY_REWARDS_MYSTIC_SELECTED,
    WEEKLY_REWARDS_SKYSTONE,
    WEEKLY_REWARDS_SKYSTONE_SELECTED,
)
from tasks.arena.weekly_rewards import ArenaWeeklyRewardsMixin  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class WeeklyRewardTask(ArenaWeeklyRewardsMixin):
    def __init__(self, image, reward="Skystone", claim_enabled=True):
        self.image = image
        self.actions = []
        self.config = SimpleNamespace(
            Arena_WeeklyReward=reward,
            Arena_ClaimWeeklyRewards=claim_enabled,
        )
        self.device = SimpleNamespace(click=lambda button: self.actions.append(button.name))

    def appear(self, button, interval=0, similarity=0.85):
        return bool(button.match_template(self.image, similarity=similarity))

    def match_template_color(self, button, interval=0, similarity=0.85, threshold=30):
        return bool(
            button.match_template_color(
                self.image, similarity=similarity, threshold=threshold
            )
        )

    def appear_then_click(self, button, interval=5, similarity=0.85):
        if self.appear(button, similarity=similarity):
            self.device.click(button)
            return True
        return False


class EnglishWeeklyRewardTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")
        self.skystone = load("arena_weekly_skystone")
        self.mystic = load("arena_weekly_mystic")

    def test_popup_rewards_selection_borders_and_receive_are_readable(self):
        for image in (self.skystone, self.mystic):
            self.assertTrue(WEEKLY_REWARDS_SKYSTONE.match_template_color(image))
            self.assertTrue(WEEKLY_REWARDS_MYSTIC.match_template_color(image))
            self.assertTrue(WEEKLY_REWARDS_CLAIM.match_template_color(image))
        self.assertTrue(WEEKLY_REWARDS_SKYSTONE_SELECTED.match_template_color(self.skystone))
        self.assertFalse(WEEKLY_REWARDS_MYSTIC_SELECTED.match_template_color(self.skystone))
        self.assertTrue(WEEKLY_REWARDS_MYSTIC_SELECTED.match_template_color(self.mystic))
        self.assertFalse(WEEKLY_REWARDS_SKYSTONE_SELECTED.match_template_color(self.mystic))

    def test_skystone_setting_claims_after_skystone_selected(self):
        task = WeeklyRewardTask(self.skystone, reward="Skystone")
        self.assertTrue(task._handle_weekly_rewards_popup())
        self.assertEqual(task.actions, ["WEEKLY_REWARDS_CLAIM"])

    def test_mystic_setting_claims_after_mystic_selected(self):
        task = WeeklyRewardTask(self.mystic, reward="MysticMedals")
        self.assertTrue(task._handle_weekly_rewards_popup())
        self.assertEqual(task.actions, ["WEEKLY_REWARDS_CLAIM"])

    def test_switching_from_mystic_to_skystone_selects_before_claiming(self):
        task = WeeklyRewardTask(self.mystic, reward="Skystone")
        self.assertTrue(task._handle_weekly_rewards_popup())
        self.assertEqual(task.actions, ["WEEKLY_REWARDS_SKYSTONE"])
        task.image = self.skystone
        self.assertTrue(task._handle_weekly_rewards_popup())
        self.assertEqual(task.actions, ["WEEKLY_REWARDS_SKYSTONE", "WEEKLY_REWARDS_CLAIM"])

    def test_disabled_weekly_reward_toggle_never_selects_or_claims(self):
        task = WeeklyRewardTask(self.skystone, reward="Skystone", claim_enabled=False)
        self.assertFalse(task._handle_weekly_rewards_popup())
        self.assertEqual(task.actions, [])


if __name__ == "__main__":
    unittest.main()
