"""Resolve concrete findings before the batch is frozen again."""

import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor

from astra_review import FIELDS, MODEL, ROOT, STOP, digest, execute, parse, read, save

AUDIT = ROOT / "acceptance_v3"
BASE = ROOT / "final_mapping_v2.json"


def relative(path):
    return path.relative_to(ROOT).as_posix()


def decide(issue, report, record, source_index, phase, attempt=1):
    if STOP.is_set():
        return
    sid = issue["id"]
    folder = AUDIT / (phase + "_decisions") / sid
    if attempt > 1:
        folder = folder / f"attempt_{attempt}"
    decision = folder / "decision.json"
    image = ROOT / "inputs" / (sid + ".png")
    original = ROOT / record["current_draft_path"]
    draft = {k: read(original)[k] for k in (*FIELDS, "confidence")}
    if not decision.exists():
        prompt = (
            "你是独立判定此截图问题的复核者。只看附件原图及下列数据，不调用工具。"
            "请验证报告的疑点：如确有可证实的内容错误，输出 verdict=revise 并给出只修实错的完整新稿；"
            "原稿正确或仅同义、通用分类、合理的视觉高亮称呼则 verdict=pass，给出原图依据。"
            "不因审稿意见预设错误；小字不能确认时不能换另一个不确定的字。"
            "新稿以原语言和格式保留全部正确事实，保持已有业务/页面术语，文件名小写英文末尾两位序号和.png。"
            "只输出 JSON 对象，键为 id,verdict,evidence,annotation；annotation 在 revise 时为新稿六个字段，pass 时为 null。"
            "\n现稿："
            + json.dumps(draft, ensure_ascii=False)
            + "\n疑点："
            + json.dumps(issue, ensure_ascii=False)
        )
        thread, text = execute(None, [image], prompt)
        clean = re.sub(
            r"^" + chr(96) * 3 + r"(?:json)?\s*|\s*" + chr(96) * 3 + "$",
            "",
            text.strip(),
        )
        result = json.loads(clean)
        assert (
            result["id"] == sid
            and result.get("evidence")
            and result["verdict"] in ("pass", "revise")
        )
        if result["verdict"] == "revise":
            ann = result["annotation"]
            assert ann["sample_id"] == sid and all(
                k in ann for k in (*FIELDS, "confidence")
            )
            assert re.fullmatch(
                r"[a-z0-9]+(?:_[a-z0-9]+)*_\d{2}\.png", ann["proposed_name"]
            )
            assert (
                isinstance(ann["visible_facts"], list)
                and ann["visible_facts"]
                and isinstance(ann["uncertain"], list)
            )
        save(
            decision,
            {
                "source_image_sha256": digest(image),
                "previous_draft_sha256": digest(original),
                "review_path": relative(report),
                "review_sha256": digest(report),
                "model": MODEL,
                "session": thread,
                "finding": result,
            },
        )
    evidence = read(decision)
    assert evidence["previous_draft_sha256"] == digest(original)
    result = evidence["finding"]
    if result["verdict"] == "pass":
        print(sid, "retained", flush=True)
        return
    revised = folder / "revision.json"
    ann = {k: result["annotation"][k] for k in (*FIELDS, "confidence")}
    save(
        revised,
        {
            **ann,
            "source_image_sha256": digest(image),
            "original_draft_sha256": digest(original),
            "author_session": evidence["session"],
            "decision_path": relative(decision),
        },
    )
    # A fresh reviewer first sees the neutral image alone, then the proposed revision.
    observation = folder / "peer_observation.json"
    if not observation.exists():
        thread, text = execute(
            None,
            [image],
            "仅看原图，无工具。用中文记录页面、关键物品或文字及可见状态和读不清的内容。",
        )
        assert len(text.strip()) > 10 and thread != evidence["session"]
        save(
            observation,
            {
                "sample_id": sid,
                "source_image_sha256": digest(image),
                "session": thread,
                "observation": text,
            },
        )
    verified = folder / "peer_review.json"
    if not verified.exists():
        th = read(observation)["session"]
        prompt = (
            "现在按刚观察的原图核对这份修订稿及所修的疑点。给出纯JSON数组，仅一项，"
            "含id、verdict（pass或revise）、evidence。只把可证实的实质错误退回，不为风格或无从验证的异体字退回。"
            "例如按钮高亮可以描述高亮，但无当前成功购买画面不应称购买已成功。不要调用工具。\n"
            + json.dumps(ann, ensure_ascii=False)
            + "\n修订依据："
            + result["evidence"]
        )
        thread, text = execute(th, [], prompt)
        verdict = parse(text, [sid], "compare")[0]
        save(
            verified,
            {
                "sample_id": sid,
                "source_image_sha256": digest(image),
                "reviewed_proposal_sha256": digest(revised),
                "observation_sha256": digest(observation),
                "observation_path": relative(observation),
                "reviewer_session": thread,
                "decision": "accept" if verdict["verdict"] == "pass" else "revise",
                "evidence": verdict["evidence"],
            },
        )
    peer = read(verified)
    if peer["decision"] != "accept":
        if attempt >= 3:
            raise ValueError(f"{sid} requires adjudication after three disputed revisions")
        updated_issue = {**issue, "preceding_proposal": ann, "peer_evidence": peer["evidence"],
                         "instruction": "重新对照原图，兼顾原始疑点及上一版退修意见，给出可验证的最终稿。"}
        decide(updated_issue, report, record, source_index, phase, attempt + 1)
    else:
        print(sid, peer["decision"], flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase")
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 11))
    args = parser.parse_args()
    source_index = (
        BASE if args.phase == "expanded" else AUDIT / (args.phase + "_index.json")
    )
    lookup = {r["sample_id"]: r for r in read(source_index)["records"]}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = []
        for report in sorted((AUDIT / args.phase).glob("*/review.json")):
            for issue in read(report)["rows"]:
                if issue["verdict"] == "revise":
                    jobs.append(
                        pool.submit(
                            decide,
                            issue,
                            report,
                            lookup[issue["id"]],
                            source_index,
                            args.phase,
                        )
                    )
        for job in jobs:
            job.result()
    if STOP.is_set():
        raise SystemExit(1)


if __name__ == "__main__":
    main()
