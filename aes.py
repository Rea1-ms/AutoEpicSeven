import time
from datetime import datetime, timedelta

from module.alas import AzurLaneAutoScript
from module.config.config_manual import ManualConfig
from module.idle import IdleTask
from module.logger import logger


def _artena_idle_enabled(config):
    if not config.cross_get("SpecialActivity.SpecialActivity.RunArtenaForge", default=False):
        return False
    from module.config.server import map_assets_lang
    from tasks.activity.calendar import active_activities
    from tasks.activity.scheduling import is_activity_completed

    # The first queue pass runs before Device sets the process-wide asset language.
    lang = map_assets_lang(config.Emulator_PackageName, config.Emulator_GameLanguage)
    return any(event.mode == "artena_idle_forge" and not is_activity_completed(config, event.event_id)
               for event in active_activities(config, task="SpecialActivity", assets_lang=lang))


class AutoEpicSeven(AzurLaneAutoScript):
    MANUAL_TOOL_TASKS = ManualConfig.MANUAL_TOOL_TASKS

    def consume_manual_task(self):
        from module.config.config import name_to_function

        # A manual request is distinct from the daily priority table. Consume
        # it before constructing a device so failed startup cannot repeat a
        # paid tool. A new user request is required for another execution.
        requests = self.task_config
        for name in self.MANUAL_TOOL_TASKS:
            if requests.cross_get(name, 'Scheduler', 'Enable', default=False) is True:
                # Keep the one-shot button busy while connecting the device.
                # Clearing the request before publishing would briefly make
                # a second click look like a new idle task.
                self.set_running_task(name)
                requests.cross_set(name, 'Scheduler', 'Enable', False)
                self.config.task = name_to_function(name)
                self.config.bind(name)
                self.execution_progress.start_task(name, standalone=True)
                return name
        return None

    def get_next_task(self):
        task = super().get_next_task()
        if task in {'RestartGame', 'RestartDevice'}:
            # Consume manual requests at selection time, before the scheduler
            # initializes the device or takes its first screenshot. Clearing
            # only inside the handler leaves a failed startup queued forever.
            # The selected task still runs once; another click queues a new one.
            self.set_running_task(task)
            self.task_config.cross_set(task, 'Scheduler', 'Enable', False)
        return task
    _forge_key = None

    def _forge_mode(self):
        from tasks.activity.artena_schedule import ForgeSchedule

        mode = self.config.cross_get("SpecialActivity.SpecialActivity.ArtenaMode", default="smart")
        key = (self.config.Emulator_PackageName, self.config.Emulator_Serial, mode)
        if self._forge_key != key:
            self._forge_key = key
            self._forge_schedule = ForgeSchedule()
        return mode

    def _forge_status(self):
        mode = self._forge_mode()
        return self._forge_schedule.describe(mode)

    def _forge_ready_at(self):
        mode = self._forge_mode()
        if mode == "accelerated":
            return datetime.min
        # Inspect only an existing lobby frame. Normal mode never launches
        # a client or schedules a separate wake to search for a badge.
        image = getattr(self.__dict__.get("device"), "image", None)
        if image is not None:
            from tasks.activity.artena_forge import lobby_storage_full

            if lobby_storage_full(image):
                return datetime.min
        return self._forge_schedule.ready_at if mode == "smart" else None

    idle_tasks = (IdleTask("SpecialActivity", "idle_artena_forge", _artena_idle_enabled,
                           ready_at=_forge_ready_at, describe=_forge_status),)

    def idle_artena_forge(self):
        from tasks.activity.artena_forge import ArtenaForge, lobby_storage_full

        if self.idle_window.should_yield():
            return True
        mode = self.config.SpecialActivity_ArtenaMode
        if mode == "normal" and not lobby_storage_full(self.device.image):
            return True
        if not self.device.app_is_running():
            if mode == "normal":
                return True
            started = datetime.now()
            self.start()
            if mode == "smart":
                self._forge_schedule.login_seconds = max(0, (datetime.now() - started).total_seconds())
        if self.idle_window.should_yield(reserve=5):
            return True
        return ArtenaForge(self.config, device=self.device, task="SpecialActivity").run(
            idle=self.idle_window, mode=mode, schedule=self._forge_schedule,
        )

    def restart(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_restart()
        # Cool down Restart task itself after recovery to avoid infinite restart loops.
        self.task_config.task_delay(server_update=True, task='Restart')

    def restart_game(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_restart()

    def restart_device(self):
        if not self.device.emulator_start():
            from module.exception import RequestHumanTakeover
            raise RequestHumanTakeover('Failed to restart emulator')

    def start(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_start()

    def stop(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_stop()

    def goto_main(self):
        from tasks.base.ui import UI
        from tasks.login.login import Login
        if self.device.app_is_running():
            logger.info('App is already running, goto main page')
            UI(self.config, device=self.device).ui_goto_main()
        else:
            logger.info('App is not running, start app and goto main page')
            Login(self.config, device=self.device).app_start()
            UI(self.config, device=self.device).ui_goto_main()

    def error_postprocess(self):
        # Exit cloud game to reduce extra fee
        if self.task_config.Game.GameClient == 'cloud_android':
            from tasks.login.login import Login
            Login(self.config, device=self.device).app_stop()

    def data_update(self):
        from tasks.item.data_update import DataUpdate
        return DataUpdate(config=self.config, device=self.device, task='DataUpdate').run()

    def gacha(self):
        from tasks.gacha.gacha import Gacha
        return Gacha(config=self.config, device=self.device, task="Gacha").run()

    def sanctuary_daily(self):
        from tasks.sanctuary.sanctuary import Sanctuary
        return Sanctuary(config=self.config, device=self.device, task="SanctuaryDaily").run_daily_task()

    def sanctuary_monthly(self):
        from tasks.sanctuary.sanctuary import Sanctuary
        return Sanctuary(config=self.config, device=self.device, task="SanctuaryMonthly").run_monthly_task()

    def automaton_tower(self):
        from tasks.automaton_tower.automaton_tower import AutomatonTower
        return AutomatonTower(config=self.config, device=self.device, task="AutomatonTower").run()

    def buy_penguins(self):
        from tasks.sanctuary.buy_penguins import BuyPenguins
        return BuyPenguins(config=self.config, device=self.device, task="BuyPenguins").run()

    def knights(self):
        from tasks.knights.knights import Knights
        return Knights(config=self.config, device=self.device, task="Knights").run()

    def secret_shop(self):
        from tasks.secret_shop.secret_shop import SecretShop
        return SecretShop(config=self.config, device=self.device).run()

    def pets(self):
        from tasks.pets.pets import Pets
        return Pets(config=self.config, device=self.device, task="Pets").run()

    def pets_gift(self):
        from tasks.pets.pets_gift import PetsGift
        return PetsGift(config=self.config, device=self.device, task="PetsGift").run()

    def store(self):
        from tasks.store.store import Store
        return Store(config=self.config, device=self.device, task="Store").run()

    def mission_reward(self):
        from tasks.mission_reward.mission_reward import MissionReward
        return MissionReward(config=self.config, device=self.device, task="MissionReward").run()

    def mail(self):
        from tasks.mail.mail import Mail
        return Mail(config=self.config, device=self.device, task="Mail").run()

    def redeem_code(self):
        from tasks.redeem_code.redeem_code import RedeemCode
        return RedeemCode(config=self.config, device=self.device, task="RedeemCode").run()

    def arena(self):
        from tasks.arena.arena import Arena
        return Arena(config=self.config, device=self.device, task="Arena").run()

    def combat(self):
        from tasks.dungeon.dungeon import Combat
        return Combat(config=self.config, device=self.device, task="Combat").run()

    def limited_activity(self):
        from tasks.activity.limited_activity import LimitedActivityEntry
        return LimitedActivityEntry(config=self.config, device=self.device, task="LimitedActivity").run()

    def special_activity(self):
        from tasks.activity.entry import SpecialActivityEntry
        return SpecialActivityEntry(config=self.config, device=self.device, task="SpecialActivity").run()

    def combat_farm(self):
        from tasks.dungeon.dungeon import Combat
        logger.warning(
            "CombatFarm is deprecated and hidden from Tools; use Combat burnout mode"
        )
        self.device.disable_stuck_detection()
        while 1:
            Combat(config=self.config, device=self.device, task="CombatFarm").run()
            next_run = self.task_config.for_task('CombatFarm').Scheduler.NextRun
            if isinstance(next_run, datetime) and next_run.tzinfo is not None:
                next_run = next_run.astimezone().replace(tzinfo=None)
            if not isinstance(next_run, datetime):
                next_run = datetime.now().replace(microsecond=0) + timedelta(minutes=1)
            logger.info(f"CombatFarm: wait until {next_run} for next background check")
            while datetime.now() < next_run:
                if self.stop_event is not None and self.stop_event.is_set():
                    logger.info("CombatFarm: stop event detected during wait")
                    return
                remaining = max((next_run - datetime.now()).total_seconds(), 0)
                time.sleep(min(5, remaining or 0.1))

    def community_aio(self):
        from tasks.community_aio.community_aio import CommunityAio
        return CommunityAio(config=self.config, device=self.device, task="CommunityAio").run()

    def benchmark(self):
        from module.daemon.benchmark import run_benchmark
        run_benchmark(config=self.config)

    def equipment_reroll(self):
        from tasks.equipment_reroll.equipment_reroll import EquipmentReroll
        return EquipmentReroll(config=self.config, device=self.device, task="EquipmentReroll").run()

    def dimensional_exploration(self):
        from tasks.dimensional_exploration.dimensional_exploration import (
            DimensionalExploration,
        )
        return DimensionalExploration(config=self.config, device=self.device, task="DimensionalExploration").run()

    def episode(self):
        from tasks.dungeon.episode_push import Episode
        return Episode(config=self.config, device=self.device, task="Episode").run()


if __name__ == '__main__':
    app = AutoEpicSeven('alas')
    app.loop()
