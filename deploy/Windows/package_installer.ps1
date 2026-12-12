#requires -Version 7.3
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ReleasePath,
    [Parameter(Mandatory)][string]$OutputRoot
)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$release = (Resolve-Path -LiteralPath $ReleasePath).Path
$out = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path -LiteralPath $out) { throw "Choose a new installer output directory: $out" }
$manifest = Get-Content -Raw -LiteralPath "$release/release-manifest.json" | ConvertFrom-Json
if ($manifest.project -ne 'AutoEpicSeven' -or $manifest.schema_version -ne 3) { throw 'Expected a freshly assembled AES release.' }
if ($manifest.webapp_executable -cne 'AES.exe') {
    throw 'This assembly uses the old desktop identity. Run a complete AES build before packaging an installer.'
}
$desktopExe = 'AES.exe'
function Digest($file) { (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant() }
$source = "$release-source.zip"
if ((Digest $source) -ne $manifest.source_archive_sha256 -or (Digest "$release/uv.lock") -ne $manifest.uv_lock_sha256 -or
    (Digest "$release/toolkit/python.exe") -ne $manifest.python_executable_sha256 -or (Digest "$release/toolkit/uv.exe") -ne $manifest.uv_executable_sha256 -or
    (Digest "$release/toolkit/WebApp/$desktopExe") -ne $manifest.webapp_executable_sha256 -or
    (Digest "$release/toolkit/WebApp/resources/app.asar") -ne $manifest.webapp_asar_sha256) { throw 'Release inputs differ from the assembly manifest.' }
$payload = New-Item -Type Directory -Path "$out/payload" -Force
# The git-exported ZIP has no live account files; never archive a working game directory.
Copy-Item -LiteralPath $source -Destination "$payload/game.zip"
$toolkit = "$release/toolkit"
tar.exe --exclude './Alasio.exe' -cf "$payload/desktop.tar" -C "$toolkit/WebApp" .
tar.exe --exclude './WebApp' -cf "$payload/runtime.tar" -C $toolkit .
Copy-Item "$PSScriptRoot/installer/installed_gui.py" "$payload/installed_gui.py"
$pins = & "$toolkit/python.exe" -I -c "from importlib.metadata import distributions; print('\n'.join(sorted(d.metadata['Name']+'=='+d.version for d in distributions())))"
if (-not $pins -or @($pins | Where-Object { $_ -notmatch '^[A-Za-z0-9_.-]+==[A-Za-z0-9.+!-]+$' }).Count) { throw 'Invalid installed dependency inventory.' }
$pins | Set-Content "$payload/installed.txt" -Encoding utf8NoBOM
[ordered]@{ game=$manifest.source_archive_sha256; desktop=(Digest "$payload/desktop.tar"); runtime=(Digest "$payload/runtime.tar")
    launcher=(Digest "$payload/installed_gui.py"); requirements=(Digest "$payload/installed.txt")
    gameCommit=$manifest.project_commit; frameworkCommit=$manifest.alasio_commit } |
    ConvertTo-Json | Set-Content "$payload/bundle.json" -Encoding utf8NoBOM

$env:AES_INSTALL_PAYLOAD=$payload.FullName
$env:AES_INSTALL_OUT=Join-Path $out 'artifacts'
$links=Join-Path $env:LOCALAPPDATA 'Microsoft/WinGet/Links'
if(Test-Path $links){$env:Path="$links;$env:Path"}
$pnpm=(Get-Command pnpm -CommandType Application | Select-Object -First 1).Source
Push-Location "$PSScriptRoot/installer"
try {
    & $pnpm install --frozen-lockfile
    & "$PSScriptRoot/installer/sidebar.ps1" -Destination "$out/aes-sidebar.bmp"
    node build.cjs
    & "$toolkit/python.exe" -I "$PSScriptRoot/installer/verify.py" $env:AES_INSTALL_OUT
} finally { Pop-Location }
