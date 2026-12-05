from datetime import datetime

from module.config import server
from module.config.utils import get_server_last_update
from module.config_alasio.dashboard_storage import dashboard_item
from module.config_alasio.task_config import bind_task_config
from module.logger import logger
from module.ocr.language import normalize_ocr_lang, resolve_ocr_lang

DAILY_PLAN_PATH = "MissionReward.MissionReward.DailyPlan"
STAMINA_MISSIONS = frozenset(("stamina_50", "stamina_100", "stamina_150"))
CORE_MISSIONS = frozenset(("core_1", "core_2", "core_3"))
ARENA_MISSIONS = frozenset(("arena_5", "arena_10"))


def _server_and_language(mission):
    runtime = mission.runtime_config
    if runtime is not None:
        # Device discovery can replace the saved "auto" package for this run.
        return getattr(runtime, "Emulator_PackageName", ""), resolve_ocr_lang(runtime)
    return mission.Game.PackageName, normalize_ocr_lang(mission.Game.GameLanguage)


def daily_priority_enabled(config) -> bool:
    """Read supported daily-priority switches without task-bound defaults."""
    mission = bind_task_config(config, "MissionReward")
    package, language = _server_and_language(mission)
    supported = package and (
        server.is_cn_server(package)
        or (server.is_oversea_server(package) and language == "cn")
    )
    if not supported:
        return False
    settings = mission.MissionReward
    return (
        mission.is_task_enabled("MissionReward")
        and getattr(settings, "ClaimDailyRewards", True)
        and getattr(settings, "DailyPriority", True)
    )


def daily_snapshot_context(config) -> dict[str, str]:
    """Identify the server and recognition language that produced a snapshot."""
    mission = bind_task_config(config, "MissionReward")
    package, language = _server_and_language(mission)
    return {
        "server": server.normalize_server(package),
        "language": language,
    }


def _current_daily_plan(config) -> dict | None:
    """Return a valid snapshot from the current server day, never a cached one."""
    mission = bind_task_config(config, "MissionReward")
    plan = mission.get_json("MissionReward", "DailyPlan")
    if not isinstance(plan, dict):
        return None
    # The server day alone does not identify the mission list: two packages can
    # share a configured reset time, and a language change invalidates OCR
    # evidence. Legacy snapshots lack this context and must be scanned again.
    if any(plan.get(key) != value for key, value in daily_snapshot_context(mission).items()):
        return None
    day = plan.get("day")
    if not isinstance(day, str):
        return None
    try:
        day = datetime.fromisoformat(day)
    except ValueError:
        return None
    if day != get_server_last_update(mission.server_update):
        return None
    points = plan.get("points")
    if type(points) is not int or points < 0:
        return None
    if type(plan.get("rewards_claimed")) is not bool:
        return None
    missions = plan.get("missions")
    if not isinstance(missions, list):
        return None
    for mission in missions:
        if not isinstance(mission, dict) or not isinstance(mission.get("key"), str):
            return None
        current, total, reward = (
            mission.get("current"), mission.get("total"), mission.get("points")
        )
        if any(type(value) is not int for value in (current, total, reward)):
            return None
        if total <= 0 or not 0 <= current <= total or reward < 0:
            return None
    return plan


def should_schedule_mission_reward(config) -> bool:
    """
    Return whether another task should pull MissionReward forward.

    A full counter only blocks calls when it was observed during the current
    server day. This prevents yesterday's 100-point snapshot from suppressing
    the first reward check after the daily reset.
    """
    if daily_priority_enabled(config):
        plan = _current_daily_plan(config)
        if plan is not None and plan["points"] >= 100 and plan["rewards_claimed"]:
            logger.info("MissionReward: current daily target and all rewards confirmed")
            return False
        return True

    mission = bind_task_config(config, "MissionReward")
    daily = dashboard_item(mission, "DailyActivity")
    last_update = get_server_last_update(mission.server_update)
    if daily.time < last_update:
        return True
    if daily.value >= daily.total:
        logger.info(
            f"MissionReward: daily activity already full ({daily.value}/{daily.total}), "
            "skip task call"
        )
        return False
    return True
