# 桌面端开发

桌面窗口会按部署配置启动本地网页服务。先安装 Node.js 22.13 或更新版本（桌面构建和测试运行环境）、pnpm 10.32.1（包管理器）和 uv（后端依赖管理工具）。包管理器版本由 `webapp/package.json`（桌面项目配置）中的 `packageManager`（版本声明）锁定。

## 本地启动

在仓库根目录执行第一条命令，准备 Python（解释器）和开发依赖。

```powershell
uv sync --locked
```

确认 `config/deploy.yaml`（本机部署配置）的 `Deploy.Python.PythonExecutable`（解释器路径）指向 `.venv/Scripts/python.exe`（项目虚拟环境）。如果配置尚未生成，先复制同目录的 `deploy.template.yaml`（默认配置模板），命名为 `deploy.yaml`（本机配置），再修改这个字段。

```powershell
cd webapp
pnpm install --frozen-lockfile
pnpm run watch
```

最后一条命令打开开发窗口。修改窗口界面会自动刷新，修改主进程会重启桌面应用。仓库根目录的 `gui.py`（网页服务入口）负责加载游戏脚本。

## 检查与构建

以下命令均在 `webapp`（桌面端目录）执行。

| 命令 | 用途 |
| --- | --- |
| `pnpm run lint` | 检查代码风格 |
| `pnpm run typecheck` | 检查主进程、预加载和界面的类型 |
| `pnpm run test:runtime` | 检查桌面进度与系统通知 |
| `pnpm run test` | 运行各部分的单元测试和桌面窗口测试 |
| `pnpm run compile` | 构建当前平台的桌面外壳，输出到 `dist/`（桌面构建目录） |

`packages/main`（主进程）管理窗口和后端，`packages/preload`（预加载）向界面提供桌面能力，`packages/renderer`（界面）负责显示和交互。
