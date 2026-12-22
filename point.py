"""Highlight areas on screen (soft glowing outline hugging each area).
Usage: python point.py --box X1 Y1 X2 Y2 [--box ...]  and/or  X Y ["label"]  [--seconds 15]
Coordinates = pixels in context\\latest.png (1920x1200). Use --box for buttons/panels/regions (preferred);
a bare X Y draws a small tight outline around that point. Labels are not drawn (say them instead).
--guide: when he clicks inside a box, the app screenshots and asks Borg for the next step automatically (outline stays 90 s)."""
import json, socket, sys
args, secs, marks = sys.argv[1:], 15, []
guide = "--guide" in args
if guide:
    args = [a for a in args if a != "--guide"]; secs = 90
if "--seconds" in args:
    i = args.index("--seconds"); secs = float(args[i + 1]); args = args[:i] + args[i + 2:]
while "--box" in args:
    i = args.index("--box"); x1, y1, x2, y2 = map(float, args[i + 1:i + 5]); args = args[:i] + args[i + 5:]
    marks.append({"x": min(x1, x2), "y": min(y1, y2), "w": abs(x2 - x1), "h": abs(y2 - y1)})
i = 0
while i + 1 < len(args):
    marks.append({"x": float(args[i]), "y": float(args[i + 1])})
    i += 3 if i + 2 < len(args) and not args[i + 2].lstrip("-").replace(".", "").isdigit() else 2
socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(json.dumps({"marks": marks, "seconds": secs, "guide": guide}).encode(), ("127.0.0.1", 9879))
print("shown", len(marks), "marks")
