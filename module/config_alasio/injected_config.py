"""Task views for explicitly supplied ALAS configuration objects and in-memory templates."""
from contextlib import nullcontext
from copy import deepcopy
from datetime import datetime
from inspect import getattr_static

from module.config import server
from module.config.config_manual import ManualConfig
from module.config.deep import deep_get, deep_set
from module.config_alasio.adapter import (
    _DEVICE_GROUPS,
    _FIELD_RENAME_READ,
    _VALUE_RENAME,
    _VALUE_RENAME_READ,
    AesSqliteAdapter,
    _to_naive_local,
    _to_utc_aware,
)
from module.config_alasio.task_records import TaskRecordsMixin

_MISSING = object()


def _legacy_group(task, group):
    if group == 'Game':
        return 'Alas', 'Emulator'
    if group == 'Notifications':
        return 'Alas', 'Error'
    if group in _DEVICE_GROUPS:
        return 'Alas', group
    return task, group


class _InjectedGroup:
    def __init__(self, config, group):
        object.__setattr__(self, '_config', config)
        object.__setattr__(self, '_group', group)

    def __getattr__(self, arg):
        value = self._config._get_field(self._config.task, self._group, arg, bound_access=True)
        if value is _MISSING:
            raise AttributeError(f'{self._group}.{arg}')
        return value

    def __setattr__(self, arg, value):
        self._config.cross_set(self._config.task, self._group, arg, value)


class InjectedTaskConfig(TaskRecordsMixin):
    """Reuse the caller's storage and scheduling hooks, without opening an account database."""

    def __init__(self, legacy, task):
        self.legacy = legacy
        self.task = task

    @property
    def config_name(self):
        return getattr(self.legacy, 'config_name', None)

    @property
    def runtime_config(self):
        return self.legacy

    def for_task(self, name):
        return self if name == self.task else type(self)(self.legacy, name)

    def __getattr__(self, group):
        if not group[:1].isupper() or '_' in group:
            raise AttributeError(group)
        return _InjectedGroup(self, group)

    def _get_path(self, path, value=_MISSING, fallback=_MISSING):
        if value is _MISSING:
            read = getattr(self.legacy, 'cross_get', None)
            if read is not None:
                value = read(path, default=_MISSING)
            else:
                value = deep_get(getattr(self.legacy, 'data', {}), path, _MISSING)
        if value is _MISSING:
            value = fallback
        # Legacy multi_set buffers writes outside data until the batch ends.
        # A group read must include its pending children; a field read must
        # include any replacement for its entire group. Replay in write order.
        for key, edit in getattr(self.legacy, 'modified', {}).items():
            key = key if isinstance(key, str) else '.'.join(key)
            if key == path:
                value = edit
            elif path.startswith(key + '.'):
                value = deep_get(edit, path[len(key) + 1:], _MISSING)
            elif key.startswith(path + '.'):
                value = deepcopy(value) if isinstance(value, dict) else {}
                deep_set(value, key[len(path) + 1:], edit)
        return value

    def cross_get(self, task, group, arg, default=None):
        value = self._get_field(task, group, arg)
        return default if value is _MISSING else value

    def _get_field(self, task, group, arg, *, bound_access=False):
        value_names = _VALUE_RENAME.get(('Device', group, arg), {})
        task, group = _legacy_group(task, group)
        arg = _FIELD_RENAME_READ.get(group, {}).get(arg, arg)
        path = f'{task}.{group}.{arg}'
        field = f'{group}_{arg}'
        bound = getattr(self.legacy, 'bound', None)
        owner = getattr(self.legacy, 'task', None)
        owner = getattr(owner, 'command', owner)
        flat = _MISSING
        matches_binding = not isinstance(bound, dict) or bound.get(field, path) == path
        if matches_binding and getattr_static(self.legacy, field, _MISSING) is not _MISSING:
            flat = getattr(self.legacy, field)
        # Group access corresponds to the old bound attribute, which can be
        # overridden in memory. Cross-task reads still use the qualified path.
        local = task == 'Alas' or not isinstance(owner, str) or owner == task
        value = self._get_path(path, flat if bound_access and local else _MISSING, fallback=flat)
        if value is not _MISSING and value_names:
            value = value_names.get(value, value)
        return _to_utc_aware(value)

    def cross_set(self, task, group, arg, value):
        value_names = _VALUE_RENAME_READ.get(('Device', group, arg), {})
        if value_names:
            value = value_names.get(value, value)
        task, group = _legacy_group(task, group)
        arg = _FIELD_RENAME_READ.get(group, {}).get(arg, arg)
        field = f'{group}_{arg}'
        path = f'{task}.{group}.{arg}'
        value = _to_naive_local(value)
        legacy = self.legacy
        # Standard templates keep edits in memory. An explicitly supplied
        # snapshot store must see changes before the next load or task_delay.
        if getattr(legacy, 'is_template_config', False) is True:
            custom_storage = all(
                callable(getattr(legacy, name, None))
                and getattr_static(legacy, name) is not getattr_static(AesSqliteAdapter, name)
                for name in ('read_file', 'write_file')
            )
            if custom_storage:
                legacy.cross_set(path, value)
                return
            deep_set(legacy.data, path, value)
            if legacy.bound.get(field) == path:
                setattr(legacy, field, value)
            return
        write = getattr(legacy, 'cross_set', None)
        if write is not None:
            write(path, value)
        elif isinstance(getattr(legacy, 'data', None), dict):
            deep_set(legacy.data, path, value)
        else:
            setattr(legacy, field, value)
            return
        # Some supplied configurations expose bound attribute snapshots separately
        # from their path store. Keep an existing flat field synchronized, unless
        # its own setter already routes edits to a bound path.
        bound = getattr(legacy, 'bound', {})
        if field not in bound and hasattr(legacy, field):
            setattr(legacy, field, value)

    def get_group_dict(self, group):
        task, old_group = _legacy_group(self.task, group)
        value = self._get_path(f'{task}.{old_group}')
        if isinstance(value, dict):
            return dict(value)
        prefix = f'{old_group}_'
        return {
            key[len(prefix):]: getattr(self.legacy, key)
            for key in dir(self.legacy) if key.startswith(prefix)
        }

    @property
    def server_update(self):
        update = self._get_path(f'{self.task}.Scheduler.ServerUpdate')
        if isinstance(update, str) and update:
            return update
        update = getattr(self.legacy, 'Scheduler_ServerUpdate', None)
        if isinstance(update, str) and update:
            return update
        return server.get_server_update(getattr(self.Game, 'PackageName', ''))

    def batch_set(self):
        batch = getattr(self.legacy, 'multi_set', None)
        return batch() if batch is not None else nullcontext()

    def get_all_tasks(self):
        return [
            name for name, groups in getattr(self.legacy, 'data', {}).items()
            if isinstance(groups, dict) and 'Scheduler' in groups
        ]

    def get_task_schedule(self):
        publish = getattr(self.legacy, 'get_task_schedule', None)
        if publish is not None:
            return publish()
        return getattr(self.legacy, 'pending_task', []), getattr(self.legacy, 'waiting_task', [])

    def is_task_enabled(self, task):
        if task in ManualConfig.MANUAL_ONLY_TOOLS:
            return False
        enabled = getattr(self.legacy, 'is_task_enabled', None)
        if enabled is not None:
            return enabled(task)
        return bool(self.cross_get(task, 'Scheduler', 'Enable', default=False))

    def task_delay(self, **options):
        owner = getattr(self.legacy, 'task', None)
        owner = getattr(owner, 'command', owner)
        if self.task and isinstance(owner, str) and owner and self.task != owner:
            options.setdefault('task', self.task)
        target = options.get('target')
        if isinstance(target, datetime):
            options['target'] = _to_naive_local(target)
        elif isinstance(target, list):
            options['target'] = [_to_naive_local(item) for item in target]
        return self.legacy.task_delay(**options)

    def task_call(self, task, force_call=_MISSING):
        if task in ManualConfig.MANUAL_ONLY_TOOLS:
            return False
        if force_call is _MISSING:
            return self.legacy.task_call(task)
        return self.legacy.task_call(task, force_call=force_call)
