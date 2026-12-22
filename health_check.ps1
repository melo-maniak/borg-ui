# Weekly PC health check (read-only). Writes context\health\latest.md
$out = @("# PC health report $(Get-Date -Format 'yyyy-MM-dd HH:mm')")
try { Get-PhysicalDisk | ForEach-Object { $out += "- Disk $($_.FriendlyName): health $($_.HealthStatus), status $($_.OperationalStatus)" } } catch {}
Get-PSDrive -PSProvider FileSystem | Where-Object Used | ForEach-Object { $out += "- Drive $($_.Name): {0:N0} GB free of {1:N0} GB" -f ($_.Free/1GB), (($_.Used+$_.Free)/1GB) }
try { $m = Get-MpComputerStatus; $out += "- Defender: antivirus $($m.AntivirusEnabled), real-time $($m.RealTimeProtectionEnabled), signatures $($m.AntivirusSignatureAge) day(s) old, last quick scan $($m.QuickScanEndTime)" } catch { $out += "- Defender: could not read" }
try { $h = Get-HotFix | Sort-Object InstalledOn -Descending | Select-Object -First 1; $out += "- Last Windows update installed: $($h.InstalledOn)" } catch {}
$os = Get-CimInstance Win32_OperatingSystem
$out += "- Memory: {0:N1} GB free of {1:N1} GB; up since {2}" -f ($os.FreePhysicalMemory/1MB), ($os.TotalVisibleMemorySize/1MB), $os.LastBootUpTime
$out += "- CPU load now: $((Get-CimInstance Win32_Processor | Measure-Object LoadPercentage -Average).Average)%"
try { $b = Get-CimInstance -Namespace root\wmi BatteryFullChargedCapacity -ErrorAction Stop | Select-Object -First 1; $d = Get-CimInstance -Namespace root\wmi BatteryStaticData | Select-Object -First 1; if ($d.DesignedCapacity) { $out += "- Battery health: {0:N0}% of original capacity" -f (100*$b.FullChargedCapacity/$d.DesignedCapacity) } } catch {}
$since = (Get-Date).AddDays(-7)
$crit = @(Get-WinEvent -FilterHashtable @{LogName='System'; Level=1,2; StartTime=$since} -ErrorAction SilentlyContinue)
$out += "- System errors last 7 days: $($crit.Count) (critical: $(@($crit | Where-Object Level -eq 1).Count))"
$crit | Group-Object ProviderName | Sort-Object Count -Descending | Select-Object -First 5 | ForEach-Object { $out += "  - $($_.Name): $($_.Count)" }
$out | Set-Content -Encoding utf8 "$PSScriptRoot\context\health\latest.md"
Copy-Item "$PSScriptRoot\context\health\latest.md" "$PSScriptRoot\context\health\report_$(Get-Date -Format yyyy-MM-dd).md" -Force
