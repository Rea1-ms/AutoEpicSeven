import time
from datetime import datetime, timedelta

from module.alas import AzurLaneAutoScript
from module.logger import logger
from tasks.activity.artena_schedule import ARTENA_IDLE


class AutoEpicSeven(AzurLaneAutoScript):
    idle_tasks = (ARTENA_IDLE,)
    wait_for_combat = False

    def idle_artena_forge(self):
        from tasks.activity.artena_schedule import run_idle_forge
        return run_idle_forge(self)

    def restart(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_restart()
        # Cool down Restart task itself after recovery to avoid infinite restart loops.
        self.config.task_delay(server_update=True, task='Restart')

    def start(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_start()

    def stop(self):
        from tasks.login.login import Login
        Login(self.config, device=self.device).app_stop()

    def goto_main(self):
        from tasks.login.login import Login
        from tasks.base.ui import UI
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
        return DataUpdate(config=self.config, device=self.device).run()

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

        combat = Combat(config=self.config, device=self.device, task="Combat")
        success = combat.run()
        # Keep the whole wait inside one dispatch and its login-recovery scope.
        # NextRun alone can also mean stamina regeneration or tomorrow's daily.
        while success and self.wait_for_combat and self.config.cross_get("Combat.CombatRuntime.Session.active"):
            target = self.config.cross_get("Combat.Scheduler.NextRun")
            logger.info(f"Combat: wait for background settlement until {target}")
            if not self.wait_until(target):
                logger.warning("Combat: configuration changed, stop waiting without starting another task")
                return False
            self.device.stuck_record_clear()
            self.device.click_record_clear()
            self.device.screenshot()
            self.device.screenshot_tracking.clear()
            combat = Combat(config=self.config, device=self.device, task="Combat")
            success = combat.run(resume_only=True)
        return success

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
        return CommunityAio(config=self.config, device=self.device, task="CommunityAio").run()

    def benchmark(self):
        from module.daemon.benchmark import run_benchmark
        run_benchmark(config=self.config)

    def equipment_reroll(self):
        from tasks.equipment_reroll.equipment_reroll import EquipmentReroll
        return EquipmentReroll(config=self.config, device=self.device, task="EquipmentReroll").run()

    def episode(self):
        from tasks.dungeon.episode_push import Episode
        return Episode(config=self.config, device=self.device, task="Episode").run()


if __name__ == '__main__':
    app = AutoEpicSeven('alas')
    app.loop()
