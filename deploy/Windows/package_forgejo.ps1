#requires -Version 7.3
[CmdletBinding()]
param(
    [ValidatePattern('^AES-alasio-v\d+\.\d+\.\d+$')]
    [string]$AlasioTag,
    [string]$BuildRoot,
    [string]$CacheRoot,
    [switch]$NoCache,
    [switch]$WithInstaller,
    [switch]$UseCommittedSource,
    [string]$PortablePythonPath = $env:AES_PORTABLE_PYTHON,
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string]$ExpectedCommit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (-not $IsWindows) { throw 'Run this build on Windows x64.' }
if ($AlasioTag -and ($WithInstaller -or $UseCommittedSource -or -not $ExpectedCommit -or -not $BuildRoot)) {
    throw 'Use ci-alasio-release.ps1 with a clean checkout and an isolated output directory.'
}

# GUI and SSH sessions may not yet have the WinGet links directory on PATH.
$links = @(
    (Join-Path $env:LOCALAPPDATA 'Microsoft/WinGet/Links')
    (Join-Path $env:ProgramFiles 'WinGet/Links')
) | Where-Object { Test-Path -LiteralPath $_ -PathType Container }
if ($links) { $env:Path = (@($links) + $env:Path) -join [IO.Path]::PathSeparator }
foreach ($tool in 'git', 'node', 'uv', 'tar.exe') {
    if (-not (Get-Command $tool -CommandType Application -ErrorAction SilentlyContinue)) {
        throw "Required tool $tool was not found on PATH for this PowerShell process."
    }
}
$pnpm = Get-Command pnpm -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $pnpm) { throw 'pnpm not found on PATH or in the WinGet links directories.' }
$pnpmVersion = (& $pnpm.Source --version).Trim()
if ($pnpmVersion -notmatch '^(\d+)\.') { throw "Unexpected pnpm version: $pnpmVersion" }
$pnpmMajor = [int]$Matches[1]
if ($pnpmMajor -lt 10) { throw "pnpm 10 or newer is required; found $pnpmVersion." }
Write-Host "Using pnpm $pnpmVersion ($($pnpm.Source))"

$game = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
. "$PSScriptRoot/build_cache.ps1"
. "$PSScriptRoot/build_brand.ps1"
# Local builds share inputs. An explicitly supplied BuildRoot (including CI)
# stays isolated unless the caller explicitly provides a shared cache.
if (-not $CacheRoot -and -not $BuildRoot) { $CacheRoot = Join-Path $game 'build/cache' }
if ($NoCache) { $CacheRoot = $null }
if ($CacheRoot) { $CacheRoot = [IO.Path]::GetFullPath($CacheRoot) }
$gameCommit = (git -C $game rev-parse HEAD).Trim()
if ($ExpectedCommit -and $ExpectedCommit -ne $gameCommit) {
    throw "Checked out game commit $gameCommit, expected $ExpectedCommit."
}
if ($UseCommittedSource -and $ExpectedCommit) {
    throw 'UseCommittedSource is for local builds. CI requires a clean checkout.'
}
if (-not $UseCommittedSource -and (git --no-optional-locks -C $game status --porcelain --untracked-files=no)) {
    throw 'The release is built from a committed game checkout. Tracked files have local changes.'
}
if ($UseCommittedSource) {
    Write-Host "Using the committed game snapshot $gameCommit; local game edits are excluded."
}
$lock = git -C $game show "${gameCommit}:uv.lock" | Out-String
$pins = [regex]::Matches($lock, '(?m)^source = \{ git = "(https://github\.com/Rea1-ms/Alasio\.git)\?branch=aes#([a-f0-9]{40})" \}\r?$')
if ($pins.Count -ne 1) { throw 'Expected one Alasio aes Git revision in uv.lock.' }
$frameworkUrl = $pins[0].Groups[1].Value
$frameworkCommit = $pins[0].Groups[2].Value

if (-not $BuildRoot) {
    $BuildRoot = Join-Path $game ('build/forgejo/' + [guid]::NewGuid().ToString('N'))
}
$BuildRoot = [IO.Path]::GetFullPath($BuildRoot)
$framework = Join-Path $BuildRoot 'alasio'
$assembly = Join-Path $BuildRoot 'assembly'
$artifacts = Join-Path $BuildRoot 'artifacts'
foreach ($path in @($framework, $assembly, $artifacts)) {
    if (Test-Path -LiteralPath $path) { throw "Choose a new BuildRoot. Output already exists at $path" }
}
New-Item -ItemType Directory -Path $BuildRoot -Force | Out-Null

if (-not $PortablePythonPath) {
    $PortablePythonPath = & "$PSScriptRoot/get_portable_python.ps1" -Destination (Join-Path $BuildRoot 'runtime') -CacheRoot $CacheRoot
}
$portablePython = Join-Path $PortablePythonPath 'python.exe'
if (-not (Test-Path -LiteralPath $portablePython -PathType Leaf)) {
    throw "Missing complete portable CPython 3.10 x64 at $PortablePythonPath"
}

Write-Host "Building game $gameCommit with Alasio $frameworkCommit"
Write-Host 'The frontend and desktop are built from the framework revision in the game lockfile.'
git clone --no-checkout --single-branch --branch aes $frameworkUrl $framework
git -C $framework checkout --detach $frameworkCommit

# Svelte's prepare hook rewrites tracked translation fixtures on Windows.
# Build an archive of the locked commit in a fresh directory inside its clone.
# The assembler can still verify the commit and its clean tracked sources.
$buildSource = Join-Path $framework 'build-source'
New-Item -ItemType Directory -Path $buildSource | Out-Null
$sourceTar = Join-Path $BuildRoot 'alasio-source.tar'
git -C $framework archive --format=tar "--output=$sourceTar" $frameworkCommit
tar.exe -xf $sourceTar -C $buildSource
$env:VITE_DESKTOP_NAME = 'AES'
$env:VITE_DESKTOP_APP_ID = 'org.autoepicseven.desktop'
if (-not (Test-Path -LiteralPath "$buildSource/webapp/shared/branding.ts" -PathType Leaf)) {
    Write-Warning 'The locked framework predates configurable desktop names. Its shell still shows Alasio.'
}

# Both projects have their own lockfile. pnpm 11+ moved native build
# approvals out of package.json. Adapt only the archived build inputs.
if ($CacheRoot) {
    $recipeFiles = @($PSCommandPath, "$PSScriptRoot/build_cache.ps1", "$PSScriptRoot/build_brand.ps1",
        "$game/community/desktop/aes-entry.cjs", "$game/community/desktop/community.cjs",
        "$game/webapp/buildResources/icon.png", "$game/webapp/buildResources/icon.ico")
    $recipe = (Get-FileHash -LiteralPath $recipeFiles).Hash -join ':'
    $key = Get-AesFrameworkCacheKey $frameworkCommit (node -p "process.version+'-'+process.platform+'-'+process.arch") $pnpmVersion $recipe
}
foreach ($part in @('frontend', 'webapp')) {
    Push-Location (Join-Path $buildSource $part)
    try {
        $cacheDir = $null
        $output = if ($part -eq 'frontend') { 'build' } else { 'release/win-unpacked' }
        if ($CacheRoot) {
            $cacheDir = Join-Path $CacheRoot "$part/$key"
            $cached = Find-AesArchive $cacheDir
            if ($cached) {
                Write-Host "Reusing verified $part build: $cached"
                tar.exe -xf $cached
                continue
            }
        }
        Set-AesBuildBrand $part $game
        if ($pnpmMajor -ge 11 -and -not (Test-Path -LiteralPath 'pnpm-workspace.yaml')) {
            $pkg = Get-Content -Raw -LiteralPath 'package.json' | ConvertFrom-Json -AsHashtable
            if ($pkg['pnpm'] -and $pkg['pnpm']['onlyBuiltDependencies']) {
                $policy = @('packages:', '  - "."', 'allowBuilds:')
                foreach ($dep in $pkg['pnpm']['onlyBuiltDependencies']) {
                    $policy += '  ' + (ConvertTo-Json -InputObject $dep -Compress) + ': true'
                }
                Set-Content -LiteralPath 'pnpm-workspace.yaml' -Value $policy -Encoding utf8NoBOM
            }
        }
        & $pnpm.Source install --frozen-lockfile
        & $pnpm.Source run build
        if ($part -eq 'webapp') {
            foreach ($asset in @('index.js', 'aes-entry.cjs', 'community.cjs')) {
                if (-not (Test-Path -LiteralPath "dist/main/$asset" -PathType Leaf)) {
                    throw "Missing desktop entry: $asset"
                }
            }
            & $pnpm.Source exec electron-builder --win --x64 --dir --publish never `
                --config.productName=AES --config.executableName=AES --config.appId=org.autoepicseven.desktop
        }
        if ($cacheDir) {
            $required = if ($part -eq 'frontend') { 'index.html', '_app' } else { 'AES.exe', 'resources/app.asar' }
            foreach ($item in $required) {
                if (-not (Test-Path -LiteralPath (Join-Path $output $item))) { throw "Incomplete ${part} build: $item" }
            }
            $pending = New-AesPendingArchive $cacheDir
            tar.exe -cf $pending $output
            $saved = Publish-AesArchive $pending
            Write-Host "Cached $part build: $saved"
        }
    }
    finally { Pop-Location }
}

$name = if ($AlasioTag) { "$AlasioTag-x64" } else { 'AutoEpicSeven-' + $gameCommit.Substring(0, 8) }
$sourceOptions = @{}
if ($AlasioTag) { $sourceOptions.AlasioTag = $AlasioTag }
if ($UseCommittedSource) { $sourceOptions.SourceCommit = $gameCommit }
& "$PSScriptRoot/build_release.ps1" -WebAppPath (Join-Path $buildSource 'webapp/release/win-unpacked') `
    -FrontendPath (Join-Path $buildSource 'frontend/build') -PortablePythonPath $PortablePythonPath `
    -OutputRoot $assembly -ReleaseName $name @sourceOptions
$manifestFile = Join-Path $assembly "$name/release-manifest.json"
$manifest = Get-Content -Raw -LiteralPath $manifestFile | ConvertFrom-Json
if ($manifest.project_commit -ne $gameCommit -or $manifest.alasio_commit -ne $frameworkCommit) {
    throw 'The assembled release manifest does not match the two source commits.'
}

New-Item -ItemType Directory -Path $artifacts | Out-Null
$archive = Join-Path $artifacts $(if ($AlasioTag) { "$name.zip" } else { 'AutoEpicSeven-Windows-x64.zip' })
tar.exe --format zip -cf "$archive.partial" -C $assembly $name
Move-Item -LiteralPath "$archive.partial" -Destination $archive
Write-Host "Windows x64 package: $archive"
Write-Host "SHA256: $((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash)"
if ($WithInstaller) {
    $setup = Join-Path $BuildRoot 'installer'
    & "$PSScriptRoot/package_installer.ps1" -ReleasePath (Join-Path $assembly $name) -OutputRoot $setup
    $files = @(Get-ChildItem "$setup/artifacts/AutoEpicSeven-*-x64-setup.exe")
    if ($files.Count -ne 1) { throw 'Expected one verified installer' }
    foreach ($file in @($files[0].FullName, ($files[0].FullName + '.blockmap'), "$setup/artifacts/aes-installed.yml")) {
        Copy-Item -LiteralPath $file -Destination $artifacts
    }
}
