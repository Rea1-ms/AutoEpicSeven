#Requires -Version 7.0
[CmdletBinding()]
param(
    [Parameter(Mandatory)]
    [string]$Destination,
    [string]$CacheRoot
)

$ErrorActionPreference = 'Stop'
$url = 'https://github.com/astral-sh/python-build-standalone/releases/download/20260414/cpython-3.10.20%2B20260414-x86_64-pc-windows-msvc-install_only.tar.gz'
$expectedHash = '0d828683d30185ab9f1110ad2194ef384cef0533b8e0da7e03ce837548841788'

# A new directory keeps parallel runs and interrupted downloads independent.
$directory = New-Item -ItemType Directory -Path $Destination
$archive = $null
if ($CacheRoot) {
    . "$PSScriptRoot/build_cache.ps1"
    $cacheDir = Join-Path $CacheRoot "python/$expectedHash"
    $archive = Find-AesArchive $cacheDir $expectedHash
}
if ($archive) {
    Write-Host "Reusing verified portable Python: $archive"
} else {
    $archive = if ($CacheRoot) { New-AesPendingArchive $cacheDir } else { Join-Path $directory.FullName 'cpython-3.10.20-windows-x64.tar.gz' }
    Write-Host 'Downloading portable CPython 3.10.20 (Windows x64)'
    Invoke-WebRequest -Uri $url -OutFile $archive
    if ($CacheRoot) { $archive = Publish-AesArchive $archive $expectedHash }
    elseif ((Get-FileHash -LiteralPath $archive).Hash -ne $expectedHash) {
        throw "Portable Python archive failed SHA-256 verification: $archive"
    }
}

& tar.exe -xzf $archive -C $directory.FullName
if ($LASTEXITCODE -ne 0) {
    throw "Could not extract the portable Python archive: $archive"
}
$runtime = Join-Path $directory.FullName 'python'
if (-not (Test-Path -LiteralPath (Join-Path $runtime 'python.exe') -PathType Leaf)) {
    throw "Portable Python executable missing after extraction: $runtime"
}
return $runtime
