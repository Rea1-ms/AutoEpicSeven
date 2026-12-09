# 单文件调试

从仓库根目录运行任务文件，传入网页中已有的实例名。程序连接该实例的设备，截取首帧，再直接调用表中对应的业务步骤。页面跳转会实际点击并可能处理途中弹窗，不启动日常调度。请先打开游戏。

每个文件都可用 `--help`（查看帮助）先看用途，不连接设备。常驻和限时活动共用活动页入口。社区签到及社区登录没有游戏画面，继续用原有入口。

要调试同一任务的其他步骤，可以改文件末尾的 `debug_step`（单步调试函数），直接调用要排查的业务方法。网页和日常调度仍从原有任务入口启动。

例如，从当前画面进入月塔：

```powershell
.\.venv\Scripts\python.exe tasks/automaton_tower/automaton_tower.py "实例名"
```

| 任务文件 | 执行内容 |
| --- | --- |
| `tasks/arena/npc_combat.py` | 进入当前可用的竞技场，可能按配置领取周奖励，不发起挑战。 |
| `tasks/mail/mail.py` | 进入邮箱，停在收件箱，不领取邮件。 |
| `tasks/knights/knights.py` | 进入骑士团主页，不执行签到、捐赠或战斗。 |
| `tasks/pets/pets.py` | 进入宠物之家，不领养。 |
| `tasks/gacha/gacha.py` | 进入召唤页，不召唤。 |
| `tasks/sanctuary/sanctuary.py` | 进入圣域，不收取或派遣。 |
| `tasks/automaton_tower/automaton_tower.py` | 进入月塔并停在恢复的塔内画面，不开战。 |
| `tasks/dimensional_exploration/dimensional_exploration.py` | 在国际服简中次元探查画面读取当前探索状态，不点击或开新局。 |
| `tasks/sanctuary/buy_penguins.py` | 在中文客户端的企鹅商店读取余额与单价，不购买。 |
| `tasks/secret_shop/secret_shop.py` | 在秘密商店货架读取金币和天空石，不购买或刷新。 |
| `tasks/item/data_update.py` | 进入装备背包并读取已用格数和容量，不更新统计。 |
| `tasks/dungeon/dungeon.py` | 进入战斗选择页，不选关或开战。 |
| `tasks/dungeon/episode_push.py` | 进入主线冒险页，不推进关卡。 |
| `tasks/mission_reward/mission_reward.py` | 进入每日任务奖励页，不领取奖励。 |
| `tasks/activity/common_activity.py` | 打开常驻活动页，不执行活动领奖。 |
| `tasks/store/current.py` | 进入普通商店的免费商品页，不购买或领取。 |
| `tasks/redeem_code/redeem_code.py` | 打开国服兑换码表单，不填写或提交兑换码。 |
| `tasks/equipment_reroll/equipment_reroll.py` | 在装备洗练页读取当前点数，不刷新、锁定或替换。 |
| `tasks/login/login.py` | 在维护页读取剩余分钟，可能关闭遮挡的公告；识别超时沿用登录流程的 60 分钟估值，不改排期。 |
| `tasks/pets/pets_gift.py` | 打开宠物礼物所在的菜单，不领取礼物。 |
