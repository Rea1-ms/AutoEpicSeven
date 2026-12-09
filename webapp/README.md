# 第七史诗桌面版

桌面窗口会在本机启动第七史诗网页服务，并提供任务栏进度和系统通知。使用源码调试窗口、运行测试，见同目录的 `contributing.md`（桌面开发说明）。

## 下载与启动

在[项目发行页](https://github.com/Rea1-ms/AutoEpicSeven/releases)打开已公开的版本，下载附件 `AutoEpicSeven-Windows-x64.zip`（64 位视窗系统完整包），解压到可写目录，双击包内的 `AutoEpicSeven.cmd`（桌面启动器）。包里带有 Python 3.10（后端解释器）和运行依赖。

## 自动构建

`.forgejo/workflows/windows-build.yml`（桌面工作流）支持手动运行。推送到 `master`、`dev`、`global-cn-update`（主分支和开发分支）时只测试和打包。要准备发行，在两个平台推送指向同一提交的版本标签，先推 GitHub（发布平台），再推 Forgejo（自建平台）。标签以小写 v 开头，可使用英文字母、数字、点、下划线和短横线。标签构建成功后，压缩包会上传到发行草稿，由维护者确认后公开。

上传使用构建机上的 gh（发布平台命令行工具）。可以沿用构建账户的登录，也可以在自建仓库设置 `AUTOEPICSEVEN_GITHUB_RELEASE_TOKEN`（发行密钥），授权目标仓库的内容读写权限。重新运行会补传缺少的附件；同名附件内容不同会报错，已公开版本保持原样。

自建执行器沿用蔚蓝档案项目的 `windows-build`（构建标签和远程主机别名）。Linux（执行器系统）需安装 Git（版本管理工具）、Node.js（脚本运行环境）和 OpenSSH（含远程连接和文件传输命令），并能通过该别名访问构建机。

Windows（构建机）需安装 PowerShell 7（命令行）、Node.js 22.13 或更新版本（桌面构建和测试运行环境）、pnpm 10.32.1（包管理器）、uv（后端依赖管理工具），并可使用 tar（归档工具）。每次运行会在 `C:/Build/AutoEpicSeven`（构建目录）下新建子目录，解包当前提交，测试桌面窗口、预加载、任务进度和通知，再组装压缩包。确认不再需要后，可手动清理该次构建目录。

## 本地复现

在 64 位视窗系统上的仓库根目录执行，最后一个参数指定新的产物目录。

```powershell
cd webapp
pnpm install --frozen-lockfile
pnpm run test:runtime
pnpm run test:main
pnpm run test:preload
pnpm run compile
cd ..
./deploy/package_windows.ps1 -OutputDirectory ./build/windows-local
```

最后一步把桌面外壳、网页后端和运行依赖组装成完整压缩包。
