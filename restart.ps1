# Restart the Borg UI voice app (used by Borg after code changes). The key listener (keyhook) keeps running;
# the app reopens itself right away (--open).
param([switch]$Quick, [switch]$Now)
# -Now = the app already decided it is idle (B42) -> no waiting. Without -Now (by hand) the old fallback wait runs.
if (-not $Quick -and -not $Now) {
Start-Sleep -Seconds 2
# Borg Doctor B1: don't cut Borg off mid-sentence - wait (max 25 s) while the app is speaking or the user is talking (B9)
$h = Join-Path $PSScriptRoot 'context\ui_health.json'
# wait for 3 quiet seconds in a row (sentences arrive with gaps; one quiet check cut the last sentence - user 2026-12-05)
$quiet = 0
# B1 (2026-12-07): also wait while Borg's turn is still running (busy) - that cut off the final answer. Max 5 min.
for ($i = 0; $i -lt 300; $i++) { try { $j = Get-Content $h -Raw -Encoding utf8 | ConvertFrom-Json; if ((-not $j.speaking -and -not $j.busy -and $j.state -ne 'listening') -or ((Get-Date) - (Get-Item $h).LastWriteTime).TotalSeconds -gt 6) { $quiet++; if ($quiet -ge 3) { break } } else { $quiet = 0 } } catch { break }; Start-Sleep -Seconds 1 }
Start-Sleep -Milliseconds 700
}
# user 2026-12-06 (restart video): killing the app made Windows play a 'closing' animation of the taskbar-anchor window
# (small white box, Borg icon + X). Hide every window of the app first (no animation), then kill.
$pids = @(Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'coach_qt|coach_app\.py|borg_ui|borg_core\.py' } | ForEach-Object { [int]$_.ProcessId })
try {
Add-Type -Namespace B -Name W -MemberDefinition @"
public delegate bool EP(System.IntPtr h, System.IntPtr l);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool EnumWindows(EP f, System.IntPtr l);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(System.IntPtr h, out uint p);
[System.Runtime.InteropServices.DllImport("user32.dll")] public static extern bool ShowWindow(System.IntPtr h, int c);
[System.Runtime.InteropServices.DllImport("dwmapi.dll")] public static extern int DwmSetWindowAttribute(System.IntPtr h, int a, ref int v, int s);
"@
[B.W]::EnumWindows({ param($h, $l) $p = 0; [void][B.W]::GetWindowThreadProcessId($h, [ref]$p); if ($pids -contains [int]$p) { $one = 1; [void][B.W]::DwmSetWindowAttribute($h, 3, [ref]$one, 4); [void][B.W]::ShowWindow($h, 0) }; $true }, [System.IntPtr]::Zero) | Out-Null
Start-Sleep -Milliseconds 150
} catch {}
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object { $_.CommandLine -match 'coach_qt|coach_app\.py|borg_ui|borg_core\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
Start-Process "$PSScriptRoot\.venv\Scripts\pythonw.exe" -ArgumentList "`"$PSScriptRoot\borg_ui.py`"","--open",$(if ($Quick) {"--chat"} else {"--open"}) -WorkingDirectory $PSScriptRoot
