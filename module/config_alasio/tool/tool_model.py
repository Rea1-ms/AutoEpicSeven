import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_CommunityAuth_WaitTimeout = t.Literal[60, 180, 300, 600]


class CommunityAuth(a.GroupBase):
    CredentialsFile: str = ''
    WaitTimeout: LITERAL_CommunityAuth_WaitTimeout = 300


class BuyPenguins(a.GroupBase):
    BatchCount: e.Annotated[int, m.Meta(ge=1)] = 1


LITERAL_DimensionalExploration_StartStrategy = t.Literal['雇佣契约', '痛苦机械装置', '沉重包袱', '基础锻炼铁锤']


class DimensionalExploration(a.GroupBase):
    RunCount: e.Annotated[int, m.Meta(ge=1, le=999)] = 1
    StartStrategy: LITERAL_DimensionalExploration_StartStrategy = '雇佣契约'
    EventSampling: bool = False
    KnightPriority: str = '起源拉斯 > 亚敏'
    WarriorPriority: str = '卡瓦朱'
    RangerPriority: str = '尤贝乌斯 > 莉珈'
    MagePriority: str = '智武 > 研究者卡萝'
    HealerPriority: str = '罪戾的安洁莉卡 > 拉兹'
    ThiefPriority: str = '保健室老师律荷 > 转学生艾庭 > 可丽'
    UpgradePriority: str = ''


class DimensionalExplorationRuntime(a.GroupBase):
    Session: str = '{}'
    EventHistory: str = '{}'


LITERAL_EquipmentReroll_Stat1 = t.Literal[
    'Speed', 'AttackPercent', 'DefensePercent', 'HealthPercent', 'Effectiveness', 'Resistance', 'CriticalChance',
    'CriticalDamage', 'FlatAttack', 'FlatDefense', 'FlatHealth',
]


class EquipmentReroll(a.GroupBase):
    Stat1: LITERAL_EquipmentReroll_Stat1 = 'Speed'
    Value1: int = 5
    Stat2: LITERAL_EquipmentReroll_Stat1 = 'DefensePercent'
    Value2: int = 8
    Stat3: LITERAL_EquipmentReroll_Stat1 = 'HealthPercent'
    Value3: int = 8
    Stat4: LITERAL_EquipmentReroll_Stat1 = 'Resistance'
    Value4: int = 8
    MaxRefresh: int = 0
    MaxPoints: int = 0
    ReservePoints: int = 0


LITERAL_Episode_Mode = t.Literal['Main', 'Side']
LITERAL_Episode_Number = t.Literal[0, 1, 2, 3, 4, 5, 6]


class Episode(a.GroupBase):
    Mode: LITERAL_Episode_Mode = 'Main'
    Number: LITERAL_Episode_Number = 0
    MaxStages: a.T_INT_GE0 = 0
