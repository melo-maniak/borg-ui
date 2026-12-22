"""Helpers / sub-agents report what they do, so the user can watch them in the chat (one tab per helper).
  python scripts/helper_status.py --id ID --display "Helper 1" "what I'm doing now"   status step (also logged)
  python scripts/helper_status.py --id ID --log "short note / command / result"       log line only
  python scripts/helper_status.py --id ID --done "final report"                        finished
Writes context/helpers/<ID>.json {id,name,display,active,step,since,updated,ts} + appends context/helpers/<ID>.md,
and context/helper_status.json (old single helper line). UTF-8, no BOM. Legacy form: helper_status.py NAME "step" [--done]"""
import argparse, json, os, re, time
from pathlib import Path
CTX = Path(__file__).resolve().parent.parent / "context"
D = Path(os.environ.get("BORG_HELPERS_DIR") or CTX / "helpers"); D.mkdir(parents=True, exist_ok=True)
ap = argparse.ArgumentParser(); ap.add_argument("text", nargs="*"); ap.add_argument("--id"); ap.add_argument("--display")
ap.add_argument("--log"); ap.add_argument("--done", action="store_true"); a = ap.parse_args()
words = list(a.text)
hid = a.id or (words.pop(0) if words else "helper")
hid = re.sub(r"[^A-Za-z0-9_.-]", "_", hid)
step = " ".join(words).strip()
jf, mf = D / f"{hid}.json", D / f"{hid}.md"
try:
    old = json.loads(jf.read_text(encoding="utf-8"))
except Exception:
    old = {}
display = a.display or old.get("display") or hid
now, hm = time.time(), time.strftime("%H:%M")
since = old.get("since") if old.get("active") else hm
lines = []
if not mf.exists() or not old.get("active") and not a.done and (step or a.log) and old:
    lines.append(f"## {display} - started {hm}")
if step and not a.done:
    lines.append(f"> {time.strftime('%H:%M:%S')}  {step}")
if a.log:
    lines.append(f"{time.strftime('%H:%M:%S')}  {a.log}")
if a.done:
    lines.append(f"## Done {hm}")
    if step:
        lines.append(step)
with open(mf, "a", encoding="utf-8") as fh:
    fh.write("".join(l + "\n" for l in lines))
st = {"id": hid, "name": hid, "display": display, "active": not a.done,
      "step": ("done: " + step if a.done and step and not step.startswith("done") else step) or old.get("step", ""),
      "since": since, "updated": time.strftime("%H:%M:%S"), "ts": now}
if a.log and not step and not a.done:
    st["step"] = old.get("step", "")
jf.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
if not os.environ.get("BORG_HELPERS_DIR"):
    (CTX / "helper_status.json").write_text(json.dumps(dict(st, name=display), ensure_ascii=False), encoding="utf-8")
if a.done and not os.environ.get("BORG_HELPERS_DIR"):  # ping the user: a helper finished
    import winsound; winsound.PlaySound(r"C:\Windows\Media\Windows Notify System Generic.wav", winsound.SND_FILENAME)
