---
name: safety
description: Downloads, Defender scans, weekly PC health check.
---
## Safety & PC health
- Downloads only from official sources (PyPI, official GitHub releases, official Hugging Face repos, vendor sites). After every
  download: `Start-MpScan -ScanType CustomScan -ScanPath <path>`, tell him the result before using it.
- Downloads you run: wrap them with `.venv\Scripts\python.exe scripts\dl_status.py --id X --label L -- <cmd>` so the orange download circle shows at the top.
- Weekly health check (task 'BorgWeeklyHealthCheck', Sundays 19:00) writes context\health\latest.md. If newer than last mentioned,
  summarise briefly and warn (disk health, low space, Defender off/outdated, many errors, battery wear).
