"""Coordinate observed resources with waits owned by their consumers."""

import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from module.config import server
from module.config_alasio.task_config import bind_task_config
from module.logger import logger
from module.ocr.language import normalize_ocr_lang

RESOURCE_STATE_PATH = "DataUpdate.ResourceRuntime.State"
RESOURCE_RECOVERY_SECONDS = {"arena_flag": 3600, "stamina": 240}
RESOURCE_OBSERVATION_SECONDS = 300
RESOURCE_REFRESH_RETRY_MINUTES = 30


def local_now():
    """Use the scheduler's local naive timestamps with an explicit local zone."""
    return datetime.now().astimezone().replace(tzinfo=None)


def _date(value):
    if isinstance(value, datetime):
        return value if value.tzinfo is None else None
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value)
            return parsed if parsed.tzinfo is None else None
        except ValueError:
            pass
    return None


def _next_run(config):
    value = getattr(config.Scheduler, "NextRun", None)
    if isinstance(value, datetime) and value.tzinfo is not None:
        return value.astimezone().replace(tzinfo=None)
    return _date(value)


class ResourceCoordinator:
    def __init__(self, config):
        self.config = bind_task_config(config, task="DataUpdate")
        # Recognition-only consumers may have no writable task configuration.
        # They can still render counters, but cannot create scheduling evidence.
        legacy = self.config.legacy
        self.available = config is not None and (legacy is None or callable(getattr(legacy, "cross_set", None)))
        # Device overrides select the actual game for this run without editing
        # the profile. Its resource evidence belongs to that game and language.
        overrides = getattr(self.config.runtime_config, "overridden", {})
        if not isinstance(overrides, dict):
            overrides = {}
        package = overrides.get("Emulator_PackageName", getattr(self.config.Game, "PackageName", ""))
        language = overrides.get("Emulator_GameLanguage", getattr(self.config.Game, "GameLanguage", "cn"))
        self.server = server.normalize_server(package)
        self.language = normalize_ocr_lang(language)

    def _load(self):
        saved = self.config.get_json("ResourceRuntime", "State", {}) if self.available else {}
        root = deepcopy(saved)
        if not isinstance(root, dict) or root.get("version", 1) != 1:
            raise ValueError("Unknown resource runtime schema")
        root.setdefault("version", 1)
        bucket = root.setdefault("servers", {}).setdefault(self.server, {})
        if bucket.get("language") != self.language:
            # A recognition-language change invalidates observations and wait
            # signatures, never daily allowances or background-run ownership.
            bucket["language"] = self.language
            bucket["observations"] = {}
            bucket["waits"] = {}
        for name in ("observations", "pending", "waits"):
            bucket.setdefault(name, {})
        if self.available and root != saved:
            self._save(root)
        return root, bucket

    def _save(self, root):
        if self.available:
            self.config.set_json("ResourceRuntime", "State", root)

    def _signature(self, task):
        groups = {"Arena": ("Arena",), "Knights": ("Knights",)}.get(task, ("Combat", "UrgentTasks"))
        view = self.config.for_task(task)
        return json.dumps({name: view.get_group_dict(name) for name in groups}, sort_keys=True, default=str)

    @property
    def pending(self):
        return set(self._load()[1]["pending"]) if self.available else set()

    def observation(self, key, *, now=None):
        if not self.available:
            return None
        _, bucket = self._load()
        item = bucket["observations"].get(key)
        if not item or not item.get("valid") or key in bucket["pending"]:
            return None
        at = _date(item.get("at"))
        age = ((now or local_now()) - at).total_seconds() if at else -1
        return deepcopy(item) if 0 <= age <= RESOURCE_OBSERVATION_SECONDS else None

    def invalidate(self, *keys):
        if not self.available:
            return
        root, bucket = self._load()
        changed = False
        for key in keys:
            observation = bucket["observations"].get(key)
            if observation is not None and observation.get("valid") is not False:
                observation["valid"] = False
                changed = True
        if changed:
            self._save(root)

    def request(self, source, keys=("arena_flag", "stamina", "skystone")):
        """Persist before a potentially consuming/claiming click, not after it."""
        if not self.available:
            return
        root, bucket = self._load()
        now = local_now().replace(microsecond=0)
        with self.config.batch_set():
            for key in keys:
                bucket["pending"].setdefault(key, {"source": source, "at": now.isoformat()})
            if self.config.is_task_enabled("DataUpdate"):
                current = _next_run(self.config)
                # Keep an existing refresh failure cooldown. Repeated claims
                # coalesce into that request instead of moving it to now again.
                queued = _date(bucket.get("refresh_run"))
                if queued != current or queued is None:
                    bucket["full_due"] = (current or now).isoformat()
                    target = min(current or now, now)
                    bucket["refresh_run"] = target.isoformat()
                    self.config.Scheduler.NextRun = target.astimezone(timezone.utc)
            self._save(root)

    def observe(self, parsed, source):
        if not self.available or not parsed:
            return
        root, bucket = self._load()
        now = local_now().replace(microsecond=0)
        with self.config.batch_set():
            for key, value in parsed.items():
                previous = bucket["observations"].get(key, {})
                changed = (previous.get("value") != value.value
                           or previous.get("total") != value.total
                           or not previous.get("valid") or key in bucket["pending"])
                bucket["observations"][key] = {
                    "value": value.value, "total": value.total, "at": now.isoformat(),
                    "source": source, "valid": True,
                    "revision": previous.get("revision", 0) + int(changed),
                }
                # Repeat menus report only the owned amount, not the natural
                # recovery cap. Keep that frame's total=0 truthful, while
                # retaining separately the last cap actually read in this
                # server/language bucket. Consumption invalidates the amount,
                # not the cap; language changes clear both in _load(). Never
                # borrow a cap from the unpartitioned dashboard on migration.
                if key in RESOURCE_RECOVERY_SECONDS:
                    bucket["observations"][key]["capacity"] = (
                        value.total or previous.get("capacity", previous.get("total", 0))
                    )
                bucket["pending"].pop(key, None)
            self._reconcile(bucket, parsed, now)
            self._restore_full_schedule(bucket)
            self._save(root)

    def _restore_full_schedule(self, bucket):
        if bucket["pending"]:
            return
        queued = _date(bucket.pop("refresh_run", None))
        full = _date(bucket.pop("full_due", None))
        if full and queued == _next_run(self.config):
            self.config.Scheduler.NextRun = full.astimezone(timezone.utc)

    def begin(self, task):
        if not self.available:
            return
        root, bucket = self._load()
        if task in bucket["waits"]:
            del bucket["waits"][task]
            self._save(root)

    def wait(self, task, resource, need):
        """Record only a known resource wait, after its scheduler time is set."""
        if not self.available:
            return
        target = _next_run(self.config.for_task(task))
        if not target or need <= 0:
            return
        root, bucket = self._load()
        bucket["waits"][task] = {
            "resource": resource, "need": need, "next_run": target.isoformat(),
            "signature": self._signature(task),
        }
        self._save(root)

    def _blocked(self, task):
        if task == "Combat" and any(
            self.config.for_task(name).get_json("CombatRuntime", "Session", {}).get("active")
            for name in ("Combat", "CombatFarm")
        ):
            return True
        budgets = self.config.for_task("MissionReward").get_json("MissionReward", "DailyBudget", {})
        for bucket in budgets.get("contexts", {}).values():
            if (bucket.get("server") == self.server
                    and bucket.get("executors", {}).get(task, {}).get("pending") is not None):
                return True
        return False

    def _reconcile(self, bucket, parsed, now):
        for task, wait in list(bucket["waits"].items()):
            consumer = self.config.for_task(task)
            current = _next_run(consumer)
            if (not self.config.is_task_enabled(task)
                    or current != _date(wait["next_run"])
                    or wait["signature"] != self._signature(task)):
                bucket["waits"].pop(task)
                continue
            key = wait["resource"]
            if key not in parsed or current <= now or self._blocked(task):
                continue
            value = parsed[key]
            need = wait["need"]
            if task == 'Combat' and key == 'stamina':
                from tasks.knights.world_boss_resources import (
                    world_boss_stamina_reserve,
                )

                need += world_boss_stamina_reserve(self.config)
            if value.value >= need:
                target = now
            elif (bucket["observations"][key].get("capacity", value.total) >= need
                  and key in RESOURCE_RECOVERY_SECONDS):
                # The HUD does not expose the partial recovery countdown. A
                # whole interval per missing point is a conservative deadline.
                target = now + timedelta(seconds=(need - value.value) * RESOURCE_RECOVERY_SECONDS[key])
            else:
                continue
            if target < current:
                logger.info(f"Resource sync: {task} {key}={value.value}, next run {current} -> {target}")
                consumer.Scheduler.NextRun = target.astimezone(timezone.utc)
                wait["next_run"] = target.isoformat()

    def lightweight_refresh(self):
        _, bucket = self._load()
        full = _date(bucket.get("full_due"))
        current = _next_run(self.config)
        return bool(bucket["pending"] and full and full > local_now()
                    and current == _date(bucket.get("refresh_run")))

    def finish_refresh(self, *, full=False):
        if not self.available:
            return
        with self.config.batch_set():
            root, bucket = self._load()
            if full:
                due = _next_run(self.config)
                bucket["full_due"] = due.isoformat() if due else None
            if bucket["pending"]:
                target = local_now().replace(microsecond=0) + timedelta(minutes=RESOURCE_REFRESH_RETRY_MINUTES)
                due = _date(bucket.get("full_due"))
                if due and due > local_now():
                    target = min(target, due)
                bucket["refresh_run"] = target.isoformat()
                self.config.Scheduler.NextRun = target.astimezone(timezone.utc)
            else:
                self._restore_full_schedule(bucket)
            self._save(root)
