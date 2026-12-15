#requires -Version 7.3
[CmdletBinding()]
param([Parameter(Mandatory)][string]$FixtureRoot)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
. "$PSScriptRoot/resolve-game-commit.ps1"
function Assert-Rejected([string]$Name, [scriptblock]$Probe, [string]$Reason) {
    try { & $Probe | Out-Null } catch {
        if ($_.Exception.Message -notmatch $Reason) { throw }
        Write-Host "$Name rejected"
        return
    }
    throw "Unexpected acceptance of $Name"
}

$repo = [IO.Path]::GetFullPath($FixtureRoot)
if (Test-Path -LiteralPath $repo) { throw 'A new fixture directory is required' }
git init --quiet $repo
$PSNativeCommandUseErrorActionPreference = $false
Assert-Rejected 'unborn HEAD' { Resolve-AesGameCommit $repo 2>$null } 'Could not resolve'
$PSNativeCommandUseErrorActionPreference = $true
# Empty trees, two adjacent commits, no application data.
foreach ($label in 'previous','current') {
    git -C $repo -c user.name=Fixture -c user.email=fixture@example.invalid -c commit.gpgsign=false commit --quiet --allow-empty -m $label
}
$head = git -C $repo rev-parse HEAD
$other = git -C $repo rev-parse 'HEAD^'
foreach ($mode in 'branch','detached') {
    if ($mode -eq 'detached') { git -C $repo checkout --quiet --detach $head }
    if ((Resolve-AesGameCommit $repo) -cne $head -or
        (Resolve-AesGameCommit $repo $head) -cne $head -or
        (Resolve-AesGameCommit $repo $head.ToUpperInvariant()) -cne $head) { throw 'Wrong commit' }
    Write-Host "$mode default and explicit matched"
    Assert-Rejected "$mode prior commit" { Resolve-AesGameCommit $repo $other } 'does not match'
    $suffix = if ($head.EndsWith('0')) { '1' } else { '0' }
    Assert-Rejected "$mode same first 39 digits" { Resolve-AesGameCommit $repo ($head.Substring(0,39) + $suffix) } 'does not match'
    foreach ($wrong in 'HEAD', $head.Substring(0,12), ('x' * 40), ($head + [char]10)) {
        Assert-Rejected "$mode invalid input" { Resolve-AesGameCommit $repo $wrong } 'full game commit'
    }
}
