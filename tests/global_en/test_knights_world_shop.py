"""English World Boss and Member Shop templates and decoding."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2

from module.config import server

import tasks.base.page  # noqa: F401,E402

from tasks.base.assets.assets_base_page import BACK  # noqa: E402
from tasks.knights.assets.assets_knights_main_page import WORLD_BOSS_CHECK  # noqa: E402
from tasks.knights.assets.assets_knights_shop_actions import (  # noqa: E402
    SHOP_PURCHASE_CANCEL,
)
from tasks.knights.assets.assets_knights_shop_entries import SHOP_CHECK  # noqa: E402
from tasks.knights.assets.assets_knights_world_boss_flow import (  # noqa: E402
    AUTO_CONFIG,
    BATTLE_RESULT_CONFIRM,
    BATTLE_START,
    CHOOSE_TEAM,
    FORM_A_TEAM,
    OPEN_ALL_BOX,
    OPEN_ALL_BOX_CONFIRM,
    SUPPORTERS_AUTO_ASSIGN,
    SUPPORTERS_MANAGEMENT_CHECK,
)
from tasks.knights.assets.assets_knights_activity_weekly_task_entry import (  # noqa: E402
    WEEKLY_TASK_CHECK,
    WEEKLY_TASK_GO,
)
from tasks.knights.shop import ITEMS, KnightsShopMixin, parse_stock  # noqa: E402
from tasks.store.assets.assets_store_actions import (  # noqa: E402
    BUY_CONFIRM_MULTI,
    BUY_CONFIRM_SINGLE,
    BUY_MAX,
    BUY_MIN,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class ShopTask(KnightsShopMixin):
    def appear(self, asset, **kwargs):
        return asset.match_template(self.device.image)


class EnglishWorldBossTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")

    def test_world_boss_flow_markers_match_english_screens(self):
        home = load("guild_world_boss_supporters_ready")
        select = load("guild_world_boss_select_supporters")
        setup = load("guild_world_boss_formation")
        result = load("guild_world_boss_result")
        rank_reward = load("guild_world_boss_rank_reward")
        reward_open = load("guild_world_boss_rank_reward_open")
        confirm = load("guild_world_boss_result_confirm")

        self.assertTrue(WORLD_BOSS_CHECK.match_template(home))
        self.assertTrue(CHOOSE_TEAM.match_template(home))
        self.assertTrue(CHOOSE_TEAM.match_template_luma(home))
        self.assertTrue(CHOOSE_TEAM.match_color(home, threshold=30))
        self.assertTrue(FORM_A_TEAM.match_template(select))
        self.assertTrue(AUTO_CONFIG.match_template(setup))
        self.assertTrue(BATTLE_START.match_template(setup))
        self.assertTrue(BATTLE_RESULT_CONFIRM.match_template(result))
        self.assertTrue(OPEN_ALL_BOX.match_template(rank_reward))
        self.assertTrue(OPEN_ALL_BOX_CONFIRM.match_template(reward_open))
        self.assertTrue(BATTLE_RESULT_CONFIRM.match_template(confirm))

    def test_supporters_management_templates_match_english_screen(self):
        management = load("guild_world_boss_supporters_mgmt")
        self.assertTrue(SUPPORTERS_MANAGEMENT_CHECK.match_template(management))
        self.assertTrue(SUPPORTERS_AUTO_ASSIGN.match_template(management))

    def test_supporters_tabs_cover_five_elements(self):
        from tasks.knights.world_boss import KnightsWorldBossMixin

        self.assertEqual(len(KnightsWorldBossMixin.WORLD_BOSS_SUPPORTER_TAB_X), 5)
        self.assertEqual(
            list(KnightsWorldBossMixin.WORLD_BOSS_SUPPORTER_TAB_X),
            sorted(KnightsWorldBossMixin.WORLD_BOSS_SUPPORTER_TAB_X),
        )

    def test_supporter_helper_visits_five_elements_and_auto_assigns(self):
        from tasks.knights import world_boss as world_boss_module
        from tasks.knights.world_boss import KnightsWorldBossMixin

        class Device:
            def __init__(self):
                self.clicks = []

            def click(self, button):
                self.clicks.append(button)

            def click_record_remove(self, button):
                pass

            def screenshot(self):
                pass

        class InstantTimer:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                return self

            def reached(self):
                return True

        task = object.__new__(KnightsWorldBossMixin)
        task.device = Device()
        task.appear = lambda asset, **kwargs: True
        with patch.object(world_boss_module, "Timer", InstantTimer):
            self.assertTrue(task._configure_world_boss_supporters())

        tab_clicks = [
            button for button in task.device.clicks
            if button.name.startswith("WorldBossSupporterTab")
        ]
        self.assertEqual(
            [button.name for button in tab_clicks],
            [f"WorldBossSupporterTab{index}" for index in range(5)],
        )
        self.assertEqual(task.device.clicks.count(SUPPORTERS_AUTO_ASSIGN), 5)
        self.assertEqual(task.device.clicks.count(BACK), 1)
        self.assertEqual(len(task.device.clicks), 11)

    def test_english_weekly_go_buttons_map_to_three_rows(self):
        from tasks.knights.weekly_task import KnightsWeeklyTaskMixin

        image = load("guild_weekly_mission")
        self.assertTrue(WEEKLY_TASK_CHECK.match_template(image))
        buttons = WEEKLY_TASK_GO.match_multi_template(image, similarity=0.85)
        self.assertEqual(len(buttons), 3)
        task = object.__new__(KnightsWeeklyTaskMixin)
        self.assertEqual(
            sorted(task._weekly_go_row(button) for button in buttons), [0, 1, 2]
        )


class EnglishMemberShopTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")
        self._old_appear = None

    def test_shop_page_template(self):
        self.assertTrue(SHOP_CHECK.match_template(load("guild_shop_head")))

    def test_icon_templates_decode_all_supported_english_cards(self):
        expected = {
            "guild_shop_scan0": {
                "CONVERSION_GEM_CHEST": (2, 40),
            },
            "guild_shop_scan1": {
                "EPIC_SPIRIT_BLOOM": (10, 600),
            },
            "guild_shop_scan2": {
                "MYSTIC_MEDALS": (1, 200),
                "GOLD_TRANSMIT_STONE": (2, 300),
                "MOLAGORA": (5, 250),
                "NATURE_CONNECTION": (5, 100),
            },
            "guild_shop_scan3": {
                "FIRE_CONNECTION": (5, 100),
                "ICE_CONNECTION": (5, 100),
            },
            "guild_shop_scan5": {
                "EPIC_CATALYST_CHEST": (5, 150),
                "REFORGE_MATERIAL_CHEST": (4, 450),
            },
            "guild_shop_scan13": {
                "RARE_CATALYST_CHEST": (12, 30),
                "CATALYST_CHEST": (10, 180),
            },
            "guild_shop_head": {
                "EQUIPMENT_RESET_STONE": (1, 120),
                "ACCESSORY_RESET_STONE": (1, 150),
            },
        }
        task = ShopTask()
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        for fixture, items in expected.items():
            task.device = SimpleNamespace(image=load(fixture))
            self.assertTrue(task._shop_content_ready(), fixture)
            for option_name, (remaining, price) in items.items():
                item = next(
                    item for item in ITEMS if item.asset.name == option_name
                )
                cards = task._cards(item)
                self.assertIsNotNone(cards, option_name)
                self.assertEqual(len(cards), 1, option_name)
                self.assertEqual(
                    (cards[0].remaining, cards[0].price, cards[0].active),
                    (remaining, price, True),
                    option_name,
                )

    def test_icons_survive_scrolling_where_english_titles_are_marquee(self):
        task = ShopTask()
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        task.device = SimpleNamespace(image=load("guild_shop_scrolled"))
        self.assertTrue(task._on_shop())
        self.assertTrue(task._shop_content_ready())
        for option_name, (remaining, price) in {
            "EQUIPMENT_RESET_STONE": (1, 120),
            "ACCESSORY_RESET_STONE": (1, 150),
            "CONVERSION_GEM_CHEST": (2, 40),
        }.items():
            item = next(item for item in ITEMS if item.asset.name == option_name)
            cards = task._cards(item)
            self.assertEqual(len(cards), 1, option_name)
            self.assertEqual((cards[0].remaining, cards[0].price), (remaining, price))

    def test_purchase_dialogs_use_english_templates(self):
        single = load("guild_shop_dialog_single")
        multi = load("guild_shop_dialog_multi")
        self.assertTrue(BUY_CONFIRM_SINGLE.match_template(single))
        self.assertFalse(BUY_CONFIRM_MULTI.match_template(single))
        self.assertTrue(BUY_CONFIRM_MULTI.match_template(multi))
        self.assertTrue(BUY_MIN.match_template(multi))
        self.assertTrue(BUY_MAX.match_template(multi))
        self.assertTrue(SHOP_PURCHASE_CANCEL.match_template(multi))

    def test_parse_stock_tolerates_ocr_bracket_artifacts_only(self):
        self.assertEqual(parse_stock("(2/2)"), (2, 2))
        self.assertEqual(parse_stock("（12/12）"), (12, 12))
        for invalid in ("G/10", "6/5", "1/50", "1/5abc", "O/5"):
            self.assertIsNone(parse_stock(invalid), invalid)


if __name__ == "__main__":
    unittest.main()
