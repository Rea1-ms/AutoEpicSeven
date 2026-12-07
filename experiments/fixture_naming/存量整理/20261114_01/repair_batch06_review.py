"""Append corrections from independent review and the primary agent's visual check."""

import copy
import json

from run_tools import RUN, digest, latest_proposal, read, write_new


written = []
for number in [266, 267, 268, 269, 270, 271, 274]:
    sid = f"fixture_{number:04d}"
    folder = RUN / "batches" / "batch_06" / "workers" / sid
    previous = latest_proposal(folder)
    data = read(previous)
    original = copy.deepcopy(data)
    if number <= 270:
        for field in ("description_zh", "visible_facts", "uncertain"):
            if isinstance(data[field], list):
                data[field] = [v.replace("艾莲西亚", "艾莲西雅") for v in data[field]]
            else:
                data[field] = data[field].replace("艾莲西亚", "艾莲西雅")
        reason = "独立复核及主代理核图确认专名为艾莲西雅，修正原稿的西亚错字。"
    elif number == 271:
        data["proposed_name"] = "main_lobby_red_black_planet_navigation_visible_01.png"
        data["description_zh"] = "游戏主界面中央显示红黑色星球背景，左右功能导航和活动入口可见。"
        data["visible_facts"] = [v.replace("New Story", "New Substory") for v in data["visible_facts"]]
        reason = "主代理实际核图：没有彗星神殿入口或次元探查页面依据，改为主界面及其可见背景和导航。"
    else:
        data["proposed_name"] = "event_carrot_collection_four_reward_tiers_claim_visible_01.png"
        data["description_zh"] = "一起收集胡萝卜页面显示今日获得880，200、400、600、800四档奖励均显示领取按钮。"
        data["uncertain"] = ["无法仅凭单帧确认各奖励道具的正式名称。", "无法仅凭单帧确认点击领取后的到账结果。"]
        reason = "主代理实际核图：名称补入四档领取状态，880大于画面显示的四档门槛，移除对此明确比较的不确定表述。"
    if data == original:
        continue
    revision_number = 1
    while (folder / f"revision_{revision_number:02d}.json").exists():
        revision_number += 1
    target = folder / f"revision_{revision_number:02d}.json"
    data.update({"author_agent": "/root", "revision_of": previous.name, "revision_of_sha256": digest(previous), "revision_reason": reason, "status": "待非作者复核"})
    write_new(target, data)
    written.append({"sample_id": sid, "path": target.relative_to(RUN).as_posix(), "sha256": digest(target)})
if written:
    write_new(RUN / "batch06_review_repairs_01.json", {"author_agent": "/root", "review_required": True, "revisions": written})
print(json.dumps({"new_revisions": len(written), "samples": [x["sample_id"] for x in written]}))
