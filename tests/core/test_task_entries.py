"""Shared task-entry construction and OCR language dispatch."""

import runpy
import sys
import unittest
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from module.config import server as _test_server

_test_server.set_lang('global_cn')

from module.ocr.language import resolve_ocr_lang
from tasks.base.resource_bar import ResourceBarMixin
from tasks.gacha.result import SummonResultRecorder
from tasks.mail.mail import Mail
from tasks.mission_reward.current import CurrentMissionReward
from tasks.mission_reward.mission_reward import MissionReward
from tasks.store.purchase import resolve_ocr_lang as store_ocr_lang
from tasks.store.store import Store


class SharedEntryTests(unittest.TestCase):
    def test_recognition_languages_share_normalization_without_changing_assets(self):
        consumers = (
            ResourceBarMixin._ocr_lang, SummonResultRecorder._ocr_lang,
            Mail._ocr_lang, CurrentMissionReward._mission_ocr_lang,
        )
        before = _test_server.lang
        groups = (
            ("cn", ("auto", "", None, "cn", "global_cn", "zh", "zh_cn", "invalid")),
            ("en", ("en", "global_en", "en_us")),
            ("jp", ("jp", "ja", "ja_jp")),
            ("tw", ("tw", "zh_tw")),
        )
        for expected, languages in groups:
            for language in languages:
                with self.subTest(language=language):
                    config = SimpleNamespace(Emulator_GameLanguage=language)
                    self.assertEqual(resolve_ocr_lang(config), expected)
                    self.assertEqual(store_ocr_lang(config), expected)
                    for method in consumers:
                        self.assertEqual(method(SimpleNamespace(config=config)), expected)
        self.assertEqual(resolve_ocr_lang(SimpleNamespace()), "cn")
        self.assertEqual(_test_server.lang, before)

    def test_fixed_task_entries_preserve_constructor_arguments(self):
        config, device, task = object(), object(), object()
        for entry, target in (
            (Store, "tasks.store.current.CurrentStore"),
            (MissionReward, "tasks.mission_reward.mission_reward.CurrentMissionReward"),
        ):
            with self.subTest(entry=entry.__name__), patch(target) as implementation:
                self.assertIs(entry(config, device=device, task=task), implementation.return_value)
                implementation.assert_called_once_with(config=config, device=device, task=task)

    def test_manual_files_run_only_the_requested_step(self):
        rows = (
            ("arena.npc_combat", "Arena", "tasks.arena.arena.Arena", "arena_goto"),
            ("mail.mail", "Mail", "Mail", "_enter_mail"),
            ("knights.knights", "Knights", "Knights", "_enter_knights"),
            ("pets.pets", "Pets", "Pets", "_enter_pets"),
            ("pets.pets_gift", "PetsGift", "PetsGift", "_enter_menu"),
            ("gacha.gacha", "Gacha", "Gacha", "_enter_gacha"),
            ("sanctuary.sanctuary", "SanctuaryDaily", "Sanctuary", "_enter_sanctuary"),
            ("automaton_tower.automaton_tower", "AutomatonTower", "AutomatonTower", "_unsupported _enter_tower"),
            ("dimensional_exploration.dimensional_exploration", "DimensionalExploration",
             "DimensionalExploration", "resolve_state"),
            ("sanctuary.buy_penguins", "BuyPenguins", "BuyPenguins", "_shop_is_ready _read_shop_values"),
            ("secret_shop.secret_shop", "SecretShop", "SecretShop", "_shop_is_ready _read_shop_balance"),
            ("item.data_update", "DataUpdate", "DataUpdate", "ui_goto _ocr_equipment_inventory_count"),
            ("dungeon.dungeon", "Combat", "Combat", "ui_goto"),
            ("dungeon.episode_push", "Episode", "Episode", "ui_goto"),
            ("mission_reward.mission_reward", "MissionReward", "MissionReward", "_enter_mission_reward"),
            ("activity.common_activity", "SpecialActivity", "CommonActivityBatch", "ui_goto"),
            ("store.current", "Store", "CurrentStore", "_load_sub_store_entry_search ui_goto _enter_free_store"),
            ("redeem_code.redeem_code", "RedeemCode", "RedeemCode", "ui_goto _open_form"),
            ("equipment_reroll.equipment_reroll", "EquipmentReroll", "EquipmentReroll", "_is_ready _read_points"),
            ("login.login", "Restart", "Login", "appear _ocr_maintenance_minutes"),
        )
        root = Path(__file__).resolve().parents[2]
        # Import real dependencies before replacing constructors. A module
        # first imported inside a patch can retain the mock in its globals.
        import_module("tasks.dimensional_exploration.dimensional_exploration")
        for path, binding, cls, actions in rows:
            module = f"tasks.{path}"
            script = root.joinpath(*module.split(".")).with_suffix(".py")
            import_module(module)
            with self.subTest(module=module), patch.object(sys, "argv", [str(script), "offline"]), \
                    patch.object(sys, "path", sys.path.copy()), patch("builtins.print"), \
                    patch("module.config.utils.alas_instance", return_value=["offline"]), \
                    patch("module.config.config.AzurLaneConfig") as config, \
                    patch("module.device.device.Device") as device, \
                    patch(cls if "." in cls else f"{module}.{cls}") as constructor:
                cfg = config.return_value
                cfg.Emulator_GameLanguage = "cn"
                cfg.Emulator_PackageName = "CN-Official" if binding == "RedeemCode" else "OVERSEA-Play"
                task = constructor.return_value
                task.arena_goto.return_value = "entered"
                task._unsupported.return_value = False
                task._read_shop_values.return_value = (1200, 5)
                task._read_shop_balance.return_value = (10000, 300)
                task._ocr_equipment_inventory_count.return_value = (150, 350, 500)
                device.return_value.image = None
                # Keep vision construction independent of a real capture; this
                # contract test checks dispatch, not recognition accuracy.
                with patch("tasks.dimensional_exploration.dimensional_exploration.ExplorationVision"), \
                        patch.object(_test_server, "lang", "global_cn"), self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(script), run_name="__main__")
                self.assertEqual(result.exception.code, 0)
                config.assert_called_once_with("offline", task=binding)
                device.assert_called_once_with(config=cfg)
                device.return_value.screenshot.assert_called_once_with()
                self.assertEqual([call[0] for call in task.method_calls], actions.split())

    def test_manual_shop_debug_rejects_wrong_screen_and_unreadable_values(self):
        for module, cls, read in (
            ("tasks.sanctuary.buy_penguins", "BuyPenguins", "_read_shop_values"),
            ("tasks.secret_shop.secret_shop", "SecretShop", "_read_shop_balance"),
        ):
            for ready in (False, True):
                with self.subTest(module=module, ready=ready), patch(f"{module}.{cls}") as constructor:
                    task = constructor.return_value
                    task._shop_is_ready.return_value = ready
                    getattr(task, read).return_value = None
                    with self.assertRaises(SystemExit):
                        import_module(module).debug_step(SimpleNamespace(Emulator_GameLanguage="cn"), Mock())
                    self.assertEqual([call[0] for call in task.method_calls],
                                     ["_shop_is_ready", read] if ready else ["_shop_is_ready"])
