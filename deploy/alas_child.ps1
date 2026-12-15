# Run each child with a new environment, including the bootstrap interpreter.
function New-AlasEnvironment {
    $map = @{}
    foreach ($key in 'SystemRoot','WINDIR','COMSPEC','PATHEXT','PROCESSOR_ARCHITECTURE','OS',
             'COMPUTERNAME','ProgramFiles','ProgramFiles(x86)','ProgramW6432','SystemDrive') {
        $value = [Environment]::GetEnvironmentVariable($key)
        if ($value) { $map[$key] = $value }
    }
    $map.PATH = "$PSHOME;$env:SystemRoot\System32;$env:SystemRoot"
    $map.POWERSHELL_UPDATECHECK = 'Off'
    $map.POWERSHELL_TELEMETRY_OPTOUT = '1'
    $map.NUMBER_OF_PROCESSORS = '1'
    $map.DOTNET_PROCESSOR_COUNT = '1'
    return $map
}

function Invoke-AlasProcess([string]$Tool, [string[]]$Arguments, [hashtable]$Variables,
                            [string]$Directory, [switch]$Capture) {
    if (![IO.Path]::IsPathFullyQualified($Tool) -or ![IO.Path]::IsPathFullyQualified($Directory)) {
        throw '必须使用明确的工具及工作目录。'
    }
    $spec = [Diagnostics.ProcessStartInfo]::new($Tool)
    $spec.WorkingDirectory = $Directory
    $spec.UseShellExecute = $false
    $spec.Environment.Clear()
    foreach ($key in $Variables.Keys) { $spec.Environment.Add($key, $Variables[$key]) }
    foreach ($item in $Arguments) { $spec.ArgumentList.Add($item) }
    $spec.RedirectStandardOutput = $Capture.IsPresent
    $child = [Diagnostics.Process]::Start($spec)
    try {
        if ($Capture) { $output = $child.StandardOutput.ReadToEnd() }
        $child.WaitForExit()
        if ($child.ExitCode -ne 0) { throw "原版子进程失败 ($($child.ExitCode))" }
        if ($Capture) { return $output }
    } finally {
        $child.Dispose()
    }
}

function Assert-AlasBootstrap([string]$Python) {
    # Verify the interpreter, its DLLs and import tree before executing any of it.
    $root = [IO.Path]::GetDirectoryName([IO.Path]::GetFullPath($Python))
    if ([IO.Path]::GetFileName($Python) -cne 'python.exe') { throw '准备解释器名称不符。' }
    for ($p = [IO.DirectoryInfo]::new($root); $p; $p = $p.Parent) {
        if ($p.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '准备目录存在重解析点。' }
    }
    $files = [Collections.Generic.SortedDictionary[string,string]]::new([StringComparer]::Ordinal)
    $queue = [Collections.Generic.Stack[string]]::new()
    $queue.Push($root)
    while ($queue.Count) {
        foreach ($file in [IO.DirectoryInfo]::new($queue.Pop()).EnumerateFileSystemInfos()) {
            if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw '准备解释器存在链接。' }
            if ($file -is [IO.DirectoryInfo]) { $queue.Push($file.FullName); continue }
            $name = [IO.Path]::GetRelativePath($root, $file.FullName).Replace('\','/')
            $files.Add($name, (Get-FileHash -LiteralPath $file.FullName).Hash.ToLowerInvariant())
        }
    }
    $lines = [Text.StringBuilder]::new()
    foreach ($key in $files.Keys) { [void]$lines.Append($key + ' ' + $files[$key] + [char]10) }
    $hash = [Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($lines.ToString()))
    if ($files.Count -ne 2270 -or [Convert]::ToHexString($hash) -ne
        'dc1e8c96d5328c7392c4be3a83c157b36459605e4a901a9c78737a4b90da802f') {
        throw '准备解释器目录与固定原件不符。'
    }
}
