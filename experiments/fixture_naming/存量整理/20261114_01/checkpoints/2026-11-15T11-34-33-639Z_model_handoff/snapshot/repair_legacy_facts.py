"""Append narrow revisions for already identified review defects; never overwrite."""

import copy
import json
from run_tools import RUN, digest, latest_proposal, read, write_new


def correct_text(value):
    if isinstance(value, str):
        return value.replace("区域编号", "可见数字").replace("地图层数", "可见数字")
    if isinstance(value, list):
        return [correct_text(item) for item in value]
    return value


written = []
batch = RUN / "batches" / "batch_04"
for folder in sorted((batch / "workers").iterdir()):
    current = latest_proposal(folder)
    original = read(current)
    revised = copy.deepcopy(original)
    for field in ("description_zh", "visible_facts"):
        revised[field] = correct_text(original[field])
    reasons = []
    if revised != original:
        reasons.append("统一事实边界：底部数字没有字段含义证据，移除区域编号和地图层数的断言，保留原数字。")
    if folder.name == "fixture_0189" and "列表滚动到另一组英雄" in revised["description_zh"]:
        revised["description_zh"] = "全职业招募券的英雄列表界面，左侧显示无选择的英雄。"
        revised["visible_facts"] = [s.replace("右侧显示另一组全职业英雄卡片", "右侧显示全职业英雄卡片") for s in revised["visible_facts"]]
        revised["proposed_name"] = "dimensional_exploration_recruitment_all_classes_heroes_unselected_02.png"
        reasons.append("移除单帧无法证明的滚动和前后比较，名称补入未选英雄状态。")
    if folder.name in {"fixture_0195", "fixture_0196"} and "warrior" not in revised["proposed_name"]:
        variant = "01" if folder.name == "fixture_0195" else "02"
        revised["proposed_name"] = f"dimensional_exploration_warrior_recruitment_heroes_unselected_{variant}.png"
        revised["description_zh"] = "次元探查的战士招募列表，左侧显示无选择的英雄。"
        reasons.append("落实旧互审提出的战士页面缺失问题，移除另一页的时序推断。")
    if not reasons:
        continue
    number = 1
    while (folder / f"revision_{number:02d}.json").exists():
        number += 1
    target = folder / f"revision_{number:02d}.json"
    revised.update({
        "author_agent": "/root",
        "revision_of": current.name,
        "revision_of_sha256": digest(current),
        "revision_reason": " ".join(reasons),
        "status": "待非作者复核",
    })
    write_new(target, revised)
    written.append({"sample_id": folder.name, "path": target.relative_to(RUN).as_posix(), "sha256": digest(target)})

report_path = RUN / "legacy_fact_repairs_01.json"
if written:
    write_new(report_path, {"author_agent": "/root", "review_required": True, "revisions": written})
print(json.dumps({"new_revisions": len(written), "samples": [x["sample_id"] for x in written]}))
