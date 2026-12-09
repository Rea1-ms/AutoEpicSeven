#requires -Version 7.3
[CmdletBinding()]
param(
    [string]$BuildRoot,
    [string]$PortablePythonPath = $env:AES_PORTABLE_PYTHON,
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string]$ExpectedCommit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
if (-not $IsWindows) { throw 'Run this build on Windows x64.' }

$game = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$gameCommit = (git -C $game rev-parse HEAD).Trim()
if ($ExpectedCommit -and $ExpectedCommit -ne $gameCommit) {
    throw "Checked out game commit $gameCommit, expected $ExpectedCommit."
}
if (git -C $game status --porcelain --untracked-files=no) {
    throw 'The release is built from a committed game checkout. Tracked files have local changes.'
}
$lock = Get-Content -Raw -LiteralPath (Join-Path $game 'uv.lock')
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
    $PortablePythonPath = & "$PSScriptRoot/get_portable_python.ps1" -Destination (Join-Path $BuildRoot 'runtime')
}
$portablePython = Join-Path $PortablePythonPath 'python.exe'
if (-not (Test-Path -LiteralPath $portablePython -PathType Leaf)) {
    throw "Missing complete portable CPython 3.10 x64 at $PortablePythonPath"
}

Write-Host "Building game $gameCommit with Alasio $frameworkCommit"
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

# This pnpm version reads the framework's package.json allowlist for native
# install scripts, including Electron. Both projects have their own lockfile.
foreach ($part in @('frontend', 'webapp')) {
    Push-Location (Join-Path $buildSource $part)
    try {
        npm.cmd exec --yes --package=pnpm@10.32.1 -- pnpm install --frozen-lockfile
        npm.cmd exec --yes --package=pnpm@10.32.1 -- pnpm run build
        if ($part -eq 'webapp') {
            npm.cmd exec --yes --package=pnpm@10.32.1 -- pnpm exec electron-builder --win --x64 --dir --publish never
        }
    }
    finally { Pop-Location }
}

$name = 'AutoEpicSeven-' + $gameCommit.Substring(0, 8)
& "$PSScriptRoot/build_release.ps1" -WebAppPath (Join-Path $buildSource 'webapp/release/win-unpacked') `
    -FrontendPath (Join-Path $buildSource 'frontend/build') -PortablePythonPath $PortablePythonPath `
    -OutputRoot $assembly -ReleaseName $name
$manifestFile = Join-Path $assembly "$name/release-manifest.json"
$manifest = Get-Content -Raw -LiteralPath $manifestFile | ConvertFrom-Json
if ($manifest.project_commit -ne $gameCommit -or $manifest.alasio_commit -ne $frameworkCommit) {
    throw 'The assembled release manifest does not match the two source commits.'
}

New-Item -ItemType Directory -Path $artifacts | Out-Null
$archive = Join-Path $artifacts 'AutoEpicSeven-Windows-x64.zip'
tar.exe --format zip -cf "$archive.partial" -C $assembly $name
Move-Item -LiteralPath "$archive.partial" -Destination $archive
Write-Host "Windows x64 package: $archive"
Write-Host "SHA256: $((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash)"
