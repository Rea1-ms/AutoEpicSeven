# Windows portable releases use a case-sensitive, complete file inventory.
# Check the ZIP as data. Do not execute a verifier supplied by the archive.
function Test-AlasioWindowsHeader($Item, $Limits, [string]$RelativePath) {
    # Same bounds as portable_runtime.valid_windows_header. ZIP streams are
    # forward-only, so bound the DOS stub before reading to the PE header.
    if ($Item.Length -lt $Limits.minimum_size) { return $false }
    $stream = $Item.Open()
    try {
        $dos = [byte[]]::new(64)
        $stream.ReadExactly($dos, 0, 64)
        if ($dos[0] -ne 77 -or $dos[1] -ne 90) { return $false }
        $offset = [BitConverter]::ToUInt32($dos, 60)
        if ($offset -lt 64 -or $offset -gt $Limits.max_pe_offset -or $offset -gt ($Item.Length - 26)) {
            return $false
        }
        $buffer = [byte[]]::new($offset - 64 + 26)
        $stream.ReadExactly($buffer, 0, $buffer.Length)
        $i = $offset - 64
        if ([BitConverter]::ToUInt32($buffer, $i) -ne 0x4550) { return $false }
        $machine = [BitConverter]::ToUInt16($buffer, $i + 4)
        $sections = [BitConverter]::ToUInt16($buffer, $i + 6)
        $optional = [BitConverter]::ToUInt16($buffer, $i + 20)
        $magic = [BitConverter]::ToUInt16($buffer, $i + 24)
        $allowX86 = $RelativePath -cin $Limits.allow_x86
        return ($sections -ge 1 -and $sections -le 96 -and
            ($offset + 24 + $optional + $sections * 40) -le $Item.Length -and
            (($machine -eq 0x8664 -and $magic -eq 0x20b -and $optional -ge 112) -or
             ($allowX86 -and $machine -eq 0x14c -and $magic -eq 0x10b -and $optional -ge 96)))
    } finally { $stream.Dispose() }
}

function Assert-AlasioArchive([IO.Compression.ZipArchive]$Archive, [string]$Tag, $Manifest) {
    $policy = Get-Content -LiteralPath "$PSScriptRoot/alasio-runtime-policy.json" -Raw -Encoding utf8 | ConvertFrom-Json
    $excluded = [regex]::new(($policy.exclude -join '|'), 'IgnoreCase,CultureInvariant')
    $required = @(($policy.required + $policy.windows_binary.required) | ForEach-Object { "toolkit/$_" })
    $prefix = "$Tag-x64/"
    $indexName = 'AES-alasio.sha256'
    $index = $Archive.GetEntry($prefix + $indexName)
    if (!$index -or $index.Length -gt 32MB) { throw 'Invalid inventory size' }
    $reader = [IO.StreamReader]::new($index.Open(), [Text.UTF8Encoding]::new($false,$true))
    $hashes = [Collections.Generic.Dictionary[string,string]]::new([StringComparer]::Ordinal)
    try {
        while ($null -ne ($line = $reader.ReadLine())) {
            if ($line -cnotmatch '\A([a-f0-9]{64})  (.+)\z' -or !$hashes.TryAdd($Matches[2], $Matches[1])) {
                throw 'Malformed or duplicate inventory entry'
            }
        }
    } finally { $reader.Dispose() }
    $fields = [ordered]@{
        'toolkit/python.exe' = 'python_executable_sha256'
        'toolkit/uv.exe' = 'uv_executable_sha256'
        'toolkit/WebApp/AES.exe' = 'webapp_executable_sha256'
        'toolkit/WebApp/resources/app.asar' = 'webapp_asar_sha256'
        'toolkit/Lib/site-packages/alasio/deploy_data/webapp/app.asar' = 'webapp_asar_sha256'
        'toolkit/Lib/site-packages/alasio/deploy_data/frontend-manifest.pack' = 'frontend_manifest_sha256'
        'uv.lock' = 'uv_lock_sha256'
    }
    if ($Manifest.schema_version -ne 3 -or $Manifest.python_version -cne '3.10.20') { throw 'Wrong runtime version' }
    foreach ($name in $fields.Keys) {
        if (!$hashes.ContainsKey($name) -or $hashes[$name] -cne $Manifest.($fields[$name])) {
            throw 'Component digest differs from manifest'
        }
    }
    $frontend = 'toolkit/Lib/site-packages/alasio/deploy_data/frontend/'
    foreach ($name in @('gui.py','game_plugins.py','community/module/main.py','module/main.py',
        'module/config/_index/mod_entry.yaml','module/config_alasio/_index/mod_entry.py',
        'config/deploy.template.yaml','config/deploy.template-cn.yaml','config/template.json',
        'deploy/Windows/alasio_portable.py',($frontend + 'index.html')) + @($fields.Keys) +
        @($required | Where-Object { !$fields.Contains($_) })) {
        $item = $Archive.GetEntry($prefix + $name)
        if (!$item -or $item.Length -lt $policy.minimum_size) { throw "Missing or truncated component $name" }
        if ($name -match '\.(exe|dll)$' -and !(Test-AlasioWindowsHeader $item $policy.windows_binary $name.Substring(8))) {
            throw 'Invalid Windows binary'
        }
    }
    foreach ($pattern in @('assets/cn/*.png','assets/global_cn/*.png','assets/share/*.png','tasks/*.py',
        'toolkit/Lib/site-packages/pponnxcr/*',($frontend + '_app/*.js'))) {
        if (!($hashes.Keys -clike $pattern)) { throw "Missing release content $pattern" }
    }
    $frontendEntries = foreach ($name in ($hashes.Keys | Where-Object {
        $_.StartsWith($frontend, [StringComparison]::Ordinal)
    } | Sort-Object { $_.Replace('/', '\') })) {
        "$($name.Substring($frontend.Length))`t$($hashes[$name])`n"
    }
    $tree = [Text.Encoding]::UTF8.GetBytes(($frontendEntries -join ''))
    if ([Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($tree)) -ne $Manifest.frontend_tree_sha256) {
        throw 'Wrong frontend tree'
    }
    foreach ($entry in $Archive.Entries) {
        $name = $entry.FullName.Substring($prefix.Length)
        if ($name -match '(?:^|/)(?:\.{1,2}|[^/]*[. ])(?:/|$)|//|[\x00-\x1f]|^(?:tests|experiments|screenshots|logs?|\.git)/' -or
            $name -match '^deploy/Windows/(?:build_release_assets|portable_runtime)\.py$' -or
            ($name.StartsWith('toolkit/', [StringComparison]::OrdinalIgnoreCase) -and $excluded.IsMatch($name.Substring(8))) -or
            $name -match '(?:^|/)crops/|\.(?:db(?:-.*)?|sqlite3?|pfx|key|log)$|^config/(?!$|deploy\.template(?:-cn)?\.yaml$|template\.json$)' -or
            ($entry.ExternalAttributes -band 0xf0000000L) -eq 0xa0000000L) { throw 'Unsafe archive member' }
        if ($name.StartsWith('/')) { throw 'Invalid archive member root' }
        if ($name.EndsWith('/')) {
            if ($entry.Length -ne 0) { throw 'Unexpected directory data' }
            continue
        }
        if (!$name) {
            if ($entry.Length -ne 0) { throw 'Invalid archive root' }
            continue
        }
        if ($name -ceq $indexName) { continue }
        if (!$hashes.ContainsKey($name)) { throw 'Unindexed member' }
        $stream = $entry.Open()
        try { $actual = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($stream)).ToLowerInvariant() }
        finally { $stream.Dispose() }
        if ($actual -cne $hashes[$name]) { throw 'Corrupt indexed member' }
        [void]$hashes.Remove($name)
    }
    if ($hashes.Count) { throw 'Missing indexed member' }
}
