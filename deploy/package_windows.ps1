param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$DesktopDirectory,
    [string]$UpdateBranch
)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'The desktop package must be built with PowerShell 7 on Windows.' }

$pythonVersion = 'cpython-3.10.19-windows-x86_64-none'
$python = & uv python find --system --managed-python $pythonVersion 2>$null
if ($LASTEXITCODE -ne 0) {
    if ($UpdateBranch -eq 'release/alas') { throw '原版只接受已核验的离线解释器。' }
    & uv python install --no-bin --no-registry $pythonVersion
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    $python = & uv python find --system --managed-python $pythonVersion
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
if ($UpdateBranch -eq 'release/alas' -and (!$env:AES_ALAS_PYTHON -or
    [IO.Path]::GetFullPath($python) -ne [IO.Path]::GetFullPath($env:AES_ALAS_PYTHON))) {
    throw '原版解释器路径不符。'
}
$packageArgs = @((Join-Path $PSScriptRoot 'package_windows.py'), $OutputDirectory)
if ($DesktopDirectory) { $packageArgs += '--desktop-directory', $DesktopDirectory }
if ($UpdateBranch) { $packageArgs += '--update-branch', $UpdateBranch }
& $python -I -B @packageArgs
exit $LASTEXITCODE
