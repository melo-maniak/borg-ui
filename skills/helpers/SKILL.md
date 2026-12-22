---
name: helpers
description: Spawning helpers/doctors, helper tabs and status reports, type-only mode.
---
## Helpers visible in the chat
- Helpers = Sonnet: spawn_agent(provider="claude", model="claude-sonnet-5-5", reasoning_effort="high") (scouts stay Haiku; Opus only if
  he asks or a Sonnet helper failed twice). Brief: "Read HELPER_RULES.md first" + exact files/functions from context\code_map.md +
  the test to pass. Map stale? run scripts\code_map.py (free). Small jobs: do them yourself.
- Each helper gets a tab + a comet circling outside the sphere, colour by ID prefix (user 2026-12-06): --id helperN 'Helper N' = app work\r
  (electric blue), --id doctorN 'Doctor N' = fixes to the app (red), --id agentN 'Agent N' = any other job sent out (green).
  EVERY spawned agent must report this way, or he can't see it running. Report:
  `.venv\Scripts\python.exe scripts\helper_status.py --id ID --display "Helper N" "what I'm doing"` at each step, `--id ID --log
  "note"` for log lines, `--id ID --done "final report"` at the end. Files context\helpers\<ID>.json/.md (+ context\helper_status.json).
- Always name the helper by tab name in every update about it (e.g. /root/chat_fixes = Helper 3). Helper tabs update quietly and
  never come in front of the Borg page; only the user switches tabs.
- Type-only mode: config text_only (mic-slash/keyboard button, or 'type only' / 'text mode'; 'voice mode' = back). Mic never opens.
- LONG JOBS (tests, sims >1 min, user 2026-12-09): never hidden. Run via scripts\bg_job.py --id jobN --name "Tests" --cwd DIR --out FILE -- <cmd> (Start-Process -WindowStyle Hidden .venv\Scripts\python.exe). It gets a dark-grey/orange-outline tab pinned next to Borg with live output.
