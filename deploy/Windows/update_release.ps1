[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallPath,

    [Parameter(Mandatory = $true)]
    [string]$PackagePath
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

function Resolve-ReleaseDirectory([string]$Path, [string]$Name) {
    $resolved = (Resolve-Path -LiteralPath $Path).Path
    if (-not (Test-Path -LiteralPath $resolved -PathType Container)) {
        throw "$Name is not a directory: $resolved"
    }
    return $resolved.TrimEnd([System.IO.Path]::DirectorySeparatorChar)
}

function Test-PathContains([string]$Parent, [string]$Child) {
    $prefix = $Parent + [System.IO.Path]::DirectorySeparatorChar
    return $Child.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)
}

function Get-ProtectedFileState([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        return [ordered]@{ Exists = $false }
    }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Protected user-data path is not a file: $Path"
    }
    $item = Get-Item -LiteralPath $Path
    return [ordered]@{
        Exists = $true
        SHA256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
        Sddl = (Get-Acl -LiteralPath $Path).Sddl
        Attributes = [int]$item.Attributes
    }
}

$installRoot = Resolve-ReleaseDirectory $InstallPath "InstallPath"
$packageRoot = Resolve-ReleaseDirectory $PackagePath "PackagePath"
$installDriveRoot = [System.IO.Path]::GetPathRoot($installRoot).TrimEnd(
    [System.IO.Path]::DirectorySeparatorChar
)

if ($installRoot.Equals($installDriveRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "InstallPath must not be a drive root: $installRoot"
}
if (
    $installRoot.Equals($packageRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
    (Test-PathContains $installRoot $packageRoot) -or
    (Test-PathContains $packageRoot $installRoot)
) {
    throw "InstallPath and PackagePath must be separate, non-nested directories."
}

foreach ($root in @($packageRoot, $installRoot)) {
    if (Test-Path -LiteralPath (Join-Path $root 'AES-alasio.sha256')) {
        throw 'This portable edition uses side-by-side migration. See the AES-alasio release notes.'
    }
}
$requiredPackageFiles = @(
    "gui.py",
    "release-manifest.json",
    "toolkit\python.exe",
    "toolkit\WebApp\resources\app.asar"
)
foreach ($relativePath in $requiredPackageFiles) {
    $fullPath = Join-Path $packageRoot $relativePath
    if (-not (Test-Path -LiteralPath $fullPath -PathType Leaf)) {
        throw "Release package is incomplete, missing: $relativePath"
    }
}

$manifestPath = Join-Path $packageRoot "release-manifest.json"
try {
    $manifest = Get-Content -LiteralPath $manifestPath -Raw | ConvertFrom-Json
}
catch {
    throw "Release manifest is invalid: $manifestPath"
}
if (
    $manifest.schema_version -notin @(2, 3) -or
    $manifest.project -ne "AutoEpicSeven" -or
    $manifest.python_distribution -ne "portable"
) {
    throw "Release manifest does not describe a supported AutoEpicSeven package."
}

foreach ($commitField in @("project_commit", "alasio_commit")) {
    $commitProperty = $manifest.PSObject.Properties[$commitField]
    if (
        $null -eq $commitProperty -or
        [string]$commitProperty.Value -notmatch "^[0-9a-fA-F]{40}$"
    ) {
        throw "Release manifest has an invalid source commit: $commitField"
    }
}

$exeField = $manifest.PSObject.Properties['webapp_executable']
$desktopExe = if ($null -eq $exeField) { 'Alasio.exe' } else { [string]$exeField.Value }
if ($desktopExe -cnotin @('AES.exe', 'Alasio.exe')) { throw 'Unexpected desktop executable in the release manifest.' }
$otherExe = if ($desktopExe -eq 'AES.exe') { 'Alasio.exe' } else { 'AES.exe' }
$desktopRelative = "toolkit\WebApp\$desktopExe"
$manifestFiles = [ordered]@{
    python_executable_sha256 = "toolkit\python.exe"
    uv_executable_sha256 = "toolkit\uv.exe"
    uv_lock_sha256 = "uv.lock"
    webapp_executable_sha256 = $desktopRelative
    webapp_asar_sha256 = "toolkit\WebApp\resources\app.asar"
}
$frontendRelative = "toolkit\Lib\site-packages\frontend\build"
if ($manifest.schema_version -eq 3) {
    $deployData = "toolkit\Lib\site-packages\alasio\deploy_data"
    $frontendRelative = "$deployData\frontend"
    $manifestFiles["frontend_manifest_sha256"] = "$deployData\frontend-manifest.pack"
    foreach ($relativePath in @("module\config\_index\mod_entry.yaml", "module\config_alasio\_index\mod_entry.py")) {
        if (-not (Test-Path -LiteralPath (Join-Path $packageRoot $relativePath) -PathType Leaf)) {
            throw "Release package is incomplete, missing: $relativePath"
        }
    }
    $bundledAsar = Join-Path $packageRoot "$deployData\webapp\app.asar"
    if (-not (Test-Path -LiteralPath $bundledAsar -PathType Leaf)) {
        throw "Release package is incomplete, missing: $bundledAsar"
    }
    if ((Get-FileHash -LiteralPath $bundledAsar -Algorithm SHA256).Hash -ne $manifest.webapp_asar_sha256) {
        throw "Release package hash mismatch: $bundledAsar"
    }
}
$packageFrontend = Join-Path $packageRoot $frontendRelative
if (-not (Test-Path -LiteralPath (Join-Path $packageFrontend "index.html") -PathType Leaf)) {
    throw "Release package is incomplete, missing: $frontendRelative\index.html"
}
foreach ($entry in $manifestFiles.GetEnumerator()) {
    $manifestProperty = $manifest.PSObject.Properties[$entry.Key]
    if ($null -eq $manifestProperty -or [string]::IsNullOrWhiteSpace($manifestProperty.Value)) {
        throw "Release manifest is missing hash: $($entry.Key)"
    }
    $filePath = Join-Path $packageRoot $entry.Value
    if (-not (Test-Path -LiteralPath $filePath -PathType Leaf)) {
        throw "Release package is incomplete, missing: $($entry.Value)"
    }
    $actualHash = (Get-FileHash -LiteralPath $filePath -Algorithm SHA256).Hash
    if (-not $actualHash.Equals($manifestProperty.Value, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Release package hash mismatch: $($entry.Value)"
    }
}

$frontendTreeProperty = $manifest.PSObject.Properties["frontend_tree_sha256"]
if ($null -eq $frontendTreeProperty -or [string]::IsNullOrWhiteSpace($frontendTreeProperty.Value)) {
    throw "Release manifest is missing hash: frontend_tree_sha256"
}
$frontendTreeHash = Get-DirectoryTreeHash $packageFrontend
if (-not $frontendTreeHash.Equals($frontendTreeProperty.Value, [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Release package hash mismatch: $frontendRelative"
}

$protectedRelativePaths = @(
    "config\deploy.yaml",
    "config\aes.db",
    "config\gui.db"
)
# Each named profile has its own database. Include SQLite sidecars so that
# an interrupted run cannot ship or overwrite part of a user's transaction.
foreach ($root in @($packageRoot, $installRoot)) {
    $configPath = Join-Path $root "config"
    if (Test-Path -LiteralPath $configPath -PathType Container) {
        $protectedRelativePaths += @(Get-ChildItem -LiteralPath $configPath -Force -File |
            Where-Object { $_.Name -match '\.db(?:-.*)?$' } |
            ForEach-Object { "config\$($_.Name)" })
    }
}
$protectedRelativePaths = @($protectedRelativePaths | Sort-Object -Unique)
$protectedState = @{}
foreach ($relativePath in $protectedRelativePaths) {
    $packageFile = Join-Path $packageRoot $relativePath
    if (Test-Path -LiteralPath $packageFile) {
        throw "Release package contains protected user data: $relativePath"
    }
    $installFile = Join-Path $installRoot $relativePath
    $protectedState[$relativePath] = Get-ProtectedFileState $installFile
}

# Keep any existing shortcut to the other executable name working. Fresh
# releases contain only their canonical name, and no old files are removed.
$alias = Get-Item -LiteralPath (Join-Path $installRoot "toolkit\WebApp\$otherExe") -ErrorAction SilentlyContinue
if ($alias) {
    if ($alias.PSIsContainer) { throw "Expected a file for the existing desktop executable: $($alias.FullName)" }
    $toolkitDir = $alias.Directory.Parent
    if (($alias.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($alias.Directory.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        ($toolkitDir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "The existing desktop executable must be an ordinary file inside the install: $($alias.FullName)"
    }
}

Write-Host "Updating program files in $installRoot"
$excludedFiles = @($protectedRelativePaths | ForEach-Object { Join-Path $packageRoot $_ })
$excludedFiles += Join-Path $packageRoot "toolkit\WebApp\$otherExe"
& robocopy.exe $packageRoot $installRoot /E /COPY:DAT /DCOPY:DAT /R:2 /W:1 /XJ `
    /XF @excludedFiles /NFL /NDL /NJH /NJS /NP
$robocopyExitCode = $LASTEXITCODE
if ($robocopyExitCode -ge 8) {
    throw "Release update failed; robocopy exit code: $robocopyExitCode"
}
if ($alias) {
    Copy-Item -LiteralPath (Join-Path $packageRoot $desktopRelative) -Destination $alias.FullName -Force
}

foreach ($relativePath in $protectedRelativePaths) {
    $before = $protectedState[$relativePath]
    $after = Get-ProtectedFileState (Join-Path $installRoot $relativePath)
    if ($before.Exists -ne $after.Exists) {
        throw "Protected user data changed existence during update: $relativePath"
    }
    if ($before.Exists -and (
        $before.SHA256 -ne $after.SHA256 -or
        $before.Sddl -ne $after.Sddl -or
        $before.Attributes -ne $after.Attributes
    )) {
        throw "Protected user data changed during update: $relativePath"
    }
}

Write-Host "Release updated; protected user data is unchanged."
