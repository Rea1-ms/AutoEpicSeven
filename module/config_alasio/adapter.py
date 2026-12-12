"""
SQLite persistence adapter for AzurLaneConfig.

Replaces ConfigUpdater (JSON file I/O) and ConfigWatcher (file mtime)
with Alasio's SQLite-backed config system.

Read path:  SQLite rows + msgspec model defaults -> old-format nested dict
Write path: modified paths -> ConfigSetEvent -> Mod.config_batch_set()
"""
import json
import os
from copy import deepcopy
from datetime import datetime, timezone

from module.base.decorator import cached_property
from module.config.deep import deep_get, deep_set
from module.config.utils import DEFAULT_TIME
from module.config.visibility import iter_hidden_args as iter_config_hidden_args
from module.logger import logger

# Old Alas.Emulator fields that belong to new Alas.Game group
_GAME_FIELDS = frozenset({'PackageName', 'GameLanguage', 'GameClient'})
# Old groups under Alas task that map to Device task in new system
_DEVICE_GROUPS = frozenset({'Emulator', 'EmulatorInfo', 'Error', 'Optimization'})
# Framework-only tasks excluded from old self.data
_FRAMEWORK_TASKS = frozenset({
    'Dashboard', 'Device', '_global_bind',
})
# Dashboard items now use one Alasio group per item. Legacy task code still
# accesses the old DataUpdate.Dashboard.<Item> dictionaries through StoredBase.
_DASHBOARD_ITEMS = (
    'Gold', 'Skystone', 'Stamina', 'EquipmentInventory',
    'DailyActivity', 'ArenaRank', 'ArenaFlag',
    'ConquestPoint', 'ShadowCommission', 'TeamBattle',
)
_DASHBOARD_DYNAMIC_TOTAL = frozenset({
    'Stamina', 'EquipmentInventory', 'ArenaFlag', 'ArenaRank', 'ShadowCommission',
})
_DASHBOARD_OVERFLOW_TOTAL = {
    # Claiming several completed missions at once can legitimately raise the
    # displayed daily activity above the final 100-point reward threshold.
    # Keep the threshold in a separate Total field so Value is not validated
    # against it as a hard upper bound.
    'DailyActivity': 100,
}
# Groups whose fields are JSON-encoded strings in the new model but dicts in old code
_STORED_DICT_FIELDS = {
    'CombatRuntime': frozenset({'Session'}),
    'MissionReward': frozenset({'DailyPlan', 'DailyBudget'}),
    'KnightsShopRuntime': frozenset({'Purchases'}),
    'SecretShopRuntime': frozenset({'Session'}),
    'DimensionalExplorationRuntime': frozenset({'Session', 'EventHistory'}),
    'ActivityRuntime': frozenset({'CheckedEvents'}),
    'ResourceRuntime': frozenset({'State'}),
    'RedeemCodeRuntime': frozenset({'Results'}),
}
# Per-group field renames, old name -> new name (applied after group remap on write)
# Old device code reads/writes EmulatorInfo_name / EmulatorInfo_path (lowercase),
# the new framework model spells them Name / Path
_FIELD_RENAME = {
    'EmulatorInfo': {'name': 'Name', 'path': 'Path'},
}
# new name -> old name, for the read direction
_FIELD_RENAME_READ = {
    group: {new: old for old, new in ren.items()}
    for group, ren in _FIELD_RENAME.items()
}
_VALUE_RENAME = {
    ('Device', 'Optimization', 'WhenTaskQueueEmpty'): {
        'close_game': 'stop_game',
        'close_emulator': 'stop_device',
    },
}
_VALUE_RENAME_READ = {
    key: {new: old for old, new in renames.items()}
    for key, renames in _VALUE_RENAME.items()
}
# Legacy values with no equivalent in Alasio. These are deliberately ignored,
# rather than being mistaken for an accidental schema mismatch.
_IGNORED_LEGACY_FIELDS = frozenset({
    ('Alas', 'Error', 'Restart'),
})

class ConfigAdapterError(RuntimeError):
    """Raised when legacy config cannot be represented or persisted safely."""


def merge_receipt_fields(previous, fields):
    if not isinstance(previous, dict):
        raise ConfigAdapterError('Cannot merge fields into a damaged receipt')
    return {**previous, **fields}


def _write_errors(events):
    # A rejected batch also returns the valid events it rolled back.
    details = []
    for event in events:
        if event.error is not None:
            message = getattr(event.error, 'msg', str(event.error))
            details.append(f'{event.task}.{event.group}.{event.arg}: {message}')
    return '; '.join(details) or 'unknown validation error'


def _to_naive_local(dt):
    if not isinstance(dt, datetime):
        return dt
    if dt.tzinfo is not None:
        return dt.astimezone().replace(tzinfo=None)
    return dt


def _to_utc_aware(dt):
    if not isinstance(dt, datetime):
        return dt
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc)
    return dt.astimezone().astimezone(timezone.utc)


def _parse_legacy_datetime(value):
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace('Z', '+00:00'))
        except ValueError:
            return None
    if isinstance(value, datetime):
        return _to_utc_aware(value)
    return None


def _ensure_env():
    from alasio.ext import env
    if not env.PROJECT_ROOT:
        from module.config_alasio.const import entry
        env.set_project_root(entry.root)


def check_config_owner(config_name):
    _ensure_env()
    from alasio.config.table.key import AlasioKeyTable

    from module.config_alasio.const import entry

    owner = AlasioKeyTable(config_name).mod_get()
    if owner and owner != entry.name:
        raise ConfigAdapterError(
            f'Config {config_name!r} belongs to mod {owner!r}, expected {entry.name!r}'
        )


class AesSqliteAdapter:
    """Drop-in replacement for ConfigUpdater + ConfigWatcher."""

    config_name = 'alas'
    start_mtime = DEFAULT_TIME
    redirection = ()
    # The new framework has no equivalent setting. Keep the former default as
    # a non-persisted compatibility value for any remaining legacy consumer.
    Error_Restart = 'game'

    @cached_property
    def _mod(self):
        _ensure_env()
        from alasio.config.entry.mod import Mod

        from module.config_alasio.const import entry
        return Mod(entry)

    @cached_property
    def _task_index(self):
        return self._mod.task_index_data()

    @cached_property
    def _valid_fields(self):
        out = {}
        for task_name, task_info in self._task_index.items():
            for group_name, ref in task_info.group.items():
                key = (ref.task, group_name)
                if key in out:
                    continue
                model = self._mod.get_group_model(file=ref.file, cls=ref.cls)
                if model is None:
                    raise ConfigAdapterError(
                        f'Cannot load config model {ref.file}.{ref.cls} '
                        f'for {task_name}.{group_name}'
                    )
                out[key] = frozenset(model.__struct_fields__)
        return out

    @cached_property
    def args(self):
        return {name: {} for name in self._task_index if name not in _FRAMEWORK_TASKS}

    @staticmethod
    def _decode_legacy_dashboard(raw):
        if raw is None:
            return {}

        from msgspec import DecodeError
        from msgspec.msgpack import decode

        try:
            data = decode(raw)
        except (DecodeError, TypeError) as e:
            logger.warning(f'Cannot decode legacy dashboard row: {e}')
            return {}
        if not isinstance(data, dict):
            logger.warning(f'Legacy dashboard row is not a mapping: {type(data).__name__}')
            return {}

        out = {}
        for name in _DASHBOARD_ITEMS:
            value = data.get(name)
            if isinstance(value, str):
                try:
                    value = json.loads(value) if value else {}
                except json.JSONDecodeError as e:
                    logger.warning(f'Invalid legacy dashboard JSON at {name}: {e}')
                    continue
            if isinstance(value, dict):
                out[name] = value
        return out

    def _dashboard_events(self, name, value):
        from alasio.config.entry.model import ConfigSetEvent

        if isinstance(value, str):
            try:
                value = json.loads(value) if value else {}
            except json.JSONDecodeError:
                return []
        if not isinstance(value, dict):
            return []

        events = []
        valid = self._valid_fields.get(('Dashboard', name), frozenset())

        if 'value' in value and 'Value' in valid:
            events.append(ConfigSetEvent(
                task='Dashboard', group=name, arg='Value', value=value['value']))
        if name in _DASHBOARD_DYNAMIC_TOTAL and 'total' in value and 'Total' in valid:
            events.append(ConfigSetEvent(
                task='Dashboard', group=name, arg='Total', value=value['total']))
        elif name in _DASHBOARD_OVERFLOW_TOTAL and 'Total' in valid:
            events.append(ConfigSetEvent(
                task='Dashboard', group=name, arg='Total',
                value=_DASHBOARD_OVERFLOW_TOTAL[name]))
        if 'time' in value and 'Time' in valid:
            record_time = _parse_legacy_datetime(value['time'])
            if record_time is not None:
                events.append(ConfigSetEvent(
                    task='Dashboard', group=name, arg='Time', value=record_time))
        return events

    @staticmethod
    def _broadcast_config_events(events):
        """Forward successful worker-side writes to the open GUI views."""
        if not events:
            return

        from alasio.backend.worker.bridge import BackendBridge
        from alasio.backend.worker.event import ConfigEvent

        backend = BackendBridge()
        if backend.inited:
            backend.send(ConfigEvent(t='ConfigArg', v=events))

    def _migrate_legacy_dashboard(self, config_name, dict_row):
        """Copy legacy dashboard values into their new per-item rows once.

        The old row is intentionally left untouched as a rollback source. Once
        an item has a new row, all reads and writes use that row exclusively,
        so compatibility never becomes a permanent dual-write scheme.
        """
        from alasio.config.table.config import AlasioConfigTable

        source = ('DataUpdate', 'Dashboard')
        legacy = self._decode_legacy_dashboard(dict_row.get(source))
        if not any(('Dashboard', name) not in dict_row for name in legacy):
            return False

        published = []
        table = AlasioConfigTable(config_name)
        with table.exclusive_transaction() as cursor:
            # A worker may have recorded a fresh value or the GUI may have
            # reset an item since the caller's scan. An empty saved group also
            # owns its default value. Never overwrite it with the legacy copy.
            row = table.select_one(task=source[0], group=source[1], _cursor_=cursor)
            legacy = self._decode_legacy_dashboard(row.value if row is not None else None)
            existing = {row.group for row in table.select(task='Dashboard', _cursor_=cursor)}
            for name, value in legacy.items():
                if name in existing:
                    continue
                events = self._dashboard_events(name, value)
                if not events:
                    continue
                ok, result = self._mod.config_batch_set(config_name, events, _cursor_=cursor)
                if ok:
                    published.extend(result)
                else:
                    logger.warning(f'Cannot migrate legacy dashboard item {name}: {_write_errors(result)}')
        self._broadcast_config_events(published)
        # A concurrent writer can satisfy every destination before we take the
        # lock. The caller still needs to reload its earlier snapshot in that case.
        return True

    # --- Read ---

    def _migrate_system_notification(self, table, dict_row=None):
        """Keep a legacy local opt-in until the user saves an explicit switch."""
        from msgspec import DecodeError
        from msgspec.msgpack import decode, encode

        from module.notify.config import has_system_provider

        source = ('Device', 'Error')
        target = ('Alas', 'Notifications')
        if dict_row is None:
            dict_row = {
                (row.task, row.group): row.value
                for row in table.read_task_rows([], [source, target])
            }
        if target in dict_row or source not in dict_row:
            return False
        raw = dict_row[source]
        try:
            error_settings = decode(raw)
        except DecodeError:
            return False
        if not isinstance(error_settings, dict) or not has_system_provider(error_settings.get('OnePushConfig')):
            return False

        # Compare the source and insert only a missing destination in the
        # same statement. A concurrent settings edit always takes priority.
        with table.exclusive_transaction() as cursor:
            cursor.execute(
                'INSERT OR IGNORE INTO "config" ("task", "group", "value") '
                'SELECT ?, ?, ? FROM "config" WHERE "task"=? AND "group"=? AND "value"=?',
                (*target, encode({'SystemNotification': True}), *source, raw),
            )
            inserted = cursor.rowcount
        if inserted:
            from alasio.config.entry.model import ConfigSetEvent

            self._broadcast_config_events([ConfigSetEvent(
                task=target[0], group=target[1], arg='SystemNotification', value=True)])
        return True

    @staticmethod
    def _activity_redirects(dict_row):
        """Fill missing successor fields from saved values, never defaults.

        A saved destination row also owns its omitted default fields: the
        framework deliberately omits defaults when encoding a group. Only an
        absent destination group, or a still-present retired field in the
        same group, proves that redirection is needed. A later legacy owner
        wins only while that successor field has not yet been migrated.
        Persist the whole migration together so later user edits are final.
        The old task and its completion history remain untouched.
        """
        from msgspec.msgpack import decode

        redirects = [
            (f'SpecialActivity.Scheduler.{arg}', f'LimitedActivity.Scheduler.{arg}')
            for arg in ('Enable', 'NextRun', 'ServerUpdate')
        ] + [
            ('SpecialActivity.SpecialActivity.GetFreeGacha', 'LimitedActivity.LimitedActivity.GetFreeGacha'),
            ('SpecialActivity.SpecialActivity.GetKoharuRaffleReward', 'LimitedActivity.LimitedActivity.GetMeirinReward'),
            ('LimitedActivity.LimitedActivity.GetKoharuRaffleReward', 'LimitedActivity.LimitedActivity.GetMeirinReward'),
        ]
        decoded = {}

        def saved_group(task, group):
            key = (task, group)
            if key not in decoded:
                raw = dict_row.get(key)
                data = decode(raw) if raw is not None else {}
                if not isinstance(data, dict):
                    raise ConfigAdapterError(f'Invalid saved activity group: {task}.{group}')
                decoded[key] = data
            return decoded[key]

        modified = {}
        for source, target in redirects:
            task, group, arg = source.split('.')
            value = saved_group(task, group).get(arg)
            if value is None:
                continue
            task, group, arg = target.split('.')
            saved = saved_group(task, group)
            if (task, group) in dict_row and not (
                arg == 'GetMeirinReward' and 'GetKoharuRaffleReward' in saved and arg not in saved
            ):
                continue
            modified[target] = value
        return modified

    def _migrate_activity_settings(self, config_name, dict_row):
        from alasio.config.table.config import AlasioConfigTable

        if not self._activity_redirects(dict_row):
            return False
        table = AlasioConfigTable(config_name)
        published = []
        with table.exclusive_transaction() as cursor:
            # Re-evaluate both source generations and their destinations under
            # the write lock. A GUI edit after the first scan owns its row even
            # when the explicit edit stored an empty map of default values.
            current = {
                (row.task, row.group): row.value
                for task in ('SpecialActivity', 'LimitedActivity')
                for row in table.select(task=task, _cursor_=cursor)
            }
            modified = self._activity_redirects(current)
            if modified:
                events = self._build_events(modified)
                ok, published = self._mod.config_batch_set(config_name, events, _cursor_=cursor)
                if not ok:
                    raise ConfigAdapterError(f'Config write rejected: {_write_errors(published)}')
        self._broadcast_config_events(published)
        return True

    def read_file(self, config_name, is_template=False):
        _ensure_env()
        from msgspec import NODEFAULT
        from msgspec.structs import asdict
        from msgspecerror import load_msgpack_with_default

        dict_row = {}
        if not is_template:
            from alasio.config.table.config import AlasioConfigTable

            check_config_owner(config_name)
            table = AlasioConfigTable(config_name)
            for row in table.select():
                dict_row[(row.task, row.group)] = row.value
            migrated = self._migrate_legacy_dashboard(config_name, dict_row)
            migrated = self._migrate_activity_settings(config_name, dict_row) or migrated
            migrated = self._migrate_system_notification(table, dict_row) or migrated
            if migrated:
                dict_row.clear()
                for row in table.select():
                    dict_row[(row.task, row.group)] = row.value

        def read_group(task_name, group_name, ref):
            model = self._mod.get_group_model(file=ref.file, cls=ref.cls)
            if model is None:
                raise ConfigAdapterError(
                    f'Cannot load config model {ref.file}.{ref.cls} '
                    f'for {task_name}.{group_name}'
                )

            key = (ref.task, group_name)
            raw = dict_row.get(key, NODEFAULT)
            if raw is NODEFAULT:
                try:
                    data = model()
                except Exception as e:
                    raise ConfigAdapterError(
                        f'Cannot construct defaults for {task_name}.{group_name}: {e}'
                    ) from e
            else:
                data, errors = load_msgpack_with_default(raw, model)
                for error in errors:
                    logger.warning(
                        f'Config data inconsistent at {ref.task}.{group_name}: {error}'
                    )
                if data is NODEFAULT:
                    raise ConfigAdapterError(
                        f'Cannot decode config data for {ref.task}.{group_name}'
                    )

            group_data = asdict(data)
            renames = _FIELD_RENAME_READ.get(group_name)
            if renames:
                for new_name, old_name in renames.items():
                    if new_name in group_data:
                        group_data[old_name] = group_data.pop(new_name)

            for key, value in group_data.items():
                if isinstance(value, datetime):
                    group_data[key] = _to_naive_local(value)
                value_renames = _VALUE_RENAME_READ.get((ref.task, group_name, key))
                if value_renames:
                    group_data[key] = value_renames.get(group_data[key], group_data[key])

            stored_fields = _STORED_DICT_FIELDS.get(group_name)
            if stored_fields:
                for field in stored_fields:
                    value = group_data.get(field)
                    if isinstance(value, str):
                        try:
                            group_data[field] = json.loads(value) if value else {}
                        except json.JSONDecodeError as e:
                            logger.warning(
                                f'Invalid JSON at {ref.task}.{group_name}.{field}: {e}'
                            )
                            group_data[field] = {}
            return group_data

        out = {}
        for task_name, task_info in self._task_index.items():
            if task_name in _FRAMEWORK_TASKS:
                continue

            task_dict = {}
            for group_name, ref in task_info.group.items():
                gd = read_group(task_name, group_name, ref)

                if group_name == 'Scheduler':
                    gd['Command'] = task_name

                task_dict[group_name] = gd
            out[task_name] = task_dict

        device_info = self._task_index.get('Device')
        device_groups = {}
        if device_info:
            for gn, ref in device_info.group.items():
                device_groups[gn] = read_group('Device', gn, ref)

        alas = out.setdefault('Alas', {})

        emu = dict(device_groups.get('Emulator', {}))
        emu.update(alas.pop('Game', {}))
        alas['Emulator'] = emu

        for gn in ('EmulatorInfo', 'Error', 'Optimization'):
            if gn in device_groups:
                alas[gn] = device_groups[gn]
        alas.setdefault('Error', {}).update(alas.pop('Notifications', {}))

        dashboard_info = self._task_index.get('Dashboard')
        if dashboard_info:
            legacy_row = self._decode_legacy_dashboard(
                dict_row.get(('DataUpdate', 'Dashboard')))
            dashboard = {}
            for name in _DASHBOARD_ITEMS:
                ref = dashboard_info.group.get(name)
                if ref is None:
                    continue
                if ('Dashboard', name) in dict_row or name not in legacy_row:
                    group_data = read_group('Dashboard', name, ref)
                    value = {
                        'time': group_data.get('Time', DEFAULT_TIME),
                        'value': group_data.get('Value', '' if name == 'TeamBattle' else 0),
                    }
                    if name in _DASHBOARD_DYNAMIC_TOTAL:
                        value['total'] = group_data.get('Total', 0)
                    elif name in _DASHBOARD_OVERFLOW_TOTAL:
                        value['total'] = _DASHBOARD_OVERFLOW_TOTAL[name]
                else:
                    # A malformed legacy item may fail migration. Keep exposing
                    # its old value to the task code instead of silently losing it.
                    value = legacy_row[name]
                dashboard[name] = value
            out.setdefault('DataUpdate', {})['Dashboard'] = dashboard

        # Only the actual provider can authorize opening this account's DB.
        # Replay tools may construct AzurLaneConfig with their own read_file.
        self._native_account = None if is_template else config_name
        return out

    # --- Write ---

    @staticmethod
    def _remap_path(task, group, arg):
        """Old 'task.group.arg' namespace -> new (task, group, arg) namespace."""
        if task == 'Alas' and group == 'Emulator':
            if arg in _GAME_FIELDS:
                group = 'Game'
            else:
                task = 'Device'
        elif (task, group, arg) == ('Alas', 'Error', 'SystemNotification'):
            group = 'Notifications'
        elif task == 'Alas' and group in _DEVICE_GROUPS:
            task = 'Device'
        ren = _FIELD_RENAME.get(group)
        if ren:
            arg = ren.get(arg, arg)
        return task, group, arg

    @staticmethod
    def _is_ignored_legacy_field(task, group, arg):
        return (
            (group == 'Scheduler' and arg == 'Command')
            or (task, group, arg) in _IGNORED_LEGACY_FIELDS
        )

    def _build_events(self, modified):
        """
        Translate modified paths into ConfigSetEvents.

        Args:
            modified: dict of 'task.group.arg' -> value

        Returns:
            list[ConfigSetEvent]:
        """
        from alasio.config.entry.model import ConfigSetEvent

        events = []
        for path, value in modified.items():
            parts = path.split('.') if isinstance(path, str) else list(path)
            if len(parts) != 3:
                raise ConfigAdapterError(f'Invalid config path: {path!r}')
            task, group, arg = parts

            if self._is_ignored_legacy_field(task, group, arg):
                continue

            if task == 'DataUpdate' and group == 'Dashboard' and arg in _DASHBOARD_ITEMS:
                dashboard_events = self._dashboard_events(arg, value)
                if not dashboard_events:
                    raise ConfigAdapterError(
                        f'Dashboard value is invalid or has no supported fields: '
                        f'{task}.{group}.{arg}')
                events.extend(dashboard_events)
                continue

            task, group, arg = self._remap_path(task, group, arg)

            valid = self._valid_fields.get((task, group))
            if valid is None or arg not in valid:
                raise ConfigAdapterError(
                    f'Config field has no Alasio mapping: {task}.{group}.{arg}'
                )

            value_renames = _VALUE_RENAME.get((task, group, arg))
            if value_renames:
                value = value_renames.get(value, value)

            if isinstance(value, datetime):
                value = _to_utc_aware(value)

            stored = _STORED_DICT_FIELDS.get(group)
            if stored and arg in stored and isinstance(value, dict):
                value = json.dumps(value, default=str)

            events.append(ConfigSetEvent(task=task, group=group, arg=arg, value=value))
        return events

    def _merge_stored_paths(self, modified, table, cursor, merge_receipt=False):
        """Apply partial edits to the latest saved JSON field inside its write transaction."""
        from msgspec.msgpack import decode

        merged = {}
        for path, value in modified.items():
            if len(path) <= 3:
                merged[path] = deepcopy(value) if isinstance(value, dict) else value
                continue
            field = path[:3]
            task, group, arg = field
            if arg not in _STORED_DICT_FIELDS.get(group, ()):
                raise ConfigAdapterError(f'Invalid config path: {path!r}')

            # CheckedEvents contains receipts for all campaigns and servers.
            # A second worker may have saved a sibling since our last load,
            # so start from the locked row unless this batch replaced the field.
            if field not in merged:
                row = table.select_one(task=task, group=group, _cursor_=cursor)
                saved = decode(row.value) if row else {}
                if not isinstance(saved, dict):
                    raise ConfigAdapterError(f'Invalid saved config group: {task}.{group}')
                merged[field] = saved.get(arg, {})
            record = merged[field]
            if isinstance(record, str):
                try:
                    record = json.loads(record) if record or merge_receipt else {}
                except ValueError as exc:
                    raise ConfigAdapterError(f'Invalid JSON at {".".join(field)}') from exc
            if not isinstance(record, dict):
                raise ConfigAdapterError(f'Expected a record at {".".join(field)}')
            if merge_receipt:
                value = merge_receipt_fields(deep_get(record, path[3:], {}), value)
            deep_set(record, path[3:], deepcopy(value))
            merged[field] = record
        return merged

    def _persist(self, config_name, modified, *, inherited_fields=(), merge_receipt=False):
        check_config_owner(config_name)
        paths = {
            tuple(path.split('.') if isinstance(path, str) else path): value
            for path, value in modified.items()
        }
        if inherited_fields or any(len(path) > 3 for path in paths):
            from alasio.config.table.config import AlasioConfigTable
            table = AlasioConfigTable(config_name)
            with table.exclusive_transaction() as cursor:
                merged = self._merge_stored_paths(paths, table, cursor, merge_receipt)
                events = self._build_events(merged)
                # A redirected JSON option only fills a missing destination.
                # Even an empty saved row owns its default-valued fields.
                if inherited_fields:
                    target_groups = {(task, group) for task, group, _ in inherited_fields}
                    existing = {
                        (task, group) for task, group in target_groups
                        if table.select_one(task=task, group=group, _cursor_=cursor) is not None
                    }
                    events = [event for event in events if (event.task, event.group) not in existing
                              or (event.task, event.group, event.arg) not in inherited_fields]
                if not events:
                    return []
                ok, result = self._mod.config_batch_set(config_name, events, _cursor_=cursor)
        else:
            events = self._build_events(paths)
            if not events:
                return []
            ok, result = self._mod.config_batch_set(config_name, events)
        if not ok:
            raise ConfigAdapterError(f'Config write rejected: {_write_errors(result)}')
        self._broadcast_config_events(result)
        return events

    @staticmethod
    def write_file(config_name, data, mod_name='alas'):
        if config_name.startswith('template'):
            return
        modified = {}
        for task, groups in data.items():
            for group, fields in groups.items():
                for arg, value in fields.items():
                    modified[f'{task}.{group}.{arg}'] = value
        adapter = AesSqliteAdapter()
        adapter.config_name = config_name
        adapter._persist(config_name, modified)

    # --- Watcher ---

    @cached_property
    def _watcher(self):
        _ensure_env()
        from alasio.base.scheduler.configwatcher import ConfigWatcher
        return ConfigWatcher(self.config_name)

    def start_watching(self):
        self._watcher.init()
        self.start_mtime = self.get_mtime()

    def get_mtime(self):
        _ensure_env()
        from alasio.config.table.base import AlasioConfigDB
        path = str(AlasioConfigDB.config_file(self.config_name))
        try:
            ts = os.stat(path).st_mtime
            return datetime.fromtimestamp(ts).replace(microsecond=0)
        except (FileNotFoundError, OSError):
            return DEFAULT_TIME

    def should_reload(self):
        return self._watcher.is_modified()

    def update_fields(self, config_name, changes):
        """Apply only the queued edits, then refresh dependent controls from the committed profile."""
        if changes:
            self._persist(config_name, changes)
        return self.read_file(config_name)

    @staticmethod
    def get_select_options(data):
        from module.config.config_updater import ConfigUpdater

        return ConfigUpdater().get_select_options(data)

    # --- ConfigUpdater stubs ---

    def config_update(self, old, is_template=False):
        return old

    def config_redirect(self, old, new):
        return new

    @staticmethod
    def update_state(data):
        if deep_get(data, keys='Alas.Emulator.GameClient') == 'cloud_android':
            deep_set(data, keys='Alas.Emulator.PackageName', value='CN-Official')
        return data

    def save_callback(self, key, value):
        if key == 'Alas.Emulator.GameClient' and value == 'cloud_android':
            yield 'Alas.Emulator.PackageName', 'CN-Official'

    def iter_hidden_args(self, data):
        yield from iter_config_hidden_args(data)

    def get_hidden_args(self, data):
        return set(self.iter_hidden_args(data))
