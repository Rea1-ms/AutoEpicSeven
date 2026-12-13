# 周检时临时暂停脚本

同一个后端可以分别管理两服。每次只传一个配置名和它当前保存的设备地址。先确认授权和账号对应关系，避开付款、消耗和结算。暂停会强制结束目标调度进程，恢复从调度入口重新开始，无法接续被中断的操作。

## 启用

使用第 1 版接口。启动后端前，在本机可信环境设置以下变量。调用程序与后端需要相同的值。

- `AES_CONTROL_PORT`（本机独立端口）选一个空闲端口，与网页端口分开。
- `AES_CONTROL_TOKEN`（本机授权令牌）用 `secrets.token_hex(32)`（生成 32 字节随机值）生成 64 位小写十六进制字符串，不写入配置、命令参数、仓库或日志。

照常启动网页或桌面后端。未配置端口、令牌格式不符或绑定失败时，控制接口不开启。仅监听 127.0.0.1，网页原有地址和端口不变。不要代理、转发或向网页提供令牌。独立命令行启动的脚本不在管理范围内。

## 最小调用

以下 Python（脚本语言）示例使用标准库。调用方另设 `CHECK_PROFILE`（已有配置名，不带扩展名）和 `CHECK_SERIAL`（已核实的设备地址）。配置名支持文字、数字、下划线及短横线，区分大小写。仅支持明确的安卓网络地址及可配对的模拟器编号，自动选择或无法确认的绑定会拒绝操作。

```python
import http.client
import json
import os
import secrets
import time

env = os.environ
target = {"config": env["CHECK_PROFILE"], "serial": env["CHECK_SERIAL"]}

def call(action, body):
    conn = http.client.HTTPConnection("127.0.0.1", int(env["AES_CONTROL_PORT"]), timeout=5)
    try:
        conn.request("POST", "/v1/" + action, json.dumps(body), {
            "Authorization": "Bearer " + env["AES_CONTROL_TOKEN"],
            "Content-Type": "application/json",
        })
        reply = conn.getresponse()
        result = json.loads(reply.read())
        if reply.status not in (200, 202):
            raise RuntimeError(result)
        return result
    finally:
        conn.close()

def confirm(body, pending, expected, device, seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        result = call("status", body)
        if result["state"] == expected and result["device"] == device:
            return
        if result["state"] != pending:
            raise RuntimeError(result)
        time.sleep(0.2)
    raise TimeoutError("尚未确认，保留原操作编号重查")

status = call("status", target)
if (status["state"], status.get("mode"), status["device"]) != ("running", "scheduler", "target"):
    raise RuntimeError("无需或无法暂停")
job = {**target, "instance": status["instance"], "operation": secrets.token_hex(16)}
# 在发送前保留 job，用于断线重查。
call("stop", job)
confirm(job, "stopping", "stopped", "free", 10)
# 在这里另查外部占用，完成获授权的周检，确认临时操作已退出。
call("restore", job)
confirm(job, "starting", "restored", "target", 60)
```

## 判断结果

三个路径都用 POST（提交请求）和 JSON（结构化正文）。请求体最多 2048 字节。首次查询用 `config`（配置名）和 `serial`（设备地址），后续请求固定使用这两项、`instance`（本次观察到的实例标识）和 `operation`（调用方生成的 32 位小写十六进制操作编号）。返回值不包含配置名、设备地址、原配置或授权令牌。

| 路径 | 结果与处理 |
| --- | --- |
| `/v1/status`（查询） | `idle`（未运行）保持原状。`running`（运行中）只允许暂停 `scheduler`（常驻调度），拒绝 `one_shot`（一次性任务）。带原操作参数时查询该次操作进度。 |
| `/v1/stop`（条件停止） | 202 和 `stopping`（已请求停止）后，10 秒内用原参数查询，确认 `stopped`（已核实强停退出）及 `free`（本后端未发现占用）。 |
| `/v1/restore`（条件恢复） | 确认停止后 30 分钟内按原配置、模式和更新事件恢复。202 和 `starting`（启动中）后，60 秒内查询 `restored`（本次子进程已报告调度就绪，仍存活且当前检查无冲突）。游戏登录和任务结果需另外核实。 |

### 何时不能再撤销

子进程读取调度配置前后核对文件版本和绑定。父进程收到采用结果后，锁定启停操作和相关配置，再核对实例、用户操作、更新状态及设备占用。在此之前保存或改回配置、换绑或手动启停都会阻止放行。许可发送失败也不会放行。

**父进程在锁内成功发出许可时，恢复就不能再撤销。** 此时 `granted`（已放行）为真。子进程可能还没接收许可，`ready`（已报告调度就绪）仍为假。即使随后保存配置、出现其他占用或查询超时，原进程仍可能按已采用的配置开始调度。查询不会重新启停，也不会终止用户另开的进程。

子进程收到许可并到达调度循环调用处才报告就绪。就绪只说明到达这个入口，不能证明具体任务已经执行。放行后的 `profile_changed`（配置版本已变）也会反映改回原值和正常写回任务时间，无法据此判断由谁修改。版本无法读取时该字段为空。仅版本改变且设备绑定不变时，保留恢复结果。

### 冲突时怎样重查

出现 409 和 `conflict`（冲突）时，先看 `reason`（当前原因），用原四项参数再次查询。放行后的回执仍会带出本次进程的 `ready`（是否曾报告就绪）、`alive`（是否仍存活）和 `current`（管理器记录是否还指向它）。即使已换绑、被其他进程替换或出现占用，仍可核对原进程。若已放行但未就绪，保留现场继续核实，不自行重启。另用两项参数查询当前配置，按当前实际绑定核对。临时占用解除后可用原编号重查。

- `device`（设备占用）还可能是 `target`（仅目标运行）、`busy`（其他实例可能共用设备）或 `unknown`（无法确认）。核对本后端活跃进程的启动绑定和当前配置，考虑模拟器串号别名。MuMu 12（安卓模拟器）的相邻端口切换可跨主机，两个可选端口范围重叠时也按占用处理。例如只列出 127.0.0.1:16384 时，配置为 192.0.2.1:16385 的实例也可能选中它。
- 其他后端、残留进程、外部工具、人工操作和物理设备实际状态无法由该接口确认。占用未排除时暂停操作。普通查询中的 `running`（进程存活）不能替代带原操作编号的恢复确认。
- 只恢复本次实际停下的实例，重复请求只查询同一操作进度。每个配置仅保留最近一次操作，后端重启即失效。记录丢失或回执缺少放行信息时，无法据此判断是否已经执行。
- 请求中断、超时或 503（状态未知）时，保留原四项参数重查。遇到 `receipt_missing`（找不到本次记录）或确认失败时先人工核实。不要生成新编号重试启停，也不要按“当前空闲”推断有恢复权限。400（请求格式不符）或 403（本机授权或来源不符）时检查调用方设置。

## 双服只补测一服

两服原本都没运行、已获授权做隔离测试时，分别记录测试进程和它在设备上建立的只读连接。停止后先用原操作编号查回执，再确认本机进程退出、设备连接消失。设备查询报错时，保留已有回执，等能读到完整进程列表再核对。只看进程文件是否存在，可能在下一步读取时遇到进程退出。

一服已验证，另一服缺证时，先确认上一轮测试实例和连接都已退出，原配置和游戏会话未变。临时后端已关闭时，旧操作不能跨后端恢复。只为缺证的一服新建隔离实例，另一服保持原状，记录它当时是空闲还是运行。结束后再检查两服原状态、通知设置和本轮监听端口。
