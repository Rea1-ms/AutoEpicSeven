"""Shared task-entry construction and OCR language dispatch."""

import contextlib
import io
import runpy
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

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

    def _invoke_file(self, path, *args):
        script = Path(__file__).resolve().parents[2] / "tasks" / path
        with patch.object(sys, "argv", [str(script), "offline", *args]), \
                patch.object(sys, "path", sys.path.copy()), contextlib.redirect_stderr(io.StringIO()), \
                patch("module.logger.logger.set_file_logger"), \
                patch("module.config.utils.alas_instance", return_value=["offline"]), \
                self.assertRaises(SystemExit) as result:
            runpy.run_path(str(script), run_name="__main__")
        return result.exception.code

    def test_invalid_run_modes_do_not_open_a_device(self):
        for path, args in (
            ("knights/knights.py", ("--run", "--wait")),
            ("knights/knights.py", ("--r",)),
            ("dungeon/dungeon.py", ("--wait",)),
            ("login/login.py", ("--action", "start", "--run")),
            ("activity/common_activity.py", ("--task", "LimitedActivity")),
            ("activity/common_activity.py", ("--run", "--task", "CombatFarm")),
        ):
            with self.subTest(args=args), patch("module.device.device.Device") as device:
                self.assertEqual(self._invoke_file(path, *args), 2)
                device.assert_not_called()

    def test_run_knights_respects_enable_and_does_not_repeat_uncertain_donations(self):
        from aes import AutoEpicSeven
        from module.exception import SessionInterrupted

        with patch("tasks.knights.knights.Knights") as knights, patch("tasks.login.login.Login") as login, \
                patch("module.config.config.AzurLaneConfig") as config, \
                patch("module.device.device.Device") as device, patch.object(AutoEpicSeven, "loop") as loop:
            cfg = config.return_value
            cfg.is_task_enabled.return_value = False
            self.assertEqual(self._invoke_file("knights/knights.py", "--run"), 2)
            device.assert_not_called()
            cfg.is_task_enabled.return_value = True
            device.return_value.app_is_running.return_value = True
            knights.return_value.run.side_effect = [True, SessionInterrupted("donation unconfirmed")]
            self.assertEqual(self._invoke_file("knights/knights.py", "--run"), 0)
            self.assertEqual(self._invoke_file("knights/knights.py", "--run"), 1)
            self.assertEqual(knights.return_value.run.call_count, 2)
            login.return_value.handle_app_login.assert_called_once_with()
            knights.return_value._enter_knights.assert_not_called()
            loop.assert_not_called()
            cfg.get_next.assert_not_called()

    def test_run_shared_files_and_manual_tool_results(self):
        with patch("tasks.activity.limited_activity.LimitedActivityEntry") as limited, \
                patch("tasks.sanctuary.sanctuary.Sanctuary") as sanctuary, \
                patch("module.config.config.AzurLaneConfig") as config, patch("module.device.device.Device"):
            self.assertEqual(self._invoke_file("activity/common_activity.py", "--run", "--task", "LimitedActivity"), 0)
            config.assert_called_with("offline", task="LimitedActivity")
            limited.return_value.run.assert_called_once_with()
            self.assertEqual(self._invoke_file("sanctuary/sanctuary.py", "--run", "--task", "SanctuaryMonthly"), 0)
            sanctuary.return_value.run_monthly_task.assert_called_once_with()
            sanctuary.return_value.run_daily_task.assert_not_called()
        with patch("tasks.sanctuary.buy_penguins_tool.run_tool", side_effect=[0, False]):
            self.assertEqual(self._invoke_file("sanctuary/buy_penguins.py", "--run"), 0)
            self.assertEqual(self._invoke_file("sanctuary/buy_penguins.py", "--run"), 1)

    def test_wait_follows_only_active_combat_and_stops_on_configuration_change(self):
        from aes import AutoEpicSeven

        first = datetime(2030, 1, 1, 12)
        second = first + timedelta(minutes=2)
        for flags, checks, exit_code, resumes in (
            ((), [], 0, 0),
            (("--wait",), [False], 1, 0),
            (("--wait",), [True, True], 0, 2),
        ):
            state = {}
            frames = iter(((True, first), (True, second), (False, second + timedelta(hours=4))))

            def dispatch(*, resume_only=False, state=state, frames=frames):
                if resume_only != bool(state):
                    raise AssertionError("Only the initial dispatch may start a battle")
                active, when = next(frames)
                state.update({"Combat.CombatRuntime.Session.active": active, "Combat.Scheduler.NextRun": when})
                return True

            with self.subTest(checks=checks), patch("tasks.dungeon.dungeon.Combat") as combat, \
                    patch("module.config.config.AzurLaneConfig") as config, patch("module.device.device.Device") as device, \
                    patch.object(AutoEpicSeven, "wait_until", side_effect=checks) as wait:
                config.return_value.cross_get.side_effect = state.get
                combat.return_value.run.side_effect = dispatch
                self.assertEqual(self._invoke_file("dungeon/dungeon.py", "--run", *flags), exit_code)
                self.assertEqual(wait.call_args_list, [call(t) for t in (first, second)[:len(checks)]])
                self.assertEqual(device.return_value.screenshot.call_count, 1 + resumes)
                self.assertEqual(combat.return_value.run.call_count, 1 + resumes)
                config.return_value.get_next.assert_not_called()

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

    def test_ui_standalone_help_and_list_respect_server_without_device(self):
        root = Path(__file__).resolve().parents[2]
        script = root / "tasks/base/ui.py"
        help_res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), "--help"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(help_res.returncode, 0, help_res.stdout + help_res.stderr)
        self.assertIn("--list", help_res.stdout)
        self.assertIn("--current", help_res.stdout)

        runner_code = """
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

package, game_lang, extra_arg = sys.argv[1], sys.argv[2], sys.argv[3]
cfg = SimpleNamespace(Emulator_PackageName=package, Emulator_GameLanguage=game_lang)
raw = {"Alas": {"Emulator": {"PackageName": package}}}
with patch.object(sys, "argv", ["tasks/base/ui.py", "offline", extra_arg]), \\
        patch("module.config.utils.alas_instance", return_value=["offline"]), \\
        patch("module.config.utils.read_file", return_value=raw), \\
        patch("module.config.config.AzurLaneConfig", return_value=cfg), \\
        patch("module.device.device.Device", side_effect=AssertionError("Device must not be created")):
    runpy.run_path("tasks/base/ui.py", run_name="__main__")
"""
        for package, game_lang, expected_present, expected_absent in (
            (
                "CN-Official",
                "cn",
                {"page_main", "page_arena", "page_store", "page_artena_forge", "page_episode_selector"},
                {"page_huche_shop", "page_alencia_hub", "page_urgent_tasks", "page_knights_shop"},
            ),
            (
                "OVERSEA-Play",
                "cn",
                {
                    "page_main",
                    "page_arena",
                    "page_store",
                    "page_artena_forge",
                    "page_episode_selector",
                    "page_huche_shop",
                    "page_alencia_hub",
                    "page_urgent_tasks",
                    "page_knights_shop",
                },
                set(),
            ),
            (
                "OVERSEA-Play",
                "en",
                {"page_main", "page_arena", "page_store"},
                {"page_artena_forge", "page_episode_selector", "page_huche_shop", "page_knights_shop"},
            ),
        ):
            with self.subTest(package=package, game_lang=game_lang):
                res = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", "-c", runner_code, package, game_lang, "--list"],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=45,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                listed = {line.strip() for line in res.stdout.splitlines() if line.strip()}
                self.assertTrue(expected_present.issubset(listed), expected_present - listed)
                self.assertTrue(expected_absent.isdisjoint(listed), expected_absent & listed)

        auto_res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", runner_code, "auto", "cn", "--list"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
            check=False,
        )
        self.assertEqual(auto_res.returncode, 2)
        self.assertIn("Emulator.PackageName=auto", auto_res.stderr)

    def test_ui_standalone_current_and_navigation_validation(self):
        root = Path(__file__).resolve().parents[2]
        script = root / "tasks/base/ui.py"
        from tasks.base.page import Page

        before_server = _test_server.server
        before_lang = _test_server.lang
        self.addCleanup(setattr, _test_server, "server", before_server)
        self.addCleanup(_test_server.set_lang, before_lang)

        raw = {"Alas": {"Emulator": {"PackageName": "OVERSEA-Play"}}}
        # The entry itself does not click when the page is recognized normally.
        stdout = io.StringIO()
        with patch.object(sys, "argv", [str(script), "offline", "--current"]), \
                patch.object(sys, "path", sys.path.copy()), \
                patch("module.config.utils.alas_instance", return_value=["offline"]), \
                patch("module.config.utils.read_file", return_value=raw), \
                patch("module.config.config.AzurLaneConfig") as config, \
                patch("module.device.device.Device") as device, \
                patch("tasks.base.ui.UI") as ui_cls, \
                contextlib.redirect_stdout(stdout):
            cfg = config.return_value
            cfg.Emulator_PackageName = "OVERSEA-Play"
            cfg.Emulator_GameLanguage = "cn"
            ui_cls.return_value.ui_get_current_page.return_value = SimpleNamespace(name="page_store")
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(result.exception.code, 0)
        config.assert_called_once_with("offline", task="Alas")
        device.assert_called_once_with(config=cfg)
        device.return_value.screenshot.assert_called_once_with()
        device.return_value.click.assert_not_called()
        ui_cls.assert_called_once_with(cfg, device=device.return_value)
        ui_cls.return_value.ui_get_current_page.assert_called_once_with(skip_first_screenshot=True)
        ui_cls.return_value.ui_ensure.assert_not_called()
        self.assertEqual(stdout.getvalue().strip(), "page_store")

        # Valid <page_name>: connects device, screenshots, calls ui_ensure with registered Page
        with patch.object(sys, "argv", [str(script), "offline", "page_arena"]), \
                patch.object(sys, "path", sys.path.copy()), \
                patch("module.config.utils.alas_instance", return_value=["offline"]), \
                patch("module.config.utils.read_file", return_value=raw), \
                patch("module.config.config.AzurLaneConfig") as config, \
                patch("module.device.device.Device") as device, \
                patch("tasks.base.ui.UI") as ui_cls:
            cfg = config.return_value
            cfg.Emulator_PackageName = "OVERSEA-Play"
            cfg.Emulator_GameLanguage = "cn"
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(script), run_name="__main__")
        self.assertEqual(result.exception.code, 0)
        config.assert_called_once_with("offline", task="Alas")
        device.assert_called_once_with(config=cfg)
        device.return_value.screenshot.assert_called_once_with()
        ui_cls.assert_called_once_with(cfg, device=device.return_value)
        ui_cls.return_value.ui_ensure.assert_called_once_with(Page.all_pages["page_arena"])

        # Invalid <page_name>: exits non-zero, hints --list, never connects Device or clicks
        stderr = io.StringIO()
        with patch.object(sys, "argv", [str(script), "offline", "page_not_exist"]), \
                patch.object(sys, "path", sys.path.copy()), \
                patch("module.config.utils.alas_instance", return_value=["offline"]), \
                patch("module.config.utils.read_file", return_value=raw), \
                patch("module.config.config.AzurLaneConfig") as config, \
                patch("module.device.device.Device") as device, \
                patch("tasks.base.ui.UI") as ui_cls, \
                contextlib.redirect_stderr(stderr):
            cfg = config.return_value
            cfg.Emulator_PackageName = "OVERSEA-Play"
            cfg.Emulator_GameLanguage = "cn"
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(script), run_name="__main__")
        self.assertNotEqual(result.exception.code, 0)
        self.assertIn("page_not_exist", stderr.getvalue())
        self.assertIn("--list", stderr.getvalue())
        device.assert_not_called()
        ui_cls.assert_not_called()

        # Cross-server invalid page: global_cn-only page rejected on CN-Official without Device
        cross_code = """
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import patch

cfg = SimpleNamespace(Emulator_PackageName="CN-Official", Emulator_GameLanguage="cn")
raw = {"Alas": {"Emulator": {"PackageName": cfg.Emulator_PackageName}}}
with patch.object(sys, "argv", ["tasks/base/ui.py", "offline", "page_huche_shop"]), \\
        patch("module.config.utils.alas_instance", return_value=["offline"]), \\
        patch("module.config.utils.read_file", return_value=raw), \\
        patch("module.config.config.AzurLaneConfig", return_value=cfg), \\
        patch("module.device.device.Device", side_effect=AssertionError("Device must not be created")):
    runpy.run_path("tasks/base/ui.py", run_name="__main__")
"""
        cross_res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "-c", cross_code],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=45,
            check=False,
        )
        self.assertNotEqual(cross_res.returncode, 0)
        self.assertIn("page_huche_shop", cross_res.stderr)
        self.assertIn("--list", cross_res.stderr)

        # Missing or conflicting mode arguments exit non-zero without touching Device
        for bad_argv in (
            [str(script), "offline"],
            [str(script), "offline", "--list", "page_main"],
            [str(script), "offline", "--current", "page_main"],
        ):
            with self.subTest(bad_argv=bad_argv), \
                    patch.object(sys, "argv", bad_argv), \
                    patch.object(sys, "path", sys.path.copy()), \
                    patch("module.device.device.Device") as device, \
                    contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(script), run_name="__main__")
                self.assertNotEqual(result.exception.code, 0)
                device.assert_not_called()

    def test_login_standalone_actions_and_help(self):
        root = Path(__file__).resolve().parents[2]
        script = root / "tasks/login/login.py"
        help_res = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(script), "--help"],
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=30,
            check=False,
        )
        self.assertEqual(help_res.returncode, 0, help_res.stdout + help_res.stderr)
        for token in ("--action", "maintenance", "login", "start"):
            self.assertIn(token, help_res.stdout)

        import_module("tasks.login.login")
        for argv, expect_screenshot, expected_calls in (
            (
                [str(script), "offline", "--action", "maintenance"],
                True,
                [call.appear(import_module("tasks.login.login").UNDER_MAINTENANCE, interval=0),
                 call._ocr_maintenance_minutes()],
            ),
            (
                [str(script), "offline", "--action", "login"],
                False,
                [call.handle_app_login(wait_startup=False)],
            ),
            (
                [str(script), "offline", "--action", "start"],
                False,
                [call.app_start()],
            ),
        ):
            with self.subTest(argv=argv), \
                    patch.object(sys, "argv", argv), \
                    patch.object(sys, "path", sys.path.copy()), \
                    patch("builtins.print"), \
                    patch("module.config.utils.alas_instance", return_value=["offline"]), \
                    patch("module.config.config.AzurLaneConfig") as config, \
                    patch("module.device.device.Device") as device, \
                    patch("tasks.login.login.Login") as login_cls:
                cfg = config.return_value
                with self.assertRaises(SystemExit) as result:
                    runpy.run_path(str(script), run_name="__main__")
                self.assertEqual(result.exception.code, 0)
                config.assert_called_once_with("offline", task="Restart")
                device.assert_called_once_with(config=cfg)
                if expect_screenshot:
                    device.return_value.screenshot.assert_called_once_with()
                else:
                    device.return_value.screenshot.assert_not_called()
                login_cls.assert_called_once_with(cfg, device=device.return_value)
                self.assertEqual(login_cls.return_value.method_calls, expected_calls)
                cfg.task_delay.assert_not_called()

        with patch.object(sys, "argv", [str(script), "offline", "--action", "invalid"]), \
                patch.object(sys, "path", sys.path.copy()), \
                patch("module.device.device.Device") as device, \
                contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as result:
                runpy.run_path(str(script), run_name="__main__")
            self.assertNotEqual(result.exception.code, 0)
            device.assert_not_called()

    def test_ui_standalone_rejects_empty_and_unknown_package_without_device(self):
        from dev_tools.testing.task_debug import run_ui
        from module.config import config_updater, utils
        from module.config.config import AzurLaneConfig

        self.addCleanup(setattr, _test_server, "server", _test_server.server)
        self.addCleanup(_test_server.set_lang, _test_server.lang)
        path = utils.filepath_config("offline")
        original_read = utils.read_file

        def read_config(file):
            if file == path:
                return {"Alas": {"Emulator": {"PackageName": package}}}
            self.assertEqual(file, utils.filepath_args())
            return original_read(file)

        class DeviceRequested(Exception):
            pass

        with (
            patch.object(utils, "alas_instance", return_value=["offline"]),
            patch.object(utils, "read_file", side_effect=read_config) as raw_read,
            patch.object(config_updater, "read_file", side_effect=read_config) as updater_read,
            patch.object(utils, "write_file") as raw_write,
            # The offline runner guards account I/O on the subclass. Use the real
            # updater with the in-memory profile above and intercept every save.
            patch.object(AzurLaneConfig, "read_file", config_updater.ConfigUpdater.read_file),
            patch.object(AzurLaneConfig, "write_file") as updater_write,
            patch("module.device.device.Device", side_effect=DeviceRequested) as device,
        ):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as missing:
                run_ui(["unknown", "--list"])
            self.assertEqual(missing.exception.code, 2)
            raw_read.assert_not_called()

            for package in ("", "   ", None, 12, [], {}, "Auto", " auto ", "bogus",
                            "com.unknown.pkg", "oversea-play", "com.stove.epic7.google"):
                for mode in ("--list", "--current", "page_main"):
                    stderr = io.StringIO()
                    with self.subTest(package=package, mode=mode), contextlib.redirect_stderr(stderr):
                        with self.assertRaises(SystemExit) as result:
                            run_ui(["offline", mode])
                        self.assertEqual(result.exception.code, 2)
                        self.assertIn(f"Emulator.PackageName={package!r}", stderr.getvalue())
                        self.assertNotIn("Emulator.PackageName=auto", stderr.getvalue())
                        updater_read.assert_not_called()
                        raw_write.assert_not_called()
                        updater_write.assert_not_called()
                        device.assert_not_called()

            # Keep the real updater and stop at the device boundary.
            for package in ("CN-Official", "OVERSEA-Play", "auto"):
                with self.subTest(package=package, mode="--list"), contextlib.redirect_stdout(io.StringIO()) as out:
                    device.reset_mock()
                    updater_read.reset_mock()
                    if package == "auto":
                        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as result:
                            run_ui(["offline", "--list"])
                        self.assertEqual(result.exception.code, 2)
                        self.assertIn("Emulator.PackageName=auto", err.getvalue())
                        updater_read.assert_not_called()
                    else:
                        run_ui(["offline", "--list"])
                        updater_read.assert_any_call(path)
                        self.assertEqual(_test_server.server, package)
                        self.assertIn("page_main", out.getvalue().splitlines())
                    device.assert_not_called()
                for mode in ("--current", "page_main"):
                    with self.subTest(package=package, mode=mode):
                        device.reset_mock()
                        with self.assertRaises(DeviceRequested):
                            run_ui(["offline", mode])
                        device.assert_called_once()
                        config = device.call_args.kwargs["config"]
                        self.assertIsInstance(config, AzurLaneConfig)
                        self.assertEqual(config.Emulator_PackageName, package)

    def test_ui_standalone_auto_package_navigation_validates_before_entry_capture_or_click(self):
        # The mock excludes screenshots taken by Device.__init__ during automatic speed tests.
        root = Path(__file__).resolve().parents[2]
        runner_code = """
import runpy
import sys
from types import SimpleNamespace
from unittest.mock import Mock, patch

detected_package, game_lang, target_page, expect_valid = (
    sys.argv[1],
    sys.argv[2],
    sys.argv[3],
    sys.argv[4] == "valid",
)
cfg = SimpleNamespace(Emulator_PackageName="auto", Emulator_GameLanguage=game_lang)
dev = Mock()
events = []
dev.screenshot.side_effect = lambda: events.append("screenshot")
dev.click.side_effect = lambda *args, **kwargs: events.append("click")


def fake_device(config):
    import module.config.server as server_

    events.append("device")
    assert config is cfg
    server_.server = detected_package
    server_.set_lang(server_.map_assets_lang(detected_package, game_lang))
    return dev


ui_instance = Mock()
ui_instance.ui_ensure.side_effect = lambda page: events.append(f"ui_ensure:{page.name}")
ui_calls = []


def fake_ui(config, device=None):
    ui_calls.append((config, device))
    return ui_instance


raw = {"Alas": {"Emulator": {"PackageName": cfg.Emulator_PackageName}}}
with patch.object(sys, "argv", ["tasks/base/ui.py", "offline", target_page]), \\
        patch("module.config.utils.alas_instance", return_value=["offline"]), \\
        patch("module.config.utils.read_file", return_value=raw), \\
        patch("module.config.config.AzurLaneConfig", return_value=cfg), \\
        patch("module.device.device.Device", side_effect=fake_device) as device_cls:
    exit_code = None
    try:
        if expect_valid:
            # Import tasks.base.ui after Device detects server, then patch UI class on it.
            orig_import = __import__

            def patched_import(name, globals=None, locals=None, fromlist=(), level=0):
                mod = orig_import(name, globals, locals, fromlist, level)
                if name == "tasks.base.ui" and hasattr(mod, "UI"):
                    mod.UI = fake_ui
                return mod

            with patch("builtins.__import__", side_effect=patched_import):
                runpy.run_path("tasks/base/ui.py", run_name="__main__")
        else:
            runpy.run_path("tasks/base/ui.py", run_name="__main__")
    except SystemExit as exc:
        exit_code = exc.code

device_cls.assert_called_once_with(config=cfg)
if expect_valid:
    assert exit_code == 0, f"expected rc=0, got {exit_code}"
    assert events == ["device", "screenshot", f"ui_ensure:{target_page}"], events
    assert ui_calls == [(cfg, dev)], ui_calls
else:
    assert exit_code not in (0, None), f"expected non-zero exit, got {exit_code}"
    assert events == ["device"], f"unexpected entry capture or click after device initialization: {events}"
    dev.screenshot.assert_not_called()
    dev.click.assert_not_called()
    assert ui_calls == [], ui_calls
"""
        for detected_package, game_lang, target_page, mode in (
            ("CN-Official", "cn", "page_not_exist", "invalid"),
            ("CN-Official", "cn", "page_huche_shop", "invalid"),
            ("CN-Official", "cn", "page_arena", "valid"),
            ("OVERSEA-Play", "cn", "page_huche_shop", "valid"),
        ):
            with self.subTest(detected_package=detected_package, target_page=target_page, mode=mode):
                res = subprocess.run(
                    [sys.executable, "-B", "-X", "utf8", "-c", runner_code,
                     detected_package, game_lang, target_page, mode],
                    cwd=root,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    timeout=45,
                    check=False,
                )
                self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
                if mode == "invalid":
                    self.assertIn(target_page, res.stderr)
                    self.assertIn("--list", res.stderr)
