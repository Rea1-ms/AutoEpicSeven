"""Plan daily milestones without replacing observed progress with click counts."""

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
from math import ceil

from module.config import server
from module.config.utils import get_server_last_update, get_server_next_update
from module.config_alasio.task_config import bind_task_config
from tasks.base.resource_scheduling import (
    RESOURCE_OBSERVATION_SECONDS,
    RESOURCE_RECOVERY_SECONDS,
    ResourceCoordinator,
    local_now,
)
from tasks.mission_reward.scheduling import (
    ARENA_MISSIONS,
    CORE_MISSIONS,
    STAMINA_MISSIONS,
    _current_daily_plan,
    daily_priority_enabled,
    daily_snapshot_context,
)

DAILY_BUDGET_PATH = "MissionReward.MissionReward.DailyBudget"
_MISSION_KEYS = ARENA_MISSIONS | CORE_MISSIONS | STAMINA_MISSIONS | {
    "login", "gacha", "flower", "hero", "equipment",
}
_KINDS = {"Arena": ("arena",), "Combat": ("fast", "repeat")}


@dataclass(frozen=True)
class BatchDecision:
    count: int
    extra: bool = False
    reason: str = "run"


def _number(value) -> int:
    return value if type(value) is int and value >= 0 else 0


def _context(config) -> dict:
    mission = bind_task_config(config, task="MissionReward")
    return {
        **daily_snapshot_context(mission),
        "day": get_server_last_update(mission.server_update).isoformat(),
    }


def _key(context: dict) -> str:
    # Changing recognition language invalidates observations, not resources
    # already consumed on the same account/server day.
    return "|".join(context[name] for name in ("server", "day"))


def _plan(config) -> dict | None:
    plan = _current_daily_plan(config)
    if plan is None:
        return None
    # Once all boxes have been claimed, the client replaces the entire list
    # with a confirmation message. Otherwise all thirteen rows are required;
    # a partial list cannot prove that another route has no remaining reward.
    if plan["points"] >= 100 and plan["rewards_claimed"]:
        return plan
    keys = [mission["key"] for mission in plan["missions"]]
    if len(keys) != len(_MISSION_KEYS) or set(keys) != _MISSION_KEYS:
        return None
    return plan


def _supported(config, executor: str) -> bool:
    if executor not in _KINDS or not daily_priority_enabled(config):
        return False
    view = bind_task_config(config, task=executor)
    if not view.is_task_enabled(executor):
        return False
    settings = view.get_group_dict(executor)
    if settings.get("BurnoutMode", "Daily") not in ("Daily", False):
        return False
    if executor == "Arena":
        return bool(settings.get("NPCCombat", True))
    return _combat_supported(config)


def _combat_supported(config) -> bool:
    view = bind_task_config(config, task="Combat")
    settings = view.get_group_dict("Combat")
    domain = settings.get("Domain", "Hunt")
    if domain == "UrgentTasks":
        domain = "Hunt"
    if domain not in ("Hunt", "SpiritAltar", "Saint37", "Episode4"):
        return False
    if domain == "Hunt" and settings.get("HuntBoss", "Wyvern") == "Ogre":
        return False
    return not (
        domain == "SpiritAltar"
        and server.is_cn_server(daily_snapshot_context(config)["server"])
        and settings.get("AltarBalance", False)
    )


def _new_state(limits: dict) -> dict:
    return {
        "limits": dict(limits), "used": {}, "extra_used": {}, "pending": None,
        "awaiting_review": False, "stamina_per_unit": {}, "capacity": {},
    }


def _budget_record(mission):
    # Missing profiles start with an empty ledger. A damaged ledger can contain
    # an unresolved payment and must not be replaced by a fresh daily allowance.
    return deepcopy(mission.get_json("MissionReward", "DailyBudget", default={}, strict=True))


class DailyBudget:
    """Persist reservations before irreversible actions, separately from OCR.

    A reservation consumes its allowance immediately. A restart cannot establish
    whether the game accepted a click, so an unresolved reservation is never
    refunded or replayed. Only the executor's positive settlement evidence may
    call ``confirm``. A fresh daily scan alone is not settlement evidence.
    """

    retry_minutes = 5

    def __init__(self, config, executor: str, limits: dict[str, int]):
        self.config = config
        self.executor = executor
        self.limits = {kind: _number(limits.get(kind)) for kind in _KINDS.get(executor, ())}
        self.active = _supported(config, executor)
        self._context = _context(config) if self.active else {}
        self._key = _key(self._context) if self.active else ""
        self._decision = None
        if self.active:
            self.mission = bind_task_config(config, task="MissionReward")
            root, state = self._load()
            state["limits"] = dict(self.limits)
            self._save(root)

    def _load(self):
        root = _budget_record(self.mission)
        if not isinstance(root, dict):
            raise TypeError("Daily budget must be a dictionary")
        root.setdefault("version", 1)
        contexts = root.setdefault("contexts", {})
        if root["version"] != 1 or not isinstance(contexts, dict):
            raise ValueError("Unknown daily budget schema")
        bucket = contexts.setdefault(self._key, {**self._context, "executors": {}})
        state = bucket["executors"].setdefault(self.executor, _new_state(self.limits))
        return root, state

    def _save(self, root):
        self.mission.set_json("MissionReward", "DailyBudget", root)

    def _pending_state(self, root):
        # A language change or reset does not settle a battle. Preserve old
        # contexts and block this executor on the same server until the actual
        # result is confirmed; another server has independent resources.
        for bucket in root["contexts"].values():
            if bucket.get("server") != self._context["server"]:
                continue
            state = bucket.get("executors", {}).get(self.executor, {})
            if state.get("pending") is not None:
                return state
        return None

    @property
    def pending(self) -> dict | None:
        if not self.active:
            return None
        root, _ = self._load()
        state = self._pending_state(root)
        return deepcopy(state["pending"]) if state else None

    @property
    def awaiting_review(self) -> bool:
        return bool(self._load()[1]["awaiting_review"]) if self.active else False

    @property
    def needs_daily(self) -> bool:
        if not self.active:
            return False
        plan = _plan(self.config)
        return plan is None or not (plan["points"] >= 100 and plan["rewards_claimed"])

    @property
    def has_remaining(self) -> bool:
        return any(self.remaining(kind) > 0 for kind in self.limits)

    def remaining(self, kind: str) -> int:
        if not self.active:
            return self.limits.get(kind, 0)
        _, state = self._load()
        return max(0, self.limits.get(kind, 0) - _number(state["used"].get(kind)))

    def choose(self, kind: str, affordable: int, stamina_per_unit: int = 0) -> BatchDecision:
        """Choose a bounded batch; affordability must come from fresh UI evidence."""
        self._decision = None
        if kind not in self.limits:
            return BatchDecision(0, reason="complete")
        affordable = _number(affordable)
        remaining = self.remaining(kind)
        if not self.active:
            return BatchDecision(min(remaining, affordable), reason="run" if remaining and affordable else "complete")
        if _context(self.config) != self._context or self.pending is not None:
            return BatchDecision(0, reason="uncertain")
        self.observe_capacity(kind, affordable)
        plan = _plan(self.config)
        if self.awaiting_review or plan is None:
            return BatchDecision(0, reason="review")
        if plan["points"] >= 100:
            if not plan["rewards_claimed"]:
                return BatchDecision(0, reason="review")
            decision = BatchDecision(min(remaining, affordable), reason="run" if remaining and affordable else "complete")
            self._decision = (kind, decision, self.limits[kind] - remaining)
            return decision
        root, state = self._load()
        if kind != "arena" and _number(stamina_per_unit):
            state["stamina_per_unit"][kind] = stamina_per_unit
            self._save(root)
        keys = ARENA_MISSIONS if kind == "arena" else STAMINA_MISSIONS
        missing = [mission for mission in plan["missions"]
                   if mission["key"] in keys and mission["current"] < mission["total"]]
        if not missing:
            return BatchDecision(0, reason="wait" if remaining else "complete")
        per_unit = 1 if kind == "arena" else _number(stamina_per_unit)
        if not per_unit:
            return BatchDecision(0, reason="uncertain")
        needed = min(ceil((mission["total"] - mission["current"]) / per_unit) for mission in missing)
        if not affordable:
            return BatchDecision(0, reason="wait")
        if remaining:
            decision = BatchDecision(min(needed, remaining, affordable))
        elif self._future_can_complete(plan, root):
            return BatchDecision(0, reason="wait")
        else:
            decision = BatchDecision(min(needed, affordable), extra=True)
        charged = state["extra_used" if decision.extra else "used"]
        self._decision = (kind, decision, _number(charged.get(kind)))
        return decision

    def observe_capacity(self, kind: str, affordable: int):
        """Record observed exhaustion so another executor can reconsider waiting."""
        if not self.active:
            return
        root, state = self._load()
        state.setdefault("capacity", {})[kind] = _number(affordable)
        coordinator = ResourceCoordinator(self.mission)
        resource = "arena_flag" if kind == "arena" else "stamina"
        observed = coordinator.observation(resource)
        state.setdefault("capacity_meta", {})[kind] = {
            "at": local_now().isoformat(),
            "revision": observed["revision"] if observed else None,
            "settings": self.mission.for_task(self.executor).get_group_dict(self.executor),
        }
        self._save(root)

    def reserve(self, kind: str, count: int, extra: bool = False):
        if not self.active:
            return
        root, state = self._load()
        if self._pending_state(root) is not None or _context(self.config) != self._context:
            raise ValueError("An unresolved daily action cannot be repeated")
        if type(count) is not int or count <= 0:
            raise ValueError("A daily reservation must have a positive count")
        decision = self._decision
        if (decision is None or decision[0] != kind or decision[1].reason != "run"
                or decision[1].extra != extra or count > decision[1].count):
            raise ValueError("Reserve only an approved daily batch")
        name = "extra_used" if extra else "used"
        charged = _number(state[name].get(kind))
        # Another task object can confirm a reservation between selection and
        # this call. Its pending marker is already cleared, but the earlier
        # allowance must not authorize another purchase from the same balance.
        if charged != decision[2]:
            self._decision = None
            raise ValueError("Daily budget changed after selecting the batch")
        state[name][kind] = charged + count
        capacity = state.setdefault("capacity", {}).get(kind)
        if type(capacity) is int:
            state["capacity"][kind] = max(0, capacity - count)
        state["pending"] = {"kind": kind, "count": count, "extra": extra,
                            "reserved_at": datetime.now(timezone.utc).isoformat()}
        self._save(root)
        keys = ("arena_flag",) if kind == "arena" else ("stamina", "leif")
        ResourceCoordinator(self.mission).invalidate(*keys)
        self._decision = None

    def confirm(self):
        if not self.active:
            return
        root, _ = self._load()
        state = self._pending_state(root)
        if state is not None:
            state["pending"] = None
            self._save(root)

    def request_review(self):
        if not self.active:
            return
        root, state = self._load()
        state["awaiting_review"] = True
        self._save(root)

    def _scheduled_today(self, task: str) -> bool:
        if not self.mission.is_task_enabled(task):
            return False
        if task == self.executor:
            return True
        value = self.mission.cross_get(task, "Scheduler", "NextRun")
        if isinstance(value, str):
            try:
                value = datetime.fromisoformat(value)
            except ValueError:
                return False
        if not isinstance(value, datetime):
            return False
        if value.tzinfo is not None:
            value = value.astimezone().replace(tzinfo=None)
        return value < get_server_next_update(self.mission.server_update)

    def _future_can_complete(self, plan: dict, root: dict) -> bool:
        missions = {mission["key"]: mission for mission in plan["missions"]}
        potential = plan["points"]
        for key, task in (("gacha", "Gacha"), ("flower", "SanctuaryDaily")):
            mission = missions[key]
            if mission["current"] < mission["total"] and self._scheduled_today(task):
                potential += mission["points"]
        states = root["contexts"][self._key]["executors"]
        for task, keys in (("Arena", ARENA_MISSIONS), ("Combat", STAMINA_MISSIONS)):
            if not self._scheduled_today(task):
                continue
            missing = [missions[key] for key in keys if missions[key]["current"] < missions[key]["total"]]
            if not missing:
                continue
            settings = self.mission.for_task(task).get_group_dict(task)
            if task == "Arena" and not settings.get("NPCCombat", True):
                continue
            if task == "Combat" and not _combat_supported(self.config):
                continue
            state = states.get(task, {})
            if state.get("pending") is not None:
                # The other executor must settle before deciding that its
                # reserved resources yielded no progress. Do not speculate.
                return True
            burnout = settings.get("BurnoutMode", "Daily")
            if task == "Arena":
                defaults = {"arena": _number(settings.get("NPCCombatCount", 5))}
            else:
                fast = settings.get("FastCombat", True) and settings.get("Domain", "Hunt") != "Saint37"
                defaults = {
                    "fast": _number(settings.get("FastCombatCount", 10)) if fast else 0,
                    "repeat": _number(settings.get("RepeatCombatLeifCount", 1)),
                }
            limits = self.limits if task == self.executor else defaults
            progress = max(missions[key]["current"] for key in keys)
            progress += self._future_consumption(task, state, limits, burnout in (True, "Burnout"))
            potential += sum(mission["points"] for mission in missing
                             if progress >= mission["total"])
        return potential >= 100

    def _future_consumption(self, task, state, limits, burnout):
        coordinator = ResourceCoordinator(self.mission)
        key = "arena_flag" if task == "Arena" else "stamina"
        observed = coordinator.observation(key)
        if observed is None:
            return 0
        now = local_now()
        horizon = max(0, (get_server_next_update(self.mission.server_update) - now).total_seconds())
        amount = observed["value"]
        cap = observed["total"]
        if cap > 0:
            amount = max(amount, min(cap, amount + int(horizon // RESOURCE_RECOVERY_SECONDS[key])))
        settings = self.mission.for_task(task).get_group_dict(task)

        def remaining(kind):
            result = amount if burnout else max(0, limits.get(kind, 0) - _number(state.get("used", {}).get(kind)))
            meta = state.get("capacity_meta", {}).get(kind, {})
            try:
                age = (now - datetime.fromisoformat(meta.get("at", ""))).total_seconds()
            except ValueError:
                age = -1
            # A capacity observed before a refill or settings edit says nothing
            # about this balance. Legacy entries without evidence are ignored.
            if (0 <= age <= RESOURCE_OBSERVATION_SECONDS
                    and meta.get("revision") == observed["revision"]
                    and meta.get("settings") == settings):
                result = min(result, _number(state.get("capacity", {}).get(kind)))
            return result

        if task == "Arena":
            if burnout and amount < 5:
                return 0
            return min(amount, remaining("arena"))

        from tasks.dungeon.burnout import ALTAR_STAMINA_COST, HUNT_STAMINA_COST

        domain = settings.get("Domain", "Hunt")
        if domain == "SpiritAltar":
            cost = ALTAR_STAMINA_COST.get(settings.get("AltarGrade", "Hell"), 0)
        elif domain in ("Episode4", "Saint37"):
            cost = 20 if domain == "Episode4" else 8
        else:
            cost = HUNT_STAMINA_COST.get(settings.get("HuntGrade", "Hell"), 0)
        if not cost or (burnout and amount < 80):
            return 0
        fast = settings.get("FastCombat", True) and domain != "Saint37"
        owned_first = burnout or settings.get("RepeatCombatPrioritizeStamina", True)
        leaf = coordinator.observation("leif")
        leaves = leaf["value"] if leaf else 0
        spent = 0
        # Fixed daily batches use fast combat first; burnout starts whole repeat
        # units first. Both allocate from one shared stamina balance.
        for kind in (("repeat", "fast") if burnout else ("fast", "repeat")):
            if kind == "fast":
                count = min(remaining(kind), amount // cost) if fast else 0
                amount -= count * cost
                spent += count * cost
            else:
                count = remaining(kind)
                owned = min(count, amount // 80) if owned_first else 0
                paid_leaves = min(max(0, count - owned), leaves) if not burnout else 0
                amount -= owned * 80
                leaves -= paid_leaves
                spent += (owned + paid_leaves) * 80
        return spent


def acknowledge_daily_review(config):
    """A complete current observation releases review waits, never reservations."""
    if not daily_priority_enabled(config) or _plan(config) is None:
        return
    mission = bind_task_config(config, task="MissionReward")
    root = _budget_record(mission)
    if not isinstance(root, dict) or root.get("version") != 1:
        return
    bucket = root.get("contexts", {}).get(_key(_context(config)))
    if bucket is None:
        return
    changed = False
    for state in bucket.get("executors", {}).values():
        if state.get("awaiting_review"):
            state["awaiting_review"] = False
            changed = True
    if changed:
        mission.set_json("MissionReward", "DailyBudget", root)
