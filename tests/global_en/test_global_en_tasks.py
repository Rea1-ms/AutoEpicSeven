"""Pixel and parsing regressions for the English (global_en) client tasks."""

import unittest
from pathlib import Path

import cv2

from module.config import server

# Load the page graph under the default language first, as production does; the graph is built
# at import time and depends on the language at that moment.
import tasks.base.page  # noqa: F401,E402

server.set_lang('global_en')

from tasks.arena.assets.assets_arena import CHALLENGE  # noqa: E402
from tasks.base.assets.assets_base_page import LOBBY_BACKGROUND  # noqa: E402
from tasks.base.assets.assets_base_popup import AD_BUFF_X_CLOSE  # noqa: E402
from tasks.knights.assets.assets_knights_activity_entries import ACTIVITY_PANEL_CHECK, SUPPORT_TAB_ENTRY  # noqa: E402
from tasks.knights.assets.assets_knights_activity_support_active import SUPPORT_ACTION  # noqa: E402
from tasks.knights.assets.assets_knights_activity_support_passive import REQUEST_ACTION  # noqa: E402
from tasks.knights.assets.assets_knights_activity_weekly_task import RECEIVE as KNIGHTS_RECEIVE  # noqa: E402
from tasks.knights.donate import parse_donation_quantity, parse_donation_stock  # noqa: E402
from tasks.mail.assets.assets_mail import RECEIVE as MAIL_RECEIVE  # noqa: E402
from tasks.login.assets.assets_login_popup import CHECK_IN_CONFIRM  # noqa: E402
from tasks.mail.mail import Mail, OcrMailRemainingTime  # noqa: E402
from tasks.dungeon.assets.assets_dungeon_action import COMBAT_RESULT_CONFIRM  # noqa: E402
from tasks.dungeon.assets.assets_dungeon_episode_story import (  # noqa: E402
    EPISODE_STORY_SKIP, EPISODE_STORY_SKIP_CHECK, EPISODE_STORY_SKIP_CONFIRM,
)
from tasks.dungeon.assets.assets_dungeon_episode_reward import (  # noqa: E402
    EPISODE_CHAPTER_REWARD, EPISODE_STORY_COMPLETE,
)
from tasks.pets.assets.assets_pets import ADOPTION_ONE_FREE, ADOPTION_RESULT  # noqa: E402
from tasks.secret_shop.assets.assets_secret_shop import BUY_BOTTOM, BUY_CONFIRM  # noqa: E402
from tasks.secret_shop.secret_shop import SecretShopRefreshDuration  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'global_en'


def load(name):
    return cv2.cvtColor(cv2.imread(str(FIXTURES / f'{name}.png')), cv2.COLOR_BGR2RGB)


class GlobalEnTemplateTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_en')

    def assert_only_on(self, button, name, others):
        self.assertTrue(button.match_template(load(name)), f'{button} not found on {name}')
        for other in others:
            self.assertFalse(button.match_template(load(other)), f'{button} wrongly found on {other}')

    def test_mail_receive(self):
        self.assert_only_on(MAIL_RECEIVE, 'mailbox', ('knights_aid', 'secret_shop'))

    def test_arena_challenge_needs_a_selected_opponent_color(self):
        image = load('arena_npc_selected')
        self.assertTrue(CHALLENGE.match_template_luma(image, similarity=0.8))
        self.assertTrue(CHALLENGE.match_color(image, threshold=30))

    def test_knights_guild_activity_buttons(self):
        self.assert_only_on(ACTIVITY_PANEL_CHECK, 'knights_aid', ('mailbox', 'secret_shop'))
        self.assert_only_on(SUPPORT_TAB_ENTRY, 'knights_aid', ('mailbox', 'secret_shop'))
        self.assertTrue(SUPPORT_ACTION.match_template(load('knights_aid')))
        self.assertTrue(REQUEST_ACTION.match_template(load('knights_request_dialog')))
        self.assertTrue(KNIGHTS_RECEIVE.match_template(load('knights_weekly')))

    def test_secret_shop_buttons(self):
        self.assertTrue(BUY_BOTTOM.match_template(load('secret_shop')))
        self.assertTrue(BUY_CONFIRM.match_template(load('shop_buy_popup')))
        self.assertFalse(BUY_CONFIRM.match_template(load('secret_shop')))

    def test_pets_adoption_buttons(self):
        self.assertTrue(ADOPTION_ONE_FREE.match_template(load('pets_adopt_dialog')))
        self.assertFalse(ADOPTION_ONE_FREE.match_template(load('pets_adoption_result')))
        self.assertTrue(ADOPTION_RESULT.match_template(load('pets_adoption_result')))
        self.assertFalse(ADOPTION_RESULT.match_template(load('pets_adopt_dialog')))

    def test_close_cross_sits_left_of_tap_to_close(self):
        for name in ('pets_adopt_dialog', 'knights_aid', 'knights_weekly', 'knights_request_dialog'):
            self.assertTrue(AD_BUFF_X_CLOSE.match_template(load(name)), name)
        self.assertFalse(AD_BUFF_X_CLOSE.match_template(load('lobby_main')))

    def test_hidden_lobby_interface_is_recognised_only_when_hidden(self):
        self.assertTrue(LOBBY_BACKGROUND.match_template(load('lobby_ui_hidden'), similarity=0.9))
        self.assertTrue(LOBBY_BACKGROUND.match_template(load('de_lobby_ui_hidden_alt'), similarity=0.9))
        self.assertFalse(LOBBY_BACKGROUND.match_template(load('lobby_main'), similarity=0.9))
        self.assertFalse(LOBBY_BACKGROUND.match_template(load('mailbox'), similarity=0.9))
        # Both English check-in overlays use the same Confirm label at slightly
        # different positions; the wrapper must carry a template for each.
        self.assertTrue(CHECK_IN_CONFIRM.match_template(load('de_checkin_merurin'), similarity=0.8))
        self.assertTrue(CHECK_IN_CONFIRM.match_template(load('de_checkin_newplayer'), similarity=0.8))
        self.assertFalse(CHECK_IN_CONFIRM.match_template(load('lobby_main'), similarity=0.8))

    def test_story_scene_skip_and_confirmation(self):
        scene, dialog = load('story_scene'), load('story_skip_dialog')
        self.assertTrue(EPISODE_STORY_SKIP.match_template(scene))
        self.assertFalse(EPISODE_STORY_SKIP_CHECK.match_template(scene))
        self.assertTrue(EPISODE_STORY_SKIP_CHECK.match_template(dialog))
        self.assertTrue(EPISODE_STORY_SKIP_CONFIRM.match_template(dialog))
        self.assertFalse(EPISODE_STORY_SKIP_CONFIRM.match_template(scene))

    def test_battle_result_confirm(self):
        self.assertTrue(COMBAT_RESULT_CONFIRM.match_template(load('battle_result')))
        self.assertFalse(COMBAT_RESULT_CONFIRM.match_template(load('story_scene')))

    def test_story_reward_popups(self):
        clear, reward = load('story_clear_popup'), load('received_reward_popup')
        self.assertTrue(EPISODE_STORY_COMPLETE.match_template(clear))
        self.assertFalse(EPISODE_STORY_COMPLETE.match_template(reward))
        self.assertTrue(EPISODE_CHAPTER_REWARD.match_template(reward))
        self.assertFalse(EPISODE_CHAPTER_REWARD.match_template(clear))


class GlobalEnParsingTests(unittest.TestCase):
    def test_mail_remaining_time_drops_the_word_left(self):
        ocr = OcrMailRemainingTime.__new__(OcrMailRemainingTime)
        ocr.lang = 'en'
        task = Mail.__new__(Mail)
        for raw, unit, value in (('6d left', 'd', 6), ('23h left', 'h', 23), ('Time Left 1d', 'd', 1)):
            state = task._parse_remaining_text(ocr.after_process(raw))
            self.assertTrue(state.valid, raw)
            self.assertEqual((state.unit, state.value), (unit, value), raw)

    def test_knights_donation_labels(self):
        self.assertEqual(parse_donation_stock('Owned: 694'), 694)
        self.assertEqual(parse_donation_stock('持有：1,234'), 1234)
        self.assertEqual(parse_donation_quantity('Support 1'), 1)
        self.assertEqual(parse_donation_quantity('支援5个'), 5)
        self.assertIsNone(parse_donation_quantity('Self'))

    def test_secret_shop_refresh_duration_reads_n_as_m(self):
        parser = SecretShopRefreshDuration.__new__(SecretShopRefreshDuration)
        parser.lang = 'en'
        for raw, minutes in (('57n', 57), ('57m', 57), ('5rn', 5)):
            self.assertEqual(parser.format_result(parser.after_process(raw)).total_seconds(), minutes * 60, raw)


if __name__ == '__main__':
    unittest.main()
