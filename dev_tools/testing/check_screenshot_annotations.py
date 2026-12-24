"""Check screenshot records and require reviewed coverage of every replay image."""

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
            raise ValueError(f"{catalog.parent.name}/{row.get('id')} ({row.get('image')}): {message}")

    for key, pattern in IDENTIFIERS.items():
        value = row.get(key)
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
    status = row.get("review_status")
    require(status is not None, "missing review status")
    require(status in STATUSES, "unknown review status")
    if status != "reviewed":
        require(isinstance(row.get("review_note"), str) and row["review_note"].strip(), "missing review note")
    return path


def replay_images(fixtures: Path) -> dict[str, str]:
    """Read both manifest formats before CI installs the game dependencies."""
    fixtures = fixtures.resolve()
    root = fixtures.parent.parent
    images = {}
    for manifest in sorted(fixtures.glob("*/manifest.json")):
        data = json.loads(manifest.read_text(encoding="utf-8"))
        if data.get("version") != 1:
            raise ValueError(f"{manifest}: unsupported manifest version")
        if "samples" in data and "fixtures" not in data:
            # Equipment reroll paths are relative to their own manifest.
            base = manifest.parent
            rows = data["samples"]
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"{manifest}: expected a nonempty samples list")
        elif "fixtures" in data and "samples" not in data:
            base = root
            if not isinstance(data["fixtures"], dict) or not data["fixtures"]:
                raise ValueError(f"{manifest}: expected a nonempty fixtures mapping")
            rows = data["fixtures"].values()
        else:
            raise ValueError(f"{manifest}: expected either fixtures or samples")
        for row in rows:
            path = (base / row["path"]).resolve()
            if (not path.is_relative_to(manifest.parent) or path.suffix != ".png"
                    or path.relative_to(base).as_posix() != row["path"]):
                raise ValueError(f"{manifest}: invalid replay path: {row['path']}")
            image = path.relative_to(root).as_posix()
            if image in images:
                raise ValueError(f"duplicate replay path: {image}")
            if "sha256" not in row:
                raise ValueError(f"missing manifest hash: {image}")
            images[image] = row["sha256"]
    return images


def check(fixtures: Path) -> Counter:
    fixtures = fixtures.resolve()
    root = fixtures.parent.parent
    replays = replay_images(fixtures)
    seen = {key: set() for key in IDENTIFIERS}
    counts = Counter()
    indexed = {}
    errors = []
    for catalog in sorted(fixtures.glob("*/annotations.json")):
        records = json.loads(catalog.read_text(encoding="utf-8"))
        if not isinstance(records, list) or not records:
            raise ValueError(f"{catalog}: expected a nonempty list")
        for row in records:
            path = validate_record(row, catalog, root, seen)
            image = path.relative_to(root).as_posix()
            if image in indexed:
                raise ValueError(f"multiple annotations for {image}")
            indexed[image] = row
            counts[row["review_status"]] += 1
            if row["review_status"] != "reviewed":
                errors.append(f"not reviewed ({row['review_status']}): {image}")

            # Some legacy replays keep separate paths for identical frames.
            # Never open arbitrary historical sources or infer aliases from hashes alone.
            for alias in row.get("source_aliases", []):
                if alias not in replays or not (root / alias).is_relative_to(catalog.parent):
                    continue
                if alias in indexed:
                    raise ValueError(f"multiple annotations for {alias}")
                indexed[alias] = row

    for image, digest in replays.items():
        row = indexed.get(image)
        if row is None:
            errors.append(f"missing replay annotation: {image}")
            continue
        if row["image"] != image:
            path = root / image
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != row["sha256"]:
                errors.append(f"replay alias missing or content differs: {image}")
        if digest != row["sha256"]:
            errors.append(f"manifest hash mismatch: {image}")
    for path in sorted(fixtures.rglob("*.png")):
        image = path.relative_to(root).as_posix()
        if image not in replays and image not in indexed:
            errors.append(f"unreferenced catalog image: {image}")
    if errors:
        raise ValueError("\n".join(errors))
    if not counts:
        raise ValueError("no annotations found")
    return counts


if __name__ == "__main__":
    try:
        statuses = check(FIXTURES)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        sys.exit(f"Invalid screenshot catalog: {exc}")
    print(f"{sum(statuses.values())} annotations checked: {dict(sorted(statuses.items()))}; "
          "all replay screenshots covered")
