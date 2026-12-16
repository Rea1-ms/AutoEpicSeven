# 战术档案视频解析

把本地攻略按关卡整理为待复核草稿。只读取视频和技能表，沿用项目锁定的解码库和简中文字识别模型。工具不联网、不连接设备，也不加载账号配置。

## 使用

在仓库根目录使用项目虚拟环境。下面以落叶残华第一章为例，把原片路径换成自己的文件。名字以连字符开头的作者可以写成 `--author=-小琴pdesire-`（指定作者）。

```powershell
python -B -m dev_tools.tactical_video_parse ".video/第一章.mp4" --output .cache/dev_tools/tactical_video_parse/demo --stage global_cn/asia/tactical_archive/3/1 --activity-date 2026-12 --activity "战术档案·赛姬期" --published 2026-12-10 --author "落叶残华qwq" --url https://www.bilibili.com/video/BV1MzCJz8EVH/ --review
```

长视频每关运行一次，另加 `--start 73 --end 145`（取原片第 73 秒至第 145 秒之前），每次指定空目录。省略区间时从头读到片尾。参数与测试入口如下。

```powershell
python -B -m dev_tools.tactical_video_parse --help
python -B -m dev_tools.testing.run_offline_tests --suite tactical_video_parse
```

- `plan.json`（作业草稿）和 `report.md`（可读报告）同时记录活动月、名称、发布日期、作者、链接、原片绝对路径、画幅和有效区域。坐标从左上角起，右下边界不包含在内。
- `--review`（导出复核包）仅为单体未定、文字置信度低或烧魂不明的手序生成纵向三联图。依次是可控、横幅出现前后、施放。实际时间在 `review/manifest.json`（复核清单）的秒数数组中。未匹配技能不编造手序，统计里另计。
- `reviewed`（已审核）和 `executable`（可执行）始终为假。对轴器可以读取关卡和手序字段，接入前需补阵容、站位对应的真实角色、触发条件和确认信号，将群体策略换成当时存活的合法点位，并由人工核对分支。空的复核包也不代表能直接操作。

## 识别方式

按源视频时间戳每秒最多取十帧。先用开头约 2.4 秒的多帧亮度和对称突变查找黑边、柱边或模糊填充，保留有效宽度，等比缩放到 384 高。左侧行动条、角色与施放横幅从左量，技能栏和烧魂闪光从右量。顶部中央和结算区保留独立定位区域。本期片源实际显示在底部中央的魂槽和英文烧魂提示以中轴为准。顶部、行动条和结算区只提供定位，未做胜负推断。超宽屏保留两侧界面。

技能栏连续清晰后消失，同时出现双行横幅才形成候选。识别当前角色、横幅角色和技能，归一标点和异体写法后按别名相似度匹配。排除角色冲突、恢复操作栏的取消动作、短时重复和缺少可控前帧的插入动作。仅靠标题无法区分相同角色的反击。开场长黑屏、跳剪、遮挡或录制比例中途变化时，可按稳定区间重新解析。

烧魂结合按钮、技能栏蓝色闪光和首颗魂珠变化。魂槽按整珠和底部格数估读，前后三帧各需两次相同，差值只描述短窗口净变化。缺值保留为空，不能拿来推定消耗。单体点位比较同侧站位附近的瞬时蓝光，过大、太弱或多个近似峰值时放弃定位。动画与镜头位移仍可能形成假触点。

## 扩展技能规则

可复制 `skill_scope_catalog.json`（技能范围表），用 `--catalog`（自定义规则文件）指定完整替代表。每条按 `actor`（角色标识）、`form`（形态）和 `skill`（技能编号）唯一，`names`（角色名）和 `titles`（技能名）的第一项用于展示，后续可加入实测识别别名。形态有普通、偶像、超越，遇到同名技能须有足够证据区分。新增规则后先验证作用范围和合法点选侧。

| target_scope（作用范围） | target_resolution（解析结果） | target（点选） |
| --- | --- | --- |
| self（自身） | self_implicit（隐式自身） | 角色标识 |
| single_enemy（敌方单体）、single_ally（我方单体） | explicit_single（明确单体）或 unresolved_single（单体未定） | 同侧前、后、上、下站位或 unknown（未知） |
| all_enemies（敌全体）、all_units（双方全体） | aoe_any_enemy（任选敌方） | any_enemy（存活敌方） |
| all_allies（我方全体） | aoe_any_ally（任选友方） | any_ally（存活友方） |

`observed_tap_target`（画面触点）仅在单体站位明确时填写。群体策略不复刻作者的具体点击，可能影响夹攻或追击。亚澜三技能、莱娅二技能只允许己方单体。当前规则中双方全体的海上幽灵佛里蒂丝三技能按敌方点选。

## 2026-12 战术档案·赛姬期

| 发布日期 | 作者 | 原片 | 本次复测 |
| --- | --- | --- | --- |
| 2026-12-10 | 落叶残华qwq | https://www.bilibili.com/video/BV1MzCJz8EVH/ | 前九关分集，960×676 或 768×544 |
| 2026-12-11 | -小琴pdesire- | https://www.bilibili.com/video/BV1fACozUEAt/ | 三级第一章和二级第一章，1546×1080 |
| 2026-12-11 | Sliver丶Time | https://www.bilibili.com/video/BV1kvCpzfExe/ | 三级前两章，1920×960 |

录像仅用于本地校准，正式测试使用合成画面，不依赖上述文件。
