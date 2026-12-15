# Windows（视窗系统）安装版与便携版构建

发行包包含游戏工程、完整的 64 位 CPython 3.10（便携运行时）以及 Alasio（自动化框架）的网页界面和桌面程序。

## AES-alasio（迁移版公开体验）

适用于 Windows x64（64 位系统）。支持国服与国际服简体中文，社区签到仅限国服。完整便携包包含游戏程序、素材、识别模型、网页及桌面端。原版、安装器试验包和本版分开存放。首发不使用轻量包、自动更新或安装器差分文件。

发布标签使用 AES-alasio-v0.0.1（迁移版首发），版本取自 pyproject.toml（项目声明）。在干净检出目录用下列命令预演，确认构建机空闲且获准后再将 Check（检查）改为 Build（构建）。每次使用新的构建目录。源码和输出均建议使用短路径，避免系统路径长度限制。子模块可通过 HTTPS（加密连接）匿名检出。

```powershell
pwsh -File deploy/Windows/ci-alasio-release.ps1 -Commit (git rev-parse HEAD) -Tag AES-alasio-v0.0.1 -BuildRoot D:/Build/AES-alasio/001 -Mode Check
```

构建目录下按标签保存组装目录和两件附件。远端工作流只接受指向迁移分支当前提交的迁移版标签，只构建并保存附件。构建机不需要公开发布授权。复核后保留原压缩包和原校验文件，不要重新生成。

独立复核人另行提供 UTF-8（统一编码）的 JSON（结构化文本）核准文件，放在构建目录之外。字段均为字符串。仓库 repository 为 Rea1-ms/AutoEpicSeven，分支 branch 为 porting-to-alasio，标签 tag 和提交 commit 对应所审版本，结论 decision 为 approved（同意发布）。asset 和 checksum 分别填写完整压缩包名和校验文件名。asset_sha256、checksum_sha256 和 notes_sha256 分别填写这两件附件与已提交发布说明的文件摘要，均用小写。核准文件本身的摘要由复核人另行传达，不能从构建目录取值。

核准文件使用无字节序标记的单个对象，只接受上面十个字段，大小写须一致。缺项、额外字段、重复字段、数组、注释和模拟标记都会被拒绝。复核人应当通过独立渠道提供文件摘要，脚本只能核对内容和摘要是否一致，不能鉴别复核人身份。测试使用无法检出的全零提交和本地模拟接口，不使用真实附件生成测试授权。

独立复核通过且获得放行后，复用原构建目录。使用 Upload（上传）模式并传入 -ApprovalFile（核准文件）和 -ApprovalSha256（核准文件摘要）。先核对公开迁移分支和标签解引用、依赖、正文、完整文件索引及两件原附件。仅在无同名发布或草稿时新建体验版草稿。每次写入前重新核实公开来源和本次草稿编号、正文及已传附件，发现冲突时停止，保留现场。保持预发布状态，不改变仓库默认最新版。

组装和上传都读取当前检出的 alasio-runtime-policy.json（便携运行库规则）。复制时按相对目录过滤自测、演示、基准、示例模型和调试符号，保留有导入依赖的 testing（测试辅助模块）。组装完桌面后和上传前分别检查八个识别模型、两份证书包及八个虚拟环境模板。新增依赖或升级版本后需复核目录、运行导入和实包内容，不直接编辑成品。

复核时先去掉 toolkit/（运行库根目录）前缀，再按依赖的发行记录、文件用途和导入关系逐项判断。单独运行的基准脚本、开发发布工具、测试夹具和链接器中间文件不随包提供。保留模型转换器需要的基准助手、框架预览、统计函数、命令行接口使用的演示模块和许可证。目录或文件名含有测试、示例或基准字样时，仍须核实引用。

组装和上传两端对必要文件使用相同的长度下限。必要的可执行文件和动态库至少 4096 字节，检查文件头位置、签名、架构和节表边界，虚拟环境中的两个启动模板也要检查。运行库内的设备桥可能是 32 位程序。结构检查不能证明可运行，仍需核对完整索引、独审摘要及新包启动。

首次打开前，可在新解压的程序根目录执行第一条命令验证。第二条命令用于迁移旧版同系列配置，两个目录必须分开，先退出桌面程序并备份。启动过的新目录不能作为目标。如果配置有变化或新目录无法保留文件权限，迁移会停止。失败时保留原目录和本次临时副本，请妥善保管，重试时换用新解压目录。停用时关闭程序并将完整目录移到备份位置，配置和日志随目录保留。

```powershell
.\toolkit\python.exe -I -B deploy/Windows/alasio_portable.py verify
.\toolkit\python.exe -I -B deploy/Windows/alasio_portable.py migrate D:/AES-alasio-old
```

### 体验版的隔离验收

1. 在已获准且不带网络适配器的全新客体中，只读映射仅含两件附件的目录。禁用剪贴板和外设共享。确认无外网接口、开发环境或源码，按独立记录逐件核对摘要，再在客体本地解压。全程不连接设备或账号。
2. 从正式桌面入口首次设置简体中文，核对国服、国际服的设备、游戏设置和日常页，社区仅显示国服。记录桌面及后端进程关系和 22679 的监听归属。正常关闭、立即重开、启动中关闭和重复关闭后都核实端口和进程已释放。仅在空闲端口用自有进程模拟冲突，确认未打开业务页面。
3. 另在模拟环境用完整同通道旧副本和未打开的新目录验证迁移。首发没有更早公开版时注明所用的内部候选及摘要。用旧副本实际界面创建模拟配置，更改主题、区服和语言，重开旧副本确认可读，再正常退出。记录四个数据库、配置、旁文件、权限、属性和内容摘要，迁移后先比对，再从新目录启动核实原选项。程序重开后只核对逻辑值和数据库完整性，避免把正常运行写入误判为丢失。停用后移到保留位置，复核四库和原目录。
4. 异版、权限差异、复制中断和切换失败分别使用新目标，保留全部暂存副本和新模板。核实失败后不会读取暂存数据。没有独立断网客体或真实可读的模拟配置时，单独记录缺项。

## 内部安装器与便携版试包

手动构建时，在仓库的 Actions（工作流）页打开「Windows 安装版与便携版构建」，选择迁移分支。下列内部试包与公开体验版分开，不能作为正式附件上传。

构建成功后，在本次运行的工件区域下载 `AutoEpicSeven-Windows-x64`（64 位便携版）。从中取出并完整解压 `AutoEpicSeven-Windows-x64.zip`（发行压缩包），进入 `AutoEpicSeven-<游戏提交号>` 目录，双击 `toolkit\WebApp\AES.exe`（桌面启动程序）。构建到上传工件为止，正式发布版本另行创建。

工作流中的 `windows-build`（构建节点）通过同名 SSH（远程连接）别名，从 Linux（执行器系统）调用 Windows 构建机。每次运行在 `C:\Build\AES-alasio-preview\<运行标识>` 使用独立目录，并核对检出的游戏提交号与触发构建的提交号一致。上传成功后，这次构建的源码副本、依赖和展开目录仍保留在构建机上，确认工件可用后可手动清理。

安装版在单独的 `AutoEpicSeven-Windows-x64-Installer` 工件中。首次安装只运行其中的 `AutoEpicSeven-版本号-x64-setup.exe`。安装时可以选择范围和目录；完成页可直接打开程序。以后从开始菜单打开 AutoEpicSeven 即可启动，单独检查更新使用开始菜单中的 AutoEpicSeven Update。卸载会保留当前账户的配置、数据库和日志。

## 在本机打包

使用 64 位 Windows，在构建账户下准备 PowerShell 7.3 或以上（命令行）、Git（版本管理工具）、Node.js 24.15 或以上的 24.x 版本（前端运行环境）、pnpm 10 或以上（前端包管理器）、uv（依赖管理工具）和系统自带的 tar.exe（归档工具）。从已提交且受版本控制的文件没有改动的游戏仓库根目录运行：

```powershell
pwsh -File .\deploy\Windows\package_forgejo.ps1
```

在 PyCharm（开发工具）里选「AES · 重打安装包（复用已组装工程）」，会选择最近包含 `AES.exe` 的组装工程，在 `build\local-setup-<时间>\artifacts` 生成安装包。旧工程需先完整构建。终端对应命令是 `pwsh -File .\.idea\aes-build.ps1 -Task installer`。手动指定工程时，使用 `package_installer.ps1 -ReleasePath <工程目录> -OutputRoot <新输出目录>`，保留同级的 `<工程目录名>-source.zip`。

需要重新组装时，选「AES · 构建桌面便携版」或「AES · 构建安装版与便携版」。这两个入口使用当前游戏提交和其中的依赖锁，工作区有改动也能构建；未提交的游戏代码不会进入包内。终端可以使用 `package_forgejo.ps1 -UseCommittedSource`，再加 `-WithInstaller` 同时产出安装版。构建机仍要求干净的检出。

安装版随包提供完整 64 位 Python 3.10 和已安装的锁定依赖。首次启动由随包 uv 离线同步和校验，不从网络取依赖；已有同一运行时载荷时直接复用。账号数据库、部署密码、日志和截图在当前用户应用数据目录的 `AutoEpicSeven\game\user` 下，与安装程序分开。安装版由外层启动器处理更新；便携版仍从原桌面入口启动。

安装版和便携版的桌面界面使用 `%APPDATA%\AutoEpicSeven Desktop` 保存浏览器状态和缓存。旧的 `%APPDATA%\alasio` 也可能由原版框架使用，新版不迁移或删除该目录。账号配置、部署密码和运行日志继续从原位置读取。覆盖更新便携版时，现有指向 `Alasio.exe` 的快捷方式仍可用；新解压目录使用 `AES.exe`。

**发布安装版更新**：先提高 `deploy/Windows/installer/package.json` 的版本号，再构建。将安装程序和同名 `.blockmap`（差分索引）放入同一个发布目录，最后上传 `aes-installed.yml`（版本清单）。保留旧版本的索引；下载服务需支持分段请求，旧安装包不可用或差分校验失败时会回退到完整下载。默认目录是 GitHub 仓库 Rea1-ms/AutoEpicSeven 的固定发布标签 `aes-windows`；其他下载服务在构建时通过 `AES_UPDATE_URL` 指定无凭据的 HTTPS 目录。工作流只上传工件，不发布，不会让客户端自动看到新版本。

本地运行配置会查找 WinGet（系统包管理器）链接以及当前用户和系统的命令路径，并在日志中列出实际使用的工具。网页和桌面端分别按自己的锁文件安装。使用 pnpm 11 或以上时，旧框架声明的依赖构建许可只在本次打包副本内转换为新版格式。

默认输出为 `build\forgejo\<运行标识>\artifacts\AutoEpicSeven-Windows-x64.zip`。完成后日志会显示文件路径和 SHA-256（压缩包校验值）。每次运行都会使用新目录。

本地默认将便携运行时压缩包、网页和桌面端产物缓存在 `build\cache`。再次点击「构建桌面便携版」或运行同一条命令即可复用。只改游戏代码时，脚本仍检出锁定的框架提交，但跳过网页和桌面端的依赖安装与编译。框架提交、Node 或 pnpm 版本、构建脚本及相关前端环境变量变化时重新构建。每次读取缓存都会校验文件摘要；未写完或损坏的文件保留在原处，不参与组装。

每次都在新目录解压运行时、安装游戏依赖并重新生成完整发行包。手动指定的 `-PortablePythonPath`（便携运行时目录）仍优先使用。传 `-NoCache` 可以跳过本次共享缓存的读写；传 `-CacheRoot D:\BuildCache\AES` 可以指定缓存目录。显式设置 `-BuildRoot`（输出目录）时默认不共享缓存，现有远程工作流保持隔离。缓存可在构建结束后手动清理。

脚本从 `python-build-standalone`（独立运行时发行项目）下载固定版本的 64 位 CPython 3.10.20，校验归档的 SHA-256 后解压。已有完整的 64 位便携 CPython 3.10 时，可以把 `AES_PORTABLE_PYTHON`（运行时目录环境变量）设为包含 `python.exe` 的目录；远程构建时设在 Windows 构建账户上。

完整构建使用游戏提交的 `uv.lock`（依赖锁文件）自动构建网页和桌面端，并装入同一版本的框架后端。只有重打安装包的入口会直接复用旧网页。需要打入新的框架功能时，先将框架提交推送到 `aes`（框架迁移分支），再用依赖管理工具更新游戏锁文件，随游戏提交一起构建。最终采用的两个提交号都能在包内的 `release-manifest.json`（发行清单）中查到。构建时会装入游戏图标，支持品牌配置的框架版本将桌面名称显示为 AES。

以下分步命令用于分别构建网页、桌面端或复用已经生成的文件。

## 1. 构建实际前端

先在 Alasio 仓库的 `frontend` 目录构建实际界面。发行包中的后端按资源清单读取网页文件。

```powershell
pnpm install --frozen-lockfile
pnpm check
pnpm build
```

构建结果应位于 `frontend/build`，并至少包含 `index.html` 和 `_app` 目录。

## 2. 构建桌面端外壳

先在 Alasio 仓库的 `webapp` 目录完成检查和构建。依赖安装与 pnpm 12 的构建脚本许可见该目录下的 `BUILDING.md`。

```powershell
pnpm install --frozen-lockfile
pnpm check
pnpm build
pnpm exec electron-builder --win dir
```

构建结果应位于 `webapp/release/win-unpacked`，并至少包含 `Alasio.exe` 和 `resources/app.asar`。

`pnpm build` 会校验内容安全策略和桌面归档，完成后再运行 electron-builder 生成展开目录。

## 3. 组装发行目录

回到 AutoEpicSeven 仓库，在两个仓库的受版本控制改动均已提交后执行。用于构建前端和桌面端的
Alasio 提交还必须已经推送到 `origin/aes`：

```powershell
pwsh -File .\deploy\Windows\build_release.ps1 `
  -WebAppPath D:\Files\Python\Alasio\webapp\release\win-unpacked `
  -FrontendPath D:\Files\Python\Alasio\frontend\build `
  -PortablePythonPath D:\Files\Python\AutoEpicSeven-test-pack\toolkit
```

`PortablePythonPath` 必须指向包含 `python.exe`、完整标准库和动态库的 64 位 CPython 3.10.x 目录，且不能包含旧的 `WebApp`。脚本只复制该目录，不会修改作为来源的便携运行时。

复制完成后，脚本通过 `uv export --frozen` 从现有 `uv.lock` 导出依赖，再通过随包的 `uv.exe` 同步发行目录内的第三方包，不会修改锁文件，也不会让 uv 提供 Python 本体。

默认输出为 `build/release/AutoEpicSeven-<提交号>`。同名输出已存在时脚本会停止，不会清理或覆盖旧产物；可通过 `-ReleaseName` 指定新名称。

游戏源码归档排除环境变量文件、`config/deploy.yaml`（实际部署配置），以及配置目录下各账号的数据库和数据库附属文件。两个部署模板会保留，首次运行可据此生成实际配置。

`FrontendPath` 指向 Alasio 已构建的 `frontend/build`。组装时，网页复制到
`toolkit/Lib/site-packages/alasio/deploy_data/frontend`，框架会生成同级资源清单
`frontend-manifest.pack`。迁移版先用锁定依赖目录中的编码器生成清单，再筛选便携运行库。
开发工具和组装脚本不随迁移版分发。筛选后的解释器另起进程，核对框架提交、清单版本、
校验值、文件集合、逐项内容和首页实际引用的脚本响应。两个阶段都限制在各自的便携目录，
无需设置开发环境路径。缺少编码器时检查锁定依赖的安装结果，不要把开发目录补进成品。
组装和上传对必需程序按用途核对架构，只有安卓桥接程序可以使用 32 位版本。
桌面端和框架更新器使用同一份 `app.asar`。

`WebAppPath` 和 `FrontendPath` 必须来自同一个 Alasio 仓库。组装脚本拒绝未提交的已跟踪改动，
并核对已安装框架与前端源码的提交号。两侧源码提交号都会写入发行清单。

## 4. 更新并启动现有发行目录

先关闭 AutoEpicSeven 和 Alasio 桌面端，再从新发行目录运行更新脚本。新版脚本支持第 2 版和第 3 版发行清单。

```powershell
pwsh -File .\deploy\Windows\update_release.ps1 `
  -InstallPath D:\Apps\AutoEpicSeven `
  -PackagePath D:\Downloads\AutoEpicSeven-new
```

更新脚本只覆盖程序文件，保留旧版本独有的文件、实际部署配置和配置目录下各账号的数据库及附属文件。复制前后会核对受保护文件的 SHA-256（文件摘要）、ACL（访问权限）和文件属性。新发行目录如果意外包含这些用户数据，脚本会在复制前报错。

复制前还会读取 `release-manifest.json`，确认目录来自 AutoEpicSeven 的完整发行流程，校验两侧
源码提交号，并核对便携 Python、uv、锁文件、实际前端、桌面端程序和 `app.asar` 的 SHA-256。
文件不完整或内容与清单不符时不会开始更新。

更新完成后只从桌面端入口启动：

```powershell
.\toolkit\WebApp\AES.exe
```

不要直接运行 `toolkit/python.exe gui.py`。后者只启动后端，不会建立桌面端认证和窗口生命周期；
重复启动还可能占用配置中的端口，导致桌面端后端启动失败。

## 5. 当前验证记录

2026-12-06 在本机用自动打包脚本验证了游戏 `b38d3e70`、框架 `0a9fa32d` 和 64 位便携运行时 3.10.20。随包后端能返回首页与脚本，便携运行时可导入文字识别库，包内有 8 个识别模型。压缩包内 15,869 个文件均通过完整性检查，未含实际部署配置、账号数据库或环境变量文件。这次验证范围是本地组装和工件，远程构建节点尚待首次运行。

2026-09-13 已完成一次完整发行回归：

- `build_release.ps1` 自动装入并校验实际前端、桌面端和便携 CPython；不再需要手动复制前端。
- `update_release.ps1` 更新测试安装目录后，原有 `deploy.yaml`、`aes.db` 和 `gui.db` 的内容、
  Windows ACL 与文件属性均保持不变。
- 桌面端能够读取原端口、密码和任务配置；圣域日常任务已在模拟器中完整运行成功。
- Alasio 桌面端已修正顶部拖拽区域：语言、主题和左侧配置卡可以点击，中部标题空白区仍可拖动窗口。

后续仍需按任务分批进行实机回归。
