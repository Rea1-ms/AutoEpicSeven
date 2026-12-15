# Leave the caller's validated input untouched. Always resolve the checkout,
# including detached HEAD, and compare the entire object ID before assembly.
function Resolve-AesGameCommit {
    param(
        [Parameter(Mandatory)][string]$Repository,
        [string]$Expected
    )
    if ($Expected -and $Expected -notmatch '\A[0-9a-fA-F]{40}\z') {
        throw 'Expected a full game commit ID.'
    }
    $resolved = @(& git -C $Repository rev-parse --verify 'HEAD^{commit}')
    if ($LASTEXITCODE -ne 0 -or $resolved.Count -ne 1 -or $resolved[0] -cnotmatch '\A[0-9a-f]{40}\z') {
        throw 'Could not resolve a unique game commit.'
    }
    if ($Expected -and $resolved[0] -cne $Expected.ToLowerInvariant()) {
        throw 'The game checkout does not match the requested commit.'
    }
    return $resolved[0]
}
