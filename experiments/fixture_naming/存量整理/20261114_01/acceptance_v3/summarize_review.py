"""Verify the complete post-commit audit and list the reviewer's findings."""

import argparse
import subprocess
from collections import Counter
from hashlib import sha256

from astra_review import MODEL, ROOT, digest, read


def summarize(commit, adjudicated=False):
    revision = subprocess.check_output(
        ["git", "rev-parse", "--verify", commit + "^{commit}"], cwd=ROOT, text=True
    ).strip()
    folder = ROOT / "astra_full_review" / revision[:12]
    plan = read(folder / "plan.json")
    mapping = ROOT / "final_mapping_v3.json"
    prefix = subprocess.check_output(
        ["git", "-c", "core.quotepath=false", "rev-parse", "--show-prefix"],
        cwd=ROOT, encoding="utf-8",
    ).strip()
    committed = subprocess.check_output(["git", "show", f"{revision}:{prefix}{mapping.name}"], cwd=ROOT)
    assert digest(mapping) == sha256(committed).hexdigest() == plan["mapping_sha256"]
    records = {r["sample_id"]: r for r in read(mapping)["records"]}
    groups = plan["groups"]
    assert len(groups) == 159 and all(len(g) == 4 for g in groups)
    assert [sid for group in groups for sid in group] == [
        f"fixture_{i:04d}" for i in range(1, 637)
    ] == sorted(records)
    sessions = set()
    flags = []
    counts = Counter()
    decisions = {"confirmed": [], "uncertain": [], "retain": []}
    peer_sessions = set()
    for group in groups:
        directory = folder / (group[0] + "_" + group[-1])
        review = read(directory / "review.json")
        observation = directory / review["observation_file"]
        obs = read(observation)
        assert review["model"] == obs["model"] == plan["model"] == MODEL
        assert digest(observation) == review["observation_sha256"]
        thread = review["reviewer_session"]
        assert thread == obs["reviewer_session"] and thread and thread not in sessions
        sessions.add(thread)
        assert [r["id"] for r in review["rows"]] == [r["id"] for r in obs["rows"]] == group
        flagged = [r["id"] for r in review["rows"] if r["verdict"] == "revise"]
        if adjudicated and flagged:
            peer = read(directory / "adjudication.json")
            assert peer["model"] == MODEL and peer["review_sha256"] == digest(directory / "review.json")
            assert peer["session"] and peer["session"] not in peer_sessions
            peer_sessions.add(peer["session"])
            assert [row["id"] for row in peer["rows"]] == flagged
            for row in peer["rows"]:
                assert row["evidence"].strip()
                decisions[row["decision"]].append(f'- {row["id"]}　{row["evidence"]}')
        for finding, seen in zip(review["rows"], obs["rows"]):
            sid = finding["id"]
            r = records[sid]
            img = digest(ROOT / "inputs" / (sid + ".png"))
            draft = digest(ROOT / r["current_draft_path"])
            assert img == obs["images"][sid] == r["source_image_sha256"]
            assert draft == r["current_draft_sha256"]
            assert review["bindings"][sid] == {"image": img, "draft": draft}
            assert seen["observation"].strip() and finding["evidence"].strip()
            assert finding["verdict"] in ("revise", "pass")
            counts[finding["verdict"]] += 1
            if finding["verdict"] == "revise":
                flags.append(f'- {sid}（{r["batch_id"]}）　{finding["evidence"]}')
    summary = [
        "# 截图标注全量复核", "",
        f"审阅版本 {revision}。指定模型 {MODEL} 在 {len(sessions)} 个独立会话中逐图观察并对照了 636 张原图。",
        f"其中 {counts['pass']} 张通过，{len(flags)} 张被标记为待核。下列为模型初审意见。",
        "", *flags,
    ]
    if adjudicated:
        assert not (peer_sessions & sessions) and sum(map(len, decisions.values())) == len(flags)
        summary = summary[:3] + [
            f"初审通过 {counts['pass']} 张，标出 {len(flags)} 张。另开 {len(peer_sessions)} 个会话对照原图和原稿，逐项复核这些疑点。",
            "以下按截图计数。同一张可有多处意见。“确认需要修订”包括两次审阅都认可的事实更正和命名改进。第三版标注保留提交时的原稿。",
        ]
        for key, heading in [("confirmed", "确认需要修订"), ("uncertain", "仍待确认"), ("retain", "保留原稿")]:
            summary.extend(["", f"## {heading}（{len(decisions[key])} 张）", "", *decisions[key]])
        print({key: len(rows) for key, rows in decisions.items()})
    (folder / "复核结果.md").write_bytes(("\n".join(summary).rstrip() + "\n").encode())
    print(counts)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("commit")
    parser.add_argument("--adjudicated", action="store_true")
    args = parser.parse_args()
    summarize(args.commit, args.adjudicated)
