# Run only inside a newly extracted export_alas.py snapshot.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Ref,
    [Parameter(Mandatory)][string]$Commit,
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
$cache = "$root/.cache-alas"
$env:UV_CACHE_DIR = "$cache/uv"
$env:AES_BUILD_CACHE = "$cache/portable"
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
    & pnpm @args
    if ($LASTEXITCODE) { throw "桌面步骤失败 $args ($LASTEXITCODE)" }
}
Push-Location "$root/webapp"
try {
    Invoke-DesktopCommand --version
    Invoke-DesktopCommand install --frozen-lockfile --store-dir "$cache/pnpm" --child-concurrency 1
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
