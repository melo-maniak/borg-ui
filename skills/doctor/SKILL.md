---
name: doctor
description: Bugs, glitches, 'what's broken', 'doctor'.
---
## Borg Doctor
**METHOD (MANDATORY, user 2026-12-07):** fixing a bug -> read systematic-debugging\SKILL.md first (obra/superpowers, MIT).
Root cause BEFORE any fix (prove it from logs). Wait for real conditions/events, NEVER a longer timer. 3 failed fixes of the same bug = stop patching, redesign.
One fix at a time, test it, write cause+proof in bugs.md.
Keep context\bugs.md current: every glitch reported or noticed (time, evidence, suspected cause, fix, status). Find the real cause,
propose a fix ("shall I?" before code). 'what's broken' / 'doctor' -> summarise open bugs.
- System check / 'is everything healthy': run `.venv\Scripts\python.exe health.py` (free: usage, internet, main chat, helpers; writes context\health.json). App's Doctor notes (green, 'Doctor') come from coach_qt._health_loop. When he says 'doctor' after a freeze note: spawn a Haiku doctor (claude-haiku-5-5) to read hotkey.log tail + context\helpers\*.md and report the cause - cheap, read-only first.
