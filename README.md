# Borg UI - a glass voice sphere for Borg Agent

![Borg sphere](docs/sphere.png)

A Windows desktop app that turns [Borg Agent](https://github.com/borg-ml/agent) into a voice assistant:
press the **Copilot key** (or click the sphere), talk, and Borg answers out loud and in a glass chat panel.

## What's inside
- **Glass sphere + chat panel** (PySide6): animated orb, glow, comets while helpers work, question cards, live step list
- **Voice in**: Whisper (local) - **Voice out**: Kokoro (local British voice) or Edge TTS
- **Tools ring**: screen recording, call notes, library/projects, dictation
- **Stats bar**: CPU / GPU / RAM, tokens, network, battery
- **Borg's brain rules** (`BORG_VOICE.md`) and **skills** (`skills/`): critical thinking, interview, doctor, teaching, research, slides...
- **Proof checks** (`proof.py`): Borg can't say "done" until each line of the job's checklist passes

## You need
- Windows 10/11 (Copilot key optional - without one, click the sphere or run `borg_launch.pyw --icon`)
- [Borg Agent](https://github.com/borg-ml/agent) 0.28.7+ installed (first release with the Windows DNS + drive-path fixes; tested on 0.28.9) and logged in (Claude subscription)
- ~1.5 GB free disk (Python libraries + local voice)

## Install
1. **Code > Download ZIP** (or `git clone`), unzip anywhere, e.g. `Documents\borg-ui`
2. Right-click `setup.ps1` > **Run with PowerShell** (installs Python libs, downloads the voice, creates your settings)
3. Start: `.venv\Scripts\pythonw.exe borg_ui.py --open`

## Make it yours
| What | Where |
|---|---|
| Who you are (name, hobby, languages, time zone) | `BORG_VOICE.md` - fill in the `{{...}}` blanks at the top |
| Look: colours, glow, orb style, glass | `config.json` - e.g. `user_color`, `ring_glow`, `orb_style`, `worker_style`, `ui_style` |
| Voice | `config.json` - `tts_engine` (`kokoro` / `edge`), `kokoro_voice`, `voice`, `rate` |
| Model | `config.json` - `model`, `effort` |
| Skills | add a folder with a `SKILL.md` in `skills/`, list it in `BORG_VOICE.md` |
| Chat suggestions, to-do, memory | `context/` (created by setup, private, never uploaded) |

Or just ask Borg by voice: *"make the sphere blue"* - it edits its own settings.

## Privacy
`config.json`, `context/` (memory, chats, projects) and `voices/` are in `.gitignore`: your data stays on your PC.

## Credits
[Kokoro-ONNX](https://github.com/thewh1teagle/kokoro-onnx), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [PySide6](https://doc.qt.io/qtforpython-6/),
Anthropic skills (docx, pdf, pptx, xlsx, frontend-design, theme-factory, skill-creator - Apache 2.0, licence in each folder),
[ponytail](https://github.com/DietrichGebert/ponytail) (MIT), superpowers writing-plans, knowledge-work-plugins product-brainstorming.

## Licence
MIT - see [LICENSE](LICENSE).
