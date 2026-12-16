"""Parse a local recording, exporting only unreviewed drafts."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from .rules import DEFAULT, load_rules


def save(path, value):
    path.write_text(
        json.dumps(value, allow_nan=False, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def report(plan):
    src = plan["source"]
    region = src["content"]
    box = tuple(region.get(k) for k in ("left", "top", "right", "bottom"))
    counts = plan["stats"]
    forms = {"base": "普通", "idol": "偶像", "transcendent": "超越"}
    scopes = {
        "self": "自身",
        "single_enemy": "敌方单体",
        "single_ally": "友方单体",
        "all_enemies": "敌全体",
        "all_allies": "友方全体",
        "all_units": "双方全体",
    }
    labels = {
        "unresolved_single": "单体未定",
        "low_ocr": "文字置信度偏低",
        "uncertain_burn": "烧魂不明",
    }
    targets = {"any_enemy": "任选敌方", "any_ally": "任选友方", "unknown": "未知"}
    for side, cn in (("ally", "友"), ("enemy", "敌")):
        for pos, direction in zip(("upper", "lower", "front", "back"), "上下前后"):
            targets[side + "_" + pos] = cn + direction
    lines = [
        "# 战术档案施放草稿",
        "",
        f"{src['activity_date']} {src['activity']} · {plan['stage']}",
        f"作者 {src['author']} · 发布 {src['published']} · {src['url']}",
        f"原片 {src['path']}",
        f"原画幅 {src['width']}×{src['height']}（{src['aspect']:.3f}），有效区域 {box}（{src['content_aspect']:.3f}）",
        f"取样区间 {src['start']} 至 {src['end'] if src['end'] is not None else '片尾'} 秒",
        "",
        f"取样 {counts['frames']} 帧，技能栏清晰候选 {counts['bar_frames']} 帧，横幅候选 {counts['banner_frames']} 帧。",
        f"施放窗口 {counts['windows']}，未匹配 {counts['unmatched']}，重复 {counts['duplicates']}，保留 {counts['casts']} 手。",
        "",
        "仅供复核，群体点选策略不代表实测触点。",
        "",
        "|手|秒|角色与形态|技能|烧魂|范围|点选|复核原因|",
        "|---|---|---|---|---|---|---|---|",
    ]
    for a in plan["steps"]:
        title = a["evidence"]["actor_label"]
        target = targets.get(a["target"], title)
        burn = {True: "是", False: "否"}.get(a["soulburn"], "未知")
        flags = "、".join(labels[x] for x in a["review_flags"])
        lines.append(
            f"|{a['step_index']}|{a['video_ts_sec']}|{title} {forms.get(a['form'], a['form'])}|"
            f"{a['skill']}|{burn}|{scopes[a['target_scope']]}|{target}|{flags}|"
        )
    return "\n".join(lines) + "\n"


class Review:
    def __init__(self):
        self.images = {}
        self.items = []

    def __call__(self, step, *samples):
        import cv2
        import numpy as np

        name = f"{step['step_index']:03}.jpg"
        ok, encoded = cv2.imencode(".jpg", np.vstack([s.image for s in samples]))
        if not ok:
            raise ValueError("Failed to encode review")
        self.images[name] = encoded.tobytes()
        self.items.append(
            {"image": name, "times": [s.time for s in samples], "step": step}
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description="战术档案离线施放草稿，仅使用本地视频")
    parser.add_argument("video", type=Path)
    for field in ("stage", "activity-date", "activity", "author", "url", "published"):
        parser.add_argument("--" + field, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=DEFAULT)
    parser.add_argument("--start", type=float, default=0.0)
    parser.add_argument("--end", type=float)
    parser.add_argument("--review", action="store_true", help="导出待复核三联图与清单")
    args = parser.parse_args(argv)
    try:
        run(args)
    except ImportError as exc:
        parser.error(f"解析依赖缺失或无法加载，请检查项目虚拟环境（{exc.name or exc}）")
    except (
        ValueError,
        TypeError,
        OSError,
        OverflowError,
        RuntimeError,
        KeyError,
    ) as exc:
        parser.error(f"视频解析失败：{exc}")


def run(args):
    # Keep --help usable even without the optional video and OCR libraries.
    from .media import validate_range

    validate_range(args.start, args.end)
    if not args.video.is_file() or not args.video.stat().st_size:
        raise ValueError("请指定非空的本地视频文件")
    out = args.output.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise ValueError("请选择空的输出目录，避免混入旧结果")
    rules = load_rules(args.catalog)
    import cv2

    from .pipeline import parse

    cv2.setNumThreads(1)
    review = Review() if args.review else None
    src = {
        k: getattr(args, k)
        for k in ("activity_date", "activity", "author", "url", "published")
    }
    try:
        plan = parse(args.video, args.stage, args.start, args.end, src, rules, review)
    except cv2.error as exc:
        raise ValueError("视频画面处理失败") from exc
    publish(out, plan, review)
    print(args.stage, plan["source"]["content"], plan["stats"], flush=True)


def publish(out, plan, review):
    # Stage next to the first missing directory, then publish the whole subtree.
    root = out
    while not root.parent.exists():
        if root == root.parent:
            raise ValueError("找不到输出路径所在的磁盘")
        root = root.parent
    with TemporaryDirectory(dir=root.parent) as temp:
        staged = Path(temp) / "result"
        destination = staged / out.relative_to(root)
        destination.mkdir(parents=True)
        save(destination / "plan.json", plan)
        (destination / "report.md").write_text(report(plan), encoding="utf-8")
        if review:
            directory = destination / "review"
            directory.mkdir()
            for name, image in review.images.items():
                (directory / name).write_bytes(image)
            save(
                directory / "manifest.json",
                {
                    "stage": plan["stage"],
                    "source": plan["source"],
                    "items": review.items,
                },
            )
        if not out.exists():
            staged.rename(root)
            return
        # Preserve an existing empty output folder even on a failed write.
        if out != root or any(out.iterdir()):
            raise ValueError("输出目录已被占用")
        moved = []
        try:
            for path in staged.iterdir():
                moved.append(path.rename(out / path.name))
        except OSError:
            for path in moved:
                path.rename(staged / path.name)
            raise


if __name__ == "__main__":
    main()
