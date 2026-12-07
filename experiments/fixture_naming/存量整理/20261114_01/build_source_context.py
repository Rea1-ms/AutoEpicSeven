"""Preserve source registrations without exposing them to blinded image workers."""

import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from run_tools import RUN, read, write_new


def main():
    root = RUN.parents[3]
    registrations = defaultdict(list)
    manifests = sorted((root / "tests" / "fixtures").rglob("manifest.json"))
    for path in manifests:
        data = read(path)
        entries = data.get("fixtures")
        if isinstance(entries, dict):
            pairs = entries.items()
            relative_to = root
        else:
            pairs = ((item["id"], item) for item in data.get("samples", []))
            relative_to = path.parent
        for stable_id, item in pairs:
            resolved = (relative_to / item["path"]).resolve()
            registrations[str(resolved).casefold()].append({
                "manifest": path.relative_to(root).as_posix(),
                "fixture_id": stable_id,
                "original_entry": item,
            })

    rows, sizes, errors = [], Counter(), []
    for sample in read(RUN / "source_manifest.json")["unique_samples"]:
        source = Path(sample["canonical_path"])
        with Image.open(source) as image:
            width, height = image.size
            image_format = image.format
        sizes[f"{width}x{height}"] += 1
        contexts = []
        for alias in sample["source_aliases"]:
            path = Path(alias)
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            if digest != sample["sha256"]:
                errors.append({"sample_id": sample["sample_id"], "path": alias})
            contexts.append({
                "source_path": alias,
                "registrations": registrations.get(str(path.resolve()).casefold(), []),
                "sha256_verified": digest == sample["sha256"],
            })
        rows.append({
            "sample_id": sample["sample_id"],
            "sha256": sample["sha256"],
            "width": width,
            "height": height,
            "format": image_format,
            "source_contexts": contexts,
            "capture_type_from_image": None,
            "privacy_review": "pending",
        })

    report = {
        "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
        "scope": "Source metadata only; no inferred game state or content approval.",
        "manifest_count": len(manifests),
        "unique_content_count": len(rows),
        "source_path_count": sum(len(row["source_contexts"]) for row in rows),
        "registered_source_paths": sum(bool(c["registrations"]) for row in rows for c in row["source_contexts"]),
        "image_sizes": dict(sizes),
        "source_errors": errors,
        "samples": rows,
    }
    write_new(RUN / "source_context_v1.json", report)
    print(json.dumps({k: v for k, v in report.items() if k != "samples"}))


if __name__ == "__main__":
    main()
