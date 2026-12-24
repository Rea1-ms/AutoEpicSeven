class ScriptError(Exception):
    # This is likely to be a mistake of developers, but sometimes a random issue
    pass


class GameStuckError(Exception):
    pass


class GameBugError(Exception):
    # An error has occurred in Azur Lane game client. Alas is unable to handle.
    # A restart should fix it.
    pass


class GameTooManyClickError(Exception):
    pass


class HandledError(Exception):
    # Error handled before raising
    # No extra handling required, just retry
    pass


class EmulatorNotRunningError(Exception):
    pass


class GameNotRunningError(Exception):
    pass


class SessionInterrupted(Exception):
    """The current task has lost its game session and must leave the old UI loop."""

    def __init__(self, reason: str, *, retry_task: bool | None = None):
        super().__init__(reason)
        # A task can override the entry point's replay policy when it knows
        # whether its last action is still safe to repeat.
        self.retry_task = retry_task


class SessionRecoveryFailed(Exception):
    """The interrupted task could not recover within this execution."""


class GameServerUnderMaintenance(Exception):
    # Server is under maintenance, task should be rescheduled
    pass


class GameUpdateRequired(Exception):
    # Game needs update from Google Play
    pass


class GameUpdateFailed(Exception):
    # Google Play update failed or timeout
    pass


class GamePageUnknownError(Exception):
    pass


class TaskError(Exception):
    # An error occurred in task,
    # task itself should have error handled before raising TaskError,
    # then task will be re-scheduled
    pass


class RequestHumanTakeover(Exception):
    # Request human takeover
    # Alas is unable to handle such error, probably because of wrong settings.
    pass
