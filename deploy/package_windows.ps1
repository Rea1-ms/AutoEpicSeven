param(
    [Parameter(Mandatory)][string]$OutputDirectory,
    [string]$DesktopDirectory,
    [string]$UpdateBranch
)

$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'The desktop package must be built with PowerShell 7 on Windows.' }

$pythonVersion = 'cpython-3.10.19-windows-x86_64-none'
& uv python install --no-bin --no-registry $pythonVersion
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$python = & uv python find --system --managed-python $pythonVersion
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$packageArgs = @((Join-Path $PSScriptRoot 'package_windows.py'), $OutputDirectory)
if ($DesktopDirectory) { $packageArgs += '--desktop-directory', $DesktopDirectory }
if ($UpdateBranch) { $packageArgs += '--update-branch', $UpdateBranch }
& $python -I -B @packageArgs
exit $LASTEXITCODE
