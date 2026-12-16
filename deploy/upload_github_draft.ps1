param(
    [Parameter(Mandatory)][ValidatePattern('^v[A-Za-z0-9._-]*$')][string]$Tag,
    [Parameter(Mandatory)][ValidatePattern('^[0-9a-f]{40}$')][string]$Commit
)

$ErrorActionPreference = 'Stop'
$repo = 'Rea1-ms/AutoEpicSeven'
$target = "github.com/$repo"
$file = Get-Item -LiteralPath (Join-Path $PSScriptRoot '../artifacts/AutoEpicSeven-Windows-x64.zip')
if ($file.Length -eq 0) { throw '桌面压缩包为空。' }

# This process is launched only for the upload step. With no secret, use the build account's gh login.
if ([Console]::IsInputRedirected) {
    $token = [Console]::ReadLine()
    if ($token) { $env:GH_TOKEN = $token }
}

function Invoke-GitHubCli {
    & gh @args
    if ($LASTEXITCODE -ne 0) { throw "GitHub 操作失败，退出码 $LASTEXITCODE。" }
}

$object = (Invoke-GitHubCli api --hostname github.com "repos/$repo/git/ref/tags/$Tag" --jq '.object') | ConvertFrom-Json
while ($object.type -eq 'tag') {
    $object = (Invoke-GitHubCli api --hostname github.com "repos/$repo/git/tags/$($object.sha)" --jq '.object') | ConvertFrom-Json
}
if ($object.type -ne 'commit' -or $object.sha -ne $Commit) { throw '两个平台的版本标签指向不同提交。' }

$query = ".[] | select(.tag_name == `"$Tag`") | {id, draft}"
$releases = @(Invoke-GitHubCli api --hostname github.com --paginate "repos/$repo/releases?per_page=100" --jq $query)
if ($releases.Count -eq 0) {
    Invoke-GitHubCli release create $Tag $file.FullName --repo $target --verify-tag --draft --generate-notes
    return
}
if ($releases.Count -ne 1) { throw "存在多份使用 $Tag 的发行记录。" }
$release = $releases[0] | ConvertFrom-Json
if (-not $release.draft) { Write-Host "$Tag 已公开，保留原样。"; return }

$assets = @(Invoke-GitHubCli api --hostname github.com --paginate "repos/$repo/releases/$($release.id)/assets?per_page=100" --jq '.[] | select(.name == "AutoEpicSeven-Windows-x64.zip") | {state, digest}')
if ($assets.Count -eq 0) {
    Invoke-GitHubCli release upload $Tag $file.FullName --repo $target
    return
}
$asset = $assets[0] | ConvertFrom-Json
$digest = 'sha256:' + (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
if ($assets.Count -ne 1 -or $asset.state -ne 'uploaded' -or $asset.digest -ne $digest) {
    throw '草稿已有同名附件，内容不同或上传未完成，请手动核对。'
}
Write-Host "$Tag 草稿已有相同附件。"
