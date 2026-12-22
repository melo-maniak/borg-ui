"""Auto bug filer (user 2026-12-07: 'systems, not rules'). Free, no AI.
Reads only the NEW part of hotkey.log, groups error lines by kind, and files every new kind in context/bugs.md
on its own (## AUTO-xxx). Counts live in context/auto_bugs.json. Called by health.report() (app loop, /doctor, desktop doctor).
CLI: .venv/Scripts/python.exe logwatch.py  -> prints the error kinds and their counts."""
import json, re, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
LOG, CTX = HERE / "hotkey.log", HERE / "context"
STATE, BUGS = CTX / "auto_bugs.json", CTX / "bugs.md"
ERR = re.compile(r"Traceback|Error|Exception| failed|DOCTOR:|watchdog cancelled", re.I)
SKIP = re.compile(r"borg replied:|heard:|acp update kind", re.I)   # chat text, not app errors


def sig(line):
    s = re.sub(r"^\d\d:\d\d:\d\d\s+", "", line.strip())
    s = re.sub(r"\d+(\.\d+)?", "#", s)
    s = re.sub(r"'[^']*'|\"[^\"]*\"", "'…'", s)
    return s[:90]


def load():
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except Exception:
        return {"offset": 0, "kinds": {}}


def scan():
    """Returns a list of short lines about NEW error kinds (filed to bugs.md just now)."""
    st = load(); kinds = st["kinds"]; new = []
    try:
        size = LOG.stat().st_size
        if size < st["offset"]:          # log was rotated/cleared
            st["offset"] = 0
        with open(LOG, "rb") as f:
            f.seek(st["offset"]); data = f.read(); st["offset"] = f.tell()
    except Exception:
        return []
    for line in data.decode("utf-8", "replace").splitlines():
        if not ERR.search(line) or SKIP.search(line):
            continue
        k = sig(line); now = time.strftime("%Y-%m-%d %H:%M")
        if k not in kinds:
            kinds[k] = {"id": f"AUTO-{len(kinds) + 1}", "first": now, "last": now, "count": 0, "example": line.strip()[:200]}
            new.append(k)
        kinds[k]["count"] += 1; kinds[k]["last"] = now
    if new:
        try:
            with open(BUGS, "a", encoding="utf-8") as b:
                for k in new:
                    d = kinds[k]
                    b.write(f"\n## {d['id']} {d['first']} - auto-filed from hotkey.log (OPEN)\n- Kind: {k}\n- Example: {d['example']}\n- Count lives in context/auto_bugs.json\n")
        except Exception:
            pass
    try:
        STATE.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass
    return [f"new error filed: {kinds[k]['id']} {k[:60]}" for k in new]


def top(n=5):
    ks = sorted(load()["kinds"].items(), key=lambda kv: -kv[1]["count"])[:n]
    return [f"{d['id']} x{d['count']} (last {d['last']}): {k[:60]}" for k, d in ks]


if __name__ == "__main__":
    for x in scan():
        print(x)
    print("\n".join(top(20)))
