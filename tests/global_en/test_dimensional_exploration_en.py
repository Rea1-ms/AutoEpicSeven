"""Dimensional Exploration on the English client: screen recognition and wording."""

import unittest
from pathlib import Path
from types import SimpleNamespace

import cv2

from module.config import server

import tasks.base.page  # noqa: F401,E402  (page graph is built at import under the default language)

server.set_lang('global_en')

from tasks.dimensional_exploration.assets import assets_dimensional_exploration as A  # noqa: E402
from tasks.dimensional_exploration.assets.assets_dimensional_exploration_navigation import (  # noqa: E402
    PREVIEW_BOSS,
)
from tasks.dungeon.assets.assets_dungeon_episode_story import EPISODE_STORY_SKIP  # noqa: E402
from tasks.dimensional_exploration.assets.assets_dimensional_exploration_event_intro import (  # noqa: E402
    EVENT_INTRO_GIANT_EYE,
)
from tasks.dimensional_exploration.events.sampling import inspect_option  # noqa: E402
from tasks.dimensional_exploration.policy import name_key, normalize, parse_counter, priorities  # noqa: E402
from tasks.dimensional_exploration.recognition.vision import ExplorationVision  # noqa: E402
from tasks.dimensional_exploration.heroes.recruitment import same_hero  # noqa: E402
from tasks.dimensional_exploration.text import has_term, is_term  # noqa: E402

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures' / 'global_en'

#: (asset, fixture that shows it, fixture that must not)
SCREENS = (
    ('TITLE_CHECK', 'de_title', 'de_lobby'),
    ('TITLE_ENTER', 'de_title', 'de_lobby'),
    ('LOBBY_START', 'de_lobby', 'de_title'),
    ('SUPPLY_CHECK', 'de_supply', 'de_lobby'),
    ('SUPPLY_CONFIRM', 'de_supply', 'de_title'),
    ('HERO_PICKER_CHECK', 'de_hero_picker', 'de_title'),
    ('HERO_PICKER_CHECK', 'de_hero_picker_allclass', 'de_map_preview'),
    ('PREPARE_CHECK', 'de_prepare', 'de_title'),
    ('BATTLE_START', 'de_prepare', 'de_title'),
    ('VICTORY_CHECK', 'de_victory', 'de_prepare'),
    ('ROSTER_TITLE', 'de_roster', 'de_rest'),
    ('REST_CHECK', 'de_rest', 'de_event'),
    ('ROOM_LEAVE', 'de_rest', 'de_title'),
    ('SUPPLY_LOOT', 'de_supply_room', 'de_rest'),
    ('SETTLEMENT_CHECK', 'de_settlement', 'de_victory'),
    ('SETTLEMENT_CLOSE', 'de_settlement', 'de_title'),
    ('SHOP_CHECK', 'de_shop', 'de_lobby'),
    ('BUY_CHECK', 'de_buy', 'de_shop'),
    ('BUY_CONFIRM', 'de_buy', 'de_shop'),
    ('BUY_CANCEL', 'de_buy', 'de_shop'),
    ('BUY_CURRENCY', 'de_buy', 'de_shop'),
    ('REWARD_LEAVE_CHECK', 'de_reward_leave', 'de_shop'),
    ('REWARD_LEAVE_CONFIRM', 'de_reward_leave', 'de_shop'),
    ('REWARD_LEAVE_CANCEL', 'de_reward_leave', 'de_shop'),
    ('REVIVE_CHECK', 'de_revive', 'de_roster_down'),
    ('SACRIFICE_CHECK', 'de_sacrifice', 'de_shop'),
    ('SACRIFICE_CONFIRM', 'de_sacrifice', 'de_shop'),
)


def load(name):
    return cv2.cvtColor(cv2.imread(str(FIXTURES / f'{name}.png')), cv2.COLOR_BGR2RGB)


class ScreenTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_en')

    def test_templates_match_their_screens_only(self):
        for name, shown, absent in SCREENS:
            button = getattr(A, name)
            with self.subTest(asset=name):
                self.assertTrue(button.match_template(load(shown), similarity=0.8), f'{name} not on {shown}')
                self.assertFalse(button.match_template(load(absent), similarity=0.8), f'{name} wrongly on {absent}')
        # Preview titles live in the navigation wrapper module; the boss clear
        # cutscene reuses the shared story toolbar.
        for name, button, shown, absent in (
                ('PREVIEW_BOSS', PREVIEW_BOSS, 'de_boss_preview', 'de_map_preview'),
                ('STORY_SKIP', EPISODE_STORY_SKIP, 'de_boss_story', 'de_map_preview'),
                ('EVENT_INTRO_GIANT_EYE', EVENT_INTRO_GIANT_EYE,
                 'de_event_intro_giant_eye', 'de_map_preview'),
                ('EVENT_INTRO_GIANT_EYE_FOLLOWUP', EVENT_INTRO_GIANT_EYE,
                 'de_event_intro_eye_followup', 'de_map_preview')):
            with self.subTest(asset=name):
                self.assertTrue(button.match_template(load(shown), similarity=0.8), f'{name} not on {shown}')
                self.assertFalse(button.match_template(load(absent), similarity=0.8), f'{name} wrongly on {absent}')
        # Dead rows replace the hero name with "Revival Required"; two dead
        # rows share that label but the full roster must still be readable.
        health = ExplorationVision(load('de_roster_down')).roster_health()
        self.assertIsNotNone(health)
        self.assertEqual(len(health), 4)
        self.assertEqual(sum(1 for hero in health if has_term(hero.name, 'revival_required')), 2)


class WordingTests(unittest.TestCase):
    def setUp(self):
        server.set_lang('global_en')

    def test_terms_accept_both_languages(self):
        self.assertTrue(is_term('Recruit Hero', 'recruit_hero'))
        self.assertTrue(is_term('招募英雄', 'recruit_hero'))
        self.assertTrue(has_term('Knight Recruitment Ticket', 'recruit_hero') is False)
        self.assertTrue(has_term('Sold Out', 'sold_out'))
        self.assertTrue(is_term('Received', 'claim_done'))
        self.assertTrue(has_term('Revival Required', 'revival_required'))
        self.assertEqual(parse_counter('(0/1)'), (0, 1))

    def test_hero_names_survive_ocr_decoration(self):
        self.assertTrue(same_hero('* Khawazu *+*', 'Khawazu'))
        self.assertTrue(same_hero('Taranor GuardO', 'Taranor Guard'))
        self.assertFalse(same_hero('Armin', 'Helen'))
        self.assertEqual(priorities('Armin > Adventurer Ras'), ('Armin', 'AdventurerRas'))

    def test_chinese_normalisation_is_unchanged(self):
        self.assertEqual(normalize('起源 拉斯：'), '起源拉斯')
        self.assertEqual(normalize('50%'), '50%')

    def test_event_option_costs_in_english(self):
        def option(text):
            return inspect_option(SimpleNamespace(text=text, index=0, available=True))
        self.assertEqual(option('Take the fragments dropped by the ghost.').tier, 0)
        self.assertEqual(option('Share warmth. Decrease Health of all Heroes by 25%, and increase Hero Rank').tier, 5)
        self.assertEqual(option('Decrease Health of 1 random Hero by 40%, and gain Book of the Sun').tier, 4)
        self.assertEqual(option('Leave.').tier, 2)
        self.assertEqual(option('Spend 100 Dimensional Fragments to open the chest').tier, 1)
        self.assertEqual(option('Fight the guardian').tier, 6)
        self.assertIsNone(option('Decrease Health of all Heroes by 100%'))


if __name__ == '__main__':
    unittest.main()
