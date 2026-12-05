"""Game resource observations stored in the Alasio dashboard groups."""

from datetime import datetime, timezone

from module.config.stored.classes import NaturalRecovery, StoredArenaFlag, StoredStamina
from module.config_alasio.task_config import bind_task_config


class DashboardItem:
    def __init__(self, view, group):
        self.view = view
        self.group = group

    @property
    def value(self):
        return self.group.Value

    @value.setter
    def value(self, value):
        self.set(value)

    @property
    def total(self):
        return self.group.Total

    @property
    def time(self):
        # E7 reset and natural-recovery calculations use local wall time.
        return self.group.Time.astimezone().replace(tzinfo=None)

    def set(self, value, total=None):
        # A repeat menu can show only the amount. Preserve the last observed
        # cap. Bonuses may also put the amount above the natural-recovery cap.
        with self.view.batch_set():
            self.group.Value = value
            if total is not None:
                self.group.Total = total
            self.group.Time = datetime.now(timezone.utc).replace(microsecond=0)


class RecoveringDashboardItem(NaturalRecovery, DashboardItem):
    def __init__(self, view, group, recover_seconds):
        super().__init__(view, group)
        self.RECOVER_SECONDS = recover_seconds


def dashboard_item(config, name, *, optional=False):
    view = bind_task_config(config, 'Dashboard')
    if view.legacy is not None:
        if optional:
            return getattr(getattr(view.legacy, 'stored', None), name, None)
        return getattr(view.legacy.stored, name)
    group = getattr(view, name)
    if name == 'Stamina':
        return RecoveringDashboardItem(view, group, StoredStamina.RECOVER_SECONDS)
    if name == 'ArenaFlag':
        return RecoveringDashboardItem(view, group, StoredArenaFlag.RECOVER_SECONDS)
    return DashboardItem(view, group)
