import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class Gold(a.DashboardAmount):
    pass


class Skystone(a.DashboardAmount):
    pass


class Stamina(a.DashboardDynamicTotal):
    pass


class EquipmentInventory(a.DashboardDynamicTotal):
    pass


class DailyActivity(a.DashboardDynamicTotal):
    Total: a.T_INT_GE0 = 100


class ArenaRank(a.DashboardDynamicTotal):
    Total: a.T_INT_GE0 = 38


class ArenaFlag(a.DashboardDynamicTotal):
    pass


class ConquestPoint(a.DashboardAmount):
    pass


class ShadowCommission(a.DashboardDynamicTotal):
    Total: a.T_INT_GE0 = 30


class TeamBattle(a.DashboardText):
    pass
