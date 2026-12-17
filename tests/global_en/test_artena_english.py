"""Initial English adapter coverage for Artena's Idle Forge."""

import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np

from module.config import server

from tasks.activity import calendar
from tasks.activity.artena_forge import ArtenaForge
from tasks.activity.assets.assets_activity_artena_forge import (
    ARTENA_BOX,
    ARTENA_CHECK,
    ARTENA_DAILY,
    ARTENA_DAILY_CHECK,
    ARTENA_DELIVERY,
    ARTENA_DISMISS,
    ARTENA_FULL,
    ARTENA_INFO,
    ARTENA_LEVEL_UP,
    ARTENA_NOTICE,
    ARTENA_ORDERS,
    ARTENA_QUEST,
    ARTENA_QUEST_READY,
    ARTENA_SELL,
    ARTENA_UPGRADES,
    MAIN_GOTO_ARTENA,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class EnglishArtenaTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(server.set_lang, server.lang)
        server.set_lang("global_en")

    def test_english_lobby_and_forge_templates(self):
        lobby = load("artena_forge_lobby")
        self.assertTrue(MAIN_GOTO_ARTENA.match_template_color(lobby))
        home = load("artena_forge_home")
        self.assertTrue(ARTENA_CHECK.match_template_color(home))
        self.assertTrue(ARTENA_INFO.match_template_color(home))
        self.assertTrue(ARTENA_FULL.match_template_color(home))

    def test_english_upgrade_panel_choices(self):
        image = load("artena_forge_upgrade_panel")
        self.assertTrue(ARTENA_UPGRADES.match_template_color(image))
        task = object.__new__(ArtenaForge)
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        task.device = SimpleNamespace(image=image)
        self.assertEqual(
            [choice.name for choice in task._upgrade_choice()],
            ["ARTENA_POWER", "ARTENA_SPEED", "ARTENA_DOUBLE", "ARTENA_BAG"],
        )

    def test_english_storage_box_templates(self):
        image = load("artena_forge_box")
        for asset in (ARTENA_BOX, ARTENA_SELL, ARTENA_DISMISS):
            self.assertTrue(asset.match_template_color(image), asset.name)

    def test_english_production_rate_and_box_value(self):
        task = object.__new__(ArtenaForge)
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        task.device = SimpleNamespace(image=load("artena_forge_home"))
        self.assertEqual(
            task._production(), {"hit_rate": 12.43, "box_value": 200.0}
        )

    def test_english_forge_level_up_templates(self):
        image = load("artena_forge_level_up")
        self.assertTrue(ARTENA_LEVEL_UP.match_template_color(image))
        self.assertTrue(ARTENA_DISMISS.match_template_color(image))

    def test_english_daily_delivery_and_ready_quest_templates(self):
        daily = load("artena_forge_daily")
        for asset in (ARTENA_DAILY, ARTENA_DAILY_CHECK, ARTENA_DELIVERY):
            self.assertTrue(asset.match_template_color(daily), asset.name)
        state = load("artena_forge_level5_home")
        for asset in (ARTENA_NOTICE, ARTENA_ORDERS, ARTENA_QUEST, ARTENA_QUEST_READY):
            self.assertTrue(asset.match_template_color(state), asset.name)

    def test_english_activity_window_is_limited_to_adapted_modes(self):
        config = SimpleNamespace(Emulator_PackageName="OVERSEA-Play")
        at = datetime.fromisoformat("2026-12-10T20:00:00+08:00")
        special = calendar.active_activities(
            config, at, task="SpecialActivity", assets_lang="global_en"
        )
        self.assertEqual([event.mode for event in special], ["artena_idle_forge"])
        self.assertEqual(
            calendar.active_activities(
                config, at, task="LimitedActivity", assets_lang="global_en"
            ),
            (),
        )

    def test_english_countdown_parser(self):
        task = object.__new__(ArtenaForge)
        task.config = SimpleNamespace(Emulator_GameLanguage="en")
        task.device = SimpleNamespace(image=np.zeros((720, 1280, 3), dtype=np.uint8))
        with patch("tasks.activity.artena_forge.Ocr") as ocr:
            ocr.return_value.ocr_single_line.return_value = "43d 6h 13m left"
            self.assertEqual(task._play_time(), 3132780)
        with patch("tasks.activity.artena_forge.Ocr") as ocr:
            ocr.return_value.ocr_single_line.return_value = "O 43d h 20m left"
            self.assertIsNone(task._play_time())


if __name__ == "__main__":
    unittest.main()
