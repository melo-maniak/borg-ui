"""Hidden-work register (user 2026-12-06: 'everything you do hidden must be shown on the app').
Any hidden program Borg starts registers here; the app shows it (stats bar red dot, sphere dot, top line).
  python scripts/activity.py start ID "Recording screen" record [PID]
  python scripts/activity.py stop ID
In Python: from scripts.activity import start, stop. Entries whose PID is gone are dropped by the reader."""
import json, os, sys, time
F = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "context", "activity.json")


def _load():
    try:
        with open(F, encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _save(d):
    tmp = F + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh)
    os.replace(tmp, F)


def start(id_, label, kind="job", pid=None):
    d = _load(); d[str(id_)] = {"label": str(label), "kind": str(kind), "pid": int(pid or os.getpid()), "t0": time.time()}; _save(d)


def stop(id_):
    d = _load(); d.pop(str(id_), None); _save(d)


def active():
    """{id: (label, kind, t0)} of live entries (PID still running, < 3 h old)."""
    import psutil
    out = {}
    for k, v in _load().items():
        try:
            if time.time() - float(v["t0"]) < 10800 and psutil.pid_exists(int(v["pid"])):
                out[k] = (str(v["label"]), str(v.get("kind", "job")), float(v["t0"]))
        except Exception:
            pass
    return out


if __name__ == "__main__":
    a = sys.argv[1:]
    if a and a[0] == "start":
        start(a[1], a[2], a[3] if len(a) > 3 else "job", int(a[4]) if len(a) > 4 else os.getppid())
    elif a and a[0] == "stop":
        stop(a[1])
    else:
        print(json.dumps(active(), indent=1))
