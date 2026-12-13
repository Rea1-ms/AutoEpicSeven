import typing as t

from alasio.config.base import AlasioConfigBase

from .mod_entry import MOD_ENTRY

if t.TYPE_CHECKING:
    from ..daily import daily_model as daily


# This file was auto-generated, do not modify it manually. To generate:
# ``` python -m module.config.gen ```

class ConfigGenerated(AlasioConfigBase):
    """
    A generated config struct to fool IDE's type-predict and auto-complete
    """
    entry = MOD_ENTRY

    """
    ========== nav: daily ==========
    """
    # ----- CommunityAuth -----
    CommunityAuth: "daily.CommunityAuth"

    # ----- CommunityAio -----
    # Scheduler: "alasio.SchedulerU00"
    CommunityAio: "daily.CommunityAio"
