param([string]$Python)
$ErrorActionPreference='Stop'
. "$PSScriptRoot/../../deploy/alas_child.ps1"
$env:ALAS_DUMMY_EMPTY=''
$env:ALAS_DUMMY_VALUE='unchanged'
$env:ALAS_DUMMY_MORE='extra'
$env:UV_INDEX='synthetic'
$env:NODE_OPTIONS='sentinel'
$env:PYTHONPATH='sentinel'
$clean=New-AlasEnvironment
$probe=@'
import os, sys
for k in ('ALAS_DUMMY_EMPTY','ALAS_DUMMY_VALUE','ALAS_DUMMY_MORE','UV_INDEX','NODE_OPTIONS','PYTHONPATH'):
    assert k not in os.environ, k
assert sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode
assert sys.argv[1:4] == ['one space', '', 'literal"arg']
assert os.getenv('NUMBER_OF_PROCESSORS') == '1'
assert os.getenv('UV_OFFLINE') == ('true' if sys.argv[4]=='bound' else None)
print('verified')
'@
foreach ($stage in 'bootstrap','bound') {
    if ($stage -eq 'bound') { $clean.UV_OFFLINE='true' }
    $result=Invoke-AlasProcess $Python @('-I','-B','-S','-c',$probe,'one space','','literal"arg',$stage) $clean $PSScriptRoot -Capture
    if ($result.Trim() -cne 'verified') { throw 'Unexpected stdout' }
    Write-Output "PASS $stage isolation and arguments"
}
if (!(Test-Path Env:ALAS_DUMMY_EMPTY) -or $env:ALAS_DUMMY_VALUE -cne 'unchanged' -or
    $env:ALAS_DUMMY_MORE -cne 'extra' -or $env:UV_INDEX -cne 'synthetic') { throw 'parent altered' }
Write-Output 'PASS parent unchanged'
try {
    Invoke-AlasProcess $Python @('-I','-B','-S','-c','raise SystemExit(17)') $clean $PSScriptRoot
    throw 'unexpected acceptance'
} catch {
    if ($_.Exception.Message -notmatch '\(17\)') {throw}
    Write-Output 'REJECT child exit 17'
}
exit 0
