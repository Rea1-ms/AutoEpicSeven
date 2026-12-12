from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from module.config.deep import deep_get

EXECUTION_MODE_DAILY = 'Daily'
EXECUTION_MODE_BURNOUT = 'Burnout'

_SCHEDULER_TASKS = (
    'Restart',
    'MissionReward',
    'Mail',
    'RedeemCode',
    'CommunityAio',
    'DataUpdate',
    'SanctuaryDaily',
    'Knights',
    'Arena',
    'Store',
    'PetsGift',
    'SecretShop',
    'Combat',
    'Gacha',
    'Pets',
    'SpecialActivity',
    'SanctuaryMonthly',
    'CombatFarm',
    'CommunityAuth',
)

# These values remain readable and writable by tasks, but the legacy GUI never
# exposed them. Device fields intentionally stay visible because the dedicated
# Device page uses them as user-facing connection and recovery settings.
STATIC_HIDE_TARGETS = frozenset({
    *(f'{task}.Scheduler.ServerUpdate' for task in _SCHEDULER_TASKS),
    'Mail.Mail.LastCheckAt',
    'Mail.Mail.LastRemainingText',
    'Mail.Mail.LastRemainingSince',
    'CommunityAio.CommunityAio.CredentialsFile',
    'Knights.KnightsTeamBattle.ReminderLastEnd',
    'PetsGift.PetsGift.LastClaimAt',
    'Combat.UrgentTasks.LastCheckAt',
    'Combat.CombatRuntime.Session',
    'CombatFarm.CombatRuntime.Session',
    'CommunityAuth.CommunityAuth.CredentialsFile',
    'SpecialActivity.ActivityRuntime.TaskRewardClaimedAt',
    'SpecialActivity.ActivityRuntime.FreeGacha20CheckedAt',
    # Archived events have no live calendar entry. Keep their stored options
    # addressable for existing profiles and hide them for every server.
    'LimitedActivity.LimitedActivity.GetFreeGacha',
    'LimitedActivity.LimitedActivity.GetDetectiveSearch',
    'LimitedActivity.LimitedActivity.GetCarrotReward',
    'SpecialActivity.SpecialActivity.BuyHucheMysticMedals',
})

_COMBAT_HIDE_FIELDS = (
    'Element', 'AltarBalance', 'AltarGrade', 'HuntBoss', 'HuntGrade',
    'EpisodeNumber', 'Episode4Material', 'FastCombat', 'FastCombatCount',
    'RepeatCombatHeroSpeed', 'RepeatCombatLegendarySpeed',
    'RepeatCombatLeifCount', 'RepeatCombatPrioritizeStamina',
    'Saint37AutoRecycle', 'BurnoutMode',
)
_COMBAT_HIDE_DEPENDENCIES = (
    'Domain', 'HuntBoss', 'HuntGrade', 'AltarBalance', 'FastCombat',
    'RepeatCombatHeroSpeedFilter', 'RepeatCombatLegendarySpeedFilter', 'BurnoutMode',
)

# Native Alasio fields and legacy fields are both accepted at this boundary.
# Calendar visibility is recalculated on render and ordinary configuration saves;
# it does not introduce an independent timer or mutate archived selections.
DYNAMIC_HIDE_TARGETS = STATIC_HIDE_TARGETS | frozenset({
    'Knights.KnightsTeamBattle.ReminderLeadMinutes',
    'Knights.Knights.RequestItem',
    'Arena.Arena.WeeklyReward',
    'Arena.Arena.NPCCombatFastBattle',
    'Arena.Arena.NPCCombatCount',
    'Arena.Arena.BurnoutMode',
    *(f'SecretShop.SecretShop.{arg}' for arg in (
        'CompletionMode', 'MaxRefresh', 'TargetCovenant', 'TargetMystic')),
    *(f'{task}.Combat.{arg}' for task in ('Combat', 'CombatFarm') for arg in _COMBAT_HIDE_FIELDS),
    'Combat.UrgentTasks.Difficulty',
    *(f'LimitedActivity.LimitedActivity.{arg}' for arg in (
        'GetMeirinReward', 'GetSupportReward', 'GetCompletionRecord', 'GetEpicPathDailyReward',
        'GetRoyalMaidReward')),
    'SpecialActivity.SpecialActivity.GetAlenciaDailyReward',
    'SpecialActivity.SpecialActivity.RunArtenaForge',
    'SpecialActivity.SpecialActivity.ArtenaMode',
})

DYNAMIC_HIDE_DEPENDENCIES = frozenset({
    'Alas.Game.PackageName', 'Alas.Game.GameLanguage',
    'Alas.Emulator.PackageName', 'Alas.Emulator.GameLanguage',
    'Knights.KnightsTeamBattle.Reminder', 'Knights.Knights.Support',
    'Arena.Arena.ClaimWeeklyRewards', 'Arena.Arena.NPCCombat', 'Arena.Arena.BurnoutMode',
    *(f'SecretShop.SecretShop.{arg}' for arg in (
        'OnlyFree', 'CompletionMode', 'BuyCovenantBookmark', 'BuyMysticMedal')),
    *(f'{task}.Combat.{arg}' for task in ('Combat', 'CombatFarm') for arg in _COMBAT_HIDE_DEPENDENCIES),
    'Combat.UrgentTasks.Enable',
    'SpecialActivity.SpecialActivity.RunArtenaForge',
})

def normalize_execution_mode(value: Any) -> str:
    """Convert legacy burnout booleans to the execution-mode select value."""
    if value is True or value == EXECUTION_MODE_BURNOUT:
        return EXECUTION_MODE_BURNOUT
    return EXECUTION_MODE_DAILY


def iter_hidden_args(data: dict[str, Any]) -> Iterator[str]:
    """
    Args:
        data (dict): config

    Yields:
        str: Arg path that should be hidden
    """
    yield from STATIC_HIDE_TARGETS

    from types import SimpleNamespace

    from module.config import server
    from tasks.activity.calendar import ACTIVITY_OPTIONS, active_activities

    # Use the selected profile, never the worker's process-wide language:
    # one GUI process may render CN and overseas profiles concurrently.
    # Unknown/auto packages stay unresolved here; only the worker may detect
    # a device. Visibility must not connect to it or change stored choices.
    package = deep_get(data, 'Alas.Game.PackageName', default=None) or deep_get(
        data, 'Alas.Emulator.PackageName', default='auto') or 'auto'
    game_language = deep_get(data, 'Alas.Game.GameLanguage', default=None) or deep_get(
        data, 'Alas.Emulator.GameLanguage', default='cn')
    context = SimpleNamespace(Emulator_PackageName=package)
    assets_lang = server.map_assets_lang(package, game_language)
    for task, options in ACTIVITY_OPTIONS.items():
        active = {event.mode for event in active_activities(context, task=task, assets_lang=assets_lang)}
        for mode, option in options.items():
            if mode not in active:
                yield f'{task}.{option.replace("_", ".", 1)}'

        if task == 'SpecialActivity' and ('artena_idle_forge' not in active or not deep_get(
                data, 'SpecialActivity.SpecialActivity.RunArtenaForge', default=False)):
            yield 'SpecialActivity.SpecialActivity.ArtenaMode'

    # Knights
    if deep_get(data, 'Knights.KnightsTeamBattle.Reminder', default=False) is False:
        yield 'Knights.KnightsTeamBattle.ReminderLeadMinutes'
    if deep_get(data, 'Knights.Knights.Support', default=True) is False:
        yield 'Knights.Knights.RequestItem'
    # Arena
    if deep_get(data, 'Arena.Arena.ClaimWeeklyRewards', default=True) is False:
        yield 'Arena.Arena.WeeklyReward'
    if deep_get(data, 'Arena.Arena.NPCCombat', default=False) is False:
        yield 'Arena.Arena.NPCCombatFastBattle'
        yield 'Arena.Arena.NPCCombatCount'
        # Burnout mode reruns arena when flags refill; without NPC combat
        # nothing consumes flags, so the option is meaningless.
        yield 'Arena.Arena.BurnoutMode'
    elif normalize_execution_mode(
        deep_get(data, 'Arena.Arena.BurnoutMode', default=EXECUTION_MODE_DAILY)
    ) == EXECUTION_MODE_BURNOUT:
        yield 'Arena.Arena.NPCCombatCount'
    # SecretShop
    if deep_get(data, 'SecretShop.SecretShop.OnlyFree', default=True) is True:
        yield 'SecretShop.SecretShop.CompletionMode'
        yield 'SecretShop.SecretShop.MaxRefresh'
        yield 'SecretShop.SecretShop.TargetCovenant'
        yield 'SecretShop.SecretShop.TargetMystic'
    elif deep_get(data, 'SecretShop.SecretShop.CompletionMode', default='RefreshCount') == 'PurchaseCount':
        yield 'SecretShop.SecretShop.MaxRefresh'
    else:
        yield 'SecretShop.SecretShop.TargetCovenant'
        yield 'SecretShop.SecretShop.TargetMystic'
    if not deep_get(data, 'SecretShop.SecretShop.BuyCovenantBookmark', default=True):
        yield 'SecretShop.SecretShop.TargetCovenant'
    if not deep_get(data, 'SecretShop.SecretShop.BuyMysticMedal', default=True):
        yield 'SecretShop.SecretShop.TargetMystic'
    yield from _iter_combat_hidden(data, 'Combat')
    yield from _iter_combat_hidden(data, 'CombatFarm')


def _iter_combat_hidden(data, task):
    task_prefix = f'{task}.Combat'
    combat_domain = deep_get(data, f'{task_prefix}.Domain', default='Hunt')
    combat_hunt_grade = deep_get(data, f'{task_prefix}.HuntGrade', default='Hell')
    combat_hunt_boss = deep_get(data, f'{task_prefix}.HuntBoss', default='Wyvern')
    if combat_domain == 'Hunt':
        yield f'{task_prefix}.Element'
        if combat_hunt_boss == 'Ogre':
            combat_hunt_grade = 'Dimensional'
            yield f'{task_prefix}.HuntGrade'
    else:
        yield f'{task_prefix}.HuntBoss'

    if combat_domain != 'SpiritAltar':
        yield f'{task_prefix}.AltarBalance'
    elif deep_get(data, f'{task_prefix}.AltarBalance', default=False):
        yield f'{task_prefix}.Element'
        yield f'{task_prefix}.AltarGrade'

    if combat_domain != 'Episode4':
        yield f'{task_prefix}.EpisodeNumber'
        yield f'{task_prefix}.Episode4Material'

    if combat_domain == 'Saint37':
        yield f'{task_prefix}.FastCombat'
        yield f'{task_prefix}.FastCombatCount'
    elif combat_domain == 'Hunt' and combat_hunt_grade == 'Dimensional':
        yield f'{task_prefix}.FastCombat'
        yield f'{task_prefix}.FastCombatCount'
    elif deep_get(data, f'{task_prefix}.FastCombat', default=True) is False:
        yield f'{task_prefix}.FastCombatCount'

    if deep_get(
        data,
        f'{task_prefix}.RepeatCombatHeroSpeedFilter',
        default=True,
    ) is False:
        yield f'{task_prefix}.RepeatCombatHeroSpeed'
    if deep_get(
        data,
        f'{task_prefix}.RepeatCombatLegendarySpeedFilter',
        default=True,
    ) is False:
        yield f'{task_prefix}.RepeatCombatLegendarySpeed'

    if normalize_execution_mode(
        deep_get(data, f'{task_prefix}.BurnoutMode', default=EXECUTION_MODE_DAILY)
    ) == EXECUTION_MODE_BURNOUT:
        yield f'{task_prefix}.FastCombatCount'
        yield f'{task_prefix}.RepeatCombatLeifCount'
        yield f'{task_prefix}.RepeatCombatPrioritizeStamina'

    if combat_domain != 'Saint37':
        yield f'{task_prefix}.Saint37AutoRecycle'

    # Burnout mode schedules by stamina regeneration. Dimensional hunt
    # consumes its own resource, so it remains outside this mode.
    if combat_domain == 'Hunt' and combat_hunt_grade == 'Dimensional':
        yield f'{task_prefix}.BurnoutMode'

    if combat_domain in ('Saint37', 'Episode4'):
        yield f'{task_prefix}.Element'
        yield f'{task_prefix}.AltarGrade'
        yield f'{task_prefix}.HuntGrade'
    else:
        if combat_domain != 'SpiritAltar':
            yield f'{task_prefix}.AltarGrade'
        if combat_domain != 'Hunt':
            yield f'{task_prefix}.HuntGrade'

    if deep_get(data, f'{task}.UrgentTasks.Enable', default=True) is False:
        yield f'{task}.UrgentTasks.Difficulty'
