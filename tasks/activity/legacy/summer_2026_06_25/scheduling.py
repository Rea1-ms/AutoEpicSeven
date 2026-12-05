from datetime import datetime, timezone

import module.config.server as server_
from module.config.utils import get_server_last_update
from module.config_alasio.task_config import bind_task_config
from module.logger import logger

TASK_REWARD_CLAIMED_AT = "SpecialActivity.ActivityRuntime.TaskRewardClaimedAt"


def _task_reward_claimed_at(config) -> datetime | None:
    value = config.ActivityRuntime.TaskRewardClaimedAt
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    if not isinstance(value, datetime):
        return None
    return value.astimezone().replace(tzinfo=None) if value.tzinfo is not None else value


def is_task_reward_claimed_today(config) -> bool:
    """
    Return whether the task-reward completion state belongs to this server day.

    The timestamp is intentionally kept after expiry. Comparing it with the
    configured server update makes process restarts safe without needing a
    separate reset task that could run after Arena or Combat by priority.
    """
    settings = bind_task_config(config, "SpecialActivity")
    claimed_at = _task_reward_claimed_at(settings)
    if claimed_at is None:
        return False

    return claimed_at >= get_server_last_update(settings.server_update)


def mark_task_reward_claimed(config) -> None:
    claimed_at = datetime.now(timezone.utc).replace(microsecond=0)
    bind_task_config(config, "SpecialActivity").ActivityRuntime.TaskRewardClaimedAt = claimed_at
    logger.info(f"SpecialActivity: task reward locked for today at {claimed_at}")


def should_schedule_after_battle(config) -> bool:
    # The overseas event has its own scheduled claim flow and does not depend
    # on battle completion. Only the legacy CN activity still unlocks daily
    # task rewards through battles.
    if not server_.is_cn_server(config.Emulator_PackageName):
        return False
    if not bind_task_config(config, "SpecialActivity").SpecialActivity.GetTaskReward:
        logger.info("SpecialActivity: task reward disabled, skip task call")
        return False
    if is_task_reward_claimed_today(config):
        logger.info(
            "SpecialActivity: task reward already claimed today, skip task call"
        )
        return False
    return True
