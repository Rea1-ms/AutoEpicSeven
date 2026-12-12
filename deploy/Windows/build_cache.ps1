# Local build inputs only. A file becomes visible to readers after the writer
# finishes and renames it in the same directory. Interrupted writers can coexist.
function Find-AesArchive([string]$Directory, [string]$ExpectedHash) {
    if (-not $Directory -or -not (Test-Path -LiteralPath $Directory -PathType Container)) { return }
    foreach ($file in (Get-ChildItem -LiteralPath $Directory -File -Filter '*.archive')) {
        if ($file.Name -notmatch '^([0-9a-f]{64})-[0-9a-f]{32}\.archive$') { continue }
        $hash = $Matches[1]
        if ($ExpectedHash -and $hash -ne $ExpectedHash) { continue }
        if ((Get-FileHash -LiteralPath $file.FullName).Hash -eq $hash) { return $file.FullName }
        Write-Warning "Skipping damaged build cache: $($file.FullName)"
    }
}

function Publish-AesArchive([string]$Pending, [string]$ExpectedHash) {
    $hash = (Get-FileHash -LiteralPath $Pending).Hash.ToLowerInvariant()
    if ($ExpectedHash -and $hash -ne $ExpectedHash) { throw "Unexpected SHA-256: $Pending" }
    $target = Join-Path (Split-Path -Parent $Pending) "$hash-$([guid]::NewGuid().ToString('N')).archive"
    [IO.File]::Move($Pending, $target)
    return $target
}

function New-AesPendingArchive([string]$Directory) {
    [void][IO.Directory]::CreateDirectory($Directory)
    return Join-Path $Directory "$([guid]::NewGuid().ToString('N')).partial"
}

function Get-AesFrameworkCacheKey([string]$Commit, [string]$Node, [string]$Pnpm, [string]$Recipe) {
    $environment = [ordered]@{}
    foreach ($entry in (Get-ChildItem Env: | Sort-Object Name)) {
        if ($entry.Name -match '^(VITE_|PUBLIC_|NODE_|NPM_CONFIG_|PNPM_|ELECTRON_|CSC_|WIN_CSC_|CI$|SOURCE_DATE_EPOCH$|TZ$)') {
            $environment[$entry.Name] = $entry.Value
        }
    }
    $inputs = ConvertTo-Json -Compress -InputObject @($Commit, $Node, $Pnpm, $Recipe, $environment)
    return [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($inputs))).ToLowerInvariant()
}
