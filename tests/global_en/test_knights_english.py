"""English Guild screens and regression checks for the Knights fixes."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2

from module.config import server

import tasks.base.page  # noqa: F401,E402

from tasks.base.assets.assets_base_popup import POPUP_CONFIRM, TOUCH_TO_CLOSE  # noqa: E402
from tasks.knights.assets.assets_knights_activity_entries import (  # noqa: E402
    ACTIVITY_PANEL_CHECK,
    SUPPORT_TAB_ENTRY,
)
from tasks.knights.assets.assets_knights_activity_support_active import (  # noqa: E402
    BEGGINER_PENGUIN,
    ITEM_SEARCH,
    LOWER_LEVEL_FAIRY_FLOWER,
    SUPPORT_ACTION,
    SUPPORT_COMPLETE,
)
from tasks.knights.assets.assets_knights_activity_support_entry import SUPPORT_CHECK  # noqa: E402
from tasks.knights.assets.assets_knights_gvg import KNIGHTS_CREST  # noqa: E402
from tasks.knights.assets.assets_knights_main_page import (  # noqa: E402
    KNIGHTS_ACTIVITY_ENTRY,
    KNIGHTS_CHECK,
    TEAM_BATTLE_OPENING,
    WEEKLY_REWARDS,
    WORLD_BOSS_CHECK,
)
from tasks.knights.assets.assets_knights_activity_weekly_task_entry import (  # noqa: E402
    WEEKLY_TASK_CHECK,
    WEEKLY_TASK_ENTRY,
)
from tasks.knights.assets.assets_knights_activity_support_active import ACTION_SEARCH  # noqa: E402
from tasks.knights.support import KnightsSupportMixin  # noqa: E402
from tasks.knights.team_battle import KnightsTeamBattleMixin  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class EnglishGuildScreenTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")

    def test_guild_home_and_activity_tabs_use_english_templates(self):
        home = load("guild_home")
        aid = load("guild_aid")
        weekly = load("guild_weekly_mission")
        self.assertTrue(KNIGHTS_CHECK.match_template_color(home))
        self.assertTrue(KNIGHTS_ACTIVITY_ENTRY.match_template_color(home))
        self.assertTrue(TEAM_BATTLE_OPENING.match_template(home))
        self.assertTrue(WEEKLY_REWARDS.match_template_color(home))
        self.assertTrue(SUPPORT_CHECK.match_template_color(aid))
        self.assertTrue(ACTIVITY_PANEL_CHECK.match_template_color(aid))
        self.assertTrue(SUPPORT_TAB_ENTRY.match_template_color(aid))
        self.assertTrue(WEEKLY_TASK_CHECK.match_template_color(weekly))
        self.assertTrue(WEEKLY_TASK_ENTRY.match_template_color(weekly))

    def test_world_boss_page_marker_is_recognized(self):
        self.assertTrue(
            WORLD_BOSS_CHECK.match_template(load("guild_world_boss_home"))
        )
        self.assertFalse(WORLD_BOSS_CHECK.match_template(load("guild_home")))

    def test_guild_war_redirect_popup_and_defense_screen(self):
        popup = load("guild_war_redirect")
        defense = load("guild_war_defense")
        self.assertTrue(TOUCH_TO_CLOSE.match_template(popup))
        self.assertFalse(POPUP_CONFIRM.match_template(popup))
        self.assertTrue(KNIGHTS_CREST.match_template(defense))

        task = object.__new__(KnightsTeamBattleMixin)
        task.device = SimpleNamespace(
            image=defense, stuck_record_add=lambda *args, **kwargs: None
        )
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        status = task._ocr_knights_crest()
        self.assertIsNotNone(status)
        self.assertEqual(status.to_counter(), "3/3")

    def test_expanded_support_search_finds_shifted_later_rows(self):
        wrappers = [SUPPORT_ACTION, SUPPORT_COMPLETE, LOWER_LEVEL_FAIRY_FLOWER, BEGGINER_PENGUIN]
        previous = {wrapper: [button.search for button in wrapper.iter_buttons()] for wrapper in wrappers}
        try:
            task = object.__new__(KnightsSupportMixin)
            task._prepare_support_search_area()
            self.assertEqual(SUPPORT_ACTION.search, ACTION_SEARCH.search)
            self.assertEqual(BEGGINER_PENGUIN.search, ITEM_SEARCH.search)
            image = load("guild_aid_after_first_donation")
            actions = SUPPORT_ACTION.match_multi_template(image, threshold=40)
            penguins = BEGGINER_PENGUIN.match_multi_template(image, threshold=30)
            self.assertGreaterEqual(len(actions), 3)
            self.assertEqual(len(penguins), 2)
        finally:
            for wrapper in wrappers:
                for button, original in zip(wrapper.iter_buttons(), previous[wrapper]):
                    button.search = original

    def test_first_aid_screen_has_four_action_buttons(self):
        wrappers = [SUPPORT_ACTION, SUPPORT_COMPLETE, LOWER_LEVEL_FAIRY_FLOWER, BEGGINER_PENGUIN]
        previous = {wrapper: [button.search for button in wrapper.iter_buttons()] for wrapper in wrappers}
        try:
            task = object.__new__(KnightsSupportMixin)
            task._prepare_support_search_area()
            image = load("guild_aid")
            actions = SUPPORT_ACTION.match_multi_template(image, threshold=40)
            penguins = BEGGINER_PENGUIN.match_multi_template(image, threshold=30)
            self.assertEqual(len(actions), 4)
            self.assertEqual(len(penguins), 2)
        finally:
            for wrapper in wrappers:
                for button, original in zip(wrapper.iter_buttons(), previous[wrapper]):
                    button.search = original


if __name__ == "__main__":
    unittest.main()
