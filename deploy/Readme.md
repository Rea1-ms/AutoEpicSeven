# Windows deployment

## 原版便携包的发布检查

原版在写入压缩包前检查全部入包文件，写入后再核对归档、内部清单和更新通道。构建目录与源码目录分开时，向 build_alas.ps1（原版构建脚本）传入 -WorkRoot（本次任务的绝对根目录）。源码目录、临时工作目录和实际输出目录也会检查。

文件名和内容中的完整用户主目录、带账号的用户目录片段以及本次构建路径会被拒绝。普通单词中碰巧出现登录名可以通过。凭据、私密配置、数据库、原件来源和摘要仍按原规则检查。可用 python -I -B -S tests/release/workstation_cases.py（路径正反例）离线复核。

From the project root, run `python installer.py` to start the Windows installer. It applies the deployment settings for the repository, Python dependencies, desktop app and Android device connection.

To run AutoEpicSeven from a source checkout, follow the [source installation and web startup steps](../README_en.md#installation).

