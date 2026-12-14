[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Tag,
    [Parameter(Mandatory)][string]$Commit,
    [switch]$ValidateOnly
)
$ErrorActionPreference = 'Stop'
$repo = 'Rea1-ms/AutoEpicSeven'
$target = "github.com/$repo"
if ($Tag -cnotmatch '^AES-alas-v\d+\.\d+\.\d+$' -or $Commit -cnotmatch '^[0-9a-f]{40}$') {
    throw '只接受原版标签及完整提交。'
}
& "$PSScriptRoot/build_alas.ps1" -Ref "refs/tags/$Tag" -Commit $Commit -ValidateOnly
$notes = "$PSScriptRoot/release-notes/$Tag.md"
$dir = "$PSScriptRoot/../artifacts"
$name = "$Tag-Windows-x64.zip"
$file = Get-Item -LiteralPath "$dir/$name"
$manifest = Get-Content -LiteralPath "$dir/alas-manifest.json" -Raw -Encoding utf8 | ConvertFrom-Json
$hash = (Get-FileHash -LiteralPath $file.FullName).Hash.ToLowerInvariant()
if ($file.Name -cne $name -or !$file.Length -or $manifest.asset -cne $name -or $manifest.commit -cne $Commit -or
    $manifest.tag -cne $Tag -or $manifest.branch -cne 'release/alas' -or $manifest.bytes -ne $file.Length -or
    $manifest.notes -ne (Get-FileHash -LiteralPath $notes).Hash -or $manifest.sha256 -cne $hash) {
    throw '构建清单与文件不符。'
}
if ($ValidateOnly) { return }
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
if ($object.type -ne 'commit' -or $object.sha -cne $Commit) { throw '两端的版本标签指向不同提交。' }
$branch = Invoke-GitHubCli api --hostname github.com "repos/$repo/git/ref/heads/release/alas" --jq '.object.sha'
if ($branch -cne $Commit) { throw '原版更新分支与本次发布不一致。' }
$query = ".[] | select(.tag_name == `"$Tag`") | {id,draft,body}"
$rows = @(Invoke-GitHubCli api --hostname github.com --paginate "repos/$repo/releases?per_page=100" --jq $query)
if ($rows.Count -eq 0) {
    Invoke-GitHubCli release create $Tag $file.FullName --repo $target --title $Tag --verify-tag --draft --notes-file $notes
    return
}
if ($rows.Count -ne 1) { throw '发现重复发行记录。' }
$release = $rows[0] | ConvertFrom-Json
if (!$release.draft) { Write-Output '已公开，保留原样。'; return }
$assets = @(Invoke-GitHubCli api --hostname github.com --paginate "repos/$repo/releases/$($release.id)/assets?per_page=100" --jq '.[] | {name,state,digest}')
if ($assets.Count -eq 0) {
    Invoke-GitHubCli release upload $Tag $file.FullName --repo $target
} else {
    $asset = $assets[0] | ConvertFrom-Json
    if ($assets.Count -ne 1 -or $asset.name -cne $name -or $asset.state -ne 'uploaded' -or $asset.digest -cne "sha256:$hash") {
        throw '已有附件与本版不一致，保留原样。'
    }
}
if (![string]::IsNullOrWhiteSpace($release.body)) { return }
$current = (Invoke-GitHubCli api --hostname github.com "repos/$repo/releases/$($release.id)" --jq '{tag_name,draft,body}') | ConvertFrom-Json
if ($current.tag_name -cne $Tag) { throw '草稿标签已变更。' }
if ($current.draft -and [string]::IsNullOrWhiteSpace($current.body)) {
    Invoke-GitHubCli release edit $Tag --repo $target --notes-file $notes
}
