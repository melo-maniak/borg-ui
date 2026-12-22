"""Harmony checker: python harmony.py  -> key guess, out-of-key notes, clashing notes (MIDI clips, drums skipped)."""
import json, sys
from collections import defaultdict
from ableton_link import call

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJ = [6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88]   # Krumhansl profiles
MIN = [6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17]
SCALES = {"major": [0, 2, 4, 5, 7, 9, 11], "minor": [0, 2, 3, 5, 7, 8, 10]}


def corr(a, b):
    ma, mb = sum(a) / 12, sum(b) / 12
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = (sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b)) ** 0.5
    return num / den if den else 0


def main():
    r = call("all_notes")
    if not r.get("ok"):
        print(json.dumps(r)); return
    d = r["result"]; bar_len = 4 * d["signature"][0] / d["signature"][1]
    hist = [0.0] * 12; events = []
    for c in d["clips"]:
        if c["drums"] or any(w in c["track"].lower() for w in ("kit", "drum", "perc", "808", "909")):
            continue
        for p, st, du, v in c["notes"]:
            hist[p % 12] += du
            if c["where"] == "arrangement":
                events.append((c["offset"] + st, c["offset"] + st + du, p, c["track"], c["clip"]))
            else:
                events.append((st, st + du, p, c["track"], f"{c['clip'] or 'clip'} (session slot {c['slot'] + 1})"))
    if not events:
        print("No melodic MIDI notes found (drum tracks are skipped)."); return
    best = max(((corr(hist, [prof[(i - k) % 12] for i in range(12)]), k, m)
                for k in range(12) for m, prof in (("major", MAJ), ("minor", MIN))))
    score, key, mode = best
    scale = {(key + s) % 12 for s in SCALES[mode]}
    print(f"Likely key: {NAMES[key]} {mode}  (confidence {score:.2f})")
    if d.get("scale_name") is not None and d.get("root_note") is not None:
        print(f"Ableton's Key/Scale box is set to: {NAMES[d['root_note'] % 12]} {d['scale_name']}")
    print("Notes in this key:", " ".join(NAMES[(key + s) % 12] for s in SCALES[mode]))
    out = defaultdict(list)
    for st, en, p, tr, cl in events:
        if p % 12 not in scale:
            out[(tr, cl, NAMES[p % 12])].append(int(st // bar_len) + 1)
    print(f"\nOut-of-key notes ({sum(len(v) for v in out.values())}):")
    for (tr, cl, n), bars in sorted(out.items(), key=lambda x: -len(x[1]))[:25]:
        b = sorted(set(bars)); print(f"  {n:<3} x{len(bars):<3} track '{tr}', {cl}, bar(s) {', '.join(map(str, b[:8]))}{' ...' if len(b) > 8 else ''}")
    ev = sorted(events); clashes = defaultdict(int)
    for i, (s1, e1, p1, t1, c1) in enumerate(ev):
        for s2, e2, p2, t2, c2 in ev[i + 1:]:
            if s2 >= e1:
                break
            if min(e1, e2) - s2 < 0.12:
                continue
            iv = abs(p1 - p2)
            kind = "semitone rub (very tense)" if iv in (1, 13) else "tritone (tense)" if iv % 12 == 6 else None
            if kind:
                lo, hi = sorted((p1, p2))
                clashes[(kind, NAMES[lo % 12] + str(lo // 12 - 2), NAMES[hi % 12] + str(hi // 12 - 2), t1, t2, int(s2 // bar_len) + 1)] += 1
    print(f"\nClashing notes played together ({len(clashes)}):")
    for (kind, a, b, t1, t2, bar), n in sorted(clashes.items(), key=lambda x: x[0][5])[:25]:
        who = f"'{t1}'" if t1 == t2 else f"'{t1}' + '{t2}'"
        print(f"  bar {bar}: {a} & {b} - {kind} - {who}")


if __name__ == "__main__":
    main()

