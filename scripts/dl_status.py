"""Download progress for the orange circles in the stats bar (stats_bar.py reads context\\downloads.json every second).

  dl_status.py --id X --label "repo" --pct 42      set progress (omit --pct = unknown progress, rotating arc)
  dl_status.py --id X --done                       mark finished (full orange circle, then it fades)
  dl_status.py --id X --remove                     drop the entry without showing 'done'
  dl_status.py --id X --label L -- <command...>    run the command, parse its % output, done at exit (removed if it fails)

Parses: git "Receiving objects:  42%" (adds --progress to git clone/fetch/pull), curl meter / curl -#, pip "12.3/45.6 MB",
and any "NN%" text. The command's output is passed through unchanged; the exit code is returned.
"""
import json, os, re, subprocess, sys, threading, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "context", "downloads.json")
STALE = 600.0


def _load():
    try:
        with open(PATH, "r", encoding="utf-8-sig") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def update(id_, **kw):
    """Read-modify-write one entry, atomically (temp file + os.replace), UTF-8 without BOM. Prunes stale entries."""
    now = time.time()
    for attempt in range(20):
        d = _load()
        d = {k: v for k, v in d.items() if isinstance(v, dict)
             and now - float(v.get("t", 0)) <= (60.0 if v.get("done") else STALE)}
        if kw.get("remove"):
            d.pop(id_, None)
        else:
            e = d.get(id_) or {"label": id_, "pct": None, "done": False, "t0": now}
            for k in ("label", "pct", "done"):
                if k in kw:
                    e[k] = kw[k]
            e["t"] = now
            d[id_] = e
        os.makedirs(os.path.dirname(PATH), exist_ok=True)
        tmp = f"{PATH}.{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
                json.dump(d, fh, ensure_ascii=False)
            os.replace(tmp, PATH)
            return
        except OSError:                       # reader had it open (Windows) - retry shortly
            try:
                os.remove(tmp)
            except OSError:
                pass
            time.sleep(0.05 * (attempt + 1))


_PCT = re.compile(r"(\d{1,3}(?:\.\d+)?)\s?%")
_CURL = re.compile(r"^\s*(\d{1,3})\s+[\d.]+[kMGT]?\s+(\d{1,3})\s+[\d.]+[kMGT]?\s")      # curl default meter row
_RATIO = re.compile(r"([\d.]+)\s*/\s*([\d.]+)\s*(kB|KB|MB|GB|MiB|GiB|KiB)\b")             # pip / rich bars
_UNIT = {"kb": 1e3, "kib": 1024, "mb": 1e6, "mib": 1 << 20, "gb": 1e9, "gib": 1 << 30}


def parse_pct(line, git=False):
    """Percent 0..100 from one progress line, or None."""
    if git:      # git prints several phases; only the network one is the download
        if "Receiving objects" not in line:
            return None
        m = _PCT.search(line)
        return float(m.group(1)) if m else None
    m = _PCT.search(line)
    if m:
        v = float(m.group(1))
        return v if 0 <= v <= 100 else None
    m = _CURL.match(line)
    if m:
        return float(m.group(1))
    m = _RATIO.search(line)
    if m:
        try:
            a, b = float(m.group(1)), float(m.group(2))
            if b > 0 and a <= b:
                return 100.0 * a / b
        except ValueError:
            pass
    return None


def wrap(id_, label, cmd):
    git = os.path.basename(cmd[0]).lower() in ("git", "git.exe")
    if git and len(cmd) > 1 and cmd[1] in ("clone", "fetch", "pull") and "--progress" not in cmd:
        cmd = cmd[:2] + ["--progress"] + cmd[2:]
    update(id_, label=label, pct=None, done=False)
    st = {"pct": None, "sent": None, "t": 0.0}
    lock = threading.Lock()

    def push(force=False):
        with lock:
            now = time.time()
            changed = st["pct"] is not None and (st["sent"] is None or abs(st["pct"] - st["sent"]) >= 0.5)
            if (changed and now - st["t"] >= 0.5) or force or now - st["t"] >= 60:       # <= 2 writes/s, heartbeat 60 s
                update(id_, label=label, pct=st["pct"]); st["sent"], st["t"] = st["pct"], now

    try:
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, bufsize=0)
    except OSError as ex:
        update(id_, remove=True); print(f"dl_status: cannot run {cmd[0]}: {ex}", file=sys.stderr); return 127
    stop = threading.Event()

    def beat():
        while not stop.wait(5):
            push()
    threading.Thread(target=beat, daemon=True).start()
    out = getattr(sys.stdout, "buffer", None); buf = b""
    while True:
        ch = p.stdout.read(4096)
        if not ch:
            break
        if out is not None:
            try:
                out.write(ch); out.flush()
            except Exception:
                pass
        buf += ch
        parts = re.split(rb"[\r\n]", buf); buf = parts.pop()
        for raw in parts:
            v = parse_pct(raw.decode("utf-8", "replace"), git)
            if v is not None:
                with lock:
                    st["pct"] = v
        if len(buf) > 8192:
            buf = buf[-1024:]
        push()
    rc = p.wait(); stop.set()
    if rc == 0:
        update(id_, label=label, pct=100.0, done=True)
    else:
        update(id_, remove=True)
    return rc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = []
    if "--" in argv:
        i = argv.index("--"); cmd = argv[i + 1:]; argv = argv[:i]
    import argparse
    ap = argparse.ArgumentParser(description="Download progress for the stats-bar circles")
    ap.add_argument("--id", required=True); ap.add_argument("--label"); ap.add_argument("--pct", type=float)
    ap.add_argument("--done", action="store_true"); ap.add_argument("--remove", action="store_true")
    a = ap.parse_args(argv)
    if cmd:
        return wrap(a.id, a.label or a.id, cmd)
    if a.remove:
        update(a.id, remove=True)
    elif a.done:
        kw = {"done": True, "pct": 100.0}
        if a.label:
            kw["label"] = a.label
        update(a.id, **kw)
    else:
        kw = {"pct": None if a.pct is None else max(0.0, min(100.0, a.pct))}
        if a.label:
            kw["label"] = a.label
        update(a.id, **kw)
    return 0


if __name__ == "__main__":
    sys.exit(main())
