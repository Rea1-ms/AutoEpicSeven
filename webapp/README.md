# 第七史诗桌面版

桌面窗口会在本机启动第七史诗网页服务，并提供任务栏进度和系统通知。使用源码调试窗口、运行测试，见同目录的 `contributing.md`（桌面开发说明）。

## 下载与启动

在[项目发行页](https://github.com/Rea1-ms/AutoEpicSeven/releases)下载 `AutoEpicSeven-Windows-x64.zip`（64 位视窗系统便携包）。用日常使用的账号解压到新的可写目录，双击 `AutoEpicSeven.cmd`（桌面启动器）。包里带有解释器、运行依赖、版本管理和安卓调试工具。

## 自动更新

首次启动用包内文件建立本地版本库。每次启动检查更新，网络不可用时继续运行已安装的版本。默认每 5 分钟检查一次，也可以在更新页手动更新。只有目标提交在当前版本之后，且本地受管理的文件没有改动，才会切换版本。更新保留账号和部署配置，不会替换模拟器的调试工具。

版本标签打出的包跟随 `master`（主分支），优先使用国内增量包。分支构建跟随公开仓库的同名分支。发布更新时，要把构建提交和后续提交都同步到公开分支。只推送到自建平台，已安装的便携包收不到更新。

自动更新覆盖后端、资源和锁定的运行依赖。更换桌面程序或随包工具时，请下载新便携包。

在 `config/deploy.yaml`（本机部署配置）将 `AutoUpdate`（自动更新）改成 `false`（关闭）可停用自动检查与启动更新。不要把便携包覆盖到开发仓库或旧调试包上。

## 自动构建

`.forgejo/workflows/windows-build.yml`（桌面工作流）支持手动运行。推送到 `master`、`dev`、`global-cn-update`（主分支和开发分支）时只测试和打包。要准备发行，在两个平台推送指向同一提交的版本标签，先推 GitHub（发布平台），再推 Forgejo（自建平台）。标签以小写 v 开头，可使用英文字母、数字、点、下划线和短横线。标签构建成功后，压缩包会上传到发行草稿，由维护者确认后公开。

上传使用构建机上的 gh（发布平台命令行工具）。可以沿用构建账户的登录，也可以在自建仓库设置 `AUTOEPICSEVEN_GITHUB_RELEASE_TOKEN`（发行密钥），授权目标仓库的内容读写权限。重新运行会补传缺少的附件；同名附件内容不同会报错，已公开版本保持原样。

自建执行器沿用蔚蓝档案项目的 `windows-build`（构建标签和远程主机别名）。Linux（执行器系统）需安装 Git（版本管理工具）、Node.js（脚本运行环境）和 OpenSSH（含远程连接和文件传输命令），并能通过该别名访问构建机。

Windows（构建机）需要 PowerShell 7（命令行）、pnpm 10.32.1（包管理器）、uv（后端依赖管理工具）和 tar（归档工具）。项目固定使用 Node.js 24.23.0（桌面构建环境），由包管理器准备。首次构建下载并校验 [PortableGit 2.56.1.2（便携版版本管理工具）](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2)，后续构建可复用缓存。

## 本地复现

在 64 位视窗系统的仓库根目录执行。使用 Git（版本管理工具）检出的源码，最后一个参数指定新的产物目录。桌面测试使用独立配置。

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

最后一步按当前提交和分支组装。可追加 `-UpdateBranch dev`（跟随开发分支）。本机预览若包含未提交的后端修改，更新时会保留修改并停止合并。
