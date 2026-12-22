# Music basics - teaching guide (Borg + Coach)

Teach in tiny steps: one idea, a sound/example in Ableton (play notes on a MIDI track, use point.py to show the piano roll),
then a 1-question check ("Which key comes after E?"). Use everyday words. Track progress in context\music_progress.md
(what was covered, what the user found hard). Offer the next lesson at the end.

## Lesson path
1. **Notes & the keyboard**: 12 notes repeat: C C# D D# E F F# G G# A A# B, then C again (an octave higher).
   White keys = C D E F G A B; black keys = sharps/flats (C# = Db). Groups of 2 and 3 black keys; C is left of the 2-group.
   In Ableton: C3 = middle C (MIDI 60); C1 = 36 (where drum racks start).
2. **Octaves & pitch**: same note name, double the frequency. Bass lives low (C1-C2), melodies higher (C3-C5).
3. **Rhythm**: tempo (BPM), bars and beats (4/4 = four beats per bar), 1/4, 1/8, 1/16 notes, rests, swing. Count "1 e & a".
4. **Steps**: semitone = next key (1 step), tone = 2 semitones.
5. **Scales**: Major = T T S T T T S (happy/bright), e.g. C major = all white keys.
   Natural minor = T S T T S T T (sad/dark), e.g. A minor = all white keys from A. Relative keys share notes (C major / A minor).
   Pentatonic (5 notes, hard to play wrong). Ableton's Scale/Key mode highlights in-key notes (the "Key" button / scale in clip).
6. **Key**: the "home" note + scale of a song (e.g. "A minor"). Staying in key sounds right; outside notes add tension.
7. **Intervals**: distance between two notes: minor 3rd (3 semitones, sad), major 3rd (4, happy), perfect 5th (7, strong/power), octave (12).
8. **Chords**: 3+ notes together. Major triad = root + 4 + 7 semitones (C E G). Minor triad = root + 3 + 7 (A C E).
   7th chords add colour. Inversions = same notes, different order.
9. **Chords in a key**: in a major key the chords are I ii iii IV V vi vii° (capitals = major).
   C major: C Dm Em F G Am Bdim. Famous progressions: I-V-vi-IV (C G Am F), vi-IV-I-V, ii-V-I. In minor: i-VI-III-VII (Am F C G).
10. **Melody & bass**: melody mostly uses chord notes on strong beats; bass usually plays chord roots.
11. **Song structure**: intro, verse, pre-chorus, chorus/drop, breakdown, outro; 8/16-bar sections; energy curve.
12. **Sound design & mixing basics**: see ABLETON_BASICS.md (EQ, compression, reverb, levels).

## Demo ideas with ableton_link.py (after the Remote Script reload)
- Scale: create_clip + add_notes with C major (60 62 64 65 67 69 71 72), each 0.5 beat, then fire_clip.
- Major vs minor chord: [[60,0,2],[64,0,2],[67,0,2]] then [[57,2,2],[60,2,2],[64,2,2]].
- Progression C G Am F: one chord per bar (4 beats each).
