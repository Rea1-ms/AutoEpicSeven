param([Parameter(Mandatory)][string]$Dir)
# Local, synthetic fixtures. All remote operations are replaced by the function below.
$env:AES_ALAS_APPROVED_RELEASE = $null
$ErrorActionPreference = 'Stop'
$root=New-Item -ItemType Directory -Path $Dir
$null=New-Item -Type Directory -Path "$root/deploy/release-notes","$root/artifacts","$root/webapp"
$label='AES-alas-v0.0.1'
$sha=git rev-parse HEAD
Write-Output "HEAD $sha"
$zip="$label-Windows-x64.zip"
$note="$root/deploy/release-notes/$label.md"
Copy-Item -LiteralPath deploy/build_alas.ps1,deploy/upload_alas.ps1,deploy/alas_paths.json,deploy/alas_inventory.py -Destination "$root/deploy"
Copy-Item -LiteralPath deploy/alas_archive.py -Destination "$root/deploy/real_guard.py"
Copy-Item -LiteralPath deploy/alas_drive.json,deploy/alas_inputs.json -Destination "$root/deploy"
# The draft API mock has no runtime. Stub only the final presence check in the
# isolated mock, after running the real byte, metadata and seed checks.
$mockGuard = @'
import pathlib, sys
from unittest.mock import patch
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import real_guard
with patch.object(real_guard, 'check_runtime', return_value=None) as check, \
        patch.object(real_guard.alas_inventory, 'verify', return_value=None) as inventory:
    real_guard.validate(sys.argv[1], commit=sys.argv[2])
    check.assert_called_once()
    inventory.assert_called_once()
'@
$mockGuard | Out-File "$root/deploy/alas_archive.py" -NoClobber -Encoding utf8
Copy-Item -LiteralPath "deploy/release-notes/$label.md" -Destination $note
Copy-Item -LiteralPath webapp/package.json -Destination "$root/webapp"
$text=[IO.File]::ReadAllText($note).Replace("`r`n","`n").TrimEnd("`n")
$bodyHash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($text))).ToLowerInvariant()
$python = & uv python find --system --managed-python cpython-3.10.19-windows-x86_64-none
if ($LASTEXITCODE) {throw 'Python unavailable'}
function Set-Fixture([string]$sample) {
    if (Test-Path "$root/artifacts/$zip") {
        Move-Item -LiteralPath "$root/artifacts/$zip" -Destination "$root/previous-$mode.zip"
    }
    & $python -B tests/release/archive_cases.py "$root/artifacts/$zip" $sha $sample
    Write-Host "Synthetic fixture exit=$LASTEXITCODE"
    if ($LASTEXITCODE) { throw 'sample creation failed' }
    $script:hash=(Get-FileHash "$root/artifacts/$zip").Hash.ToLowerInvariant()
    $script:size=(Get-Item "$root/artifacts/$zip").Length
    @{tag=$label;commit=$sha;branch='release/alas';asset=$zip;bytes=$size;sha256=$hash;notes=$bodyHash} |
        ConvertTo-Json | Set-Content "$root/artifacts/alas-manifest.json"
}
Set-Fixture 'sample'
$approved="$label|release/alas|$sha|$zip|$size|$hash|$bodyHash"
function gh {
    $global:LASTEXITCODE=0
    if ($args -contains 'POST') {
        if ($args -notcontains "https://uploads.github.com/repos/Rea1-ms/AutoEpicSeven/releases/42/assets?name=$zip" -or $args -notcontains '--input') {throw 'unsafe upload'}
        $global:mockCalls.Add('upload')
        $global:uploaded=$true
        return
    }
    if ($args[0] -ceq 'release') {
        $global:mockCalls.Add($args[1])
        if ($args -contains '--clobber') {throw 'unsafe'}
        if ($args[1] -eq 'create') {
            if ($args -notcontains '--draft' -or $args -notcontains '--verify-tag' -or $args -notcontains '--notes-file' -or $args -notcontains $sha) {throw 'unsafe'}
            $global:created=$true
        } else {throw 'unexpected edit'}
        return
    }
    $request = $args -join ' '
    if ($request.Contains('/git/ref/tags/')) {
        if($mode -like 'annotated*'){return (@{type='tag';sha='2'*40}|ConvertTo-Json -Compress)}
        return (@{type='commit';sha=$(if($mode -eq 'tagMismatch'){'0'*40}else{$sha})}|ConvertTo-Json -Compress)
    }
    if ($request.Contains('/git/tags/')) {return (@{type='commit';sha=$(if($mode -eq 'annotatedWrong'){'0'*40}else{$sha})}|ConvertTo-Json -Compress)}
    if ($request.Contains('/git/ref/heads/')) {if($mode -eq 'sourceMismatch'){return '1'*40};return $sha}
    if ($request.Contains('/releases?')) {
        $global:lists++
        if ($mode -in 'create','changedAfterCreation' -and !$global:created) {return}
        if ($mode -eq 'appeared' -and $global:lists -eq 1) {return}
        return '{"id":42}'
    }
    if ($request.Contains('/assets?')) {
        if(!$global:uploaded -and $mode -notin 'published','existing','conflict','otherAsset','annotated'){return}
        return (@{name=$(if($mode -eq 'otherAsset'){'AES-alasio.zip'}else{$zip});size=$size;state='uploaded';digest=$(if($mode -in 'conflict','postMismatch'){'sha256:bad'}else{"sha256:$hash"})}|ConvertTo-Json -Compress)
    }
    if ($request.Contains('/releases/42')) {
        $global:reads++
        $draftBody=if($mode -eq 'changedAfterCreation'){'edited'}elseif($mode -eq 'blank'){''}elseif($mode -eq 'foreign'){$text.Replace('AES-alas-v','AES-alasio-v')}elseif($mode -eq 'manual' -or ($mode -eq 'raced' -and $global:reads -ge 2)){'manual'}else{$text.Replace("`n","`r`n")+"`r`n"}
        return (@{id=42;tag_name=$label;name=$label;target_commitish=$(if($mode -eq 'targetMismatch'){'dev'}else{$sha});draft=($mode -notin 'published','publishedMissing');body=$draftBody;prerelease=$false}|ConvertTo-Json -Compress)
    }
    throw 'unknown mock call'
}
if ((Get-Command gh).CommandType -ne 'Function') {throw 'mock missing'}
foreach($mode in 'create','published','existing','missing','blank','manual','foreign','raced','conflict','otherAsset','tagMismatch','sourceMismatch','targetMismatch','wrongTag','annotated','annotatedWrong','publishedMissing','postMismatch','changedAfterCreation','appeared','noApproval','otherBuild','otherNotes','otherBranch','changedBytes','unapprovedSwitch','tamperedManifest','unsafeArchive') {
    $global:mockCalls=[Collections.Generic.List[string]]::new()
    $global:lists=$global:reads=0
    $env:AES_ALAS_APPROVED_RELEASE=switch ($mode) {
        'noApproval' { $null }
        'otherBuild' { $approved.Replace($hash,('0'*64)) }
        'otherNotes' { $approved.Replace($bodyHash,('0'*64)) }
        'otherBranch' { $approved.Replace('release/alas','release/alasio') }
        default { $approved }
    }
    if ($mode -eq 'changedBytes') {
        Set-Fixture 'another sample'
    }
    if ($mode -eq 'unapprovedSwitch') {
        $env:AES_ALAS_APPROVED_RELEASE="$label|release/alas|$sha|$zip|$size|$hash|$bodyHash"
    }
    if ($mode -eq 'tamperedManifest') {
        $env:AES_ALAS_APPROVED_RELEASE="$label|release/alas|$sha|$zip|$size|$hash|$bodyHash"
        (Get-Content "$root/artifacts/alas-manifest.json" -Raw).Replace($hash,'0'*64) | Set-Content "$root/artifacts/alas-manifest.json"
    }
    if ($mode -eq 'unsafeArchive') {
        Set-Fixture ('X:'+'/Users/'+'fixture/build')
        $env:AES_ALAS_APPROVED_RELEASE="$label|release/alas|$sha|$zip|$size|$hash|$bodyHash"
    }
    $global:created=$global:uploaded=$false
    $arg=if($mode -eq 'wrongTag'){'AES-alasio-v0.0.1'}else{$label}
    $expect=if($mode -eq 'create'){'create,upload'}elseif($mode -eq 'missing'){'upload'}elseif($mode -in 'published','existing','annotated'){''}elseif($mode -eq 'postMismatch'){'post-check'}elseif($mode -eq 'changedAfterCreation'){'post-create'}else{'blocked'}
    try {
        $null=& "$root/deploy/upload_alas.ps1" -Tag $arg -Commit $sha -UploadApproved:($mode -ne "unapprovedSwitch")
        if($mode -in 'create','missing'){$null=& "$root/deploy/upload_alas.ps1" -Tag $arg -Commit $sha -UploadApproved:($mode -ne "unapprovedSwitch")}
        $actual=$global:mockCalls -join ','
    } catch {
        if ($_.Exception.Message -notmatch '冲突|不符|只接受原版标签|禁止补传|核准|未通过复核') {throw}
        if ($mode -eq 'unsafeArchive' -and $_.Exception.Message -notmatch '压缩包安全校验') {throw}
        if($mode -eq 'postMismatch' -and ($global:mockCalls -join ',') -eq 'upload'){$actual='post-check'}
        elseif($mode -eq 'changedAfterCreation' -and ($global:mockCalls -join ',') -eq 'create'){$actual='post-create'}
        elseif($global:mockCalls.Count){throw 'unexpected write'}
        else{$actual='blocked'}
    }
    if($actual -cne [string]$expect){throw "$mode expected $expect got $actual"}
    if($mode -in 'unsafeArchive','noApproval','otherBuild','otherNotes','otherBranch','changedBytes','unapprovedSwitch','tamperedManifest' -and $global:lists){throw 'local validation was bypassed'}
    Write-Output "$mode PASS [$actual] reads=$global:reads mock=$($global:mockCalls -join ',')"
}
exit 0
