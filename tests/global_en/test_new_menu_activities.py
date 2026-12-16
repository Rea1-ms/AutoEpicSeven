"""New English activities: templates, button states, and config wiring."""

import json
import unittest
from pathlib import Path

import cv2

from module.config import server

import tasks.base.page  # noqa: F401,E402

from module.config.config_generated import GeneratedConfig  # noqa: E402
from module.ocr.ocr import Ocr  # noqa: E402
from tasks.artera_idle_forge.artera_idle_forge import (  # noqa: E402
    DEFAULT_STRIKE_COUNT,
    MAX_STRIKE_COUNT,
    resolve_strike_count,
)
from tasks.artera_idle_forge.assets.assets_artera_idle_forge import (  # noqa: E402
    ARTERA_FORGE_LEVEL_UP,
    ARTERA_IDLE_FORGE_CHECK,
    ARTERA_IDLE_FORGE_ENTRY,
    ARTERA_STRIKE,
)
from tasks.golden_destiny.assets.assets_golden_destiny import (  # noqa: E402
    GOLDEN_DESTINY_CHECK,
    GOLDEN_DESTINY_ENTRY,
    OCR_GOLDEN_DESTINY_SUMMON,
)
from tasks.golden_destiny.golden_destiny import parse_summon_state  # noqa: E402
from tasks.shadow_company.assets.assets_shadow_company import (  # noqa: E402
    SHADOW_COMPANY_CHECK,
    SHADOW_COMPANY_ENTRY,
    SHADOW_RECEIVE_REWARD_TITLE,
    SHADOW_REQUEST_REWARDS_TAB,
)
from tasks.shadow_company.shadow_company import ShadowCompany  # noqa: E402


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class NewActivityTemplateTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")
        self.lobby = load("lobby_new_events")

    def test_golden_destiny_entry_and_page_markers(self):
        self.assertTrue(GOLDEN_DESTINY_ENTRY.match_template(self.lobby))
        self.assertFalse(GOLDEN_DESTINY_ENTRY.match_template(load("golden_destiny_available")))
        for name in ("golden_destiny_available", "golden_destiny_used"):
            self.assertTrue(GOLDEN_DESTINY_CHECK.match_template(load(name)), name)
        self.assertFalse(GOLDEN_DESTINY_CHECK.match_template(self.lobby))

    def test_golden_destiny_summon_button_is_free_only_when_label_says_so(self):
        available = load("golden_destiny_available")
        used = load("golden_destiny_used")
        text_available = Ocr(
            OCR_GOLDEN_DESTINY_SUMMON, lang="en", name="GoldenDestinySummon"
        ).ocr_single_line(available)
        text_used = Ocr(
            OCR_GOLDEN_DESTINY_SUMMON, lang="en", name="GoldenDestinySummon"
        ).ocr_single_line(used)
        self.assertEqual(parse_summon_state(text_available), "free", text_available)
        self.assertEqual(parse_summon_state(text_used), "paid", text_used)
        self.assertEqual(parse_summon_state("Fre sumon"), "free")
        self.assertEqual(parse_summon_state("50 Summon x1"), "paid")
        self.assertIsNone(parse_summon_state(""))
        self.assertIsNone(parse_summon_state("???"))

    def test_shadow_company_entry_tab_and_popup_markers(self):
        self.assertTrue(
            SHADOW_COMPANY_ENTRY.match_template(load("shadow_company_battle_entry"))
        )
        self.assertFalse(SHADOW_COMPANY_ENTRY.match_template(self.lobby))
        for name in ("shadow_company_rewards", "shadow_company_claimed",
                     "shadow_company_request_list", "shadow_company_locked"):
            self.assertTrue(SHADOW_COMPANY_CHECK.match_template(load(name)), name)
        for name in ("shadow_company_rewards", "shadow_company_request_list"):
            self.assertTrue(SHADOW_REQUEST_REWARDS_TAB.match_template(load(name)), name)
        self.assertTrue(
            SHADOW_RECEIVE_REWARD_TITLE.match_template(
                load("shadow_company_reward_popup")
            )
        )
        self.assertFalse(
            SHADOW_RECEIVE_REWARD_TITLE.match_template(load("shadow_company_rewards"))
        )

    def test_shadow_company_reward_columns_are_in_screen_bounds(self):
        task = object.__new__(ShadowCompany)
        self.assertEqual(len(ShadowCompany.REWARD_COLUMN_X), 7)
        for column in range(len(ShadowCompany.REWARD_COLUMN_X)):
            left, top, right, bottom = task._reward_button(column).area
            self.assertGreaterEqual(left, 0)
            self.assertGreaterEqual(top, 0)
            self.assertLessEqual(right, 1280)
            self.assertLessEqual(bottom, 720)

    def test_artera_templates_and_strike_count_validation(self):
        self.assertTrue(ARTERA_IDLE_FORGE_ENTRY.match_template(self.lobby))
        for name in ("artera_idle_forge", "artera_idle_forge_spent",
                     "artera_idle_forge_crafted"):
            image = load(name)
            self.assertTrue(ARTERA_IDLE_FORGE_CHECK.match_template(image), name)
            self.assertTrue(ARTERA_STRIKE.match_template(image), name)
        self.assertFalse(ARTERA_IDLE_FORGE_CHECK.match_template(self.lobby))
        level_up = load("artera_idle_forge_level_up")
        self.assertTrue(ARTERA_FORGE_LEVEL_UP.match_template(level_up))
        self.assertFalse(ARTERA_FORGE_LEVEL_UP.match_template(self.lobby))
        self.assertEqual(resolve_strike_count(30), 30)
        self.assertEqual(resolve_strike_count("12"), 12)
        self.assertEqual(resolve_strike_count(-5), 0)
        self.assertEqual(resolve_strike_count(9999), MAX_STRIKE_COUNT)
        self.assertEqual(resolve_strike_count("bad"), DEFAULT_STRIKE_COUNT)
        self.assertEqual(resolve_strike_count(None), DEFAULT_STRIKE_COUNT)


class NewActivityConfigTests(unittest.TestCase):
    def test_new_tasks_are_wired_into_daily_menu_and_config(self):
        menu = json.loads(
            (ROOT / "module/config/argument/menu.json").read_text(encoding="utf-8")
        )
        for task in ("GoldenDestiny", "ShadowCompany", "ArteraIdleForge"):
            self.assertIn(task, menu["Daily"]["tasks"])
        template = json.loads(
            (ROOT / "config/template.json").read_text(encoding="utf-8")
        )
        args = json.loads(
            (ROOT / "module/config/argument/args.json").read_text(encoding="utf-8")
        )
        for task, option in (
            ("GoldenDestiny", "ClaimFreeSummon"),
            ("ShadowCompany", "ClaimRequestRewards"),
            ("ArteraIdleForge", "StrikeCount"),
        ):
            self.assertFalse(template[task]["Scheduler"]["Enable"])
            self.assertEqual(template[task]["Scheduler"]["Command"], task)
            self.assertIn(option, args[task][task])
        self.assertTrue(template["GoldenDestiny"]["GoldenDestiny"]["ClaimFreeSummon"])
        self.assertTrue(template["ShadowCompany"]["ShadowCompany"]["ClaimRequestRewards"])
        self.assertEqual(template["ArteraIdleForge"]["ArteraIdleForge"]["StrikeCount"], 30)
        self.assertTrue(GeneratedConfig.GoldenDestiny_ClaimFreeSummon)
        self.assertTrue(GeneratedConfig.ShadowCompany_ClaimRequestRewards)
        self.assertEqual(GeneratedConfig.ArteraIdleForge_StrikeCount, 30)

    def test_new_tasks_have_names_and_option_help_in_all_ui_languages(self):
        for language in ("zh-CN", "zh-TW", "en-US", "ja-JP", "es-ES", "ru-RU"):
            words = json.loads(
                (ROOT / "module/config/i18n" / f"{language}.json").read_text(
                    encoding="utf-8"
                )
            )
            for task, option in (
                ("GoldenDestiny", "ClaimFreeSummon"),
                ("ShadowCompany", "ClaimRequestRewards"),
                ("ArteraIdleForge", "StrikeCount"),
            ):
                self.assertTrue(words["Task"][task]["name"], (language, task))
                self.assertTrue(words["Task"][task]["help"], (language, task))
                self.assertTrue(words[task]["_info"]["name"], (language, task))
                self.assertTrue(words[task][option]["name"], (language, task))
                self.assertTrue(words[task][option]["help"], (language, task))


if __name__ == "__main__":
    unittest.main()
