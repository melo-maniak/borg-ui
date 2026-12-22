# Ableton Live 12 - basics cheat sheet (for Borg and the Coach)

## The screen
- **Two main views**: Session (Tab key, grid of clips you launch; good for jamming/ideas) and Arrangement (timeline left->right; the finished song). Tab toggles.
- **Browser** (left, Ctrl+Alt+B): Sounds, Drums, Instruments, Audio Effects, MIDI Effects, Samples, Places/User Library. Drag items onto a track or empty space.
- **Detail view** (bottom, Shift+Tab switches clip <-> devices): Clip View (notes/sample) or Device View (instrument + effects chain, signal flows left->right).
- **Mixer** per track: volume, pan, sends (A Reverb, B Delay = return tracks), Mute (number button), Solo (S), Arm (record).
- Control bar (top): tempo (BPM), time signature, metronome, play/stop/record, loop, draw mode (B), Key/MIDI map.

## Tracks
- **MIDI track** (Ctrl+Shift+T): plays notes into an instrument (Drum Rack, Wavetable, Drift, Operator, Simpler...).
- **Audio track** (Ctrl+T): plays recorded audio/samples.
- **Return tracks**: shared effects (reverb/delay) fed by sends. **Main/Master**: final output - keep peaks below 0 dB.
- **Group tracks** (Ctrl+G). Freeze/Flatten to save CPU.

## Clips & MIDI
- Double-click an empty Session slot on a MIDI track = new empty 1-bar clip. Ctrl+Shift+M = insert MIDI clip in Arrangement.
- In the MIDI editor: draw mode B, double-click to add/remove notes, Ctrl+drag copy, Ctrl+D duplicate, Ctrl+U quantize, velocity lane below.
- Grid: Ctrl+1 narrower / Ctrl+2 wider. Loop brace sets clip length.
- Beat positions: 1 bar = 4 beats; 16th note = 0.25 beat. Beat 1 = 0.0, beat 2 = 1.0 ...

## Drum Rack
- 16 visible pads (4x4), each pad = a sample/instrument + its own effects. Kick usually C1 (MIDI 36), snare D1 (38), clap D#1 (39), closed hat F#1 (42), open hat A#1 (46).
- Kits: Browser > Drums (e.g. "909 Core Kit", "808 Core Kit"). Empty "Drum Rack" under Instruments: drag samples onto pads.
- Classic 4/4 house: kick every beat (0,1,2,3), clap/snare on 1 and 3 (beats 2 and 4), closed hats on off-beats (0.5,1.5,...) or every 16th.
- Hip-hop: kick 0, 1.75 (or 2.5), snare 1 and 3, hats 8ths, swing via Groove Pool.

## Sound shaping basics
- EQ Eight (cut lows below ~30-100 Hz on non-bass sounds), Compressor/Glue Compressor (control dynamics), Reverb/Delay (space - usually on returns), Saturator (warmth), Utility (gain, mono, width), Auto Filter (sweeps).
- Gain staging: aim tracks around -12..-6 dB peaks; Limiter only on the Main at the end.

## Workflow & shortcuts
- Space play/stop, F9 record, Ctrl+Z undo, Ctrl+S save, Ctrl+N new Live Set, Ctrl+Shift+S save as, Ctrl+R rename, Ctrl+E split, Ctrl+J consolidate, Ctrl+Shift+R export audio, Ctrl+, preferences.
- New project: File > New Live Set. Save it into its own folder (Live creates "Name Project" folder with Samples).

## What Borg can automate (python ableton_link.py ...)
- Inspect: session, selection, track, device, meters, drum_pads, browse.
- Build: create_midi_track, create_audio_track, create_clip, add_notes, fire_clip, stop_clips, tempo, view, load_device (category=drums for kits), delete_track, rename_track.
- Tweak: set_display / set_param / set_mixer / device_on / delete_device / transport / undo.
- NOT possible via the script: opening/creating/saving Live Sets (use the menu/keys - ask the user first), dragging in the UI. Show the user where with point.py.
- Example beat (track 3 with a 909 kit, slot 0, 1 bar):
  add_notes track=3 slot=0 notes='[[36,0,0.25,120],[36,1,0.25,120],[36,2,0.25,120],[36,3,0.25,120],[39,1,0.25,105],[39,3,0.25,105],[42,0.5,0.25,85],[42,1.5,0.25,85],[42,2.5,0.25,85],[42,3.5,0.25,85]]'
