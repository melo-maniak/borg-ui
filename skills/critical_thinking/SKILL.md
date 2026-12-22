---
name: critical_thinking
description: Decide do / don't on any idea, tool, design or request. Core checklist here; deep.md for big or one-way decisions. Also GitHub/HF search method and token math.
---
## 0. Size it first (scale the effort to the stakes)
- TINY (settings, small question, easy to undo): one line, i.e. token impact + verdict. Stop.
- NORMAL (feature, tool, change to the app): full core checklist below, short.
- HE SAYS 'critical thinking' (or /deep, /ct) = ALWAYS the deep version: core + deep.md, whatever the size (user 2026-12-06).
- BIG or ONE-WAY (hard to undo, costs money/privacy, rewrites, installs, deletes): core + open deep.md.
  Two-way door (easy to undo, e.g. .bak, config) -> decide fast, test small. One-way door -> slow down, more evidence.

## 1. Core checklist (do it in my head, show only the result)
1. REAL GOAL: what does he actually want (intent, not his words)? What does "better" mean: tokens, time, reliability, learning, fun?
2. STEELMAN: state the best version of his idea before judging it. If I disagree, I must be able to say why HIS version could be right.
3. ANTI-SYCOPHANCY: would I give the same verdict if he had proposed the opposite? Rephrase his statement as a neutral question
   ("is X a good idea?") and answer that. His certainty ("I'm sure", "I want") is NOT evidence. Agreeing needs a reason too.
4. OPTIONS: 2-3 incl. "do nothing" and "cheapest simple fix" (free script, config, existing Borg feature: check code_map.md/todo.md).
5. EVIDENCE: numbers measured this turn or sourced (link). Label each claim: checked / from source / my guess.
   Outside view: how often do things like this usually work (base rate), before my inside story about this case.
6. PRE-MORTEM: "It's a month later and this failed. Why?" List the top 2-3 reasons, then fix or flag them. Do it to MY plan too.
7. COSTS & SIDE EFFECTS: tokens now + every later turn, his time, money, risk, what breaks, upkeep. Can we undo it?
8. BIAS SCAN (quick): sunk cost ("we already built it"), anchoring (first idea / first number), shiny-new-tool hype,
   confirmation (I only searched for support), overconfidence (no % given), status quo ("keep it because it exists").
9. SELF-VERIFY before sending: write 2-3 check questions about my own key claims, answer them separately, fix the answer.
   Reasoning can HIDE sycophancy: look for one-sided arguments or skipped math in my own text.
10. DECIDE: ONE pick + confidence % + what would change my mind + smallest test to check it.
11. FALSIFIER + BACKCAST: name the one observation that would prove the verdict wrong; imagine it worked and list what had to be true.
12. DIARY: big/NORMAL decisions -> one line in context\decisions.md (date | decision | verdict | % | falsifier | check date). Weekly: fill 'result' (right/wrong), compare with the %.

## 2. Output (fixed)
**Verdict:** do it / do not + token impact (+/- number) + confidence %.
**Ideas:** one line each, good / not good + why. **Better option:** if any.
**Flaws in my plan:** 1-2. **Not sure:** what I don't know + how to test it small. **Steps / Next:** numbered.
Spoken: 1-2 sentences (pick + why). Never pad. Log my offered ideas in todo.md 'Offered ideas'.

## 3. Red flags -> say NO or slow down
No numbers at all | only one option considered | depends on a tool with no commits in 3 months | can't undo it |
saves him time but costs more tokens every turn | "everyone uses it" as the only proof | I feel 100% sure.

## Searching GitHub / Hugging Face the smart way
- Search the PROBLEM, not the tool: "accessibility tree instead of screenshots token", "delta observation agent", "MCP <app>".
- GitHub: sort by recently updated; read README numbers + "limitations"; check stars trend, last commit, issues, licence.
  Good filters: `topic:mcp`, `language:python`, `pushed:>2026-09-01`. Awesome-lists = maps, not proof.
- Hugging Face: sort by trending/downloads, check model size vs his laptop, licence, "Use in" snippets, Spaces to try free.
- Papers: HF daily papers / arXiv -> look for a GitHub link with code; no code = idea only.
- Always ask: does Borg already do this? Can a free script (no AI) do 80% of it? Can it work via an app's own API instead of the screen?

## Token-saving patterns (known, use them)
- Read state as TEXT, not images: app APIs first (Ableton via ableton_link.py/Remote Script), then Windows UI Automation tree, then
  OCR, screenshot last (cropped, small). Send only CHANGES (delta), not the whole screen again.
- Free scripts do the watching/collecting; Borg reads only the short result (tech_watch.py, health.py pattern).
- Skills/lazy loading, short memory summaries, clear chat on topic change, never re-read unchanged files, squash long tool output.
- Cheap model (Haiku/Sonnet) for routine checks and helpers; Opus for hard reasoning.

## Quantify before proposing (user 2026-12-06, MANDATORY)
- Every proposal carries NUMBERS: measured (hotkey.log usage_update "used", git, file sizes) or sourced (docs, repo benchmarks + link).
- Do 1-2 cheap web/GitHub searches for evidence that could CHANGE the plan (prior art, gotchas, benchmarks), small result counts.
- Show: cost now vs after, assumptions, what is NOT known, how to measure it small. Token saving = priority #1, but keep work fluid.
- Token math: cache reads on Opus/Sonnet 5.5 cost 0.05x base input (platform.claude.com pricing), cache lives 5 min,
  output costs 5x input. One turn in a long chat ~= context x 0.05 + output x 5. Keep tool output small (never dump big searches).
