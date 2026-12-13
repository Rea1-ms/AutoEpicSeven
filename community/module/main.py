"""Alasio worker for the CN community. No device or game scheduler is needed."""

import time
from datetime import datetime, timedelta, timezone

from alasio.backend.worker.bridge import BackendBridge
from alasio.backend.worker.event import ConfigEvent
from alasio.config.entry.model import ConfigSetEvent
from alasio.logger import logger

from .profile import open_profile
from .signin import CheckInStopped, check_in, next_midnight, wait_for_stop

TASK = 'CommunityAio'


class Scheduler:
    def __init__(self, config_name):
        self.name = config_name
        self.backend = BackendBridge()
        self.stop = self.backend.scheduler_stopping

    def log(self, message):
        logger.info(message)
        if self.backend.inited:
            self.backend.send_log({'t': time.time(), 'l': 'INFO', 'm': message})

    def schedule(self, config, due):
        # Only commit NextRun. A user may have disabled the task while a request
        # was in flight. A failed write must not cause an immediate second run.
        event = ConfigSetEvent(task=TASK, group='Scheduler', arg='NextRun', value=due)
        saved, changes = config.mod.config_set(self.name, event)
        if not saved:
            raise RuntimeError('无法保存下次社区签到时间')
        if self.backend.inited:
            for change in changes:
                self.backend.send(ConfigEvent(t='ConfigArg', v=change))

    def run(self):
        config = open_profile(self.name)
        while not self.stop.is_set():
            pending, waiting = config.get_task_schedule()
            if not pending and not waiting:
                self.log('社区签到未启用。')
                return
            if not pending:
                self.backend.send_worker_state('scheduler-waiting')
                due = waiting[0].NextRun
                while not self.stop.is_set():
                    seconds = (due - datetime.now(timezone.utc)).total_seconds()
                    if seconds <= 0 or wait_for_stop(self.stop, min(seconds, 10)):
                        break
                    # The GUI may reschedule or disable the task while waiting.
                    # Read just the schedule, without waking the game worker.
                    if config.mod.get_task_schedule(self.name) != (pending, waiting):
                        break
                if self.stop.is_set():
                    return
                self.backend.send_worker_state('running')
            else:
                self.backend.send(ConfigEvent(t='TaskRunning', v=TASK))
                try:
                    done = check_in(config, self.stop, self.log)
                except CheckInStopped:
                    return
                finally:
                    self.backend.send(ConfigEvent(t='TaskRunning', v=None))
                now = datetime.now(timezone.utc)
                due = next_midnight(now) if done else now + timedelta(minutes=30)
                self.schedule(config, due.replace(microsecond=0))
            config.release()
            config.init_task()
