"""Read-only Astra image review. The coordinator writes version-bound records."""

import argparse
import concurrent.futures
import json
import os
import queue
import re
import subprocess
import threading
import time
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = "codex-aeon/gpt-6.2-astra"
CLI = Path(os.environ["CODEX_APP_RUNTIME_CLI_PATH"])
INDEX = ROOT / "final_mapping_v2.json"
FIELDS = ("sample_id", "proposed_name", "description_zh", "visible_facts", "uncertain")
STOP = threading.Event()
PRINT = threading.Lock()


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    if path.exists():
        if path.read_bytes() != raw:
            raise ValueError(f"Existing record differs: {path}")
    else:
        with path.open("xb") as stream:
            stream.write(raw)


def execute(thread, images, prompt):
    args = [str(CLI), "exec"]
    if thread:
        args.append("resume")
    args += ["--json", "-m", MODEL, "-c", 'model_provider="magpie"', "-c", 'model_reasoning_effort="medium"']
    if not thread:
        args += ["-s", "read-only"]
    for path in images:
        args += ["-i", str(path)]
    if thread:
        args.append(thread)
    args += ["--", "-"]
    proc = subprocess.Popen(
        args,
        cwd=ROOT,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    lines = queue.Queue()

    def read_output():
        with proc.stdout:
            for line in proc.stdout:
                lines.put(line)
        lines.put(None)

    threading.Thread(target=read_output, daemon=True).start()
    events = []
    detail = ""
    completed = False
    try:
        with proc.stdin:
            proc.stdin.write(prompt.encode("utf-8"))
        deadline = time.monotonic() + 600
        while True:
            line = lines.get(timeout=max(0, deadline - time.monotonic()))
            if line is None:
                break
            try:
                event = json.loads(line)
            except ValueError:
                detail = line.decode("utf-8", "replace")[-550:]
                continue
            events.append(event)
            if event.get("type") == "turn.completed":
                completed = True
                break
            if event.get("type") == "turn.failed":
                break
    except queue.Empty as exc:
        raise RuntimeError("Timed out waiting for the review turn") from exc
    finally:
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=10)
    messages = [
        e["item"]["text"]
        for e in events
        if e.get("type") == "item.completed"
        and e["item"].get("type") == "agent_message"
    ]
    ids = [e["thread_id"] for e in events if e.get("type") == "thread.started"]
    if not completed or not messages:
        errors = [
            str(e.get("message") or e.get("error"))[:700]
            for e in events
            if e.get("type") in ("error", "turn.failed")
        ]
        detail = " ".join(errors) or detail or "Review turn did not finish"
        if re.search(r"usage limit|rate limit|quota|额度|429", detail, re.IGNORECASE):
            STOP.set()
        raise RuntimeError(detail)
    if any(
        e.get("item", {}).get("type")
        in ("command_execution", "mcp_tool_call", "file_change")
        for e in events
    ):
        raise ValueError("Reviewer used a tool during image-only review")
    identity = ids[-1] if ids else thread
    if not identity or (thread and identity != thread):
        raise ValueError("Reviewer session mismatch")
    return identity, messages[-1]


def parse(text, ids, phase):
    clean = re.sub(
        r"^" + chr(96) * 3 + r"(?:json)?\s*|\s*" + chr(96) * 3 + "$", "", text.strip()
    )
    rows = json.loads(clean)
    if not isinstance(rows, list) or [r["id"] for r in rows] != ids:
        raise ValueError(f"Response IDs differ from assigned IDs: {ids}")
    for r in rows:
        if phase == "observe":
            if (
                not isinstance(r.get("observation"), str)
                or len(r["observation"].strip()) < 10
            ):
                raise ValueError("Missing visual observation")
        elif r.get("verdict") not in ("pass", "revise") or not r.get("evidence"):
            raise ValueError("Missing visual verdict or evidence")
    return rows


def review(group, directory, lookup):
    ids = list(group)
    folder = directory / (ids[0] + "_" + ids[-1])
    ob = folder / "observation.json"
    out = folder / "review.json"
    if ob.exists() and read(ob)["model"] != MODEL and (
        not out.exists() or read(out).get("model") == MODEL
    ):
        ob = folder / "observation_aeon.json"
    images = [ROOT / "inputs" / (s + ".png") for s in ids]
    drafts = [ROOT / lookup[s]["current_draft_path"] for s in ids]
    bindings = {
        s: {"image": digest(p), "draft": digest(q)}
        for s, p, q in zip(ids, images, drafts)
    }
    for s in ids:
        if (
            bindings[s]["image"] != lookup[s]["source_image_sha256"]
            or bindings[s]["draft"] != lookup[s]["current_draft_sha256"]
        ):
            raise ValueError("Frozen input has changed: " + s)
    if STOP.is_set():
        return
    if not ob.exists():
        prompt = (
            "请作为独立游戏截图复核者，只看本消息附件中的原图。不使用工具或读文件，不参考历史命名。"
            "每幅先记录页面、对象、关键状态和具体可辨数字；未能辨清不猜。"
            "严格按附件顺序，输出纯JSON数组，每条仅含 id、observation（中文）。编号依次为 "
            + json.dumps(ids)
        )
        thread, text = execute(None, images, prompt)
        save(
            ob,
            {
                "model": MODEL,
                "reviewer_session": thread,
                "images": {s: bindings[s]["image"] for s in ids},
                "rows": parse(text, ids, "observe"),
            },
        )
    observed = read(ob)
    if observed["images"] != {s: bindings[s]["image"] for s in ids}:
        raise ValueError("Observation binds different images")
    if out.exists():
        rr = read(out)
        if rr["bindings"] != bindings or rr["observation_sha256"] != digest(ob):
            raise ValueError("Review record is stale")
        return
    if STOP.is_set():
        return
    fields = (*FIELDS, "confidence") if directory.parent.name == "astra_full_review" else FIELDS
    payload = [{k: read(d)[k] for k in fields} for d in drafts]
    prompt = (
        "现在逐项将已保存的独立观察、原图与下方对应草稿对照。只依据截图明确可验的实质问题："
        "认错道具、状态相反、数字或文字确定抄错、名称漏掉区分画面的必要事实、单帧推断操作已成功。"
        "游戏通用命名和页面归属可来自已知资料；同义措辞、没有穷举每个装饰元素、无法辨清的细字，均不单独判错。"
        "独立观察自身可能有误，以图为准。有外部校验证据的0620，银河书签身份来自与0333同图标，不能由此推出数量。"
        "不要调用工具或写文件。输出纯JSON数组，按原顺序每条含 id、verdict（pass 或 revise）、"
        "evidence（中文原图依据），有实错再附 corrections（字段、原词与替换文本）。"
        "\n" + json.dumps(payload, ensure_ascii=False)
    )
    thread, text = execute(observed["reviewer_session"], [], prompt)
    rows = parse(text, ids, "compare")
    save(
        out,
        {
            "model": MODEL,
            "reviewer_session": thread,
            "bindings": bindings,
            "observation_sha256": digest(ob),
            "observation_file": ob.name,
            "rows": rows,
        },
    )
    with PRINT:
        print(
            "Reviewed",
            ",".join(ids),
            "flagged",
            [r["id"] for r in rows if r["verdict"] == "revise"],
            flush=True,
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", help="expanded, spot, spot2 and later rounds, or complete")
    parser.add_argument("--workers", type=int, default=8, choices=range(1, 11))
    args = parser.parse_args()
    if args.phase not in ("expanded", "complete") and not re.fullmatch(r"spot(?:[2-9]|[1-9][0-9]+)?", args.phase):
        parser.error("Unknown review phase")
    source = INDEX
    if args.phase.startswith("spot"):
        source = ROOT / "acceptance_v3" / (args.phase + "_index.json")
    if args.phase == "complete":
        source = ROOT / "final_mapping_v3.json"
    lookup = {r["sample_id"]: r for r in read(source)["records"]}
    if args.phase == "complete":
        head = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True
        ).strip()
        path = subprocess.check_output(
            ["git", "-c", "core.quotepath=false", "rev-parse", "--show-prefix"], cwd=ROOT, encoding="utf-8"
        ).strip()
        committed = subprocess.check_output(
            ["git", "show", f"{head}:{path}{source.name}"], cwd=ROOT
        )
        if sha256(committed).hexdigest() != digest(source):
            raise ValueError("Full audit requires the committed delivery")
        directory = ROOT / "astra_full_review" / head[:12]
        selected = sorted(lookup)
    else:
        directory = ROOT / "acceptance_v3" / args.phase
        selected = [
            s
            for s in sorted(lookup)
            if lookup[s]["batch_id"] in ("batch_04", "batch_06", "batch_13")
        ]
        if args.phase.startswith("spot"):
            seed = digest(source) + ":renewed:20261209"
            chosen = []
            for batch in ("batch_04", "batch_06", "batch_13"):
                members = [s for s in selected if lookup[s]["batch_id"] == batch]
                chosen.extend(
                    sorted(
                        members,
                        key=lambda s: sha256((seed + ":" + s).encode()).hexdigest(),
                    )[:10]
                )
            selected = chosen
    size = 1 if args.phase.startswith("spot") else 4
    groups = [selected[i : i + size] for i in range(0, len(selected), size)]
    save(
        directory / "plan.json",
        {
            "phase": args.phase,
            "model": read(directory / "plan.json")["model"] if (directory / "plan.json").exists() else MODEL,
            "mapping_sha256": digest(source),
            "selection": (
                "Per batch: ascending SHA-256 of UTF-8(mapping_sha256 + ':renewed:20261209:' + id), first ten"
                if args.phase.startswith("spot")
                else "All in-scope IDs ordered by sample_id"
            ),
            "groups": groups,
        },
    )
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as pool:
        jobs = {pool.submit(review, g, directory, lookup): g for g in groups}
        failures = []
        for future in concurrent.futures.as_completed(jobs):
            try:
                future.result()
            except (OSError, subprocess.SubprocessError, RuntimeError, ValueError, KeyError) as exc:
                print("FAILED", jobs[future], str(exc)[:650], flush=True)
                failures.append(jobs[future])
        if failures or STOP.is_set():
            raise SystemExit(1)
    print("Finished", len(selected), flush=True)


if __name__ == "__main__":
    main()
