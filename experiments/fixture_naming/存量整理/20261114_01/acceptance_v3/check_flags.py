"""Ask an independent reader to check each flagged annotation against the image."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from astra_review import FIELDS, MODEL, ROOT, digest, execute, read, save


def assess(folder, records):
    report = folder / "review.json"
    review = read(report)
    flags = [r for r in review["rows"] if r["verdict"] == "revise"]
    if not flags:
        return
    output = folder / "adjudication.json"
    group = [r["id"] for r in review["rows"]]
    images = [ROOT / "inputs" / (sid + ".png") for sid in group]
    for sid, image in zip(group, images):
        assert digest(image) == review["bindings"][sid]["image"]
    ids = [r["id"] for r in flags]
    if output.exists():
        result = read(output)
        assert result["review_sha256"] == digest(report) and result["model"] == MODEL
        assert [r["id"] for r in result["rows"]] == ids
        return
    items = []
    for flag in flags:
        sid = flag["id"]
        path = ROOT / records[sid]["current_draft_path"]
        assert digest(path) == review["bindings"][sid]["draft"]
        draft = read(path)
        items.append({"draft": {k: draft[k] for k in (*FIELDS, "confidence")}, "finding": flag})
    prompt = (
        "四张原图的编号依附件顺序为 " + json.dumps(group)
        + "。你独立复核下面各条初审疑点。先读原图，再核对草稿的原词和初审说法；初审可能误读。"
        "只有画面与原稿确有可复核的实质矛盾、确实抄错、或漏掉辨别页面所必需的状态，才判 confirmed。"
        "可接受简称、页面归属、措辞、可选细节或不足以要求改文件名的装饰差异判 retain。"
        "证据不足、文字不清、需图外知识才能断定的判 uncertain。若有多项只列成立的，并说明剩余项。"
        "不调用工具。只给纯JSON数组，顺序与疑点一致，每条含 id、decision（confirmed/retain/uncertain）"
        "及 evidence（中文一句，若确认则指出具体原词和正确事实）。\n" + json.dumps(items, ensure_ascii=False)
    )
    session, answer = execute(None, images, prompt)
    rows = json.loads(answer.strip().removeprefix("```json").removesuffix("```").strip())
    assert session != review["reviewer_session"] and [r["id"] for r in rows] == ids
    assert all(r["decision"] in {"confirmed", "retain", "uncertain"} and r["evidence"].strip() for r in rows)
    save(output, {"model": MODEL, "session": session, "review_sha256": digest(report), "rows": rows})
    print(folder.name, [r["decision"] for r in rows], flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision")
    parser.add_argument("--workers", type=int, default=6, choices=range(1, 11))
    args = parser.parse_args()
    directory = ROOT / "astra_full_review" / args.revision
    lookup = {r["sample_id"]: r for r in read(ROOT / "final_mapping_v3.json")["records"]}
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        list(pool.map(lambda path: assess(path.parent, lookup), sorted(directory.glob("*/review.json"))))
