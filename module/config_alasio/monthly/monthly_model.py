import typing as t

import alasio.config.alasio.group_export as a
import msgspec as m
import typing_extensions as e


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

LITERAL_SanctuaryMonthly_RewardTier = t.Literal['Smart', 'A', 'B', 'S', 'SS', 'MaxMinus1', 'MaxMinus2']
LITERAL_SanctuaryMonthly_ReminderLeadDays = t.Literal[1, 3, 5, 7]


class SanctuaryMonthly(a.GroupBase):
    RewardTier: LITERAL_SanctuaryMonthly_RewardTier = 'A'
    Reminder: bool = True
    ReminderLeadDays: LITERAL_SanctuaryMonthly_ReminderLeadDays = 3
    ReminderLastSent: str = ''
