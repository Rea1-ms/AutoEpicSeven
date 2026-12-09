"""Validate the screenshot annotations against repository-local images."""

import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"
STATUSES = {"reviewed", "needs_revision", "uncertain"}
IDENTIFIERS = {
    "id": r"fixture_[0-9]{4,}",
    "name": r"[a-z0-9]+(?:_[a-z0-9]+)+_[0-9]{2}\.png",
    "sha256": r"[0-9a-f]{64}",
}


def validate_record(row: dict, catalog: Path, root: Path, seen: dict) -> Path:
    def require(condition, message):
        if not condition:
            raise ValueError(f"{catalog.parent.name}/{row.get('id')}: {message}")

    for key, pattern in IDENTIFIERS.items():
        value = row[key]
        require(isinstance(value, str) and re.fullmatch(pattern, value), f"invalid {key}")
        require(value not in seen[key], f"duplicate {key}: {value}")
        seen[key].add(value)

    path = (root / row["image"]).resolve()
    require(
        path.is_relative_to(catalog.parent.resolve())
        and path.relative_to(root).as_posix() == row["image"]
        and path.suffix == ".png",
        "invalid image path",
    )
    require(path.is_file(), f"missing {row['image']}")
    require(hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], "image hash mismatch")
    for key in ("description_zh", "confidence"):
        require(isinstance(row[key], str) and row[key].strip(), f"missing {key}")
    for key in ("visible_facts", "uncertain"):
        require(isinstance(row[key], list) and all(isinstance(s, str) and s.strip() for s in row[key]),
                f"invalid {key}")
    require(row["visible_facts"], "no visible facts")
    status = row["review_status"]
    require(status in STATUSES, "unknown review status")
    if status != "reviewed":
        require(isinstance(row.get("review_note"), str) and row["review_note"].strip(), "missing review note")
    return path


def check(fixtures: Path) -> Counter:
    root = fixtures.resolve().parent.parent
    seen = {key: set() for key in IDENTIFIERS}
    counts = Counter()
    indexed = set()
    for catalog in sorted(fixtures.glob("*/annotations.json")):
        records = json.loads(catalog.read_text(encoding="utf-8"))
        if not isinstance(records, list) or not records:
            raise ValueError(f"{catalog}: expected a nonempty list")
        for row in records:
            indexed.add(validate_record(row, catalog, root, seen))
            counts[row["review_status"]] += 1
    if not counts:
        raise ValueError("no annotations found")
    for path in (fixtures / "reference" / "images").glob("*.png"):
        if path.resolve() not in indexed:
            raise ValueError(f"unreferenced catalog image: {path.name}")
    return counts


if __name__ == "__main__":
    try:
        statuses = check(FIXTURES)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(f"Invalid screenshot catalog: {exc}")
    print(f"{sum(statuses.values())} screenshots checked: {dict(sorted(statuses.items()))}")
