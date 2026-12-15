[CmdletBinding()]
param(
    [ValidatePattern('^AES-alasio-v\d+\.\d+\.\d+$')]
    [string]$AlasioTag,
    [Parameter(Mandatory = $true)]
    [string]$WebAppPath,

    [Parameter(Mandatory = $true)]
    [string]$FrontendPath,

    [Parameter(Mandatory = $true)]
    [string]$PortablePythonPath,

    [string]$OutputRoot,

    [string]$ReleaseName,

    [ValidatePattern('\A[0-9a-fA-F]{40}\z')]
    [string]$SourceCommit
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Get-DirectoryTreeHash([string]$Path) {
    $root = (Resolve-Path -LiteralPath $Path).Path.TrimEnd(
        [System.IO.Path]::DirectorySeparatorChar,
        [System.IO.Path]::AltDirectorySeparatorChar
    )
    $files = @(Get-ChildItem -LiteralPath $root -Recurse -File | Sort-Object FullName)
    if ($files.Count -eq 0) {
        throw "Cannot hash an empty directory: $root"
    }

    $entries = foreach ($file in $files) {
        $relativePath = $file.FullName.Substring($root.Length + 1).Replace('\', '/')
        $fileHash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$relativePath`t$fileHash`n"
    }
    $payload = [System.Text.Encoding]::UTF8.GetBytes(($entries -join ""))
    $sha256 = [System.Security.Cryptography.SHA256]::Create()
    try {
        return ([System.BitConverter]::ToString($sha256.ComputeHash($payload))).Replace("-", "").ToLowerInvariant()
    }
    finally {
        $sha256.Dispose()
    }
}

function Resolve-GitRepositoryRoot([string]$Path, [string]$Name) {
    $current = Get-Item -LiteralPath $Path
    if (-not $current.PSIsContainer) {
        $current = $current.Directory
    }

    while ($null -ne $current) {
        if (Test-Path -LiteralPath (Join-Path $current.FullName ".git")) {
            return $current.FullName
        }
        $current = $current.Parent
    }

    throw "$Name is not inside a Git repository: $Path"
}

$projectRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..")).Path

if (-not $OutputRoot) {
    $OutputRoot = Join-Path $projectRoot "build\release"
}
$OutputRoot = [System.IO.Path]::GetFullPath($OutputRoot)

$webAppSource = (Resolve-Path -LiteralPath $WebAppPath).Path
if (-not (Test-Path -LiteralPath $webAppSource -PathType Container)) {
    throw "WebApp source is not a directory: $webAppSource"
}

$webAppExecutableName = if (Test-Path -LiteralPath (Join-Path $webAppSource 'AES.exe') -PathType Leaf) { 'AES.exe' } else { 'Alasio.exe' }
$webAppExecutable = Join-Path $webAppSource $webAppExecutableName
$webAppAsar = Join-Path $webAppSource "resources\app.asar"
foreach ($requiredWebAppFile in @($webAppExecutable, $webAppAsar)) {
    if (-not (Test-Path -LiteralPath $requiredWebAppFile -PathType Leaf)) {
        throw "WebApp build is incomplete, missing: $requiredWebAppFile"
    }
}

$frontendSource = (Resolve-Path -LiteralPath $FrontendPath).Path
if (-not (Test-Path -LiteralPath $frontendSource -PathType Container)) {
    throw "Frontend source is not a directory: $frontendSource"
}
$frontendIndex = Join-Path $frontendSource "index.html"
$frontendAssets = Join-Path $frontendSource "_app"
if (-not (Test-Path -LiteralPath $frontendIndex -PathType Leaf)) {
    throw "Frontend build is incomplete, missing: $frontendIndex"
}
if (-not (Test-Path -LiteralPath $frontendAssets -PathType Container)) {
    throw "Frontend build is incomplete, missing: $frontendAssets"
}
if (-not (Get-ChildItem -LiteralPath $frontendAssets -Recurse -File -Filter "*.js" | Select-Object -First 1)) {
    throw "Frontend build is incomplete, no JavaScript bundle was found in: $frontendAssets"
}

$webAppRepository = Resolve-GitRepositoryRoot $webAppSource "WebAppPath"
$frontendRepository = Resolve-GitRepositoryRoot $frontendSource "FrontendPath"
if (-not $webAppRepository.Equals($frontendRepository, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "WebAppPath and FrontendPath must come from the same Alasio repository."
}
$alasioRepository = $webAppRepository
$alasioGitArgs = @("-c", "safe.directory=$alasioRepository", "-C", $alasioRepository)
$alasioChanges = (& git @alasioGitArgs status --porcelain=v1 --untracked-files=no | Out-String).Trim()
if ($LASTEXITCODE -ne 0) {
    throw "Unable to inspect the Alasio repository: $alasioRepository"
}
if ($alasioChanges) {
    throw "Tracked Alasio changes must be committed before assembling a release."
}
$alasioCommit = (& git @alasioGitArgs rev-parse HEAD | Out-String).Trim().ToLowerInvariant()
if ($LASTEXITCODE -ne 0 -or $alasioCommit -notmatch "^[0-9a-f]{40}$") {
    throw "Unable to read the Alasio commit."
}
& git @alasioGitArgs merge-base --is-ancestor $alasioCommit refs/remotes/origin/aes
if ($LASTEXITCODE -ne 0) {
    throw "The Alasio commit is not present in origin/aes; push it before assembling a release."
}

$portablePythonSource = (Resolve-Path -LiteralPath $PortablePythonPath).Path
if (-not (Test-Path -LiteralPath $portablePythonSource -PathType Container)) {
    throw "Portable Python source is not a directory: $portablePythonSource"
}
$portablePythonExecutable = Join-Path $portablePythonSource "python.exe"
if (-not (Test-Path -LiteralPath $portablePythonExecutable -PathType Leaf)) {
    throw "Portable Python source is incomplete, missing: $portablePythonExecutable"
}
if (Test-Path -LiteralPath (Join-Path $portablePythonSource "WebApp")) {
    throw "PortablePythonPath must not contain WebApp; pass a Python runtime directory only."
}

$pythonInfoJson = (& $portablePythonExecutable -c "import json, platform, sys; print(json.dumps({'implementation': platform.python_implementation(), 'major': sys.version_info.major, 'minor': sys.version_info.minor, 'patch': sys.version_info.micro, 'architecture': platform.architecture()[0]}))" | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or -not $pythonInfoJson) {
    throw "Portable Python could not be inspected: $portablePythonExecutable"
}
$pythonInfo = $pythonInfoJson | ConvertFrom-Json
if (
    $pythonInfo.implementation -ne "CPython" -or
    $pythonInfo.major -ne 3 -or
    $pythonInfo.minor -ne 10 -or
    $pythonInfo.architecture -ne "64bit"
) {
    throw "Portable Python must be 64-bit CPython 3.10.x, found: $pythonInfoJson"
}
& $portablePythonExecutable -c "import bz2, ctypes, ensurepip, lzma, multiprocessing, sqlite3, ssl, venv"
if ($LASTEXITCODE -ne 0) {
    throw "Portable Python is missing required standard-library components."
}
$pythonVersion = "$($pythonInfo.major).$($pythonInfo.minor).$($pythonInfo.patch)"

if ($AlasioTag -or -not $SourceCommit) {
    & git -C $projectRoot diff --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Tracked working tree changes must be committed before assembling a release."
    }
    & git -C $projectRoot diff --cached --quiet
    if ($LASTEXITCODE -ne 0) {
        throw "Staged changes must be committed before assembling a release."
    }
}

. "$PSScriptRoot/resolve-game-commit.ps1"
$projectCommit = Resolve-AesGameCommit -Repository $projectRoot -Expected $SourceCommit
$shortCommit = $projectCommit.Substring(0, 8)
if (-not $ReleaseName) {
    $ReleaseName = "AutoEpicSeven-$shortCommit"
}

$releasePath = Join-Path $OutputRoot $ReleaseName
$sourceArchivePath = Join-Path $OutputRoot "$ReleaseName-source.zip"
$requirementsPath = Join-Path $OutputRoot "$ReleaseName-requirements.txt"
foreach ($newPath in @($releasePath, $sourceArchivePath, $requirementsPath)) {
    if (Test-Path -LiteralPath $newPath) {
        throw "Output already exists; choose another ReleaseName: $newPath"
    }
}

New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null

Write-Host "Exporting tracked AutoEpicSeven files from $shortCommit"
$sourcePaths = @(
    ".",
    ":(top,exclude)tests",
    ":(exclude,icase,glob)**/.env",
    ":(exclude,icase,glob)**/.env.*",
    ":(exclude,icase)config/deploy.yaml",
    ":(exclude,icase,glob)config/*.db",
    ":(exclude,icase,glob)config/*.db-*"
)
if ($AlasioTag) {
    # Only runtime files belong in the public portable edition. The old
    # updater and installer have their own channels and deployment files.
    $sourcePaths = @(
        'LICENSE', 'aes.py', 'game_plugins.py', 'assets', 'bin',
        'module', 'tasks', 'community', 'data/redeem_codes.json',
        'config/deploy.template.yaml', 'config/deploy.template-cn.yaml', 'config/template.json',
        'pyproject.toml', 'uv.lock', 'deploy/Windows/template.yaml',
        ':(top,glob)deploy/Windows/*.py', ':(exclude)deploy/Windows/installer_test.py',
        'deploy/Windows/installer/installed_gui.py', ':(exclude)deploy/Windows/portable_runtime.py',
        ':(exclude)deploy/Windows/build_release_assets.py',
        ':(exclude,glob)**/*.md', ':(exclude,glob)**/crops/**'
    )
}
# The build worker has no offline test blobs. Read attributes from its
# sparse checkout so archive does not build an index for the omitted files.
$archiveOptions = @()
if ((git -C $projectRoot config --bool --default=false core.sparseCheckout) -eq 'true') {
    $archiveOptions += '--worktree-attributes'
}
& git -C $projectRoot archive @archiveOptions --format=zip "--output=$sourceArchivePath" $projectCommit -- @sourcePaths
if ($LASTEXITCODE -ne 0) {
    throw "git archive failed. Partial outputs were kept in: $OutputRoot"
}
Expand-Archive -LiteralPath $sourceArchivePath -DestinationPath $releasePath

if ($AlasioTag) {
    # The pinned framework also has an updater. Use the committed launcher
    # policy that disables it, including in spawned backend workers.
    Copy-Item -LiteralPath "$releasePath/deploy/Windows/installer/installed_gui.py" -Destination "$releasePath/gui.py"
    foreach ($template in 'config/deploy.template.yaml','config/deploy.template-cn.yaml','deploy/Windows/template.yaml') {
        $file = Join-Path $releasePath $template
        $content = (Get-Content -LiteralPath $file -Raw) -replace '(?m)^( +Branch:).*$', '$1 porting-to-alasio' -replace '(?m)^( +WebuiHost:).*$', '$1 127.0.0.1' -replace '(?m)^( +WebuiPort:).*$', '$1 22679' -replace '(?m)^( +(?:AutoUpdate|InstallDependencies|ReplaceAdb|AutoConnect|InstallUiautomator2|AppAsarUpdate):).*$', '$1 false'
        Set-Content -LiteralPath $file -Value $content -NoNewline -Encoding utf8NoBOM
    }
}
$privateFile = Get-ChildItem -LiteralPath (Join-Path $releasePath "config") -Force -File |
    Where-Object { $_.Name -eq "deploy.yaml" -or $_.Name -match '\.db(?:-.*)?$' } |
    Select-Object -First 1
if ($privateFile) {
    throw "Private runtime data entered the release unexpectedly: config/$($privateFile.Name)"
}

$toolkitPath = Join-Path $releasePath "toolkit"
if ($AlasioTag) {
    $toolkitPath = Join-Path $OutputRoot "$ReleaseName-dependencies"
    if (Test-Path -LiteralPath $toolkitPath) { throw 'Use a fresh dependency directory' }
}
Write-Host "Copying portable CPython $pythonVersion"
Copy-Item -LiteralPath $portablePythonSource -Destination $toolkitPath -Recurse

$releasePython = Join-Path $toolkitPath "python.exe"
if (-not (Test-Path -LiteralPath $releasePython -PathType Leaf)) {
    throw "The copied Python runtime is incomplete: $releasePython"
}

$releaseUv = Join-Path $toolkitPath "uv.exe"
if (-not (Test-Path -LiteralPath $releaseUv -PathType Leaf)) {
    $uvCommand = Get-Command uv -CommandType Application -ErrorAction Stop
    Copy-Item -LiteralPath $uvCommand.Source -Destination $releaseUv
}

Write-Host "Exporting dependencies from uv.lock"
& $releaseUv --quiet export --project $releasePath --frozen --no-dev --no-emit-project --format requirements.txt --output-file $requirementsPath
if ($LASTEXITCODE -ne 0) {
    throw "uv export failed. uv.lock was not changed."
}

Write-Host "Installing the locked dependencies into the release runtime"
& $releaseUv pip sync --python $releasePython --strict --link-mode copy $requirementsPath
if ($LASTEXITCODE -ne 0) {
    throw "uv pip sync failed. Partial outputs were kept in: $OutputRoot"
}

if ($AlasioTag) {
    # The manifest encoder is build-only. Install into the locked dependency
    # tree before selecting runtime files, then verify in a fresh interpreter.
    $assetTool = Join-Path $PSScriptRoot 'build_release_assets.py'
    & $releasePython -I -B -S $assetTool $frontendSource $alasioCommit install
    if ($LASTEXITCODE) { throw 'Frontend manifest installation failed' }
    $targetRuntime = Join-Path $releasePath 'toolkit'
    & $releasePython -I -B -S "$PSScriptRoot/portable_runtime.py" $toolkitPath $targetRuntime
    if ($LASTEXITCODE) { throw 'Portable dependency selection failed' }
    $toolkitPath = $targetRuntime
    $releasePython = Join-Path $toolkitPath 'python.exe'
    $releaseUv = Join-Path $toolkitPath 'uv.exe'
    & $releasePython -I -B -S $assetTool $frontendSource $alasioCommit verify
    if ($LASTEXITCODE) { throw 'Filtered runtime frontend verification failed' }
} else {
    & $releasePython -I -B (Join-Path $releasePath "deploy\Windows\build_release_assets.py") $frontendSource $alasioCommit
    if ($LASTEXITCODE) { throw 'The portable Alasio backend could not serve the supplied frontend.' }
}

$deployData = Join-Path $toolkitPath "Lib\site-packages\alasio\deploy_data"
$frontendDestination = Join-Path $deployData "frontend"

$webAppDestination = Join-Path $toolkitPath "WebApp"
Write-Host "Copying the Alasio desktop build"
Copy-Item -LiteralPath $webAppSource -Destination $webAppDestination -Recurse
$bundledWebApp = New-Item -ItemType Directory -Path (Join-Path $deployData "webapp") -Force
Copy-Item -LiteralPath $webAppAsar -Destination (Join-Path $bundledWebApp.FullName "app.asar") -Force

$requiredReleaseFiles = @(
    "gui.py",
    "module\config\_index\mod_entry.yaml",
    "module\config_alasio\_index\mod_entry.py",
    "game_plugins.py",
    "community\module\config\_index\mod_entry.yaml",
    "community\module\main.py",
    "community\module\profile.py",
    "community\module\signin.py",
    "community\module\desktop.py",
    "community\module\task_panel.py",
    "community\module\task_panel.json",
    "community\module\task_panel.i18n.yaml",
    "community\aio.py",
    "config\deploy.template.yaml",
    "config\deploy.template-cn.yaml",
    "toolkit\python.exe",
    "toolkit\uv.exe",
    "toolkit\Lib\site-packages\adbutils\binaries\adb.exe",
    "toolkit\Lib\site-packages\alasio\deploy_data\frontend\index.html",
    "toolkit\Lib\site-packages\alasio\deploy_data\frontend-manifest.pack",
    "toolkit\Lib\site-packages\alasio\deploy_data\webapp\app.asar",
    "toolkit\WebApp\$webAppExecutableName",
    "toolkit\WebApp\resources\app.asar"
)
foreach ($relativePath in $requiredReleaseFiles) {
    $fullPath = Join-Path $releasePath $relativePath
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Release validation failed, missing: $relativePath"
    }
}

$previousPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = ""
Push-Location $releasePath
try {
    & $releasePython -B -c "import adbutils, alasio, gui, uiautomator2; from alasio.backend.backend import BackendWithSupervisor; print('Runtime imports passed')"
    if ($LASTEXITCODE -ne 0) {
        throw "Release Python import validation failed."
    }
}
finally {
    Pop-Location
    $env:PYTHONPATH = $previousPythonPath
}

if ($AlasioTag) {
    # Recheck after also adding the desktop and frontend. Upload reads the
    # same trusted policy from the checkout, never from the candidate ZIP.
    & $releasePython -I -B "$PSScriptRoot/portable_runtime.py" --validate $toolkitPath
    if ($LASTEXITCODE) { throw 'Unexpected or missing portable runtime content.' }
}

$manifest = [ordered]@{
    schema_version = 3
    project = "AutoEpicSeven"
    project_commit = $projectCommit
    alasio_commit = $alasioCommit
    python_distribution = "portable"
    python_version = $pythonVersion
    python_executable_sha256 = (Get-FileHash -LiteralPath $releasePython -Algorithm SHA256).Hash.ToLowerInvariant()
    uv_executable_sha256 = (Get-FileHash -LiteralPath $releaseUv -Algorithm SHA256).Hash.ToLowerInvariant()
    source_archive_sha256 = (Get-FileHash -LiteralPath $sourceArchivePath -Algorithm SHA256).Hash.ToLowerInvariant()
    requirements_sha256 = (Get-FileHash -LiteralPath $requirementsPath -Algorithm SHA256).Hash.ToLowerInvariant()
    uv_lock_sha256 = (Get-FileHash -LiteralPath (Join-Path $releasePath "uv.lock") -Algorithm SHA256).Hash.ToLowerInvariant()
    frontend_tree_sha256 = Get-DirectoryTreeHash $frontendDestination
    frontend_manifest_sha256 = (Get-FileHash -LiteralPath (Join-Path $deployData "frontend-manifest.pack") -Algorithm SHA256).Hash.ToLowerInvariant()
    webapp_executable = $webAppExecutableName
    webapp_executable_sha256 = (Get-FileHash -LiteralPath (Join-Path $webAppDestination $webAppExecutableName) -Algorithm SHA256).Hash.ToLowerInvariant()
    webapp_asar_sha256 = (Get-FileHash -LiteralPath (Join-Path $webAppDestination "resources\app.asar") -Algorithm SHA256).Hash.ToLowerInvariant()
}
if ($AlasioTag) {
    $manifest.channel = 'AES-alasio'
    $manifest.tag = $AlasioTag
}
$manifest |
    ConvertTo-Json |
    Set-Content -LiteralPath (Join-Path $releasePath "release-manifest.json") -Encoding utf8

if ($AlasioTag) {
    & $releasePython -I -B (Join-Path $releasePath 'deploy/Windows/alasio_portable.py') seal $AlasioTag
    if ($LASTEXITCODE) { throw 'Portable release verification failed.' }
}
Write-Host "Release assembled: $releasePath"
Write-Host "Source archive kept: $sourceArchivePath"
Write-Host "Locked requirements kept: $requirementsPath"
