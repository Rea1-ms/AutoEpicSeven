"""Count successful task dispatches in the scheduler's current due batch."""

import sys
from contextlib import contextmanager
from contextvars import ContextVar

from module.runtime_events import runtime_events

DETAILED_TOOLS = frozenset({'AutomatonTower', 'DimensionalExploration', 'Episode', 'EquipmentReroll'})
_active_progress = ContextVar('active_execution_progress', default=None)


@contextmanager
def capture_task_progress(progress, command):
    active = progress if progress is not None and progress.task == command else None
    token = _active_progress.set(active)
    try:
        yield
    finally:
        _active_progress.reset(token)


def report_task_progress(command, **metrics):
    """Report named (current, total) pairs. A missing total means count only."""
    progress = _active_progress.get()
    if progress is not None and progress.task == command:
        progress.update_details(metrics)


def standalone_state(success):
    error = sys.exc_info()[1]
    if isinstance(error, KeyboardInterrupt) or (
        isinstance(error, SystemExit) and error.code in (None, 0)
    ):
        return 'stopped'
    return 'completed' if success else 'error'


def run_tool_with_progress(config_name, command, run):
    progress = ExecutionProgress(config_name)
    progress.start_task(command, standalone=True)
    try:
        with capture_task_progress(progress, command):
            result = run(config_name)
    except BaseException:
        progress.stop(standalone_state(False))
        raise
    progress.finish_task(command, result is not False)
    progress.stop('stopped' if result is False else 'completed')
    return result


class ExecutionProgress:
    def __init__(self, config_name, events=None):
        self.config_name = config_name
        self.events = events if events is not None else runtime_events
        self._tasks = set()
        self._completed = set()
        self._previous_completed_count = 0
        self.task = ''
        self.standalone = False
        self.details = {}
        self._details_published = False
        self.idle_tasks = {}

    @property
    def completed(self):
        return self._previous_completed_count + len(self._completed)

    @property
    def total(self):
        return self._previous_completed_count + len(self._tasks)

    def _publish(self, state):
        detail = {'standalone': self.standalone, 'metrics': self.details}
        if self.idle_tasks and state in ('waiting', 'running') and not self.standalone:
            detail['idle_tasks'] = self.idle_tasks
        self._details_published = self.events.publish_progress(
            self.config_name, state, completed=self.completed,
            total=self.total or None, task=self.task,
            **({'task_detail': detail} if self.standalone or self.details or 'idle_tasks' in detail else {}),
        )

    def update_idle(self, command, state, **observations):
        """An idle helper has no slot in the current due batch."""
        if command not in self.idle_tasks:
            return
        item = {**self.idle_tasks[command], **observations, 'state': state}
        if item != self.idle_tasks[command] or not self._details_published:
            self.idle_tasks = {**self.idle_tasks, command: item}
            self._publish('waiting')

    def update_pending(self, commands, skip_restart=False):
        pending = set(commands)
        if skip_restart:
            pending.discard('Restart')
        if not pending:
            # Failed or cancelled dispatches are not normal completions. Clear
            # this batch at a real idle boundary and notify only once.
            finished = bool(self._tasks) and self._tasks <= self._completed
            self._tasks.clear()
            self._completed.clear()
            self._previous_completed_count = 0
            self.standalone = False
            self.waiting()
            return finished
        # Recovery tasks and newly due tasks may join while a batch is running.
        # Keep the successful set across retries; attempts are not work units.
        for command in pending:
            self._queue_task(command)
        self.task = ''
        self.standalone = False
        self.details = {}
        self._publish('running')
        return False

    def _queue_task(self, command):
        if command in self._completed:
            # The same command can become due again before the scheduler idles.
            # Preserve the prior successful unit while opening a fresh one;
            # otherwise its next failure would inherit the earlier success.
            self._completed.remove(command)
            self._previous_completed_count += 1
        self._tasks.add(command)

    def start_task(self, command, *, standalone=False):
        self._queue_task(command)
        self.task = command
        self.standalone = standalone and command in DETAILED_TOOLS
        self.details = {}
        self._publish('running')

    def update_details(self, metrics):
        # A repeated frame may retry a failed optional write. Keep the latest
        # detail in memory so finishing the task can publish it as well.
        if metrics != self.details or not self._details_published:
            self.details = metrics
            self._publish('running')

    def finish_task(self, command, success):
        if success:
            self._completed.add(command)
        self._publish('running')

    def waiting(self):
        self.task = ''
        self.standalone = False
        self.details = {}
        self._publish('waiting')

    def stop(self, state='stopped'):
        self.idle_tasks = {}
        if not self.standalone:
            self.task = ''
            self.details = {}
        self._publish(state)
