param(
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit,
    [Parameter(Mandatory)][guid]$RunId
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'
$env:PYTHONNOUSERSITE = '1'
Set-Location -LiteralPath (Resolve-Path "$PSScriptRoot/../..")
if ($PWD.Path -ne 'C:\Build\AutoEpicSevenAlasioOffline') { throw '请在构建机的离线测试专用目录运行。' }
$head = git rev-parse HEAD
if ($LASTEXITCODE -or $head -ne $Commit) { throw '测试目录和触发提交不一致。' }
$changes = git status --porcelain --untracked-files=normal
if ($LASTEXITCODE -or $changes) { throw '测试目录有未提交的改动，请检查构建机。' }

# 单独保留中断的记录，不能把上次测试的结果作为本次报告上传。
$results = Join-Path $PWD 'screenshots/offline_test_results'
$destination = Join-Path $PWD "screenshots/$RunId"
if (Test-Path -LiteralPath $destination) { throw '本次测试的报告目录已存在。' }
if (Test-Path -LiteralPath $results) {
    Rename-Item -LiteralPath $results -NewName "interrupted-$([guid]::NewGuid())"
}
New-Item -ItemType Directory -Path $results | Out-Null
try {
    # 准备阶段失败时也保留对应提交和失败步骤。
    $progress = Join-Path $results 'progress.txt'
    Set-Content -LiteralPath $progress -Value "提交 $Commit" -Encoding utf8
    Add-Content -LiteralPath $progress -Value '准备解释器'
    $python = '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        uv venv --python 3.10.19 .venv
        if ($LASTEXITCODE) { exit $LASTEXITCODE }
    }
    & $python -B -c 'import sys; sys.exit(sys.version_info[:3] != (3, 10, 19))'
    if ($LASTEXITCODE) { throw '测试环境需要 Python 3.10.19。' }
    Add-Content -LiteralPath $progress -Value '检查截图标注'
    & $python -B -m dev_tools.testing.check_screenshot_annotations
    if ($LASTEXITCODE) { exit $LASTEXITCODE }

    Add-Content -LiteralPath $progress -Value '同步并检查锁定依赖'
    $env:UV_PROJECT_ENVIRONMENT = Join-Path $PWD '.venv'
    uv sync --locked --python $python --no-dev --group test
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    uv pip check --python $python
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Add-Content -LiteralPath $progress -Value '验证受控失败和设备隔离'
    & $python -B -m dev_tools.testing.check_offline_negative
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Add-Content -LiteralPath $progress -Value '运行离线全集'
    & $python -B -m dev_tools.testing.run_offline_tests --suite all --coverage --timeout-seconds 5400 --out "$results/all"
    if ($LASTEXITCODE) { exit $LASTEXITCODE }
    Add-Content -LiteralPath $progress -Value '全集通过'
} finally {
    Rename-Item -LiteralPath $results -NewName ($RunId.ToString())
}
