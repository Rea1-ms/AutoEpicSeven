"""Bind each completed review to the selected image and draft before exporting."""

import sys

from astra_review import ROOT, digest, read, save

AUDIT = ROOT / "acceptance_v3"


def ref(path):
    return {"path": path.relative_to(ROOT).as_posix(), "sha256": digest(path)}


def freeze(phase):
    initial = phase == "expanded"
    previous = (
        ROOT / "acceptance_v2/approved_versions.json"
        if initial
        else AUDIT / (phase + "_index.json")
    )
    original = read(previous)
    records = {r["sample_id"]: r for r in original["records"]}
    directory = AUDIT / phase
    plan = read(directory / "plan.json")
    source = ROOT / "final_mapping_v2.json" if initial else previous
    assert plan["mapping_sha256"] == digest(source)
    selected = [s for g in plan["groups"] for s in g]
    assert len(selected) == len(set(selected)) == (136 if initial else 30)
    changed = []
    sessions = set()
    evidence = []
    for group in plan["groups"]:
        folder = directory / (group[0] + "_" + group[-1])
        review = folder / "review.json"
        observation = folder / "observation.json"
        rr = read(review)
        observation = folder / rr.get("observation_file", "observation.json")
        assert rr["observation_sha256"] == digest(observation)
        assert rr["reviewer_session"] == read(observation)["reviewer_session"]
        assert rr["reviewer_session"] not in sessions
        sessions.add(rr["reviewer_session"])
        assert [r["id"] for r in rr["rows"]] == group
        evidence.append(ref(review))
        for finding in rr["rows"]:
            sid = finding["id"]
            record = records[sid]
            assert rr["bindings"][sid] == {
                "image": record["source_image_sha256"],
                "draft": record["current_draft_sha256"],
            }
            if finding["verdict"] == "pass":
                continue
            folder = AUDIT / (phase + "_decisions") / sid
            initial_folder = folder
            for attempt in (2, 3):
                candidate = initial_folder / f"attempt_{attempt}"
                if (candidate / "decision.json").exists():
                    rejected = read(folder / "peer_review.json")
                    assert rejected["decision"] == "revise"
                    evidence.append(ref(folder / "peer_review.json"))
                    folder = candidate
            decision = read(folder / "decision.json")
            assert decision["review_sha256"] == digest(review)
            assert decision["source_image_sha256"] == record["source_image_sha256"]
            assert decision["previous_draft_sha256"] == record["current_draft_sha256"]
            evidence.append(ref(folder / "decision.json"))
            if decision["finding"]["verdict"] == "pass":
                continue
            draft = folder / "revision.json"
            peer = folder / "peer_review.json"
            obs = folder / "peer_observation.json"
            verified = read(peer)
            assert verified["decision"] == "accept", (sid, verified.get("evidence"))
            assert verified["reviewed_proposal_sha256"] == digest(draft)
            assert verified["source_image_sha256"] == record["source_image_sha256"]
            assert verified["observation_sha256"] == digest(obs)
            assert verified["reviewer_session"] != decision["session"]
            record.update(
                current_draft_path=ref(draft)["path"],
                current_draft_sha256=digest(draft),
                review_path=ref(peer)["path"],
                review_sha256=digest(peer),
                observation_path=ref(obs)["path"],
                observation_sha256=digest(obs),
                reviewer=verified["reviewer_session"],
                status="accepted",
            )
            changed.append(sid)
    acceptance = {
        k: v for k, v in original.items() if k in ("version", "scope", "rounds")
    }
    acceptance.update(
        version=3,
        scope="以复核通过的版本导出；本轮覆盖及退修记录见各轮复核清单。",
        records=list(records.values()),
        previous=ref(previous),
    )
    acceptance["rounds"] = list(original.get("rounds", [])) + [
        {
            "phase": phase,
            "plan": ref(directory / "plan.json"),
            "samples": len(selected),
            "changed": changed,
            "evidence": evidence,
        }
    ]
    if initial or changed:
        if initial:
            following = "spot"
        else:
            rounds = [r for r in acceptance["rounds"] if r["phase"].startswith("spot")]
            disputed = {sid for sid in changed if len(rounds) >= 3 and all(sid in r["changed"] for r in rounds[-3:])}
            if disputed:
                raise ValueError(f"Repeated spot-check corrections require adjudication: {sorted(disputed)}")
            following = "spot" + str(int(phase[4:] or "1") + 1)
        destination = AUDIT / (following + "_index.json")
        acceptance.update(
            batch_acceptance_status="pending",
            pending_batches=["batch_04", "batch_06", "batch_13"],
        )
    else:
        destination = AUDIT / "approved_versions.json"
        acceptance.update(batch_acceptance_status="accepted", pending_batches=[])
    save(destination, acceptance)
    print(destination.name, len(selected), changed, flush=True)


if __name__ == "__main__":
    freeze(sys.argv[1])
