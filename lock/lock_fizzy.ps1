# FIZZY safe lock (2.2.2, same as CRIM COIN and SHAME COIN): blocks changing and deleting the program files,
# never reading them. It reads every file back after locking. If one can't be read, it removes the whole lock.
# Data files (chain, wallet, pool balances, settings) are NOT locked: FIZZY keeps writing those.
param([switch]$Unlock)
$ErrorActionPreference = 'Stop'
$base = Split-Path -Parent $PSScriptRoot
$patterns = '*.py','*.html','*.dll','*.c','*.bat','rx_source\*.cpp','rx_source\*.sh','MANIFEST.sha256','MANIFEST.sig'
$files = @(foreach ($p in $patterns) { Get-ChildItem -Path (Join-Path $base $p) -File -ErrorAction SilentlyContinue })
if ($files.Count -eq 0) { Write-Host 'RESULT: NOTHING FOUND TO LOCK'; exit 1 }

$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User
# Set through .NET, which leaves SYNCHRONIZE out of a deny rule. icacls kept it in, which blocked reading.
$rule = New-Object System.Security.AccessControl.FileSystemAccessRule($me,
  'WriteData, AppendData, WriteExtendedAttributes, WriteAttributes, Delete', 'Deny')

function Unlock-One($f) {
  $acl = $f.GetAccessControl('Access')
  [void]$acl.RemoveAccessRule($rule)
  $f.SetAccessControl($acl)
  [System.IO.File]::SetAttributes($f.FullName, 'Normal')
}

if ($Unlock) {
  foreach ($f in $files) { & icacls $f.FullName /remove:d $env:USERNAME | Out-Null; [System.IO.File]::SetAttributes($f.FullName, 'Normal') }
  Write-Host "RESULT: UNLOCKED $($files.Count) files."
  exit 0
}

$done = @()
$bad = $null
try {
  foreach ($f in $files) {
    $done += $f
    Unlock-One $f
    $f.IsReadOnly = $true
    $acl = $f.GetAccessControl('Access')
    $acl.AddAccessRule($rule)
    $f.SetAccessControl($acl)
    [void][System.IO.File]::ReadAllBytes($f.FullName)
  }
} catch {
  $bad = "$($done[-1].Name): $($_.Exception.Message)"
}

if ($bad) {
  Write-Host "Problem with $bad"
  foreach ($f in $done) { try { Unlock-One $f } catch { Write-Host "Could not unlock $($f.Name)" } }
  Write-Host 'RESULT: NOT LOCKED - the lock was removed again. Run UNLOCK_FIZZY.bat to be sure.'
  exit 1
}
Write-Host "RESULT: LOCKED $($files.Count) files. All of them can still be read."
Write-Host 'To unlock (before updating or signing a release), run UNLOCK_FIZZY.bat.'
