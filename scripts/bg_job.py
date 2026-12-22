"""Run a long command and show it live in a Borg 'job' tab (dark grey, orange outline, pinned next to Borg - user 2026-12-09).
  python scripts/bg_job.py --id job1 --name "Tests" --cwd DIR -- python -m pytest -q
Writes context/helpers/<id>.json (status, refreshed every few s so the tab stays 'running') + <id>.md (live output).
Start it hidden from Borg: Start-Process -WindowStyle Hidden .venv\\Scripts\\python.exe -ArgumentList ..."""
import argparse, json, os, re, subprocess, sys, threading, time
from pathlib import Path
D = Path(os.environ.get("BORG_HELPERS_DIR") or Path(__file__).resolve().parent.parent / "context" / "helpers"); D.mkdir(parents=True, exist_ok=True)
ap = argparse.ArgumentParser(); ap.add_argument("--id", default="job1"); ap.add_argument("--name", default="Job")
ap.add_argument("--cwd", default="."); ap.add_argument("--out", help="also copy all output to this file"); ap.add_argument("cmd", nargs=argparse.REMAINDER)
a = ap.parse_args(); cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
hid = re.sub(r"[^A-Za-z0-9_.-]", "_", a.id if a.id.startswith("job") else "job_" + a.id)
jf, mf = D / f"{hid}.json", D / f"{hid}.md"
t0, since, last, lock = time.time(), time.strftime("%H:%M"), [""], threading.Lock()


def el():
    s = int(time.time() - t0); return f"{s // 60}:{s % 60:02d}"


def status(active, step):
    jf.write_text(json.dumps({"id": hid, "name": hid, "display": "Cyberspace", "active": active, "step": step, "since": since,
                              "updated": time.strftime("%H:%M:%S"), "ts": time.time()}, ensure_ascii=False), encoding="utf-8")


mf.write_text(f"## {a.name} - started {since}\n`{' '.join(cmd)}`\n\n", encoding="utf-8")
status(True, "starting")
stop = threading.Event()


def beat():                          # keeps the tab alive + elapsed time fresh even when the job prints nothing
    while not stop.wait(4):
        with lock:
            status(True, f"{el()} - {last[0][:90]}")


threading.Thread(target=beat, daemon=True).start()
env = dict(os.environ, PYTHONUNBUFFERED="1")
out = open(a.out, "w", encoding="utf-8") if a.out else None
p = subprocess.Popen(cmd if len(cmd) > 1 else cmd[0], cwd=a.cwd, shell=len(cmd) == 1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                     env=env, text=True, encoding="utf-8", errors="replace", bufsize=1,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
buf, tl = [], time.time()
with open(mf, "a", encoding="utf-8") as fh:
    for line in p.stdout:
        line = line.rstrip("\n")
        if out:
            out.write(line + "\n"); out.flush()
        if line.strip():
            with lock:
                last[0] = line.strip()
        buf.append(line)
        if time.time() - tl > 2:
            fh.write("\n".join(buf) + "\n"); fh.flush(); buf, tl = [], time.time()
    fh.write("\n".join(buf) + ("\n" if buf else ""))
    rc = p.wait(); stop.set()
    verdict = "finished OK" if rc == 0 else f"FAILED (exit code {rc})"
    fh.write(f"\n## Done {time.strftime('%H:%M')} - {verdict} in {el()}\n")
if out:
    out.close()
status(False, f"done: {verdict} in {el()} - {last[0][:80]}")
sys.exit(rc)
