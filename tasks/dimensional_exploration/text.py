"""Language layer for Dimensional Exploration.

The state machine was written against the overseas Chinese client and compares OCR text with
Chinese words. Each word has an English counterpart here; ``is_term`` accepts either, so the
same code serves both clients. English forms are compared lower-cased without spaces.
"""
import re

from module.config import server

TERMS = {
    # reward-card buttons
    'recruit_hero': ('招募英雄', 'recruithero'),
    'select_loot': ('选择战利品', 'selectloot'),
    'hero_rank_up': ('英雄升阶', 'heropromotion', 'heroranku', 'herorankup'),
    'claim_done': ('完成领取', 'claimed', 'claimcomplete', 'receivecomplete', 'received'),
    'shop': ('商店', 'shop'),
    'investment': ('未来投资', 'futureinvestment'),
    'restore_life': ('恢复生命体征', 'restorevitals', 'restorevitalsigns', 'recovervitals'),
    'sold_out': ('购买完毕', 'soldout', 'purchased'),
    'all_classes': ('全职业', 'allclass', 'allclasses'),
    'revival_required': ('revivalrequired', 'revivalneeded', 'requiresrevival'),
}
LOOT_WORDS = {
    'cn': ('速度', '攻击力', '暴击', '伤害'),
    'en': ('speed', 'attack', 'crit', 'damage'),
}
CLASS_TERMS = {
    'KnightPriority': ('骑士', 'knight'),
    'WarriorPriority': ('战士', 'warrior'),
    'RangerPriority': ('射手', 'ranger'),
    'MagePriority': ('魔导士', 'mage'),
    'HealerPriority': ('精灵师', 'soulweaver'),
    'ThiefPriority': ('盗贼', 'thief'),
}


def is_english() -> bool:
    return server.lang == 'global_en'


def ocr_lang() -> str:
    return 'en' if is_english() else 'cn'


def squash(text: str) -> str:
    return re.sub(r'[\s\W_]+', '', text or '').lower()


def is_term(text: str, key: str) -> bool:
    text = squash(text)
    return any(squash(t) == text for t in TERMS[key])


def has_term(text: str, key: str) -> bool:
    text = squash(text)
    return any(squash(t) in text for t in TERMS[key])


def loot_words():
    return LOOT_WORDS['en' if is_english() else 'cn']
