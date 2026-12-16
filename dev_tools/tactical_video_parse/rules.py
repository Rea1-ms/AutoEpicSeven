"""Data contract independent of the device runner."""

import json
import re
import unicodedata
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path

DEFAULT = Path(__file__).with_name("skill_scope_catalog.json")
GROUP = {"all_enemies": "enemy", "all_allies": "ally", "all_units": "enemy"}
SINGLE = {"single_ally": "ally", "single_enemy": "enemy"}
POSITIONS = ("upper", "lower", "front", "back")


@dataclass(frozen=True)
class Rule:
    actor: str
    names: list[str]
    form: str
    skill: int
    target_scope: str
    titles: list[str]


def load_rules(path=DEFAULT):
    rules = []
    keys = set()
    for row in json.loads(Path(path).read_text(encoding="utf-8-sig")):
        rule = Rule(**row)
        key = rule.actor, rule.form, rule.skill
        if (
            key in keys
            or rule.target_scope not in {*GROUP, *SINGLE, "self"}
            or rule.skill not in (1, 2, 3)
            or not isinstance(rule.names, list)
            or not isinstance(rule.titles, list)
            or not rule.names
            or not rule.titles
            or not all(
                clean(x) for x in (rule.actor, rule.form, *rule.names, *rule.titles)
            )
        ):
            raise ValueError(f"Invalid or duplicate rule: {key}")
        rules.append(rule)
        keys.add(key)
    return rules


def clean(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).lower())


def similarity(text, aliases):
    return max(SequenceMatcher(None, clean(text), clean(x)).ratio() for x in aliases)


def identify(rules, current, name, title):
    """Demand both a readable action and matching identity. Ties are unsafe."""
    # Reject a different known banner actor even when skill titles overlap.
    banner_actors = {
        r.actor for r in rules if clean(name) in {clean(x) for x in r.names}
    }
    candidates = []
    for rule in rules:
        if banner_actors and rule.actor not in banner_actors:
            continue
        pre = similarity(current, rule.names)
        head = similarity(name, rule.names)
        action = similarity(title, rule.titles)
        if len(clean(current)) >= 2 and pre < 0.4:
            continue
        if max(head, pre) < 0.55 or action < 0.56:
            continue
        score = 0.48 * max(head, pre) + 0.52 * action
        candidates.append((score, rule))
    candidates.sort(key=lambda item: item[0], reverse=True)
    if (
        not candidates
        or candidates[0][0] < 0.72
        or (len(candidates) > 1 and candidates[0][0] - candidates[1][0] < 0.08)
    ):
        return None
    return candidates[0]


def resolve(rule, tap=None):
    """A policy for legal clicks is distinct from an observed selection."""
    scope = rule.target_scope
    observed = None
    if scope == "self":
        resolution, target = "self_implicit", rule.actor
    elif scope in GROUP:
        side = GROUP[scope]
        resolution, target = "aoe_any_" + side, "any_" + side
    elif tap in {SINGLE[scope] + "_" + p for p in POSITIONS}:
        resolution = "explicit_single"
        observed = target = tap
    else:
        resolution, target = "unresolved_single", "unknown"
    return {
        "target_scope": scope,
        "target_resolution": resolution,
        "target": target,
        "observed_tap_target": observed,
    }
