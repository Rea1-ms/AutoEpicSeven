import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class CommunityAuth(a.GroupBase):
    CredentialsFile: str = ''
    WaitTimeout: t.Literal[60, 180, 300, 600] = 300


class BuyPenguins(a.GroupBase):
    BatchCount: e.Annotated[int, m.Meta(ge=1)] = 1


class DimensionalExploration(a.GroupBase):
    RunCount: e.Annotated[int, m.Meta(ge=1, le=999)] = 1
    StartStrategy: t.Literal['雇佣契约', '痛苦机械装置', '沉重包袱', '基础锻炼铁锤'] = '雇佣契约'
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


class EquipmentReroll(a.GroupBase):
    Stat1: t.Literal[
        'Speed', 'AttackPercent', 'DefensePercent', 'HealthPercent', 'Effectiveness', 'Resistance', 'CriticalChance',
        'CriticalDamage', 'FlatAttack', 'FlatDefense', 'FlatHealth',
    ] = 'Speed'
    Value1: int = 5
    Stat2: t.Literal[
        'Speed', 'AttackPercent', 'DefensePercent', 'HealthPercent', 'Effectiveness', 'Resistance', 'CriticalChance',
        'CriticalDamage', 'FlatAttack', 'FlatDefense', 'FlatHealth',
    ] = 'DefensePercent'
    Value2: int = 8
    Stat3: t.Literal[
        'Speed', 'AttackPercent', 'DefensePercent', 'HealthPercent', 'Effectiveness', 'Resistance', 'CriticalChance',
        'CriticalDamage', 'FlatAttack', 'FlatDefense', 'FlatHealth',
    ] = 'HealthPercent'
    Value3: int = 8
    Stat4: t.Literal[
        'Speed', 'AttackPercent', 'DefensePercent', 'HealthPercent', 'Effectiveness', 'Resistance', 'CriticalChance',
        'CriticalDamage', 'FlatAttack', 'FlatDefense', 'FlatHealth',
    ] = 'Resistance'
    Value4: int = 8
    MaxRefresh: int = 0
    MaxPoints: int = 0
    ReservePoints: int = 0


class Episode(a.GroupBase):
    Mode: t.Literal['Main', 'Side'] = 'Main'
    Number: t.Literal[0, 1, 2, 3, 4, 5, 6] = 0
    MaxStages: a.T_INT_GE0 = 0
