"""Adapt shared game facts to the activity flows this task implements."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

import module.config.server as server
from module.game_info.catalog import INFO_PATH, INFO_TIMEZONE, load_info
from module.game_info.timeline import render_timeline as render_game_timeline


EVENT_TIMEZONE = INFO_TIMEZONE
CALENDAR_PATH = INFO_PATH
DEFAULT_FREE_GACHA_20_ID = "free_gacha_20_2026_08_27"
SUPPORTED_MODES = ("legacy", "support_reward", "completion_record", "epic_path", "alencia_handbook", "royal_maid",
                   "artena_idle_forge")
# English assets currently cover Artena's Idle Forge only. Keep the remaining
# activity modes gated until their English UI is captured and verified.
GLOBAL_EN_ACTIVITY_MODES = ("artena_idle_forge",)
ACTIVITY_TASK_MODES = {
    "LimitedActivity": ("support_reward", "completion_record", "epic_path", "royal_maid"),
    "SpecialActivity": ("legacy", "alencia_handbook", "artena_idle_forge"),
}
ACTIVITY_OPTIONS = {
    "LimitedActivity": {
        "support_reward": "LimitedActivity_GetSupportReward",
        "completion_record": "LimitedActivity_GetCompletionRecord",
        "epic_path": "LimitedActivity_GetEpicPathDailyReward",
        "royal_maid": "LimitedActivity_GetRoyalMaidReward",
    },
    "SpecialActivity": {
        "alencia_handbook": "SpecialActivity_GetAlenciaDailyReward",
        "artena_idle_forge": "SpecialActivity_RunArtenaForge",
    },
}


@dataclass(frozen=True)
class ActivityWindow:
    event_id: str
    name: str
    mode: str
    server_family: str
    start: datetime
    end: datetime
    refresh_hours: int = 0
    refresh_hour: int | None = None

    @classmethod
    def from_period(cls, period):
        # The last week is exchange/custom orders only. An earlier
        # account-specific deadline is checked inside the forge.
        end = (period.grace_start or period.end) if period.kind == "artena_idle_forge" else period.end
        return cls(period.event_id, period.name, period.kind, period.server_family, period.start, end,
                   period.values.get("refresh_hours", 0), period.values.get("refresh_hour"))

    def contains(self, now: datetime) -> bool:
        return self.start <= now < self.end

    def _refresh_cycle_start(self, now: datetime) -> datetime:
        if not self.refresh_hours:
            return self.start
        interval = timedelta(hours=self.refresh_hours)
        anchor = self.start if self.refresh_hour is None else self.start.replace(
            hour=self.refresh_hour, minute=0, second=0, microsecond=0,
        )
        return anchor + (now - anchor) // interval * interval

    def refresh_start(self, now: datetime) -> datetime:
        """The opening batch can begin partway through the regular refresh cycle."""
        return max(self.start, self._refresh_cycle_start(now))

    def next_refresh(self, now: datetime) -> datetime | None:
        if not self.refresh_hours or not self.contains(now):
            return None
        target = self._refresh_cycle_start(now) + timedelta(hours=self.refresh_hours)
        return target if target < self.end else None


def load_calendar(path: Path = CALENDAR_PATH) -> tuple[ActivityWindow, ...]:
    # Catalog categories may exist before automation supports them. Only this
    # adapter owns the supported-flow list; adding facts never executes code.
    return tuple(ActivityWindow.from_period(period) for period in load_info(path).periods
                 if period.kind in SUPPORTED_MODES)


def _server_windows(config, *, assets_lang: str | None = None) -> tuple[ActivityWindow, ...]:
    family = server.server_family(config.Emulator_PackageName)
    assets_lang = server.lang if assets_lang is None else assets_lang
    supported = (
        family == server.SERVER_FAMILY_CN and assets_lang == "cn"
    ) or (
        family == server.SERVER_FAMILY_OVERSEA
        and assets_lang in ("global_cn", "global_en")
    )
    if not supported:
        return ()
    windows = tuple(
        window for window in load_calendar()
        if window.server_family == family
        and (window.mode not in ("support_reward",
                                "completion_record", "epic_path", "alencia_handbook",
                                "royal_maid")
             or family == server.SERVER_FAMILY_OVERSEA)
    )
    if assets_lang == "global_en":
        windows = tuple(
            window for window in windows if window.mode in GLOBAL_EN_ACTIVITY_MODES
        )
    return windows


def active_activities(config, now: datetime | None = None, *, task=None,
                      assets_lang: str | None = None) -> tuple[ActivityWindow, ...]:
    now = now or datetime.now(EVENT_TIMEZONE)
    modes = SUPPORTED_MODES if task is None else ACTIVITY_TASK_MODES[task]
    return tuple(window for window in _server_windows(config, assets_lang=assets_lang)
                 if window.mode in modes and window.contains(now))


def next_activity_start(config, now: datetime | None = None, *, task=None) -> datetime | None:
    now = now or datetime.now(EVENT_TIMEZONE)
    modes = SUPPORTED_MODES if task is None else ACTIVITY_TASK_MODES[task]
    return min((window.start for window in _server_windows(config) if window.mode in modes and window.start > now),
               default=None)


def render_timeline() -> str:
    """Keep the previous command available while using the shared renderer."""
    return render_game_timeline(load_info())


if __name__ == "__main__":
    print(render_timeline(), end="")
