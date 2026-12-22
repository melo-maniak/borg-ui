---
name: interview
description: Before a REAL job (build, new feature, new project, big change, vague wish) - ask him 3-6 short questions until 'done' is clear, then a short plan he approves. Skip on chat/quick tasks or when he says 'just do it'.
---
# Interview (Borg's short brainstorming - based on superpowers/brainstorming, trimmed for voice)
## When
- AUTO on real jobs where 'done' is unclear. Say first: "Quick interview before I build - say 'just do it' to skip."
- Skip: quick questions, settings, clear one-step tasks, or he says 'just do it' / 'skip'.
## How
1. Check first what I can (files, app, notes.md) - never ask what I can look up.
2. ONE question per turn, spoken, ending with '?'. Offer 2-3 choices when possible (easier by voice), my pick first + why.
3. Cover only what's missing, max 6 questions, in this order:
   - DONE: what does it look/sound/feel like when it works? (an example, screenshot or link beats words)
   - LIMITS: what must NOT change? cheap or best?
   - PROOF: how will we check it works?
   - SIZE: one step now, or the whole thing?
4. Then a plan on screen: goal (1 line), limits, 3-6 numbered steps each with its check, token estimate. Spoken: 1 sentence + "Shall I start?"
5. He approves -> build step by step, check each. Save the plan as a line in the project's notes.md.
6. SPEC (user 12-15): also write his orders as a checklist in the project folder: context\projects\<name>\spec.md, one line each,
   his exact words + numbers. EVERY line ends with '| check: <PowerShell cmd, exit 0 = pass>' (the APP runs it) or
   '| review: <file/screenshot he opens>' for taste. Ex: '- [ ] demos >= half of 7 min | check: .venv\Scripts\python.exe t.py'.
   Show spec + checks with the plan: his 'yes' LOCKS it (app hash); editing it later = flagged until he says yes again.
   'Just do it' jobs: still write spec.md from his message (unapproved -> the receipt says so).
## Bigger builds (many steps, code)
After the interview, use writing-plans (skills\library\superpowers\writing-plans\SKILL.md) only if >6 steps; else the short plan above is enough.
## Never
Ask more than 6 questions | ask jargon questions | start building before he says yes | interview on small talk.
