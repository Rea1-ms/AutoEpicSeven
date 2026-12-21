# ruff: noqa: E402
from module.config import server as _test_server

_test_server.set_lang("global_cn")
from tests.support.history_fixtures import fixture_path

"""Offline checks for the asset capture and crop developer tool."""

import hashlib
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch
from uuid import uuid4

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

WORKTREE = Path(__file__).resolve().parents[2]
ORIGINAL_REPO = Path(__import__("subprocess").check_output(["git","rev-parse","--git-common-dir"],text=True).strip()).resolve().parent
SCREENSHOT = fixture_path('urgent_tasks/superior-detail.png')

from dev_tools.assets import (
    asset_archive,  # noqa: E402
    asset_crop,  # noqa: E402
    button_extract,  # noqa: E402
)
from dev_tools.assets.asset_crop import (  # noqa: E402
    AssetCropError,
    CropItem,
    CropRecipe,
    _validate_dependencies,
    build_asset_filename,
    create_output_plan,
    main,
    make_black_asset,
    resolve_original_repo,
    write_output_plan,
)
from dev_tools.assets.asset_crop_ui import InteractiveCropper  # noqa: E402
from dev_tools.capture import agent, screenshot
from module.handler import sensitive_info as privacy
from tests.support.offline import fixture_image


class AssetCropTest(unittest.TestCase):
    def setUp(self):
        self.image = np.arange(720 * 1280 * 3, dtype=np.uint8).reshape(720, 1280, 3)

    def test_filename_suffix_order(self):
        self.assertEqual(build_asset_filename("SAMPLE"), "SAMPLE.png")
        self.assertEqual(build_asset_filename("SAMPLE", "button"), "SAMPLE.BUTTON.png")
        self.assertEqual(build_asset_filename("SAMPLE", "base", 2), "SAMPLE.2.png")
        self.assertEqual(build_asset_filename("SAMPLE", "button", 2), "SAMPLE.2.BUTTON.png")
        with self.assertRaises(AssetCropError):
            build_asset_filename("SAMPLE", "search", 2)

    def test_black_canvas_preserves_only_selected_pixels(self):
        box = (101, 202, 211, 244)
        output = make_black_asset(self.image, box)
        self.assertTrue(np.array_equal(output[202:244, 101:211], self.image[202:244, 101:211]))
        self.assertEqual(np.count_nonzero(output[:202]), 0)
        self.assertEqual(np.count_nonzero(output[244:]), 0)
        self.assertEqual(np.count_nonzero(output[202:244, :101]), 0)
        self.assertEqual(np.count_nonzero(output[202:244, 211:]), 0)
        self.assertEqual(output.shape, (720, 1280, 3))

    def test_recipe_round_trip_and_dependencies(self):
        base = CropItem("SAMPLE", "base", 1, "share", "dev_tools/probe", (1, 2, 30, 40))
        second = CropItem("SAMPLE", "base", 2, "share", "dev_tools/probe", (2, 3, 31, 41))
        button = CropItem("SAMPLE", "button", 2, "share", "dev_tools/probe", (3, 4, 32, 42))
        recipe = CropRecipe("source.png", "asset_crop", "round-trip", (base, second, button))
        restored = CropRecipe.from_dict(json.loads(json.dumps(recipe.to_dict())))
        self.assertEqual(restored, recipe)
        _validate_dependencies(restored.items, WORKTREE)
        with self.assertRaises(AssetCropError):
            _validate_dependencies((button,), WORKTREE)

    def test_output_paths_stay_in_expected_roots(self):
        item = CropItem("SAMPLE", "base", 1, "share", "dev_tools/probe", (10, 20, 30, 40))
        recipe = CropRecipe("probe.png", "asset_crop", "output-plan", (item,))
        plan = create_output_plan(
            self.image,
            recipe,
            worktree=WORKTREE,
            original_repo=ORIGINAL_REPO,
        )
        self.assertTrue(plan.test_image.is_relative_to(ORIGINAL_REPO / "test" / "screenshots"))
        self.assertTrue(plan.assets[0][1].is_relative_to(WORKTREE / "assets"))
        self.assertTrue(np.array_equal(plan.image, self.image))
        self.assertEqual(resolve_original_repo(WORKTREE), ORIGINAL_REPO)

    def test_existing_asset_requires_explicit_replace(self):
        item = CropItem(
            "URGENT_TASKS_SUPERIOR",
            "base",
            1,
            "global_cn",
            "dungeon/configs/urgent_tasks",
            (10, 20, 30, 40),
        )
        recipe = CropRecipe("probe.png", "asset_crop", "replace-check", (item,))
        plan = create_output_plan(
            self.image,
            recipe,
            worktree=WORKTREE,
            original_repo=ORIGINAL_REPO,
        )
        self.assertTrue(plan.conflicts)
        with self.assertRaises(AssetCropError):
            write_output_plan(plan)

    def test_interactive_undo_cancel_and_freeze(self):
        editor = InteractiveCropper(image=self.image)
        editor.boxes.append((1, 2, 3, 4))
        with (
            patch("cv2.namedWindow"),
            patch("cv2.resizeWindow"),
            patch("cv2.setMouseCallback"),
            patch("cv2.imshow"),
            patch("cv2.destroyWindow") as destroy,
            patch("cv2.getWindowProperty", return_value=1),
            patch("cv2.waitKeyEx", side_effect=[ord("z"), 27]),
        ):
            self.assertIsNone(editor.run())
        self.assertEqual(editor.boxes, [])
        destroy.assert_called_once_with(editor.WINDOW_NAME)

        live = InteractiveCropper(frame_getter=lambda: self.image)
        keys = iter((32, 13))

        def wait_key(_delay):
            key = next(keys)
            if key == 13:
                live.boxes.append((10, 20, 30, 40))
            return key

        with (
            patch("cv2.namedWindow"),
            patch("cv2.resizeWindow"),
            patch("cv2.setMouseCallback"),
            patch("cv2.imshow"),
            patch("cv2.destroyWindow"),
            patch("cv2.getWindowProperty", return_value=1),
            patch("cv2.waitKeyEx", side_effect=wait_key),
        ):
            result = live.run()
        self.assertIsNotNone(result)
        self.assertTrue(live.frozen)

    def test_mouse_selection_accounts_for_zoom_and_pan(self):
        editor = InteractiveCropper(image=self.image)
        editor._zoom_at((640, 360), 2)
        editor._mouse(cv2.EVENT_LBUTTONDOWN, 440, 260, 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, 640, 360, 0, None)
        self.assertEqual(editor.boxes, [(540, 310, 640, 360)])

    def test_live_click_uses_image_coordinates_once_on_release(self):
        click = Mock()
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_click=click)
        editor.frame = self.image.copy()
        editor._zoom_at((640, 360), 2)
        editor._mouse(cv2.EVENT_LBUTTONDOWN, 440, 260, 0, None)
        editor._mouse(cv2.EVENT_MOUSEMOVE, 441, 261, 0, None)
        click.assert_not_called()
        editor._mouse(cv2.EVENT_LBUTTONUP, 440, 260, 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, 440, 260, 0, None)
        click.assert_called_once_with(540, 310)
        self.assertEqual(editor.boxes, [])

    def test_live_drag_preserves_endpoints_and_duration_without_click(self):
        click, swipe = Mock(), Mock()
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_click=click, on_swipe=swipe)
        editor.frame = self.image.copy()
        with patch('dev_tools.assets.asset_crop_ui.time.monotonic', side_effect=[10, 10.4]):
            editor._mouse(cv2.EVENT_LBUTTONDOWN, 400, 300, 0, None)
            editor._mouse(cv2.EVENT_LBUTTONUP, 500, 400, 0, None)
        click.assert_not_called()
        self.assertEqual(swipe.call_args.args[:2], ((400, 300), (500, 400)))
        self.assertAlmostEqual(swipe.call_args.args[2], 0.4)
        self.assertEqual(editor.boxes, [])

    def test_frozen_selection_blocks_device_controls_and_resume(self):
        click, swipe, back = Mock(), Mock(), Mock()
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_click=click,
                                    on_swipe=swipe, on_back=back)
        editor.frame = self.image.copy()
        editor._action('freeze')
        editor._mouse(cv2.EVENT_LBUTTONDOWN, 400, 300, 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, 500, 400, 0, None)
        editor._action('back')
        editor._action('freeze')
        self.assertTrue(editor.frozen)
        self.assertEqual(editor.boxes, [(400, 300, 500, 400)])
        click.assert_not_called()
        swipe.assert_not_called()
        back.assert_not_called()
        editor.boxes.clear()
        editor._action('freeze')
        editor._action('back')
        self.assertFalse(editor.frozen)
        back.assert_called_once_with()

    def test_toolbar_capture_saves_original_pixels_without_device_click(self):
        capture, click = Mock(return_value='frame.png'), Mock()
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_capture=capture, on_click=click)
        editor.frame = self.image.copy()
        editor._zoom_at((640, 360), 2)
        editor.boxes.append((10, 20, 30, 40))
        editor._mouse(cv2.EVENT_LBUTTONDOWN, 40, 740, 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, 40, 740, 0, None)
        click.assert_not_called()
        capture.assert_called_once()
        self.assertTrue(np.array_equal(capture.call_args.args[0], self.image))
        self.assertIsNot(capture.call_args.args[0], editor.frame)
        self.assertEqual(editor._render().shape, (808, 1280, 3))

    def test_blank_viewport_and_toolbar_release_never_tap_device(self):
        click, capture = Mock(), Mock(return_value='frame.png')
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_click=click, on_capture=capture)
        editor.frame = self.image.copy()
        editor.zoom = 0.5
        for start, end in (((900, 300), (900, 300)), ((300, 200), (900, 300)),
                           ((300, 200), (40, 740)), ((40, 740), (300, 200))):
            editor._mouse(cv2.EVENT_LBUTTONDOWN, *start, 0, None)
            editor._mouse(cv2.EVENT_LBUTTONUP, *end, 0, None)
        click.assert_not_called()
        capture.assert_not_called()

    def test_preview_f3_captures_frozen_frame_and_window_close_exits(self):
        capture = Mock(return_value='frame.png')
        getter = Mock(return_value=self.image)
        editor = InteractiveCropper(frame_getter=getter, on_capture=capture)
        with (
            patch('cv2.namedWindow'), patch('cv2.resizeWindow'), patch('cv2.setMouseCallback'),
            patch('cv2.imshow'), patch('cv2.destroyWindow'),
            patch('cv2.getWindowProperty', side_effect=[1, 1, 0]),
            patch('cv2.waitKeyEx', side_effect=[32, 0x720000, -1]),
        ):
            self.assertIsNone(editor.run())
        getter.assert_called_once_with()
        capture.assert_called_once()
        self.assertTrue(np.array_equal(capture.call_args.args[0], self.image))

    def test_saved_frame_keeps_source_without_uid_masking(self):
        output = WORKTREE / '.cache' / 'capture-preview-tests' / uuid4().hex
        self.image = fixture_image(WORKTREE / "tests/fixtures/historical/manifest.json",
                                   "legacy-urgent-tasks-battle-manual-target")
        self.image[680:, :180] = (165, 96, 30)
        source = self.image.copy()
        with redirect_stdout(io.StringIO()):
            path = screenshot.save_frame(self.image, str(output))
        saved = np.asarray(Image.open(path))
        self.assertEqual(saved.shape, source.shape)
        self.assertTrue(np.array_equal(saved, source))
        self.assertTrue(np.array_equal(self.image, source))

    def test_preview_adapter_uses_device_stack_and_saves_displayed_frame(self):
        device = Mock()
        device.screenshot.return_value = self.image
        editor = screenshot.create_preview(device)
        editor.on_click(400, 300)
        self.assertEqual(device.click.call_args.args[0].button, (400, 300, 401, 301))
        self.assertFalse(device.click.call_args.kwargs['control_check'])
        editor.on_swipe((400, 300), (500, 400), 0.4)
        device.swipe.assert_called_once_with((400, 300), (500, 400), duration=0.4)
        editor.on_back()
        device.adb_shell.assert_called_once_with(['input', 'keyevent', '4'])
        with patch.object(screenshot, 'save_frame', return_value='frame.png') as save:
            editor.on_capture(self.image)
        save.assert_called_once()
        device.screenshot.assert_not_called()
        frame = editor.frame_getter()
        self.assertTrue(np.array_equal(frame, self.image))

    def test_high_dpi_display_scale_preserves_source_coordinates(self):
        click = Mock()
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_click=click, display_scale=0.75)
        editor.frame = self.image.copy()
        editor._mouse(cv2.EVENT_LBUTTONDOWN, round(400 * 0.75), round(300 * 0.75), 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, round(400 * 0.75), round(300 * 0.75), 0, None)
        click.assert_called_once_with(400, 300)
        self.assertEqual(editor._render().shape, (round(808 * 0.75), round(1280 * 0.75), 3))

    def test_high_dpi_toolbar_uses_scaled_hitboxes(self):
        capture = Mock(return_value='frame.png')
        editor = InteractiveCropper(frame_getter=lambda: self.image, on_capture=capture, display_scale=0.75)
        editor.frame = self.image.copy()
        x = round(40 * 0.75)
        y = round((720 + 20) * 0.75)
        editor._mouse(cv2.EVENT_LBUTTONDOWN, x, y, 0, None)
        editor._mouse(cv2.EVENT_LBUTTONUP, x, y, 0, None)
        capture.assert_called_once()

    def test_gui_entry_reuses_crop_window_without_global_hotkey_dependency(self):
        with (
            patch.dict(sys.modules, {'pynput': None}),
            patch('dev_tools.assets.asset_crop.main', return_value=130) as crop_main,
        ):
            self.assertEqual(screenshot.main(['--serial', '127.0.0.1:5555']), 0)
        crop_main.assert_called_once_with(['live', '--serial', '127.0.0.1:5555', '--fps', '30'])

    def test_capture_frame_rate_defaults_and_custom_values_reach_device(self):
        with patch.object(asset_crop, 'main', return_value=130) as crop_main:
            self.assertEqual(screenshot.main(['--config', 'demo', '--fps', '60']), 0)
        crop_main.assert_called_once_with(['live', '--config', 'demo', '--fps', '60'])

        for command in ('live', 'capture'):
            for options, expected in (([], 30), (['--fps', '60'], 60)):
                with (
                    self.subTest(command=command, fps=expected),
                    patch.object(screenshot, 'create_device') as create_device,
                    patch.object(screenshot, 'create_preview') as create_preview,
                    patch.object(screenshot, 'take_screenshot', return_value=self.image),
                    patch.object(asset_crop, 'create_output_plan') as plan,
                    redirect_stdout(io.StringIO()),
                ):
                    create_preview.return_value.run.return_value = None
                    plan.return_value.result.return_value = {'dry_run': True}
                    result = asset_crop.main([
                        command, '--serial', '5555', '--suite', 'probe',
                        '--case', 'fps', '--dry-run', '--json', *options,
                    ])
                    self.assertEqual(result, 130 if command == 'live' else 0)
                    create_device.assert_called_once_with(
                        '5555',
                        frame_rate=expected,
                        screenshot_method=None,
                        control_method=None,
                    )

    def test_invalid_frame_rate_rejected_before_device_creation(self):
        entries = (
            (screenshot.main, []),
            (asset_crop.main, ['live']),
            (asset_crop.main, ['capture']),
        )
        for entry, prefix in entries:
            for value in ('0', '-1', '1.5', 'invalid'):
                with (
                    self.subTest(entry=prefix, value=value),
                    patch.object(screenshot, 'create_device') as create_device,
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit) as error,
                ):
                    entry([*prefix, '--fps', value])
                self.assertEqual(error.exception.code, 2)
                create_device.assert_not_called()

    def test_capture_device_sets_frame_rate_before_initialization(self):
        from module.device.method.scrcpy.options import ScrcpyOptions

        for name, configs, rate in (('demo', ['demo'], 30), ('5555', [], 60)):
            with (
                self.subTest(name=name),
                patch.object(screenshot, 'alas_instance', return_value=configs),
                patch.object(screenshot, 'AzurLaneConfig') as config_type,
                patch.object(screenshot, 'Device') as device_type,
                redirect_stdout(io.StringIO()),
            ):
                device = screenshot.create_device(name, frame_rate=rate)
                config = config_type.return_value
                if configs:
                    config_type.assert_called_once_with(name, task=None)
                else:
                    config_type.assert_called_once_with('template')
                device_type.assert_called_once_with(
                    config,
                    scrcpy_frame_rate=rate,
                    screenshot_method_explicit=not bool(configs),
                )
                if not configs:
                    config.override.assert_called_once_with(
                        Emulator_Serial='127.0.0.1:5555', Emulator_PackageName='auto',
                        Emulator_ScreenshotMethod='scrcpy',
                    )
                device.disable_stuck_detection.assert_called_once_with()
                device.screenshot_interval_set.assert_called_once_with(0.)
                self.assertEqual(ScrcpyOptions.frame_rate, 10)

    def test_scrcpy_frame_rate_override_preserves_automation_default(self):
        from module.device.method.scrcpy.options import ScrcpyOptions

        for rate in (30, 60):
            with self.subTest(rate=rate):
                old_command = ScrcpyOptions.command_v120(frame_rate=rate)
                new_command = ScrcpyOptions.command_v125(frame_rate=rate)
                self.assertEqual(old_command[8], str(rate))
                self.assertIn(f'key_capture_rate={rate}', old_command[17])
                self.assertIn(f'max_fps={rate}', new_command)
                self.assertTrue(any(
                    arg.startswith('codec_options=') and f'key_capture_rate={rate}' in arg
                    for arg in new_command
                ))
        self.assertEqual(ScrcpyOptions.command_v120()[8], '10')
        self.assertIn('max_fps=10', ScrcpyOptions.command_v125())

    def test_capture_method_options_are_normalized_and_applied_before_device_init(self):
        with (
            patch.object(screenshot, 'alas_instance', return_value=[]),
            patch.object(screenshot, 'AzurLaneConfig') as config_type,
            patch.object(screenshot, 'Device') as device_type,
            redirect_stdout(io.StringIO()),
        ):
            screenshot.create_device(
                '5555',
                screenshot_method='adbnc',
                control_method='maatouch',
            )
        config = config_type.return_value
        config_type.assert_called_once_with('template')
        config.override.assert_any_call(
            Emulator_Serial='127.0.0.1:5555',
            Emulator_PackageName='auto',
            Emulator_ScreenshotMethod='ADB_nc',
        )
        config.override.assert_any_call(Emulator_ControlMethod='MaaTouch')
        device_type.assert_called_once_with(
            config,
            scrcpy_frame_rate=30,
            screenshot_method_explicit=True,
        )

        config_type.reset_mock()
        device_type.reset_mock()
        with (
            patch.object(screenshot, 'alas_instance', return_value=['demo']),
            patch.object(screenshot, 'AzurLaneConfig') as config_type,
            patch.object(screenshot, 'Device') as device_type,
            redirect_stdout(io.StringIO()),
        ):
            screenshot.create_device(
                'demo',
                screenshot_method='uiautomator',
                control_method='minitouch',
            )
        config = config_type.return_value
        config_type.assert_called_once_with('demo', task=None)
        config.override.assert_any_call(Emulator_ScreenshotMethod='uiautomator2')
        config.override.assert_any_call(Emulator_ControlMethod='minitouch')
        device_type.assert_called_once_with(
            config,
            scrcpy_frame_rate=30,
            screenshot_method_explicit=True,
        )

    def test_gui_entry_forwards_method_options(self):
        with patch.object(asset_crop, 'main', return_value=130) as crop_main:
            self.assertEqual(
                screenshot.main([
                    '--serial', '127.0.0.1:5555',
                    '--screenshot-method', 'adbnc',
                    '--control-method', 'minitouch',
                ]),
                0,
            )
        crop_main.assert_called_once_with([
            'live', '--serial', '127.0.0.1:5555', '--fps', '30',
            '--screenshot-method', 'ADB_nc', '--control-method', 'minitouch',
        ])

    def test_explicit_screenshot_method_skips_auto_emulator_override(self):
        from module.device.screenshot import Screenshot

        device = object.__new__(Screenshot)
        device._screenshot_method_explicit = True
        with (
            patch.object(device, 'nemu_ipc_available', return_value=True),
            patch.object(device, 'ldopengl_available', return_value=True),
        ):
            self.assertEqual(device.screenshot_method_override, '')

    def test_filtered_extract_does_not_clean_sibling_wrappers(self):
        row = button_extract.DataAssets(
            module="demo/probe",
            assets="SAMPLE",
            server="share",
            frame=1,
            file="./assets/share/demo/probe/SAMPLE.png",
            area=(1, 2, 3, 4),
            search=(1, 2, 3, 4),
            color=(10, 20, 30),
            button=(1, 2, 3, 4),
        )
        data = {"demo/probe": {"SAMPLE": {"share": {1: row}}}}
        with (
            patch.object(button_extract, "iter_assets", return_value=data),
            patch.object(button_extract.os, "makedirs"),
            patch.object(button_extract.os, "remove") as remove,
            patch.object(button_extract.CodeGenerator, "write") as write,
        ):
            generated = button_extract.generate_code(modules=["demo/probe"])
        remove.assert_not_called()
        write.assert_called_once()
        self.assertEqual(generated, ["./tasks/demo/assets/assets_demo_probe.py"])

    def test_filtered_extract_after_archiving_last_source(self):
        root = WORKTREE / '.cache' / 'asset-extract-tests' / uuid4().hex
        source = root / 'assets/share/demo/probe/deep/SAMPLE.png'
        source.parent.mkdir(parents=True)
        Image.fromarray(self.image).save(source)
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(root)

        module = 'demo/probe/deep'
        wrapper = Path(button_extract.generate_code([module])[0])
        previous = wrapper.read_text(encoding='utf-8')
        self.assertIn('SAMPLE = ButtonWrapper(', previous)
        source.rename(root / 'archived.png')
        with self.assertRaisesRegex(ValueError, 'No valid assets'):
            button_extract.generate_code(['demo/can_not_exist', module])
        self.assertFalse(Path('tasks/demo/assets/assets_demo_can_not_exist.py').exists())
        # This name flattens to the same filename, but owns a different directory.
        with self.assertRaisesRegex(ValueError, 'No valid assets'):
            button_extract.generate_code(['demo/probe_deep'])
        with self.assertRaisesRegex(ValueError, 'same wrapper'):
            button_extract.generate_code(['demo/probe_deep', module])
        self.assertEqual(wrapper.read_text(encoding='utf-8'), previous)

        # A malformed remaining image is not an empty module.
        bad = source.with_name('not-valid.png')
        bad.write_bytes(b'not a valid button name')
        with self.assertRaisesRegex(ValueError, 'No valid assets'):
            button_extract.generate_code([module])
        self.assertEqual(wrapper.read_text(encoding='utf-8'), previous)
        bad.rename(root / 'invalid.png')

        sibling = wrapper.with_name('assets_demo_other.py')
        sibling.write_text('KEEP = 1\n', encoding='utf-8')
        button_extract.generate_code([module])
        empty = wrapper.read_text(encoding='utf-8')
        self.assertIn('# Empty asset module: demo/probe/deep', empty)
        self.assertNotIn('SAMPLE', empty)
        button_extract.generate_code([module])
        self.assertEqual(wrapper.read_text(encoding='utf-8'), empty)
        self.assertEqual(sibling.read_text(encoding='utf-8'), 'KEEP = 1\n')
        (root / 'archived.png').rename(source)
        button_extract.generate_code([module])
        self.assertEqual(wrapper.read_text(encoding='utf-8'), previous)

    def test_make_dry_run_returns_structured_output_without_writing(self):
        output = io.StringIO()
        argv = [
            "make",
            "--image",
            str(SCREENSHOT),
            "--name",
            "ASSET_CROP_PROBE",
            "--kind",
            "base",
            "--box",
            "981,121,1190,193",
            "--namespace",
            "share",
            "--module",
            "dev_tools/probe",
            "--suite",
            "asset_crop",
            "--case",
            "dry-run",
            "--dry-run",
            "--json",
        ]
        with redirect_stdout(output):
            return_code = main(argv)
        result = json.loads(output.getvalue())
        self.assertEqual(return_code, 0)
        self.assertEqual(result["version"], 1)
        self.assertEqual(result["status"], "preview")
        self.assertFalse(Path(result["test_image"]).exists())
        self.assertFalse(Path(result["recipe"]).exists())
        self.assertFalse(Path(result["assets"][0]["path"]).exists())


class CapturePrivacyTest(unittest.TestCase):
    def setUp(self):
        self.output = WORKTREE / ".cache" / "capture-preview-tests" / uuid4().hex

    @staticmethod
    def frame(key, group="historical"):
        return fixture_image(WORKTREE / "tests" / "fixtures" / group / "manifest.json", key)

    @staticmethod
    def panel(title):
        image = np.full((720, 1280, 3), [41, 60, 85], np.uint8)
        cv2.putText(image, title, (75, 42), 0, 1, (255,) * 3, 2, 16)
        image[160:500, 340:950] = [200, 80, 121]
        return image

    def check_export(self, image, scene, private, public):
        before = image.copy()
        result = privacy.redact(image)
        self.assertEqual(result.scene, scene)
        json.dumps(result.masks)
        self.assertFalse(np.shares_memory(result.image, image))
        self.assertTrue(np.array_equal(image, before))
        selected = np.zeros(image.shape[:2], bool)
        for _, (x, y, r, b) in result.masks:
            selected[y:b, x:r] = True
        for x, y, r, b in private:
            self.assertTrue(selected[y:b, x:r].all(), (scene, x, y))
        for x, y, r, b in public:
            self.assertFalse(selected[y:b, x:r].any(), (scene, x, y))
        self.assertFalse(result.image[selected].any())
        self.assertTrue(np.array_equal(result.image[~selected], before[~selected]))

    def test_scene_fields_and_unrelated_corners(self):
        for group, key, scene, private, keep in (
            ("historical", "artena-home", "lobby", (5, 5, 210, 98), (36, 157, 86, 202)),
            ("historical", "artena-intl-home", "lobby", (5, 5, 210, 98), (0, 670, 210, 720)),
            ("historical", "20261017-004552-856", "lobby_menu", (0, 0, 211, 99), (749, 102, 1258, 712)),
            ("historical", "legacy-knights-guild-war-3-of-3-20260919", "guild_war",
             (28, 168, 310, 615), (859, 20, 915, 45)),
            ("knights", "20261020-211027-988", "guild_notice", (535, 278, 1020, 498), (590, 548, 693, 587)),
            ("knights", "20261020-211031-757", "guild_notice", (534, 300, 728, 545), (588, 638, 692, 673)),
            ("knights", "20261020-211849-489", "guild_notice", (534, 300, 728, 545), (588, 638, 692, 673)),
        ):
            with self.subTest(key=key):
                source = self.frame(key, group)
                self.check_export(source, scene, [private], [keep])
                x, y, r, b = private
                source[y:b, x:r] = [214, 66, 171]
                self.check_export(source, scene, [private], [keep])

    def test_arena_reward_requires_public_marker_at_the_row_boundary(self):
        names = [(165, 505, 320, 600), (780, 500, 1000, 545)]
        reward = (838, 545, 993, 602)
        controls = [(456, 629, 988, 697), (402, 520, 660, 590)]
        for key in ("20261015-165606-908", "20261015-165612-396", "20261021-001015-030"):
            with self.subTest(key=key):
                source = self.frame(key, "arena")
                self.check_export(source, "arena", names, [reward, *controls])
                # Keep the start flag and all surrounding pixels. A player
                # row, even with a shifted reward strip, must stay private.
                player = source.copy()
                player[500:602, 780:1000] = (57, 35, 48)
                cv2.putText(player, "Player 7", (793, 560), 0, .6, (240,) * 3, 2)
                self.check_export(player, "arena", [*names, reward], controls)
                player[561:602, 838:993] = source[545:586, 838:993]
                self.check_export(player, "arena", [*names, reward], controls)

    def test_login_before_and_after_account_appears(self):
        for key in ("20261029-221833-219", "20261029-222013-948", "20261029-194709-969",
                    "20261029-194905-434", "login-start-default-20261105", "login-start-event-20261105"):
            with self.subTest(key=key):
                image = self.frame(key, "login_update")
                for value in (0, 172):
                    image[665:, :330] = value
                    self.check_export(image, "login", [(0, 665, 330, 720)],
                                      [(550, 576, 725, 613), (1095, 635, 1265, 692)])

    def test_guild_fields_preserve_support_shop_and_close(self):
        private = [(765, 130, 1022, 652), (4, 105, 42, 310), (202, 195, 278, 244),
                   (8, 350, 277, 640), (0, 670, 562, 720), (709, 672, 1279, 719),
                   (1240, 56, 1280, 168), (915, 53, 1220, 66), (96, 0, 314, 24)]
        keep = [(66, 130, 192, 304), (815, 73, 931, 113), (993, 72, 1204, 115),
                (1030, 135, 1209, 630), (398, 152, 731, 618), (591, 682, 690, 709)]
        for key in ("20261018-141840-024", "20261018-142109-419", "20261018-184103-792",
                    "20261020-211036-975", "20261020-211920-535", "20261020-211923-116"):
            with self.subTest(key=key):
                image = self.frame(key, "knights")
                self.check_export(image, "members", private, keep)
                for x, y, r, b in private:
                    image[y:b, x:r] = (172, 87, 31)
                self.check_export(image, "members", private, keep)
        self.check_export(self.frame("20261012-125244-428", "knights"), "guild_shop", private[1:6],
                          [(990, 76, 1205, 113), (312, 130, 1208, 638)])

    @staticmethod
    def _self_editor():
        canvas = Image.new("RGB", (1280, 720), (28, 33, 42))
        draw = ImageDraw.Draw(canvas)
        draw.rectangle((154, 41, 1124, 662), fill=(10, 20, 35), outline=(134,) * 3, width=2)
        draw.rectangle((600, 509, 1102, 567), fill=(225,) * 3)
        draw.line((1075, 555, 1088, 542), fill=(145,) * 3, width=5)
        draw.line((1074, 558, 1090, 558), fill=(145,) * 3, width=2)
        font = ImageFont.load_default()
        for center, text in ((680, "Hero"), (852, "Frame"), (1024, "Card")):
            draw.rounded_rectangle((center - 79, 582, center + 79, 633), 10, outline=(69, 85, 111))
            draw.text((center, 608), text, font=font, fill=(206,) * 3, anchor="mm")
        draw.ellipse((942, 575, 953, 586), fill=(222, 85, 0))
        for x in (820, 1084):
            draw.ellipse((x - 12, 253, x + 12, 266), outline=(147,) * 3, width=2)
            draw.line((x - 11, 250, x + 11, 269), fill=(145,) * 3, width=3)
        draw.line((596, 687, 609, 700), fill=(150,) * 3, width=3)
        draw.line((609, 687, 596, 700), fill=(150,) * 3, width=3)
        draw.text((620, 684), "Close", font=font, fill=(174,) * 3)
        draw.rectangle((190, 89, 548, 618), fill=(165, 88, 53))
        draw.ellipse((235, 127, 515, 550), fill=(45, 127, 211))
        draw.rectangle((220, 19, 270, 39), fill=(64,) * 3)
        draw.rectangle((720, 444, 1100, 495), fill=(85, 145, 193))
        for x, y in ((109, 21), (861, 84), (861, 111), (751, 172), (766, 194)):
            draw.text((x, y), "Q7", font=font, fill=(154,) * 3)
        draw.text((615, 524), "M" * 20, font=font, fill=(28,) * 3)
        draw.rectangle((1024, 525, 1059, 549), fill=(37,) * 3)
        return np.array(canvas)

    def _over_lobby(self):
        frame = self._self_editor()
        lobby = self.frame("artena-intl-home")
        frame[:, 1126:] = lobby[:, 1126:] // 3
        frame[65:141, 1130:1270] = (103, 127, 140)
        return frame, lobby

    def test_owner_profile_fields_and_recovery(self):
        frame, lobby = self._over_lobby()
        private = [(22, 15, 207, 95), (190, 89, 549, 619), (605, 71, 1100, 210),
                   (611, 518, 1060, 556), (1130, 65, 1270, 141)]
        # The underlying toolbar and the first right-hand shortcut flank
        # the exposed chat strip. The left card has a narrow frame of its own.
        keep = [(217, 16, 275, 47), (592, 224, 1112, 505), (1067, 515, 1101, 566),
                (592, 573, 1117, 642), (583, 679, 701, 712), (600, 0, 1276, 55),
                (1131, 145, 1276, 545), (551, 89, 582, 619), (190, 621, 549, 646)]
        self.check_export(frame, "owner_profile", private, keep)
        wrapped = frame.copy()
        wrapped[65:181, 1130:1270] = 244
        cv2.putText(wrapped, "Fiction", (1140, 165), 0, .6, (34,) * 3, 1, 16)
        self.check_export(wrapped, "owner_profile", [*private, (1130, 141, 1270, 181)],
                          [(1131, 185, 1276, 545), (600, 0, 1276, 55)])
        damaged = frame.copy()
        damaged[682:710, 588:699] = 0
        seq = iter((lobby, frame, damaged, frame, lobby))
        rows = agent.collect(seq.__next__, self.output, count=5)
        self.assertEqual([r.get("scene") for r in rows], ["lobby", "owner_profile", None, "owner_profile", "lobby"])
        self.assertEqual(rows[2]["reason"], "panel")
        self.assertEqual({p.name for p in self.output.iterdir()}, {r["file"] for r in rows if "file" in r})
        for row in (rows[1], rows[3]):
            saved = agent._read(self.output / row["file"])
            for x, y, r, b in private:
                self.assertFalse(saved[y:b, x:r].any())
            for x, y, r, b in keep:
                self.assertTrue(np.array_equal(saved[y:b, x:r], frame[y:b, x:r]))

    def _four_outputs(self, image, name, *, withheld=False):
        directory = self.output / name
        before = image.copy()
        row, = agent.collect(lambda: image, directory)
        editor = screenshot.create_preview(Mock(), directory)
        editor.frame = image
        preview = editor._render()[:720, :, ::-1]
        item = CropItem("EXAMPLE", "base", 1, "share", "probe", (770, 130, 820, 148))
        recipe = CropRecipe("fiction.png", "privacy", "sample", (item,))
        plan = create_output_plan(image, recipe, worktree=directory, original_repo=directory)
        if withheld:
            self.assertEqual(row["status"], "withheld")
            self.assertTrue((preview == 38).all())
            with self.assertRaises(privacy.Withheld):
                screenshot.save_frame(image, directory)
            with self.assertRaises(AssetCropError):
                write_output_plan(plan, safe_sample=True)
            self.assertFalse(list(directory.rglob("*.png")))
        else:
            self.assertEqual(row["status"], "redacted")
            exported = agent._read(directory / row["file"])
            with redirect_stdout(io.StringIO()):
                quick = screenshot.save_frame(image, directory)
            write_output_plan(plan, safe_sample=True)
            for frame in (preview, agent._read(quick), agent._read(plan.test_image)):
                self.assertTrue(np.array_equal(frame, exported))
            self.assertTrue(np.array_equal(agent._read(plan.assets[0][1]), make_black_asset(before, item.box)))
        self.assertTrue(np.array_equal(image, before))
        return preview

    def test_clipped_member_edge_in_all_exports(self):
        for key in ("20261018-184107-923", "20261020-211920-535"):
            with self.subTest(key=key):
                source = self.frame(key, "knights")
                self.assertTrue(source[130, 789].any())
                saved = self._four_outputs(source, key)
                self.assertFalse(saved[130, 789].any())
                self.assertFalse(saved[130:648, 770:1018].any())
                for x, y, r, b in ((776, 72, 932, 114), (993, 71, 1204, 117), (1030, 132, 1210, 648),
                                   (322, 135, 734, 634), (590, 680, 692, 710)):
                    self.assertTrue(np.array_equal(saved[y:b, x:r], source[y:b, x:r]))

    def test_partial_profile_never_exports_lobby_background(self):
        frame, lobby = self._over_lobby()
        clean = self._four_outputs(frame, "complete")
        self.assertFalse(clean[88:620, 189:550].any())
        self.assertTrue(np.array_equal(clean[574:642, 592:1117], frame[574:642, 592:1117]))
        for name, (x, y, r, b) in (("left_eye", (805, 245, 836, 275)), ("right_eye", (1066, 242, 1103, 278)),
                                   ("signature", (599, 507, 1066, 569)), ("top", (151, 38, 1129, 45)),
                                   ("half", (0, 300, 1126, 720))):
            damaged = frame.copy()
            damaged[y:b, x:r] = 0
            with self.subTest(name=name):
                self._four_outputs(damaged, name, withheld=True)
        self.assertTrue(np.array_equal(clean, self._four_outputs(frame, "restored")))
        self.assertEqual(privacy.redact(lobby).scene, "lobby")

    def test_known_diagnostics_preserve_public_pixels(self):
        from tests.support.equipment_reroll import load_sample

        for group, key, scene in (
            ("login_update", "login-disconnect-tower-20261212", "disconnect"),
            ("dimensional_exploration", "20260921-105750-804", "dimensional_exploration_title"),
            ("dimensional_exploration", "20260922-081153-551", "dimensional_exploration_lobby"),
            ("dimensional_exploration", "20261006-225005-148", "exploration_event"),
            ("dimensional_exploration", "20261007-014348-592", "exploration_map"),
            ("sanctuary", "20261001-144421-780", "sanctuary_forest"),
            ("sanctuary", "20261001-144428-274", "sanctuary_forest"),
            ("sanctuary", "sanctuary-full-a-stable-20260921", "sanctuary_heart"),
            ("sanctuary", "20261001-160544-910", "sanctuary_heart"),
        ):
            with self.subTest(key=key):
                self.check_export(self.frame(key, group), scene, [], [(0, 0, 1280, 720)])
        for key in ("critical_damage", "replace_confirm"):
            self.check_export(load_sample(key), "equipment_reroll", [], [(0, 0, 1280, 720)])
        overlay = self.frame("login-disconnect-tower-20261212", "login_update")
        overlay[40:94, 10:210] = 210
        with self.assertRaises(privacy.Withheld):
            privacy.redact(overlay)

    def test_forge_upgrade_sheet_is_not_a_profile(self):
        for key in ("artena-arrow-low", "artena-intl-locked"):
            with self.subTest(key=key):
                self.check_export(self.frame(key), "artena_forge", [], [(0, 0, 1280, 720)])

    def test_geometry_transition_and_analysis_failure(self):
        source = self.frame("artena-home")
        source[:100, :210] = [99, 227, 52]
        scaled = cv2.resize(source, (1920, 1080))
        self.check_export(scaled, "lobby", [(0, 0, 322, 156)], [(0, 1000, 255, 1080)])
        partial = source.copy()
        partial[:, :640] = 0
        for invalid in (partial, source // 4, source[:, :1000], source[:, :, 0], source.astype(float),
                        self.panel("UNRELATED"), None):
            with self.assertRaises(privacy.Withheld):
                privacy.redact(invalid)
        with patch.object(Image.Image, "save", side_effect=OSError("Fiction")):
            self.assertEqual(agent.collect(lambda: source, self.output)[0]["reason"], "capture_or_write")
            self.assertFalse(self.output.exists())

    def test_cross_page_transient_messages(self):
        battle = self.frame("legacy-urgent-tasks-battle-manual-target")
        lobby = self.frame("artena-home")
        message = (896, 61, 1264, 124)
        for scene, original in (("lobby", lobby), ("battle", battle)):
            before = privacy.redact(original)
            source = original.copy()
            source[61:124, 896:1264] = 244
            for y, words in ((83, "Fiction: hello"), (110, "second line")):
                cv2.putText(source, words, (912, y), 0, .59, (35,) * 3, 1, 16)
            self.check_export(source, scene, [message], [(0, 190, 1280, 720), (1110, 15, 1252, 46)])
            self.assertTrue(np.array_equal(before.image, privacy.redact(original).image))

        # The portrait's bright outline and the first words can occupy the
        # same search window. Only the message owns pixels in that window.
        line = np.full((30, 367, 3), (253, 251, 243), np.uint8)
        cv2.putText(line, "Fiction: hello", (15, 21), 0, .6, (34,) * 3, 1, 16)
        for opacity in (.25, .5, 1.):
            with self.subTest(opacity=opacity):
                frame = battle.copy()
                frame[61:91, 897:1264] = line * opacity + battle[61:91, 897:1264] * (1 - opacity)
                self.check_export(frame, "battle", [(897, 61, 1264, 91)],
                                  [(0, 0, 895, 720), (895, 0, 1280, 55),
                                   (1266, 55, 1280, 93), (895, 93, 1280, 720)])
        self.check_export(battle, "battle", [], [(0, 0, 1280, 720)])

    def test_dimmed_chat_over_reconnect_preserves_diagnostics(self):
        message = (960, 61, 1264, 124)
        controls = [(0, 0, 1280, 50), (100, 82, 176, 151), (0, 200, 1280, 520)]
        for key in ("20261004-140222-304", "20261004-140225-272"):
            source = self.frame(key, "dimensional_exploration")
            self.check_export(source, "exploration_event_reconnect", [], [(0, 0, 1280, 720)])
            for opacity in (.1, .15, .5):
                with self.subTest(key=key, opacity=opacity):
                    frame = source.copy()
                    bubble = frame[61:124, 960:1264]
                    bubble[:] = 244
                    cv2.putText(bubble, "Fiction: hello", (15, 24), 0, .6, (34,) * 3, 1, 16)
                    cv2.putText(bubble, "reply", (15, 49), 0, .6, (34,) * 3, 1, 16)
                    bubble[:] = bubble * opacity
                    self.check_export(frame, "exploration_event_reconnect", [message], controls)
                    # A distant highlight or a hot pixel on the toolbar
                    # cannot turn an otherwise identical bubble public.
                    for x in (0, 1190):
                        bright = frame.copy()
                        bright[0, x] = 255
                        self.check_export(bright, "exploration_event_reconnect", [message], controls)
            clean = source.copy()
            clean[0, 0] = 255
            self.check_export(clean, "exploration_event_reconnect", [], [(0, 0, 1280, 720)])
            clean[61:124, 960:1264] = (253, 251, 243)
            self.check_export(clean, "exploration_event_reconnect", [], [(0, 0, 1280, 720)])

        # A single translucent row crosses both the dark lobby and a
        # bright shortcut. Neither the author nor the reply may be lost.
        for key, opacity in (("artena-intl-home", .5), ("artena-home", .25)):
            with self.subTest(key=key, opacity=opacity):
                lobby = self.frame(key)
                frame = lobby.copy()
                line = frame[61:91, 897:1264]
                line[:] = (253, 251, 243)
                for x, text in ((15, "Fiction:"), (296, "hello")):
                    cv2.putText(line, text, (x, 21), 0, .6, (34,) * 3, 1, 16)
                line[:] = line * opacity + lobby[61:91, 897:1264] * (1 - opacity)
                self.check_export(frame, "lobby", [(897, 61, 1264, 91)],
                                  [(880, 0, 1280, 50), (880, 98, 1280, 720)])
                self.check_export(lobby, "lobby", [], [(215, 0, 1280, 720)])

        # A fading message can coexist with an undimmed toolbar. Keep all
        # wrapped lines without covering the adjacent shortcut or button.
        frame = self.frame("artena-home")
        for value in (145, 250):
            with self.subTest(value=value):
                frame[61:200, 1087:1260] = value
                cv2.putText(frame, "Fiction", (1097, 84), 0, .6, (35,) * 3, 1, 16)
                cv2.putText(frame, "reply", (1097, 187), 0, .6, (35,) * 3, 1, 16)
                self.check_export(frame, "lobby", [(1087, 61, 1260, 200)],
                                  [(1087, 0, 1260, 55), (1087, 207, 1260, 460)])

    def test_error_queues_and_exports_use_the_same_copy(self):
        from datetime import datetime, timedelta
        from types import SimpleNamespace

        from module.logger import error

        first, second = (self.frame(k, "knights") for k in ("20261018-184107-923", "20261020-211920-535"))
        profile, _ = self._over_lobby()
        damaged = profile.copy()
        damaged[245:275, 805:836] = 0
        disconnect = self.frame("login-disconnect-tower-20261212", "login_update")
        inputs = [first, self.panel("UNRELATED"), damaged, second, profile, disconnect]
        expected = [privacy.redact(image).image for image in (first, second, profile, disconnect)]
        originals = [frame.copy() for frame in inputs]
        stamp = datetime(2026, 12, 20, 12)
        device = SimpleNamespace(screenshot_deque=[], screenshot_tracking=[])
        for i, frame in enumerate(inputs):
            when = stamp + timedelta(seconds=i)
            tracking = io.BytesIO()
            Image.fromarray(frame).save(tracking, format="PNG")
            device.screenshot_deque.append({"image": frame, "time": when})
            device.screenshot_tracking.append({"image": tracking, "time": when})
        tracked = device.screenshot_tracking.copy()
        for queue in (device.screenshot_deque, device.screenshot_tracking):
            # An extra valid frame triggers an analysis fault between successes.
            queue.insert(1, {"image": queue[0]["image"], "time": stamp + timedelta(milliseconds=50)})
        device.screenshot_tracking.insert(0, {"image": io.BytesIO(b"broken"), "time": stamp})
        self.output.mkdir(parents=True)
        log = self.output / "source.log"
        log.write_text("diagnostic", encoding="utf-8")
        analyze = privacy._layers
        calls = 0

        def flaky(gray):
            nonlocal calls
            calls += 1
            if calls in (2, 9):
                raise RuntimeError("private message")
            return analyze(gray)

        with (patch.object(error, "logger", log_file=log), patch.object(error, "_ERROR_ROOT", self.output),
              patch.object(privacy, "_layers", side_effect=flaky)):
            error.save_error_log(SimpleNamespace(Error_SaveError=True), device)
        folder, = (p for p in self.output.iterdir() if p.is_dir())
        self.assertEqual((folder / "log.txt").read_text(encoding="utf-8"), "diagnostic")
        for target in (folder, folder / "tracking"):
            saved = [agent._read(path) for path in sorted(target.glob("*.png"))]
            for actual, want in zip(saved, expected, strict=True):
                self.assertTrue(np.array_equal(actual, want))
            for frame in saved[:2]:
                self.assertFalse(frame[130, 789].any())
            self.assertFalse(saved[2][88:620, 189:550].any())
        for frame, original, data in zip(inputs, originals, tracked, strict=True):
            self.assertTrue(np.array_equal(agent._read(data["image"]), original))
            self.assertTrue(np.array_equal(frame, original))

    def test_safe_preview_and_raw_asset_crop(self):
        frame = self.frame("artena-home")
        frame[:95, :210] = (87, 200, 171)
        device = Mock()
        device.screenshot.return_value = frame
        editor = screenshot.create_preview(device, self.output)
        editor.frame = editor.frame_getter()
        self.assertFalse(editor._render()[:95, :210].any())
        self.assertTrue(np.array_equal(editor.frame, frame))
        with redirect_stdout(io.StringIO()):
            editor._action("capture")
        device.screenshot.assert_called_once_with()
        self.assertEqual(len(device.method_calls), 1)
        with Image.open(next(self.output.glob("*.png"))) as saved:
            self.assertFalse(np.array(saved)[:95, :210].any())
        editor.frame = self.panel("UNRELATED")
        self.assertTrue((editor._render()[:720] == 38).all())
        editor._action("capture")
        self.assertIn("未保存", editor.status)
        self.assertEqual(len(list(self.output.glob("*.png"))), 1)
        self.assertIsNone(screenshot.create_preview(device, raw_material=True).preview_filter)
        item = CropItem("EXAMPLE", "base", 1, "share", "probe", (10, 10, 50, 50))
        recipe = CropRecipe("fiction.png", "privacy", "fiction", (item,))
        plan = create_output_plan(frame, recipe, worktree=self.output, original_repo=self.output)
        write_output_plan(plan, safe_sample=True)
        with Image.open(plan.test_image) as sample, Image.open(plan.assets[0][1]) as crop:
            self.assertFalse(np.array(sample)[:95, :210].any())
            self.assertTrue(np.array_equal(np.array(crop), make_black_asset(frame, item.box)))

    def test_agent_input_and_read_only_transport(self):
        frame = self.frame("artena-home")
        frame[:95, :210] = (97, 123, 155)
        payload = io.BytesIO()
        Image.fromarray(frame).save(payload, format="PNG")
        stream = io.StringIO()
        with (patch.object(agent.subprocess, "run", return_value=Mock(stdout=payload.getvalue())) as run,
              patch.object(screenshot, "create_device") as create, redirect_stdout(stream)):
            result = screenshot.main(["agent", "--serial", "Fiction", "--count", "2", "--output", str(self.output)])
        self.assertEqual(result, 0)
        create.assert_not_called()
        self.assertEqual(run.call_count, 2)
        for call in run.call_args_list:
            self.assertEqual(call.args[0], ["adb", "-s", "Fiction", "exec-out", "screencap", "-p"])
            self.assertEqual(call.kwargs["stderr"], agent.subprocess.DEVNULL)
        records = json.loads(stream.getvalue())["frames"]
        self.assertNotIn("Fiction", stream.getvalue())
        for record in records:
            with Image.open(self.output / record["file"]) as image:
                self.assertFalse(np.asarray(image)[:95, :210].any())
        for args in (["--input", "Fiction.png"], ["--serial", "Fiction", "--count", "0"],
                     ["--serial", "Fiction", "--raw-material"]):
            with redirect_stdout(io.StringIO()) as stream, patch.object(agent, "_capture") as capture:
                self.assertNotEqual(agent.main(args), 0)
                capture.assert_not_called()
                self.assertNotIn("Fiction", stream.getvalue())


    def test_recipe_rebuild_checks_original_selection(self):
        frame = self.frame("artena-home")
        frame[8:61, 8:52] = (217, 21, 122)
        items = (CropItem("EXAMPLE", "base", 1, "share", "probe", (10, 10, 50, 50)),
                 CropItem("VISIBLE", "base", 1, "share", "probe", (441, 326, 534, 430)))
        recipe = CropRecipe("fiction.png", "privacy", "rebuild", items)
        plan = create_output_plan(frame, recipe, worktree=self.output, original_repo=self.output)
        write_output_plan(plan, safe_sample=True)
        saved = {path: path.read_bytes() for _, path in plan.assets}
        restored, source = asset_crop.load_recipe(plan.recipe_path)
        self.assertEqual(source, plan.test_image)
        sample = asset_crop.load_image(source)
        self.assertFalse(sample[8:61, 8:52].any())
        remake = create_output_plan(sample, restored, source_path=source, worktree=self.output,
                                    original_repo=self.output, persist_recipe=False)
        write_output_plan(remake, replace=True)
        for item, path in plan.assets:
            self.assertEqual(saved[path], path.read_bytes())
            self.assertTrue(np.array_equal(asset_crop.load_image(path), make_black_asset(frame, item.box)))
        self.assertEqual({p for p in self.output.rglob("*") if p.is_file()},
                         {source, plan.recipe_path, *saved})
        with patch.object(asset_crop, "load_image", return_value=sample), self.assertRaises(AssetCropError):
            write_output_plan(remake, replace=True)
        self.assertEqual(saved, {path: path.read_bytes() for path in saved})

    def test_quick_save_publication_failures(self):
        source = self.frame("artena-home")
        frozen = source.copy()
        safe = privacy.redact(source)
        target = self.output / 'capture.png'
        staging = self.output / 'capture.part'
        original = Path.open
        def partial(path, mode, *args, **kwargs):
            stream = original(path, mode, *args, **kwargs)
            if mode == 'xb':
                write = stream.write
                def truncate(data):
                    n = write(data[:17])
                    if isinstance(failure, BaseException):
                        raise failure
                    return len(data) if failure == 'wrong_length' else n
                stream.write = truncate
            return stream

        with patch.object(screenshot, 'datetime') as stamp, patch.object(
            screenshot, 'redact', return_value=safe
        ), redirect_stdout(io.StringIO()):
            stamp.strftime.return_value = 'capture'
            for failure in ('short', 'wrong_length', OSError(), KeyboardInterrupt()):
                with self.subTest(failure=type(failure).__name__, mode=str(failure)):
                    with patch.object(Path, 'open', partial), self.assertRaises((OSError, KeyboardInterrupt)):
                        screenshot.save_frame(source, self.output)
                    self.assertEqual(list(self.output.iterdir()), [])
            saved = screenshot.save_frame(source, self.output)
            self.assertEqual(Path(saved), target)
            previous = target.read_bytes()
            with self.assertRaises(FileExistsError):
                screenshot.save_frame(source, self.output)
            self.assertEqual(target.read_bytes(), previous)
            self.assertFalse(staging.exists())
            staging.write_bytes(previous[:17])
            with self.assertRaises(FileExistsError):
                screenshot.save_frame(source, self.output)
            self.assertEqual(staging.read_bytes(), previous[:17])
            self.assertEqual(target.read_bytes(), previous)
            self.assertEqual(list(self.output.glob('*.png')), [target])
        self.assertTrue(np.array_equal(frozen, source))

    def test_login_quick_retry_after_encode_interrupt(self):
        base = self.frame("login-start-event-20261105", "login_update")
        original = base.copy()
        prior = base.copy()
        prior[61:122, 899:1278] = 245
        cv2.putText(prior, "Fiction", (915, 84), 0, .63, (33,) * 3, 1, 16)
        with patch.object(screenshot, "datetime") as stamp, redirect_stdout(io.StringIO()) as log:
            stamp.strftime.side_effect = ["previous", "restored"]
            old = Path(screenshot.save_frame(prior, self.output))
            self.assertEqual(old, self.output / "previous.png")
            old_bytes = old.read_bytes()
            with Image.open(old) as saved:
                previous = np.asarray(saved)
                self.assertFalse(previous[645:, :435].any())
                self.assertFalse(previous[61:122, 899:1278].any())
                self.assertTrue(np.array_equal(previous[135:645], original[135:645]))
                self.assertTrue(np.array_equal(previous[:135, :892], original[:135, :892]))
            before = log.getvalue()
            self.assertEqual(before, f"截图已保存到: {self.output}/previous.png\n")
            with patch.object(Image.Image, "save", side_effect=KeyboardInterrupt), self.assertRaises(
                KeyboardInterrupt
            ):
                screenshot.save_frame(base, self.output)
            self.assertEqual(log.getvalue(), before)
            self.assertEqual(list(self.output.iterdir()), [old])
            fresh = Path(screenshot.save_frame(base, self.output))
            self.assertEqual(log.getvalue()[len(before):], f"截图已保存到: {self.output}/restored.png\n")
        self.assertEqual(fresh, self.output / "restored.png")
        self.assertEqual(set(self.output.iterdir()), {old, fresh})
        self.assertEqual(old.read_bytes(), old_bytes)
        self.assertNotEqual(fresh.read_bytes(), old_bytes)
        expected = original.copy()
        expected[645:, :435] = 0
        with Image.open(fresh) as restored:
            self.assertTrue(np.array_equal(np.asarray(restored), expected))
        self.assertTrue(np.array_equal(base, original))

    def test_quick_save_encoding_validation(self):
        source = self.frame("artena-home")
        corrupt = io.BytesIO()
        Image.new("RGB", (1280, 720)).save(corrupt, format='PNG')
        for data in (corrupt.getvalue()[:-12], corrupt.getvalue()):
            with self.subTest(size=len(data)), patch.object(
                Image.Image, 'save', lambda _, fp, payload=data, **kw: fp.write(payload)
            ), self.assertRaises(OSError):
                screenshot.save_frame(source, self.output)
            self.assertFalse(self.output.exists())

    def test_export_encoding_and_staged_bytes(self):
        from PIL.PngImagePlugin import PngInfo

        frame = self.frame("artena-home")
        original = frame.copy()
        safe = privacy.redact(frame).image
        extra = PngInfo()
        extra.add_text("Comment", "Fiction")
        payload = io.BytesIO()
        Image.fromarray(safe).save(payload, format="PNG", pnginfo=extra)
        wrong = io.BytesIO()
        Image.new("RGB", (1280, 720)).save(wrong, format="PNG")
        recipe = CropRecipe("fiction.png", "privacy", "probe", (
            CropItem("PROBE", "base", 1, "share", "probe", (441, 326, 534, 430)),
        ))
        plan = create_output_plan(frame, recipe, worktree=self.output, original_repo=self.output)

        def rejected():
            row, = agent.collect(lambda: frame, self.output)
            self.assertEqual(row, {"index": 1, "status": "withheld", "reason": "capture_or_write"})
            with self.assertRaises(AssetCropError):
                write_output_plan(plan, safe_sample=True)
            with self.assertRaises(OSError):
                screenshot.save_frame(frame, self.output)
            self.assertFalse(any(f.is_file() for f in self.output.rglob("*")))

        for raw in (wrong.getvalue()[:-12], wrong.getvalue(), payload.getvalue()):
            with self.subTest(size=len(raw)), patch.object(
                Image.Image, "save", lambda _, fp, data=raw, **kw: fp.write(data)
            ):
                rejected()

        read = Path.read_bytes
        with patch.object(Path, "read_bytes", lambda f: b"short" if f.suffix == ".part" else read(f)):
            rejected()
        row, = agent.collect(lambda: frame, self.output)
        self.assertEqual(row["status"], "redacted")
        self.assertTrue(np.array_equal(agent._read(self.output / row["file"]), safe))
        write_output_plan(plan, safe_sample=True)
        self.assertTrue(np.array_equal(agent._read(plan.test_image), safe))
        saved = plan.test_image.read_bytes()
        reuse = create_output_plan(frame, recipe, source_path=plan.test_image,
                                   worktree=self.output, original_repo=self.output)
        with self.assertRaisesRegex(AssetCropError, "原图"):
            write_output_plan(reuse, safe_sample=True, replace=True)
        self.assertEqual(plan.test_image.read_bytes(), saved)
        self.assertTrue(np.array_equal(original, frame))

    def test_interrupted_publication_and_quiet_errors(self):
        frame = self.frame("artena-home")
        stream = Mock()
        stream.__enter__ = Mock(return_value=stream)
        stream.__exit__ = Mock(return_value=False)
        for failure in (3, OSError("Fiction"), KeyboardInterrupt()):
            target = Mock()
            target.open.return_value = stream
            stream.write.side_effect = [failure]
            root = Mock()
            root.__truediv__ = Mock(return_value=target)
            with patch.object(agent, "Path", return_value=root):
                result = agent.collect(lambda: frame, self.output)
            self.assertEqual(result[0]["status"], "withheld")
            self.assertNotIn("file", result[0])
            target.rename.assert_not_called()
            target.unlink.assert_called_once_with(missing_ok=True)
        def noisy():
            print("Fiction")
            print("Fiction", file=sys.stderr)
            os.write(2, b"Fiction")
            raise OSError("Fiction")
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            result = agent.collect(noisy, self.output)
        self.assertEqual(out.getvalue() + err.getvalue(), "")
        self.assertNotIn("Fiction", json.dumps(result))
        self.assertFalse(self.output.exists())


class AssetArchiveTest(unittest.TestCase):
    def setUp(self):
        # Keep synthetic files in the ignored workspace cache. Do not delete
        # them in cleanup: this repository preserves temporary artifacts.
        self.root = WORKTREE / '.cache' / 'asset-archive-tests' / uuid4().hex
        self.source = self.root / 'assets/global_cn/probe/SAMPLE.png'
        self.source.parent.mkdir(parents=True)
        self.source.write_bytes(b'synthetic asset bytes')
        self.payload = self.source.read_bytes()
        self.pattern = 'assets/global_cn/probe/*.png'

    def plan(self):
        return asset_archive.create_archive_plan([self.pattern], root=self.root)

    def saved_preview(self):
        output = io.StringIO()
        with patch.object(asset_archive, 'ROOT', self.root), redirect_stdout(output):
            self.assertEqual(asset_archive.main(['move', self.pattern, '--save-plan']), 0)
        plan = json.loads(output.getvalue())
        self.assertEqual(json.loads((self.root / plan['preview']).read_text(encoding='utf-8')), plan)
        return plan

    def test_apply_uses_saved_preview_when_new_files_match(self):
        plan = self.saved_preview()
        extra = self.source.with_name('EXTRA.png')
        extra.write_bytes(b'newly matching asset')
        output = io.StringIO()
        with patch.object(asset_archive, 'ROOT', self.root), redirect_stdout(output):
            self.assertEqual(asset_archive.main(['apply', plan['preview']]), 0)
        result = json.loads(output.getvalue())
        self.assertEqual(result['manifest'], plan['manifest'])
        self.assertEqual(result['status'], 'written')
        self.assertEqual(len(result['files']), 1)
        self.assertEqual((self.root / result['files'][0]['archived_path']).read_bytes(), self.payload)
        self.assertFalse(self.source.exists())
        self.assertEqual(extra.read_bytes(), b'newly matching asset')
        self.assertEqual(json.loads((self.root / plan['preview']).read_text(encoding='utf-8')), plan)

    def test_apply_rejects_changed_source_before_moving_any_files(self):
        other = self.source.with_name('SECOND.png')
        other.write_bytes(b'original')
        plan = self.saved_preview()
        other.write_bytes(b'replaced')
        error = io.StringIO()
        with patch.object(asset_archive, 'ROOT', self.root), redirect_stderr(error):
            self.assertEqual(asset_archive.main(['apply', plan['preview']]), 2)
        self.assertIn('changed since preview', error.getvalue())
        self.assertEqual(self.source.read_bytes(), self.payload)
        self.assertEqual(other.read_bytes(), b'replaced')
        self.assertFalse((self.root / plan['manifest']).exists())

    def test_preview_records_hash_without_moving_or_creating_archive(self):
        output = io.StringIO()
        with patch.object(asset_archive, 'ROOT', self.root), redirect_stdout(output):
            self.assertEqual(asset_archive.main(['move', self.pattern, self.pattern]), 0)
        plan = json.loads(output.getvalue())
        self.assertEqual(plan['status'], 'preview')
        self.assertEqual(len(plan['files']), 1)
        self.assertEqual(plan['files'][0]['sha256'], hashlib.sha256(self.payload).hexdigest())
        self.assertEqual(self.source.read_bytes(), self.payload)
        self.assertFalse((self.root / asset_archive.ARCHIVE).exists())

    def test_move_preserves_bytes_paths_and_verifiable_manifest(self):
        plan = asset_archive.write_archive(self.plan(), root=self.root)
        record = plan['files'][0]
        self.assertEqual(record['original_path'], 'assets/global_cn/probe/SAMPLE.png')
        self.assertEqual(record['archived_path'], '.cache/unused-assets/global_cn/probe/SAMPLE.png')
        self.assertEqual((self.root / record['archived_path']).read_bytes(), self.payload)
        self.assertFalse(self.source.exists())
        self.assertTrue(record['moved'])
        stored = json.loads((self.root / plan['manifest']).read_text(encoding='utf-8'))
        self.assertEqual(stored, plan)
        output = io.StringIO()
        with patch.object(asset_archive, 'ROOT', self.root), redirect_stdout(output):
            self.assertEqual(asset_archive.main(['verify', plan['manifest']]), 0)
        self.assertEqual(json.loads(output.getvalue())['status'], 'verified')

    def test_destination_collision_keeps_entire_batch_in_place(self):
        other = self.source.with_name('SECOND.png')
        other.write_bytes(b'another asset')
        plan = self.plan()
        target = self.root / plan['files'][-1]['archived_path']
        target.parent.mkdir(parents=True)
        target.write_bytes(b'existing archive')
        with self.assertRaises(FileExistsError):
            asset_archive.write_archive(plan, root=self.root)
        self.assertEqual(self.source.read_bytes(), self.payload)
        self.assertEqual(other.read_bytes(), b'another asset')
        self.assertEqual(target.read_bytes(), b'existing archive')
        self.assertFalse((self.root / plan['manifest']).exists())

    def test_changed_source_and_paths_outside_workspace_are_rejected(self):
        plan = self.plan()
        self.source.write_bytes(b'changed asset')
        with self.assertRaisesRegex(ValueError, 'changed since preview'):
            asset_archive.write_archive(plan, root=self.root)
        self.assertTrue(self.source.exists())
        self.assertFalse((self.root / asset_archive.ARCHIVE).exists())
        for pattern in ('../assets/*.png', 'tests/*.png', str(self.source)):
            with self.subTest(pattern=pattern), self.assertRaises(ValueError):
                asset_archive.create_archive_plan([pattern], root=self.root)
        plan = self.plan()
        plan['files'][0]['archived_path'] = '../outside.png'
        with self.assertRaisesRegex(ValueError, 'Path outside'):
            asset_archive.write_archive(plan, root=self.root)
        self.assertTrue(self.source.exists())

    def test_verification_detects_changes_and_accepts_prior_manifest_format(self):
        plan = asset_archive.write_archive(self.plan(), root=self.root)
        legacy = {'version': 1, 'files': [{key: value for key, value in plan['files'][0].items()
                                        if key != 'moved'}]}
        self.assertEqual(asset_archive.verify_archive(legacy, root=self.root)['count'], 1)
        (self.root / legacy['files'][0]['archived_path']).write_bytes(b'corrupt archive')
        with self.assertRaisesRegex(ValueError, 'missing or changed'):
            asset_archive.verify_archive(legacy, root=self.root)

    def test_interrupted_move_keeps_progress_and_remaining_sources(self):
        other = self.source.with_name('SECOND.png')
        other.write_bytes(b'another asset')
        plan = self.plan()
        original_rename = Path.rename

        def fail_second(source, target):
            if source == other:
                raise OSError('controlled interruption')
            return original_rename(source, target)

        with patch.object(Path, 'rename', autospec=True, side_effect=fail_second):
            with self.assertRaisesRegex(OSError, 'controlled interruption'):
                asset_archive.write_archive(plan, root=self.root)
        stored = json.loads((self.root / plan['manifest']).read_text(encoding='utf-8'))
        self.assertEqual(stored['status'], 'failed')
        self.assertEqual([record['moved'] for record in stored['files']], [True, False])
        self.assertEqual((self.root / stored['files'][0]['archived_path']).read_bytes(), self.payload)
        self.assertEqual(other.read_bytes(), b'another asset')
