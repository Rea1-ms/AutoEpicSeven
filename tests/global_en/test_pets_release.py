"""Pet House release flow used to make room before free adoption."""

import json
import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2

from module.config import server
from module.config.config_generated import GeneratedConfig
from module.config.config_updater import ConfigUpdater
from module.ocr.ocr import DigitCounter, Ocr

import tasks.base.page  # noqa: F401,E402

from tasks.pets.assets.assets_pets import (  # noqa: E402
    OCR_PACK_FULL,
    OCR_PETS_SELECTED,
    PETS_RELEASE_AUTO_SELECT,
    PETS_RELEASE_CHECK,
    PETS_RELEASE_CONFIRM,
    PETS_RELEASE_ENTRY,
    PETS_RELEASE_REWARD,
    PETS_RELEASE_SETTINGS,
)
from tasks.pets.pets import (  # noqa: E402
    Pets,
    green_check_pixels,
    parse_selected_count,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "global_en"


def load(name):
    image = cv2.imread(str(FIXTURES / f"{name}.png"))
    assert image is not None, name
    return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


class PetsReleaseTemplateTests(unittest.TestCase):
    def setUp(self):
        server.set_lang("global_en")

    def test_release_entry_and_page_templates(self):
        self.assertTrue(PETS_RELEASE_ENTRY.match_template(load("pets_house_room")))
        self.assertFalse(PETS_RELEASE_ENTRY.match_template(load("pets_release")))
        for name in ("pets_release", "pets_release_settings",
                     "pets_release_selected", "pets_release_no_targets"):
            self.assertTrue(PETS_RELEASE_CHECK.match_template(load(name)), name)
        for name in ("pets_release", "pets_release_selected"):
            self.assertTrue(PETS_RELEASE_AUTO_SELECT.match_template(load(name)), name)
        self.assertFalse(
            PETS_RELEASE_ENTRY.match_template(load("pets_adopt_dialog"))
        )

    def test_settings_confirm_and_reward_markers(self):
        self.assertTrue(
            PETS_RELEASE_SETTINGS.match_template(load("pets_release_settings"))
        )
        self.assertTrue(
            PETS_RELEASE_SETTINGS.match_template(
                load("pets_release_settings_b_checked")
            )
        )
        self.assertFalse(
            PETS_RELEASE_SETTINGS.match_template(load("pets_release"))
        )
        self.assertTrue(
            PETS_RELEASE_CONFIRM.match_template(load("pets_release_confirm"))
        )
        self.assertFalse(
            PETS_RELEASE_CONFIRM.match_template(load("pets_release"))
        )
        self.assertTrue(
            PETS_RELEASE_REWARD.match_template(load("pets_release_reward"))
        )
        self.assertFalse(
            PETS_RELEASE_REWARD.match_template(load("pets_release_selected"))
        )

    def test_checkbox_states_are_detected_by_green_check_mark(self):
        centers = {
            "S": (534, 468),
            "A": (621, 468),
            "B": (708, 468),
            "C": (797, 468),
            "D": (883, 468),
            "special": (534, 512),
        }
        settings = load("pets_release_settings")
        values = {
            key: green_check_pixels(settings, center)
            for key, center in centers.items()
        }
        self.assertEqual(values["S"], 0)
        self.assertEqual(values["A"], 0)
        self.assertEqual(values["B"], 0)
        for key in ("C", "D", "special"):
            self.assertGreaterEqual(values[key], 20, values)

        with_b = load("pets_release_settings_b_checked")
        self.assertGreaterEqual(green_check_pixels(with_b, centers["B"]), 20)
        self.assertGreaterEqual(green_check_pixels(with_b, centers["C"]), 20)
        self.assertGreaterEqual(green_check_pixels(with_b, centers["D"]), 20)
        self.assertEqual(
            green_check_pixels(with_b, centers["S"]),
            green_check_pixels(with_b, centers["A"]),
        )

    def test_pack_and_selected_count_ocr(self):
        house = load("pets_house_room")
        current, _, total = DigitCounter(
            OCR_PACK_FULL, lang="en", name="PetsPack"
        ).ocr_single_line(house)
        self.assertEqual((current, total), (22, 30))
        for name, expected in (
            ("pets_release_selected", 11),
            ("pets_release_no_targets", 0),
            ("pets_release", 0),
        ):
            text = Ocr(
                OCR_PETS_SELECTED, lang="en", name="PetsSelected"
            ).ocr_single_line(load(name))
            self.assertEqual(parse_selected_count(text), expected, text)
        self.assertEqual(parse_selected_count("Selected Pet(s): 11"), 11)
        self.assertIsNone(parse_selected_count(""))
        self.assertIsNone(parse_selected_count("Selected Pet(s): --"))

    def test_release_checkbox_config_and_hidden_arguments(self):
        args = json.loads(
            (ROOT / "module/config/argument/args.json").read_text(encoding="utf-8")
        )["Pets"]["Pets"]
        self.assertEqual(args["AutoReleaseLowGrade"]["value"], False)
        for grade in ("S", "A", "B"):
            self.assertEqual(args[f"ReleaseGrade{grade}"]["value"], False)
        self.assertEqual(args["ReleaseGradeC"]["value"], True)
        self.assertEqual(args["ReleaseGradeD"]["value"], True)
        self.assertEqual(args["IncludeSpecialPets"]["value"], False)
        self.assertEqual(GeneratedConfig.Pets_AutoReleaseLowGrade, False)
        self.assertEqual(GeneratedConfig.Pets_ReleaseGradeD, True)
        self.assertEqual(GeneratedConfig.Pets_IncludeSpecialPets, False)

        updater = ConfigUpdater()
        data = {"Pets": {"Pets": {"AutoReleaseLowGrade": False}}}
        hidden = updater.get_hidden_args(data)
        self.assertIn("Pets.Pets.ReleaseGradeC", hidden)
        self.assertIn("Pets.Pets.IncludeSpecialPets", hidden)
        data["Pets"]["Pets"]["AutoReleaseLowGrade"] = True
        hidden = updater.get_hidden_args(data)
        self.assertNotIn("Pets.Pets.ReleaseGradeC", hidden)
        self.assertNotIn("Pets.Pets.IncludeSpecialPets", hidden)

    def test_pets_release_settings_have_translations(self):
        options = (
            "AutoReleaseLowGrade",
            "ReleaseGradeS",
            "ReleaseGradeA",
            "ReleaseGradeB",
            "ReleaseGradeC",
            "ReleaseGradeD",
            "IncludeSpecialPets",
        )
        for language in ("zh-CN", "zh-TW", "en-US", "ja-JP", "es-ES", "ru-RU"):
            words = json.loads(
                (ROOT / "module/config/i18n" / f"{language}.json").read_text(
                    encoding="utf-8"
                )
            )["Pets"]
            self.assertTrue(words["_info"]["name"], language)
            for option in options:
                self.assertTrue(words[option]["name"], (language, option))
                self.assertTrue(words[option]["help"], (language, option))


if __name__ == "__main__":
    unittest.main()
