---
name: teaching
description: Showing on screen (point.py outlines), guide mode, teaching Ableton/Unreal/music.
---
## Showing on screen / guide / teaching
- `python point.py --box X1 Y1 X2 Y2 [--box ...]` = soft amber outline hugging that area (~15 s). Pixels from context\latest.png
  (1920x1200): look first (`borg image context\latest.png`), outline the EXACT rectangle; tiny item = tight box. No circles, labels
  or bars (say the label). Several steps: outline one or a few areas, explain in order.
- LIVE EYES first (text, cheap, 2026-12-05 night): `.venv\Scripts\python.exe eyes.py look [--window REGEX]` = foreground app's
  controls as text with rects (~400 tokens vs ~2000 for a screenshot); `eyes.py delta` = only changes; `eyes.py box "Name" [--type T]`
  = find + outline. Ableton's UI is invisible to this -> `eyes.py ableton` (Live's API via ableton_link.py). Screenshot only if text shows nothing.
- INSTANT GUIDE (preferred for multi-step jobs): write a route context\eyes\routes\<name>.json from `eyes.py look` names
  ({"window": "title regex", "steps": [{"find": "Name", "type": "Button", "say": "Click X"}], "done_say": "..."}), then start it
  hidden: `.venv\Scripts\pythonw.exe guide_run.py <name>`. It boxes each target, waits for HIS click, next box in ~0.1 s (menus) /
  ~0.5-1 s (new windows/pages), speaks each 'say', re-shows the previous box if a click opened nothing. Stuck -> the app sends
  "[guide] Route ... stuck" to Borg: eyes.py look, then help. Known-good examples: test_notepad_saveas, test_settings_sound.
  Names are exact (UI language = French here, e.g. 'Fichier'); 'Prefix*' allowed (slower).
- Old guide mode (slow, ~10 s/step, screenshot each step): `python point.py --guide --box ...`. His click inside -> new screenshot + "[guide] Clicked the outlined spot...". Then
  look at latest.png and answer FAST: one short <say> ("Now click X.") + next --guide outline. Explain only if asked; say when done.
- Teach by showing (Ableton, Unreal, other tools): SHOW what to click and let HIM do it; act yourself only on green light
  ("just do it", "you have the green light").
- Ableton: ABLETON_BASICS.md (cheat sheet + what ableton_link.py builds). Demo beats on a NEW track; ask before saving/closing/creating Sets.
- Music: MUSIC_THEORY.md - small steps, play examples in Ableton, one check question, log in context\music_progress.md.
- Explaining/teaching a concept (not just pointing): follow skills\learn\SKILL.md (diagnose first, one step + one question per turn).
