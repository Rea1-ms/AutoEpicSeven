# 单文件调试

## 完整执行一个任务

先停用同一设备上的常驻调度，确认实例、区服和消费选项。从仓库根目录执行，例如：

```powershell
.\.venv\Scripts\python.exe tasks/knights/knights.py cn --run
.\.venv\Scripts\python.exe tasks/dungeon/dungeon.py global_cn --run --wait
.\.venv\Scripts\python.exe tasks/activity/common_activity.py global_cn --run --task LimitedActivity
```

`--run` 立即执行一次该实例已启用的任务，不等原排期，也不启动其他日常。手动工具按网页工具的规则运行。任务会实际点击、领取、购买或消耗资源，照常写入运行记录、通知和排期。返回码 0 表示本次执行成功，1 表示失败或未确认，2 表示参数或实例不符合要求。

战斗默认在托管启动并完成本次前台操作后返回。加 `--wait` 按战斗给出的时间复查，直到托管结算，不等下一轮体力恢复。等待中修改配置、丢失托管记录或无法确认结算时，命令报错退出，不额外开一轮。中断命令不会取消游戏服务器上的战斗。

共用入口 `common_activity.py` 默认跑特别活动，`--task LimitedActivity` 改跑限时活动；`sanctuary.py` 默认跑日常，`--task SanctuaryMonthly` 改跑月常。`artena_forge.py --run` 执行所属的特别活动任务。`login.py --run` 执行重启任务，不能和 `--action` 混用。通用页面导航不是调度任务，不提供 `--run`。

## 默认单步调试

从仓库根目录运行任务文件，传入网页中已有的实例名。通常需要先打开游戏，程序会连接设备、截取首帧，再执行表中对应的步骤。页面跳转会实际点击并可能处理途中弹窗，不启动日常调度。

`tasks/base/ui.py` 的 `--list`（离线列出页面）无需打开游戏或连接设备，也不截图。`tasks/login/login.py` 的 `--action start`（启动并登录）会主动拉起游戏。它和 `--action login`（登录已运行的游戏）都跳过入口预截图，设备初始化时的自动测速仍可能截图。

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
| `tasks/activity/artena_forge.py` | 从国服或国际服简中大厅进入铁匠铺，锻造约 5 分钟，出售活动装备、消耗活动银币升级、挑战并领奖。 |
| `tasks/activity/common_activity.py` | 打开常驻活动页，不执行活动领奖。 |
| `tasks/store/current.py` | 进入普通商店的免费商品页，不购买或领取。 |
| `tasks/redeem_code/redeem_code.py` | 打开国服兑换码表单，不填写或提交兑换码。 |
| `tasks/equipment_reroll/equipment_reroll.py` | 在装备洗练页读取当前点数，不刷新、锁定或替换。 |
| `tasks/login/login.py` | 默认（`--action maintenance`）在维护页读取剩余分钟，可能关闭遮挡公告，超时沿用 60 分钟估值且不改排期；另支持 `--action login`（清弹窗进大厅）与 `--action start`（拉起游戏进大厅）。 |
| `tasks/pets/pets_gift.py` | 打开宠物礼物所在的菜单，不领取礼物。 |

## 登录与通用界面导航

需要处理登录确认、公告/签到弹窗，或直接查看/切换任意页面时，可使用下面两个入口（均不启动日常调度）：

| 命令 | 执行内容 |
| --- | --- |
| `python tasks/base/ui.py "<实例名>" --list` | 按该实例区服列出所有已注册 `Page` 名称；不连接设备、不截图、不点击。 |
| `python tasks/base/ui.py "<实例名>" --current` | 连接设备截图并打印当前页面名。已识别的常规页面只读，不点击。画面未识别或出现网络异常弹窗时，可能点击关闭弹窗或重试。 |
| `python tasks/base/ui.py "<实例名>" <page_name>` | 校验页面名后跳转到目标页，自动处理途中常规弹窗。设置为 `Emulator.PackageName=auto`（自动选择区服）时，先连接设备探测区服，再校验页面名，此时无法离线列出页面。 |
| `python tasks/login/login.py "<实例名>"`（或 `--action maintenance`） | 默认行为：在维护页读取剩余分钟，可能关闭遮挡公告，不改排期。 |
| `python tasks/login/login.py "<实例名>" --action login` | 对当前已运行游戏调用 `Login(config, device).handle_app_login(wait_startup=False)`，完成登录确认、公告与每日签到日历弹窗处理并进入大厅；常规流程不主动重启、不启动日常调度（遇维护或登录异常仍沿用内置保护）。 |
| `python tasks/login/login.py "<实例名>" --action start` | 调用 `Login(config, device).app_start()` 启动或拉起游戏并完成登录进大厅。 |

按原作者风格在脚本中直接实例化 `Login` / `UI` / 任务类调用业务方法（先用 `Device(config)` 确定区服，再导入页面与任务模块）：

```python
from module.config.config import AzurLaneConfig; from module.device.device import Device; cfg = AzurLaneConfig("实例名"); dev = Device(cfg); from tasks.base.page import page_main; from tasks.base.ui import UI; from tasks.login.login import Login; Login(cfg, dev).handle_app_login(wait_startup=False); UI(cfg, dev).ui_ensure(page_main)
```

## 空闲挂机的调试

单独运行铁匠脚本会主动锻造 5 分钟。调度测试用独立配置，先验证报错重启不会写入账号配置或发出通知。开启特别活动和阿蒂娜的铁匠之路。普通模式检查大厅有无满仓标记，智能挂机记录关闭游戏前后库存、冷启动耗时和下次复查时间，加速挂机检查持续锻造。检查下一项任务自然到点和临时提前两种情况，确认返回大厅、重排队列，再次空闲后恢复。核对普通任务的执行时间和完成计数没有被挂机改写。

新增挂机玩法时，在 aes.py（游戏入口）的空闲任务列表登记所属任务、执行入口和启用条件。注册顺序只在多个挂机玩法同时可用时生效。调度器提供下一任务截止时间、停机和配置变动信号，玩法每轮检查是否要让出，按当前画面结束已开始的操作。普通任务优先级、等待和错误重试由调度器统一处理。

需要定时复查的玩法用 ready_at（下次复查时间）登记排期，用 describe（状态摘要）提供同一时间及最近读数。复查和常规排期共用所属任务的一行，显示较早的时间。复查到点后重新检查普通队列，只在空闲时进入玩法。测试时核对同一时刻普通任务优先、复查不改写常规排期、切换配置后旧倒计时消失。
