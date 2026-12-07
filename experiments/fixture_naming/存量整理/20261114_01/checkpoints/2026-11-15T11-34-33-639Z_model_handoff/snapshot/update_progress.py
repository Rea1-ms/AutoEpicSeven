"""Reconcile current file counts; keep draft, review, and final acceptance separate."""

import json
from datetime import datetime, timezone

from run_tools import RUN, digest, latest_proposal, read


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


by_batch = []
missing = []
current_files = []
for batch in sorted((RUN / "batches").glob("batch_*")):
    samples = read(batch / "manifest.json")["samples"]
    drafts = []
    for sample in samples:
        sid = sample["sample_id"]
        proposal = latest_proposal(batch / "workers" / sid)
        if proposal.is_file():
            drafts.append(sid)
            current_files.append({"sample_id": sid, "proposal": proposal.relative_to(RUN).as_posix(), "sha256": digest(proposal)})
        else:
            missing.append(sid)
    by_batch.append({"batch_id": batch.name, "input_count": len(samples), "author_draft_count": len(drafts), "unassigned_count": len(samples) - len(drafts), "batch_spot_check_complete": False})

now = datetime.now(timezone.utc).isoformat()
control_path = RUN / "run_control.json"
control = read(control_path) if control_path.exists() else {}
counts = {"unique_content_count": sum(b["input_count"] for b in by_batch), "author_drafts": len(current_files), "unassigned": len(missing), "fully_accepted": 0}
observed = {}
for batch in sorted((RUN / "batches").glob("batch_*")):
    observed[f"{batch.name}_author_proposals"] = len(list(batch.glob("workers/*/proposal.json")))
    observed[f"{batch.name}_revision_proposals"] = len(list(batch.glob("workers/*/revision_[0-9][0-9].json")))
    observed[f"{batch.name}_review_records"] = len([p for p in batch.glob("reviews/*.json") if "summary" not in p.name])
status = {
    "updated_at_utc": now,
    "counts": counts,
    "by_batch": by_batch,
    "missing_sample_ids": missing,
    "current_versions": current_files,
    "observed_files": observed,
    "final_acceptance_note": "无完整批末十人抽查及最终整合记录；旧互审意见保留，但不当成最终验收。",
    "original_proposals_recovered": [f"fixture_{i:04d}" for i in range(251, 256)],
    "active_strategy": {
        "max_active_worker_turns": control.get("max_active_worker_turns", 1),
        "model": "gpt-6.1-sol", "reasoning_effort": "medium",
        "review_must_bind_sha256": True, "write_new_only": True,
        "active_lanes": control.get("active_lanes", []),
    },
}
save(RUN / "continuation_status.json", status)
for name in ("lane_progress.json", "dispatch_log.json"):
    data = read(RUN / name)
    data["observed_files"] = observed
    data["recorded_at_utc"] = now
    data["quality_state"] = "legacy_reviews_under_reconciliation_no_final_batch_acceptance"
    data["last_observation"] = f"实际文件计数：{counts['author_drafts']}张有作者稿，{counts['unassigned']}张尚无作者稿。待补完整批次和批末独立抽查；以 continuation_status.json 为当前对账依据。"
    if "steady_run" in data:
        data["steady_run"]["phase"] = "repair_legacy_review_evidence_then_fill_missing_ids"
        data["steady_run"]["active_turns"] = control.get("max_active_worker_turns", 1)
        data["steady_run"]["next_queue"] = control.get("active_lanes", [])
    save(RUN / name, data)
for batch_name in ("batch_04", "batch_05"):
    summary_path = RUN / "batches" / batch_name / "reviews" / f"{batch_name}_review_summary.json"
    summary = read(summary_path)
    summary["legacy_reported_status"] = summary.get("legacy_reported_status", summary.get("status"))
    summary["status"] = "legacy_review_report_requires_reconciliation_and_batch_spot_check"
    summary["not_final_acceptance"] = True
    save(summary_path, summary)
print(json.dumps(counts))
