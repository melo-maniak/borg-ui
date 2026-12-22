"""Live eyes (build queue #1, 2026-12-05 night): read the screen as TEXT, not pictures (token saver).
Usage: python eyes.py look [--depth N]      compact list of the foreground window's controls (+ popups of the same app)
       python eyes.py delta                 only what changed since the last look/delta (tiny output)
       python eyes.py find "Name" [--type Button] [--timeout 3]   -> rect in physical px (point.py coordinates)
       python eyes.py box "Name" [--type T] [--seconds 15]        find it and outline it on screen
       python eyes.py ableton               Ableton state as text (selection + tracks) via the Remote Script
Ableton's own UI shows almost nothing to Windows UI Automation -> use `ableton` (Live's API) there.
Coordinates are physical pixels (1920x1200), same as point.py / latest.png."""
import ctypes, json, os, re, socket, sys, time
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
import uiautomation as auto
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
_PUA = re.compile('[\ue000-\uf8ff]')   # icon-font glyphs: noise

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "context", "eyes", "last_look.json")
SKIP_TYPES = {"PaneControl", "GroupControl", "CustomControl", "ImageControl", "SeparatorControl", "ThumbControl", "TitleBarControl"}
auto.SetGlobalSearchTimeout(0.5)


def fg_window():
    h = ctypes.windll.user32.GetForegroundWindow()
    return auto.ControlFromHandle(h) if h else None


def app_windows(win):
    """Foreground window + other top-level windows of the same process (menus, dialogs, popups)."""
    out = [win] if win else []
    if not win:
        return out
    pid = win.ProcessId
    for w in auto.GetRootControl().GetChildren():
        try:
            r = w.BoundingRectangle
            if w.ProcessId == pid and w.NativeWindowHandle != win.NativeWindowHandle and not w.IsOffscreen and r.left > -10000 and r.width() > 0:
                out.insert(0, w)        # popups first: they are on top
        except Exception:
            pass
    return out


def _rect(c):
    r = c.BoundingRectangle
    return [r.left, r.top, r.right, r.bottom]


def walk(win, depth=14, max_nodes=500):
    items = []
    for c, d in auto.WalkControl(win, includeTop=True, maxDepth=depth):
        if len(items) >= max_nodes:
            break
        try:
            t, n = c.ControlTypeName, _PUA.sub("", c.Name or "").strip()
            if t in SKIP_TYPES and not n:
                continue
            if not n and t not in ("EditControl", "ButtonControl", "CheckBoxControl", "ComboBoxControl"):
                continue
            x1, y1, x2, y2 = _rect(c)
            if x2 - x1 <= 0 or y2 - y1 <= 0 or c.IsOffscreen:
                continue
            line = "%s '%s'" % (t.replace("Control", ""), n[:60])
            if t == "EditControl":
                try:
                    v = c.GetValuePattern().Value
                    line += " = '%s'" % v[:40]
                except Exception:
                    pass
            if x1 < -10000:          # minimized window
                continue
            # same name nested inside an earlier item (MenuItem > Button > Text 'Fichier') = one entry
            if n and any(i["n"] == n and i["r"][0] - 2 <= x1 and i["r"][1] - 2 <= y1 and x2 <= i["r"][2] + 2 and y2 <= i["r"][3] + 2 for i in items[-6:]):
                continue
            items.append({"k": line, "n": n, "r": [x1, y1, x2, y2]})
        except Exception:
            continue
    return items


def window_by_title(title):
    for w in auto.GetRootControl().GetChildren():
        if re.search(title, w.Name or "", re.I):
            return w
    return None


def look(depth=14, title=None):
    win = window_by_title(title) if title else fg_window()
    if not win:
        return {"window": None, "items": []}
    items = []
    for w in app_windows(win):
        items += walk(w, depth)
    return {"window": "%s | %s" % (win.Name, os.path.basename(_proc_name(win.ProcessId))), "items": items}


def _proc_name(pid):
    try:
        import psutil
        return psutil.Process(pid).name()
    except Exception:
        return str(pid)


def fmt(state):
    lines = ["WINDOW: %s" % state["window"]]
    lines += ["%s @%d,%d,%d,%d" % (i["k"], *i["r"]) for i in state["items"]]
    return "\n".join(lines)


def save(state):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    json.dump(state, open(STATE, "w", encoding="utf-8"), ensure_ascii=False)


def delta(new):
    try:
        old = json.load(open(STATE, encoding="utf-8"))
    except Exception:
        old = {"window": None, "items": []}
    out = []
    if old.get("window") != new["window"]:
        out.append("WINDOW: %s -> %s" % (old.get("window"), new["window"]))
    ok = {i["k"] for i in old["items"]}; nk = {i["k"] for i in new["items"]}
    out += ["+ %s @%d,%d,%d,%d" % (i["k"], *i["r"]) for i in new["items"] if i["k"] not in ok]
    out += ["- %s" % k for k in sorted(ok - nk)]
    return "\n".join(out) or "(no change)"


def _match(c, name, ctype):
    if ctype and c.ControlTypeName.replace("Control", "").lower() != ctype.lower().replace("control", ""):
        return False
    n = (c.Name or "").strip().lower().replace("&", "")
    q = name.lower()
    return n == q or (q.endswith("*") and n.startswith(q[:-1])) or (len(q) > 3 and q in n)


_IA = None


def _ia():
    global _IA
    if _IA is None:
        _IA = auto.uiautomation._AutomationClient.instance().IUIAutomation
    return _IA


def _top_handles(pid):
    """Visible top-level windows of a process (fast, plain Win32) - popups/dialogs of the same app."""
    u = ctypes.windll.user32; out = []
    CB = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        p = ctypes.c_ulong(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid and u.IsWindowVisible(h):
            out.append(h)
        return True
    u.EnumWindows(CB(cb), 0)
    return out


def fast_find(name, ctype=None, title=None):
    """Windows' own search (COM FindAll by exact Name): ~10 ms instead of ~2 s for a Python walk."""
    ia = _ia()
    u = ctypes.windll.user32
    if title:
        w = window_by_title(title); hs = [w.NativeWindowHandle] if w else []
        if w:
            hs += [h for h in _top_handles(w.ProcessId) if h not in hs]
    else:
        fg = u.GetForegroundWindow(); p = ctypes.c_ulong(); u.GetWindowThreadProcessId(fg, ctypes.byref(p))
        hs = [h for h in _top_handles(p.value) if h != fg] + [fg]
    cond = ia.CreatePropertyCondition(30005, name)
    for h in hs:
        try:
            root = ia.ElementFromHandle(h)
            arr = root.FindAll(5, cond)      # element + descendants
            for k in range(arr.Length):
                el = arr.GetElement(k)
                if ctype and auto.ControlTypeNames.get(el.CurrentControlType, "").replace("Control", "").lower() != ctype.lower().replace("control", ""):
                    continue
                if el.CurrentIsOffscreen:
                    continue
                r = el.CurrentBoundingRectangle
                if r.right - r.left > 0 and r.bottom - r.top > 0 and r.left > -10000:
                    return auto.Control.CreateControlFromElement(el), [r.left, r.top, r.right, r.bottom]
        except Exception:
            continue
    return None, None


def find(name, ctype=None, timeout=3.0, depth=20, title=None):
    """Fast exact-name search first (~10 ms, polled every 30 ms); the slow fuzzy walk only every ~2.5 s as backup."""
    end = time.time() + timeout; last_walk = 0 if "*" in name else time.time()
    while True:
        if "*" not in name:
            c, r = fast_find(name, ctype, title)
            if c:
                return c, r
        if time.time() - last_walk >= 2.5 or (time.time() >= end and (timeout > 0 or "*" in name)):
            last_walk = time.time()
            c, r = walk_find(name, ctype, depth, title)
            if c:
                return c, r
        if time.time() >= end:
            return None, None
        time.sleep(0.03)


def walk_find(name, ctype=None, depth=20, title=None):
    """Find a visible control by name in the foreground app (incl. its popups). Returns (control, rect) or (None, None).
    name: exact (case-insensitive), 'prefix*', or a substring (>3 letters). Exact matches win."""
    if True:
        win = fg_window()
        wins = app_windows(win)
        if title:
            wins = [w for w in auto.GetRootControl().GetChildren() if re.search(title, w.Name or "", re.I)] or wins
        best = None
        for w in wins:
            for c, d in auto.WalkControl(w, includeTop=False, maxDepth=depth):
                try:
                    if _match(c, name, ctype) and not c.IsOffscreen:
                        r = _rect(c)
                        if r[2] - r[0] > 0 and r[3] - r[1] > 0:
                            exact = (c.Name or "").strip().lower().replace("&", "") == name.lower()
                            if exact:
                                return c, r
                            best = best or (c, r)
                except Exception:
                    continue
        return best or (None, None)


def show_box(r, seconds=15, guide=False, pad=4):
    m = {"x": r[0] - pad, "y": r[1] - pad, "w": r[2] - r[0] + 2 * pad, "h": r[3] - r[1] + 2 * pad}
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(
        json.dumps({"marks": [m], "seconds": seconds, "guide": guide}).encode(), ("127.0.0.1", 9879))


def clear_boxes():
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(json.dumps({"marks": [], "seconds": 0}).encode(), ("127.0.0.1", 9879))


def ableton():
    sys.path.insert(0, HERE)
    import ableton_link as coach
    try:
        sel = coach.call("selection").get("result")
        ses = coach.call("session").get("result")
    except Exception as e:
        return "Ableton not reachable: %s" % e
    return json.dumps({"selection": sel, "session": ses}, ensure_ascii=False, separators=(",", ":"))[:4000]


def _opt(args, k, d=None, f=str):
    if k in args:
        i = args.index(k); v = f(args[i + 1]); del args[i:i + 2]; return v
    return d


def main(argv):
    args = list(argv)
    if not args:
        print(__doc__); return
    cmd = args.pop(0)
    t0 = time.time()
    if cmd == "look":
        st = look(_opt(args, "--depth", 14, int), _opt(args, "--window")); save(st); print(fmt(st))
    elif cmd == "delta":
        st = look(title=_opt(args, "--window")); print(delta(st)); save(st)
    elif cmd in ("find", "box"):
        tt = _opt(args, "--window"); ty = _opt(args, "--type"); to = _opt(args, "--timeout", 3.0, float); secs = _opt(args, "--seconds", 15.0, float)
        c, r = find(args[0], ty, to, title=tt)
        if not c:
            print("NOT FOUND: %s" % args[0]); sys.exit(1)
        print("%s '%s' @%d,%d,%d,%d" % (c.ControlTypeName.replace("Control", ""), c.Name, *r))
        if cmd == "box":
            show_box(r, secs)
    elif cmd == "ableton":
        print(ableton())
    else:
        print(__doc__); return
    sys.stderr.write("(%.0f ms)\n" % ((time.time() - t0) * 1000))


if __name__ == "__main__":
    main(sys.argv[1:])
