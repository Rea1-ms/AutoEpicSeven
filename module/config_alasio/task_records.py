"""Game records stored in Alasio text fields and in memory by replay tools."""
import json
from copy import deepcopy

from module.config.deep import deep_get, deep_set
from module.config_alasio.adapter import (
    _STORED_DICT_FIELDS,
    AesSqliteAdapter,
    ConfigAdapterError,
    merge_receipt_fields,
)
from module.logger import logger


class TaskRecordsMixin:
    def get_json(self, group, arg, default=None, *, strict=False):
        raw = self.cross_get(self.task, group, arg, default=None)
        if raw is None or (raw == '' and not strict):
            return deepcopy(default)
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                if strict:
                    raise
                logger.warning(f'Invalid JSON record: {self.task}.{group}.{arg}')
                return deepcopy(default)
        return raw

    def set_json(self, group, arg, value):
        raw = deepcopy(value) if self.legacy is not None else json.dumps(
            value, ensure_ascii=False, separators=(',', ':')
        )
        self.cross_set(self.task, group, arg, raw)

    def read_receipt(self, group, arg, *keys, default=None):
        """Read a confirmed game outcome, including commits made after this task began."""
        missing = object()
        path = (self.task, group, arg)
        if self.legacy is not None or self.is_template_config:
            raw = self.cross_get(*path, default=missing)
            if raw is missing and keys and self.legacy is not None:
                # Some replay providers expose just the dotted leaf.
                read = getattr(self.legacy, 'cross_get', None)
                if read is not None:
                    return read('.'.join((*path, *keys)), default=default)
        else:
            from alasio.config.table.config import AlasioConfigTable
            from msgspec.msgpack import decode

            row = AlasioConfigTable(self.config_name).select_one(task=self.task, group=group)
            saved = decode(row.value) if row else {}
            if not isinstance(saved, dict):
                raise ConfigAdapterError(f'Invalid saved config group: {self.task}.{group}')
            raw = saved.get(arg, missing)
        if raw is missing or raw is None:
            return deepcopy(default)
        if arg in _STORED_DICT_FIELDS.get(group, ()):
            if isinstance(raw, str):
                raw = json.loads(raw)
            if not isinstance(raw, dict):
                raise ConfigAdapterError(f'Expected a receipt dictionary at {".".join(path)}')
        return deepcopy(deep_get(raw, keys, default) if keys else raw)

    def write_receipt(self, group, arg, keys, value, *, merge=False):
        """Commit an observed outcome immediately, independently of pending task settings."""
        path = (self.task, group, arg)
        keys = (keys,) if isinstance(keys, str) else tuple(keys)
        if merge and (not keys or not isinstance(value, dict)):
            raise ValueError('Merging a receipt requires a record key and a mapping')
        if self.legacy is None and not self.is_template_config:
            if path in self._modified:
                raise ConfigAdapterError(f'Pending replacement of receipt field: {".".join(path)}')
            # The adapter reads the latest row under the SQLite write lock.
            # Only this key is merged, and no pending scheduler edits are flushed.
            AesSqliteAdapter()._persist(self.config_name, {(*path, *keys): value}, merge_receipt=merge)
            return
        if not keys:
            self.cross_set(*path, value)
            return
        record = self.read_receipt(group, arg)
        if record is None and self.legacy is not None:
            write = getattr(self.legacy, 'cross_set', None)
            if write is not None and getattr(self.legacy, 'is_template_config', False) is not True:
                if merge:
                    previous = self.read_receipt(group, arg, *keys, default={})
                    value = merge_receipt_fields(previous, value)
                write('.'.join((*path, *keys)), value)
                return
        record = {} if record is None else record
        if merge:
            value = merge_receipt_fields(deep_get(record, keys, {}), value)
        deep_set(record, keys, deepcopy(value))
        self.set_json(group, arg, record)
