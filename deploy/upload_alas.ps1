[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Tag,
    [Parameter(Mandatory)][string]$Commit,
    [switch]$ValidateOnly,
    [switch]$UploadApproved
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
function Get-Body([string]$path) {
    return [IO.File]::ReadAllText($path).Replace("`r`n","`n").TrimEnd("`n")
}
$expected = Get-Body $notes
$canonical = "https://github.com/Rea1-ms/AutoEpicSeven/releases/download/$Tag/$name"
if ($expected -cmatch 'AES-alasio-' -or !$expected.Contains($canonical) -or
    ([regex]::Matches($expected, '/releases/download/')).Count -ne 1) {
    throw '正文或链接不符。'
}
$bodyHash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData(
    [Text.Encoding]::UTF8.GetBytes($expected))).ToLowerInvariant()
$manifestHash = (Get-FileHash -LiteralPath "$dir/alas-manifest.json").Hash
if ($file.Name -cne $name -or !$file.Length -or $manifest.asset -cne $name -or $manifest.commit -cne $Commit -or
    $manifest.tag -cne $Tag -or $manifest.branch -cne 'release/alas' -or $manifest.bytes -ne $file.Length -or
    $manifest.notes -cne $bodyHash -or $manifest.sha256 -cne $hash -or !$expected.Trim()) {
    throw '构建清单与文件不符。'
}
if (!$ValidateOnly -and !$UploadApproved) { throw '缺少独立核准。' }
if ($UploadApproved -and $ValidateOnly) { throw '验证与上传不能同时执行。' }
# Supplied separately by the reviewer. A build manifest cannot authorize itself.
$binding = "$Tag|release/alas|$Commit|$name|$($file.Length)|$hash|$bodyHash"
if ($UploadApproved -and $env:AES_ALAS_APPROVED_RELEASE -cne $binding) { throw '缺少独立核准或原件不符。' }
$python = & uv python find --system --managed-python cpython-3.10.19-windows-x86_64-none
if ($LASTEXITCODE -or !$python) { throw '缺少指定的安全检查解释器。' }
& $python -I -B "$PSScriptRoot/alas_archive.py" $file.FullName $Commit
Write-Host "ALAS archive check exit=$LASTEXITCODE"
if ($LASTEXITCODE) { throw '压缩包安全校验不符。' }
if ($ValidateOnly) { return }
function Assert-Original {
    if ($env:AES_ALAS_APPROVED_RELEASE -cne $binding -or (Get-Body $notes) -cne $expected -or
        (Get-FileHash -LiteralPath "$dir/alas-manifest.json").Hash -cne $manifestHash -or
        (Get-FileHash -LiteralPath $file.FullName).Hash.ToLowerInvariant() -cne $hash) {
        throw '独立核准与原件不符。'
    }
}
function Invoke-GitHubCli {
    & gh @args
    if ($LASTEXITCODE -ne 0) { throw "GitHub 操作失败，退出码 $LASTEXITCODE。" }
}
function Assert-ReleaseSource {
    $object = (Invoke-GitHubCli api --hostname github.com "repos/$repo/git/ref/tags/$Tag" --jq '.object') | ConvertFrom-Json
    $depth = 0
    while ($object.type -ceq 'tag') {
        if (++$depth -gt 16 -or $object.sha -cnotmatch '^[0-9a-f]{40}$') { throw '标签对象不符。' }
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
    if ("$id" -cnotmatch '^[1-9][0-9]*$') { throw '草稿编号不符。' }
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
        $release.target_commitish -cne $Commit -or $release.prerelease -isnot [bool] -or
        $release.prerelease -or $release.draft -isnot [bool] -or
        !$expected.Equals(([string]$release.body).Replace("`r`n","`n").TrimEnd("`n"))) {
        throw '发行目标、标题、正文或链接冲突，保留原样。'
    }
    return [pscustomobject]@{Id=$id; Draft=$release.draft; Complete=($assets.Count -eq 1)}
}

function Submit-ApprovedDraft {
    Assert-Original
    $release = Get-VerifiedRelease
    if (!$release) {
        Assert-Original
        if (Get-VerifiedRelease) { throw '创建前草稿状态冲突。' }
        Invoke-GitHubCli release create $Tag --repo $target --title $Tag --target $Commit --verify-tag --draft --notes-file $notes
        $release = Get-VerifiedRelease
        if (!$release -or $release.Draft -ne $true) { throw '创建后草稿状态冲突。' }
        Assert-Original
    }
    if ($release.Complete) { Write-Output '同版正文与附件一致，未修改。'; return }
    if ($release.Draft -ne $true) { throw '已公开，禁止补传。' }
    Assert-Original
    $before = Get-VerifiedRelease
    if (!$before -or $before.Id -ne $release.Id -or $before.Draft -ne $true) { throw '草稿状态已变化。' }
    if ($before.Complete) { return }
    # Upload to the checked release ID. Never resolve another draft by tag or replace an asset.
    $upload = "https://uploads.github.com/repos/$repo/releases/$($before.Id)/assets?name=$name"
    Invoke-GitHubCli api --hostname github.com --method POST $upload --header 'Content-Type: application/zip' --input $file.FullName --silent
    $after = Get-VerifiedRelease
    Assert-Original
    if (!$after -or $after.Id -ne $release.Id -or !$after.Draft -or !$after.Complete) { throw '上传后未通过复核。' }
}

$locks = @()
try {
    foreach ($path in @($file.FullName, $notes, "$dir/alas-manifest.json")) {
        $locks += [IO.File]::Open($path, 'Open', 'Read', 'Read')
    }
    Submit-ApprovedDraft
} finally {
    foreach ($stream in $locks) { $stream.Dispose() }
}
