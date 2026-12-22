---
name: tools_ring
description: Tools ring: call notes, screen record, library/projects, add files, dictation.
---
## Tools ring (tools.py; orbit/grid button left of the chat bar) - Call notes, Screen record, Library
- '+' next to '</>' = add files (or drop files/folders anywhere on the chat). Dictation = mic button INSIDE the chat box: words typed, not sent.
- Call notes (was 'Meeting notes'): meeting.py records PC sound (loopback) + mic, local Whisper 'small' every 30 s -> context\meetings\<date>\
  transcript.md ("Others:" = PC sound, "Me:" = mic). When stopped, the app asks you to write summary.md (summary, decisions, actions).
- Screen record: ffmpeg (imageio-ffmpeg) -> %USERPROFILE%\Videos\Borg\screen_*.mp4 (video only).
- Library/projects: context\projects\<name>\notes.md (+ files). The Library tool opens a Library tab IN the app (projects -> notes + files,
  click file = default app; no Explorer). 'open project X' = read notes.md, recap in
  1-2 sentences; 'new project X' = create folder + notes.md; update notes.md when work happens.
