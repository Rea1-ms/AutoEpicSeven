# Run only inside a newly extracted export_alas.py snapshot.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Ref,
    [Parameter(Mandatory)][string]$Commit,
    [string]$OfflineKit,
    [string]$BootstrapPython,
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$version = (Get-Content -LiteralPath "$root/webapp/package.json" -Raw -Encoding utf8 | ConvertFrom-Json).version
$tag = "AES-alas-v$version"
if ($version -cnotmatch '^\d+\.\d+\.\d+$' -or $Ref -cnotin @("refs/tags/$tag", 'refs/heads/release/alas') -or
    $Commit -cnotmatch '^[0-9a-f]{40}$') { throw '原版构建引用或版本不符。' }
$asset = "$tag-Windows-x64.zip"
$notes = Join-Path $PSScriptRoot "release-notes/$tag.md"
if ((Get-ChildItem "$PSScriptRoot/release-notes" -File -Name) -cnotcontains "$tag.md") { throw '缺少同名发行说明。' }
$body = Get-Content -LiteralPath $notes -Raw -Encoding utf8
$url = "https://github.com/Rea1-ms/AutoEpicSeven/releases/download/$tag/$asset"
$links = [regex]::Matches($body, 'https://[^\s)]+/releases/download/[^\s)]+')
if ($links.Count -ne 1 -or $links[0].Value -cne $url) { throw '发行说明没有本版附件链接。' }
Write-Output "$Ref $Commit -> $asset"
if ($ValidateOnly) { return }
if (!$IsWindows -or $PSVersionTable.PSVersion.Major -lt 7) { throw 'Requires Windows PowerShell Core 7+' }
if ((Test-Path "$root/.git") -or (Test-Path "$root/tests") -or (Test-Path "$root/artifacts") -or
    (Test-Path "$root/webapp/node_modules") -or
    ((Get-Content "$root/portable.ref" -Encoding utf8) -join '|') -cne "$Commit|release/alas") {
    throw '请使用原版本次新导出的独立目录。'
}
if (!$OfflineKit -or !$BootstrapPython -or ![IO.Path]::IsPathFullyQualified($BootstrapPython) -or
    (Get-FileHash -LiteralPath $BootstrapPython).Hash -ne '816d29594f5101751de7d9a68a7818e6bcc0826213f956ae9824c16cede04a49') {
    throw '请指定原版只读离线输入和固定的准备解释器。'
}
# This script runs in a dedicated pwsh -File process. No inherited selectors,
# approvals, credentials, Node preload or user configuration reach the job.
$keep = 'SystemRoot','WINDIR','COMSPEC','PATHEXT','PROCESSOR_ARCHITECTURE','OS','COMPUTERNAME',
        'ProgramFiles','ProgramFiles(x86)','ProgramW6432','SystemDrive'
foreach ($key in [Environment]::GetEnvironmentVariables().Keys) {
    if ($key -notin $keep) { [Environment]::SetEnvironmentVariable($key,$null,'Process') }
}
$cache = Join-Path $root '.cache-alas'
$env:PATH = "$PSHOME;$env:SystemRoot\System32;$env:SystemRoot"
$plan = & $BootstrapPython -I -B -S "$PSScriptRoot/prepare_alas.py" $OfflineKit
if ($LASTEXITCODE -or !$plan) { throw '原版离线输入校验失败。' }
function Set-AlasInputs([string]$Plan) {
    $settings = $Plan | ConvertFrom-Json -AsHashtable
    foreach ($key in $settings.Keys) { [Environment]::SetEnvironmentVariable($key,$settings[$key],'Process') }
    foreach ($item in @{UV_FIND_LINKS='flat';AES_ALAS_ORIGINALS='originals';AES_BUILD_CACHE='portable';
                         UV_BUILD_CONSTRAINT='build-constraint.txt';UV_CACHE_DIR='uv'}.GetEnumerator()) {
        $expected = Join-Path $cache $item.Value
        if ($settings[$item.Key] -cne $expected -or !(Test-Path -LiteralPath $expected)) {
            throw '原版独立依赖交接路径不符。'
        }
    }
}
Set-AlasInputs $plan
$env:PATH = "$cache\pnpm\nodejs\24.23.0;$cache\bin;$env:PATH"
$env:NUMBER_OF_PROCESSORS = '1'
$env:POWERSHELL_UPDATECHECK = 'Off'
$env:POWERSHELL_TELEMETRY_OPTOUT = '1'
$env:ELECTRON_CACHE = "$cache/electron"
$env:ELECTRON_BUILDER_CACHE = "$cache/builder"
$env:electron_config_cache = "$cache/electron"
$env:npm_config_store_dir = "$cache/pnpm"
$env:npm_config_cache_dir = "$cache/pnpm-cache"
$env:CI = 'true'
$env:PYTHONUTF8 = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
$env:OPENCV_FOR_THREADS_NUM = '1'
$env:VITEST_MIN_THREADS = '1'
$env:VITEST_MAX_THREADS = '1'
function Invoke-DesktopCommand {
    & "$cache/bin/pnpm.exe" @args
    if ($LASTEXITCODE) { throw "桌面步骤失败 $args ($LASTEXITCODE)" }
}
Push-Location "$root/webapp"
try {
    Invoke-DesktopCommand --version
    Invoke-DesktopCommand install --offline --frozen-lockfile --store-dir "$cache/pnpm" --child-concurrency 1
    Invoke-DesktopCommand exec node --version
    Invoke-DesktopCommand run test:runtime
    Invoke-DesktopCommand run test:main
    Invoke-DesktopCommand run test:preload
    Invoke-DesktopCommand run compile
} finally {
    Pop-Location
}
& pwsh.exe -NoProfile -NonInteractive -File "$PSScriptRoot/package_windows.ps1" -OutputDirectory "$root/artifacts" -UpdateBranch release/alas
if ($LASTEXITCODE) { throw "便携包自检失败 ($LASTEXITCODE)" }
$path = "$root/artifacts/$asset"
Move-Item -LiteralPath "$root/artifacts/AutoEpicSeven-Windows-x64.zip" -Destination $path -ErrorAction Stop
[ordered]@{
    tag = $tag
    commit = $Commit
    branch = 'release/alas'
    asset = $asset
    bytes = (Get-Item $path).Length
    sha256 = (Get-FileHash $path).Hash.ToLowerInvariant()
    notes = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData(
        [Text.Encoding]::UTF8.GetBytes($body.Replace("`r`n","`n").TrimEnd("`n")))).ToLowerInvariant()
} | ConvertTo-Json | Tee-Object -FilePath "$root/artifacts/alas-manifest.json"
