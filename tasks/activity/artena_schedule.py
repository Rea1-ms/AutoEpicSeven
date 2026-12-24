"""Production estimates live only for this scheduler and account."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from module.idle import IdleTask


@dataclass
class ForgeSchedule:
    ready_at: datetime = datetime.min
    previous: tuple[datetime, int, int] | None = None
    seconds_per_item: float | None = None
    login_seconds: float = 0
    hit_rate: float | None = None
    box_value: float | None = None
    storage: tuple[int, int] | None = None
    full_at: datetime | None = None

    def describe(self, mode):
        smart = mode == "smart"
        return {
            "mode": mode,
            "storage": self.storage,
            "check_at": self.ready_at.timestamp() if smart and self.ready_at not in (datetime.min, datetime.max) else None,
            "full_at": self.full_at.timestamp() if smart and self.full_at else None,
        }

    def _check_rate(self, hit_rate):
        # A changed hammer invalidates the old time per item. Different
        # equipment needs different work, so hit rate is not items/second.
        if not hit_rate:
            return False
        changed = self.hit_rate is not None and hit_rate != self.hit_rate
        if changed:
            self.seconds_per_item = None
        self.hit_rate = hit_rate
        return changed

    def arrive(self, now, storage, *, hit_rate=None, box_value=None):
        # Only time away from the workshop measures unattended production.
        previous, self.previous = self.previous, None
        changed = self._check_rate(hit_rate)
        if not previous or not storage or changed:
            return
        # The sale value can only increase while accumulating items. A
        # decrease can reveal a manual sale even if the count has recovered.
        if box_value is not None and self.box_value is not None and box_value < self.box_value:
            return
        left, before, capacity = previous
        count, current_capacity = storage
        elapsed = (now - left).total_seconds()
        if capacity != current_capacity or not 20 <= elapsed <= 1800 or count <= before:
            return
        sample = elapsed / (count - before)
        if count == capacity:
            # We may have spent part of this interval sitting at the cap.
            if self.seconds_per_item is not None:
                sample = min(sample, self.seconds_per_item)
            else:
                sample = min(sample, 2.5)
        self.seconds_per_item = sample

    def depart(self, now, storage, *, close_game=False, hit_rate=None, box_value=None):
        self._check_rate(hit_rate)
        self.box_value = box_value
        self.storage = storage
        self.full_at = None
        # First visit is a short calibration. An unreadable counter must
        # neither cause an immediate relaunch nor imply an empty box.
        self.previous = None
        delay = 90
        if storage:
            count, capacity = storage
            if count < capacity:
                self.previous = (now, count, capacity)
                delay = (capacity - count) * (self.seconds_per_item or 2.5)
                if self.seconds_per_item is None:
                    delay = min(delay, 150)
                else:
                    # A calibration visit or early login is not a prediction of capacity.
                    self.full_at = now + timedelta(seconds=delay)
                if close_game and self.seconds_per_item is not None:
                    # Production continues during login. A single unusually
                    # slow connection should not trigger repeated relaunches.
                    delay -= min(90, self.login_seconds)
        self.ready_at = now + timedelta(seconds=max(60, min(900, int(delay))))


def _artena_idle_enabled(config):
    if not config.cross_get("SpecialActivity.SpecialActivity.RunArtenaForge", default=False):
        return False
    from module.config.server import map_assets_lang, normalize_server
    from tasks.activity.calendar import active_activities
    from tasks.activity.scheduling import is_activity_completed

    # The first queue pass precedes Device. An unresolved package must
    # not inherit the global server or initialize a device just to decide.
    package = config.Emulator_PackageName
    language = config.Emulator_GameLanguage
    if not package or not normalize_server(package) or language not in (None, "", "auto", "cn"):
        return False
    lang = map_assets_lang(package, language)
    return any(event.mode == "artena_idle_forge" and not is_activity_completed(config, event.event_id)
               for event in active_activities(config, task="SpecialActivity", assets_lang=lang))


def _forge_mode(runner):
    mode = runner.config.cross_get("SpecialActivity.SpecialActivity.ArtenaMode", default="smart")
    key = (getattr(runner.config, "config_name", None), runner.config.Emulator_PackageName,
           runner.config.Emulator_Serial, runner.config.Emulator_GameLanguage, mode)
    if getattr(runner, "_forge_key", None) != key:
        runner._forge_key = key
        runner._forge_schedule = ForgeSchedule()
    return mode


def _forge_status(runner):
    mode = _forge_mode(runner)
    return runner._forge_schedule.describe(mode)


def _forge_ready_at(runner):
    mode = _forge_mode(runner)
    if mode == "accelerated":
        return datetime.min
    # Inspect only an existing lobby frame. Normal mode never launches
    # a client or schedules a separate wake to search for a badge.
    image = getattr(runner.__dict__.get("device"), "image", None)
    if image is not None:
        from tasks.activity.artena_forge import lobby_storage_full

        if lobby_storage_full(image, runner.config):
            return datetime.min
    return runner._forge_schedule.ready_at if mode == "smart" else None


def run_idle_forge(runner):
    if runner.idle_window.should_yield():
        return True
    mode = _forge_mode(runner)
    if mode != runner.config.SpecialActivity_ArtenaMode:
        return True
    from tasks.activity.artena_forge import ArtenaForge, lobby_storage_full

    if mode == "normal" and not lobby_storage_full(runner.device.image, runner.config):
        return True
    if not runner.device.app_is_running():
        if mode == "normal":
            return True
        started = datetime.now()
        runner.start()
        if mode == "smart":
            runner._forge_schedule.login_seconds = max(0, (datetime.now() - started).total_seconds())
    if runner.idle_window.should_yield(reserve=5):
        return True
    return ArtenaForge(runner.config, device=runner.device, task="SpecialActivity").run(
        idle=runner.idle_window, mode=mode, schedule=runner._forge_schedule,
    )


ARTENA_IDLE = IdleTask("SpecialActivity", "idle_artena_forge", _artena_idle_enabled,
                       ready_at=_forge_ready_at, describe=_forge_status)
