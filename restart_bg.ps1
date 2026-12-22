# Restart the app WITHOUT a PowerShell window (B6) and WITHOUT cutting anyone off (B1/B42, 2026-12-07).
# Default: only drop context\restart_request.json - the app restarts itself the moment its own state is idle
# (borg_ui._restart_check; questions arriving meanwhile are parked and replayed). No timers, no guessing.
# -Now: restart immediately (used by the app itself, or by hand if the app is frozen). App not running -> starts it now.
param([int]$Delay = 0, [switch]$Quick, [switch]$Now)
$running = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'coach_qt|borg_ui' }).Count -gt 0
if (-not $Now -and $running) {
    $j = '{"t": "' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + '", "quick": ' + $(if ($Quick) {'true'} else {'false'}) + '}'
    [IO.File]::WriteAllText((Join-Path $PSScriptRoot 'context\restart_request.json'), $j, (New-Object Text.UTF8Encoding($false)))
    "requested - the app restarts itself when idle"; return
}
# user 12-16: a restart now fulfils any pending request -> never restart twice
Remove-Item (Join-Path $PSScriptRoot 'context\restart_request.json') -ErrorAction SilentlyContinue
$cmd = "powershell -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -Command `"Start-Sleep $Delay; & '$PSScriptRoot\restart.ps1' -Now $(if ($Quick) {'-Quick'})`""
$si = New-CimInstance -ClassName Win32_ProcessStartup -ClientOnly -Property @{ ShowWindow = [uint16]0 }
(Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $cmd; CurrentDirectory = $PSScriptRoot; ProcessStartupInformation = $si }).ReturnValue
