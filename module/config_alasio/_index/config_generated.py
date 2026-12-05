import typing as t

from alasio.config.base import AlasioConfigBase

from .mod_entry import MOD_ENTRY

if t.TYPE_CHECKING:
    from ..aes import aes_model as aes
    from ..daily import daily_model as daily
    from ..dashboard import dashboard_model as dashboard
    from ..monthly import monthly_model as monthly
    from ..tool import tool_model as tool


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class ConfigGenerated(AlasioConfigBase):
    """
    A generated config struct to fool IDE's type-predict and auto-complete
    """
    entry = MOD_ENTRY

    """
    ========== nav: aes ==========
    """
    # ----- Alas -----
    Game: "aes.Game"
    Notifications: "aes.Notifications"

    # ----- Restart -----
    # Scheduler: "aes.AesScheduler"

    """
    ========== nav: daily ==========
    """
    # ----- MissionReward -----
    # Scheduler: "aes.AesScheduler"
    MissionReward: "daily.MissionReward"

    # ----- Mail -----
    # Scheduler: "aes.AesScheduler"
    Mail: "daily.Mail"

    # ----- RedeemCode -----
    # Scheduler: "aes.AesScheduler"
    RedeemCodeRuntime: "daily.RedeemCodeRuntime"

    # ----- CommunityAio -----
    # Scheduler: "aes.AesScheduler"
    CommunityAio: "daily.CommunityAio"

    # ----- DataUpdate -----
    # Scheduler: "aes.AesScheduler"
    ResourceRuntime: "daily.ResourceRuntime"

    # ----- SanctuaryDaily -----
    # Scheduler: "aes.AesScheduler"

    # ----- Knights -----
    # Scheduler: "aes.AesScheduler"
    Knights: "daily.Knights"
    KnightsTeamBattle: "daily.KnightsTeamBattle"
    KnightsShopWeekly: "daily.KnightsShopWeekly"
    KnightsShopMonthly: "daily.KnightsShopMonthly"
    KnightsShopRuntime: "daily.KnightsShopRuntime"

    # ----- Arena -----
    # Scheduler: "aes.AesScheduler"
    Arena: "daily.Arena"

    # ----- Store -----
    # Scheduler: "aes.AesScheduler"
    StoreDaily: "daily.StoreDaily"
    StoreWeekly: "daily.StoreWeekly"

    # ----- PetsGift -----
    # Scheduler: "aes.AesScheduler"
    PetsGift: "daily.PetsGift"

    # ----- SecretShop -----
    # Scheduler: "aes.AesScheduler"
    SecretShop: "daily.SecretShop"
    SecretShopRuntime: "daily.SecretShopRuntime"

    # ----- Combat -----
    # Scheduler: "aes.AesScheduler"
    Combat: "daily.Combat"
    UrgentTasks: "daily.UrgentTasks"
    CombatRuntime: "daily.CombatRuntime"

    # ----- Gacha -----
    # Scheduler: "aes.AesScheduler"
    Gacha: "daily.Gacha"
    GachaResult: "daily.GachaResult"

    # ----- Pets -----
    # Scheduler: "aes.AesScheduler"

    # ----- SpecialActivity -----
    # Scheduler: "aes.AesScheduler"
    SpecialActivity: "daily.SpecialActivity"
    ActivityRuntime: "daily.ActivityRuntime"

    # ----- LimitedActivity -----
    # Scheduler: "aes.AesScheduler"
    LimitedActivity: "daily.LimitedActivity"

    """
    ========== nav: monthly ==========
    """
    # ----- SanctuaryMonthly -----
    # Scheduler: "aes.AesScheduler"
    SanctuaryMonthly: "monthly.SanctuaryMonthly"

    """
    ========== nav: tool ==========
    """
    # ----- CombatFarm -----
    # Scheduler: "aes.AesScheduler"
    # Combat: "daily.CombatFarmCombat"
    # CombatRuntime: "daily.CombatRuntime"

    # ----- CommunityAuth -----
    # Scheduler: "aes.ManualRequest"
    CommunityAuth: "tool.CommunityAuth"

    # ----- BuyPenguins -----
    # Scheduler: "aes.ManualRequest"
    BuyPenguins: "tool.BuyPenguins"

    # ----- DimensionalExploration -----
    # Scheduler: "aes.ManualRequest"
    DimensionalExploration: "tool.DimensionalExploration"
    DimensionalExplorationRuntime: "tool.DimensionalExplorationRuntime"

    # ----- EquipmentReroll -----
    # Scheduler: "aes.ManualRequest"
    EquipmentReroll: "tool.EquipmentReroll"

    # ----- Episode -----
    # Scheduler: "aes.ManualRequest"
    Episode: "tool.Episode"

    # ----- AutomatonTower -----
    # Scheduler: "aes.ManualRequest"

    """
    ========== nav: device ==========
    """

    """
    ========== nav: dashboard ==========
    """
    # ----- Dashboard -----
    Gold: "dashboard.Gold"
    Skystone: "dashboard.Skystone"
    Stamina: "dashboard.Stamina"
    EquipmentInventory: "dashboard.EquipmentInventory"
    DailyActivity: "dashboard.DailyActivity"
    ArenaRank: "dashboard.ArenaRank"
    ArenaFlag: "dashboard.ArenaFlag"
    ConquestPoint: "dashboard.ConquestPoint"
    ShadowCommission: "dashboard.ShadowCommission"
    TeamBattle: "dashboard.TeamBattle"
