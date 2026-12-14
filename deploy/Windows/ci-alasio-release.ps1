#requires -Version 7.3
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Tag,
    [Parameter(Mandatory)][string]$Commit,
    [Parameter(Mandatory)][string]$BuildRoot,
    [ValidateSet('Check','Build','Upload')][string]$Mode = 'Check'
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$game = (Resolve-Path "$PSScriptRoot/../..").Path
$repo = 'Rea1-ms/AutoEpicSeven'
if ($Tag -cnotmatch '\AAES-alasio-v(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\z') {
    throw 'Unexpected AES-alasio tag'
}
if ($Commit -cnotmatch '\A[0-9a-f]{40}\z' -or (git -C $game rev-parse HEAD) -cne $Commit) {
    throw 'Checkout differs from requested commit'
}
$version = (Select-String -LiteralPath "$game/pyproject.toml" -Pattern '^version = "([0-9.]+)"$').Matches
if ($version.Count -ne 1 -or $Tag -cne ('AES-alasio-v' + $version[0].Groups[1].Value)) {
    throw 'Unexpected project version'
}
$notes = "$PSScriptRoot/alasio-release-notes/$Tag.md"
$body = Get-Content -LiteralPath $notes -Raw -Encoding utf8
$asset = "$Tag-x64.zip"
$links = [regex]::Matches($body, 'https://[^\s)]+').Value
$base = "https://github.com/$repo/releases/download/$Tag"
if ($links.Count -ne 2 -or "$base/$asset" -cnotin $links -or "$base/$asset.sha256" -cnotin $links) {
    throw 'Check portable release download links'
}
$root = [IO.Path]::GetFullPath($BuildRoot)
$job = Join-Path $root $Tag
$zip = Join-Path $job "artifacts/$asset"
Write-Host "$Tag $Commit => $zip"
if ($Mode -eq 'Check') { return }
if (git --no-optional-locks -C $game status --porcelain --untracked-files=no) { throw 'Dirty source tree' }
if ($Mode -eq 'Build') {
    if (Test-Path -LiteralPath $job) { throw 'Choose a fresh build directory' }
    # Never sign, auto-publish or reuse another edition's framework archives.
    $env:CSC_IDENTITY_AUTO_DISCOVERY = 'false'
    $env:PYTHONNOUSERSITE = '1'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    $env:PYTHONPATH = ''
    $env:PYTHONHOME = ''
    $env:UV_CACHE_DIR = "$root/cache/alasio/uv"
    $env:UV_PYTHON_DOWNLOADS = 'never'
    $env:ELECTRON_CACHE = "$root/cache/alasio/electron"
    $env:ELECTRON_BUILDER_CACHE = "$root/cache/alasio/builder"
    $env:npm_config_store_dir = "$root/cache/alasio/pnpm"
    & "$PSScriptRoot/package_forgejo.ps1" -AlasioTag $Tag -BuildRoot $job -ExpectedCommit $Commit -CacheRoot "$root/cache/alasio" -PortablePythonPath ''
    $sha = (Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant()
    "$sha  $asset" | Set-Content -LiteralPath "$zip.sha256" -Encoding ascii
    return
}

# Publish only a verified, immutable pair. Never edit an existing draft,
# overwrite an asset, create a Git tag or change the repository default.
$files = @($zip, "$zip.sha256")
$sha = (Get-FileHash -LiteralPath $zip).Hash.ToLowerInvariant()
if ((Get-Content -LiteralPath "$zip.sha256" -Raw).Trim() -cne "$sha  $asset") { throw 'Digest mismatch' }
$archive = [IO.Compression.ZipFile]::OpenRead($zip)
try {
    $entry = $archive.GetEntry("$Tag-x64/release-manifest.json")
    $reader = [IO.StreamReader]::new($entry.Open())
    try { $manifest = $reader.ReadToEnd() | ConvertFrom-Json } finally { $reader.Dispose() }
    if ($manifest.channel -cne 'AES-alasio' -or $manifest.tag -cne $Tag -or $manifest.project_commit -cne $Commit) {
        throw 'Artifact does not match source'
    }
} finally { $archive.Dispose() }
$ref = gh api "repos/$repo/git/ref/tags/$Tag" | ConvertFrom-Json
if ($ref.ref -cne "refs/tags/$Tag") { throw 'Incorrect ref' }
$target = $ref.object
if ($target.type -eq 'tag') {
    $target = (gh api "repos/$repo/git/tags/$($target.sha)" | ConvertFrom-Json).object
}
if ($target.type -ne 'commit' -or $target.sha -cne $Commit) { throw 'Incorrect tag target' }
$skill = (git -C $game rev-parse 'HEAD:.agents/skills/alas-game-porting-for-autoepicseven')
if ((gh api "repos/Rea1-ms/ALAS-Game-Porting-For-AutoEpicSeven/commits/$skill" --jq .sha) -cne $skill) {
    throw 'Skill revision unavailable'
}
if ((gh api "repos/Rea1-ms/Alasio/commits/$($manifest.alasio_commit)" --jq .sha) -cne $manifest.alasio_commit) {
    throw 'Framework revision unavailable'
}
$releases = gh api --paginate "repos/$repo/releases?per_page=100" --jq '.[].tag_name'
if ($Tag -in $releases) { throw 'Release or draft already exists' }
gh release create $Tag @files -R $repo --verify-tag --draft --prerelease --latest=false --title $Tag --notes-file $notes
$draft = gh release view $Tag -R $repo --json assets,isDraft,isPrerelease | ConvertFrom-Json
if (!$draft.isDraft -or !$draft.isPrerelease -or $draft.assets.Count -ne 2) { throw 'Unexpected draft' }
foreach ($file in $files) {
    $item = $draft.assets | Where-Object name -CEQ ([IO.Path]::GetFileName($file))
    if ($item.state -cne 'uploaded' -or $item.digest -cne ('sha256:' + (Get-FileHash -LiteralPath $file).Hash.ToLowerInvariant())) {
        throw 'Draft verification failed'
    }
}
gh release edit $Tag -R $repo --draft=false --prerelease --latest=false
