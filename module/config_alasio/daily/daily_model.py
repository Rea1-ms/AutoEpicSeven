import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class MissionReward(a.GroupBase):
    ClaimDailyRewards: bool = True
    DailyPriority: bool = True
    DailyPlan: str = '{}'
    DailyBudget: str = '{}'


class RedeemCodeRuntime(a.GroupBase):
    Results: str = '{}'


LITERAL_Mail_CollectWithin = t.Literal['1h', '1d']


class Mail(a.GroupBase):
    CollectWithin: LITERAL_Mail_CollectWithin = '1d'
    LastCheckAt: a.T_DATETIME = a.DEFAULT_TIME
    LastRemainingText: str = ''
    LastRemainingSince: a.T_DATETIME = a.DEFAULT_TIME


class CommunityAio(a.GroupBase):
    CredentialsFile: str = ''


LITERAL_Knights_RequestItem = t.Literal['LowerLevelFairyFlower', 'BeginnerPenguin']


class Knights(a.GroupBase):
    ClaimSigninRateReward: bool = True
    Support: bool = True
    SupportLowerLevelFairyFlower: bool = True
    SupportBeginnerPenguin: bool = True
    RequestItem: LITERAL_Knights_RequestItem = 'LowerLevelFairyFlower'
    WeeklyTask: bool = True
    WorldBoss: bool = True


LITERAL_KnightsTeamBattle_ReminderLeadMinutes = t.Literal[30, 60, 120, 180]


class KnightsTeamBattle(a.GroupBase):
    TeamBattle: bool = True
    Reminder: bool = False
    ReminderLeadMinutes: LITERAL_KnightsTeamBattle_ReminderLeadMinutes = 60
    ReminderLastEnd: str = ''


LITERAL_Arena_BurnoutMode = t.Literal['Daily', 'Burnout']
LITERAL_Arena_WeeklyReward = t.Literal['Skystone', 'MysticMedals']


class Arena(a.GroupBase):
    BurnoutMode: LITERAL_Arena_BurnoutMode = 'Daily'
    ClaimWeeklyRewards: bool = True
    ClaimWeeklyBattleRewards: bool = True
    ClaimBattlePassRewards: bool = True
    NPCCombat: bool = True
    NPCCombatFastBattle: bool = True
    NPCCombatCount: int = 5
    WeeklyReward: LITERAL_Arena_WeeklyReward = 'Skystone'


LITERAL_StoreDaily_BuyConquestMobility40 = t.Literal[0, 1, 2, 3]


class StoreDaily(a.GroupBase):
    BuyDailyFreeItem: bool = True
    BuyFriendshipMobility40: bool = True
    BuyFriendshipArenaFlag: bool = True
    BuyConquestMobility40: LITERAL_StoreDaily_BuyConquestMobility40 = 0


LITERAL_StoreWeekly_BuyInheritanceMorogora = t.Literal[0, 1, 2]
LITERAL_StoreWeekly_BuyFriendshipGiftSelectionChest = t.Literal[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10]


class StoreWeekly(a.GroupBase):
    BuyConquestMorogora: bool = False
    BuyFriendshipArtifactEnhancementStone: LITERAL_StoreDaily_BuyConquestMobility40 = 0
    BuyInheritanceMorogora: LITERAL_StoreWeekly_BuyInheritanceMorogora = 0
    BuyInheritancePotentialFragments: LITERAL_StoreWeekly_BuyInheritanceMorogora = 0
    BuyInheritanceEquipmentReforgingStoneSelectionChest: bool = False
    BuyInheritanceLesserArtifactCharm: LITERAL_StoreDaily_BuyConquestMobility40 = 0
    BuyInheritanceGreaterArtifactCharm: bool = False
    BuyInheritanceLesserAccessoryCharm: LITERAL_StoreDaily_BuyConquestMobility40 = 0
    BuyInheritanceGreaterAccessoryCharm: bool = False
    BuyFriendshipGiftSelectionChest: LITERAL_StoreWeekly_BuyFriendshipGiftSelectionChest = 0


class PetsGift(a.GroupBase):
    LastClaimAt: a.T_DATETIME = a.DEFAULT_TIME


LITERAL_Combat_Domain = t.Literal['Hunt', 'SpiritAltar', 'Saint37', 'Episode4']
LITERAL_Combat_Element = t.Literal['Dark', 'Light', 'Water', 'Fire', 'Nature']
LITERAL_Combat_AltarGrade = t.Literal['Pri', 'Mid', 'High', 'Hell']
LITERAL_Combat_HuntGrade = t.Literal['Mid', 'High', 'Hell', 'Dimensional']
LITERAL_Combat_Episode4Material = t.Literal[
    'CATALYST_RARE_BENEVOLENT', 'CATALYST_RARE_SECRET', 'CATALYST_RARE_FIGHTING_SPIRIT', 'CATALYST_RARE_SNIPER',
    'HEART_OF_THE_WOODS', 'CATALYST_RARE_OATH', 'CATALYST_RARE_MYSTERIOUS', 'CATALYST_EPIC_OATH', 'BREATH_OF_KARMA',
    'CATALYST_EPIC_SNIPER', 'CATALYST_EPIC_FIGHTING_SPIRIT', 'FROZEN_SEED', 'CATALYST_EPIC_BENEVOLENT',
    'CATALYST_EPIC_MYSTERIOUS', 'CATALYST_EPIC_SECRET', 'TRACES_OF_BRILLIANCE',
]
LITERAL_Combat_RepeatCombatGearMode = t.Literal['Sell', 'Extract']
LITERAL_Combat_RepeatCombatEquipmentScore = t.Literal[22, 24, 26, 28, 30, 32]
LITERAL_Combat_RepeatCombatHeroSpeed = t.Literal[2, 3, 4]
LITERAL_Combat_RepeatCombatLegendarySpeed = t.Literal[2, 3, 4, 5]
LITERAL_Combat_HuntBoss = t.Literal['Wyvern', 'Golem', 'Banshee', 'Azimanak', 'Caides', 'Ogre']
LITERAL_Combat_EpisodeNumber = t.Literal[1, 2, 3, 4, 5]


class Combat(a.GroupBase):
    BurnoutMode: LITERAL_Arena_BurnoutMode = 'Daily'
    Domain: LITERAL_Combat_Domain = 'Hunt'
    Element: LITERAL_Combat_Element = 'Water'
    AltarGrade: LITERAL_Combat_AltarGrade = 'Hell'
    HuntGrade: LITERAL_Combat_HuntGrade = 'Hell'
    Episode4Material: LITERAL_Combat_Episode4Material = 'BREATH_OF_KARMA'
    FastCombat: bool = True
    FastCombatCount: int = 10
    RepeatCombatCount: int = 5
    RepeatCombatLeifCount: int = 1
    RepeatCombatPrioritizeStamina: bool = True
    RepeatCombatGearMode: LITERAL_Combat_RepeatCombatGearMode = 'Extract'
    RepeatCombatEquipmentScore: LITERAL_Combat_RepeatCombatEquipmentScore = 28
    RepeatCombatHeroSpeedFilter: bool = True
    RepeatCombatHeroSpeed: LITERAL_Combat_RepeatCombatHeroSpeed = 4
    RepeatCombatLegendarySpeedFilter: bool = True
    RepeatCombatLegendarySpeed: LITERAL_Combat_RepeatCombatLegendarySpeed = 4
    RepeatCombatFlatMainStatExceptSpeed: bool = True
    RepeatCombatExcludeOtherworldLegendary: bool = False
    Saint37AutoRecycle: bool = False
    HuntBoss: LITERAL_Combat_HuntBoss = 'Wyvern'
    AltarBalance: bool = False
    EpisodeNumber: LITERAL_Combat_EpisodeNumber = 4


LITERAL_UrgentTasks_Difficulty = t.Literal['Normal', 'Superior']


class UrgentTasks(a.GroupBase):
    Enable: bool = True
    Difficulty: LITERAL_UrgentTasks_Difficulty = 'Superior'
    LastCheckAt: a.T_DATETIME = a.DEFAULT_TIME


LITERAL_CombatFarmCombat_FastCombatCount = t.Literal[10]


class CombatFarmCombat(Combat):
    FastCombat: bool = False
    FastCombatCount: LITERAL_CombatFarmCombat_FastCombatCount = 10


class CombatRuntime(a.GroupBase):
    Session: str = '{}'


LITERAL_SecretShop_CompletionMode = t.Literal['RefreshCount', 'PurchaseCount']


class SecretShop(a.GroupBase):
    OnlyFree: bool = True
    MaxRefresh: int = 10
    BuyCovenantBookmark: bool = True
    BuyMysticMedal: bool = True
    CompletionMode: LITERAL_SecretShop_CompletionMode = 'RefreshCount'
    TargetCovenant: int = 10
    TargetMystic: int = 10


class Gacha(a.GroupBase):
    CollectGoldenInheritance: bool = True


class GachaResult(a.GroupBase):
    SaveScreenshot: bool = True
    OcrResult: bool = False


LITERAL_SpecialActivity_ArtenaMode = t.Literal['normal', 'smart', 'accelerated']


class SpecialActivity(a.GroupBase):
    GetDailyReward: bool = True
    GetTaskReward: bool = True
    GetFreeGacha: bool = True
    GetEnergyDrink: bool = True
    GetAlenciaDailyReward: bool = True
    RunArtenaForge: bool = False
    ArtenaMode: LITERAL_SpecialActivity_ArtenaMode = 'smart'
    BuyHucheMysticMedals: bool = False


class ActivityRuntime(a.GroupBase):
    TaskRewardClaimedAt: a.T_DATETIME = a.DEFAULT_TIME
    FreeGacha20CheckedAt: a.T_DATETIME = a.DEFAULT_TIME
    CheckedEvents: str = '{}'


LITERAL_KnightsShopWeekly_MysticMedals = t.Literal[0, 1]
LITERAL_KnightsShopWeekly_RareCatalystChest = t.Literal[0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
LITERAL_KnightsShopWeekly_EpicCatalystChest = t.Literal[0, 1, 2, 3, 4, 5]


class KnightsShopWeekly(a.GroupBase):
    MysticMedals: LITERAL_KnightsShopWeekly_MysticMedals = 0
    RareCatalystChest: LITERAL_KnightsShopWeekly_RareCatalystChest = 0
    EpicCatalystChest: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    CatalystChest: LITERAL_StoreWeekly_BuyFriendshipGiftSelectionChest = 0
    ReforgingStoneChest: LITERAL_KnightsShopWeekly_MysticMedals = 0


LITERAL_KnightsShopMonthly_ReforgeMaterialChest = t.Literal[0, 1, 2, 3, 4]


class KnightsShopMonthly(a.GroupBase):
    EquipmentResetStone: LITERAL_KnightsShopWeekly_MysticMedals = 0
    AccessoryResetStone: LITERAL_KnightsShopWeekly_MysticMedals = 0
    Level85ManastoneChest: LITERAL_KnightsShopWeekly_MysticMedals = 0
    Level88ManastoneChest: LITERAL_KnightsShopWeekly_MysticMedals = 0
    ConversionGemChest: LITERAL_StoreWeekly_BuyInheritanceMorogora = 0
    GoldTransmitStone: LITERAL_StoreWeekly_BuyInheritanceMorogora = 0
    EpicSpiritBloom: LITERAL_StoreWeekly_BuyFriendshipGiftSelectionChest = 0
    Molagora: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    FireConnection: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    NatureConnection: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    IceConnection: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    ReforgingStoneChest: LITERAL_KnightsShopWeekly_EpicCatalystChest = 0
    ReforgeMaterialChest: LITERAL_KnightsShopMonthly_ReforgeMaterialChest = 0


class KnightsShopRuntime(a.GroupBase):
    Purchases: str = '{}'


class SecretShopRuntime(a.GroupBase):
    Session: str = '{}'


class LimitedActivity(a.GroupBase):
    GetFreeGacha: bool = True
    GetMeirinReward: bool = True
    GetSupportReward: bool = True
    GetCompletionRecord: bool = True
    GetDetectiveSearch: bool = True
    GetEpicPathDailyReward: bool = True
    GetCarrotReward: bool = True
    GetRoyalMaidReward: bool = True


class ResourceRuntime(a.GroupBase):
    State: str = '{}'
