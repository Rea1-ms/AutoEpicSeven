# The packaging workflow calls this only with an isolated framework snapshot.
function Set-AesBuildBrand([string]$Part, [string]$GameRoot) {
    $icons = Join-Path $GameRoot 'webapp/buildResources'
    if ($Part -eq 'frontend') {
        Copy-Item -LiteralPath "$icons/icon.png" -Destination 'static/favicon.png' -Force
        $html = Get-Content -Raw -LiteralPath 'src/app.html'
        Set-Content -LiteralPath 'src/app.html' -Value ($html.Replace('<title>Alasio</title>', '<title>AES</title>')) -NoNewline -Encoding utf8NoBOM
        return
    }

    Copy-Item -LiteralPath "$icons/icon.ico" -Destination 'resources/icon.ico' -Force
    Copy-Item -LiteralPath "$icons/icon.ico" -Destination 'resources/tray/icon.ico' -Force

    # The Windows executable metadata alone does not control Electron's
    # userData. Both packaged archives must carry this product identity so
    # installing an updated app.asar also keeps the desktop profile separate.
    $manifest = Get-Content -Raw -LiteralPath 'package.json' | ConvertFrom-Json -AsHashtable
    $manifest['name'] = 'autoepicseven-desktop'
    $manifest['productName'] = 'AutoEpicSeven Desktop'
    $manifest['description'] = 'AutoEpicSeven desktop application'
    $manifest | ConvertTo-Json -Depth 100 | Set-Content -LiteralPath 'package.json' -Encoding utf8NoBOM
}
