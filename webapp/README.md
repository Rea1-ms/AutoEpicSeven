# 第七史诗桌面版

桌面窗口会在本机启动第七史诗网页服务，并提供任务栏进度和系统通知。使用源码调试窗口、运行测试，见同目录的 `contributing.md`（桌面开发说明）。

## 下载与启动

在[原版发行页](https://github.com/Rea1-ms/AutoEpicSeven/releases/tag/AES-alas-v0.0.1)下载 [AES-alas-v0.0.1-Windows-x64.zip（64 位视窗系统完整便携包）](https://github.com/Rea1-ms/AutoEpicSeven/releases/download/AES-alas-v0.0.1/AES-alas-v0.0.1-Windows-x64.zip)。解压到新的可写短路径，双击 `AutoEpicSeven.cmd`（桌面启动器）。包里带有桌面程序、解释器、运行依赖、识别模型、版本管理和安卓调试工具。离线可以打开界面。游戏需要自己准备安卓模拟器并联网登录。

| 游戏区服 | 支持的游戏语言 |
| --- | --- |
| 国服 | 简体中文 |
| 国际服 | 简体中文 |

各任务适配范围不同，按当前区服和语言设置任务。旧版换包时，请先退出程序、备份配置，再把自己的原版账号配置复制到新目录的 `config`（配置目录）。保留新包的部署设置，两版分目录使用。

## 自动更新

首次启动用包内文件建立本地版本库。每次启动检查更新，网络不可用时继续运行已安装的版本。默认每 5 分钟检查一次，也可以在更新页手动更新。只有目标提交在当前版本之后，且本地受管理的文件没有改动，才会切换版本。更新保留账号和部署配置，不会替换模拟器的调试工具。

原版发行包跟随公开仓库的 `release/alas`（原版更新分支）。发布更新时，构建提交和后续提交都要同步到这个公开分支。仅推送到自建平台，已安装的便携包收不到更新。

自动更新只替换依赖锁未改变的后端和资源。运行依赖、桌面程序或随包工具变更时，请备份配置并将新版完整包解压到新目录，按需复制原版账号配置。更新中断时请勿继续使用未完成的目录。桌面数据和社区登录信息保存在本包的 desktop-data（桌面数据目录），换包后需重新登录。若启动时提示端口被占用，请在部署配置中将 WebuiPort（网页端口）改为空闲端口后重启。

在 `config/deploy.yaml`（本机部署配置）将 `AutoUpdate`（自动更新）改成 `false`（关闭）可停用自动检查与启动更新。不要把便携包覆盖到开发仓库或旧调试包上。

## 原版发行构建

`.forgejo/workflows/aes-alas-windows.yml`（原版构建工作流）只处理原版更新分支和 `AES-alas-v0.0.1`（原版首发标签）这类与桌面版本完全一致的标签。自建执行器需有 Python 3.10（解释器）或更新版本、版本管理工具、脚本运行环境和远程连接工具。每次构建使用独立目录和缓存，先运行桌面测试，再组装压缩包、自检并记录提交和校验值。发行说明放在 `deploy/release-notes`（发行说明目录），文件名要与标签大小写一致。

分支和标签工作流只构建，不上传。正式导出前核对触发引用、解引用后的提交、公开更新分支及相应标签。本地预演可使用冻结提交。每次构建的压缩包单独验收，即使提交相同也不要用重建包代替原件。

独立复核时，从原件和实际说明分别计算 SHA-256（文件摘要）。正文按 UTF-8（统一编码）读入，统一为换行符并忽略末尾换行，保留其他空白。由复核方单独提供 AES_ALAS_APPROVED_RELEASE（独立核准值），用竖线依次连接标签、原版更新分支、完整提交、附件名、字节数、附件和正文的小写摘要。不要在构建步骤中生成核准值或从本批清单自动填入。

放行后在原目录单独执行 deploy/upload_alas.ps1（原版草稿脚本），传入 -Tag（原版标签）、-Commit（完整提交）和 -UploadApproved（确认已独审）。仅核验时用 -ValidateOnly（本地只读），不传放行开关。脚本复查包内文件、标签与公开分支，只允许创建草稿或向同一草稿补传匹配的附件。已有附件不会被覆盖，人工编辑或冲突会中止流程。公开和设置默认最新版另行确认。

便携版通过 toolkit/python.exe -I -m pip（包内解释器的包管理入口）检查环境，保留识别模型与版本管理工具，排除绑定构建目录的命令启动器。点击关闭并确认或选择托盘退出后，程序会等待其启动的本机服务退出。最小化和隐藏到托盘仍保留服务。

本地在干净的原版提交上用 PowerShell 7（命令行）复现。每次换一个新目录，执行前先确认构建机空闲。

原版的构建机和本地都要先独立备齐只读输入，目录与构建根分开。使用 deploy/alas_inputs.json（原件及分发对照表）和 deploy/alas_paths.json（固定上游路径对照表），不能从成品生成对照。缺件或摘要不同即停止。旧安装启动模板仍被拒绝，当前不能据此发布。

- flat（平铺目录）只放 79 份运行轮包、两份锁内源码和唯一构建工具 setuptools 79.0.1（构建工具轮包）。originals（原始分发目录）只放 20251209 批次 3.10.19 精简解释器及 0.13.12 的视窗 64 位依赖工具轮包。portable（便携工具目录）只放 2.56.1.2 的原始自解压版本工具。14 份路径校验原件中 11 份已在平铺目录，其余就是上述三件。
- bin/pnpm.exe（前端依赖工具 10.32.1）及 pnpm/nodejs/24.23.0/node.exe（脚本运行时）单独核摘要。另备 pnpm（锁定依赖存储，运行时单列）、electron（桌面运行时 22.3.4）、builder（打包辅助工具 2.6.0）。各组以相对目录名和文件摘要组成按键排序的紧凑对象，使用统一编码和转义后核整组摘要。只用已审清单对应的原始输入，不能混入使用后的可写缓存。准备解释器另置于可信的独立目录，使用同批完整标准库。
- 正式入口复制到新目录，核空解析缓存、显式来源和工具约束。源码沿用默认隔离，运行安装继续强制散列及复制。离线选项不证明全机断网或后端已强制校验。正式运行仍需独立核对工具和实际来源、动态要求、生成轮包和安装结果。

```powershell
$commit = git rev-parse HEAD
$ref = 'refs/tags/AES-alas-v0.0.1'
$job = "C:/Build/AES-alas/$([guid]::NewGuid())"
$inputs = 'C:/Inputs/AES-alas/v0.0.1'
python deploy/export_alas.py $ref $commit --local-preview --output $job
if ($LASTEXITCODE) { throw '导出失败' }
tar.exe --options hdrcharset=UTF-8 -xzf "$job/source.tar.gz" -C $job
if ($LASTEXITCODE) { throw '解压失败' }
pwsh.exe -NoProfile -NonInteractive -File "$job/deploy/build_alas.ps1" -Ref $ref -Commit $commit -OfflineKit "$inputs/kit" -BootstrapPython "$inputs/bootstrap/python.exe"
```

`artifacts`（产物目录）中的压缩包是发行附件，同目录的构建清单仅供校验。构建目录含缓存和自检副本，核验结束后可手动清理。

## 旧主分支便携包增量更新

以下增量流程仅用于主分支的旧构建。原版发行包从独立更新分支获取更新。

在 Forgejo（自建平台）单独运行“便携包增量更新”。默认选择 `preview`（试包），按 GitHub（公开仓库）主分支最近 5 个旧版本生成附件，保留 7 天。试包可用历史提交验证大小，不会上传到阿里云，也不需要先发桌面版。

正式发布前先把工作流合入自建平台的 `global-cn-update`（当前默认分支）。构建机沿用桌面构建的环境，另需安装支持按需获取文件的 Git（版本管理工具）。在仓库的操作设置中配置两项密钥和一个变量。

| 名称 | 用途 |
| --- | --- |
| `AES_GOC_OSS_ACCESS_KEY_ID`（访问标识） | 阿里云专用账号的访问标识。 |
| `AES_GOC_OSS_ACCESS_KEY_SECRET`（访问密钥） | 对应的访问密钥。 |
| `AES_GOC_ENABLED`（自动发布开关） | 设为 `true`（开启）后，每小时第 17 分钟检查一次，也可以手动选择 `publish`（发布）。 |

阿里云 OSS（对象存储）使用杭州的 `autoepicseven-base`（存储空间）。发布账号只需对 `pack/Rea1ms_AutoEpicSeven_master/portable/*`（便携包目录）读写对象。客户端需能公开读取该目录。原来供源码用户使用的更新地址保持不变。

公开仓库的 `master`（主分支）包含便携包更新代码后才开始发布。主分支有新提交就更新，不等桌面发行页发布。首次只有一个可用版本时只登记版本号。后续为最近 5 个兼容版本和上次发布的版本生成增量包，校验完所有文件再更新 `latest.json`（版本清单）。未覆盖的版本会从公开仓库更新。

构建机在 `C:/Build/AutoEpicSevenGoc`（增量构建目录）保留版本库缓存和每次试包、发布的产物。原有 `dev_tools/goc`（本机旧工具）继续由本地保管，工作流使用 `deploy/publish_goc.py`（增量打包和发布脚本）。

## 旧分支构建

`.forgejo/workflows/windows-build.yml`（桌面工作流）支持手动运行。推送到 `master`、`dev`、`global-cn-update`（主分支和开发分支）时只测试和打包。要准备发行，在两个平台推送指向同一提交的版本标签，先推 GitHub（发布平台），再推 Forgejo（自建平台）。标签以小写 v 开头，可使用英文字母、数字、点、下划线和短横线。标签构建成功后，压缩包会上传到发行草稿，由维护者确认后公开。

上传使用构建机上的 gh（发布平台命令行工具）。可以沿用构建账户的登录，也可以在自建仓库设置 `AUTOEPICSEVEN_GITHUB_RELEASE_TOKEN`（发行密钥），授权目标仓库的内容读写权限。重新运行会补传缺少的附件；同名附件内容不同会报错，已公开版本保持原样。

自建执行器沿用蔚蓝档案项目的 `windows-build`（构建标签和远程主机别名）。Linux（执行器系统）需安装 Git（版本管理工具）、Node.js（脚本运行环境）和 OpenSSH（含远程连接和文件传输命令），并能通过该别名访问构建机。

Windows（构建机）需要 PowerShell 7（命令行）、pnpm 10.32.1（包管理器）、uv（后端依赖管理工具）和 tar（归档工具）。项目固定使用 Node.js 24.23.0（桌面构建环境），由包管理器准备。首次构建下载并校验 [PortableGit 2.56.1.2（便携版版本管理工具）](https://github.com/git-for-windows/git/releases/tag/v2.56.1.windows.2)，后续构建可复用缓存。

## 开发预览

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
