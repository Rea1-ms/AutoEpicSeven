"""Limit login recovery to one attempt per dispatched task or transaction."""

from contextlib import contextmanager
from contextvars import ContextVar

from module.config.config import TaskEnd
from module.exception import (
    GameBugError,
    GameNotRunningError,
    GamePageUnknownError,
    GameStuckError,
    GameTooManyClickError,
    SessionInterrupted,
    SessionRecoveryFailed,
)
from module.logger import logger

_recovery_used = ContextVar('session_recovery_used', default=None)


@contextmanager
def session_recovery_scope():
    """Nested transactions share the dispatch's one login attempt."""
    if _recovery_used.get() is not None:
        yield
        return

    token = _recovery_used.set(False)
    try:
        yield
    finally:
        _recovery_used.reset(token)


def recover_session(config, device):
    """Return after login finishes. Its failure never completes the interrupted task."""
    if _recovery_used.get() is None:
        raise SessionRecoveryFailed('Login recovery requires an active task or transaction')
    if _recovery_used.get():
        raise SessionRecoveryFailed('Login recovery already attempted for this task')

    # Reserve before entering Login: its post-login activities can also lose
    # the session, and must not recursively start another recovery.
    _recovery_used.set(True)
    logger.info('Recovering interrupted game session')
    from tasks.login.login import Login

    device.click_record_clear()
    device.stuck_record_clear()
    login = Login(config, device=device)
    try:
        if device.app_is_running():
            login.handle_app_login()
        else:
            login.app_start()
    except (SessionInterrupted, TaskEnd, GameNotRunningError, GameStuckError,
            GameTooManyClickError, GameBugError, GamePageUnknownError) as error:
        # TaskEnd may already have set a maintenance schedule. A login error
        # may already have used the login loop's own application restart.
        raise SessionRecoveryFailed(f'Unable to restore the game session: {error}') from error


def run_with_session_recovery(owner, command, action, *, retry_from_entry=False):
    """Re-enter only when the task can rebuild its state or explicitly permits it."""
    with session_recovery_scope():
        while True:
            try:
                return action()
            except SessionInterrupted as error:
                logger.warning(f'{command}: game session interrupted ({error})')
                retry_task = retry_from_entry if error.retry_task is None else error.retry_task

            recover_session(owner.config, owner.device)
            if not retry_task:
                logger.warning(f'{command}: outcome is unconfirmed after login; ending this attempt')
                return False
            logger.info(f'{command}: session restored; re-entering from the task entry')
