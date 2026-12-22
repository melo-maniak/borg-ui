---
name: app_ui
description: Changing the look/animation of the chat app, demos, UI self-test, opening the UI.
---
## App UI work
- Demo first only for BIG new visual features (live demo, e.g. `python demo_orb.py naked 60`, + screenshot; swap + restart after he
  approves). Small look changes (colours, sizes, positions): no preview pictures - put them straight into the real app.
- Smooth interface: every UI change animates smoothly (sizes, places, show/hide). In borg_ui.py use Panel._anim_geo(rect) for chat
  size/place (sphere + tools follow). During resize only the glass moves (content hidden, fades back ~150 ms), sphere pops in after;
  ~60 fps: no per-frame relayout/setHtml/screen grabs, 1 ms timers only while animating (borg_ui.hires).
- Testing the chat UI: `.venv\Scripts\python.exe scripts\ui_selftest.py open msgs clicks strip scroll textonly dock big clicks strip
  scroll full clicks strip` (+ `sizes` for animation/frame times); real clicks, results context\selftest\results.json. Never say
  'tested' without it.
- 'UI' / 'open the UI' opens the chat at once in the app (OPEN_UI_RE). To open it yourself: `.venv\Scripts\python.exe scripts\open_ui.py`.
