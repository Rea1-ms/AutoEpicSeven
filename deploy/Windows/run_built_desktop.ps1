#requires -Version 7.3
[CmdletBinding(SupportsShouldProcess)]
param([switch]$Inspect)

$ErrorActionPreference = 'Stop'
$root = Join-Path $PSScriptRoot '../../build/forgejo'
$zip = Get-ChildItem -Path "$root/*/artifacts/AutoEpicSeven-Windows-x64.zip" -File -ErrorAction SilentlyContinue |
    Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1
if (-not $zip) { throw 'No completed local package found. Run package_forgejo.ps1 first.' }
$assembly = Join-Path $zip.Directory.Parent.FullName 'assembly'
$manifests = @(Get-ChildItem -Path "$assembly/AutoEpicSeven-*/release-manifest.json" -File)
if ($manifests.Count -ne 1) { throw "Expected one assembled release in $assembly" }
$manifest = Get-Content -Raw -LiteralPath $manifests[0].FullName | ConvertFrom-Json
$exe = if ($null -eq $manifest.webapp_executable) { 'Alasio.exe' } else { [string]$manifest.webapp_executable }
if ($exe -cnotin @('AES.exe', 'Alasio.exe')) { throw 'Unexpected desktop executable in the release manifest.' }
$app = Get-Item -LiteralPath (Join-Path $manifests[0].DirectoryName "toolkit/WebApp/$exe")
$project = $app.Directory.Parent.Parent.FullName
$launch = @{ FilePath = $app.FullName; WorkingDirectory = $project; PassThru = $true }
if ($Inspect) { $launch.ArgumentList = '--inspect=127.0.0.1:9229' }
if ($PSCmdlet.ShouldProcess($app.FullName, 'Start desktop application')) {
    $process = Start-Process @launch
    $process.WaitForExit()
    exit $process.ExitCode
}
