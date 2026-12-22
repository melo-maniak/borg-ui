"""Instant guide (build queue #1): plays a ready-made route of boxes WITHOUT asking Borg each step.
Usage: python guide_run.py <route.json | route name in context\\eyes\\routes> [--timeout 60]
Route: {"name": "...", "window": "optional title regex", "steps": [
          {"find": "Fichier", "type": "MenuItem", "say": "Click File"}, ...]}
Each step: find the control (UI Automation, popups + dialogs of the app included), outline it, wait for his
click inside it (or the next target appearing = he used the keyboard), then the next box right away.
Live state: context\\eyes\\guide_now.json. Log: context\\eyes\\guide_log.jsonl. Stuck -> exit 2 + guide_now status 'stuck'
(Borg then looks with eyes.py and helps). Speech: sends {"cmd":"say"} to the app (UDP 9879) when a step has 'say'."""
import ctypes, ctypes.wintypes as wt, json, os, socket, sys, time
import eyes

HERE = os.path.dirname(os.path.abspath(__file__))
ED = os.path.join(HERE, "context", "eyes")
u32 = ctypes.windll.user32


def udp(msg):
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(json.dumps(msg).encode(), ("127.0.0.1", 9879))


def now_state(**kw):
    kw["t"] = time.time()
    tmp = os.path.join(ED, "guide_now.tmp")
    json.dump(kw, open(tmp, "w", encoding="utf-8"), ensure_ascii=False); os.replace(tmp, os.path.join(ED, "guide_now.json"))


def log(**kw):
    kw["t"] = time.strftime("%H:%M:%S")
    with open(os.path.join(ED, "guide_log.jsonl"), "a", encoding="utf-8") as f:
        f.write(json.dumps(kw, ensure_ascii=False) + "\n")


def load(arg):
    p = arg if os.path.exists(arg) else os.path.join(ED, "routes", arg + ("" if arg.endswith(".json") else ".json"))
    return json.load(open(p, encoding="utf-8-sig"))


class Clicks:
    """Always-on listener (own thread, 10 ms): remembers every left-click release + where. Never misses a short
    click while the main loop is busy searching the screen."""
    def __init__(self):
        import threading
        self.events = []; threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        was = False
        while True:
            down = bool(u32.GetAsyncKeyState(0x01) & 0x8000)
            if was and not down:
                pt = wt.POINT(); u32.GetCursorPos(ctypes.byref(pt)); self.events.append((time.time(), pt.x, pt.y))
            was = down; time.sleep(0.008)

    def since(self, t):
        return [e for e in self.events if e[0] >= t]


def inside(r, x, y, pad=10):
    return r[0] - pad <= x <= r[2] + pad and r[1] - pad <= y <= r[3] + pad


def stable(step, r, ms=900):
    """Menus/dialogs slide in: wait until the target stops moving (same rect twice, 50 ms apart)."""
    end = time.time() + ms / 1000.0
    while time.time() < end:
        time.sleep(0.05)
        c, r2 = eyes.find(step["find"], step.get("type"), 0)
        if c and r2 == r:
            return r
        if c:
            r = r2
    return r


def still_there(step, r):
    c, r2 = eyes.find(step["find"], step.get("type"), 0, title=None)
    return c is not None


def run(route, timeout=60.0):
    os.makedirs(ED, exist_ok=True)
    steps = route["steps"]; title = route.get("window")
    if title:
        w = eyes.window_by_title(title)
        if w:
            try:
                w.SetActive(); w.SetFocus()
            except Exception:
                pass
    t_click = None; clicks = Clicks(); i = 0; retries = 0
    while i < len(steps):
        st = steps[i]
        t0 = time.time()
        c, r = eyes.find(st["find"], st.get("type"), 1.5 if i else timeout)
        if not c and i and retries < 3:
            prev = steps[i - 1]
            pc, _ = eyes.find(prev["find"], prev.get("type"), 0)
            if pc:                       # his click didn't open anything: show the previous box again
                retries += 1; log(event="back", step=i); i -= 1; continue
            c, r = eyes.find(st["find"], st.get("type"), timeout)
        if c:
            r = stable(st, r)
        if not c:
            now_state(status="stuck", step=i, want=st["find"], route=route.get("name"))
            log(event="stuck", step=i, want=st["find"]); eyes.clear_boxes()
            udp({"cmd": "guide_stuck", "route": route.get("name"), "step": i, "want": st["find"]})
            return 2
        eyes.show_box(r, seconds=timeout)
        found_ms = (time.time() - t0) * 1000
        lag = (time.time() - t_click) * 1000 if t_click else None
        now_state(status="showing", step=i, want=st["find"], rect=r, route=route.get("name"))
        log(event="box", step=i, want=st["find"], find_ms=round(found_ms), click_to_box_ms=round(lag) if lag else None)
        if st.get("say"):
            udp({"cmd": "say", "text": st["say"]})
        # wait for his click inside the box (release), or the target vanishing + next target visible (keyboard)
        t_shown, end, last_chk = time.time(), time.time() + timeout, 0
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        while True:
            time.sleep(0.01)
            hit = [e for e in clicks.since(t_shown) if inside(r, e[1], e[2])]
            if hit:
                t_click = hit[0][0]; break
            if time.time() - last_chk > 0.4 and nxt:      # keyboard path: next target already there
                last_chk = time.time()
                c2, _ = eyes.find(nxt["find"], nxt.get("type"), 0)
                if c2 and not still_there(st, r):
                    t_click = time.time(); log(event="skipped_by_keyboard", step=i); break
            if time.time() > end:
                now_state(status="stuck", step=i, want=st["find"], reason="no click"); eyes.clear_boxes()
                log(event="timeout", step=i); return 2
        eyes.clear_boxes(); i += 1
    now_state(status="done", route=route.get("name")); log(event="done", route=route.get("name"))
    if route.get("done_say"):
        udp({"cmd": "say", "text": route["done_say"]})
    return 0


if __name__ == "__main__":
    a = sys.argv[1:]
    to = 60.0
    if "--timeout" in a:
        i = a.index("--timeout"); to = float(a[i + 1]); del a[i:i + 2]
    sys.exit(run(load(a[0]), to))
