"""Alasio task settings for E7 workers that share a legacy device."""
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from alasio.backend.worker.bridge import BackendBridge
from alasio.backend.worker.event import ConfigEvent
from alasio.config.alasio.group_proxy import GroupProxy
from alasio.config.entry.mod_config import get_config_current_value
from alasio.config.table.config import AlasioConfigTable
from msgspec import NODEFAULT

from module.config import server
from module.config.config_manual import ManualConfig
from module.config.utils import ensure_time, get_server_next_update, nearest_future
from module.config_alasio._index.config_generated import ConfigGenerated
from module.config_alasio.adapter import ConfigAdapterError, _ensure_env, check_config_owner
from module.config_alasio.injected_config import InjectedTaskConfig
from module.config_alasio.task_records import TaskRecordsMixin
from module.exception import ScriptError
from module.logger import logger


def _utc(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace('Z', '+00:00'))
    return value.astimezone(timezone.utc)


class TaskOperations(TaskRecordsMixin):
    legacy = None

    @property
    def server_update(self):
        return server.get_server_update(self.Game.PackageName)

    def get_group_dict(self, group):
        model = getattr(self, group)
        fields = model._obj.__struct_fields__ if type(model) is GroupProxy else model.__struct_fields__
        return {field: getattr(model, field) for field in fields}

    def get_all_tasks(self):
        return [name for name, ref in self.mod.task_index_data().items() if 'Scheduler' in ref.group]

    def task_delay(self, success=None, server_update=None, target=None, minute=None, task=None):
        """Use E7's reset, retry intervals and two-minute grouping for target lists."""
        now = datetime.now(timezone.utc)
        candidates = []
        if success is not None:
            candidates.append(now + timedelta(minutes=120 if success else 30))
        if server_update is not None:
            trigger = self.server_update if server_update is True else server_update
            candidates.append(_utc(get_server_next_update(trigger)))
        if target is not None:
            targets = target if isinstance(target, (list, tuple)) else (target,)
            candidates.append(nearest_future([_utc(item) for item in targets]))
        if minute is not None:
            candidates.append(now + timedelta(seconds=int(ensure_time(minute, precision=3) * 60)))
        if not candidates:
            raise ScriptError('Specify an interval, server reset or target for task_delay')
        task = task or self.task
        due = min(candidates).replace(microsecond=0)
        logger.info(f'Delay task `{task}` to {due.astimezone()}')
        self.for_task(task).Scheduler.NextRun = due

    def is_task_enabled(self, task):
        if task in ManualConfig.MANUAL_ONLY_TOOLS:
            return False
        ref = self.mod.task_index_data().get(task)
        if ref is None or 'Scheduler' not in ref.group:
            return False
        pending = self._modified.get((task, 'Scheduler', 'Enable'))
        if pending is not None:
            return bool(pending.value)
        if self.is_template_config:
            return bool(self.cross_get(task, 'Scheduler', 'Enable', default=False))
        row = AlasioConfigTable(self.config_name).select_one(task=task, group='Scheduler')
        group = ref.group['Scheduler']
        model = self.mod.get_group_model(file=group.file, cls=group.cls)
        return bool(get_config_current_value(task, 'Scheduler', model, 'Enable', row.value if row else None))

    def task_call(self, task, force_call=True):
        if task in ManualConfig.MANUAL_ONLY_TOOLS:
            return False
        if self.cross_get(task, 'Scheduler', 'NextRun') is None:
            raise ScriptError(f'Task to call: `{task}` does not have a scheduler')
        if not force_call and not self.is_task_enabled(task):
            return False
        with self.batch_set():
            scheduler = self.for_task(task).Scheduler
            scheduler.NextRun = datetime.now(timezone.utc).replace(microsecond=0)
            # An explicit call enables the task even if the worker snapshot
            # predates a GUI disable. A conditional call never enables it.
            if force_call:
                scheduler.Enable = True
        return True


class TaskConfig(TaskOperations, ConfigGenerated):
    def __init__(self, config_name, task='Alas', runtime_config=None):
        _ensure_env()
        self.runtime_config = runtime_config
        super().__init__(config_name, task=task)

    def init_task(self, task=None):
        if not self.is_template_config:
            check_config_owner(self.config_name)
        super().init_task(task)
        overrides = getattr(self.runtime_config, 'overridden', {})
        for arg in ('PackageName', 'GameLanguage', 'GameClient'):
            if f'Emulator_{arg}' in overrides:
                self._apply_override_config('Game', arg, overrides[f'Emulator_{arg}'])

    def for_task(self, name):
        return self if name == self.task else TaskView(self, name)

    def get_task_schedule(self):
        # A long-running worker's snapshot may predate GUI edits to other
        # tasks. Publish the committed queue that a newly opened GUI would see.
        if self.is_template_config:
            return [], []
        pending, waiting = self.mod.get_task_schedule(self.config_name)
        backend = BackendBridge()
        if backend.inited:
            backend.send(ConfigEvent(t='TaskQueue', v={'pending': pending, 'waiting': waiting}))
        return pending, waiting

    def save(self):
        # The queue event must follow the successful DB commit; listeners may
        # reopen the config immediately to inspect counters accompanying NextRun.
        with self._lock:
            if not self._modified or self.is_template_config:
                return
            events = list(self._modified.values())
            try:
                check_config_owner(self.config_name)
                success, responses = self.mod.config_batch_set(self.config_name, events)
                if not success:
                    paths = ', '.join(f'{r.task}.{r.group}.{r.arg}' for r in responses if r.error)
                    raise ConfigAdapterError(f'Config write rejected: {paths}')
            except BaseException:
                self._reload_after_rollback()
                raise
            self._modified.clear()
            backend = BackendBridge()
            if backend.inited:
                for response in responses:
                    backend.send(ConfigEvent(t='ConfigArg', v=response))
            if any(e.group == 'Scheduler' for e in events):
                self.get_task_schedule()

    def _reload_after_rollback(self):
        self._modified.clear()
        self.release()
        self.init_task()

    @contextmanager
    def batch_set(self):
        with self._lock:
            depth = getattr(self._local, 'batch_depth', 0)
            self._local.batch_depth = depth + 1
            if not depth:
                self._local.abort_batch = False
            try:
                yield self
            except BaseException:
                self._local.abort_batch = True
                raise
            else:
                if not depth and self._local.abort_batch:
                    raise ConfigAdapterError('A nested config batch was rolled back')
            finally:
                self._local.batch_depth = depth
                if not depth:
                    if self._local.abort_batch:
                        self._reload_after_rollback()
                    elif self.auto_save:
                        self.save()

    def cross_set(self, task, group, arg, value):
        # Upstream's low-level setter logs unknown paths and returns. A lost
        # receipt or scheduler write would let the worker repeat a paid action.
        with self._lock:
            if self.cross_get(task, group, arg, NODEFAULT) is NODEFAULT:
                raise ConfigAdapterError(f'Unknown config field: {task}.{group}.{arg}')
            super().cross_set(task, group, arg, value)


class TaskView(TaskOperations):
    """A different bound task with the same groups, dirty fields and transaction."""
    def __init__(self, owner, task):
        self._owner = owner
        self.task = task
        self._groups = dict(owner.mod.iter_task_groups(task))

    def __getattr__(self, key):
        ref = self._groups.get(key)
        if ref is None:
            if key[:1].isupper():
                raise AttributeError(f'Task {self.task!r} has no group {key!r}')
            return getattr(self._owner, key)
        group = self._owner._cross_get_group(ref.task, key)
        if group is NODEFAULT:
            raise AttributeError(f'Task {self.task!r} has no group {key!r}')
        return GroupProxy(_obj=group, _config=self._owner, _task=ref.task, _group=key)


def bind_task_config(config, task=None):
    """Reuse one native snapshot per legacy load; never open a DB for injected providers."""
    from module.config.config import AzurLaneConfig

    if isinstance(config, (TaskConfig, TaskView, InjectedTaskConfig)):
        return config if task is None or task == config.task else config.for_task(task)
    bound = getattr(config, 'task', None)
    bound = getattr(bound, 'command', bound)
    name = task or (bound if isinstance(bound, str) else None) or 'Alas'
    if (
        type(config) is AzurLaneConfig
        and vars(config).get('_native_account') is not None
        and vars(config)['_native_account'] == vars(config).get('config_name')
    ):
        cached = vars(config).get('_alasio_task_snapshot')
        if cached is not None and getattr(cached[2]._local, 'batch_depth', 0):
            return cached[2].for_task(name)
        table = AlasioConfigTable(config.config_name)
        with table.cursor() as cursor:
            # SQLite data_version covers other connections. Two task views in
            # this process can also reuse the same pooled connection.
            version = (
                id(cursor.connection), cursor.connection.total_changes, table.get_data_version(_cursor_=cursor),
                tuple(config.overridden.get(f'Emulator_{arg}') for arg in ('PackageName', 'GameLanguage', 'GameClient')),
            )
        if cached is None:
            native = TaskConfig(config.config_name, task=name, runtime_config=config)
            snapshot = vars(config).setdefault('_alasio_task_snapshot', (config.data, version, native))
            return snapshot[2].for_task(name)
        native = cached[2]
        if cached[0] is not config.data or cached[1] != version:
            # Existing task and helper views must still reference the
            # same group cache after a GUI or another worker edits it.
            with native._lock:
                native.release()
                native.init_task()
        config._alasio_task_snapshot = (config.data, version, native)
        return native.for_task(name)
    return InjectedTaskConfig(config, name)


class TaskConfigMixin:
    @property
    def task_config(self):
        if '_injected_task_view' in vars(self):
            return self._injected_task_view
        config = self.config
        name = getattr(self, '_task_config_name', None)
        if name is None:
            name = getattr(self, 'TASK_NAME', None)
            bound = getattr(config, 'task', None)
            bound = getattr(bound, 'command', bound)
            if isinstance(bound, str) and (name is None or bound in getattr(self, 'TASK_ALIASES', ())):
                name = bound
        previous = vars(self).get('_bound_task_view')
        if previous is None or previous[0] is not config or previous[1] != name:
            self._bound_task_view = (config, name, bind_task_config(config, name))
        return self._bound_task_view[2]

    @task_config.setter
    def task_config(self, view):
        self._injected_task_view = view
