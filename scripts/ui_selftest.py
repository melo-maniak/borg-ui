"""Borg UI self-test: builds the REAL app windows from borg_ui.py with voice/ACP/config writes stubbed, runs a list of
steps and saves screen captures + geometry to context/selftest/. Usage: python scripts/ui_selftest.py step1 step2 ...
Steps: open, big, full, small, close, tools, toolsclose, msgs, white, speaking, listening, shot:NAME,
       clicks (REAL OS mouse clicks on every chat button of the current view, checks each fires its action),
       scroll (live streaming at bottom / scrolled up with a real mouse wheel / jump-to-bottom arrow click),
       strip (big/full: real clicks on the always-shown tool circles), dock (sphere open/close animation).
Results -> context/selftest/results.json"""
import sys, os, json
from pathlib import Path
for _s in (sys.stdout, sys.stderr):      # cp1252 console: helper pages contain '\u25b8' etc. - a print must never crash a test section
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
HERE = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(HERE)); os.chdir(HERE)
import borg_ui as cq
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import QTimer, Qt
OUT = HERE / "context" / "selftest"; OUT.mkdir(exist_ok=True)
_base = cq.cfg(); OVER = {}
def _cfg():
    d = dict(_base); d.update(OVER); return d
def _save(**k):
    OVER.update(k)
NAME = os.environ.get("BORG_TEST_NAME") or "Test"     # user rule 2026-12-05: the test window never says "Borg"
if "--name" in sys.argv:
    _i = sys.argv.index("--name"); NAME = sys.argv[_i + 1]; del sys.argv[_i:_i + 2]
for _m in cq.MODES.values():
    _m["name"] = NAME
cq.STATUS = {k: v.replace("Borg", NAME) for k, v in cq.STATUS.items()}
cq.BORG_VERBS[:] = [NAME + " testing"]; cq.BORG_TASK[:] = []
cq.cfg, cq.save_cfg = _cfg, _save        # in-memory config: buttons that save settings can be checked, config.json untouched
import tools as _tl
_tl.cfg = _cfg
import shutil
HT = OUT / "helpers_test"; shutil.rmtree(HT, ignore_errors=True); HT.mkdir(parents=True)
cq.HELPERS = HT; os.environ["BORG_HELPERS_DIR"] = str(HT)     # test helper tabs never touch the real context/helpers
class Rec:
    on = False
    def level(self): return 0.0
    def cancel(self): pass
    def start(self): return "stub"
    def stop(self): return []
class STT: pass
class Spk:
    def __init__(self, cb): self.hold = None; self._b = False
    def busy(self): return self._b
    def say(self, *a, **k): pass
    def stop(self): self._b = False
cq.Recorder, cq.STT, cq.Speaker = Rec, STT, Spk
for nm in ("_connect", "_keys", "_pointer_server", "_guide_watch", "_fetch_usage", "_doctor_watch", "_doctor"):
    setattr(cq.BorgApp, nm, lambda self, *a, **k: None)
qapp = QApplication(sys.argv); qapp.setQuitOnLastWindowClosed(False)
app = cq.BorgApp(qapp); app.ring.move(250, 820)
app.state = "ready"; app.set_state("ready", "Self-test")
rep = []
def geo(tag):
    r = app.ring; p = app.panel
    slot = p.orb.mapToGlobal(p.orb.rect().center()) if p.isVisible() else None
    d = dict(tag=tag, ring_d=r.d, home_d=app.home_d, ring_c=[r.geometry().center().x(), r.geometry().center().y()],
             slot_c=[slot.x(), slot.y()] if slot else None, panel=list(p.geometry().getRect()) if p.isVisible() else None,
             big=p.big, full=p.fullscr, ring_op=round(r.windowOpacity(), 2), ring_vis=r.isVisible())
    rep.append(d); print(json.dumps(d), flush=True)
def shot(name):
    img = QApplication.primaryScreen().grabWindow(0)
    img.scaledToWidth(1600, Qt.SmoothTransformation).save(str(OUT / f"{name}.png")); geo(name)
white = []
def do(step):
    a, p = app, app.panel
    try:
        if step in ("open", "close"): a.toggle_panel()
        elif step in ("big", "small"): p.toggle_big()
        elif step == "full": p.full_screen()
        elif step == "tools": a.tools_ring()
        elif step == "toolsclose":
            t = getattr(a, "_tools", None); t and t.close_ring()
        elif step == "speaking": a.state = "speaking"; a.set_state("speaking")
        elif step == "listening": a.set_state("listening")
        elif step == "msgs":
            p.add("You", "Can you make the kick louder?", "#5fd7ff")
            p.add(NAME, "Sure. Turn the **kick** track volume up by 3 dB.\nUse `Utility` for gain.", "#ff9f43")
            p.history.append({"k": "step", "id": "t1", "tool": "execute", "title": "run tests", "code": "python -m py_compile borg_ui.py", "out": "ok", "status": "completed"})
            p.think("checking the mix levels"); p._render()
        elif step == "white":
            w = QWidget(None, Qt.FramelessWindowHint | Qt.Tool); w.setStyleSheet("background:white")
            w.setGeometry(QApplication.primaryScreen().geometry()); w.show(); white.append(w)
            p.raise_(); a.ring.raise_()
        elif step == "toolshover": a.tools.ring.hi = 1
        elif step.startswith("toolclick:"): a.tools.run(step[10:])
        elif step.startswith("shot:"): shot(step[5:])
        elif step in TESTS: TESTS[step]()
        elif step == "repaint": p.update(); p.repaint()
        elif step == "swap": p.show_tab("nonexistent"); qapp.processEvents(); p.show_tab("borg")
    except Exception:
        import traceback; traceback.print_exc()
# ---------------- real input tests ----------------
import ctypes, time as _time
from PySide6.QtCore import QRect
import atexit
U = ctypes.windll.user32
atexit.register(lambda: ctypes.windll.user32.mouse_event(4, 0, 0, 0, 0))   # B27: never leave the left button 'held' when a test ends or crashes
RES = []
def ok(name, cond, info=""):
    RES.append(dict(test=name, ok=bool(cond), info=str(info))); print(("PASS " if cond else "FAIL ") + name, info, flush=True)
def wait(ms):
    """Real Qt event loop for ms (no sleep-polling: frame timings measured as in the app)."""
    from PySide6.QtCore import QEventLoop
    lp = QEventLoop(); t = QTimer(); t.setSingleShot(True); t.setTimerType(Qt.PreciseTimer); t.timeout.connect(lp.quit); t.start(int(ms)); lp.exec()
def phys(w, pt=None):
    g = w.mapToGlobal(pt if pt is not None else w.rect().center()); scr = w.screen(); dpr = scr.devicePixelRatio(); sg = scr.geometry()
    return int(round(sg.x() + (g.x() - sg.x()) * dpr)), int(round(sg.y() + (g.y() - sg.y()) * dpr))
class PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
U.WindowFromPoint.argtypes = [PT]; U.WindowFromPoint.restype = ctypes.c_void_p
U.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]; U.GetAncestor.restype = ctypes.c_void_p
U.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
U.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
class _SafeMouse:
    """Safety (2026-12-05 night): the self-test clicks for REAL. When another window (the live Borg app!) covers the
    spot, the click used to land there - that is how call notes started by themselves at 11:31. Now a button press
    only happens when the window under the cursor belongs to this test process; otherwise it is skipped (and its
    release too) and the test simply fails with 'covered'."""
    def __init__(self, u):
        self._u = u; self._skip = False; self.skipped = 0
    def __getattr__(self, k):
        return getattr(self._u, k)
    def _ours(self):
        pt = PT(); self._u.GetCursorPos(ctypes.byref(pt)); h = self._u.WindowFromPoint(pt)
        pid = ctypes.c_ulong(); self._u.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return pid.value == os.getpid()
    def mouse_event(self, flags, *a):
        if flags & 0x0002 or flags & 0x0008 or flags & 0x0020 or flags & 0x0800:   # down / wheel
            if not self._ours():
                self._skip = bool(flags & 0x002A); self.skipped += 1
                print("SAFETY: click skipped - spot covered by another window", flush=True); return 0
        if (flags & 0x0004 or flags & 0x0010 or flags & 0x0040) and self._skip:
            self._skip = False; return 0
        return self._u.mouse_event(flags, *a)
U = _SafeMouse(U)
def on_top(w, pt=None):
    """Is the widget's own window really the one under that point (nothing covering it)?"""
    x, y = phys(w, pt); h = U.WindowFromPoint(PT(x, y)); root = U.GetAncestor(h, 2) or 0
    mine = int(w.window().winId())
    if root == mine:
        return True, ""
    buf = ctypes.create_unicode_buffer(200); U.GetWindowTextW(root, buf, 200)
    pid = ctypes.c_ulong(); U.GetWindowThreadProcessId(root, ctypes.byref(pid))
    who = [n for n, ww in (("sphere", app.ring), ("tools ring", getattr(getattr(app, "tools", None), "ring", None)), ("panel", app.panel)) if ww is not None and int(ww.winId()) == root]
    return False, f"covered by {who or buf.value!r} pid={pid.value} (own pid {os.getpid()})"
def real_click(w, settle=350, pt=None):
    cur = PT(); U.GetCursorPos(ctypes.byref(cur)); x, y = phys(w, pt)
    U.SetCursorPos(x, y); wait(80); U.mouse_event(2, 0, 0, 0, 0); wait(40); U.mouse_event(4, 0, 0, 0, 0); wait(settle)
    U.SetCursorPos(cur.x, cur.y)
def real_wheel(w, notches):
    cur = PT(); U.GetCursorPos(ctypes.byref(cur)); x, y = phys(w)
    U.SetCursorPos(x, y); wait(60)
    for _ in range(abs(notches)):
        U.mouse_event(0x0800, 0, 0, 120 if notches > 0 else -120, 0); wait(60)
    wait(250); U.SetCursorPos(cur.x, cur.y)
CALLS = []
def _hook():
    for nm in ("mic_button", "stop_voice", "ask_text"):
        setattr(app, nm, (lambda nm: lambda *a, **k: CALLS.append((nm,) + a))(nm))
def _front():
    """The user's own running Borg app is topmost too; keep the test panel above it so real clicks reach the test windows."""
    p = app.panel
    if not getattr(_front, "_nd", False):     # Windows 'show desktop' mode puts the desktop over the big chat: end it once
        _front._nd = True; w = QWidget(); w.setGeometry(300, 300, 200, 100); w.show(); w.activateWindow()
        U.SetForegroundWindow(ctypes.c_void_p(int(w.winId()))); wait(500); w.close(); wait(200)
    if p.big:
        p._topmost(True)
    p.raise_(); p.activateWindow(); U.SetForegroundWindow(ctypes.c_void_p(int(p.winId()))); app.ring.raise_(); wait(700)
def test_clicks():
    a, p = app, app.panel; _hook(); mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    def chk(name, w, fn_before, fn_after, settle=350):
        top, info = on_top(w); before = fn_before(); real_click(w, settle); after = fn_after()
        good = after if isinstance(after, bool) else (after != before)
        ok(f"{mode}: {name} click", top and good, ("" if top else info + " ") + f"before={before} after={after}")
    cb = p.code_b
    chk("code </> toggle", cb, lambda: (cb.isChecked(), OVER.get("show_code")), lambda: (cb.isChecked(), OVER.get("show_code")))
    ok(f"{mode}: code toggle saved", OVER.get("show_code") == cb.isChecked(), OVER.get("show_code"))
    real_click(cb)
    n = len(CALLS); chk("mic", p.mic_b, lambda: 0, lambda: any(c[0] == "mic_button" for c in CALLS[n:]))
    a.state = "speaking"; a.set_state("speaking"); wait(100)
    n = len(CALLS); chk("stop (while speaking)", p.mic_b, lambda: 0, lambda: any(c[0] == "stop_voice" for c in CALLS[n:]))
    a.state = "ready"; a.set_state("ready", "Self-test")
    chk("mute", p.mute_b, lambda: (bool(_cfg().get("mute")),), lambda: (bool(_cfg().get("mute")),))
    ok(f"{mode}: mute icon", p.mute_b.icon == ("mute" if _cfg().get("mute") else "speaker"), p.mute_b.icon)
    real_click(p.mute_b)
    p.box.setText("hello from selftest"); n = len(CALLS)
    chk("send", p.send_b, lambda: 0, lambda: ("ask_text", "hello from selftest") in CALLS[n:] and p.box.text() == "")
    if mode == "small":      # user 2026-12-05 13:43: small = call notes + record circles, no four-dots / Shards buttons
        ok("small: no four-dots tools button, no Shards button", not p.clip_b.isVisible() and not p.shard_b.isVisible())
    big0 = p.big; nxt = {"small": "big", "big": "full", "full": "small"}[mode]
    top, info = on_top(p.full_b, p.full_b.seg_center(nxt)); before = (p.big, p.fullscr)
    real_click(p.full_b, 1400, p.full_b.seg_center(nxt)); after = (p.big, p.fullscr)
    ok(f"{mode}: size switch '{nxt}' click", top and after == {"small": (False, False), "big": (True, False), "full": (True, True)}[nxt],
       (info, before, after))
    for _ in range(4):
        if (p.big, p.fullscr) == (big0, mode == "full"):
            break
        p.cycle_view(); wait(1400)
    chk("close", p.close_b, lambda: (p.isVisible(),), lambda: (p.isVisible(),), settle=900)
    if not p.isVisible():
        a.toggle_panel(); wait(1700)      # wind open ~1.35 s + content fade
        if mode != "small":
            p.toggle_big(); wait(1200)
            if mode == "full":
                p.full_screen(); wait(1200)
    ok(f"{mode}: panel back open", p.isVisible() and p.big == (mode != "small"))
def test_strip():
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    st = getattr(p, "tstrip", None)
    ok(f"{mode}: tool strip shown", st is not None and st.isVisible())
    if st is None or not st.isVisible():
        return
    sg = QApplication.primaryScreen().geometry(); r = QRect(st.mapToGlobal(st.rect().topLeft()), st.size())
    ok(f"{mode}: tool strip on screen + left of </> button, tools button hidden", sg.contains(r) and not p.clip_b.isVisible()
       and r.right() < p.code_b.mapToGlobal(p.code_b.rect().topLeft()).x() + 2 and st.fold == 0.0, (r, st.fold))
    ran = []
    a.get_tools().run = lambda tid: ran.append(tid)
    for i, (tid, *_r) in enumerate(_tl.TOOLS):
        c = st.center(i).toPoint(); top, info = on_top(st, c)
        cur = PT(); U.GetCursorPos(ctypes.byref(cur)); x, y = phys(st, c)
        U.SetCursorPos(x, y); wait(300); hov = st.hi == i
        U.mouse_event(2, 0, 0, 0, 0); wait(40); U.mouse_event(4, 0, 0, 0, 0); wait(150); U.SetCursorPos(cur.x, cur.y)
        ok(f"{mode}: strip '{tid}' hover+click", top and hov and ran[-1:] == [tid], f"hover={hov} ran={ran[-1:]} {info}")
    wait(300)
def test_scroll():
    a, p = app, app.panel; tb = p.text; sb = tb.verticalScrollBar()
    if p.tabbar.cur != "borg":      # the wheel test needs the chat page (a helper/Library page hides p.text)
        print("scroll: start was on tab", p.tabbar.cur, "-> Borg", flush=True); p.show_tab("borg"); wait(300)
    for i in range(30):
        p.add("You" if i % 2 else "Borg", f"Message {i}: " + "some words to fill the line " * (3 + i % 4), "#ff9f43")
    wait(300)
    ok("scroll: starts at bottom", sb.value() >= sb.maximum() - 2, (sb.value(), sb.maximum()))
    seen = []; sb.valueChanged.connect(lambda v: p._prog or seen.append(v))   # values inside a rebuild are never painted (updates off)
    jumps = 0; txt = ""; t_r = []
    p.step_event({"toolCallId": "s1", "kind": "execute", "title": "run", "rawInput": {"cmd": "python -m py_compile borg_ui.py\n" * 6}})
    for k in range(40):
        txt += f"word{k} " * 3 + ("\n" if k % 6 == 5 else ""); seen.clear(); v0 = sb.value(); t1 = _time.perf_counter()
        p.stream("Borg", txt, "#ff9f43"); p.think("thinking %d " % k); t_r.append(_time.perf_counter() - t1); wait(45)
        if any(v < v0 - 2 for v in seen):
            jumps += 1
    wait(500)
    ok("scroll: following - no upward jump during 40 live updates", jumps == 0, f"updates with a jump: {jumps}; render ms max {max(t_r)*1000:.1f}")
    ok("scroll: following - pinned to bottom", sb.value() >= sb.maximum() - 2, (sb.value(), sb.maximum()))
    ok("scroll: arrow hidden at bottom", not (getattr(p, "jump_b", None) and p.jump_b.isVisible()))
    real_wheel(tb.viewport(), 6); wait(400); v_up = sb.value()
    ok("scroll: wheel moved view up", v_up < sb.maximum() - 20, (v_up, sb.maximum()))
    moved = 0; seen.clear()
    for k in range(30):
        txt += f"more{k} " * 4 + ("\n" if k % 5 == 4 else ""); p.stream("Borg", txt, "#ff9f43")
        if k % 7 == 0:
            p.step_event({"toolCallId": f"u{k}", "kind": "read", "title": "look", "rawInput": {"path": "x.py"}})
        wait(45)
        if sb.value() != v_up:
            moved += 1
    ok("scroll: scrolled up - view never moved", moved == 0 and all(v == v_up for v in seen), f"moved {moved}x, values seen {sorted(set(seen))[:8]}")
    jb = getattr(p, "jump_b", None)
    ok("scroll: arrow shown when scrolled up", jb is not None and jb.isVisible())
    if jb is not None and jb.isVisible():
        r = QRect(jb.mapTo(p, jb.rect().topLeft()), jb.size()); tr = QRect(tb.mapTo(p, tb.rect().topLeft()), tb.size())
        ok("scroll: arrow inside chat area, right side", tr.contains(r) and r.center().x() > tr.center().x(), (r, tr))
        shot("arrow_" + ("full" if p.fullscr else "big" if p.big else "small")); top, info = on_top(jb); real_click(jb, 900)
        ok("scroll: arrow click -> at bottom", top and sb.value() >= sb.maximum() - 2, (sb.value(), sb.maximum(), info))
        ok("scroll: arrow hidden after click", not jb.isVisible())
        for k in range(10):
            txt += f"again{k} " * 4 + "\n"; p.stream("Borg", txt, "#ff9f43"); wait(45)
        wait(400)
        ok("scroll: follows live writing again after arrow", sb.value() >= sb.maximum() - 2, (sb.value(), sb.maximum()))
    p.stream("Borg", txt, "#ff9f43", done=True); wait(200)
def test_dock():
    """Opening: the sphere must not glide (no positions in between) - it fades/shrinks out and pops in at the slot."""
    a, p, r = app, app.panel, app.ring
    if p.isVisible():
        a.toggle_panel(); wait(1500)
    home = r.geometry().center(); path = []; ops = []
    _so = r.setWindowOpacity; r.setWindowOpacity = lambda o: (ops.append(o), _so(o))
    t0 = _time.time(); a.toggle_panel()
    while _time.time() - t0 < 2.6:      # wind ~1.35 s + 170 ms + sphere pop 520 ms
        wait(15); path.append((r.geometry().center(), r.windowOpacity(), r.d))
    slot = p.orb.mapToGlobal(p.orb.rect().center())
    mid = [c for c, o, d in path if (c - home).manhattanLength() > 6 and (c - slot).manhattanLength() > 6]
    ok("dock: no glide (never between home and slot)", not mid, f"{len(mid)} in-between frames")
    ok("dock: faded out + in during switch", ops and min(ops) < 0.35 and ops[-1] == 1.0, (min(ops or [1]), len(ops)))
    ok("dock: ends in slot, opaque", (r.geometry().center() - slot).manhattanLength() <= 3 and r.windowOpacity() > 0.95)
    path = []; t0 = _time.time(); a.toggle_panel()
    while _time.time() - t0 < 2.6:      # wind ~1.35 s + 170 ms + sphere pop 520 ms
        wait(15); path.append((r.geometry().center(), r.windowOpacity(), r.d))
    mid = [c for c, o, d in path if (c - home).manhattanLength() > 6 and (c - slot).manhattanLength() > 6]
    ok("undock: no glide", not mid, f"{len(mid)} in-between frames")
    ok("undock: back home, opaque", (r.geometry().center() - home).manhattanLength() <= 3 and r.windowOpacity() > 0.95, (r.geometry().center(), home))
    ops.clear(); a.toggle_panel(); wait(2400)
    ok("redock: faded out + in", ops and min(ops) < 0.35 and ops[-1] == 1.0, (min(ops or [1]), len(ops)))
def test_textonly():
    a, p = app, app.panel; _front(); starts = []
    a.rec.start = lambda: starts.append(1) or "stub"
    a.set_text_only(False); a.rec.cancel(); a.state = "ready"; a.set_state("ready", "Self-test"); wait(200)   # his real config may have it on
    b = p.txt_b; top, info = on_top(b); real_click(b)
    ok("type-only: button click turns it on (config + glow)", top and _cfg().get("text_only") is True and b.on, info)
    wait(200); ok("type-only: status says Type only", "Type only" in p.status.text(), p.status.text())
    a.state = "ready"; a.listen(); wait(900)
    ok("type-only: listen() keeps mic closed + chat open", not starts and a.state != "listening" and p.isVisible(), a.state)
    a.want_answer = True; a._maybe_listen(); wait(300)
    ok("type-only: question ending with ? does not open mic", not starts and a.state != "listening")
    a._down(); wait(100); a._up(); wait(900)
    ok("type-only: Copilot key opens chat, no mic, box focused", not starts and a.state != "listening" and p.isVisible(), (a.state, p.box.hasFocus()))
    real_click(b); ok("type-only: button click turns it off", _cfg().get("text_only") is False and not b.on)
    a.listen(); wait(200); ok("voice mode: listen() opens the mic again", starts and a.state == "listening")
    a.rec.cancel(); a.auto = None; a.state = "ready"; a.set_state("ready", "Self-test")
    a.ask("type only"); wait(300); ok("type-only: typed 'type only' turns it on", _cfg().get("text_only") is True)
    a.ask("voice mode"); wait(300); ok("type-only: typed 'voice mode' turns it off", _cfg().get("text_only") is False)
def test_idle():
    """CPU: no icon timers tick while nothing moves (tools button, strip, indicator, open tools ring)."""
    a, p = app, app.panel; wait(1500)
    busy = [n for n, t in (("tools button", p.clip_b._t), ("type-only button", p.txt_b._t), ("tool strip", p.tstrip.timer),
                           ("indicator", a.get_tools()._ind)) if t.isActive()]
    ok("idle: no icon timers running", not busy, busy)
    a.tools_ring(); wait(2200); r = a.tools.ring
    ok("idle: tools ring stops its timer once open", r.isVisible() and not r.timer.isActive())
    shot("ring"); r.close_ring(); wait(900)
def hs(*args):
    import subprocess
    subprocess.run([sys.executable, str(HERE / "scripts" / "helper_status.py"), *args], check=True, creationflags=0x08000000)
def tab_center(hid):
    """Helper tabs live in the slide-down second row (user 2026-12-05 14:14): open it with a real click on the orange
    count badge when needed. Centre + rect in tab bar coordinates (a real click there lands on the row)."""
    tb = app.panel.tabbar
    if not any(t["id"] == hid for t in tb.tabs):
        return None, None
    r = tb.tab_rect(hid)
    if r is None and any(t["id"] == hid for t in tb.row_tabs()):
        m = tb.tab_rect(tb.MORE)
        if m is not None and not app.panel.tabrow.open:
            real_click(tb, 650, m.center())
        r = tb.tab_rect(hid)
    return (r.center(), r) if r is not None else (None, None)
def test_tabs():
    a, p = app, app.panel; _front(); tb = p.tabbar
    if tb.cur != "borg":      # a crashed earlier section may have left a helper page open: start from the Borg page
        print("tabs: start was on tab", tb.cur, "-> Borg", flush=True); p.show_tab("borg"); wait(300)
    hs("--id", "t1", "--display", "Helper 7", "checking the mixer levels")
    hs("--id", "t1", "--log", "Found the kick 3 dB too quiet.")
    for _ in range(30):
        wait(200)
        if any(t["id"] == "t1" for t in tb.tabs):
            break
    ok("tabs: new helper tab appears (count badge in the top row)", any(t["id"] == "t1" for t in tb.tabs) and tb.tabs[0]["id"] == "borg"
       and tb.tab_rect(tb.MORE) is not None, ([t["label"] for t in tb.tabs], [t["id"] for t, _r, _l in tb.items()]))
    ok("tabs: helper never takes the front - Borg page stays shown", tb.cur == "borg" and p.text.isVisible() and not p.hview.isVisible(),
       (tb.cur, p.isVisible(), p.text.isVisible(), getattr(p, "_frozen", None)))
    c, r = tab_center("t1")      # opens the second row with a real click on the badge
    if c is None:
        return
    ok("tabs: active helper pulses (timer on)", tb._pt.isActive())
    ok("tabs: other tabs slide down in a second row", p.tabrow.open and p.tabrow.height() > 0, (p.tabrow.open, p.tabrow.height()))
    _sb = getattr(p, "statsbar", None)
    if _sb is not None and _sb.isVisible():
        _r, _l = max(x.right() for x in tb.rects()), tb.mapFrom(p, _sb.pos()).x()
        ok("tabs: top row ends before the stats bar", _r < _l, (_r, _l))
    top, info = on_top(tb, c); real_click(tb, 500, c)
    body = p.hview.toPlainText()
    ok("tabs: click helper tab -> helper page shown", top and tb.cur == "t1" and p.hview.isVisible() and not p.text.isVisible(), info)
    wait(500); ok("tabs: picking a tab folds the second row", not p.tabrow.open and not p.tabrow.isVisible(), (p.tabrow.open, p.tabrow.height()))
    ok("tabs: top row shows the tab he is on", tb.tab_rect("t1") is not None and tb.tab_rect("t1").top() == 0)
    ok("tabs: helper page renders steps + notes", "checking the mixer levels" in body and "kick 3 dB" in body and "Helper 7" in body, body[:120])
    for i in range(40):
        hs("--id", "t1", "--log", f"line {i}: " + "detail " * 12) if i % 10 == 0 else None
    for i in range(40):
        with open(HT / "t1.md", "a", encoding="utf-8") as fh:
            fh.write(f"09:00:{i:02d}  note {i} " + "words " * 15 + "\n")
    wait(2600); sb = p.hview.verticalScrollBar()
    ok("tabs: helper page follows the bottom", sb.value() >= sb.maximum() - 2, (sb.value(), sb.maximum()))
    real_wheel(p.hview.viewport(), 5); wait(300); v = sb.value()
    with open(HT / "t1.md", "a", encoding="utf-8") as fh:
        fh.write("09:01:00  more news while he reads\n")
    wait(2600)
    ok("tabs: helper page doesn't move while he reads + arrow shown", sb.value() == v and p.hkeep.jump.isVisible(), (sb.value(), v))
    shot("tab_helper")
    real_click(p.hkeep.jump, 700); ok("tabs: arrow -> bottom", sb.value() >= sb.maximum() - 2)
    c0, _ = tab_center("borg"); real_click(tb, 400, c0)
    ok("tabs: click Borg tab -> main chat back", tb.cur == "borg" and p.text.isVisible() and not p.hview.isVisible())
    h0 = p.text.height(); real_click(tb, 650, tab_center("borg")[0])
    ok("tabs: Borg click -> second row slides down, chat pushed down", p.tabrow.open and p.tabrow.height() > 0 and p.text.height() < h0, (p.tabrow.height(), p.text.height(), h0))
    real_click(tb, 650, tab_center("borg")[0])
    ok("tabs: Borg again -> row folds up", not p.tabrow.open and not p.tabrow.isVisible() and p.text.height() == h0, (p.tabrow.height(), p.text.height(), h0))
    hs("--id", "t1", "--done", "All done: kick fixed."); wait(2600)
    t1 = [t for t in tb.tabs if t["id"] == "t1"]
    ok("tabs: finished helper stays, dimmed with x", t1 and t1[0]["done"] and not tb._pt.isActive(), t1)
    c, r = tab_center("t1")
    if r is not None:
        real_click(tb, 400, tb._x_rect(r).center())
        ok("tabs: x closes the finished tab", tab_center("t1")[0] is None, [t["label"] for t in tb.tabs])
def test_fold():
    """small -> big: tools button splits into the circles; big -> small: circles merge back into the button."""
    a, p = app, app.panel; st = p.tstrip
    if p.big:
        p._toggle_big_now(); wait(800)
    ok("fold: small = tools button shown, circles hidden", p.clip_b.isVisible() and not st.isVisible())
    fs = []; t0 = _time.time(); p.toggle_big()
    while _time.time() - t0 < 1.3:
        wait(10); fs.append(st.fold)
    ok("fold: big = circles slid out (animated), tools button hidden", st.isVisible() and not p.clip_b.isVisible() and st.fold == 0.0
       and any(0.1 < f < 0.9 for f in fs), (len(fs), [round(f, 2) for f in fs[::6]]))
    c0 = st.mapToGlobal(st.center(0).toPoint()); exp = st.mapToGlobal(QPoint(int(st.pitch / 2), st.height() // 2))
    ok("fold: final circle positions correct", c0 == exp, (c0, exp))
    fs = []; t0 = _time.time(); p.toggle_big(); mid_big = []
    while _time.time() - t0 < 0.9:
        wait(10); fs.append(st.fold); mid_big.append(p.big)
    ok("fold: going small merges first (animated), then shrinks", any(0.1 < f < 0.9 for f in fs) and mid_big[0] and not p.big
       and p.clip_b.isVisible() and not st.isVisible(), [round(f, 2) for f in fs[::6]])
    idle = st._fa is None and not st.timer.isActive(); ok("fold: no timers when idle", idle)
from PySide6.QtCore import QPoint
FPS = {}
def _fstats(ts):
    d = [(b - a_) * 1000 for a_, b in zip(ts, ts[1:])]
    return (round(sum(d) / len(d), 1), round(max(d), 1), len(ts)) if d else (0, 0, len(ts))
def _track(name, fn, expect, dur=1.6, mid_shot=None):
    a, p, r = app, app.panel, app.ring; g0 = QRect(p.geometry()); seen = []; p._ft = []; a._rft = []; t0 = _time.time(); fn(); shot_done = False
    shown_mid = 0
    while _time.time() - t0 < dur:
        wait(12); g = QRect(p.geometry()); seen.append(g)
        if p._pgeo is not None and (p.text.isVisible() or p.tabbar.isVisible() or p.box.isVisible()):
            shown_mid += 1
        if mid_shot and not shot_done and _time.time() - t0 > 0.18:
            shot(mid_shot); shot_done = True
    e = expect() if callable(expect) else expect
    mids = {(g.x(), g.y(), g.width(), g.height()) for g in seen if g != g0 and g != e}
    # monotonic: width never goes back and forth (no jump/jitter)
    ws = [g.width() for g in seen]; dirs = [b - a_ for a_, b in zip(ws, ws[1:]) if b != a_]
    mono = all(d > 0 for d in dirs) or all(d < 0 for d in dirs) or not dirs
    ok(f"size {name}: {len(mids)} in-between sizes, smooth (no back-and-forth)", len(mids) >= 5 and mono, (len(mids), g0.getRect()))
    ok(f"size {name}: content hidden while the glass moves", shown_mid == 0, shown_mid)
    if not mid_shot:
        wait(900); pf, rf = _fstats(p._ft), _fstats(a._rft); FPS[name] = dict(glass=pf, sphere=rf)
        ok(f"size {name}: steady frames (glass avg/max ms {pf[0]}/{pf[1]}, sphere {rf[0]}/{rf[1]})",
           pf[0] < 18 and pf[1] < 34 and (rf[2] < 2 or (rf[0] < 18 and rf[1] < 34)), (pf, rf))
    if p.isVisible():
        wait(300); ok(f"size {name}: content back after", p.tabbar.isVisible() and p.box.isVisible() and p.text.graphicsEffect() is None)
    ok(f"size {name}: final geometry correct", p.geometry() == e if e is not None else True, (p.geometry().getRect(), e and e.getRect()))
    if p.isVisible():
        slot = p.orb.mapToGlobal(p.orb.rect().center()); wait(700)
        ok(f"size {name}: sphere docked + visible", (r.geometry().center() - slot).manhattanLength() <= 3 and r.windowOpacity() > 0.95,
           (r.geometry().center(), slot, round(r.windowOpacity(), 2)))
def test_sizes():
    a, p = app, app.panel
    if p.big:
        p._toggle_big_now(); wait(900)
    scr = QApplication.primaryScreen().availableGeometry(); mx, my = int(scr.width() * 0.07), int(scr.height() * 0.07)
    _track("small->big", p.cycle_view, scr.adjusted(mx, my, -mx, -my))
    _track("big->full", p.cycle_view, scr)
    _track("full->small", p.cycle_view, lambda: a._panel_rect(), dur=2.0)
    _track("close", a.toggle_panel, None, dur=1.0)
    ok("size close: panel hidden after shrinking", not p.isVisible())
    _track("open", a.toggle_panel, lambda: a._panel_rect(), dur=1.6)
    print("FPS", json.dumps(FPS), flush=True)
def test_midshots():
    a, p = app, app.panel
    _track("small->big (shot)", p.cycle_view, None, mid_shot="mid_big"); wait(800)
    _track("big->small (shot)", lambda: (p.cycle_view(), p.cycle_view()), None, dur=2.5, mid_shot="mid_small")
    wait(600); idle = p._pgeo is None and a._ganim is None and p.tstrip._fa is None
    ok("size: nothing animating when idle", idle)
def test_ring():
    """Small mode tools ring: no blur, circles outside the chat + on screen, anticlockwise arrival, clickable."""
    a, p = app, app.panel
    if p.big:
        p._toggle_big_now(); wait(900)
    _front(); ran = []; T = a.get_tools(); T.run = lambda tid: ran.append(tid)
    real_click(p.clip_b, 30); angs = []; t0 = _time.time()
    while T.ring is None and _time.time() - t0 < 2:
        wait(10)
    rg = T.ring
    while _time.time() - t0 < 1.4:
        wait(15); q, k = rg._pos(0)
        if 0.05 < k < 0.98:
            angs.append(math.atan2(q.y() - rg.c.y(), q.x() - rg.c.x()))
    ok("ring: opens, no blur/dim", rg.isVisible() and not rg._glassed)
    d = [b - a_ for a_, b in zip(angs, angs[1:])]
    ok("ring: circles arrive anticlockwise", d and all(x <= 1e-6 for x in d) and sum(x < 0 for x in d) >= 0.6 * len(d), (len(d), [round(x, 3) for x in d[:5]]))
    pr = p.geometry(); sg = QApplication.primaryScreen().geometry(); pts = [rg.mapToGlobal(rg._pos(i)[0].toPoint()) for i in range(len(_tl.TOOLS))]
    ok("ring: all circles outside the chat and on screen", all(not pr.contains(q) and sg.contains(q) for q in pts), (pr.getRect(), [(q.x(), q.y()) for q in pts]))
    ok("ring: circle size like the big-chat row", abs(rg.r - p.tstrip.r) <= 3, (rg.r, p.tstrip.r))
    shot("ring_small")
    real_click(rg, 1100, rg._pos(2)[0].toPoint())
    ok("ring: real click on a circle runs that tool + ring folds away", ran[-1:] == [_tl.TOOLS[2][0]] and not rg.isVisible(), ran)
    real_click(p.clip_b, 1300); U.mouse_event(0, 0, 0, 0, 0)
    rg.keyPressEvent(type("E", (), {"key": lambda s: Qt.Key_Escape})()); wait(900)
    ok("ring: Esc folds it back", not rg.isVisible())
import math
def test_b19():
    """Recording restore after a restart (dummy console process stands in for ffmpeg - never the real one)."""
    import subprocess
    T = app.get_tools(); T.RECF = OUT / "recording_test.json"
    dummy = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], creationflags=0x08000000)
    wait(500)
    T.RECF.write_text(json.dumps({"pid": dummy.pid, "out": str(OUT / "none.mp4"), "log": str(OUT / "none.log"), "started": "test"}), encoding="utf-8")
    real_alive = T._alive; T._alive = staticmethod(lambda pid, name="ffmpeg": real_alive(pid, "python"))
    T.rec = None; T._restore_rec(); wait(300)
    ok("B19: running recording restored after restart (red glow on)", T.rec and T.rec["pid"] == dummy.pid and app.dim.__dict__.get("_rec", True) is not False, T.rec)
    T.t_record(); t0 = _time.time()
    while dummy.poll() is None and _time.time() - t0 < 20:
        wait(200)
    ok("B19: stop sends Ctrl+C and the process ends", dummy.poll() is not None and not T.rec and not T.RECF.exists(), dummy.poll())
    if dummy.poll() is None:
        dummy.kill()
    T._alive = real_alive
def test_sphere():
    """Docked = 4D wireframe only (no swarm), ~60 fps; helper shapes appear / pulse / fade out (no mouse needed)."""
    a, p, r = app, app.panel, app.ring
    if not p.isVisible():
        a.toggle_panel(); wait(1500)
    wait(800); calls = []; _sw = r._swarm; r._swarm = lambda: calls.append(1)
    r._ptl.clear(); wait(2000); r._swarm = _sw
    d = [(b - a_) * 1000 for a_, b in zip(r._ptl, r._ptl[1:])]
    avg, mx = (sum(d) / len(d), max(d)) if d else (0, 0)
    ok("sphere docked: wireframe look, particle swarm off", r.docked and not calls, (r.docked, len(calls)))
    ok(f"sphere docked: steady frames avg {avg:.1f} ms / max {mx:.1f} ms (~{1000 / avg if avg else 0:.0f} fps)", d and avg < 18 and mx < 34, len(d))
    FPS["sphere_docked"] = (round(avg, 1), round(mx, 1)); shot("sphere_docked")
    hs("--id", "sx", "--display", "Helper 9", "testing the sphere")
    for _ in range(30):
        wait(200)
        if r.hel.get("sx", {}).get("a", 0) > 0.6:
            break
    ok("sphere: active helper appears as cyan shape", r.hel.get("sx", {}).get("a", 0) > 0.6, r.hel)
    shot("sphere_helper"); p0 = r.hel["sx"]["pulse"] if "sx" in r.hel else 0
    wait(400); hs("--id", "sx", "next step")
    for _ in range(20):
        wait(200)
        if r.hel.get("sx", {}).get("pulse", 0) > p0:
            break
    ok("sphere: new helper step -> pulse", r.hel.get("sx", {}).get("pulse", 0) > p0)
    a.toggle_panel(); wait(1600)
    ok("sphere undocked: normal look back, helper still shown", not r.docked and "sx" in r.hel)
    hs("--id", "sx", "--done", "finished")
    for _ in range(30):
        wait(200)
        if "sx" not in r.hel:
            break
    ok("sphere: helper shape fades out when done", "sx" not in r.hel, r.hel)
    a.toggle_panel(); wait(1500)
    print("FPS", json.dumps(FPS), flush=True)
# ---------------- interface rework 2026-12-05 (Doctor 1) ----------------
def test_b22():
    """B22: a closed helper tab stays closed after a restart (closed.json); a NEW job of that helper reopens it."""
    a, p = app, app.panel; _front(); tb = p.tabbar
    hs("--id", "t22", "--display", "Helper 22", "working"); hs("--id", "t22", "--done", "finished")
    for _ in range(30):
        wait(200)
        if tab_center("t22")[0] is not None:
            break
    c, r = tab_center("t22")
    ok("B22: finished helper tab shown", r is not None)
    if r is None:
        return
    top, info = on_top(tb, tb._x_rect(r).center()); real_click(tb, 500, tb._x_rect(r).center())
    ok("B22: real click on x closes the tab", top and tab_center("t22")[0] is None, info)
    f = HT / "closed.json"; d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    ok("B22: closed tab written to closed.json", "t22" in d, d)
    p._closed = {}; p._closed = p._load_closed(); p._poll_helpers(); wait(300)      # = app restart (fresh load from disk)
    ok("B22: after restart the closed tab stays closed", tab_center("t22")[0] is None, [t["label"] for t in tb.tabs])
    ok("B22: closed.json is not shown as a helper tab", tab_center("closed")[0] is None)
    wait(1100); hs("--id", "t22", "--display", "Helper 22", "new job")
    for _ in range(20):
        wait(200)
        if tab_center("t22")[0] is not None:
            break
    d = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    ok("B22: a new job of the same helper reopens its tab", tab_center("t22")[0] is not None and "t22" not in d, d)
    hs("--id", "t22", "--done", "finished again")
def test_layout():
    """Items 2+3: thin grey line between status row and chat row; '+' right next to '</>' and it opens the file picker."""
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    gy = lambda w: w.mapTo(p, w.rect().topLeft()).y()
    s = p.sep
    ok(f"{mode}: separator line shown, 1 px, between status row and chat box", s.isVisible() and s.height() == 1
       and gy(p.status) + p.status.height() <= gy(s) < gy(p.box), (s.isVisible(), s.height(), gy(p.status), gy(s), gy(p.box)))
    cb, ab = p.code_b, p.add_b; gx = lambda w: w.mapTo(p, w.rect().topLeft()).x()
    ok(f"{mode}: '+' right next to '</>'", ab.isVisible() and 0 <= gx(ab) - (gx(cb) + cb.width()) <= 12 and abs(gy(ab) - gy(cb)) <= 2,
       (gx(cb), cb.width(), gx(ab)))
    picks = []; p.pick_files = lambda: picks.append(1)
    top, info = on_top(ab); real_click(ab)
    ok(f"{mode}: real click on '+' opens the file picker", top and picks, info)
    del p.pick_files
    ok(f"{mode}: 'Add files' no longer in the tools ring/strip", all(t[0] != "files" for t in _tl.TOOLS))
    shot("layout_" + mode)
def test_dictate():
    """Items 4+5: dictation button inside the chat box (right side); click -> talk -> words typed in the box, nothing sent;
    works in type-only mode; not in the tools ring any more; 'Meeting notes' shown as 'Call notes'."""
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front(); _hook()
    d, b = p.dict_b, p.box
    inside = d.isVisible() and d.parent() is b and b.rect().contains(d.geometry()) and d.geometry().center().x() > b.width() * 0.75
    ok(f"{mode}: dictation button inside the chat box, right side", inside, (d.geometry().getRect(), b.size()))
    ok(f"{mode}: typed text never runs under the button", b.viewportMargins().right() >= d.width(), b.viewportMargins().right())
    ids = [t[0] for t in _tl.TOOLS]; labels = [t[1] for t in _tl.TOOLS]
    ok("dictation removed from tools ring/strip", "dictate" not in ids, ids)
    ok("'Call notes' label (no 'Meeting' visible)", "Call notes" in labels and not any("eeting" in l for l in labels)
       and "meeting" not in p.clip_b.toolTip().lower(), (labels, p.clip_b.toolTip()))
    OVER["text_only"] = True; a.state = "ready"; a.set_state("ready", "Self-test"); b.setText("start:")
    starts = []
    def _st():
        starts.append(1); a.rec.on = True; return "stub"
    def _sp():
        a.rec.on = False; return [0] * 9000
    a.rec.start, a.rec.stop = _st, _sp; a.stt.text = lambda au: "hello dictated words"
    n = len(CALLS); top, info = on_top(d); real_click(d, 400)
    ok(f"{mode}: real click -> mic opens for dictation (even in type-only mode), button glows", top and starts and a.state == "listening"
       and d.on and not p.mic_b.on, (info, a.state, d.on))
    shot("dictate_" + mode)
    real_click(d, 900)
    ok(f"{mode}: second click -> words typed into the box, nothing sent", b.text() == "start: hello dictated words"
       and not any(c[0] == "ask_text" for c in CALLS[n:]) and a.state == "ready" and not d.on, (b.text(), a.state, CALLS[n:]))
    b.clear(); OVER["text_only"] = False; a.rec.on = False
    del a.rec.start, a.rec.stop
def _os_drop(w, files, pt=None):
    """REAL OS drag & drop (OLE, like Explorer) from another process onto widget w."""
    import subprocess
    x, y = phys(w, pt); pr = subprocess.Popen([sys.executable, str(HERE / "scripts" / "drag_drop.py"), str(x), str(y), *map(str, files)],
                                             stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
    t0 = _time.time()
    while pr.poll() is None and _time.time() - t0 < 14:
        wait(100)
    wait(400); return (pr.stdout.read() or "").strip()
def test_drop():
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    D = OUT / "drop_files"; D.mkdir(exist_ok=True); (D / "folder").mkdir(exist_ok=True)
    f1, f2 = D / "notes test.txt", D / "picture.png"; f1.write_text("drop test", encoding="utf-8"); f2.write_bytes(b"\x89PNG\r\n")
    p.files = []; p._chips(); wait(200)
    targets = [("chat text", p.text.viewport()), ("chat box", p.box), ("dictation button", p.dict_b), ("sphere", app.ring),
               ("status row", p.status), ("</> button", p.code_b),
               ("send button", p.send_b), ("tab bar", p.tabbar), ("separator area", p.sep)]
    if p.big:
        targets.append(("tool strip", p.tstrip))
    for name, w in targets:
        p.files = []; p._chips(); wait(150); _front()
        top, info = on_top(w); r = _os_drop(w, [f1, f2])
        wait(250); good = [os.path.normpath(str(f1)), os.path.normpath(str(f2))] == p.files and p.chips.isVisible() and p._chip_lay.count() >= 2 \
            and p.chips.height() >= 20 and p.box.text() == ""
        ok(f"{mode}: real drop of 2 files onto {name} -> 2 cards above the chat bar", top and good, (r, p.files, p.chips.isVisible(), info))
    shot("drop_" + mode)
    p.files = []; p._chips(); r = _os_drop(p.box, [D / "folder"])
    ok(f"{mode}: dropped folder is attached too", p.files == [os.path.normpath(str(D / "folder"))] and p.chips.isVisible(), (r, p.files))
    p.files = []; p._chips()
    hs("--id", "tdrop", "--display", "Helper 8", "dropping test"); wait(2600)
    c, rr = tab_center("tdrop")
    if c is not None:
        real_click(p.tabbar, 500, c); _front(); r = _os_drop(p.hview.viewport(), [f1])
        ok(f"{mode}: real drop onto a helper tab page attaches the file", p.files == [os.path.normpath(str(f1))], (r, p.files))
        c0, _ = tab_center("borg"); real_click(p.tabbar, 400, c0)
    hs("--id", "tdrop", "--done", "ok")
    p.files = []; p._chips()
def _click_text(view, needle):
    """Real click on the first place where `needle` is written in a QTextBrowser (e.g. a link)."""
    from PySide6.QtGui import QTextDocument
    c = view.document().find(needle)
    if c.isNull():
        return False
    c.setPosition(c.selectionStart() + 1); view.setTextCursor(c); view.ensureCursorVisible(); wait(150); r = view.cursorRect(c)
    real_click(view.viewport(), 500, r.center()); return True
def test_library():
    """Item 7: Library inside the app - tool opens a Library tab (no Explorer), projects -> notes + files, file = default app."""
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    L = OUT / "library_test"; shutil.rmtree(L, ignore_errors=True); (L / "Game Project" / "art").mkdir(parents=True); (L / "Music lesson 1").mkdir()
    (L / "Game Project" / "notes.md").write_text("# Game Project\nUE5 game, first level blockout.\n## Next\n- add the **door** puzzle\n", encoding="utf-8")
    (L / "Game Project" / "design.txt").write_text("x", encoding="utf-8"); (L / "Game Project" / "art" / "hero.png").write_bytes(b"\x89PNG")
    (L / "Music lesson 1" / "notes.md").write_text("# Music lesson 1\nShaolinetti in G major.\n", encoding="utf-8")
    p._lib_root = lambda: L; opened = []; real_sf = os.startfile; os.startfile = lambda f, *k: opened.append(str(f))
    try:
        T = a.get_tools()
        if p.big:
            i = [t[0] for t in _tl.TOOLS].index("library"); st = p.tstrip; c = st.center(i).toPoint(); top, info = on_top(st, c)
            if not top:          # his own running Borg app sits over that spot: slide the test chat aside (still a real click)
                p.move(p.x() + 220, p.y()); _front(); wait(300); top, info = on_top(st, c)
            print("strip click", i, c, st.fold, top, info, flush=True); real_click(st, 600, c)
        else:
            real_click(p.clip_b, 1300); rg = T.ring; i = [t[0] for t in _tl.TOOLS].index("library")
            real_click(rg, 1200, rg._pos(i)[0].toPoint())
        wait(500); body = p.lview.toPlainText()
        ok(f"{mode}: real click on Library tool -> Library tab inside the app", p.tabbar.cur == "library" and p.lview.isVisible()
           and not p.text.isVisible() and "Game Project" in body and "Music lesson 1" in body, (p.tabbar.cur, body[:80]))
        ok(f"{mode}: no Explorer window opened", not opened, opened)
        shot("library_" + mode)
        _click_text(p.lview, "Game Project"); wait(400); body = p.lview.toPlainText()
        ok(f"{mode}: real click on a project -> its notes + files", "first level blockout" in body and "design.txt" in body
           and ("art\\hero.png" in body or "art/hero.png" in body) and "door" in body, body[:160])
        shot("library_project_" + mode)
        _click_text(p.lview, "design.txt"); wait(300)
        ok(f"{mode}: real click on a file -> opened with its default app", opened and opened[-1].endswith("design.txt"), opened)
        real_click(p.lib_btns["back"], 500); wait(400)      # glass pill button (was a text link)
        ok(f"{mode}: 'All projects' goes back to the list", "Music lesson 1" in p.lview.toPlainText() and "design.txt" not in p.lview.toPlainText())
        c, r = tab_center("library"); c0, _ = tab_center("borg"); real_click(p.tabbar, 400, c0)
        ok(f"{mode}: Borg tab -> chat back, Library tab stays", p.tabbar.cur == "borg" and p.text.isVisible() and not p.lview.isVisible()
           and tab_center("library")[0] is not None)
        c, r = tab_center("library")
        if r is not None:
            real_click(p.tabbar, 400, p.tabbar._x_rect(r).center())
        ok(f"{mode}: x closes the Library tab", tab_center("library")[0] is None and p.tabbar.cur == "borg")
    finally:
        os.startfile = real_sf; del p._lib_root
def test_sizesw():
    """Item 8: top-right size switch - real clicks go directly small/big/full, each one smooth glide."""
    a, p = app, app.panel
    if p.big:
        p._toggle_big_now(); wait(1200)
    full = QApplication.primaryScreen().availableGeometry()
    exp = {"small": lambda: a._panel_rect(), "big": lambda: p._big_rect(), "full": lambda: full}
    for lv in ("full", "big", "small", "big", "full", "small"):
        cur = "full" if p.fullscr else "big" if p.big else "small"; _front()
        top, info = on_top(p.full_b, p.full_b.seg_center(lv))
        ok(f"size switch: '{lv}' segment clickable ({cur} view)", top, info)
        _track(f"switch {cur}->{lv}", lambda lv=lv: real_click(p.full_b, 10, p.full_b.seg_center(lv)), exp[lv], dur=2.2)
        state = "full" if p.fullscr else "big" if p.big else "small"
        ok(f"size switch: now {lv}, marker there", state == lv and abs(p.full_b.pos_ - ("small", "big", "full").index(lv)) < 0.01, (state, p.full_b.pos_))
        if lv != "small":
            ok(f"size switch: tool circles unfolded in {lv}", p.tstrip.isVisible() and p.tstrip.fold == 0.0, p.tstrip.fold)
    shot("sizesw")
def _real_key(vk):
    U.keybd_event(vk, 0, 0, 0); wait(40); U.keybd_event(vk, 0, 2, 0); wait(250)
def test_suggest():
    """Items 9+10: rotating suggestions fade in the empty chat box, real Tab takes the shown one; Borg's [[SUGGEST: ...]] is
    hidden from the chat (also while streaming) and becomes the box suggestion."""
    a, p = app, app.panel; b = p.box; mode = "full" if p.fullscr else "big" if p.big else "small"; _front(); _hook()
    b.clear(); b.unpin(); wait(200)
    ok(f"{mode}: empty box shows a suggestion from suggestions.json", b.current_suggestion() in b._sugs and len(b._sugs) >= 5, (b.current_suggestion(), len(b._sugs)))
    seen, alphas = [], []; t0 = _time.time()
    while _time.time() - t0 < 9.5:
        wait(30); alphas.append(b._salpha)
        if not seen or seen[-1] != b._sug:
            seen.append(b._sug)
    ok(f"{mode}: suggestions rotate (~4 s) with a smooth fade", len(seen) >= 3 and sum(0.05 < x < 0.95 for x in alphas) >= 8, (seen, sum(0.05 < x < 0.95 for x in alphas)))
    shot("suggest_" + mode)
    while b._san is not None:
        wait(30)
    real_click(b, 300); shown = b.current_suggestion(); _real_key(0x09)
    ok(f"{mode}: real Tab key puts the shown suggestion into the box", b.text() == shown and b.hasFocus(), (b.text(), shown))
    st0 = b._sug; wait(4600)
    ok(f"{mode}: no rotation / animation while the box has text (CPU)", b._san is None and b._sug == st0)
    b.clear()
    class FakeACP:
        sid = "t"
        def prompt(s, prompt, on_text=None, on_event=None):
            ch = ["<say>Done.</say> The door works now.\n", "[[SUG", "GEST: Try the door", " puzzle]]"]
            for c in ch:
                on_text(c); _time.sleep(0.2)
            return "".join(ch)
    live = []; _st = p.stream
    def spy(who, txt, col, done=False):
        live.append(txt); _st(who, txt, col, done)
    p.stream = spy; real_ctx, real_ws = cq.CTX, cq.write_status; cq.CTX = OUT; cq.write_status = lambda **k: None
    old_acp = dict(getattr(a, "acp", {}) or {}); a.acp = dict(old_acp); a.acp["borg"] = FakeACP(); a.mode = "borg"; a.busy = False
    try:
        threading.Thread(target=a.ask, args=("is the door done",), daemon=True).start()
        t0 = _time.time()
        while _time.time() - t0 < 6 and a.busy is not False or _time.time() - t0 < 1.5:
            wait(100)
        wait(400)
    finally:
        p.stream = _st; cq.CTX, cq.write_status = real_ctx, real_ws; a.acp = old_acp
    last = [h for h in p.history if h.get("k") == "msg"][-1]["txt"] if p.history else ""
    ok("[[SUGGEST]] never shown in the chat (live or final)", live and not any("[[" in t or "SUGGEST" in t for t in live)
       and "SUGGEST" not in last and "door works" in last, (live, last))
    ok("Borg's suggestion becomes the box suggestion", b.current_suggestion() == "Try the door puzzle", b.current_suggestion())
    wait(4600); ok("Borg's suggestion stays (no rotation while pinned)", b.current_suggestion() == "Try the door puzzle")
    _front(); real_click(b, 300); _real_key(0x09)
    ok("real Tab takes Borg's suggestion", b.text() == "Try the door puzzle", b.text())
    p.box.setText(""); a.state = "ready"; a.set_state("ready", "Self-test")
    for t, e in (("Hi [[SUG", ("Hi", None)), ("Hi\n[[SUGGEST: x y]]", ("Hi", "x y")), ("A [[CLEAR]]", ("A [[CLEAR]]", None)), ("Ok [", ("Ok", None))):
        ok(f"split_suggest({t!r})", cq.split_suggest(t) == e, cq.split_suggest(t))
def test_record():
    """Item 11: REAL short screen recording via real clicks on the Screen record circle; file checked, then deleted."""
    import subprocess as _sp
    a, p = app, app.panel; T = a.get_tools(); T.RECF = OUT / "recording_test.json"; _front()
    if not p.big:
        p.toggle_big(); wait(1600)
    st = p.tstrip; i = [t[0] for t in _tl.TOOLS].index("record"); c = st.center(i).toPoint(); top, info = on_top(st, c)
    if not top:
        p.move(p.x() + 220, p.y()); _front(); wait(300); top, info = on_top(st, c)
    calls = []; real_popen = _tl.subprocess.Popen
    class _P:
        def __call__(s, cmd, *k, **kw):
            if cmd and str(cmd[0]).lower().startswith("explorer"):
                calls.append(cmd); return None      # no Explorer window during the test
            return real_popen(cmd, *k, **kw)
    _tl.subprocess.Popen = _P()
    try:
        real_click(st, 400, c); wait(3000); r = T.rec
        ok("record: real click starts ffmpeg screen recording", top and r and r["p"].poll() is None, (info, r and r.get("out")))
        if not r:
            return
        out = r["out"]; _front(); real_click(st, 400, c); t0 = _time.time()
        while (r["p"].poll() is None or not calls) and _time.time() - t0 < 20:
            wait(200)
        size = out.stat().st_size if out.exists() else 0
        ok("record: second click stops it and the mp4 is saved", T.rec is None and size > 1000 and r["p"].poll() == 0, (str(out), size, r["p"].poll()))
        ok("record: red glow off + recording.json removed", not T.RECF.exists())
    finally:
        _tl.subprocess.Popen = real_popen
        try:
            if r and r["out"].exists():
                r["out"].unlink(); print("deleted test video", r["out"], flush=True)
        except Exception as e:
            print("could not delete test video", e, flush=True)
TESTS = {"sphere": test_sphere, "b19": test_b19, "midshots": test_midshots, "ring": test_ring, "sizes": test_sizes, "tabs": test_tabs, "fold": test_fold, "idle": test_idle, "clicks": test_clicks, "textonly": test_textonly, "scroll": test_scroll, "strip": test_strip, "dock": test_dock}
TESTS.update(b22=test_b22, layout=test_layout, dictate=test_dictate, drop=test_drop, library=test_library, sizesw=test_sizesw, suggest=test_suggest, record=test_record)
import threading
def test_dropdbg():
    from PySide6.QtCore import QObject, QEvent
    class Spy(QObject):
        def eventFilter(s, w, e):
            if e.type() in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop, QEvent.DragLeave):
                print("EV", e.type().name, type(w).__name__, w.objectName(), "acc", e.isAccepted(), flush=True)
            return False
    spy = Spy(qapp); qapp.installEventFilter(spy); p = app.panel; _front()
    D = OUT / "drop_files"
    for nm, w in (("send", p.send_b), ("text", p.text.viewport()), ("box", p.box)):
        print("=== drop on", nm, flush=True); print(_os_drop(w, [D / "picture.png"]), p.files, flush=True); p.files = []
    qapp.removeEventFilter(spy)
TESTS["dropdbg"] = test_dropdbg
def test_zdbg():
    p = app.panel
    if "--normalwin" in os.environ.get("ZDBG", ""):
        w = QWidget(); w.setGeometry(300, 300, 200, 100); w.show(); w.activateWindow(); U.SetForegroundWindow(ctypes.c_void_p(int(w.winId()))); wait(600); w.close(); wait(300)
    _front(); h = int(p.winId()); ex = U.GetWindowLongW(ctypes.c_void_p(h), -20)
    print("ZDBG big", p.big, "topmost", bool(ex & 8), "layered", bool(ex & 0x80000), "transp", bool(ex & 0x20), "opacity", p.windowOpacity(),
          "vis", p.isVisible(), "on_top size switch", on_top(p.full_b, p.full_b.seg_center("full")), flush=True)
TESTS["zdbg"] = test_zdbg
# ---------------- B25 (Helper 1): paste files / screenshots, in-app preview, non-modal '+' file window ----------------
def _clip(fill):
    from PySide6.QtCore import QMimeData
    md = QMimeData(); fill(md); QApplication.clipboard().setMimeData(md); wait(200)
def _ctrl_v():
    U.keybd_event(0x11, 0, 0, 0); wait(30); U.keybd_event(0x56, 0, 0, 0); wait(30); U.keybd_event(0x56, 0, 2, 0); wait(30)
    U.keybd_event(0x11, 0, 2, 0); wait(400)
def real_rclick(w, settle=400, pt=None):
    cur = PT(); U.GetCursorPos(ctypes.byref(cur)); x, y = phys(w, pt)
    U.SetCursorPos(x, y); wait(80); U.mouse_event(8, 0, 0, 0, 0); wait(40); U.mouse_event(16, 0, 0, 0, 0); wait(settle)
    U.SetCursorPos(cur.x, cur.y)
def test_paste():
    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QImage, QColor
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    D = OUT / "paste_files"; D.mkdir(exist_ok=True); f1, f2 = D / "paste a.txt", D / "paste b.csv"
    f1.write_text("paste test", encoding="utf-8"); f2.write_text("a,b\n1,2\n", encoding="utf-8")
    n1, n2 = os.path.normpath(str(f1)), os.path.normpath(str(f2))
    cb = QApplication.clipboard(); old = cb.text(); att = cq.CTX / "attachments"
    before = set(att.glob("pasted_*.png")) if att.exists() else set()
    urls = lambda *fs: (lambda md: md.setUrls([QUrl.fromLocalFile(str(f)) for f in fs]))
    try:
        p.files = []; p._chips(); p.box.clear(); _clip(urls(f1, f2)); real_click(p.box, 300); _ctrl_v()
        ok(f"{mode}: real Ctrl+V of 2 Explorer-copied files in the chat bar -> 2 cards, no text", p.files == [n1, n2] and p.chips.isVisible()
           and p.box.text() == "", (p.files, p.box.text()))
        p.files = []; p._chips(); img = QImage(320, 200, QImage.Format_RGB32); img.fill(QColor("#ff9f43"))
        _clip(lambda md: md.setImageData(img)); real_click(p.box, 300); _ctrl_v()
        new = sorted(set(att.glob("pasted_*.png")) - before) if att.exists() else []
        good = len(p.files) == 1 and p.files[0].lower().endswith(".png") and os.path.normpath(str(att)) in p.files[0] and QImage(p.files[0]).width() == 320
        ok(f"{mode}: real Ctrl+V of a screenshot -> PNG saved in context\\attachments + card", good and p.box.text() == "" and len(new) == 1, (p.files, new))
        p.files = []; p._chips(); p.box.clear(); _clip(lambda md: md.setText("hello paste")); real_click(p.box, 300); _ctrl_v()
        ok(f"{mode}: real Ctrl+V of plain text still pastes text", p.box.text() == "hello paste" and not p.files, (p.box.text(), p.files))
        p.box.clear(); _clip(urls(f1)); real_rclick(p.box)
        ok(f"{mode}: real right-click paste of a copied file -> card", p.files == [n1] and p.box.text() == "", (p.files, p.box.text()))
        p.files = []; p._chips(); p.box.clear(); _clip(urls(f2)); _front(); real_click(p.text.viewport(), 300); _ctrl_v()
        ok(f"{mode}: real Ctrl+V with the chat text focused (not the bar) -> card", p.files == [n2] and p.box.text() == "", (p.files, QApplication.focusWidget()))
        p.files = []; p._chips(); p.box.clear(); _clip(lambda md: md.setText("into the bar")); real_click(p.text.viewport(), 300); _ctrl_v()
        ok(f"{mode}: real Ctrl+V of text with the chat text focused -> into the chat bar", p.box.text() == "into the bar", p.box.text())
        shot("paste_" + mode)
    finally:
        for f in (set(att.glob("pasted_*.png")) - before) if att.exists() else []:
            try:
                f.unlink()
            except OSError:
                pass
        if old:
            cb.setText(old)
        else:
            cb.clear()
        p.files = []; p._chips(); p.box.clear()
def _card_btn(p, f):
    from PySide6.QtWidgets import QPushButton
    for i in range(p._chip_lay.count()):
        w = p._chip_lay.itemAt(i).widget()
        if w is None:
            continue
        bs = [b for b in w.findChildren(QPushButton) if b.isVisible()]
        if bs and any(os.path.basename(f)[:20] in (b.text() + " " + (b.toolTip() or "") + " " + str(getattr(b, "label", "") or "")) for b in bs):
            return max(bs, key=lambda b: b.width())
    return None
def _imageio_ff():
    try:
        import imageio_ffmpeg; return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None
def safe_click(w, settle=400, pt=None, name=""):
    """Real click ONLY if the test window is really on top there (never click the user's own running Borg app)."""
    top, info = on_top(w, pt)
    if not top:
        _front(); top, info = on_top(w, pt)
    if top:
        real_click(w, settle, pt)
    else:
        print("SKIP click (covered)", name, info, flush=True)
    return top, info
def _mk_preview_files(D):
    import wave, math, struct, zipfile, subprocess
    from PySide6.QtGui import QImage, QColor, QPainter, QLinearGradient
    D.mkdir(exist_ok=True); fs = {}
    t = D / "readme notes.md"; t.write_text("# Preview test\nSome **markdown** text.\nline 3\n", encoding="utf-8"); fs["text"] = t
    im = QImage(640, 400, QImage.Format_RGB32); pp = QPainter(im); g = QLinearGradient(0, 0, 640, 400)
    g.setColorAt(0, QColor("#ff9f43")); g.setColorAt(1, QColor("#20232a")); pp.fillRect(im.rect(), g); pp.end(); i = D / "photo.png"; im.save(str(i)); fs["image"] = i
    w = D / "tone.wav"
    with wave.open(str(w), "wb") as wf:
        wf.setnchannels(1); wf.setsampwidth(2); wf.setframerate(22050)
        wf.writeframes(b"".join(struct.pack("<h", int(1200 * math.sin(2 * math.pi * 440 * k / 22050))) for k in range(22050 * 4)))
    fs["audio"] = w
    fo = D / "a folder"; fo.mkdir(exist_ok=True)
    for nm in ("one.txt", "two.txt"):
        (fo / nm).write_text(nm, encoding="utf-8")
    (fo / "sub").mkdir(exist_ok=True); fs["folder"] = fo
    z = D / "archive.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.writestr("x.bin", bytes(range(256)) * 40)
    fs["other"] = z
    ff = shutil.which("ffmpeg") or _imageio_ff() or next((str(q) for q in (HERE / "tools" / "ffmpeg.exe", HERE / "ffmpeg.exe") if q.exists()), None)
    v = D / "clip.mp4"
    if ff and not v.exists():
        subprocess.run([ff, "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-f", "lavfi", "-i", "sine=f=330",
                        "-t", "4", "-pix_fmt", "yuv420p", "-shortest", str(v)], creationflags=0x08000000, timeout=60)
    if v.exists():
        fs["video"] = v
    return fs
def test_preview():
    from PySide6.QtWidgets import QPlainTextEdit, QListWidget
    import file_preview as fp
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front(); pv = p.preview
    fs = _mk_preview_files(OUT / "preview_files"); order = [k for k in ("image", "text", "folder", "audio", "video", "other") if k in fs]
    if "video" not in fs:
        ok(f"{mode}: preview test video created (ffmpeg)", False, "no ffmpeg - video preview not tested")
    opened = []; real_sf = os.startfile; os.startfile = lambda f, *k: opened.append(str(f))
    try:
        p.files = []; p._attach([str(fs[k]) for k in order]); wait(500); _front()
        g0_small = None if p.big or p.fullscr else QRect(p.geometry())
        first = True; wait(600); g0_small = None if p.big or p.fullscr else QRect(p.geometry())
        for k in order:
            f = os.path.normpath(str(fs[k])); b = _card_btn(p, f)
            if b is None:
                ok(f"{mode}: card for {k} found", False, [p._chip_lay.itemAt(i).widget() for i in range(p._chip_lay.count())]); continue
            if pv.isVisible():
                safe_click(pv.close_b, 700, name="close X")
            _front(); top, info = safe_click(b, 900 if k in ("audio", "video", "other") else 700, name=k + " card"); t0 = _time.time()
            while (pv._an is not None or pv.body is None or p._pgeo is not None) and _time.time() - t0 < 3:
                wait(50)        # small chat may glide taller first, then the preview slides in
            body = pv.body
            good = pv.isVisible() and pv.path == f and pv.kind == k and body is not None and pv.geometry().intersects(p.text.geometry()) \
                and p.rect().contains(pv.geometry().adjusted(4, 4, -4, -4))
            ok(f"{mode}: real click on the {k} card -> glass preview inside the chat", top and good, (info, pv.path, pv.kind, type(body).__name__, pv.geometry()))
            if first:
                ft = pv._ft; dts = [(y - x) * 1000 for x, y in zip(ft, ft[1:])]
                ok(f"{mode}: preview slides/fades in smoothly (~60 fps)", len(dts) >= 8 and sum(dts) / len(dts) < 20 and max(dts) < 50,
                   f"{len(dts)} frames avg {sum(dts) / max(1, len(dts)):.1f} ms max {max(dts or [0]):.1f} ms"); first = False
            if k == "image":
                ok(f"{mode}: image shown scaled", isinstance(body, fp.ImageView) and body.ok() and body.scaled is not None and not body.scaled.isNull() and body.scaled.width() > 100
                   and body.scaled.width() <= body.width() and body.scaled.height() <= body.height(), (body.scaled and body.scaled.size(), body.size()))
                shot("preview_image_" + mode)
            elif k == "text":
                ok(f"{mode}: text/markdown shown as text", isinstance(body, QPlainTextEdit) and "markdown" in body.toPlainText())
            elif k == "folder":
                ok(f"{mode}: folder shows its contents", isinstance(body, QListWidget) and body.count() == 3 and body.item(0).text().startswith("sub"),
                   [body.item(i).text() for i in range(body.count())] if isinstance(body, QListWidget) else body)
                if isinstance(body, QListWidget):
                    it = body.item(1); r = body.visualItemRect(it); x, y = phys(body.viewport(), r.center())
                    U.SetCursorPos(x, y); wait(80)
                    for _ in range(2):
                        U.mouse_event(2, 0, 0, 0, 0); wait(30); U.mouse_event(4, 0, 0, 0, 0); wait(60)
                    wait(500)
                    ok(f"{mode}: real double-click on a file in the folder -> its preview + back button", pv.path and pv.path.endswith("one.txt")
                       and pv.back_b.isVisible(), (pv.path, pv.back_b.isVisible()))
                    safe_click(pv.back_b, 500, name="back")
                    ok(f"{mode}: back button -> folder list again", pv.path == f and isinstance(pv.body, QListWidget), pv.path)
            elif k in ("audio", "video"):
                mv = body; isv = k == "video"
                if not isinstance(mv, fp.MediaView):
                    ok(f"{mode}: {k} player shown", False, type(mv).__name__); continue
                t0 = _time.time()
                while mv.player.duration() <= 0 and _time.time() - t0 < 5:
                    wait(100)
                if isv:
                    t0 = _time.time()
                    while mv.screen.frames < 1 and _time.time() - t0 < 5:
                        wait(100)
                    ok(f"{mode}: video shows its first frame (paused)", mv.screen.frames >= 1 and not mv.playing(), (mv.screen.frames, mv.playing()))
                fr0 = mv.screen.frames if isv else 0
                safe_click(mv.play_b, 1500, name="play"); pos = mv.player.position()
                ok(f"{mode}: real click play -> {k} plays", mv.playing() and pos > 300 and (not isv or mv.screen.frames > fr0 + 10),
                   (mv.playing(), pos, mv.screen.frames if isv else "", mv.time.text()))
                if isv:
                    shot("preview_video_" + mode)
                safe_click(mv.play_b, 500, name="pause"); p1 = mv.player.position(); wait(500)
                ok(f"{mode}: real click pause -> {k} paused", not mv.playing() and abs(mv.player.position() - p1) < 120, (mv.playing(), p1, mv.player.position()))
                sl = mv.slider; from PySide6.QtCore import QPoint
                safe_click(sl, 600, QPoint(int(6 + (sl.width() - 12) * 0.75), sl.height() // 2), "seek"); d = mv.player.duration()
                ok(f"{mode}: real click on the seek bar at 75% -> jumps there", d > 0 and abs(mv.player.position() - 0.75 * d) < 0.12 * d, (mv.player.position(), d))
                if not isv:
                    safe_click(mv.play_b, 900, name="play2")
                    pl = mv.player
                    safe_click(pv.close_b, 700, name="close X (audio)")
                    try:
                        stopped = pl.playbackState() != pl.PlaybackState.PlayingState
                    except RuntimeError:
                        stopped = True
                    ok(f"{mode}: closing the preview stops playing audio", stopped and not pv.isVisible())
            elif k == "other":
                w = body; t0 = _time.time()
                while getattr(w, "thumb", None) is None and _time.time() - t0 < 6:
                    wait(150)
                ok(f"{mode}: other file -> Windows preview picture + info", getattr(w, "thumb", None) is not None and "KB" in pv.info.text(), (pv.info.text(),))
                shot("preview_other_" + mode)
                safe_click(pv.open_b, 400, name="open in app")
                ok(f"{mode}: real click 'Open in app' -> opens with its normal app", opened and os.path.normpath(opened[-1]) == f, opened)
                fd = OUT / "drop_files"; fd.mkdir(exist_ok=True); g = fd / "notes test.txt"; g.write_text("drop test", encoding="utf-8")
                _front(); r = _os_drop(pv, [g])
                ok(f"{mode}: real drop onto the open preview still attaches", os.path.normpath(str(g)) in p.files, (r, p.files))
        g_open = p.geometry()
        if pv.isVisible():
            safe_click(pv.close_b, 900, name="close X final")
        ok(f"{mode}: X closes the preview (content freed)", not pv.isVisible() and pv.body is None, (pv.isVisible(), pv.body))
        if g0_small is not None:
            ok(f"{mode}: short chat grew smoothly for the preview and went back to its size after", g_open.height() > g0_small.height()
               and abs(p.geometry().height() - g0_small.height()) <= 16, (g0_small, g_open, p.geometry()))
    finally:
        os.startfile = real_sf
        if pv.isVisible():
            pv.close_preview(); wait(300)
        p.files = []; p._chips()
def _children(h):
    out = []; PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(c, _):
        b = ctypes.create_unicode_buffer(64); U.GetClassNameW(ctypes.c_void_p(c), b, 64)
        par = U.GetParent(ctypes.c_void_p(c)); pb = ctypes.create_unicode_buffer(64); U.GetClassNameW(ctypes.c_void_p(par), pb, 64)
        out.append((c, b.value, pb.value)); return True
    U.EnumChildWindows(ctypes.c_void_p(h), PROC(cb), 0); return out
def test_fdialog():
    """'+' opens a NON-modal file window beside the chat: real drops onto the chat work while it is open; Open attaches."""
    import file_preview as fp
    a, p = app, app.panel; mode = "full" if p.fullscr else "big" if p.big else "small"; _front()
    D = OUT / "drop_files"; D.mkdir(exist_ok=True); f1, f2 = D / "notes test.txt", D / "picture.png"
    f1.write_text("drop test", encoding="utf-8"); f2.write_bytes(b"\x89PNG\r\n"); n1, n2 = os.path.normpath(str(f1)), os.path.normpath(str(f2))
    p.files = []; p._chips(); p._fdir = str(D); U.GetParent.restype = ctypes.c_void_p; h = 0
    try:
        top, info = on_top(p.add_b); real_click(p.add_b, 300); t0 = _time.time()
        while not h and _time.time() - t0 < 8:
            wait(150); h = fp.find_dialog(p.FDLG_TITLE)
        wait(700)
        if not h:
            d = getattr(p, "_fdlg", None); wins = []
            PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
            def _cb(w_, _):
                pid = ctypes.c_ulong(); U.GetWindowThreadProcessId(ctypes.c_void_p(w_), ctypes.byref(pid))
                if pid.value == os.getpid() and U.IsWindowVisible(ctypes.c_void_p(w_)):
                    b = ctypes.create_unicode_buffer(200); U.GetWindowTextW(ctypes.c_void_p(w_), b, 200); wins.append(b.value)
                return True
            U.EnumWindows(PROC(_cb), 0)
            print("FDLG debug: dialog obj", d, d and d.isVisible(), "own visible windows", wins, flush=True)
        en = U.IsWindowEnabled(ctypes.c_void_p(int(p.winId())))
        ok(f"{mode}: real click '+' -> file window open, chat NOT blocked", top and h and en and QApplication.activeModalWidget() is None, (info, h, en))
        if not h:
            return
        _front(); r = _os_drop(p.box, [f1, f2]); vis = U.IsWindowVisible(ctypes.c_void_p(h))
        ok(f"{mode}: real drop of 2 files onto the chat while the file window is open -> 2 cards", p.files == [n1, n2] and vis, (r, p.files, vis))
        _front(); r = _os_drop(p.text.viewport(), [f1])
        ok(f"{mode}: real drop onto the chat text while the file window is open", n1 in p.files and U.IsWindowVisible(ctypes.c_void_p(h)), (r, p.files))
        shot("fdialog_" + mode)
        p.files = []; p._chips()
        p._fdlg.filesSelected.emit([str(f1), str(f2)]); wait(300)      # the dialog's Open button emits this signal
        ok(f"{mode}: file window Open (filesSelected) attaches the picked files", sorted(p.files) == sorted([n1, n2]), p.files)
    finally:
        h2 = fp.find_dialog(p.FDLG_TITLE)
        if h2:
            U.PostMessageW(ctypes.c_void_p(h2), 0x0010, 0, 0); wait(500)
        p.files = []; p._chips()
TESTS.update(paste=test_paste, preview=test_preview, fdialog=test_fdialog)

def _key(ch):
    vk = U.VkKeyScanW(ord(ch)) & 0xFF
    U.keybd_event(vk, 0, 0, 0); wait(25); U.keybd_event(vk, 0, 2, 0); wait(40)
def test_typing():
    """2026-12-05 typing rule: Borg window active -> real key presses land in the chat box wherever focus was."""
    a, p = app, app.panel
    if not p.isVisible():
        a.toggle_panel(); wait(1700)
    p.box.setText(""); _front()
    real_click(p.text, 300)                         # focus on the chat text, not the box
    before = QApplication.focusWidget()
    for ch in "hi":
        _key(ch)
    wait(200)
    ok("typing: real keys with focus on the chat text -> Borg chat box", p.box.text().endswith("hi"), (type(before).__name__, p.box.text()))
    ok("typing: box has focus afterwards", p.box.hasFocus(), type(QApplication.focusWidget()).__name__)
    p.show_tab("library"); wait(300); _front(); real_click(p.lview, 300)
    _key("x"); wait(200)
    ok("typing: on the Library tab, typing still goes to the Borg box", p.box.text().endswith("hix"), p.box.text())
    p.show_tab("borg"); wait(200); p.box.setText("")
def test_drag():
    """B27: the chat window follows the mouse only while the left button is really held."""
    a, p = app, app.panel
    if not p.isVisible():
        a.toggle_panel(); wait(900)
    if p.big:
        p.toggle_big(); wait(900)
    _front()
    from PySide6.QtCore import QPoint
    spot = None
    for y in range(6, p.height() - 6, 3):
        for x in range(30, p.width() - 30, 6):
            pt = QPoint(x, y)
            if p.childAt(pt) is None and not any(p._edges(pt)):
                spot = pt; break
        if spot: break
    if spot is None:
        ok("drag: found an empty spot on the chat window", False); return
    x, y = phys(p, spot); cur = PT(); U.GetCursorPos(ctypes.byref(cur)); g0 = p.pos()
    U.SetCursorPos(x, y); wait(80); U.mouse_event(2, 0, 0, 0, 0); wait(60)
    for i in range(1, 9):
        U.SetCursorPos(x + 5 * i, y + 3 * i); wait(30)
    g1 = p.pos()
    U.mouse_event(4, 0, 0, 0, 0); wait(120)
    for i in range(1, 9):
        U.SetCursorPos(x + 40 + 10 * i, y + 24 + 6 * i); wait(30)
    g2 = p.pos(); U.SetCursorPos(cur.x, cur.y)
    ok("drag: window moves while the button is held", (g1 - g0).manhattanLength() > 20, (g0, g1))
    ok("drag: window stops following after release (B27)", g2 == g1, (g1, g2))
    p.move(g0); wait(200)
TESTS.update(typing=test_typing, drag=test_drag)
def test_shards():
    """Shards pane (2026-12-05): real clicks on the shard button, a folder, a past chat; opens inside the chat, folds away."""
    p = app.panel; _front(); mode = "full" if p.fullscr else "big" if p.big else "small"
    top, info = on_top(p.shard_b); real_click(p.shard_b, 950 if p.big else 1900)
    if mode == "small":
        ok("small: shard button grows the chat to big", p.big); mode = "small->big"
    sh = p.shards; inside = sh.isVisible() and sh.parent() is p and sh.geometry().right() < p.width()
    ok(f"{mode}: shards opens on shard-button click", top and p.shards_open and inside, info + f" geo={sh.geometry().getRect()}")
    ok(f"{mode}: chat text makes room", p._shsp.width() > 100 and p.text.geometry().x() >= sh.geometry().right() - 2, (p._shsp.width(), p.text.geometry().x()))
    fo = sh.folders[1]; was = fo.open; real_click(fo, 300, pt=fo.rect().topLeft() + type(fo.rect().topLeft())(60, 12))
    ok(f"{mode}: folder opens/closes on click", fo.open != was)
    if sh.shards:
        real_click(sh.shards[0], 300); ok(f"{mode}: past chat click shows summary + Continue", sh.cont.isVisible())
        real_click(sh.cont, 300); ok(f"{mode}: Continue fills the chat box", "Continue our chat" in p.box.text())
        p.box.setText("")
    shot(f"shards_{mode}")
    real_click(p.shard_b, 950)
    ok(f"{mode}: shards folds away on second click", not p.shards_open and not sh.isVisible() and p._shsp.width() == 0)
TESTS.update(shards=test_shards)


def test_night():
    """Night build 2026-12-05: refresh button (busy = warn first), B28 typed-while-busy not lost, helper tab auto-close."""
    import subprocess as _sp
    a, p = app, app.panel; _front()
    # refresh button: exists, visible, sits between the size switch and the close button
    rb = getattr(p, "refresh_b", None)
    ok("night: refresh button exists + visible", rb is not None and rb.isVisible())
    if rb is not None:
        rg, cg = rb.mapToGlobal(rb.rect().center()), p.close_b.mapToGlobal(p.close_b.rect().center())
        ok("night: refresh button left of close, same row", rg.x() < cg.x() and abs(rg.y() - cg.y()) < 6, (rg, cg))
        calls = []; orig = _sp.Popen
        _sp.Popen = lambda *aa, **kk: calls.append(aa[0])
        try:
            a.busy = True; p._refresh_arm = 0
            p._refresh_app(); n1 = len(calls)
            p._refresh_app(); n2 = len(calls)
        finally:
            _sp.Popen = orig; a.busy = False; p._refresh_arm = 0
        ok("night: busy -> first click only warns", n1 == 0, calls)
        ok("night: second click restarts via restart_bg.ps1", n2 == 1 and "restart_bg.ps1" in " ".join(calls[0]), calls)
    # B28: typed while busy reaches ask() (parallel path) instead of vanishing
    got = []; orig_ask = a.ask
    a.ask = lambda t: got.append(t)
    try:
        a.busy = True; cq.BorgApp.ask_text(a, "night test message"); wait(300)   # real method (other tests hook a.ask_text)
    finally:
        a.ask = orig_ask; a.busy = False
    ok("night: B28 typed while busy is handled, not dropped", got == ["night test message"], got)
    # helper tab auto-close: finished helper + tiny autoclose time -> tab gone, remembered in closed
    hs("--id", "t23", "--display", "Helper 23", "working"); hs("--id", "t23", "--done", "finished")
    for _ in range(25):
        wait(200)
        if tab_center("t23")[0] is not None:
            break
    ok("night: finished helper tab shown (autoclose 10 min default)", tab_center("t23")[0] is not None)
    if p.tabbar.cur == "t23":
        p.show_tab("borg")
    _save(helper_autoclose_min=0.002); wait(400); p._poll_helpers(); wait(300)
    ok("night: finished tab auto-closed after the set time", tab_center("t23")[0] is None and "t23" in p._closed)
    OVER.pop("helper_autoclose_min", None)
    # camera / mic badge: fake "Teams uses the mic" -> badge text shows it; nothing in use + no recording -> badge hides
    orig_cm = _tl.cam_mic_in_use; T = a.tools
    try:
        _tl.cam_mic_in_use = lambda: [("Mic", "Teams", _time.time())]
        T._cm_t = 0; T._badge_tick(); wait(400)
        txt = getattr(T.badge, "txt", "")
        ok("night: mic badge shows the app using the mic", "Mic: Teams" in txt and T.badge.isVisible(), txt)
        _tl.cam_mic_in_use = lambda: []
        T._cm_t = 0; T._badge_tick(); wait(900)
        ok("night: badge hides when nothing is in use", not T.badge.isVisible() or T.rec or T.meet, getattr(T.badge, "txt", ""))
    finally:
        _tl.cam_mic_in_use = orig_cm


def test_offline():
    """Offline mode: no connection -> clear 'Offline' message at once (no 6-minute hang), app back to ready."""
    a, p = app, app.panel
    orig = cq.socket.create_connection
    def boom(*aa, **kk):
        raise OSError("no network (test)")
    cq.socket.create_connection = boom
    try:
        a._online_ok = 0.0; a.busy = False; t0 = _time.time()
        cq.BorgApp.ask(a, "what is a compressor"); wait(500)
        last = " ".join(str(h.get("txt", h)) for h in p.history[-2:]) if hasattr(p, "history") else ""
        ok("offline: message shown fast", "Offline" in last and _time.time() - t0 < 6, last[-160:])
        ok("offline: not left busy", not a.busy)
    finally:
        cq.socket.create_connection = orig; a._online_ok = 0.0


def test_bgwork():
    """After a restart Borg may still be working on a turn the app didn't start: sphere must show it (user 23:07)."""
    import types
    a = app; fake = types.SimpleNamespace(bg_last=_time.time(), bg_step="run tests")
    old = a.acp.get("borg"); a.acp["borg"] = fake; a.busy = False
    try:
        for _ in range(30):
            wait(100); fake.bg_last = _time.time()
            if a.bg_busy and a.state == "thinking":
                break
        ok("bgwork: background work shows 'working' on the sphere", a.bg_busy and a.state == "thinking" and a.ring.state == "thinking", (a.bg_busy, a.state))
        fake.bg_last = _time.time() - 25
        for _ in range(30):
            wait(100)
            if not a.bg_busy:
                break
        wait(300)
        ok("bgwork: 20 s quiet -> back to normal", not a.bg_busy and a.state in ("ready", "closed"), (a.bg_busy, a.state))
    finally:
        if old is None:
            a.acp.pop("borg", None)
        else:
            a.acp["borg"] = old


def test_nightshot():
    """Picture for the morning report: helper tabs in their own colours (working pulse / finished dot / doctor red)."""
    a, p = app, app.panel; _front()
    hs("--id", "c1", "--display", "Helper Ableton", "working"); hs("--id", "c2", "--display", "Doctor 1", "checking")
    hs("--id", "c3", "--display", "Research", "working"); hs("--id", "c3", "--done", "finished")
    wait(2500); p._poll_helpers(); wait(300)
    try:
        p.tabrow.toggle(True)
    except Exception:
        pass
    wait(900); shot("night_tabs")
    for h in ("c1", "c2"):
        hs("--id", h, "--done", "finished")


TESTS.update(night=test_night, nightshot=test_nightshot, offline=test_offline, bgwork=test_bgwork)
def _run_all():      # strictly one step after another (tests run their own event loop while waiting)
    for s in sys.argv[1:]:
        do(s); wait(400 if s.startswith("shot:") else 1600)
    _end()
def _end():
    json.dump(rep, open(OUT / "geo.json", "w"), indent=1); json.dump(RES, open(OUT / "results.json", "w"), indent=1)
    print(f"RESULT {sum(r['ok'] for r in RES)}/{len(RES)} passed", flush=True); qapp.quit()
QTimer.singleShot(1200, _run_all)
qapp.exec()