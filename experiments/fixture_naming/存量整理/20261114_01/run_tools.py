"""Inspect naming work without treating an unbound review as final approval."""

import argparse
import hashlib
import json
import re
import shutil
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

RUN = Path(__file__).resolve().parent
FIELDS = {"sample_id", "proposed_name", "description_zh", "visible_facts", "uncertain", "confidence"}


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def write_new(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        stream.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def latest_proposal(folder):
    revisions = sorted(folder.glob("revision_[0-9][0-9].json"))
    return revisions[-1] if revisions else folder / "proposal.json"


def checkpoint():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    target = RUN / "checkpoints" / stamp
    manifest = read(RUN / "source_manifest.json")
    samples = manifest["unique_samples"]
    batch_paths = {}
    for batch in sorted((RUN / "batches").glob("batch_*")):
        for item in read(batch / "manifest.json")["samples"]:
            batch_paths[item["sample_id"]] = batch
    # Capture exact bytes before any subsequent task can overwrite a draft.
    snapshots = []
    candidates = sorted((RUN / "batches").rglob("*.json"))
    candidates += [RUN / "lane_progress.json", RUN / "dispatch_log.json"]
    for path in candidates:
        relative = path.relative_to(RUN)
        backup = target / "snapshot" / relative
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, backup)
        snapshots.append({"path": relative.as_posix(), "sha256": digest(backup)})

    rows, conflicts, source_errors, parse_errors = [], defaultdict(list), [], []
    for sample in samples:
        sid = sample["sample_id"]
        batch = batch_paths[sid]
        folder = batch / "workers" / sid
        proposal = latest_proposal(folder)
        row = {"sample_id": sid, "batch_id": batch.name, "state": "unassigned"}
        for alias in sample["source_aliases"]:
            path = Path(alias)
            if not path.is_file() or digest(path) != sample["sha256"]:
                source_errors.append({"sample_id": sid, "path": alias})
        if proposal.exists():
            row["state"] = "draft_requires_verified_review"
            row["proposal"] = proposal.relative_to(RUN).as_posix()
            row["proposal_sha256"] = digest(proposal)
            try:
                data = read(proposal)
                row["proposed_name"] = data.get("proposed_name")
                row["schema_valid"] = (
                    FIELDS.issubset(data) and data["sample_id"] == sid
                    and re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+_[0-9]{2}\.png", data["proposed_name"]) is not None
                    and isinstance(data["visible_facts"], list)
                    and isinstance(data["uncertain"], list)
                )
                row["legacy_risk_phrases"] = sorted(set(re.findall(
                    r"区域编号|地图层数|普星神殿|滚动到另一组|可执行选项",
                    json.dumps([data.get("description_zh"), data.get("visible_facts")], ensure_ascii=False),
                )))
                conflicts[data["proposed_name"]].append(sid)
            except (ValueError, KeyError, TypeError) as exc:
                parse_errors.append({"path": str(proposal), "error": str(exc)})
                row["schema_valid"] = False
            records = []
            for review in sorted((batch / "reviews").glob("*.json")):
                if "summary" in review.name:
                    continue
                try:
                    item = read(review)
                except ValueError as exc:
                    parse_errors.append({"path": str(review), "error": str(exc)})
                    continue
                if str(item.get("sample_id", "")).removeprefix("fixture_") != sid[-4:]:
                    continue
                records.append({
                    "path": review.relative_to(RUN).as_posix(),
                    "decision": item.get("decision"),
                    "reviewer_agent": item.get("reviewer_agent", item.get("reviewer")),
                    "version_bound": item.get("reviewed_proposal_sha256") == row["proposal_sha256"],
                    "issues": item.get("issues", []),
                })
            row["reviews"] = records
            row["has_legacy_review"] = bool(records)
            # Approval needs recorded authorship and independent review, followed by
            # the batch-level random audit. This inventory deliberately grants none.
            row["batch_spot_check_complete"] = False
        rows.append(row)
    stats = Counter(item["state"] for item in rows)
    report = {
        "recorded_at_utc": stamp,
        "unique_content_count": len(samples),
        "source_path_count": sum(len(s["source_aliases"]) for s in samples),
        "draft_count": sum("proposal" in row for row in rows),
        "unassigned_count": stats["unassigned"],
        "fully_accepted_count": 0,
        "final_acceptance_note": "尚无完整批末独立抽查及最终整合记录；旧 accept 不直接等于验收完成。",
        "source_errors": source_errors,
        "parse_errors": parse_errors,
        "name_collisions_requiring_final_allocation": {k: v for k, v in conflicts.items() if len(v) > 1},
        "snapshots": snapshots,
        "samples": rows,
    }
    write_new(target / "audit.json", report)
    print(json.dumps({k: report[k] for k in (
        "draft_count", "unassigned_count", "fully_accepted_count", "source_errors", "parse_errors"
    )}, ensure_ascii=False))
    print(str(target / "audit.json"))


def prepare(numbers):
    samples = {s["sample_id"]: s for s in read(RUN / "source_manifest.json")["unique_samples"]}
    for number in numbers:
        sid = f"fixture_{int(number):04d}"
        sample = samples[sid]
        destination = RUN / "inputs" / (sid + sample["extension"])
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.exists():
            with destination.open("xb") as stream:
                stream.write(Path(sample["canonical_path"]).read_bytes())
        if digest(destination) != sample["sha256"]:
            raise ValueError(f"Input bytes changed: {sid}")
        print(destination)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["checkpoint", "prepare"])
    parser.add_argument("numbers", nargs="*")
    args = parser.parse_args()
    if args.action == "checkpoint":
        checkpoint()
    else:
        prepare(args.numbers)
