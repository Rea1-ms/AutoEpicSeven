# ruff: noqa: E402
"""Offline account-rank and UI-route regressions with controlled page labels."""

import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np

from module.config import server

server.set_lang('cn')

from module.base.button import ClickButton
from module.base.resource import Resource, release_resources
from module.exception import GamePageUnknownError
from module.ocr.models import OCR_MODEL
from tasks.base.account_level import AccountLevel, parse_account_level
from tasks.base.assets.assets_base_main_page import OCR_ACCOUNT_LEVEL
from tasks.base.assets.assets_base_page import MAIN_GOTO_COMMON_ACTIVITY, MAIN_GOTO_SECRET_SHOP
from tasks.base.page import Page, page_main, page_common_activity, page_secret_shop, page_sanctuary, page_inventory
from tasks.base.route_entry import match_route_entry
from tests.support.history_main_navigation import Route, frame, image_from_asset


WORKTREE = Path(__file__).resolve().parents[2]


class RankTests(unittest.TestCase):
    def test_rank_boundary_and_super_rank_are_distinct(self):
        for text, kind, value, unlocked in (
            ('Rank.1', 'rank', 1, False), ('Rank.69', 'rank', 69, False),
            ('Rank.70', 'rank', 70, True), ('S.Rank.1', 'srank', 1, True),
            ('S.Rank.20', 'srank', 20, True), (' s. Rank 。 20 ', 'srank', 20, True),
            ('SRank20', 'srank', 20, True),
        ):
            with self.subTest(text=text):
                result = parse_account_level(text)
                self.assertEqual((result.kind, result.value, result.milestone_unlocked), (kind, value, unlocked))

    def test_invalid_or_prefixless_ocr_is_unknown(self):
        for text in ('', '20', '69', 'Rank.0', 'Rank.71', 'Rank.100', 'S.Rank.0', 'S.Rank.21', 'xRank.70', 'Rank.69junk'):
            with self.subTest(text=text):
                self.assertIsNone(parse_account_level(text))

    def test_non_main_does_not_read_and_clears_previous_hint(self):
        ui = Route([frame(0, pages=[page_secret_shop])])
        ui.account_level = AccountLevel('srank', 20)
        with patch('tasks.base.account_level.Ocr') as reader:
            self.assertIsNone(ui.read_main_account_level())
            reader.assert_not_called()
            self.assertIsNone(ui.account_level)

    def test_overlay_does_not_read_rank(self):
        ui = Route([frame(0, overlay=True)])
        with patch('tasks.base.account_level.Ocr') as reader:
            self.assertIsNone(ui.read_main_account_level())
            reader.assert_not_called()

    def test_unknown_rank_clears_previous_hint_and_normalizes_language(self):
        ui = Route([frame(0)])
        ui.account_level = AccountLevel('srank', 20)
        with patch('tasks.base.account_level.Ocr') as reader:
            reader.return_value.ocr_single_line.return_value = '20'
            self.assertIsNone(ui.read_main_account_level())
            reader.assert_called_once_with(OCR_ACCOUNT_LEVEL, lang='cn', name='AccountLevel')
            self.assertIsNone(ui.account_level)

    def test_current_account_does_not_inherit_another_instance(self):
        first, second = Route([frame(0)]), Route([frame(0)])
        first.account_level = AccountLevel('srank', 20)
        self.assertIsNone(second.account_level)


class MatchingTests(unittest.TestCase):
    def tearDown(self):
        server.set_lang('cn')
        Page.clear_connection()

    def test_priority_is_geometry_based_for_each_server_and_rank(self):
        for lang in ('cn', 'global_cn'):
            server.set_lang(lang)
            for wrapper in (MAIN_GOTO_COMMON_ACTIVITY, MAIN_GOTO_SECRET_SHOP):
                for lower in (False, True):
                    with self.subTest(lang=lang, entry=wrapper.name, lower=lower):
                        expected = sorted(wrapper.buttons, key=lambda asset: asset.area[1], reverse=lower)[0]
                        with patch.object(expected, 'match_template_luma', return_value=True) as detect:
                            click = match_route_entry(wrapper, np.zeros((720, 1280, 3), dtype=np.uint8), lower)
                        detect.assert_called_once()
                        self.assertEqual(click.button, expected.button)

    def test_click_snapshot_ignores_wrapper_cache_and_later_offsets(self):
        wrapper = MAIN_GOTO_COMMON_ACTIVITY
        upper, lower = sorted(wrapper.buttons, key=lambda asset: asset.area[1])
        self.assertTrue(wrapper.match_template_luma(image_from_asset(lower)))
        click = match_route_entry(wrapper, image_from_asset(upper, (3, 2)), True)
        self.assertIsInstance(click, ClickButton)
        expected = tuple(value + (3 if index % 2 == 0 else 2) for index, value in enumerate(upper._button))
        self.assertEqual(click.button, expected)
        self.assertIsNone(match_route_entry(wrapper, np.zeros((720, 1280, 3), dtype=np.uint8), False))
        self.assertEqual(click.button, expected)


class NavigationTests(unittest.TestCase):
    def tearDown(self):
        server.set_lang('cn')
        Page.clear_connection()

    def test_language_check_is_shared_until_full_release_or_language_change(self):
        server.set_lang('cn')
        first = Route([frame(0)])
        second = Route([frame(0)])
        with patch.object(first, 'ui_goto') as go, patch.object(second, 'ui_goto') as repeat:
            self.assertFalse(first.handle_lang_check(page_sanctuary))
            self.assertTrue(first.acquire_lang_checked())
            go.assert_called_once_with(page_main)
            self.assertFalse(second.acquire_lang_checked())

            release_resources(next_task='Arena')
            self.assertFalse(second.acquire_lang_checked())
            repeat.assert_not_called()

            release_resources()
            self.assertTrue(second.handle_lang_check(page_main))
            self.assertFalse(first.handle_lang_check(page_main))
            server.set_lang('global_cn')
            self.assertTrue(second.acquire_lang_checked())
            repeat.assert_called_once_with(page_main)
            self.assertEqual(server.lang, 'global_cn')

    def test_language_check_survives_only_partial_release_failures(self):
        ui = Route([frame(0)])
        for name in ('ocr', 'asset'):
            for lang in (None, 'cn', 'global_en'):
                with self.subTest(target=name, lang=lang):
                    server.set_lang('cn')
                    self.assertTrue(ui.handle_lang_check(page_main))
                    asset = Mock()
                    target = OCR_MODEL if name == 'ocr' else asset
                    failure = RuntimeError('release failed')
                    with (patch.object(Resource, 'instances', {'asset': asset}),
                          patch.object(target, 'resource_release', side_effect=failure),
                          self.assertRaises(RuntimeError) as raised):
                        if lang is None:
                            release_resources()
                        else:
                            server.set_lang(lang)
                    self.assertIs(raised.exception, failure)
                    self.assertEqual(server.lang, lang or 'cn')
                    self.assertTrue(ui.handle_lang_check(page_main))
                    self.assertFalse(ui.handle_lang_check(page_main))

        # A task handoff keeps the same session even when an asset fails.
        server.set_lang('cn')
        self.assertTrue(ui.handle_lang_check(page_main))
        asset = Mock()
        asset.resource_release.side_effect = RuntimeError('asset failed')
        with patch.object(Resource, 'instances', {'asset': asset}), self.assertRaisesRegex(RuntimeError, 'asset failed'):
            release_resources(next_task='Arena')
        self.assertFalse(ui.handle_lang_check(page_main))

    def test_language_check_interrupted_or_invalid_result_is_retried(self):
        ui = Route([frame(0)])
        for hook, failure in (('ui_goto', GamePageUnknownError()), ('ui_goto', AttributeError()),
                              ('check_lang_from_map_plane', RuntimeError())):
            with self.subTest(hook=hook, error=type(failure)):
                server.set_lang('global_cn')
                with (patch.object(ui, 'ui_goto') as goto, patch.object(ui, 'check_lang_from_map_plane') as check,
                      self.assertRaises(type(failure)) as raised):
                    (goto if hook == 'ui_goto' else check).side_effect = failure
                    ui.acquire_lang_checked()
                self.assertIs(raised.exception, failure)
                self.assertTrue(ui.handle_lang_check(page_main))
        for result in (None, 'cn'):
            with self.subTest(result=result):
                server.set_lang('global_en')
                with patch.object(ui, 'check_lang_from_map_plane', return_value=result):
                    ui.handle_lang_check(page_main)
                self.assertTrue(ui.handle_lang_check(page_main))

    def test_language_check_cannot_confirm_a_new_session_during_navigation(self):
        ui = Route([frame(0)])
        ui.ui_current = page_main
        for lang in (None, 'cn', 'global_en'):
            with self.subTest(lang=lang):
                server.set_lang('cn')

                def reset(page, lang=lang):
                    if lang is None:
                        release_resources()
                    else:
                        server.set_lang(lang)

                with (patch.object(ui, 'ui_goto', side_effect=reset) as goto,
                      patch.object(ui, 'ui_get_current_page') as scan, patch.object(ui, 'ui_leave_special')):
                    ui.ui_ensure(page_main)
                    goto.assert_called_once_with(page_main)
                    self.assertEqual(scan.call_count, 2)
                self.assertTrue(ui.handle_lang_check(page_main))
                self.assertFalse(ui.handle_lang_check(page_main))

    def test_both_servers_both_layouts_go_through_actual_ui_goto(self):
        for lang in ('cn', 'global_cn'):
            server.set_lang(lang)
            for wrapper, target in ((MAIN_GOTO_COMMON_ACTIVITY, page_common_activity), (MAIN_GOTO_SECRET_SHOP, page_secret_shop)):
                for index, asset in enumerate(sorted(wrapper.buttons, key=lambda asset: asset.area[1])):
                    with self.subTest(lang=lang, target=target.name, index=index):
                        rank = 'S.Rank.1' if index else 'Rank.69'
                        nav = Route([frame(0, image_from_asset(asset), rank=rank), frame(.2, pages=[target])])
                        nav.run_route(target)
                        self.assertEqual(len(nav.clicks), 1)
                        self.assertEqual(nav.clicks[0][2], asset._button)
                        self.assertIsInstance(nav.clicks[0][1], ClickButton)
                        self.assertEqual(nav.index, 1)

    def test_wrong_or_unknown_rank_still_tries_other_layout(self):
        upper = min(MAIN_GOTO_COMMON_ACTIVITY.buttons, key=lambda asset: asset.area[1])
        for rank in ('S.Rank.20', 'nonsense'):
            with self.subTest(rank=rank):
                nav = Route([frame(0, image_from_asset(upper), rank=rank), frame(.2, pages=[page_common_activity])])
                nav.run_route(page_common_activity)
                self.assertEqual(nav.clicks[0][2], upper._button)

    def test_no_match_times_out_without_default_or_stale_click(self):
        wrapper = MAIN_GOTO_COMMON_ACTIVITY
        self.assertTrue(wrapper.match_template_luma(image_from_asset(wrapper.buttons[0])))
        nav = Route([frame(at, pages=[page_main, page_inventory]) for at in range(10)])
        with self.assertRaisesRegex(GamePageUnknownError, 'UI route entry not found'):
            nav.run_route(page_common_activity)
        self.assertEqual(nav.clicks, [])
        self.assertTrue(all(page.parent is None for page in Page.iter_pages()))

    def test_temporary_miss_retries_on_fresh_frame(self):
        asset = MAIN_GOTO_COMMON_ACTIVITY.buttons[1]
        nav = Route([frame(0), frame(.3, image_from_asset(asset)), frame(.5, pages=[page_common_activity])])
        nav.run_route(page_common_activity)
        self.assertEqual([(at, box) for at, _, box in nav.clicks], [(.3, asset._button)])

    def test_layout_change_after_failed_click_relocates(self):
        lower, upper = MAIN_GOTO_COMMON_ACTIVITY.buttons
        nav = Route([
            frame(0, image_from_asset(lower), rank='S.Rank.20'),
            frame(.4, image_from_asset(upper)),
            frame(2.1, image_from_asset(upper)),
            frame(2.3, pages=[page_common_activity]),
        ])
        nav.run_route(page_common_activity)
        self.assertEqual([(at, box) for at, _, box in nav.clicks], [(0, lower._button), (2.1, upper._button)])
        self.assertEqual(nav.reader.ocr_single_line.call_count, 2)

    def test_destination_exit_does_not_wait_for_click_interval(self):
        asset = MAIN_GOTO_COMMON_ACTIVITY.buttons[0]
        nav = Route([frame(0, image_from_asset(asset)), frame(.1), frame(.2, pages=[page_common_activity])])
        nav.run_route(page_common_activity)
        self.assertEqual(len(nav.clicks), 1)
        self.assertEqual(nav.index, 2)

    def test_empty_initial_image_is_captured(self):
        asset = MAIN_GOTO_COMMON_ACTIVITY.buttons[0]
        nav = Route([frame(0, image_from_asset(asset)), frame(.2, pages=[page_common_activity])], initial_image=False)
        nav.run_route(page_common_activity)
        self.assertEqual(len(nav.clicks), 1)
        self.assertEqual(nav.index, 1)

    def test_confirmation_new_frame_with_overlay_blocks_click(self):
        asset = MAIN_GOTO_COMMON_ACTIVITY.buttons[0]
        nav = Route([
            frame(0, image_from_asset(asset), confirm_next=True),
            frame(.2, image_from_asset(asset), overlay=True),
            frame(.4, image_from_asset(asset)), frame(.6, pages=[page_common_activity]),
        ])
        nav.run_route(page_common_activity)
        self.assertEqual([at for at, _, _ in nav.clicks], [.4])
        self.assertEqual(nav.reader.ocr_single_line.call_count, 1)

    def test_fixed_route_needs_neither_rank_nor_entry_matching(self):
        nav = Route([frame(0), frame(.2, pages=[page_sanctuary])])
        with patch.object(nav, '_ui_match_route_entry') as matcher:
            nav.run_route(page_sanctuary)
            matcher.assert_not_called()
        self.assertEqual(len(nav.clicks), 1)
        nav.reader.ocr_single_line.assert_not_called()

    def test_network_recovery_precedes_target_exit(self):
        nav = Route([frame(0, pages=[page_common_activity], recovery=True), frame(.5, pages=[page_common_activity])])
        nav.run_route(page_common_activity)
        self.assertEqual(nav.index, 1)
        self.assertEqual(nav.clicks, [])

    def test_server_import_and_graph_routes_in_fresh_processes(self):
        code = """
import sys
import module.config.server as server
server.server = {package!r}
server.set_lang({lang!r})
assert 'tasks.base.main_page' not in sys.modules, 'Selecting a language imported the main page'
assert 'tasks.base.page' not in sys.modules, 'Selecting a language registered the page graph'
from tasks.base.ui import UI
from tasks.base.page import Page, page_main, page_secret_shop, page_common_activity, page_menu
for destination in (page_secret_shop, page_common_activity):
    assert destination in page_main.links_need_match
    Page.init_connection(destination)
    assert page_main.parent == destination
    assert page_menu.parent is not None
    Page.init_connection(page_main)
    assert destination.parent == page_main
    Page.clear_connection()
"""
        for package, lang in (('CN-Official', 'cn'), ('OVERSEA-Play', 'global_cn'), ('OVERSEA-Play', 'global_en')):
            with self.subTest(package=package, lang=lang):
                result = subprocess.run(
                    [sys.executable, '-B', '-X', 'utf8', '-c', code.format(package=package, lang=lang)],
                    cwd=WORKTREE, capture_output=True, text=True, encoding='utf-8', timeout=30, check=False,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
