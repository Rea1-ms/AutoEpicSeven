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
function Assert-ReleaseSource {
    $object = (Invoke-GitHubCli api --hostname github.com "repos/$repo/git/ref/tags/$Tag" --jq '.object') | ConvertFrom-Json
    while ($object.type -ceq 'tag') {
        $object = (Invoke-GitHubCli api --hostname github.com "repos/$repo/git/tags/$($object.sha)" --jq '.object') | ConvertFrom-Json
    }
    if ($object.type -cne 'commit' -or $object.sha -cne $Commit) { throw '标签目标不符。' }
    $branch = Invoke-GitHubCli api --hostname github.com "repos/$repo/git/ref/heads/release/alas" --jq '.object.sha'
    if ($branch -cne $Commit) { throw '原版更新分支不符。' }
}

function Get-VerifiedRelease {
    Assert-ReleaseSource
    $query = ".[] | select(.tag_name == `"$Tag`") | {id}"
    $rows = @(Invoke-GitHubCli api --hostname github.com --paginate "repos/$repo/releases?per_page=100" --jq $query)
    if (!$rows.Count) { return }
    if ($rows.Count -ne 1) { throw '发现重复发行记录。' }
    $id = ($rows[0] | ConvertFrom-Json).id
    $api = "repos/$repo/releases/$id"
    $assets = @(Invoke-GitHubCli api --hostname github.com --paginate "$api/assets?per_page=100" --jq '.[] | {name,state,digest,size}')
    if ($assets.Count -gt 1) { throw '附件数量不符。' }
    if ($assets.Count) {
        $asset = $assets[0] | ConvertFrom-Json
        if ($asset.name -cne $name -or $asset.state -cne 'uploaded' -or $asset.digest -cne "sha256:$hash" -or
            $asset.size -ne $file.Length) { throw '附件内容冲突，保留原样。' }
    }
    $release = (Invoke-GitHubCli api --hostname github.com $api --jq '{id,tag_name,name,target_commitish,draft,prerelease,body}') | ConvertFrom-Json
    if ($release.id -ne $id -or $release.tag_name -cne $Tag -or $release.name -cne $Tag -or
        $release.target_commitish -cne $Commit -or $release.prerelease -or
        !$expected.Equals(([string]$release.body).Replace("`r`n","`n").TrimEnd("`n"))) {
        throw '发行目标、标题、正文或链接冲突，保留原样。'
    }
    return [pscustomobject]@{Id=$id; Draft=$release.draft; Complete=($assets.Count -eq 1)}
}

$expected = [IO.File]::ReadAllText($notes).Replace("`r`n","`n").TrimEnd("`n")
$release = Get-VerifiedRelease
if (!$release) {
    Invoke-GitHubCli release create $Tag --repo $target --title $Tag --target $Commit --verify-tag --draft --notes-file $notes
    $release = Get-VerifiedRelease
    if (!$release) { throw '未找到刚创建的草稿。' }
}
if ($release.Complete) { Write-Output '同版正文与附件一致，未修改。'; return }
if ($release.Draft -ne $true) { throw '已公开，禁止补传。' }
$before = Get-VerifiedRelease
if (!$before -or $before.Id -ne $release.Id -or $before.Draft -ne $true) { throw '草稿状态已变化。' }
if ($before.Complete) { return }
if ($hash -cne (Get-FileHash -LiteralPath $file.FullName).Hash.ToLowerInvariant()) { throw '本地附件已变化。' }
Invoke-GitHubCli release upload $Tag $file.FullName --repo $target
$after = Get-VerifiedRelease
if (!$after -or $after.Id -ne $release.Id -or !$after.Draft -or !$after.Complete) { throw '上传后未通过复核。' }
