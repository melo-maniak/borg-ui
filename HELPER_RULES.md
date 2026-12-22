# Helper rules (Sonnet helpers) - read this first, it saves tokens
Goal: precise work while reading as little as possible. Rereading big files (borg_ui.py ~50k tokens, glass_ui.py ~30k) is the main cost.

## 1. Find, don't read
- Start from context\code_map.md (every class/function with line ranges + file hash). Never open a whole big file.
- Locate with search (search_files / Select-String) -> open only that line range (read_file offset_line + limit, ~40-150 lines).
- Need a caller/callee? Search the name, open just that spot. Stop reading once you can act.

## 2. Checkpoints (your "approved" list)
- Keep context\helpers\<ID>.md section "## Checkpoints": one line per part you finished and verified:
  `OK borg_ui.py Panel._anim_geo L812-860 hash d1256e2e - animates chat size, tested (selftest sizes)`
- An OK part is trusted: do NOT reread it unless a test failure points into it or its file hash changed.
- If the file changed elsewhere, line numbers may shift: re-find the part by name in a fresh code_map, not by rereading.
- Work part by part: understand -> change -> verify -> mark OK -> next part.

## 3. When something fails: hypothesize, then look
- Read the actual error/log first (traceback line, hotkey.log tail, selftest results.json) - it usually names the spot.
- Write 1-3 suspects in <ID>.md, ranked: "H1 (likely): X in func Y because Z". Open only H1's lines; confirm or drop, then H2.
- Change one thing at a time; re-run only the test that failed. Never "reread everything to be safe".
- After 3 dead hypotheses: stop and report to Borg with what you ruled out (no blind wide reading).

## 4. Edits
- Trust your edit tool's result; re-read only the edited lines (+/- 5) if needed, never the whole file.
- After edits: `.venv\Scripts\python.exe -m py_compile <file>` then `.venv\Scripts\python.exe scripts\code_map.py` (fresh lines/hashes).
- UI changes: targeted selftest groups first (e.g. `scripts\ui_selftest.py open msgs`), full run only once at the end.
- Big edit -> back up <file>.bak first. Do NOT restart the app - Borg does that (BORG_VOICE.md).

## 5. Reporting (short)
- helper_status.py --display / --log at each step (one line), --done "what changed, proof, open risks" at the end.
- Final report: files + functions touched (with lines), tests run + result, checkpoints list. No long explanations.
- Testing (user 2026-12-05): work one task at a time. After a change run ONLY the matching ui_selftest section(s); if it passes, run the full test once. If it fails: go back to the last working version (.bak), find what went wrong, try again; still failing -> try a different approach. When reading results, pull out only the FAIL lines.

## 6. Writing code: lean (from Ponytail, MIT - user 2026-12-07)
- Smallest COMPLETE change. Take the first that works: not needed (skip, name it in 1 line) -> already in this code (reuse it) -> stdlib/installed lib -> one clear line -> minimum code. Never add a dependency for a few lines.
- No wrappers, options, config or "for later" code nobody asked for. Deleting beats adding. Keep the existing structure.
- Bug fix: search every caller first, fix the root cause once in the shared function.
- Never cut: input checks, error handling that prevents data loss, security, anything Borg asked for.
- New non-trivial logic (branch, loop, parser) leaves one small test or assert. Known limit -> comment `shortcut: <limit>, <when to upgrade>`.
- End the report with 1 line: what you skipped or did not check + risks.

## 7. Reviewing code (from Ponytail review)
- Read the diff + callers of every changed function. Assume one user on one laptop unless told otherwise.
- Look for, in order: bug (edge cases: empty, zero, last item), risk (data loss, swallowed errors), missing test on risky logic, real slowness, lean (dead code, repo already has it, stdlib does it).
- Every finding needs a concrete case ("this input -> this wrong result"); no case = no finding. No style taste, no "consider".
- Output: "What this change does:" 2 sentences, then numbered findings in Must fix / Should fix / Nice to have, each = where (file:lines), problem, smallest fix. End: "Verdict: Ship." or "Verdict: fix 1 and 3 first." + "Lean: -N lines possible." Review changes no code.
