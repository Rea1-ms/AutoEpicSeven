"""Export or verify the December 2026 fixture delivery from its approved versions."""

import argparse
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APPROVAL_INDEX = "acceptance_v2/approved_versions.json"
OUTPUT = "final_deliverables_v2"
MAPPING = "final_mapping_v2.json"
PREVIOUS = "final_mapping_v1.json"
SAMPLE_IDS = {f"fixture_{number:04d}" for number in range(1, 637)}
NAME = re.compile(r"[a-z0-9]+(?:_[a-z0-9]+)*_(?P<variant>[0-9]{2})\.png")
CONTENT = ("description_zh", "visible_facts", "uncertain", "confidence")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def json_bytes(obj):
    return (json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def file_digest(path):
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def run_path(value):
    path = Path(value)
    require(not path.is_absolute() and not path.drive, f"Expected run-relative path: {value}")
    resolved = (ROOT / path).resolve()
    require(resolved.is_relative_to(ROOT), f"Path outside the run: {value}")
    return resolved


def index(records, label):
    by_id = {r["sample_id"]: r for r in records}
    require(len(records) == len(by_id) and by_id.keys() == SAMPLE_IDS,
            f"{label}: expected exactly 636 unique IDs from 0001 to 0636")
    return by_id


def checked_bytes(path, expected):
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == expected.lower(), f"Digest mismatch: {path}")
    return data


def check_review(data, approval):
    sid = approval["sample_id"]
    digest = approval["current_draft_sha256"].lower()
    path = Path(approval["review_path"])
    if path.suffix == ".md":
        # This historical review mentions both the superseded proposal and the
        # accepted revision. Only its explicitly labelled revision is binding.
        lines = data.decode("utf-8").splitlines()
        target = f"复核版本：{approval['current_draft_path']}，SHA-256：{digest}。"
        require(sid == "fixture_0287" and path.name == "fixture_0287_new_independent_revision_review_20261127.md"
                and target in lines and any(line.startswith("结论：同意该版本。") for line in lines),
                f"{sid}: missing explicit acceptance of the selected historical revision")
        return

    review = json.loads(data.decode("utf-8"))

    def values(*fields):
        return {str(review[key]).strip().lower() for key in fields if key in review}

    require(values("sample_id", "fixture_id", "fixture") == {sid}, f"{sid}: review identifies another sample")
    require(values("source_image_sha256", "source_sha256", "image_sha256") == {approval["source_image_sha256"].lower()},
            f"{sid}: review identifies another source image")
    targets = values("reviewed_proposal_sha256", "reviewed_revision_sha256", "reviewed_draft_sha256",
                     "revision_sha256", "revision_proposal_sha256", "proposal_sha256", "current_draft_sha256")
    require(targets == {digest}, f"{sid}: review does not target the selected draft")
    decisions = values("decision", "verdict", "result", "review_result", "verdict_zh")
    accepted = {"accept", "accepted", "pass", "passed", "accept_content", "通过"}
    require(decisions and decisions <= accepted and not review.get("needs_revision"),
            f"{sid}: review lacks an unambiguous acceptance decision")
    accepted_statuses = accepted | {
        "review_passed", "peer_review_pass", "内容可接受，待批次验收", "内容复核通过",
        "内容互审通过，待批次验收", "互审内容通过，待批次抽查与最终验收", "独立互审通过",
    }
    require(values("status") <= accepted_statuses, f"{sid}: review status conflicts with acceptance")
    observations = values("observation_sha256", "independent_observation_sha256")
    if observations and "observation_sha256" in approval:
        require(observations == {approval["observation_sha256"].lower()}, f"{sid}: review cites another observation")


def checked_draft(approval, image_hash, batch_id):
    sid = approval["sample_id"]
    require(approval.get("status") == "accepted" and approval.get("batch_id") == batch_id,
            f"{sid}: expected an explicitly accepted version for {batch_id}")
    observation_fields = {"observation_path", "observation_sha256"} & approval.keys()
    if observation_fields:
        require(len(observation_fields) == 2, f"{sid}: incomplete observation binding")
        checked_bytes(run_path(approval["observation_path"]), approval["observation_sha256"])
    path = run_path(approval["current_draft_path"])
    data = checked_bytes(path, approval["current_draft_sha256"])
    require(b"\r" not in data and data.endswith(b"\n") and not data.endswith(b"\n\n"),
            f"{sid}: expected LF and a single final newline in {path}")
    draft = json.loads(data.decode("utf-8"))
    require(draft["sample_id"] == sid, f"{sid}: draft identifies a different sample")
    require(draft.get("source_image_sha256", image_hash).lower() == image_hash,
            f"{sid}: draft identifies a different image")
    require(set(CONTENT) <= draft.keys() and NAME.fullmatch(draft["proposed_name"]),
            f"{sid}: missing annotation fields or invalid filename")
    review = checked_bytes(run_path(approval["review_path"]), approval["review_sha256"])
    check_review(review, approval)
    return draft


def assign_names(previous, drafts):
    # Preserve previously assigned variants for all unchanged names before taking
    # any names for amended drafts, even if the amended sample has an earlier ID.
    assigned = {
        sid: row["final_assigned_name"] for sid, row in previous.items()
        if drafts[sid]["proposed_name"] == row["proposed_name"]
    }
    used = set(assigned.values())
    require(len(used) == len(assigned) and all(NAME.fullmatch(name) for name in used),
            "Invalid or duplicate filename in the previous delivery")
    for sid in sorted(SAMPLE_IDS - assigned.keys()):
        name = drafts[sid]["proposed_name"]
        if name in used:
            stem = name.rsplit("_", 1)[0]
            name = next((f"{stem}_{n:02d}.png" for n in range(1, 100)
                         if f"{stem}_{n:02d}.png" not in used), None)
            require(name, f"{sid}: no available variant number for {stem}")
        assigned[sid] = name
        used.add(name)
    return assigned


def build_plan():
    manifest = json.loads((ROOT / "source_manifest.json").read_bytes())
    previous = index(json.loads((ROOT / PREVIOUS).read_bytes())["records"], "prior mapping")
    source = index(manifest["unique_samples"], "source manifest")
    approval_bytes = (ROOT / APPROVAL_INDEX).read_bytes()
    approvals = json.loads(approval_bytes)
    approved = index(approvals["records"], "approved versions")
    image_hashes = set()
    aliases = set()
    drafts = {}
    for sid in sorted(SAMPLE_IDS):
        sample, old, current = source[sid], previous[sid], approved[sid]
        digest = sample["sha256"].lower()
        require(old["source_image_sha256"].lower() == digest == current["source_image_sha256"].lower(),
                f"{sid}: image digest disagreement between indexes")
        require(old["source_aliases"] == sample["source_aliases"]
                and sample["canonical_path"] in sample["source_aliases"],
                f"{sid}: source aliases disagree")
        require(digest not in image_hashes, f"{sid}: duplicate image content")
        image_hashes.add(digest)
        for name in sample["source_aliases"]:
            path = Path(name)
            require(path not in aliases and file_digest(path) == digest,
                    f"{sid}: duplicate alias or source file digest mismatch at {path}")
            aliases.add(path)
        drafts[sid] = checked_draft(current, digest, old["batch_id"])
    require(len(aliases) == manifest["path_file_count"] == 685, "Expected 685 source paths")
    names = assign_names(previous, drafts)
    records, images, annotations = [], {}, {}
    for sid in sorted(SAMPLE_IDS):
        draft, current, old = drafts[sid], approved[sid], previous[sid]
        name = names[sid]
        binding = {key: current[key] for key in (
            "current_draft_path", "current_draft_sha256", "review_path", "review_sha256",
            "observation_path", "observation_sha256",
        ) if key in current}
        record = {
            **old, **binding, "proposed_name": draft["proposed_name"], "final_assigned_name": name,
            "variant_adjusted": name != draft["proposed_name"], "format_ok": True,
            "current_version_accepted": True,
        }
        records.append(record)
        images[name] = (Path(source[sid]["canonical_path"]), record["source_image_sha256"])
        annotations[name[:-4] + ".json"] = json_bytes({
            "sample_id": sid, "batch_id": record["batch_id"], "proposed_name": draft["proposed_name"],
            "final_assigned_name": name, "variant_adjusted": record["variant_adjusted"],
            **{field: draft[field] for field in CONTENT},
            "source_image_sha256": record["source_image_sha256"], "source_aliases": record["source_aliases"],
            **binding,
        })
    mapping = {
        "version": approvals["version"], "unique_content_count": len(records), "source_path_count": len(aliases),
        "approved_versions_path": APPROVAL_INDEX,
        "approved_versions_sha256": hashlib.sha256(approval_bytes).hexdigest(),
        "deliverables_directory": OUTPUT, "records": records, "verified_accepted_count": len(records),
        "batch_acceptance_status": approvals["batch_acceptance_status"],
        "pending_batches": approvals["pending_batches"],
    }
    if approvals.get("approved_at_utc"):
        mapping["generated_at_utc"] = approvals["approved_at_utc"]
    return images, annotations, json_bytes(mapping)


def verify_directory(directory, images, annotations):
    entries = {entry.name for entry in directory.iterdir()}
    expected = images.keys() | annotations.keys()
    require(entries == expected, f"{directory}: missing {sorted(expected - entries)}, "
                                 f"unexpected {sorted(entries - expected)}")
    for name, (_, digest) in images.items():
        require(file_digest(directory / name) == digest, f"Delivered image mismatch: {name}")
    for name, data in annotations.items():
        require((directory / name).read_bytes() == data, f"Delivered annotation mismatch: {name}")


def deliver(export):
    images, annotations, mapping = build_plan()
    directory, mapping_path = ROOT / OUTPUT, ROOT / MAPPING
    if mapping_path.exists():
        require(mapping_path.read_bytes() == mapping, f"Mapping mismatch: {mapping_path}")
    if directory.exists() or not export:
        verify_directory(directory, images, annotations)
    else:
        # Stage and verify a full independent copy on the same volume, then publish
        # with a Windows no-clobber rename. A failed copy leaves no partial release.
        stage = Path(tempfile.mkdtemp(prefix=".fixture-export-", dir=ROOT))
        for name, (path, _) in images.items():
            shutil.copyfile(path, stage / name)
        for name, data in annotations.items():
            (stage / name).write_bytes(data)
        verify_directory(stage, images, annotations)
        stage.rename(directory)
    if not mapping_path.exists() and export:
        with tempfile.NamedTemporaryFile(dir=ROOT, prefix=".fixture-map-", delete=False) as fh:
            fh.write(mapping)
        Path(fh.name).rename(mapping_path)
    require(mapping_path.read_bytes() == mapping, f"Mapping mismatch: {mapping_path}")
    print(f"Verified {len(images)} fixture pairs and 685 source files in {directory}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export", action="store_true", help="publish a missing version 2 delivery")
    parser.add_argument("--version", type=int, choices=(2, 3), default=2)
    try:
        options = parser.parse_args()
        if options.version == 3:
            APPROVAL_INDEX = "acceptance_v3/approved_versions.json"
            PREVIOUS = "final_mapping_v2.json"
            OUTPUT = "final_deliverables_v3"
            MAPPING = "final_mapping_v3.json"
        deliver(options.export)
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(str(error))
