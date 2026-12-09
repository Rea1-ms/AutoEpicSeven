"""
Mission reward task facade.
"""

if __name__ == "__main__":
    if not __package__:
        import sys
        from pathlib import Path as _Path

        sys.path[0] = str(_Path(__file__).resolve().parents[2])
    from dev_tools.testing.task_debug import run_step

    run_step("tasks.mission_reward.mission_reward", "MissionReward",
             "进入每日任务奖励页，不领取奖励。")
    raise SystemExit(0)

from module.logger import logger
from tasks.mission_reward.current import CurrentMissionReward
from tasks.mission_reward.scheduling import daily_priority_enabled


class MissionReward:
    def __new__(cls, config, device=None, task=None):
        if daily_priority_enabled(config):
            from tasks.mission_reward.daily_reward import DailyMissionReward

            logger.attr("MissionRewardVariant", "daily_priority")
            return DailyMissionReward(config=config, device=device, task=task)
        logger.attr("MissionRewardVariant", "current")
        return CurrentMissionReward(config=config, device=device, task=task)


def debug_step(config, device):
    task = MissionReward(config, device=device)
    task._enter_mission_reward()
