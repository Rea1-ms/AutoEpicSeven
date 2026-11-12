import time
from datetime import datetime, timedelta

from module.alas import AzurLaneAutoScript
from module.logger import logger


class AutoEpicSeven(AzurLaneAutoScript):
    MANUAL_TOOL_TASKS = ('BuyPenguins', 'DimensionalExploration', 'EquipmentReroll', 'Episode')

    def get_next_task(self):
        from module.config.config import name_to_function

        # A manual request is distinct from the daily priority table. Consume
        # it before constructing a device so failed startup cannot repeat a
        # paid tool. A new user request is required for another execution.
        for name in self.MANUAL_TOOL_TASKS:
            if self.config.cross_get(f'{name}.Scheduler.Enable', default=False) is True:
                self.config.cross_set(f'{name}.Scheduler.Enable', False)
                self.config.task = name_to_function(name)
                self.config.bind(name)
                self.execution_progress.update_pending([name])
                return name

        task = super().get_next_task()
        if task in {'RestartGame', 'RestartDevice'}:
            # Consume manual requests at selection time, before the scheduler
            # initializes the device or takes its first screenshot. Clearing
            # only inside the handler leaves a failed startup queued forever.
            # The selected task still runs once; another click queues a new one.
            self.config.cross_set(f'{task}.Scheduler.Enable', False)
        return task

    def restart(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_restart()
        # Cool down Restart task itself after recovery to avoid infinite restart loops.
        self.config.task_delay(server_update=True, task='Restart')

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
        if self.config.is_cloud_game:
            from tasks.login.login import Login
            Login(self.config, device=self.device).app_stop()

    def data_update(self):
        from tasks.item.data_update import DataUpdate
        DataUpdate(config=self.config, device=self.device).run()

    def gacha(self):
        from tasks.gacha.gacha import Gacha
        Gacha(config=self.config, device=self.device, task="Gacha").run()

    def sanctuary_daily(self):
        from tasks.sanctuary.sanctuary import Sanctuary
        Sanctuary(config=self.config, device=self.device, task="SanctuaryDaily").run_daily_task()

    def sanctuary_monthly(self):
        from tasks.sanctuary.sanctuary import Sanctuary
        Sanctuary(config=self.config, device=self.device, task="SanctuaryMonthly").run_monthly_task()

    def buy_penguins(self):
        from tasks.sanctuary.buy_penguins import BuyPenguins
        BuyPenguins(config=self.config, device=self.device, task="BuyPenguins").run()

    def knights(self):
        from tasks.knights.knights import Knights
        Knights(config=self.config, device=self.device, task="Knights").run()

    def secret_shop(self):
        from tasks.secret_shop.secret_shop import SecretShop
        SecretShop(config=self.config, device=self.device).run()

    def pets(self):
        from tasks.pets.pets import Pets
        Pets(config=self.config, device=self.device, task="Pets").run()

    def pets_gift(self):
        from tasks.pets.pets_gift import PetsGift
        PetsGift(config=self.config, device=self.device, task="PetsGift").run()

    def store(self):
        from tasks.store.store import Store
        Store(config=self.config, device=self.device, task="Store").run()

    def mission_reward(self):
        from tasks.mission_reward.mission_reward import MissionReward
        MissionReward(config=self.config, device=self.device, task="MissionReward").run()

    def mail(self):
        from tasks.mail.mail import Mail
        Mail(config=self.config, device=self.device, task="Mail").run()

    def arena(self):
        from tasks.arena.arena import Arena
        Arena(config=self.config, device=self.device, task="Arena").run()

    def combat(self):
        from tasks.dungeon.dungeon import Combat
        Combat(config=self.config, device=self.device, task="Combat").run()

    def limited_activity(self):
        from tasks.activity.limited_activity import LimitedActivityEntry
        LimitedActivityEntry(config=self.config, device=self.device, task="LimitedActivity").run()

    def special_activity(self):
        from tasks.activity.entry import SpecialActivityEntry
        SpecialActivityEntry(config=self.config, device=self.device, task="SpecialActivity").run()

    def combat_farm(self):
        from tasks.dungeon.dungeon import Combat
        logger.warning(
            "CombatFarm is deprecated and hidden from Tools; use Combat burnout mode"
        )
        self.device.disable_stuck_detection()
        while 1:
            Combat(config=self.config, device=self.device, task="CombatFarm").run()
            next_run = self.config.cross_get("CombatFarm.Scheduler.NextRun", default=None)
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
        CommunityAio(config=self.config, device=self.device, task="CommunityAio").run()

    def benchmark(self):
        from module.daemon.benchmark import run_benchmark
        run_benchmark(config=self.config)

    def equipment_reroll(self):
        from tasks.equipment_reroll.equipment_reroll import EquipmentReroll
        EquipmentReroll(config=self.config, device=self.device, task="EquipmentReroll").run()

    def dimensional_exploration(self):
        from tasks.dimensional_exploration.dimensional_exploration import (
            DimensionalExploration,
        )
        DimensionalExploration(config=self.config, device=self.device, task="DimensionalExploration").run()

    def episode(self):
        from tasks.dungeon.episode_push import Episode
        Episode(config=self.config, device=self.device, task="Episode").run()


if __name__ == '__main__':
    app = AutoEpicSeven('alas')
    app.loop()
