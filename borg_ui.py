"""Borg UI (Qt): glass ring + glass panel + Borg/Coach voice modes + on-screen pointers.
Copilot key (keyhook.py -> UDP 9878 down/up):
  tap = open ring & listen / "done" -> send / talk again;  hold = walkie-talkie;  2 taps < 1.2 s = close.
Ring: hold+drag to move, double-click = show/hide text panel.
Modes: starts as BORG (general helper, can improve this app). Say "Ableton" -> COACH. Say "Borg" -> back.
Pointers: agents run `python point.py X Y "label"` (screenshot pixels) to draw an orange highlight on screen."""
import math
import json, os, re, socket, subprocess, sys, threading, time, traceback, html
import random
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE)); os.chdir(HERE)
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QPointF, QRectF
from PySide6.QtGui import QPolygonF, QColor, QPainter, QPainterPath, QFont, QKeyEvent
from PySide6.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QTextBrowser,
                               QLineEdit, QPushButton, QPlainTextEdit)
import hotkey, glass_ui
from glass_ui import Ring, Dim, Pointer, glass
import glass_ui
from acp_client import ACP, PIN
from borg_core import Recorder, STT, Speaker, cfg, save_cfg, log, CTX

CTX.mkdir(exist_ok=True)


def write_status(**kw):
    """context\\status.json: what each Borg session is doing right now (read by helpers / fresh sessions)."""
    p = CTX / "status.json"
    try:
        st = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        st = {}
    st.update(kw); st["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        p.write_text(json.dumps(st, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


USAGE_LOCAL = ""   # set by _fetch_usage: reset times already in his clock (user 12-13)


def now_tag():
    return time.strftime("Now: %A %Y-%m-%d %H:%M") + (" (usage, his clock: %s)" % USAGE_LOCAL if USAGE_LOCAL else "") + ". Answer ONLY this newest message; older messages are history"
MODES = {"borg": {"name": "Borg", "rules": "BORG_VOICE.md", "cfgkey": "borg_session", "color": "#ff9f43"},
         "coach": {"name": "Ableton", "rules": "ABLETON_MODE.md", "cfgkey": "acp_session", "color": "#ffb057"}}
STATUS = {"ready": "Ready — tap the Copilot key to talk", "listening": "Listening… tap when you're done",
          "thinking": "Thinking…", "speaking": "Borg-talking — tap to interrupt"}



BORG_VERBS = ["Borging", "Borgifying", "Borgulating", "Borgineering"]
BORG_TASK = [("quantiz", "Borgizing"), ("check", "Borg-checking"), ("verif", "Borg-checking"),
             ("edit", "Borg-editing"), ("read", "Borg-reading"), ("search", "Borg-searching"),
             ("find", "Borg-searching"), ("test", "Borg-testing"), ("demo", "Borg-demoing")]


def borg_word(action):
    """Panel status while working: a rotating Borg verb + the step, e.g. 'Borgifying: run tests'."""
    a = (action or "").strip()
    for key, word in BORG_TASK:
        if key in a.lower():
            return f"{word}: {a}"
    v = random.choice(BORG_VERBS)
    return f"{v}: {a}" if a else v + "..."



MANUAL_ACCT = [0.0]   # until when the auto 80% rule is paused after a manual switch


def pick_switch(accts, switch_at=80, min_wk=10, wk_switch=1):
    """80% rule (user 2026-12-09): accts = [(name, active, h5_left, wk_left)]. Active account used >= switch_at % of
    its 5 hours -> return the other account with the most 5-hour left, if it has > (100-switch_at)% 5-hour and > min_wk% weekly left."""
    num = lambda v: v if isinstance(v, (int, float)) else None
    act = next((a for a in accts if a[1]), None)
    if not act or num(act[2]) is None:
        return None
    week_low = num(act[3]) is not None and act[3] <= wk_switch   # weekly almost gone -> switch too (user 2026-12-09 21:36)
    if 100 - act[2] < switch_at and not week_low:
        return None
    ok = [a for a in accts if not a[1] and num(a[2]) is not None and num(a[3]) is not None
          and a[2] > 100 - switch_at and a[3] > min_wk]
    return max(ok, key=lambda a: a[2])[0] if ok else None


class Bridge(QObject):
    run = Signal(object)


class FastSay:
    """Streams <say> text into speech: first chunk after ~5 words / first comma, then sentence by sentence."""
    def __init__(self, emit):
        self.emit, self.buf, self.inside, self.pend, self.first = emit, "", False, "", True

    def feed(self, t):
        self.buf += t
        while True:
            if not self.inside:
                i = self.buf.find("<say>")
                if i < 0:
                    self.buf = self.buf[-5:]; return
                self.buf, self.inside = self.buf[i + 5:], True
            j = self.buf.find("</say>")
            if j < 0:
                keep = max(0, len(self.buf) - 6)
                self.pend += self.buf[:keep]; self.buf = self.buf[keep:]
            else:
                self.pend += self.buf[:j]; self.buf = self.buf[j + 6:]; self.inside = False
            self._flush(final=j >= 0)
            if j < 0:
                return

    def _flush(self, final):
        while True:
            if self.first:
                m = re.search(r"^(.{12,}?[,.!?;:])\s", self.pend) or re.search(r"^((?:\S+\s+){5})", self.pend)
            else:
                m = re.search(r"^(.+?[.!?])\s", self.pend)
            if not m:
                break
            self.emit(m.group(1).strip()); self.pend = self.pend[m.end():]; self.first = False
        if final and self.pend.strip():
            self.emit(self.pend.strip()); self.pend = ""; self.first = False


FRESH_RE = re.compile(r"^(\W*(please\W+)?(new (topic|conversation|chat|subject)|clear( the)?( conversation| chat)?|"
                      r"fresh start|start (fresh|over|a new (conversation|chat))|((all right|alright|ok(ay)?|yeah|so)\W+)?(you can |please )?clear( it| everything| all)?)(\W+please)?)+\W*$", re.I)   # "Clear, clear, clear." counts too


CLEAR_FILLER = set("""yeah yes yep yup ok okay alright all right so go ahead you can could would will just please now then and
 do it the this chat conversation everything clear borg bork board let's lets sure fine good great thanks thank i want to wanna we
 right away straight already whole history memory""".split())
YES_RE = re.compile(r"^\W*(yes|yeah|yep|yup|sure|ok(ay)?|do it|go ahead|of course|clear it)\b", re.I)


OPEN_UI_RE = re.compile(r"^\W*((hey|ok(ay)?|yo)\W+)?(borg\W+)?(please\W+)?((can you |could you )?(open|opening|up ?in|upon|open in|show)( me)?( up)?( the| my)? "
                        r"(ui|u\.? ?i\.?|you i|interface|chat( window)?|window|panel)|ui|u\.? ?i\.?|you i)(\W+please)?\W*$", re.I)   # 'UI' / 'open the UI' (user 2026-12-05)


# ---------- Free local commands (token saver, user 2026-12-06): the app answers these itself, 0 tokens ----------
_LP, _LS = r"^\W*((hey|ok(ay)?|yo)\W+)?(borg\W+)?(please\W+)?(can you |could you )?", r"(\W+please)?\W*$"
LOCAL_RX = [
    ("time", re.compile(_LP + r"(what('?s| is) the time( now)?|what time is it( now)?|time|quelle heure( est-il)?|il est quelle heure)" + _LS, re.I)),
    ("usage", re.compile(_LP + r"((what('?s| is) )?(my )?(usage|token usage)( left)?|how much (usage|tokens?) (do i have )?(is )?left|tokens left)" + _LS, re.I)),
    ("unmute", re.compile(_LP + r"(unmute|sound on|voice on|talk again)" + _LS, re.I)),
    ("mute", re.compile(_LP + r"(mute|be quiet|silence|voice off|tais-toi)" + _LS, re.I)),
    ("volup", re.compile(_LP + r"((turn )?(the )?(volume|sound) up|louder|volume plus|monte le son)" + _LS, re.I)),
    ("voldown", re.compile(_LP + r"((turn )?(the )?(volume|sound) down|quieter|volume moins|baisse le son)" + _LS, re.I)),
    ("volset", re.compile(_LP + r"(set )?(the )?volume( to)? (?P<n>\d{1,3})( percent| ?%)?" + _LS, re.I)),
    ("open", re.compile(_LP + r"(open|launch|start|ouvre|lance)( up)? (?P<app>[\w .+-]{2,30}?)" + _LS, re.I)),
]
# ---------- Slash / dash shortcuts (user 2026-12-06): type / or - -> legend popup; expanded before sending ----------
DEEP_TXT = "Critical thinking, DEEP version (read skills\\critical_thinking\\deep.md first, full check): "
SLASH_CMDS = [   # v2 (user 2026-12-06): (key, expansion ({} = rest of line, __x__ = done by the app), legend, free?, group, hint)
    ("stop", "__stop__", "Stop me + all parallel jobs (/pause /wait)", True, "Chat", ""),
    ("again", "__again__", "Say my last answer again", True, "Chat", ""),
    ("retry", "__retry__", "Didn't like it? New answer", False, "Chat", ""),
    ("clear", "clear", "Fresh chat, no save (/clear save = keep notes)", True, "Chat", ""),
    ("deep", DEEP_TXT + "{}", "Critical thinking, deep check", False, "Ask Borg", "\u2039topic\u203a"),
    ("r", "Research: {}", "Research / find the best X", False, "Ask Borg", "\u2039what\u203a"),
    ("doctor", "__doctor__", "Check everything runs", True, "Health", "+ problem = AI doctor"),
    ("type", "type only", "Mic off, just type", True, "Voice", ""),
    ("voice", "voice mode", "Mic back on", True, "Voice", ""),
    ("mute", "mute", "My voice off", True, "Voice", ""),
    ("unmute", "unmute", "My voice on", True, "Voice", ""),
    ("open", "open {}", "Start an app", True, "Apps", "\u2039app\u203a"),
    ("quit", "__quit__", "Close Borg completely (Copilot key starts it again)", True, "Apps", ""),
]
SLASH_ALIAS = {"ct": "deep", "think": "deep", "dr": "doctor", "doc": "doctor", "fix": "doctor", "health": "doctor",
               "redo": "retry", "repeat": "again", "say": "again", "cancel": "stop", "halt": "stop", "pause": "stop", "wait": "stop",
               "research": "r", "find": "r", "new": "clear", "start": "open", "exit": "quit", "shutdown": "quit"}
SLASH_RX = re.compile(r"^\s*[/-]([a-z]+)\b[ \t]*(.*)$", re.I | re.S)


def slash_find(k):
    k = SLASH_ALIAS.get(k or "", k)
    return next((c for c in SLASH_CMDS if c[0] == k), None)


def slash_match(q):
    """Popup filter: key prefix first, then aliases (/dr, /fix -> doctor), then a word of the legend (3+ letters)."""
    q = (q or "").lower()
    if not q:
        return list(SLASH_CMDS)
    hit = [c for c in SLASH_CMDS if c[0].startswith(q)]
    for a, k in SLASH_ALIAS.items():
        c = slash_find(k)
        if a.startswith(q) and c and c not in hit:
            hit.append(c)
    if len(q) >= 3:
        hit += [c for c in SLASH_CMDS if c not in hit and q in c[2].lower()]
    return hit


def expand_slash(t):
    """'/r best reverb' -> 'Research: best reverb'. App commands -> '__stop__ rest'. Unknown /words stay as typed."""
    m = SLASH_RX.match(t or "")
    if not m:
        return t
    k, rest = m.group(1).lower(), m.group(2).strip()
    c = slash_find(k)
    if c is None:
        return t
    if c[1].startswith("__"):
        return (c[1] + " " + rest).strip()
    if "{}" in c[1]:
        return c[1].format(rest or ("your last answer" if c[0] == "deep" else "")).strip()
    return (c[1] + " " + rest).strip()


def slash_legend():
    rows = ["| Type | Does | Cost |", "|---|---|---|"]
    rows += [f"| `/{c[0]}` | {c[2]} | {'free' if c[3] else 'tokens'} |" for c in SLASH_CMDS]
    return "**Shortcuts** (`/` or `-`, then a letter; arrows + Tab/Enter pick):\n\n" + "\n".join(rows)


APP_ALIAS = {"unreal": "unreal engine", "ue5": "unreal engine", "unreal engine 5": "unreal engine", "ableton": "ableton live",
             "obs": "obs studio", "chrome": "google chrome", "epic": "epic games launcher", "word": "word", "excel": "excel"}


def find_app(name):
    """Start-menu / desktop shortcut whose name contains the app name (shortest match wins). None -> let Borg handle it."""
    q = APP_ALIAS.get(name.lower().strip(), name.lower().strip())
    q = re.sub(r"^(the|my) ", "", q)
    if q in ("ui", "chat", "interface", "window", "panel") or len(q) < 3:
        return None
    dirs = [os.path.expandvars(r"%ProgramData%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs"),
            os.path.expandvars(r"%USERPROFILE%\Desktop"), os.path.expandvars(r"%PUBLIC%\Desktop")]
    best = None
    for d in dirs:
        try:
            for f in Path(d).rglob("*.lnk"):
                st = f.stem.lower()
                if q in st and "uninstall" not in st and (best is None or len(st) < len(best.stem)):
                    best = f
        except Exception:
            pass
    return best


def local_cmd(t):
    t = (t or "").strip()
    if len(t.split()) > 8:
        return None
    for kind, rx in LOCAL_RX:
        mm = rx.match(t)
        if mm:
            if kind == "open":
                f = find_app(mm.group("app"))
                return ("open", f) if f else None
            return (kind, mm.groupdict().get("n"))
    return None


def _vol_keys(vk, n):
    import ctypes
    for _ in range(n):
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0); ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def is_clear_cmd(t):
    """Plain clear commands ('go ahead Borg, you can clear it', 'just clear it') -> clear right away, no question."""
    if FRESH_RE.match(t.strip()):
        return True
    w = re.findall(r"[a-z']+", t.lower())
    return "clear" in w and len(w) <= 16 and all(x in CLEAR_FILLER for x in w)


CC_RE = re.compile(r"^\W*(?:switch\s+(?:to\s+)?)?(?:account|cyber\s*[cgk]h?r[oa]me?|c|see|sea)\s*-?\s*(?:number\s*)?(1|2|one|two|to|too)\W*$", re.I)


def cc_account(t):
    """'account 1/2' typed or said -> account name (user 2026-12-09: switch with no model call, even at max usage)."""
    m = CC_RE.match((t or "").strip())
    return None if not m else ("default" if m.group(1).lower() in ("1", "one") else "second")


def slang_tag(mode):
    """Dice roll per message (config slang_chance, default 0.15): may Borg use slang / Borg-words this time?"""
    if mode != "borg":
        return ""
    import random
    if random.random() < float(cfg().get("slang_chance", 0.15)):
        return " Slang roll: YES - one Borg-word or Cyberpunk word allowed if the vibe fits (never when he's stressed or something is broken). End with [[TOPIC: name]]."
    return " Slang roll: no - talk normally (greetings still get Borg wordplay). End with [[TOPIC: name]]."   # tag reminder (user 2026-12-07)


SKILL_PATHS = {"product-brainstorming": r"skills\library\knowledge-work-plugins\product-brainstorming\SKILL.md",
               "writing-plans": r"skills\library\superpowers\writing-plans\SKILL.md"}


def skill_tag(text):
    """He names a skill ('critical thinking', 'doctor', 'use the X skill') -> force-read it (user 2026-12-09).
    Phrases live in context\\skill_triggers.json (read live). Returns '' when nothing matches."""
    low = " " + (text or "").lower() + " "
    try:
        trig = json.loads((HERE / "context" / "skill_triggers.json").read_text(encoding="utf-8"))
    except Exception:
        trig = {"critical_thinking": ["critical thinking", "/deep", "/ct"]}
    hits = []
    for name, phrases in trig.items():
        if name.startswith("_") or not isinstance(phrases, list):
            continue
        if any(re.search(r"(?<![a-z])" + re.escape(ph.lower()) + r"(?![a-z])", low) for ph in phrases):
            hits.append(name)
    files = []
    for n in hits:
        files.append(SKILL_PATHS.get(n, "skills\\%s\\SKILL.md" % n))
        if n == "critical_thinking":
            files += ["skills\\critical_thinking\\deep.md", "the project's notes.md + the real code/files before any claim"]
    named = re.search(r"\b(use|using|with|run|apply|load)\b[^.?!]{0,40}\bskills?\b", low)
    if not files and not named:
        return ""
    msg = " SKILLS ASKED (mandatory): read " + (", ".join(files) if files else "the skill he names")
    if named:
        msg += "; a skill named but not listed -> find it in skills\\ or Select-String skills\\CATALOG.md, then read its SKILL.md"
    return msg + " BEFORE answering. FIRST screen line: **Read:** <files actually opened this turn>. Could not read one -> say so."


def token_text(result, usage):
    """Best-effort token count from the ACP prompt result / usage updates."""
    found = {}
    def walk(o, depth=0):
        if depth > 5:
            return
        if isinstance(o, dict):
            for k, v in o.items():
                kl = k.lower()
                if isinstance(v, (int, float)) and "token" in kl:
                    found[kl] = found.get(kl, 0) + v
                else:
                    walk(v, depth + 1)
        elif isinstance(o, list):
            for v in o:
                walk(v, depth + 1)
    walk(result); walk(usage)
    if not found:
        if result:
            log("acp result (no tokens):", json.dumps(result)[:400])
        return ""
    tot = next((v for k, v in found.items() if "total" in k), None)
    if tot is None:
        tot = sum(v for k, v in found.items() if "input" in k or "output" in k) or sum(found.values())
    return "tokens: %s" % (f"{int(tot):,}")


class FullView(QWidget):
    """Black full-screen view with a big sphere. Opens with the panel button or after N minutes without input
    (like a screensaver); any click, key or mouse movement brings you back."""
    def __init__(self, geo):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setGeometry(geo); self.setCursor(Qt.BlankCursor)
        self.ring = glass_ui.FullSwarm(self); self.ring.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.ring.setGeometry(0, 0, geo.width(), geo.height()); self.on_close = None
        self.ring.show(); self.shown_at_input = None

    def paintEvent(self, e):
        p = QPainter(self); p.fillRect(self.rect(), QColor(0, 0, 0))

    def open(self, st):
        self.ring.set_state(st); self.shown_at_input = last_input_tick()
        self.setWindowOpacity(0.0); self.show(); self.raise_(); self.activateWindow(); glass_ui.fade(self, 1, 600)

    def close_view(self):
        if self.isVisible():
            glass_ui.fade(self, 0, 450)
            if self.on_close:
                QTimer.singleShot(470, self.on_close)

    def mousePressEvent(self, e):
        self.close_view()

    def keyPressEvent(self, e):
        self.close_view()


def last_input_tick():
    import ctypes
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LII(); li.cbSize = ctypes.sizeof(LII); ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return li.dwTime


def foreground_is_fullscreen(geo):
    import ctypes, ctypes.wintypes as wt
    u = ctypes.windll.user32; h = u.GetForegroundWindow(); r = wt.RECT(); u.GetWindowRect(h, ctypes.byref(r))
    return (r.right - r.left) >= geo.width() and (r.bottom - r.top) >= geo.height()


class MiniOrb(QWidget):
    """Small living orb in the panel: silver at rest, colour-shifting + orbiting sparks while working/speaking."""
    def __init__(self, size=26):
        super().__init__(); self.setFixedSize(size, size); self.state, self.t = "ready", 0.0
        self._tm = QTimer(self); self._tm.timeout.connect(self._tick); self._tm.start(33)

    def set_state(self, st):
        self.state = st; self.update()

    def _tick(self):
        if self.isVisible() and self.state not in ("ready", "closed"):
            self.t += 0.033; self.update()

    def paintEvent(self, e):
        import math
        from PySide6.QtGui import QRadialGradient
        from PySide6.QtCore import QPointF
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setPen(Qt.NoPen)
        st, t = self.state, self.t
        if st in ("ready", "closed"):
            base = QColor("#c9ced8")
        else:
            base = QColor(glass_ui.COLORS.get(st, "#b48cff"))
            if st == "thinking":   # colour scheme drifts while thinking
                h = (base.hsvHueF() + 0.12 * math.sin(t * 0.9)) % 1.0
                base.setHsvF(h, min(1.0, base.hsvSaturationF() + 0.1), 1.0)
        w = self.width(); c = QPointF(w / 2, w / 2)
        pulse = 1.0 if st in ("ready", "closed") else 0.86 + 0.1 * math.sin(t * 4.2)
        r = (w / 2 - 3) * pulse
        halo = QRadialGradient(c, w / 2); hc = QColor(base); hc.setAlpha(70); halo.setColorAt(0.55, hc); hc.setAlpha(0); halo.setColorAt(1, hc)
        p.setBrush(halo); p.drawEllipse(c, w / 2, w / 2)
        g = QRadialGradient(c - QPointF(r * 0.35, r * 0.35), r * 1.4)
        g.setColorAt(0, base.lighter(165)); g.setColorAt(0.55, base); g.setColorAt(1, base.darker(160))
        p.setBrush(g); p.drawEllipse(c, r, r)
        if st not in ("ready", "closed"):
            for i in range(3):
                a = t * 2.6 + i * 2.094
                p.setBrush(QColor(255, 255, 255, 210)); p.drawEllipse(c + QPointF(math.cos(a) * r * 1.05, math.sin(a) * r * 1.05), 1.5, 1.5)


# small orange scrollbar (user 2026-12-05 22:17): length = how long the chat is, brighter on hover/drag
ORANGE_SB = ("QScrollBar:vertical{width:12px;background:transparent;margin:4px 1px 4px 1px}"
      "QScrollBar::handle:vertical{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,200,150,0.42),stop:1 rgba(255,159,67,0.26));"
      "border:1px solid rgba(255,215,170,0.45);border-radius:3px;min-height:30px;margin:0 2px}"
      "QScrollBar::handle:vertical:hover,QScrollBar::handle:vertical:pressed{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,205,155,0.62),stop:1 rgba(255,159,67,0.42));"
      "border-color:rgba(255,230,195,0.70);border-radius:4px;margin:0 1px}"
      "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px}"
      "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent}")  # slim see-through glass bar, rim light, grows a bit on hover (user 12-10 15:39)


class GlassText(QTextBrowser):
    """Chat view that paints the code boxes as rounded glass cards popping out of the panel (user 2026-12-03 22:03)."""
    PAD = 9          # code tables are recognised by this cell padding
    PALETTES = {     # top, bottom, rim top-left, rim bottom-right (RGBA) - config code_glass
        "ruby": ((120, 18, 32, 165), (42, 6, 12, 200), (255, 150, 150, 170), (255, 159, 67, 90)),
        "wine": ((88, 16, 40, 160), (30, 6, 16, 205), (255, 170, 200, 150), (200, 60, 90, 90)),
        "ember": ((112, 34, 14, 160), (38, 10, 6, 205), (255, 190, 120, 170), (255, 90, 40, 100)),
        "smoke_red": ((150, 40, 50, 60), (10, 0, 4, 150), (255, 170, 170, 160), (255, 80, 80, 70)),
        "smoke": ((255, 255, 255, 20), (0, 0, 0, 120), (255, 255, 255, 150), (255, 255, 255, 50)),
        "plum": ((78, 44, 104, 165), (30, 18, 48, 185), (255, 200, 255, 170), (255, 159, 67, 90))}

    def wheelEvent(self, e):
        """Mouse wheel = short smooth glide (user 22:17). Touchpad pixel scrolling stays native."""
        if not e.pixelDelta().isNull() or e.angleDelta().y() == 0:
            return super().wheelEvent(e)
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        sb = self.verticalScrollBar(); a = getattr(self, "_wan", None)
        base = self._wto if (a is not None and a.state() == QVariantAnimation.Running) else sb.value()
        step = -e.angleDelta().y() / 120.0 * max(40, sb.singleStep() * 3)
        self._wto = int(max(sb.minimum(), min(sb.maximum(), base + step)))
        if a is None:
            a = self._wan = QVariantAnimation(self); a.setDuration(170); a.setEasingCurve(QEasingCurve.OutCubic)
            def _step(v, _sb=sb):
                _sb.setValue(int(v)); _sb.actionTriggered.emit(7)   # 7 = SliderMove: panel's follow/hold logic sees HIS scroll
            a.valueChanged.connect(_step)
        a.stop(); a.setStartValue(sb.value()); a.setEndValue(self._wto); a.start(); e.accept()

    YOU_PAD, BORG_PAD = 11, 10   # chat bubbles (rework step 4): You = his cyan glass on the right, Borg = ember glass on the left
    BUBBLES = {11: ((14, 52, 70, 175), (6, 20, 30, 215), (95, 215, 255, 170), (95, 215, 255, 35)),
               10: ((70, 30, 14, 165), (24, 8, 6, 215), (255, 159, 67, 175), (255, 159, 67, 35))}

    def paintEvent(self, e):
        from PySide6.QtGui import QTextTable, QLinearGradient, QPen
        from PySide6.QtCore import QRectF
        doc = self.document(); lay = doc.documentLayout()
        dx, dy = self.horizontalScrollBar().value(), self.verticalScrollBar().value()
        vr = QRectF(self.viewport().rect())
        p = QPainter(self.viewport()); p.setRenderHint(QPainter.Antialiasing)
        for fr in doc.rootFrame().childFrames():
            if isinstance(fr, QTextTable) and round(fr.format().cellPadding()) in self.BUBBLES:
                pal = self.BUBBLES[round(fr.format().cellPadding())]
                cell = fr.cellAt(0, 0); b, last = cell.firstCursorPosition().block(), cell.lastCursorPosition().block(); r = None
                while b.isValid():      # bubble hugs the text of the message (+ a little padding)
                    br = lay.blockBoundingRect(b); r = br if r is None else r.united(br)
                    if b == last:
                        break
                    b = b.next()
                if r is None:
                    continue
                r = r.translated(-dx, -dy).adjusted(-10, -6, 10, 6); r.setRight(min(r.right(), vr.right() - 8))
                if not r.intersects(vr):
                    continue
                path = QPainterPath(); path.addRoundedRect(r, 14, 14)
                sh = QPainterPath(); sh.addRoundedRect(r.translated(0, 3), 14, 14); p.fillPath(sh, QColor(0, 0, 0, 80))
                g = QLinearGradient(r.topLeft(), r.bottomLeft()); g.setColorAt(0, QColor(*pal[0])); g.setColorAt(1, QColor(*pal[1])); p.fillPath(path, g)
                sheen = QLinearGradient(r.topLeft(), r.topLeft() + type(r.topLeft())(0, min(22.0, r.height() * 0.5)))
                sheen.setColorAt(0, QColor(255, 255, 255, 26)); sheen.setColorAt(1, QColor(255, 255, 255, 0)); p.fillPath(path, sheen)
                rim = QLinearGradient(r.topLeft(), r.bottomRight()); rim.setColorAt(0, QColor(*pal[2])); rim.setColorAt(0.45, QColor(255, 255, 255, 30)); rim.setColorAt(1, QColor(*pal[3]))
                p.setPen(QPen(rim, 1.2)); p.drawPath(path); continue
            if not isinstance(fr, QTextTable) or abs(fr.format().cellPadding() - self.PAD) > 0.01:
                continue
            f = fr.format()
            cell = fr.cellAt(0, 0); b, last = cell.firstCursorPosition().block(), cell.lastCursorPosition().block(); r = None
            while b.isValid():          # card hugs the code lines (the table frame itself is taller than its text)
                if b.text().strip():
                    br = lay.blockBoundingRect(b); r = br if r is None else r.united(br)
                if b == last:
                    break
                b = b.next()
            if r is None:
                continue
            r = r.translated(-dx, -dy).adjusted(-11, -5, 0, 5); r.setRight(vr.right() - 12)
            if not r.intersects(vr):
                continue
            path = QPainterPath(); path.addRoundedRect(r, 11, 11)
            sh = QPainterPath(); sh.addRoundedRect(r.translated(0, 3), 11, 11); p.fillPath(sh, QColor(0, 0, 0, 70))   # soft lift
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            pal = self.PALETTES.get(cfg().get("code_glass", "ruby"), self.PALETTES["ruby"])
            g.setColorAt(0, QColor(*pal[0])); g.setColorAt(1, QColor(*pal[1])); p.fillPath(path, g)   # glass colour (config code_glass)
            sheen = QLinearGradient(r.topLeft(), r.topLeft() + type(r.topLeft())(0, min(26.0, r.height() * 0.5)))
            sheen.setColorAt(0, QColor(255, 255, 255, 34)); sheen.setColorAt(1, QColor(255, 255, 255, 0)); p.fillPath(path, sheen)
            rim = QLinearGradient(r.topLeft(), r.bottomRight())
            rim.setColorAt(0, QColor(*pal[2])); rim.setColorAt(0.4, QColor(255, 255, 255, 40)); rim.setColorAt(1, QColor(*pal[3]))
            p.setPen(QPen(rim, 1.2)); p.drawPath(path)
        p.end()
        super().paintEvent(e)


SUGGEST_RX = re.compile(r"\[\[SUGGEST:\s*(.*?)\]\]", re.S)
STEP_RX = re.compile(r"\[\[STEP:\s*(.*?)\]\]", re.S)          # job steps list (user 12-11 02:29): [[STEP: title | what I do]]
DONE_RX = re.compile(r"\[\[DONE:\s*(\d+)\s*\]\]")             # [[DONE: n]] = step n finished -> orange


def parse_steps(t):
    done = {int(n) for n in DONE_RX.findall(t or "")}
    out = []
    for i, raw in enumerate(STEP_RX.findall(t or ""), 1):
        title, _, detail = raw.partition("|")
        out.append({"title": title.strip(), "detail": detail.strip(), "done": i in done})
    return out


STEPS_SINCE = [time.time()]   # turn start (app start: ignore the last run's file, user 12-11); an older context\\steps.json = last job's list


def file_steps():
    """context\\steps.json [{"t": title, "d": detail, "s": "done"|"fail"|""}], written by Borg's commands (user 12-11):
    reply text before a tool never reaches the app, a file does."""
    f = CTX / "steps.json"
    try:
        if f.stat().st_mtime < STEPS_SINCE[0]:
            return []
        return [{"title": str(x.get("t", "")), "detail": str(x.get("d", "")), "done": x.get("s") == "done",
                 "fail": x.get("s") == "fail"} for x in json.loads(f.read_text(encoding="utf-8-sig"))]
    except Exception:
        return []
CFG_FILE = Path(__file__).with_name("config.json")


def live_css(name, default):
    """Style override from config.json ui_style.<name>; bad/unsafe value -> default (user 2026-12-06)."""
    try:
        v = (cfg().get("ui_style") or {}).get(name)
        if isinstance(v, str) and 0 < len(v) < 400 and "url(" not in v.lower() and "{" not in v:
            return v
    except Exception:
        pass
    return default


TOPIC_RX = re.compile(r"\[\[TOPIC:\s*([^\]]*?)\s*\]\]")
SAVE_RX = re.compile(r"\[\[SAVE:\s*([^\]]*?)\s*\]\]")
ASK_RX = re.compile(r"\[\[ASK\]\](.*?)\[\[/ASK\]\]", re.S)   # question card (ask_card.py, user 2026-12-10)   # live save of important things, free (user 2026-12-07)


def save_tags(reply):
    """[[SAVE: line]] in a reply -> one dated line in context/memory/log.md (no model call)."""
    xs = [x.strip() for x in SAVE_RX.findall(reply or "") if x.strip()]
    if xs:
        d = CTX / "memory"; d.mkdir(parents=True, exist_ok=True)
        with open(d / "log.md", "a", encoding="utf-8") as f:
            for x in xs:
                f.write(f"- {time.strftime('%Y-%m-%d %H:%M')} {x}\n")
    return len(xs)
TOPICS_FILE = CTX / "projects" / "topics.json"


def norm_topic(t):
    """B43 (2026-12-07): 'borg_app', 'Borg-App', 'borg  app' -> 'borg app' (tags and topics.json keys compared the same way)."""
    return re.sub(r"[_\-\s]+", " ", (t or "").strip().lower()).strip()


def topic_map():
    """User 2026-12-06: topic tag -> library folder (context/projects/...). Aliases in topics.json (e.g. school, class -> School)."""
    try:
        return {norm_topic(k): v for k, v in json.load(open(TOPICS_FILE, encoding="utf-8-sig")).items() if not k.startswith("_")}
    except Exception:
        return {}


def topic_folder(topic):
    return CTX / "projects" / topic_map().get(norm_topic(topic), "General")


def log_topic_chat(topic, user, reply):
    """Every exchange is also filed under its topic: <project folder>/chats/<topic>.md (findable in the Library)."""
    try:
        d = topic_folder(topic) / "chats"; d.mkdir(parents=True, exist_ok=True)
        fn = re.sub(r"[^\w\- ]+", "_", topic.strip().lower())[:40] or "general"
        with open(d / f"{fn}.md", "a", encoding="utf-8") as f:
            f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n**User:** {user}\n\n**Borg:** {reply}\n")
    except Exception:
        log("topic log failed", traceback.format_exc())
TOPIC_CHECK_LOG = CTX / "topic_check.log"


def check_topic(tag, user_text):
    """User 2026-12-07: free local checker (no AI, 0 tokens) - is Borg's [[TOPIC:]] tag missing, unknown or clearly wrong?
    Scores only HIS message against topics.json '_keywords' (Borg's reply mentions many topics). Returns a warning or None;
    every check is written to context/topic_check.log so he can see how often Borg slips."""
    try:
        raw = json.load(open(TOPICS_FILE, encoding="utf-8-sig")); kw = raw.get("_keywords", {})
    except Exception:
        raw, kw = {}, {}
    tm = topic_map(); warn = None
    words = re.findall(r"[a-z0-9]+", (user_text or "").lower())
    scores = {fo: sum(words.count(w) for w in ws) for fo, ws in kw.items()}
    best = max(scores, key=scores.get) if scores else None
    if not tag:
        warn = "no topic tag"
    elif tag not in tm:
        warn = f"unknown topic '{tag}'"
    elif best and scores[best] >= 2 and scores.get(tm[tag], 0) == 0 and best != tm[tag]:
        warn = f"topic '{tag}'? looks like {best}"
    try:
        with open(TOPIC_CHECK_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M')} | tag={tag} | {'WARN: ' + warn if warn else 'ok'} | "
                     f"scores={ {k: v for k, v in scores.items() if v} } | {(user_text or '')[:80]!r}\n")
    except Exception:
        pass
    return warn


TOPIC_GATE_LOG = CTX / "topic_gate.log"
GATE_SKIP = {"these", "borg", "tokens", "general", "board"}     # too common / wake word -> never a gate word
WEAK_SKIP = {"music", "class", "school", "game", "app", "unreal"}  # fine after 'work on X', too common alone -> no question
GATE_PHRASE = (r"(?:work(?:ing)? on|switch(?:ing)? to|go(?:ing)? (?:back )?to|back to|move to|change to|talk(?:ing)? about|"
               r"let'?s (?:do|talk about|work on|go to|go back to)|open|continue(?: with| on)?|maybe|actually|now|"
               r"travailler sur|bosser sur|passons à|on passe à|revenons à|parlons de|peut-être)")
GOBACK_RE = re.compile(r"^\W*(go back|go back to the (old|previous|last) (chat|topic)|wrong topic|previous (chat|topic)|undo (the )?switch)\W*$", re.I)
NO_SW_RE = re.compile(r"^\W*(no|nope|non|stay|keep (it|this)|don'?t)\b", re.I)


def gate_log(line):
    try:
        with open(TOPIC_GATE_LOG, "a", encoding="utf-8") as fh:
            fh.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} | {line}\n")
    except Exception:
        pass


def topic_gate(text, cur):
    """User 2026-12-07: free check (no AI, 0 tokens) BEFORE answering, so a new topic is answered in its own fresh chat.
    'work on / switch to / maybe / actually ... <topic>' -> ('switch', tag, word); a topic name alone -> ('ask', tag, word);
    same topic or nothing -> None. Extra spellings: topics.json '_gate_aliases' {word: tag}. Every decision -> topic_gate.log."""
    tm = topic_map(); cur = norm_topic(cur) or None
    if not cur or cur not in tm:
        return None
    try:
        extra = json.load(open(TOPICS_FILE, encoding="utf-8-sig")).get("_gate_aliases", {})
    except Exception:
        extra = {}
    canon = {}
    for k, v in tm.items():
        if k not in GATE_SKIP:
            canon.setdefault(v, k)
    al = {k: k for k in tm if k not in GATE_SKIP}
    al.update({k.lower(): v.lower() for k, v in extra.items() if v.lower() in tm})
    low = " " + re.sub(r"[^\w' ]+", " ", (text or "").lower()) + " "
    cf = tm[cur]
    best = None
    for w in sorted(al, key=len, reverse=True):
        f = tm.get(al[w])
        if not f or f == cf or f.startswith(cf + "/") or cf.startswith(f + "/"):
            continue
        tag = canon.get(f, al[w])
        if re.search(r"\b" + GATE_PHRASE + r"\s+(?:(?:my|the|our|on|with|la|le|ma|mon)\s+){0,2}" + re.escape(w) + r"\b", low):
            return ("switch", tag, w)
        if best is None and w not in WEAK_SKIP and re.search(r"\b" + re.escape(w) + r"\b", low):
            best = ("ask", tag, w)
    return best


SUGGEST_FILE = CTX / "suggestions.json"


def split_suggest(t):
    """Borg ends an answer with [[SUGGEST: next step]] (BORG_VOICE.md): remove it from the shown text (also a half-written
    tag while streaming) and return (text, suggestion or None)."""
    sug = [s.strip() for s in SUGGEST_RX.findall(t or "") if s.strip()]
    t = ASK_RX.sub("", t or "")
    if "[[ASK]]" in t:          # card JSON still streaming: hide it
        t = t[:t.index("[[ASK]]")]
    t = DONE_RX.sub("", STEP_RX.sub("", SAVE_RX.sub("", TOPIC_RX.sub("", SUGGEST_RX.sub("", t or ""))))).rstrip()
    k = t.rfind("[[")
    if k >= 0 and "]]" not in t[k:] and ("[[SUGGEST:".startswith(t[k:k + 10]) or "[[TOPIC:".startswith(t[k:k + 8])
                                          or "[[SAVE:".startswith(t[k:k + 7]) or "[[ASK]]".startswith(t[k:k + 7])
                                          or "[[STEP:".startswith(t[k:k + 7]) or "[[DONE:".startswith(t[k:k + 7])):
        t = t[:k]
    elif t.endswith("["):
        t = t[:-1]
    return t.rstrip(), (sug[-1][:90] if sug else None)


class StepsPane(QWidget):
    """Job steps on the left of the chat (user 12-11): only 'Step 1, 2, 3', grey = to do, orange = done, failed = orange
    line through; click one = it widens and shows that step's title + detail; click again = back to the small list."""
    W, WIDE, TOP = 76, 150, 22   # TOP = arrow tab row (hide/show, user 12-11)

    def __init__(self, panel):
        super().__init__(panel); self.steps, self.sel, self._rows = [], None, []; self.setCursor(Qt.PointingHandCursor)
        self.hid = bool(cfg().get("steps_hidden", False))

    def wnow(self):
        return 18 if self.hid else self.WIDE if self.sel is not None else self.W

    def _txt(self, s_):
        return ((s_["title"], QFont("Segoe UI", 8.5, QFont.Bold), "#e6e9ef"), (s_["detail"], QFont("Segoe UI", 8.5), "#cdd3dc"))

    def hnow(self):
        from PySide6.QtGui import QFontMetrics
        if self.hid:
            return self.TOP + 2
        h = self.TOP
        for i in ([self.sel] if self.sel is not None else range(len(self.steps))):
            h += 30
            if self.sel is not None:
                h += sum(QFontMetrics(fn).boundingRect(0, 0, self.WIDE - 24, 2000, Qt.AlignLeft | Qt.TextWordWrap, t).height() + 6
                         for t, fn, _ in self._txt(self.steps[i]) if t)
        return h + 4

    def set(self, st):
        if self.sel is not None and self.sel >= len(st):
            self.sel = None
        self.steps = st; self.update(); self.parent()._place_steps()

    def mousePressEvent(self, e):
        y = e.position().y()
        if y < self.TOP:
            self.hid = not self.hid; self.sel = None; save_cfg(steps_hidden=self.hid); self.parent()._place_steps(True); self.update(); return
        self.sel = None if self.sel is not None else next((i for i, (a, b) in enumerate(self._rows) if a <= y < b), None)
        self.parent()._place_steps(True); self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)
        p.fillPath(path, QColor(16, 18, 24, 150))
        p.setFont(QFont("Segoe UI", 10, QFont.Bold)); p.setPen(QColor("#8a909c"))
        p.drawText(QRectF(self.width() - 17, 1, 15, self.TOP - 2), Qt.AlignCenter, "\u203a" if self.hid else "\u2039")
        if self.hid:
            return
        w = self.width() - 24; y = self.TOP; rows = []; flags = Qt.AlignLeft | Qt.TextWordWrap; big = QFont("Segoe UI", 11, QFont.Bold)
        for i in ([self.sel] if self.sel is not None else range(len(self.steps))):
            s_ = self.steps[i]; y0 = y; p.setFont(big); p.setPen(QColor("#ff9f43") if s_["done"] else QColor("#5a5f6b"))
            if s_.get("fail"):
                f2 = QFont(big); f2.setStrikeOut(True); p.setFont(f2); p.setPen(QColor("#ff9f43"))
            p.drawText(QRectF(10, y, self.width() - 12, 22), Qt.AlignLeft, f"Step {i + 1}"); y += 26
            if self.sel is not None:
                for txt, fn, col in self._txt(s_):
                    if txt:
                        p.setFont(fn); p.setPen(QColor(col)); r = p.boundingRect(QRectF(12, y, w, 2000), flags, txt); p.drawText(r, flags, txt); y = r.bottom() + 6
            rows.append((y0, y)); y += 4
        self._rows = rows


class ChatBox(QPlainTextEdit):
    """Chat bar that wraps onto new lines and grows (1 -> 6 lines, then scrolls). Enter = send, Shift+Enter = new line."""
    returnPressed = Signal()

    def __init__(self):
        super().__init__()
        self.setTabChangesFocus(True); self.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff); self.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        self.document().setDocumentMargin(1)
        self.textChanged.connect(self._fit); self._lines = (1, 6)
        QTimer.singleShot(0, self._fit)
        # rotating suggestions instead of a fixed placeholder (user 2026-12-05): fade every ~4 s, Tab = take it
        self._sugs, self._si, self._sug, self._salpha, self._pinned, self._smt, self._san = [], 0, "", 1.0, None, None, None
        self._load_sugs(); self._sug = self._sugs[self._si] if self._sugs else ""
        self._st = QTimer(self); self._st.timeout.connect(self._next_sug); self._st.start(int(cfg().get("suggest_seconds", 4) * 1000))
        self._pop = None; self.textChanged.connect(self._slash_upd)   # slash legend popup (user 2026-12-06)

    def _slash_items(self):
        """Typing '/x': flat best-match list. Just '/': 'Most used' (3+ uses) then groups. str = header, tuple = command."""
        m = re.match(r"^\s*[/-]([a-z]*)$", self.toPlainText(), re.I)
        if not m:
            return []
        q = m.group(1).lower(); hits = slash_match(q)
        if q or not hits:
            return hits
        use = cfg().get("slash_use") or {}
        top = sorted((c for c in hits if use.get(c[0], 0) >= 3), key=lambda c: -use.get(c[0], 0))[:3]
        out, grp = (["Most used"] + top) if top else [], None
        for c in hits:
            if c in top:
                continue
            if c[4] != grp:
                grp = c[4]; out.append(grp)
            out.append(c)
        return out

    def _slash_upd(self):
        from PySide6.QtWidgets import QListWidget, QListWidgetItem
        items = self._slash_items()
        if not items:
            if self._pop is not None:
                self._pop.hide()
            return
        top = self.window()
        if self._pop is None:
            self._pop = QListWidget(top); self._pop.setFocusPolicy(Qt.NoFocus)
            self._pop.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            self._pop.setStyleSheet("QListWidget{background:rgba(16,20,28,240);border:1px solid rgba(255,159,67,140);"
                                    "border-radius:10px;padding:4px;outline:0}QListWidget::item{padding:0;border:0}"
                                    "QListWidget::item:selected{background:rgba(255,159,67,70);border-radius:5px}")
            self._pop.itemClicked.connect(lambda it: self._slash_pick(False, it))
        p = self._pop; p.clear(); first, hs = None, 0
        rows = list(items) + ["__foot__"]
        for it_ in rows:
            li = QListWidgetItem(p)
            if isinstance(it_, str):
                li.setFlags(Qt.NoItemFlags)
                if it_ == "__foot__":
                    txt = ("<span style='color:#7bd88f'>\u25cf</span> free &nbsp; <span style='color:#ff9f43'>\u25cf</span> uses tokens"
                           " &nbsp;\u00b7&nbsp; \u2191\u2193 Tab Enter \u00b7 Esc")
                    lb = QLabel(f"<span style='color:#6f7a8a;font-size:10px'>{txt}</span>"); lb.setContentsMargins(8, 5, 8, 2)
                else:
                    lb = QLabel(f"<span style='color:#8a96a8;font-size:10px;letter-spacing:1px'><b>{html.escape(it_.upper())}</b></span>")
                    lb.setContentsMargins(8, 6, 8, 1)
            else:
                k, _e, d, f, _g, hint = it_
                li.setData(Qt.UserRole, k)
                h = f" <span style='color:#6f7a8a'>{html.escape(hint)}</span>" if hint else ""
                lb = QLabel(f"<span style='color:{'#7bd88f' if f else '#ff9f43'}'>\u25cf</span>&nbsp; <b style='color:#ffffff'>/{k}</b>{h}"
                            f"&nbsp;&nbsp;<span style='color:#aab4c3'>{html.escape(d)}</span>")
                lb.setContentsMargins(8, 3, 8, 3)
                if first is None:
                    first = p.row(li)
            lb.setStyleSheet("background:transparent;color:#e8eef8;font-size:12px")
            lb.setAttribute(Qt.WA_TransparentForMouseEvents)
            li.setSizeHint(lb.sizeHint()); p.setItemWidget(li, lb); hs += lb.sizeHint().height()
        p.setCurrentRow(first or 0)
        w = max(300, min(top.width() - 8, self.width()))
        h = min(hs + 16, int(top.height() * 0.65))
        tl = self.mapTo(top, self.rect().topLeft())
        y = tl.y() - h - 4
        if y < 0:
            y = tl.y() + self.height() + 4
        p.setGeometry(max(4, min(tl.x(), top.width() - w - 4)), y, w, h); p.show(); p.raise_()

    def _slash_move(self, d):
        p = self._pop; n = p.count(); r = p.currentRow()
        for _ in range(n):
            r = (r + d) % max(1, n)
            if p.item(r).data(Qt.UserRole):
                p.setCurrentRow(r); return

    def _slash_pick(self, send, it=None):
        p = self._pop
        li = it if it is not None else (p.currentItem() if p is not None else None)
        c = slash_find(li.data(Qt.UserRole)) if li is not None and li.data(Qt.UserRole) else None
        if c is None:
            return False
        k, e = c[0], c[1]; p.hide()
        if "{}" in e and (not send or k != "deep"):
            self.setText(f"/{k} ")          # needs a word after it (/open ableton), so don't send yet
        else:
            self.setText(f"/{k}")
            if send:
                self.returnPressed.emit()
        self.setFocus(); return True

    def _load_sugs(self):
        try:
            mt = SUGGEST_FILE.stat().st_mtime
            if mt == self._smt:
                return
            self._smt = mt; d = json.loads(SUGGEST_FILE.read_text(encoding="utf-8-sig"))
            self._sugs = [str(s).strip()[:90] for s in (d if isinstance(d, list) else d.get("suggestions", [])) if str(s).strip()]
            self._si = random.randrange(len(self._sugs)) if self._sugs else 0
        except (OSError, ValueError, AttributeError):
            pass

    def current_suggestion(self):
        return self._pinned or self._sug

    def suggest_next(self, s):
        """Borg's next-step suggestion: shown right away and kept until he sends something (None = back to rotating)."""
        self._pinned = s or None
        if s:
            self._fade_to(s)

    def unpin(self):
        self._pinned = None

    def _next_sug(self):
        if self._pinned or self.toPlainText() or not self.isVisible() or self._san is not None:
            return            # nothing to animate (CPU): typing, pinned suggestion or hidden
        self._load_sugs()
        if len(self._sugs) > 1:
            self._si = (self._si + 1) % len(self._sugs); self._fade_to(self._sugs[self._si])

    def _fade_to(self, text):
        from PySide6.QtCore import QVariantAnimation
        if self._san is not None:
            self._san.stop()
        if self.toPlainText() or not self.isVisible():
            self._sug = text if not self._pinned else self._sug; self._salpha = 1.0; return
        an = self._san = QVariantAnimation(self); an.setDuration(900); an.setStartValue(0.0); an.setEndValue(1.0)
        def step(v, text=text):
            if v >= 0.5 and self._sug != text:
                self._sug = text
            self._salpha = abs(1.0 - 2.0 * v) ** 1.6 if v < 0.5 else (2.0 * v - 1.0) ** 0.8; self.viewport().update()
        def fin():
            self._san = None; self._salpha = 1.0; self._sug = text; self.viewport().update()
        an.valueChanged.connect(step); an.finished.connect(fin); an.start()

    def _take_suggestion(self):
        s = self.current_suggestion()
        if s and not self.toPlainText():
            self.setText(s); self._pinned = None; log("suggestion taken:", s); return True
        return False

    def event(self, e):
        from PySide6.QtCore import QEvent
        if e.type() == QEvent.KeyPress and self._pop is not None and self._pop.isVisible():
            k, p = e.key(), self._pop
            if k in (Qt.Key_Down, Qt.Key_Up):
                self._slash_move(1 if k == Qt.Key_Down else -1); e.accept(); return True
            if k in (Qt.Key_Tab, Qt.Key_Return, Qt.Key_Enter):
                if self._slash_pick(k != Qt.Key_Tab):
                    e.accept(); return True
            if k == Qt.Key_Escape:
                p.hide(); e.accept(); return True
        if e.type() == QEvent.KeyPress and e.key() == Qt.Key_Tab and not (e.modifiers() & (Qt.ShiftModifier | Qt.ControlModifier | Qt.AltModifier)):
            if self._take_suggestion():
                e.accept(); return True
        return super().event(e)

    def paintEvent(self, e):
        super().paintEvent(e)
        s = self.current_suggestion() if not self.toPlainText() else ""
        if not s:
            return
        from PySide6.QtGui import QFontMetrics
        p = QPainter(self.viewport()); p.setRenderHint(QPainter.TextAntialiasing)
        r = self.cursorRect(); fm = QFontMetrics(self.font()); a = max(0.0, min(1.0, self._salpha))
        hint = "Tab"; hf = QFont(self.font()); hf.setPointSizeF(max(6.5, self.font().pointSizeF() * 0.78)); hm = QFontMetrics(hf)
        full = self.viewport().width() - r.left() - 6; hw = hm.horizontalAdvance(hint) + 18
        show_hint = fm.horizontalAdvance(s) + hw <= full          # narrow box: the words matter more than the 'Tab' chip
        txt = fm.elidedText(s, Qt.ElideRight, max(20, full - (hw if show_hint else 0)))
        y = r.top() + (r.height() + fm.ascent() - fm.descent()) / 2
        c = QColor(255, 255, 255, int(120 * a)); p.setPen(c); p.setFont(self.font()); p.drawText(QPointF(r.left() + 1, y), txt)
        x = r.left() + 1 + fm.horizontalAdvance(txt) + 9
        if show_hint:
            hr = QRectF(x - 4, r.center().y() - hm.height() / 2 - 1, hm.horizontalAdvance(hint) + 8, hm.height() + 2)
            p.setPen(QColor(255, 159, 67, int(110 * a))); p.setBrush(Qt.NoBrush); p.drawRoundedRect(hr, 4, 4)
            p.setFont(hf); p.setPen(QColor(255, 196, 138, int(170 * a))); p.drawText(hr, Qt.AlignCenter, hint)
        p.end()

    def text(self):
        return self.toPlainText()

    def setText(self, t):
        self.setPlainText(t); self.moveCursor(self.textCursor().MoveOperation.End)

    def keyPressEvent(self, e):
        g = getattr(self, "ask_get", None)          # question card open: arrows / empty-box Enter drive it (user 2026-12-11)
        c = g() if g else None
        if c is not None and c.route_key(e, self.toPlainText()):
            return
        if e.key() in (Qt.Key_Return, Qt.Key_Enter) and not (e.modifiers() & Qt.ShiftModifier):
            self.returnPressed.emit(); return
        super().keyPressEvent(e)

    def canInsertFromMimeData(self, md):     # B25: files (Explorer copy) / screenshots can be pasted too
        return md.hasUrls() or md.hasImage() or super().canInsertFromMimeData(md)

    def insertFromMimeData(self, md):        # B25: pasted files / pictures become file cards; text pastes as text
        cb = getattr(self, "on_paste_files", None)
        if cb is not None and cb(md):
            return
        super().insertFromMimeData(md)

    def set_inner(self, w, size=None):
        """A small button INSIDE the box on its right side (dictation, user 2026-12-05); text never runs under it."""
        self._inner = w; w.setParent(self)
        if size:
            w.setFixedSize(size, size)
        self.setViewportMargins(0, 0, w.width() + 2, 0); self._place_inner(); w.show()

    def _place_inner(self):
        w = getattr(self, "_inner", None)
        if w is None:
            return
        one = self.fontMetrics().lineSpacing() + 2 * self.frameWidth() + int(self.document().documentMargin() * 2) + 16
        y = self.height() - w.height() - max(2, (min(one, self.height()) - w.height()) // 2)   # stays at the bottom-right when the box grows
        w.move(self.width() - w.width() - 6, max(2, y))

    def resizeEvent(self, e):
        super().resizeEvent(e); self._place_inner(); QTimer.singleShot(0, self._fit)

    BOX_CSS = ("QPlainTextEdit{{background:rgba(255,255,255,{bg:.3f});border:1px solid rgba(255,255,255,{bd:.3f});"
               "border-radius:12px;padding:7px 10px;color:white;font:10pt 'Segoe UI'}}"
               + ORANGE_SB.replace("{", "{{").replace("}", "}}"))

    def hover_setup(self):
        glass_ui.smooth_scrollbar(self.verticalScrollBar())
        """Cursor close to / on the box (user 2026-12-05 12:58): it brightens gradually, the light sits where the cursor is
        (middle = whole box, left = more on the left...). Halo drawn by the panel; layout never moves."""
        self._hq = None; self.hov = glass_ui.HoverAnim(self, on_change=self._hover_step)
        self.prox = 0.0; self.on_prox = self._hover_step; glass_ui.prox_register(self); self._hover_step(0.0)

    def _hover_step(self, h):
        h = max(self.hov.h if hasattr(self, "hov") else 0.0, getattr(self, "prox", 0.0))
        q = round(h * 8)
        if q != self._hq:
            self._hq = q; k = q / 8.0
            self.setStyleSheet(self.BOX_CSS.format(bg=0.08 + 0.05 * k, bd=0.18 + 0.24 * k))
        pw = self.window()
        if pw is not None and pw is not self:      # repaint only around the box (cheap at 60 fps)
            from PySide6.QtCore import QPoint as _QP, QRect as _QR
            tl = self.mapTo(pw, _QP(0, 0)); pw.update(_QR(tl.x() - 8, tl.y() - 8, self.width() + 16, self.height() + 16))

    def enterEvent(self, e):
        if hasattr(self, "hov"):
            self.hov.to(1.0)
        super().enterEvent(e)

    def leaveEvent(self, e):
        if hasattr(self, "hov"):
            self.hov.to(0.0)
        super().leaveEvent(e)

    def _fit(self):
        fm = self.fontMetrics(); lh = fm.lineSpacing()
        doc = self.document(); lines = 0
        b = doc.begin()
        while b.isValid():
            lines += max(1, b.layout().lineCount()); b = b.next()
        lo, hi = self._lines
        m = self.contentsMargins(); vm = self.viewportMargins()
        pad = m.top() + m.bottom() + vm.top() + vm.bottom() + int(doc.documentMargin() * 2) + 2
        self.setFixedHeight(min(hi, max(lo, lines)) * lh + pad)


class GlyphButton(glass_ui.GlassButton):
    """Round smoky-glass button with a hand-drawn icon (no emoji / cartoon) - the shared glass_ui.GlassButton look:
    panel-like glass, light rim, silver glyph, orange when on; hover grows ~8% + brightens (140 ms, painted, no relayout)."""
    def __init__(self, icon, tip, fn, size=34):
        super().__init__(tip, fn, size)
        self.icon, self.spin = icon, 0.0
        self._t = QTimer(self)      # kept for the idle self-test (never runs: hover is a QVariantAnimation now)

    def set_icon(self, ic):
        if ic != self.icon:
            self.icon = ic; self.update()

    def paint_glyph(self, p, c, s, col):
        from PySide6.QtGui import QPen, QRadialGradient, QFont
        from PySide6.QtCore import QRectF
        flat = getattr(self, "flat", False)
        if flat:
            s *= 34.0 / 24.0 * 0.82     # small button inside the chat box: glyph fills it like before
        pen = QPen(col, max(1.3, 1.6 * s), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush)
        X, Y = c.x(), c.y(); ic = self.icon
        from PySide6.QtCore import QRectF
        if ic == "mic":
            p.drawRoundedRect(QRectF(X - 3.6 * s, Y - 10 * s, 7.2 * s, 12.5 * s), 3.6 * s, 3.6 * s)
            p.drawArc(QRectF(X - 7 * s, Y - 7.5 * s, 14 * s, 12.5 * s), 180 * 16, 180 * 16)
            p.drawLine(QPointF(X, Y + 5 * s), QPointF(X, Y + 8.5 * s)); p.drawLine(QPointF(X - 4 * s, Y + 8.5 * s), QPointF(X + 4 * s, Y + 8.5 * s))
        elif ic == "keyboard":   # type-only mode: simple keyboard
            p.drawRoundedRect(QRectF(X - 9.5 * s, Y - 6 * s, 19 * s, 12 * s), 2.2 * s, 2.2 * s)
            p.setPen(Qt.NoPen); p.setBrush(col)
            for ry in (-2.6, 0.6):
                for kx in range(5):
                    p.drawRoundedRect(QRectF(X + (-7 + kx * 3.1) * s, Y + ry * s, 1.8 * s, 1.6 * s), 0.4 * s, 0.4 * s)
            p.drawRoundedRect(QRectF(X - 4.5 * s, Y + 3.4 * s, 9 * s, 1.5 * s), 0.6 * s, 0.6 * s)
        elif ic == "stop":
            p.setBrush(col); p.drawRoundedRect(QRectF(X - 5.5 * s, Y - 5.5 * s, 11 * s, 11 * s), 2.5 * s, 2.5 * s)
        elif ic in ("speaker", "mute"):
            ox = X - 3 * s; pts = [(-6, -3), (-2.5, -3), (2, -7.5), (2, 7.5), (-2.5, 3), (-6, 3)]
            path = QPainterPath(); path.moveTo(ox + pts[0][0] * s, Y + pts[0][1] * s)
            for a_, b_ in pts[1:]:
                path.lineTo(ox + a_ * s, Y + b_ * s)
            path.closeSubpath(); p.drawPath(path)
            if ic == "speaker":
                for rr in (4.5, 8.0):
                    p.drawArc(QRectF(ox + 2 * s - rr * s, Y - rr * s, 2 * rr * s, 2 * rr * s), -45 * 16, 90 * 16)
            else:
                p.drawLine(QPointF(ox + 5.5 * s, Y - 3.5 * s), QPointF(ox + 12 * s, Y + 3.5 * s))
                p.drawLine(QPointF(ox + 5.5 * s, Y + 3.5 * s), QPointF(ox + 12 * s, Y - 3.5 * s))
        elif ic == "send":
            path = QPainterPath(); path.moveTo(X - 6 * s, Y - 7 * s); path.lineTo(X + 8 * s, Y); path.lineTo(X - 6 * s, Y + 7 * s)
            path.lineTo(X - 2.5 * s, Y); path.closeSubpath(); p.setBrush(col); p.drawPath(path)
        elif ic == "expand":
            for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
                p.drawLine(QPointF(X + sx * 7 * s, Y + sy * 7 * s), QPointF(X + sx * 3 * s, Y + sy * 7 * s))
                p.drawLine(QPointF(X + sx * 7 * s, Y + sy * 7 * s), QPointF(X + sx * 7 * s, Y + sy * 3 * s))
        elif ic == "dictate":    # dictation: mic + text lines (words typed into the box)
            p.drawRoundedRect(QRectF(X - 6.5 * s, Y - 7 * s, 5 * s, 8.5 * s), 2.5 * s, 2.5 * s)
            p.drawArc(QRectF(X - 8.5 * s, Y - 5 * s, 9 * s, 8.5 * s), 180 * 16, 180 * 16)
            p.drawLine(QPointF(X - 4 * s, Y + 3.5 * s), QPointF(X - 4 * s, Y + 6 * s))
            for j in range(3):
                p.drawLine(QPointF(X + 2.5 * s, Y - 4 * s + j * 3.6 * s), QPointF(X + (8 - 1.8 * j) * s, Y - 4 * s + j * 3.6 * s))
        elif ic == "plus":       # add documents (user 2026-12-05: right next to </>)
            p.drawLine(QPointF(X - 6.5 * s, Y), QPointF(X + 6.5 * s, Y)); p.drawLine(QPointF(X, Y - 6.5 * s), QPointF(X, Y + 6.5 * s))
        elif ic == "refresh":   # restart the app (user 2026-12-05 23:02): open circle + arrow head
            import math as _m
            p.drawArc(QRectF(X - 6.5 * s, Y - 6.5 * s, 13 * s, 13 * s), 60 * 16, 290 * 16)
            ex, ey = X + 6.5 * s * _m.cos(_m.radians(60)), Y - 6.5 * s * _m.sin(_m.radians(60))
            path = QPainterPath(); path.moveTo(ex + 3.2 * s, ey - 1.2 * s); path.lineTo(ex - 1.0 * s, ey - 3.4 * s); path.lineTo(ex - 0.2 * s, ey + 1.6 * s)
            path.closeSubpath(); p.setBrush(col); p.drawPath(path)
        elif ic == "power":     # quit the whole app (user 2026-12-07): open ring + bar
            p.drawArc(QRectF(X - 6.5 * s, Y - 5.5 * s, 13 * s, 13 * s), 120 * 16, 300 * 16)
            p.drawLine(QPointF(X, Y - 8 * s), QPointF(X, Y - 0.5 * s))
        elif ic == "close":
            p.drawLine(QPointF(X - 5 * s, Y - 5 * s), QPointF(X + 5 * s, Y + 5 * s)); p.drawLine(QPointF(X - 5 * s, Y + 5 * s), QPointF(X + 5 * s, Y - 5 * s))
        elif ic == "code":
            f = QFont("Consolas"); f.setBold(True); f.setPointSizeF(8.5 * s); p.setFont(f)
            p.drawText(QRectF(X - 20 * s, Y - 12 * s, 40 * s, 24 * s), Qt.AlignCenter, "</>")
        elif ic == "shard":   # Shards (user 2026-12-05): two crystal shards
            for ox, oy, k in ((-2.5, 1.0, 1.0), (4.5, 3.0, 0.62)):
                path = QPainterPath(); pts = [(0, -10), (4.5, -3), (2, 8), (-3.5, 3)]
                path.moveTo(X + (ox + pts[0][0] * k) * s, Y + (oy + pts[0][1] * k) * s)
                for a_, b_ in pts[1:]:
                    path.lineTo(X + (ox + a_ * k) * s, Y + (oy + b_ * k) * s)
                path.closeSubpath(); p.drawPath(path)
            p.drawLine(QPointF(X - 2.5 * s, Y - 9 * s), QPointF(X - 0.5 * s, Y + 9 * s))
        elif ic == "tools":   # simple grid of 4 dots (static)
            p.setPen(Qt.NoPen); p.setBrush(col)
            for dx_ in (-1, 1):
                for dy_ in (-1, 1):
                    p.drawEllipse(QPointF(X + dx_ * 4.2 * s, Y + dy_ * 4.2 * s), 2.1 * s, 2.1 * s)
        elif ic == "tools_orbit_old":
            core = QRadialGradient(c, 5 * s); core.setColorAt(0, QColor(255, 200, 140, 255)); core.setColorAt(1, QColor(255, 159, 67, 0))
            p.setPen(Qt.NoPen); p.setBrush(core); p.drawEllipse(c, 5 * s, 5 * s)
            p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(226, 231, 240, 150), 1.1 * s))
            p.save(); p.translate(c); p.rotate(-25); p.drawEllipse(QPointF(0, 0), 9.5 * s, 5 * s)
            for k_ in range(3):
                a_ = self.spin + k_ * 2.094
                q = QPointF(math.cos(a_) * 9.5 * s, math.sin(a_) * 5 * s); front = math.sin(a_) > 0
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 190, 120, 255) if front else QColor(220, 225, 235, 150))
                p.drawEllipse(q, (1.9 if front else 1.3) * s, (1.9 if front else 1.3) * s)
            p.restore()


HELPERS = CTX / "helpers"     # one json + md per helper (scripts/helper_status.py)
_HIRES = [0]


def hires(on):
    """1 ms Windows timer resolution only while an animation runs (steady ~60 fps frames; no cost when idle)."""
    import ctypes
    try:
        if on:
            if _HIRES[0] == 0:
                ctypes.windll.winmm.timeBeginPeriod(1)
            _HIRES[0] += 1
        elif _HIRES[0] > 0:
            _HIRES[0] -= 1
            if _HIRES[0] == 0:
                ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


def sb_drag(tb):
    return tb.verticalScrollBar().isSliderDown()


class SizeSwitch(QWidget):
    """Top right (user 2026-12-05): pick the chat size directly - small / big / full screen. Dark glass pill, three growing
    squares; an orange marker slides to the current size (timer only while it moves)."""
    LV = ("small", "big", "full")
    TIPS = {"small": "Small chat (Esc)", "big": "Big chat", "full": "Full screen (F11)"}

    def __init__(self, panel):
        super().__init__()
        self.panel, self.hi, self.pos_, self._an = panel, -1, 0.0, None
        self.setFixedSize(90, 30); self.setMouseTracking(True); self.setCursor(Qt.PointingHandCursor)
        self.hov = glass_ui.HoverAnim(self)     # shared glass hover: the pill grows ~8% + brightens (painted, no relayout)
        if glass_ui.BUTTON_STYLE == "naked":
            glass_ui.prox_register(self)       # grows gradually as the cursor comes closer (user 12:58)

    def enterEvent(self, e):
        self.hov.to(1.0); super().enterEvent(e)

    def seg(self, i):
        w = self.width() / 3.0
        return QRectF(i * w, 0, w, self.height())

    def seg_center(self, lv):
        return self.seg(self.LV.index(lv)).center().toPoint()

    def sync(self):
        """Slide the marker to the panel's current size."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        p = self.panel; tgt = float(2 if getattr(p, "fullscr", False) else 1 if getattr(p, "big", False) else 0)
        if self._an is not None:
            self._an.stop(); self._an = None
        if abs(tgt - self.pos_) < 0.01 or not self.isVisible():
            self.pos_ = tgt; self.update(); return
        an = self._an = QVariantAnimation(self); an.setDuration(260); an.setEasingCurve(QEasingCurve.OutCubic)
        an.setStartValue(self.pos_); an.setEndValue(tgt); an.valueChanged.connect(lambda v: (setattr(self, "pos_", float(v)), self.update()))
        an.finished.connect(lambda: setattr(self, "_an", None)); an.start()

    def mouseMoveEvent(self, e):
        i = min(2, max(0, int(e.position().x() / (self.width() / 3.0))))
        if i != self.hi:
            self.hi = i; self.setToolTip(self.TIPS[self.LV[i]]); self.update()
        elif glass_ui.BUTTON_STYLE == "naked":
            self.update()      # hover light follows the cursor

    def leaveEvent(self, e):
        self.hi = -1; self.hov.to(0.0); self.update(); super().leaveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            i = min(2, max(0, int(e.position().x() / (self.width() / 3.0)))); log("size switch:", self.LV[i])
            self.panel.set_size(self.LV[i])

    def paintEvent(self, e):
        from PySide6.QtGui import QPen, QRadialGradient, QLinearGradient
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        h = max(self.hov.h, getattr(self, "prox", 0.0)); gk = (1 + glass_ui.GLASS_GROW * h) / (1 + glass_ui.GLASS_GROW)
        p.translate(self.width() / 2, self.height() / 2); p.scale(gk, gk); p.translate(-self.width() / 2, -self.height() / 2)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        glass_ui.paint_glass_pill(p, r, h)
        w = r.width() / 3.0; mx = r.left() + w * self.pos_ + w / 2; my = r.center().y()     # sliding orange marker
        for i, s in enumerate((5.0, 7.5, 10.0)):
            c = self.seg(i).center(); near = max(0.0, 1.0 - abs(self.pos_ - i))
            col = glass_ui.glyph_color(1.0 if i == self.hi else h * 0.5, near > 0.5)
            p.setPen(QPen(col, 1.5)); p.setBrush(Qt.NoBrush)     # selected = orange outline only (user 12:51)
            if h > 0.02:      # the little box itself glows (no zone)
                for dx_, dy_ in ((1.3, 0), (-1.3, 0), (0, 1.3), (0, -1.3)):
                    p.save(); p.setPen(QPen(QColor(255, 214, 170, int(45 * h)), 1.5))
                    p.drawRoundedRect(QRectF(c.x() - s / 2 + dx_, c.y() - s / 2 * 0.8 + dy_, s, s * 0.8), 1.6, 1.6); p.restore()
            p.drawRoundedRect(QRectF(c.x() - s / 2, c.y() - s / 2 * 0.8, s, s * 0.8), 1.6, 1.6)
        p.end()


class JumpButton(glass_ui.GlassButton):
    """Round glass arrow (shared GlassButton look) floating at the right of the chat while he reads older messages."""
    def __init__(self, parent, fn):
        super().__init__("Jump to the newest message", fn, 36, parent=parent); self.hide()

    def paint_glyph(self, p, c, s, col):
        from PySide6.QtGui import QPen
        p.setPen(QPen(col, 2.0 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); X, Y = c.x(), c.y()
        p.drawLine(QPointF(X, Y - 7 * s), QPointF(X, Y + 6 * s)); p.drawLine(QPointF(X - 5.5 * s, Y + 0.5 * s), QPointF(X, Y + 6 * s))
        p.drawLine(QPointF(X + 5.5 * s, Y + 0.5 * s), QPointF(X, Y + 6 * s))


class HelperLine(QWidget):
    """'Helper: <step>' with a softly pulsing orange dot while a helper agent works (context/helper_status.json, user 2026-12-04)."""
    def __init__(self):
        super().__init__()
        self.txt, self.ph = "", 0.0; self.setFixedHeight(18); self.hide()
        self._poll = QTimer(self); self._poll.timeout.connect(self.poll); self._poll.start(2000)
        self._pt = QTimer(self); self._pt.timeout.connect(self._pulse)
        QTimer.singleShot(300, self.poll)

    def poll(self):
        txt = ""; act = []; now = time.time()
        try:      # every helper in context/helpers: "Helper 3 working: <step>" / "Helper 3, Doctor 1 working: <newest step>"
            for f in (HELPERS.glob("*.json") if HELPERS.exists() else []):
                if f.stem == "closed":
                    continue        # closed-tabs memory (B22), not a helper
                try:
                    st = json.loads(f.read_text(encoding="utf-8-sig"))
                except Exception:
                    continue
                if st.get("active") and 0 <= now - float(st.get("ts") or f.stat().st_mtime) < 180:
                    act.append((float(st.get("ts") or 0), str(st.get("display") or f.stem), " ".join(str(st.get("step") or "").split())))
        except OSError:
            act = []
        if act:
            act.sort(); names = ", ".join(n for _, n, _s in act); step = act[-1][2]
            txt = f"{names} working" + (f": {step}" if step else "")
        try:
            if act:
                raise StopIteration
            d = json.loads((CTX / "helper_status.json").read_text(encoding="utf-8-sig"))
            ts = d.get("ts")
            if ts is None:      # only "updated": "HH:MM:SS" (today)
                hh, mm, ss = (int(x) for x in str(d.get("updated", "0:0:0")).split(":")[:3]); lt = time.localtime()
                ts = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hh, mm, ss, 0, 0, -1))
            if d.get("active") and 0 <= time.time() - float(ts) < 180:
                txt = str(d.get("name") or "Helper") + " working: " + " ".join(str(d.get("step") or "").split())
        except StopIteration:
            pass
        except Exception:
            txt = ""
        if txt != self.txt:
            self.txt = txt; self.setToolTip(txt); self.update()
        if bool(txt) != self.isVisible():
            self.setVisible(bool(txt))
        if txt and not self._pt.isActive():
            self._pt.start(90)
        elif not txt:
            self._pt.stop()

    def _pulse(self):
        self.ph += 0.09; self.update(0, 0, 16, self.height())

    def paintEvent(self, e):
        from PySide6.QtGui import QRadialGradient
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        k = 0.5 + 0.5 * math.sin(self.ph); c = QPointF(8, self.height() / 2)
        gl = QRadialGradient(c, 7); gl.setColorAt(0, QColor(255, 159, 67, int(60 + 90 * k))); gl.setColorAt(1, QColor(255, 159, 67, 0))
        p.setPen(Qt.NoPen); p.setBrush(gl); p.drawEllipse(c, 7, 7)
        p.setBrush(QColor(255, 159, 67, int(150 + 105 * k))); p.drawEllipse(c, 3.2, 3.2)
        p.setPen(QColor("#c9ced8")); p.setFont(self.font())
        p.drawText(18, 0, self.width() - 20, self.height(), Qt.AlignVCenter | Qt.AlignLeft,
                   self.fontMetrics().elidedText(self.txt, Qt.ElideRight, self.width() - 22))
        p.end()


class ScrollKeeper:
    """Helper pages: same scrolling rules as the main chat - pinned to the bottom while following, never moves while he reads
    older lines, round arrow to jump back down."""
    def __init__(self, tb):
        self.tb, self.follow, self.hold, self.prog, self.last, self._an = tb, True, None, False, None, None
        sb = tb.verticalScrollBar()
        sb.actionTriggered.connect(lambda a: QTimer.singleShot(0, self.check)); sb.rangeChanged.connect(self.rng)
        self.jump = JumpButton(tb, self.to_bottom)
        _o = tb.resizeEvent
        def _res(e, _o=_o):
            _o(e); self.place()
        tb.resizeEvent = _res

    def place(self):
        t, b = self.tb, self.jump; b.move(t.width() - b.width() - 14, t.height() - b.height() - 10); b.raise_()

    def check(self):
        sb = self.tb.verticalScrollBar(); self.follow = sb.value() >= sb.maximum() - 4
        self.hold = None if self.follow else sb.value(); self.vis()

    def rng(self, lo, hi):
        if self.prog or (self._an is not None and self._an.state() == self._an.State.Running):
            return
        sb = self.tb.verticalScrollBar(); self.prog = True
        sb.setValue(hi if self.follow else min(self.hold if self.hold is not None else sb.value(), hi)); self.prog = False; self.vis()

    def set_html(self, h, force=False):
        if h == self.last and not force:
            return False
        tb = self.tb; sb = tb.verticalScrollBar(); v = self.hold if (not self.follow and self.hold is not None) else sb.value()
        self.prog = True; tb.setUpdatesEnabled(False)
        try:
            tb.setHtml(h); self.last = h; doc = tb.document(); doc.documentLayout().blockBoundingRect(doc.lastBlock())
            sb.setRange(0, max(0, int(math.ceil(doc.size().height())) - tb.viewport().height()))
            sb.setValue(sb.maximum() if self.follow else v)
        finally:
            self.prog = False; tb.setUpdatesEnabled(True)
        self.vis(); return True

    def to_bottom(self):
        from PySide6.QtCore import QPropertyAnimation, QEasingCurve
        self.follow, self.hold = True, None; self.jump.hide(); sb = self.tb.verticalScrollBar()
        a = self._an = QPropertyAnimation(sb, b"value", self.tb); a.setDuration(380); a.setEasingCurve(QEasingCurve.OutCubic)
        a.setStartValue(sb.value()); a.setEndValue(sb.maximum()); a.finished.connect(lambda: sb.setValue(sb.maximum())); a.start()

    def vis(self):
        sb = self.tb.verticalScrollBar(); show = (not self.follow) and sb.value() < sb.maximum() - 4
        if show != self.jump.isVisible():
            self.place(); self.jump.setVisible(show)


def _tab_w(fm, t, label=None):
    dot = t["dot"] or t["active"] or t["id"] not in ("borg", "library", "cyber")   # cyber draws no dot (user 12-09)
    return fm.horizontalAdvance(t["label"] if label is None else label) + 22 + (14 if dot else 0) + (18 if t["done"] else 0)


def _tab_xr(r):
    from PySide6.QtCore import QRect
    return QRect(r.right() - 20, r.center().y() - 9, 18, 18)


OFFLINE_SAY = "No internet right now, so I can't think. Call notes, screen recording and dictation still work."
OFFLINE_MSG = ("**Offline** - no connection to Claude, so I can't answer right now.\n"
               "Still working without internet: call notes, screen recording, dictation (speech-to-text) and the English voice. "
               "Ask me again when the Wi-Fi is back.")
HELPER_COLS = ["#b48cff", "#6fdc8c", "#ff7eb6", "#ffd75f", "#4fd1c5", "#7aa2ff", "#b8e986", "#e0a3ff"]   # never Borg orange / You cyan


def helper_color(name):
    """Each helper / doctor / parallel job gets its own stable colour (build queue #5, 2026-12-05 night).
    Doctors = soft red; others: picked from HELPER_COLS by a stable hash of the name (same helper = same colour)."""
    n = str(name or "").lower()      # user 2026-12-06: doctors red, agents green, helpers electric blue (same as the sphere)
    if "doctor" in n:
        return "#ff4d5e"
    if "agent" in n:
        return "#3ee07f"
    return "#2fa8ff"


NEON = "#29d8ff"      # Cyberspace tab + page accent


def is_job(t):
    """Background job tab (scripts/bg_job.py, id 'job...'): dark grey with orange outline + name, pinned next to Borg (user 2026-12-09)."""
    return str(t.get("id", "")).startswith("job")


def _word_bar(p, t, r, label=None):
    """Underline rect exactly under the tab's word (not under the dot), user 12-09."""
    lab = t["label"] if label is None else label; x = r.left() + 10
    if t["id"] != "cyber" and (t["dot"] or t["active"] or t["id"] not in ("borg", "library")):
        x += 14
    return QRectF(x - 3, r.bottom() - 2, p.fontMetrics().horizontalAdvance(lab) + 6, 2.5)


def _paint_tab(p, t, r, cur, ph, xh, label=None, nobar=False):
    """One tab, shared by the top row (TabBar) and the slide-down row (TabRow)."""
    from PySide6.QtGui import QPen
    job = is_job(t)
    if t["id"] == "cyber":      # Cyberspace: same text as Borg, neon blue glow while open (user 12-09)
        lab = t["label"] if label is None else label; x = r.left() + 10
        p.setPen(QColor(NEON if cur else TabBar.SILVER))      # same blue as the bar, no glow (user 12-11)
        p.drawText(x, r.top(), r.right() - x, r.height() - 2, Qt.AlignVCenter | Qt.AlignLeft, lab)
        if cur and not nobar:      # bar only under the word (user 12-09)
            p.setPen(Qt.NoPen); p.setBrush(QColor(NEON)); p.drawRoundedRect(_word_bar(p, t, r, label), 1.2, 1.2)
        return
    col = QColor(TabBar.ORANGE if (cur or job) else TabBar.SILVER)
    if t["done"] and not cur and t["id"] != "library":
        col.setAlpha(120)
    if job:      # dark dark grey pill, thin orange outline
        oc = QColor(TabBar.ORANGE); oc.setAlpha(230 if (cur or t["active"]) else 140)
        p.setPen(QPen(oc, 1.3)); p.setBrush(QColor(38, 39, 44, 235))
        p.drawRoundedRect(QRectF(r.left() + 2.5, r.top() + 3.5, r.width() - 5, r.height() - 7), 7, 7)
    x = r.left() + 10; cy = r.center().y() - 1
    hc = QColor(TabBar.ORANGE) if job else (QColor(helper_color(t["label"])) if t["id"] not in ("borg", "library") else QColor(255, 159, 67))
    if t["dot"]:      # dot at the middle of the whole word incl. the g tail (user 12-09)
        from PySide6.QtGui import QFontMetricsF
        fmf = QFontMetricsF(p.font()); lab0 = t["label"] if label is None else label
        base = r.top() + (r.height() - 2 - fmf.height()) / 2 + fmf.ascent()
        dcy = (base + fmf.tightBoundingRect(lab0 or "B").center().y() + cy) / 2   # word middle was a bit low -> halfway (user 12-09)
        p.setPen(Qt.NoPen); p.setBrush(QColor(t["dot"])); p.drawEllipse(QPointF(x + 3.5, dcy), 3.5, 3.5); x += 14
    elif t["active"]:
        k = 0.5 + 0.5 * math.sin(ph)
        c1 = QColor(hc); c1.setAlpha(int(50 + 70 * k)); c2 = QColor(hc); c2.setAlpha(int(160 + 95 * k))
        p.setPen(Qt.NoPen); p.setBrush(c1); p.drawEllipse(QPointF(x + 3.5, cy), 6, 6)
        p.setBrush(c2); p.drawEllipse(QPointF(x + 3.5, cy), 3.2, 3.2); x += 14
    elif t["id"] not in ("borg", "library"):      # finished helper: small steady dot in its own colour
        c1 = QColor(hc); c1.setAlpha(150 if cur else 110)
        p.setPen(Qt.NoPen); p.setBrush(c1); p.drawEllipse(QPointF(x + 3.5, cy), 3.0, 3.0); x += 14
    p.setPen(col); p.drawText(x, r.top(), r.right() - x, r.height() - 2, Qt.AlignVCenter | Qt.AlignLeft, t["label"] if label is None else label)
    if t["done"]:
        xr = _tab_xr(r); c = QPointF(xr.center()); g = 1 + glass_ui.GLASS_GROW * xh
        if xh > 0.01:
            glass_ui.paint_glass_disc(p, c, 8.0 * g, xh, a=xh)
        xc = glass_ui.glyph_color(xh) if xh > 0.01 else col; d = 3.5 * g
        p.setPen(QPen(xc, 1.4)); p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d)); p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))
    if cur and not nobar:      # bar only under the word, like Cyberspace (user 12-09)
        p.setPen(Qt.NoPen); p.setBrush(TabBar.ORANGE); p.drawRoundedRect(_word_bar(p, t, r, label), 1.2, 1.2)


class TabBar(QWidget):
    """Slim browser-like tabs at the top of the chat (user 2026-12-04): 'Borg' = the main chat, then one tab per helper
    ('Helper 1', 'Doctor 1'...). Active tab orange with an underline, others silver; pulsing dot while a helper works;
    finished helpers dimmed with a small x.
    User 2026-12-05 14:14: the top row shows only 'Borg' (+ the tab he is on, so he knows where he is) and a small orange
    count badge of the other tabs; it never runs under the stats bar (width ends at the stats bar's left edge). Clicking
    Borg (or the badge / the current tab) slides the other tabs down in a second row (TabRow) that pushes the chat down."""
    ORANGE, SILVER = QColor("#ff9f43"), QColor("#c9ced8")
    MORE = "__more"

    def __init__(self, panel):
        super().__init__()
        self.panel, self.cur, self.ph, self.hx = panel, "borg", 0.0, None
        self.tabs = [{"id": "borg", "label": "Borg", "dot": "#ffffff", "active": False, "done": False},
                     {"id": "cyber", "label": "Cyberspace", "dot": None, "active": False, "done": False}]   # live app view (user 12-09)
        self.setMouseTracking(True); self.set_big(False)
        self._pt = QTimer(self); self._pt.timeout.connect(self._pulse)
        self.xh, self._xid = glass_ui.HoverAnim(self), None     # close-x hover (shared glass look)
        self._bar_cur, self._sl = "borg", None      # Borg <-> Cyberspace: bar slides + blends colour (user 12-09)
        self._fill = None      # clicked word fills with colour behind a moving wave, like liquid (user 12-11)
        self._slt = QTimer(self); self._slt.timeout.connect(self.update)

    def _row(self):
        return getattr(self.panel, "tabrow", None)

    def set_big(self, big):
        f = QFont("Segoe UI", 13 if big else 10); f.setWeight(QFont.DemiBold); self.setFont(f)
        self.setFixedHeight(34 if big else 26); self.update()
        if self._row() is not None:
            self._row().sync()

    def set_main(self, label, col):
        t = self.tabs[0]
        if (t["label"], t["dot"]) != (label, col):
            t["label"], t["dot"] = label, col; self.update()

    def set_helpers(self, items):
        tabs = self.tabs[:2] + [{"id": i, "label": d, "dot": None, "active": a, "done": not a} for i, d, a in items]
        if [(t["id"], t["label"], t["active"]) for t in tabs] != [(t["id"], t["label"], t["active"]) for t in self.tabs]:
            self.tabs = tabs; self.update()
            if self._row() is not None:
                self._row().sync()
        on = any(t["active"] for t in self.tabs[1:])
        if on and not self._pt.isActive():
            self._pt.start(90)
        elif not on:
            self._pt.stop()

    def _pulse(self):
        self.ph += 0.11; self.update()
        r = self._row()
        if r is not None and r.isVisible():
            r.update()

    def row_tabs(self):
        """Tabs that live in the second row: everything except Borg and the tab he is on."""
        return [t for t in self.tabs[2:] if t["id"] != self.cur and t not in self.pinned()]

    def pinned(self):
        """Running background jobs stay in the top row right after Borg (user 2026-12-09)."""
        return [t for t in self.tabs[2:] if is_job(t) and t["active"]]

    def _avail(self):
        """Width the top row may use: up to the stats bar's left edge (never under CPU/GPU/RAM/tokens)."""
        w = self.width(); sb = getattr(self.panel, "statsbar", None)
        if sb is not None and sb.isVisible():
            w = min(w, max(0, self.mapFrom(self.panel, sb.pos()).x() - 12))
        return w

    def _badge_font(self):
        f = QFont(self.font()); f.setPointSizeF(self.font().pointSizeF() * 0.78); f.setWeight(QFont.Bold); return f

    def _badge_box(self, r, lab):
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(self._badge_font()); d = max(15, fm.height() + 1); w = max(d, fm.horizontalAdvance(lab) + 10)
        return QRectF(r.left() + 4, r.center().y() - 1 - d / 2, w, d)

    def items(self):
        """Top row: [(tab, rect, label)] = Borg, the tab he is on (elided to fit), the count badge."""
        from PySide6.QtCore import QRect
        fm = self.fontMetrics(); h = self.height(); avail = self._avail(); out = []
        b = self.tabs[0]; bw = _tab_w(fm, b); out.append((b, QRect(0, 0, bw, h), b["label"])); x = bw + 4
        cy = self.tabs[1]; cw = _tab_w(fm, cy); out.append((cy, QRect(x, 0, cw, h), cy["label"])); x += cw + 4   # Cyberspace, always right of Borg
        n = len(self.row_tabs()); lab_n = str(n)
        badge_w = int(self._badge_box(QRect(0, 0, 0, h), lab_n).width()) + 8 if n else 0
        for j in self.pinned():
            jw = _tab_w(fm, j) + 4
            if x + jw + badge_w > avail:
                break
            out.append((j, QRect(x, 0, jw, h), j["label"])); x += jw + 4
        cur = next((t for t in self.tabs[2:] if t["id"] == self.cur and t not in self.pinned()), None)
        if cur is not None:
            extra = _tab_w(fm, cur, ""); room = avail - x - badge_w - 4 - extra
            if room >= fm.horizontalAdvance("Hel\u2026"):
                lab = fm.elidedText(cur["label"], Qt.ElideRight, room)
                w = extra + fm.horizontalAdvance(lab); out.append((cur, QRect(x, 0, w, h), lab)); x += w + 4
        if n:
            out.append(({"id": self.MORE, "label": lab_n, "dot": None, "active": False, "done": False}, QRect(x, 0, badge_w, h), lab_n))
        return out

    def rects(self):
        return [r for _, r, _ in self.items()]

    def tab_rect(self, hid):
        """Where tab `hid` is, in this widget's coordinates (also for tabs in the second row; None = not shown)."""
        from PySide6.QtCore import QPoint
        for t, r, _ in self.items():
            if t["id"] == hid:
                return r
        row = self._row()
        if row is not None and row.isVisible():
            off = self.mapFrom(self.panel, row.pos()) + QPoint(0, row.height() - row.full_h())
            for t, r in row.items():
                if t["id"] == hid:
                    return r.translated(off)
        return None

    def _x_rect(self, r):
        return _tab_xr(r)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setFont(self.font())
        row = self._row(); op = bool(row is not None and row.open); its = self.items()
        pair = ("borg", "cyber"); geo = {t["id"]: (t, r, lab) for t, r, lab in its if t["id"] in pair}
        if self.cur != self._bar_cur:
            if self.cur in pair and self._bar_cur in pair and len(geo) == 2:
                self._sl = (self._bar_cur, self.cur, time.monotonic()); self._slt.start(1); self._fill = (self.cur, time.monotonic(), geo[self.cur][1].left() < geo[self._bar_cur][1].left(), self._bar_cur)   # True = moving left -> fill from the right
            self._bar_cur = self.cur
        sl = self._sl
        if sl is not None and time.monotonic() - sl[2] >= 0.28:
            sl = self._sl = None
        fl = self._fill
        if fl is not None and time.monotonic() - fl[1] >= 0.28:
            fl = self._fill = None
        if sl is None and fl is None:
            self._slt.stop()
        for t, r, lab in its:
            if t["id"] == self.MORE:      # small orange count badge of the other tabs (brighter while the row is open)
                box = self._badge_box(r, lab); p.setPen(Qt.NoPen); p.setBrush(QColor(255, 159, 67, 255 if op else 205))
                p.drawRoundedRect(box, box.height() / 2, box.height() / 2)
                p.setFont(self._badge_font()); p.setPen(QColor("#1b1d24")); p.drawText(box, Qt.AlignCenter, lab); p.setFont(self.font())
            elif fl is not None and t["id"] == fl[0]:      # silver word, then the coloured one clipped at a flowing wave
                _paint_tab(p, t, r, False, self.ph, 0.0, lab)
                wb = _word_bar(p, t, r, lab); amp = 3.0; k = min(1.0, (time.monotonic() - fl[1]) / 0.28); k = k * k * (3 - 2 * k)
                rtl = fl[2]; a = _word_bar(p, *geo[fl[3]]) if fl[3] in geo else wb      # same clock + ease as the sliding bar
                front = a.left() + (wb.left() - a.left()) * k if rtl else a.right() + (wb.right() - a.right()) * k   # = bar's leading edge
                ph = time.monotonic() * 14; edge = r.right() + 1 if rtl else r.left()
                pts = [QPointF(edge, r.top())] + [QPointF(front + amp * math.sin(y * 0.45 + ph), y) for y in range(r.top(), r.bottom() + 2)] + [QPointF(edge, r.bottom() + 1)]
                clip = QPainterPath(); clip.addPolygon(QPolygonF(pts)); p.save(); p.setClipPath(clip)
                _paint_tab(p, t, r, True, self.ph, 0.0, lab, nobar=True); p.restore()
                if sl is None:
                    p.setPen(Qt.NoPen); p.setBrush(TabBar.ORANGE if t["id"] == "borg" else QColor(NEON)); p.drawRoundedRect(wb, 1.2, 1.2)
            else:
                _paint_tab(p, t, r, t["id"] == self.cur, self.ph, self.xh.h if self._xid == t["id"] else 0.0, lab,
                           nobar=sl is not None and t["id"] in pair)
        if sl is not None:      # eased slide from the old word to the new one, orange <-> neon blue
            k = min(1.0, (time.monotonic() - sl[2]) / 0.28); k = k * k * (3 - 2 * k)
            a = _word_bar(p, *geo[sl[0]]); b = _word_bar(p, *geo[sl[1]])
            ca = TabBar.ORANGE if sl[0] == "borg" else QColor(NEON); cb = TabBar.ORANGE if sl[1] == "borg" else QColor(NEON)
            col = QColor(int(ca.red() + (cb.red() - ca.red()) * k), int(ca.green() + (cb.green() - ca.green()) * k), int(ca.blue() + (cb.blue() - ca.blue()) * k))
            p.setPen(Qt.NoPen); p.setBrush(col)
            p.drawRoundedRect(QRectF(a.left() + (b.left() - a.left()) * k, a.top(), a.width() + (b.width() - a.width()) * k, a.height()), 1.2, 1.2)
        p.end()

    def _hit(self, pos):
        for t, r, _ in self.items():
            if r.contains(pos):
                return t, (t["done"] and _tab_xr(r).contains(pos))
        return None, False

    def mouseMoveEvent(self, e):
        t, onx = self._hit(e.position().toPoint()); hx = t["id"] if (t and onx) else None
        self.setCursor(Qt.PointingHandCursor if t else Qt.ArrowCursor)
        if hx != self.hx:
            self.hx = hx
            if hx is not None:
                if hx != self._xid:
                    self.xh.reset()
                self._xid = hx
            self.xh.to(1.0 if hx else 0.0); self.update()

    def mousePressEvent(self, e):
        t, onx = self._hit(e.position().toPoint())
        if t is None:
            return super().mousePressEvent(e)
        row = self._row()
        if onx:
            self.panel.close_tab(t["id"])
        elif row is not None and self.row_tabs() and (t["id"] == self.MORE or t["id"] == self.cur):
            row.toggle()              # Borg (on the Borg page), the badge or the tab he is on: other tabs slide down / up
        else:
            self.panel.show_tab(t["id"])

    def leaveEvent(self, e):
        if self.hx is not None:
            self.hx = None; self.xh.to(0.0); self.update()
        super().leaveEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self._hit(e.position().toPoint())[0] is None:
            self.panel.toggle_big()


class TabRow(QWidget):
    """Second tab row (user 2026-12-05 14:14): all other tabs (with x), wrapping onto more lines if many. It slides down
    under the top row and pushes the chat down: only this row's fixed height animates (~350 ms, like the Shards slide);
    the chat keeps its width, so its text never re-wraps. Borg again / picking a tab folds it back up."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.bar, self.open, self._an, self.hx, self._xid = panel, panel.tabbar, False, None, None, None
        self.setMouseTracking(True); self.setFixedHeight(0); self.hide()
        self.xh = glass_ui.HoverAnim(self)

    def items(self, w=None):
        from PySide6.QtCore import QRect
        from PySide6.QtGui import QFontMetrics
        fm = QFontMetrics(self.bar.font()); h = self.bar.height()
        if w is None:      # the layout's width (also right while the row is still hidden / 0 high)
            lay = self.panel.layout(); w = lay.contentsRect().width() if lay is not None and lay.contentsRect().width() > 0 else self.width()
        x, y, out = 2, 2, []
        for t in self.bar.row_tabs():
            tw = _tab_w(fm, t)
            if x > 2 and x + tw > w:
                x, y = 2, y + h
            out.append((t, QRect(x, y, tw, h))); x += tw + 4
        return out

    def full_h(self):
        it = self.items()
        return it[-1][1].bottom() + 5 if it else 0

    def toggle(self, open_=None):
        op = (not self.open) if open_ is None else bool(open_)
        if op and not self.bar.row_tabs():
            op = False
        if op == self.open:
            return
        self.open = op; self.bar.update(); self._go(self.full_h() if op else 0)
        log("tabs row:", "open" if op else "closed")

    def sync(self):
        """Tabs changed: follow the new height smoothly (folds up when nothing is left)."""
        self.update()
        if self.open and not self.bar.row_tabs():
            self.open = False; self.bar.update()
        h1 = self.full_h() if self.open else 0
        if (self._an is None and (self.height() if self.isVisible() else 0) != h1) or (self._an is not None and self._target != h1):
            self._go(h1)      # re-targets a running slide from where it is

    def _go(self, h1):
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        if self._an is not None:
            self._an.stop(); self._an = None; hires(False)
        p = self.panel; self._target = h1
        if getattr(p, "_frozen", False) or not p.isVisible():      # no animation while the glass itself animates / hidden
            self.setFixedHeight(h1); hid = getattr(p, "_hid", None)
            if getattr(p, "_frozen", False) and isinstance(hid, list):
                if h1 > 0 and self not in hid:
                    hid.append(self)
                elif h1 == 0 and self in hid:
                    hid.remove(self)
            else:
                self.setVisible(h1 > 0)
            return
        h0 = self.height() if self.isVisible() else 0
        if h0 == h1:
            self.setVisible(h1 > 0); return
        self.setFixedHeight(h0); self.show()
        an = self._an = QVariantAnimation(self); an.setDuration(int(cfg().get("tabs_anim_ms", 350)))
        an.setEasingCurve(QEasingCurve.InOutCubic); an.setStartValue(0.0); an.setEndValue(1.0); hires(True)
        an.valueChanged.connect(lambda v: self.setFixedHeight(int(round(h0 + (h1 - h0) * v))))
        def fin():
            hires(False); self._an = None
            if h1 == 0:
                self.hide()
            self.sync()
        an.finished.connect(fin); an.start()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.open and self._an is None and e.size().width() != e.oldSize().width():
            h = self.full_h()
            if h and h != self.height():
                self.setFixedHeight(h)        # panel width changed: re-wrap the tabs once

    def _off(self):
        it = self.items(); return self.height() - (it[-1][1].bottom() + 5 if it else 0)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setFont(self.bar.font())
        p.translate(0, self._off())      # slides down like a sheet from under the top row
        for t, r in self.items():
            _paint_tab(p, t, r, False, self.bar.ph, self.xh.h if self._xid == t["id"] else 0.0)
        p.end()

    def _hit(self, pos):
        from PySide6.QtCore import QPoint
        pos = pos - QPoint(0, self._off())
        for t, r in self.items():
            if r.contains(pos):
                return t, (t["done"] and _tab_xr(r).contains(pos))
        return None, False

    def mouseMoveEvent(self, e):
        t, onx = self._hit(e.position().toPoint()); hx = t["id"] if (t and onx) else None
        self.setCursor(Qt.PointingHandCursor if t else Qt.ArrowCursor)
        if hx != self.hx:
            self.hx = hx
            if hx is not None:
                if hx != self._xid:
                    self.xh.reset()
                self._xid = hx
            self.xh.to(1.0 if hx else 0.0); self.update()

    def mousePressEvent(self, e):
        t, onx = self._hit(e.position().toPoint())
        if t is None:
            return super().mousePressEvent(e)
        if onx:
            self.panel.close_tab(t["id"])
        else:
            self.panel.show_tab(t["id"])      # show_tab folds the row

    def leaveEvent(self, e):
        if self.hx is not None:
            self.hx = None; self.xh.to(0.0); self.update()
        super().leaveEvent(e)


class TaskAnchor(QWidget):
    """Invisible minimized window = Borg's taskbar button (eye icon, running dot) only while the chat is open.
    The chat itself stays a Qt.Tool window (removing Qt.Tool there hid the chat after restart). Click -> chat to front.
    User 2026-12-06 (restart video): it flashed as a small white box with icon + X. Now it is shown ONLY with the raw
    Win32 ShowWindow(SW_SHOWMINNOACTIVE) - straight to minimized, never a normal state - and a taskbar click
    (WM_SYSCOMMAND SC_RESTORE) is swallowed: the window itself never restores, the chat comes to front instead."""
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint)
        self.app = app; self.setWindowTitle("Borg UI"); self.setWindowOpacity(0.0); self._on = False
        self.setGeometry(-3000, -3000, 1, 1)
        self.setAttribute(Qt.WA_TranslucentBackground, True); self.setAttribute(Qt.WA_NoSystemBackground, True)
        try:
            import ctypes; self._h = int(self.winId()); self._u = ctypes.windll.user32
            ctypes.windll.dwmapi.DwmSetWindowAttribute(self._h, 3, ctypes.byref(ctypes.c_int(1)), 4)   # no min/restore animation
            self._u.SetWindowRgn(self._h, ctypes.windll.gdi32.CreateRectRgn(0, 0, 0, 0), True)          # can't paint anywhere
        except Exception:
            self._u = None; log("task anchor: win32 setup failed", traceback.format_exc())
        self._t = QTimer(self); self._t.timeout.connect(self._sync); self._t.start(500)

    def _show(self, on):
        if self._u is None or on == self._on:
            return
        self._u.ShowWindow(self._h, 7 if on else 0)      # 7 = SW_SHOWMINNOACTIVE, 0 = SW_HIDE
        self._on = on

    def _sync(self):
        try:
            self._show(self.app.panel.isVisible())
        except Exception:
            log("task anchor sync failed", traceback.format_exc()); self._t.stop()

    def nativeEvent(self, et, msg):
        try:
            import ctypes.wintypes
            m = ctypes.wintypes.MSG.from_address(int(msg))
            if m.message == 0x0112 and (m.wParam & 0xFFF0) in (0xF120, 0xF030):    # SC_RESTORE / SC_MAXIMIZE: never restore
                QTimer.singleShot(0, self._clicked); return True, 0
            if m.message == 0x0112 and (m.wParam & 0xFFF0) == 0xF060:              # SC_CLOSE (taskbar 'close'): close the chat
                QTimer.singleShot(0, lambda: self.app.toggle_panel(want=False)); return True, 0
        except Exception:
            pass
        return super().nativeEvent(et, msg)

    def _clicked(self):
        if self._u is not None and self._u.IsIconic(self._h) == 0 and self._on:
            self._u.ShowWindow(self._h, 7)       # fallback: if it ever got restored, straight back to minimized
        try:
            p = self.app.panel
            if p.isVisible():
                p.raise_(); p.activateWindow()
            else:
                self.app.toggle_panel(want=True)
        except Exception:
            log("task anchor click failed", traceback.format_exc())


class Panel(QWidget):
    def __init__(self, app):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)   # taskbar try (no Qt.Tool) hid the chat on restart - reverted 2026-12-06
        self.setWindowTitle("Borg UI")
        self.app = app
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.resize(cfg().get("qt_panel_w", 400), cfg().get("qt_panel_h", 360))
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 8, 10, 10); lay.setSpacing(4)
        top = QHBoxLayout()
        self.title = QLabel(); self.title.setStyleSheet("color:white;font:600 10pt 'Segoe UI'")
        top.addWidget(self.title, 0); self.title.hide()   # the 'Borg' tab shows mode + state dot now
        self.tabbar = TabBar(self); top.addWidget(self.tabbar, 1)
        self.full_b = SizeSwitch(self)      # small / big / full screen, chosen directly (user 2026-12-05)
        self.close_b = GlyphButton("close", "Hide the chat (double-click the sphere to show it)", app.toggle_panel, 28)
        self.refresh_b = GlyphButton("refresh", "Restart the app (reload it) - the chat continues", self._refresh_app, 28)
        self.quit_b = GlyphButton("power", "Quit Borg completely (click twice) - the Copilot key starts it again", self._quit_click, 28)
        top.addWidget(self.full_b); top.addSpacing(4); top.addWidget(self.refresh_b); top.addSpacing(2); top.addWidget(self.quit_b)
        top.addSpacing(2); top.addWidget(self.close_b)
        lay.addLayout(top)
        from PySide6.QtWidgets import QFrame as _QF   # same subtle grey line under the top bar: Borg tab, sizes, X (user 2026-12-05 12:51)
        self.sep_top = _QF(); self.sep_top.setFixedHeight(1)
        self.sep_top.setStyleSheet("QFrame{border:none;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,255,255,0),"
                                   "stop:0.12 rgba(255,255,255,0.11),stop:0.88 rgba(255,255,255,0.11),stop:1 rgba(255,255,255,0))}")
        lay.addSpacing(1); lay.addWidget(self.sep_top); lay.addSpacing(1)
        self.tabrow = TabRow(self); lay.addWidget(self.tabrow)   # other tabs slide down here (user 2026-12-05 14:14)
        self.turnline = QLabel(""); self._live = {}; self._live_mt = None; self._turn_flash = False
        self.turnline.setStyleSheet(live_css("turnline", "color:#4FD1C5;font:bold 8.5pt 'Segoe UI';padding-left:2px"))   # 'turn N of 15 - topic' (user 2026-12-06)
        _tr = QHBoxLayout(); _tr.setContentsMargins(0, 0, 0, 0); _tr.addWidget(self.turnline, 1)
        self.acctline = QLabel(""); self.acctline.setAlignment(Qt.AlignRight | Qt.AlignVCenter)   # active Claude account + weekly % left, top right (user 2026-12-09)
        self.acctline.setStyleSheet("color:#4FD1C5;font:bold 8.5pt 'Segoe UI';padding-right:4px"); _tr.addWidget(self.acctline, 0)
        lay.addLayout(_tr)
        self._acct = ("", ""); self._acct_t = QTimer(self); self._acct_t.timeout.connect(self._acct_tick); self._acct_t.start(15000)   # every 15 s (user 2026-12-09 21:36: label must change fast)
        QTimer.singleShot(1500, self._acct_tick)
        self.stats = QLabel(); self.stats.setStyleSheet("color:#d6d8e0;font:8.5pt 'Segoe UI'")
        self._live.update(turnline=(self.turnline, "color:#4FD1C5;font:bold 8.5pt 'Segoe UI';padding-left:2px"))
        self._live_t = QTimer(self); self._live_t.timeout.connect(self._live_poll); self._live_t.start(1000)   # live styles (user 2026-12-06)
        self.stats.setAlignment(Qt.AlignRight | Qt.AlignVCenter)   # placed in the status row (bottom right)
        from PySide6.QtWidgets import QSizePolicy
        self.stats.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); self.stats.setMinimumWidth(0)   # long usage text must never widen the panel (bugs.md B8)
        self.text = GlassText(); self.text.setOpenExternalLinks(True)
        self.text.setStyleSheet("QTextBrowser{background:transparent;border:none;color:#f2f2f7;font:10.5pt 'Segoe UI'}"
                                + ORANGE_SB)   # small fluid orange scrollbar (user 2026-12-05 22:17)
        glass_ui.smooth_scrollbar(self.text.verticalScrollBar())   # hover fades in (user 12-10 15:45)
        self.text.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # never a sideways bar: everything wraps (user 22:27)
        self.text.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard | Qt.LinksAccessibleByMouse)
        def _rel(e, _o=self.text.mouseReleaseEvent):   # highlight = copied (like a terminal)
            _o(e)
            if self.text.textCursor().hasSelection():
                from PySide6.QtWidgets import QToolTip
                from PySide6.QtGui import QCursor
                self.text.copy(); QToolTip.showText(QCursor.pos(), "Copied")
        self.text.mouseReleaseEvent = _rel
        _vp = self.text.viewport(); _ovp = _vp.mousePressEvent
        def _vpress(e, _o=_ovp):   # clicking the text makes the panel active so Ctrl+C works
            import ctypes
            self.activateWindow(); ctypes.windll.user32.SetForegroundWindow(int(self.winId())); _o(e)
            QTimer.singleShot(0, self.app.ring.raise_)
        _vp.mousePressEvent = _vpress
        import shards as _shards       # Shards (user 2026-12-05): folders + past chats slide in on the left, inside the chat
        self._mid = QHBoxLayout(); self._mid.setSpacing(0); self._shsp = QWidget(); self._shsp.setFixedWidth(0)
        self._mid.addWidget(self._shsp); self._mid.addWidget(self.text, 1); lay.addLayout(self._mid, 1)
        self.shards = _shards.ShardsPane(self); self.shards_open, self._shan = False, None
        self._stsp = QWidget(); self._stsp.setFixedWidth(0); self._mid.insertWidget(0, self._stsp)   # steps list pushes the chat right
        self.stepsp = StepsPane(self); self.stepsp.hide(); self._stan = None
        self._stf = QTimer(self); self._stf.timeout.connect(self._poll_steps); self._stf.start(500)
        # smooth scroll (bugs.md B16): follow the bottom only while he is at the bottom; scrolled up = the view never moves
        self._follow, self._prog, self._sanim, self._last_html, self._rpend, self._hold = True, False, None, None, False, None
        self._pgeo, self._rpend_anim = None, False
        self.jump_b = JumpButton(self.text, self.jump_to_bottom)
        _sb = self.text.verticalScrollBar()
        _sb.actionTriggered.connect(self._user_scrolled); _sb.valueChanged.connect(self._sb_changed); _sb.rangeChanged.connect(self._sb_range)
        _ore = self.text.resizeEvent
        def _tres(e, _o=_ore):
            _o(e); self._place_jump(); self._place_shards(); self._place_steps()
        self.text.resizeEvent = _tres
        self.hview = GlassText(); self.hview.setOpenLinks(False); self.hview.anchorClicked.connect(self._hlink); self.hview.hide()   # helper pages (tabs)
        self.hview.setStyleSheet(self.text.styleSheet()); self.hview.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.hview.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard | Qt.LinksAccessibleByMouse)
        self._mid.addWidget(self.hview, 1); self.hkeep = ScrollKeeper(self.hview); self._closed = self._load_closed()
        self.lview = GlassText(); self.lview.hide(); self.lview.setOpenLinks(False)     # Library page (user 2026-12-05: inside the app)
        self.lview.setStyleSheet(self.text.styleSheet()); self.lview.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.lview.anchorClicked.connect(self._lib_link); self._mid.addWidget(self.lview, 1)
        self._lib_open, self._lib, self._lib_sig = False, "", None
        from PySide6.QtCore import QUrl     # Library actions = shared glass pill buttons at the top right of the page
        self.lib_btns = {k: glass_ui.GlassButton(tip, (lambda _=False, u=u: self._lib_link(QUrl(u))), text=lbl, parent=self.lview)
                         for k, lbl, tip, u in (("back", "\u2190 All projects", "Back to all projects", "lib:home"),
                                                ("ask", "Ask Borg about it", "Ask Borg about this project", "lib:ask:1"),
                                                ("new", "+ New project", "Start a new project", "lib:ask:"))}
        _olr = self.lview.resizeEvent
        def _lres(e, _o=_olr):
            _o(e); self._place_lib_btns()
        self.lview.resizeEvent = _lres
        self._hpoll = QTimer(self); self._hpoll.timeout.connect(self._poll_helpers); self._hpoll.start(2000)
        QTimer.singleShot(400, self._poll_helpers)
        self.box = ChatBox()     # no fixed placeholder: the box shows rotating suggestions (Tab = take it)
        self.box.hover_setup()     # same look as before + hover brighten/grow
        self.box.returnPressed.connect(self._typed)
        self.dict_b = GlyphButton("dictate", "Dictate: click and talk - your words are typed into this box (nothing is sent). Click again to stop.",
                                  lambda: self.app.dictate_toggle(), 26)
        self.dict_b.flat = True; self.box.set_inner(self.dict_b)
        _orig_press = self.box.mousePressEvent
        def _press(e, _o=_orig_press):  # tool windows don't take keyboard focus by themselves
            import ctypes
            self.activateWindow(); self.raise_()
            ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
            self.box.setFocus(Qt.MouseFocusReason); _o(e)
            QTimer.singleShot(0, self.app.ring.raise_); QTimer.singleShot(150, self.app.ring.raise_)   # sphere stays on top of the panel
        self.box.mousePressEvent = _press
        def _rclick(e):   # right-click in the chat bar = paste (like a terminal)
            self.activateWindow(); self.box.setFocus(Qt.MouseFocusReason); self.box.paste()
            log("paste: right-click"); e.accept()
        self.box.contextMenuEvent = _rclick
        for _nm in ("focusInEvent", "focusOutEvent"):   # typing box focus -> free Space/arrows for typing
            def _f(e, _o=getattr(self.box, _nm)):
                _o(e); QTimer.singleShot(0, self.app._send_keys)
            setattr(self.box, _nm, _f)
        self.helper = HelperLine(); self.helper.setFont(QFont("Segoe UI", 8)); lay.addWidget(self.helper)
        srow = QHBoxLayout(); srow.setSpacing(8); srow.setContentsMargins(2, 2, 0, 0)
        self.orb = MiniOrb(); self.orb.paintEvent = lambda e: None; self._slot(False); srow.addWidget(self.orb, 0, Qt.AlignVCenter)   # the real sphere docks here   # spacer: the real sphere sits here in big mode
        self.status = QLabel(); self.status.setStyleSheet("color:#e6e9ef;font:9pt 'Segoe UI'"); srow.addWidget(self.status, 2)
        self.code_b = GlyphButton("code", "Show / hide the code being written live", lambda: None); self.code_b.setCheckable(True); self.code_b.setChecked(bool(cfg().get("show_code", True)))
        self.code_b.setCursor(Qt.PointingHandCursor); self.code_b.setToolTip("Show / hide the code being written live")
        self.code_b.clicked.connect(self._toggle_code); self._pulse = 0.0
        self._code_t = QTimer(self); self._code_t.timeout.connect(self._code_style); self._code_t.start(80); self._code_style()
        self.tok_lbl = QLabel(); self.tok_lbl.setAlignment(Qt.AlignRight | Qt.AlignVCenter); self.tok_lbl.hide()
        self._tk_pt = 8.5    # same Segoe UI look as the usage text (user 2026-12-05: no cyberpunk font)
        self.tok_lbl.setToolTip("How big this chat is (sent again with every message) + what the current task used")
        self.model_b = QPushButton(); self.model_b.setFlat(True); self.model_b.setCursor(Qt.PointingHandCursor)   # model picker (user 12-22)
        self.model_b.setStyleSheet("QPushButton{color:#aeb4c0;font:8.5pt 'Segoe UI';border:none;padding:0 4px}QPushButton:hover{color:#ff9f43}")
        self.model_b.setToolTip("Model - click to change"); self.model_b.clicked.connect(lambda: self._model_menu("model"))
        self.effort_b = QPushButton(); self.effort_b.setFlat(True); self.effort_b.setCursor(Qt.PointingHandCursor)   # own button (user 12-22)
        self.effort_b.setStyleSheet(self.model_b.styleSheet()); self.effort_b.setToolTip("Effort - click to change")
        self.effort_b.clicked.connect(lambda: self._model_menu("effort"))
        srow.addWidget(self.model_b, 0); srow.addWidget(self.effort_b, 0); self.model_ui()
        srow.addWidget(self.tok_lbl, 0)      # live token count (user 2026-12-05): cyberpunk font, left of the usage
        srow.addWidget(self.stats, 3)   # stretch so usage/timer get real width (was squeezed to 0)
        lay.addLayout(srow)
        from PySide6.QtWidgets import QFrame
        self.sep = QFrame(); self.sep.setFixedHeight(1)   # thin, very subtle grey line: status/usage row | chat box + buttons (user 2026-12-05)
        self.sep.setStyleSheet("QFrame{border:none;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,255,255,0),"
                               "stop:0.12 rgba(255,255,255,0.11),stop:0.88 rgba(255,255,255,0.11),stop:1 rgba(255,255,255,0))}")
        lay.addSpacing(2); lay.addWidget(self.sep); lay.addSpacing(2)
        try:      # stats bar centred at the top (user 2026-12-05 12:37)
            import stats_bar; self.statsbar = stats_bar.StatsBar(self)
            _sp = self.statsbar.place      # B29: no re-centring while the window is dragged (jumped 1x/s); once on release
            self.statsbar.place = lambda _sp=_sp: None if getattr(self, "_mv", None) is not None else _sp()
        except Exception as _e:
            log("statsbar failed:", _e)
        self.files = []
        self.chips = QWidget(); self.chips.hide()   # attached files: little cards right above the chat bar
        self._chip_lay = QHBoxLayout(self.chips); self._chip_lay.setContentsMargins(4, 0, 0, 2); self._chip_lay.setSpacing(6)
        self.setAcceptDrops(True); self.box.setAcceptDrops(False)
        self.clip_b = GlyphButton("tools", "Tools: call notes, screen record", self.open_tools)
        self.shard_b = GlyphButton("shard", "Shards: your folders and past chats (click again to fold away)", lambda: self.toggle_shards())
        self.add_b = GlyphButton("plus", "Open File Explorer - drag files from it onto the chat to give them to Borg", lambda: self.pick_files())
        self.mute_b = GlyphButton("mute" if cfg().get("mute") else "speaker", "Mute / unmute Borg's voice", self.toggle_mute)
        self.mic_b = GlyphButton("mic", "Talk (tap again to send) - turns into Stop while Borg speaks", self._mic_or_stop)
        self.send_b = GlyphButton("send", "Send", self._typed)
        self.txt_b = GlyphButton("keyboard", "Type only - Borg won't listen (click again to talk by voice)", lambda: app.set_text_only(not cfg().get("text_only")))
        self.txt_b.on = bool(cfg().get("text_only"))
        self.rbtns = (self.shard_b, self.code_b, self.add_b, self.clip_b, self.mute_b, self.txt_b, self.mic_b, self.send_b)
        import tools as _tools
        self.tstrip = _tools.ToolStrip(app); self.tstrip.set_small(True)   # tool circles always shown (small chat too, user 2026-12-05 13:43)
        self.clip_b.hide(); self.shard_b.hide()   # small chat: no four-dots tools button and no Shards (Shards only in big / full)
        row = QHBoxLayout(); row.setSpacing(6); row.addStretch(0)
        row.addWidget(self.shard_b, 0, Qt.AlignBottom)     # bottom left (user 2026-12-05)
        row.addWidget(self.tstrip, 0, Qt.AlignBottom)
        for w_ in (self.clip_b, self.code_b, self.add_b):    # code button, then '+' (add documents) right next to it (user 2026-12-05)
            row.addWidget(w_, 0, Qt.AlignBottom)
        col = QVBoxLayout(); col.setSpacing(4); col.addWidget(self.chips); col.addWidget(self.box)
        row.addLayout(col, 1)
        for w_ in (self.mute_b, self.txt_b, self.mic_b, self.send_b):
            row.addWidget(w_, 0, Qt.AlignBottom)
        row.addStretch(0)
        self.orb_space = QWidget(); self.orb_space.hide()
        self._lay, self._ask_at = lay, lay.count()   # docked question card goes here, above the box row (user 2026-12-10)
        lay.addLayout(row)
        self.history, self.live, self.thought = [], None, ""
        try:
            self._restore()
        except Exception:
            log("restore failed", traceback.format_exc())
        self._glassed = False
        self.big = False
        self.title.mouseDoubleClickEvent = lambda e: self.toggle_big()
        from PySide6.QtGui import QShortcut, QKeySequence
        QShortcut(QKeySequence("F11"), self, self.full_screen)
        QShortcut(QKeySequence("Escape"), self, lambda: self.big and self.toggle_big())
        self.fullscr = False
        self._fg_t = QTimer(self); self._fg_t.timeout.connect(self._fg_check); self._fg_t.start(400); self._fg_n = 0
        self.setMouseTracking(True)
        # drag & drop ANYWHERE (bugs.md B5): child widgets (text view, typing box, labels) and the sphere used to swallow
        # the drop, so one filter catches drag events on all of them and attaches the files to the next message.
        from PySide6.QtCore import QEvent
        panel = self
        # B23 (2026-12-05): drops on the chat bar went to the QPlainTextEdit's own viewport (never filtered), which took the
        # file as TEXT - 'Copy' cursor, but no card. Now ONE application-wide filter takes every drag event aimed at any part of
        # the chat window or the sphere (also parts added later: helper page, file cards, dictation button...).
        _DRAG = (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop)
        class _Drop(QObject):
            def eventFilter(s, w, e):
                t = e.type()
                if t not in _DRAG or not isinstance(w, QWidget) or w.window() not in (panel, panel.app.ring):
                    return False
                if t in (QEvent.DragEnter, QEvent.DragMove):
                    md = e.mimeData()
                    if md.hasUrls() or md.hasText():
                        e.setDropAction(Qt.CopyAction); e.accept(); return True
                elif t == QEvent.Drop and (e.mimeData().hasUrls() or e.mimeData().hasText()):
                    md = e.mimeData(); e.setDropAction(Qt.CopyAction); e.accept()
                    loc = [u.toLocalFile() for u in md.urls() if u.isLocalFile()]
                    other = [u.toString() for u in md.urls() if not u.isLocalFile()]
                    if loc:
                        panel._attach(loc)
                    elif other or md.hasText():   # a web link or dragged text: put it in the chat bar
                        panel.box.setText((panel.box.text() + " " + (" ".join(other) or md.text())).strip())
                    if not panel.isVisible():
                        panel.app.toggle_panel()
                    QTimer.singleShot(0, lambda: (panel.activateWindow(), panel.box.setFocus()))
                    log("drop:", len(panel.files), "file(s) attached"); return True
                return False
        self._dropf = _Drop(self)
        for w in (self, app.ring):
            w.setAcceptDrops(True)
        QApplication.instance().installEventFilter(self._dropf)
        # Typing rule (2026-12-05): while the Borg window is active, every typed character lands in the Borg chat box,
        # whatever was clicked or whichever tab shows. Other text fields (QLineEdit) and shortcuts (Ctrl/Alt) keep their keys.
        class _Type(QObject):
            def eventFilter(s, w, e):
                if e.type() != QEvent.KeyPress or not isinstance(w, QWidget) or w.window() is not panel:
                    return False
                if w is panel.box or panel.box.isAncestorOf(w) or isinstance(w, QLineEdit):
                    return False
                if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.MetaModifier):
                    return False
                t = e.text()
                if not ((t and t.isprintable()) or e.key() in (Qt.Key_Backspace, Qt.Key_Return, Qt.Key_Enter)):
                    return False
                panel.box.setFocus(Qt.OtherFocusReason)
                QApplication.sendEvent(panel.box, QKeyEvent(e.type(), e.key(), e.modifiers(), t, e.isAutoRepeat(), e.count()))
                return True
        self._typef = _Type(self)
        QApplication.instance().installEventFilter(self._typef)
        # B29 (2026-12-05 14:02, 'buggy when I hold the top or bottom zone to move it'): ONE application-wide filter moves the
        # window. Before, only Panel.mouseMoveEvent moved it, but Qt sends the moves to the child that got the press (tab row,
        # size switch, status labels...) and the tab row ate them -> the window moved only from a few bare pixels. Now a press on
        # any background (empty tab row, labels, stats bar, status row, margins round the chat box) moves it; buttons, tabs,
        # text and the chat box keep their clicks.
        _MOUSE = (QEvent.MouseButtonPress, QEvent.MouseMove, QEvent.MouseButtonRelease)
        class _Move(QObject):
            def eventFilter(s, w, e):
                t = e.type()
                if t not in _MOUSE or not isinstance(w, QWidget):
                    return False
                if t == QEvent.MouseButtonPress:
                    if e.button() != Qt.LeftButton or w.window() is not panel:
                        return False
                    return panel._grab(w, e)
                if getattr(panel, "_mv", None) is None and getattr(panel, "_rs", None) is None:
                    return False
                if t == QEvent.MouseMove:
                    panel._drag_to(e); return True
                if e.button() == Qt.LeftButton:
                    panel._drop_grab(e); return True
                return False
        self._movef = _Move(self)
        QApplication.instance().installEventFilter(self._movef)
        # B25: paste files / screenshots anywhere in the chat window (Ctrl+V; the chat bar handles its own paste),
        # clicking a file card opens an in-app glass preview (file_preview.py)
        import file_preview as _fp
        self.box.on_paste_files = self._paste_files
        self.preview = _fp.PreviewPanel(self, hires, self._startfile)
        QShortcut(QKeySequence(QKeySequence.Paste), self, self._paste_any)

    # ---- move by dragging the background, resize by dragging an edge or corner (B29: all through Panel._movef) ----
    EDGE = 10       # sides + corners
    EDGE_TB = 6     # top / bottom edge thin: grabbing the top or bottom zone moves the window, it doesn't resize it

    def _edges(self, pos):
        if self.big or getattr(self, "fullscr", False):
            return (False, False, False, False)
        r, m = self.rect(), self.EDGE
        l, rt = pos.x() <= m, pos.x() >= r.width() - m
        mt = m if (l or rt) else self.EDGE_TB
        return (l, pos.y() <= mt, rt, pos.y() >= r.height() - mt)

    def _bg(self, w, gp):
        """B29: is this press on window background (may move it) and not on something clickable?"""
        from PySide6.QtWidgets import QAbstractButton, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QLabel
        tb = getattr(self, "tabbar", None)
        if w is self:      # an ignored press passed up from a child: judge the widget really under the cursor
            w = self.childAt(self.mapFromGlobal(gp)) or self
        while w is not None and w is not self:
            if isinstance(w, (QAbstractButton, QAbstractScrollArea, QAbstractSlider, QAbstractSpinBox, QComboBox, QLineEdit)):
                return False
            if w is tb:
                if tb._hit(tb.mapFromGlobal(gp))[0] is not None:
                    return False                      # on a tab (or its x)
            elif "mousePressEvent" in getattr(w, "__dict__", {}):
                return False                          # patched click handler
            else:
                for c in type(w).__mro__:
                    if c.__module__.startswith(("PySide6", "shiboken")):
                        break
                    if "mousePressEvent" in c.__dict__:
                        return False                  # one of our clickable widgets (size switch, file card...)
            if isinstance(w, QLabel) and (w.textInteractionFlags() & Qt.TextSelectableByMouse or "<a " in w.text()):
                return False
            w = w.parentWidget()
        return w is self

    def _grab(self, w, e):
        gp = e.globalPosition().toPoint(); self._mv = self._rs = None
        if not self._bg(w, gp):
            return False
        ed = self._edges(self.mapFromGlobal(gp)) if w is self else (False,) * 4   # resize only where the resize cursor shows
        if any(ed):
            self._rs = (gp, self.geometry(), ed); return True
        if getattr(self, "fullscr", False):
            return False
        a = self.app      # the sphere (docked in the status row, or in the corner when big) moves in the same step
        follow = (self.big or a._ring_home is not None) and getattr(a, "_ganim", None) is None
        self._mv = (gp, self.pos(), a.ring.pos(), follow)
        log("panel grab", self.pos().x(), self.pos().y()); return True

    def _drag_to(self, e):
        if not (e.buttons() & Qt.LeftButton):        # B27: button no longer held (release lost) -> stop at once
            self._mv = self._rs = None; return
        gp = e.globalPosition().toPoint(); mv = self._mv
        if mv:     # move only: no relayout, no setHtml, no sphere animation per step
            d = gp - mv[0]; self.move(mv[1] + d)
            if mv[3]:
                self.app.ring.move(mv[2] + d)
            return
        start, g0, (l, tp, rt, b) = self._rs
        d = gp - start
        x, y, w, h = g0.x(), g0.y(), g0.width(), g0.height()
        if l: nw = max(280, w - d.x()); x += w - nw; w = nw
        if rt: w = max(280, w + d.x())
        if tp: nh = max(200, h - d.y()); y += h - nh; h = nh
        if b: h = max(200, h + d.y())
        self.setGeometry(x, y, w, h)

    def _drop_grab(self, e):
        mv, rs = self._mv, self._rs; self._mv = self._rs = None
        if mv:
            if (e.globalPosition().toPoint() - mv[0]).manhattanLength() > 3:
                a = self.app
                if not self.big:
                    save_cfg(panel_pos=[self.x(), self.y()])      # remembered, also after restart
                    if a._ring_home is not None:
                        a.dock_ring()                             # exact slot (also if it was popping in at the press)
                elif not mv[3]:
                    self.ring_to_corner()
                sb = getattr(self, "statsbar", None)
                if sb is not None:
                    sb.place()                                    # stats bar re-centres once, after the move
                log("panel moved to", self.x(), self.y())
        elif rs:   # left/top edge also moves the window: save the place too, else place_panel snapped it back
            if not self.big:
                save_cfg(qt_panel_w=self.width(), qt_panel_h=self.height(), panel_pos=[self.x(), self.y()])
            self.app.place_panel()

    def mousePressEvent(self, e):
        super().mousePressEvent(e)        # moving / resizing: Panel._movef

    def mouseMoveEvent(self, e):
        if getattr(self, "_mv", None) or getattr(self, "_rs", None):
            return
        l, tp, rt, b = self._edges(e.position().toPoint())
        self.setCursor(Qt.SizeFDiagCursor if (l and tp) or (rt and b) else Qt.SizeBDiagCursor if (rt and tp) or (l and b)
                       else Qt.SizeHorCursor if (l or rt) else Qt.SizeVerCursor if (tp or b) else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)

    def moveEvent(self, e):
        super().moveEvent(e)
        if getattr(self, "_sysmv", False):
            self.app.dock_ring()   # sphere travels with the chat
            t = getattr(self, "_mvsave", None)
            if t is None:
                t = self._mvsave = QTimer(self); t.setSingleShot(True); t.timeout.connect(self._moved_done)
            t.start(500)

    def _fg_check(self):
        """Auto-small (user 2026-12-06): big / full chat is a normal window, so a page Borg (or he) opens covers it.
        When another app's window stays in front ~0.8 s, glide to the small always-on-top chat so he still sees Borg.
        File Explorer is ignored (dragging files into the big chat). config auto_small=false turns it off."""
        try:
            if not (self.big and self.isVisible()) or self._pgeo is not None or not cfg().get("auto_small", True):
                self._fg_n = 0; return
            import ctypes, os
            u = ctypes.windll.user32; h = u.GetForegroundWindow()
            pid = ctypes.c_ulong(); u.GetWindowThreadProcessId(h, ctypes.byref(pid))
            cls = ctypes.create_unicode_buffer(64); u.GetClassNameW(h, cls, 64)
            if not h or pid.value == os.getpid() or cls.value in ("Shell_TrayWnd", "Progman", "WorkerW", "CabinetWClass",
                    "Windows.UI.Core.CoreWindow", "TopLevelWindowForOverflowXamlIsland", "NotifyIconOverflowWindow", "#32768"):
                self._fg_n = 0; return
            self._fg_n += 1
            if self._fg_n >= 2:
                self._fg_n = 0; log("auto-small: other window in front", cls.value); self.set_size("small")
        except Exception:
            log("fg_check failed", traceback.format_exc())

    def _topmost(self, on):
        import ctypes
        wh = self.windowHandle()   # Qt flag too, else Qt's raise_() puts 'always on top' back
        if wh is not None:
            wh.setFlag(Qt.WindowStaysOnTopHint, on)
        ctypes.windll.user32.SetWindowPos(int(self.winId()), -1 if on else -2, 0, 0, 0, 0, 0x13)
        QTimer.singleShot(0, self.app.ring.raise_)

    def _moved_done(self):
        self._sysmv = False
        if not self.big:
            save_cfg(panel_pos=[self.x(), self.y()])
        log("panel moved to", self.x(), self.y())

    def _adapt(self):
        """Readability (rework step 3): look at the screen just around the panel; the brighter it is, the darker the glass."""
        if not self.isVisible() or self._pgeo is not None or getattr(self.app, "_ganim", None) is not None \
                or getattr(self, "_mv", None) is not None:
            return          # never sample the screen during an animation or a move (it costs a frame)
        a = self.app
        if a._ring_home is not None and getattr(a, "_ganim", None) is None and getattr(a, "_panim", None) is None and self._pgeo is None:
            c = self.orb.mapToGlobal(self.orb.rect().center())
            if (a.ring.geometry().center() - c).manhattanLength() > 3:
                a.dock_ring()   # layout moved under the docked sphere -> snap back into its slot
        if getattr(self, "_adapt_busy", False):
            return
        try:   # sample ~36 screen pixels around the panel in a background thread (a screen grab froze frames ~65 ms, Helper 4)
            scr = QApplication.primaryScreen(); sg = scr.geometry(); g = self.geometry(); dpr = scr.devicePixelRatio(); pts = []
            for x, y, w, h in ((g.left() - 14, g.top(), 10, g.height()), (g.right() + 4, g.top(), 10, g.height()),
                               (g.left(), g.top() - 14, g.width(), 10), (g.left(), g.bottom() + 4, g.width(), 10)):
                x0, y0, x1, y1 = max(x, sg.left()), max(y, sg.top()), min(x + w, sg.right()), min(y + h, sg.bottom())
                if x1 - x0 < 4 or y1 - y0 < 4:
                    continue
                for i in range(3):
                    for j in range(3):
                        px, py = x0 + (x1 - x0) * (i + 0.5) / 3, y0 + (y1 - y0) * (j + 0.5) / 3
                        pts.append((int(sg.x() + (px - sg.x()) * dpr), int(sg.y() + (py - sg.y()) * dpr)))
        except Exception:
            log("adapt failed", traceback.format_exc()); return
        self._adapt_busy = True
        def work():
            import ctypes
            vals = []
            try:
                u, gd = ctypes.windll.user32, ctypes.windll.gdi32; hdc = u.GetDC(0)
                try:
                    for x, y in pts:
                        c = gd.GetPixel(hdc, x, y)
                        if c != 0xFFFFFFFF:
                            vals.append((0.2126 * (c & 255) + 0.7152 * ((c >> 8) & 255) + 0.0722 * ((c >> 16) & 255)) / 255)
                finally:
                    u.ReleaseDC(0, hdc)
            except Exception:
                pass
            lum = sum(vals) / len(vals) if vals else 0.75      # full screen: nothing visible around -> assume bright
            self.app.ui(lambda: self._apply_tint(lum))
        threading.Thread(target=work, daemon=True).start()

    def _apply_tint(self, lum):
        self._adapt_busy = False
        lo, hi = float(cfg().get("panel_alpha", 90)), float(cfg().get("panel_alpha_bright", 205))
        k = max(0.0, min(1.0, (lum - 0.3) / 0.45)); tgt = lo + (hi - lo) * k
        cur = getattr(self, "_tint", lo)
        if abs(tgt - cur) > 3:
            self._tint = cur + (tgt - cur) * 0.5; self.update()

    def showEvent(self, e):
        super().showEvent(e)
        if getattr(self, "_frozen", False) and getattr(self, "_pgeo", None) is None:   # shown without an opening glide
            QTimer.singleShot(0, lambda: self._pgeo is None and self._freeze(False))
        if getattr(self, "_adapt_t", None) is None:
            self._adapt_t = QTimer(self); self._adapt_t.timeout.connect(self._adapt); self._adapt_t.start(1200)
        QTimer.singleShot(50, self._adapt)
        if not self._glassed:
            glass_ui.blur_behind(self); self._glassed = True      # frosted glass: blurred colours, dark tint

    def paintEvent(self, e):
        """Frosted glass: light dark tint, soft top sheen, bright glass rim (light from the top-left)."""
        from PySide6.QtGui import QLinearGradient, QPen
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1); path = QPainterPath(); path.addRoundedRect(r, 8, 8)      # 8 = Windows 11 corner, so no blur pokes out (user 12-09)
        p.fillPath(path, QColor(6, 6, 10, int(getattr(self, "_tint", cfg().get("panel_alpha", 90)))))
        sheen = QLinearGradient(0, 0, 0, r.height() * 0.45)
        sheen.setColorAt(0, QColor(255, 255, 255, 22)); sheen.setColorAt(1, QColor(255, 255, 255, 0)); p.fillPath(path, sheen)
        rim = QLinearGradient(r.topLeft(), r.bottomRight())
        rim.setColorAt(0, QColor(255, 255, 255, 140)); rim.setColorAt(0.35, QColor(255, 255, 255, 35))
        rim.setColorAt(0.7, QColor(255, 255, 255, 20)); rim.setColorAt(1, QColor(255, 255, 255, 70))
        p.setPen(QPen(rim, 1.3)); p.drawPath(path)
        inner = QPainterPath(); inner.addRoundedRect(r.adjusted(2, 2, -2, -2), 6, 6)
        p.setPen(QPen(QColor(255, 255, 255, 18), 1)); p.drawPath(inner)
        bx = getattr(self, "box", None)
        bh = max(getattr(getattr(bx, "hov", None), "h", 0.0), getattr(bx, "prox", 0.0)) if bx is not None else 0.0
        if bx is not None and bh > 0.01 and bx.isVisible():      # chat box glow where the cursor is (user 12:58)
            from PySide6.QtCore import QPoint as _QP
            from PySide6.QtGui import QCursor as _QC
            import math as _m
            tl = bx.mapTo(self, _QP(0, 0)); br = QRectF(tl.x(), tl.y(), bx.width(), bx.height())
            cx = (self.mapFromGlobal(_QC.pos()).x() - br.left()) / max(1.0, br.width()); cx = min(1.0, max(0.0, cx))
            for grow, al in ((4.0, 14), (2.5, 22), (1.2, 40)):
                rr = br.adjusted(-grow * bh, -grow * bh, grow * bh, grow * bh)
                gr = QLinearGradient(rr.left(), 0, rr.right(), 0)
                for i in range(11):
                    x = i / 10.0; f = _m.exp(-((x - cx) / 0.42) ** 2)
                    gr.setColorAt(x, QColor(255, 226, 196, int(al * 0.55 * bh * (0.25 + 0.75 * f))))
                hp = QPainterPath(); hp.addRoundedRect(rr, 12 + grow * bh, 12 + grow * bh)
                p.setPen(Qt.NoPen); p.setBrush(gr); p.drawPath(hp)
        st = getattr(self.app, "state", "ready")          # bottom glow in the state colour (user 2026-12-05 11:57)
        on_ = st in ("listening", "thinking", "speaking", "hearing") and not getattr(self, "_frozen", False)
        if on_ and not getattr(self, "_glow_was", False):      # user 12-07: glow rises from the bottom, growing stronger (~0.6 s)
            self._glow_was = True; self._glow_k = 0.0
            def _rise():
                from PySide6.QtCore import QVariantAnimation, QEasingCurve
                a_ = getattr(self, "_glow_an", None)
                if a_ is not None:
                    a_.stop()
                a_ = self._glow_an = QVariantAnimation(self); a_.setDuration(int(cfg().get("glow_rise_ms", 600)))
                a_.setEasingCurve(QEasingCurve.OutCubic); a_.setStartValue(0.0); a_.setEndValue(1.0)
                a_.valueChanged.connect(lambda v: (setattr(self, "_glow_k", float(v)), self.update()))
                a_.start()
            QTimer.singleShot(0, _rise)
        elif not on_ and getattr(self, "_glow_was", False):      # user 12-07: same rise played backwards - sinks + fades (~0.6 s)
            self._glow_was = False
            if getattr(self, "_frozen", False):
                self._glow_k = 0.0
            else:
                k0 = float(getattr(self, "_glow_k", 1.0))
                def _sink():
                    from PySide6.QtCore import QVariantAnimation, QEasingCurve
                    a_ = getattr(self, "_glow_an", None)
                    if a_ is not None:
                        a_.stop()
                    a_ = self._glow_an = QVariantAnimation(self); a_.setDuration(int(cfg().get("glow_rise_ms", 600) * max(0.2, k0)))
                    a_.setEasingCurve(QEasingCurve.InCubic); a_.setStartValue(k0); a_.setEndValue(0.0)
                    a_.valueChanged.connect(lambda v: (setattr(self, "_glow_k", float(v)), self.update()))
                    a_.start()
                QTimer.singleShot(0, _sink)
        if on_:
            self._glow_st = st
        k_ = getattr(self, "_glow_k", 1.0)
        if k_ > 0.01 and (on_ or (getattr(self, "_glow_st", None) and not getattr(self, "_frozen", False))):
            c = QColor(glass_ui.COLORS.get(st if on_ else self._glow_st, "#ff9a1f")); hb = min(150, r.height() * 0.3) * k_
            g = QLinearGradient(0, r.bottom(), 0, r.bottom() - hb)
            c = c.darker(115); c.setAlpha(int(120 * k_)); g.setColorAt(0, c); c.setAlpha(int(40 * k_)); g.setColorAt(0.45, c); c.setAlpha(0); g.setColorAt(1, c)
            p.save(); p.setClipPath(path); p.fillRect(QRectF(r.left(), r.bottom() - hb, r.width(), hb), g); p.restore()
            ln = QLinearGradient(r.left(), 0, r.right(), 0); c.setAlpha(0); ln.setColorAt(0, c); c.setAlpha(int(240 * k_)); ln.setColorAt(0.5, c); c.setAlpha(0); ln.setColorAt(1, c)
            bl = QPainterPath(); bl.addRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            p.save(); p.setClipRect(QRectF(r.left(), r.bottom() - 20, r.width(), 22)); p.setPen(QPen(ln, 2)); p.drawPath(bl); p.restore()

    def changeEvent(self, e):
        super().changeEvent(e)
        if e.type() == e.Type.ActivationChange and self.isActiveWindow():
            QTimer.singleShot(0, self.app.ring.raise_)

    def event(self, e):
        # user 12-11 02:13: if Qt ever rebuilds the panel's native window (new HWND), the blur + Win32 setup is lost
        # and the glass turns see-through - put the frosted glass back on the new window.
        if e.type() == e.Type.WinIdChange and getattr(self, "_glassed", False):
            QTimer.singleShot(0, lambda: (glass_ui.blur_behind(self), log("panel HWND rebuilt - glass re-applied")))
        return super().event(e)

    def _quit_click(self):
        """Power button (user 2026-12-07): 1st click asks, 2nd click within 4 s quits the whole app + AI engine."""
        import time as _t
        from PySide6.QtWidgets import QToolTip
        from PySide6.QtGui import QCursor
        if _t.time() - getattr(self, "_quit_arm", 0) > 4:
            self._quit_arm = _t.time()
            QToolTip.showText(QCursor.pos(), ("Borg is working - " if getattr(self.app, "busy", False) else "")
                              + "Quit Borg? Click again to quit"); return
        self._quit_arm = 0; self.app.quit_all()

    MODELS = (("claude-opus-5-5", "Opus 5.5"), ("claude-sonnet-5-5", "Sonnet 5.5"), ("claude-haiku-5-5", "Haiku 5.5"), ("claude-opus-5-6", "Opus 5.6"))

    def model_ui(self):
        c = cfg(); m = c.get("model", "claude-opus-5-5")
        self.model_b.setText(dict(self.MODELS).get(m, m)); self.effort_b.setText(c.get('effort', 'medium'))

    def _model_menu(self, kind):
        from PySide6.QtWidgets import QMenu
        c = cfg(); mn = QMenu(self)
        mn.setStyleSheet("QMenu{background:#1b1e24;color:#e6e9ef;border:1px solid #3a3f4a;font:9pt 'Segoe UI'}"
                         "QMenu::item{padding:4px 18px}QMenu::item:selected{background:#ff9f43;color:#111}QMenu::item:disabled{color:#666}")
        def add(label, on, fn, ok=True):
            act = mn.addAction(label, fn); act.setCheckable(True); act.setChecked(on); act.setEnabled(ok)
        if kind == "model":
          for mid, nm in self.MODELS:
              add(nm, c.get("model", "claude-opus-5-5") == mid, lambda m=mid: self.app.pick_model(model=m))
        else:
          for e in ("low", "medium", "high", "xhigh", "max"):
              add(e, c.get("effort", "medium") == e, lambda e=e: self.app.pick_model(effort=e))
        b = self.model_b if kind == "model" else self.effort_b
        pt = b.mapToGlobal(b.rect().topLeft()); pt.setY(pt.y() - mn.sizeHint().height()); mn.exec(pt)   # opens upward

    def _refresh_app(self):
        """Refresh button (user 2026-12-05 23:02): restart the app via restart_bg.ps1 (hidden). While Borg is busy
        the first click only warns; a second click within 4 s restarts anyway (never cut a job by accident)."""
        import subprocess, time as _t
        from PySide6.QtWidgets import QToolTip
        from PySide6.QtGui import QCursor
        # user 12-11: ONE click = restart now, even while busy; chat stays open (no sphere), new app reopens it in place
        if getattr(self, "restarting", False):   # user 12-16: double-click / auto restart already under way -> only one restart
            return
        self.restarting = True
        log("refresh button: restarting now")
        save_cfg(chat_size="full" if self.fullscr else "big" if self.big else "small")
        self.meta("Restarting...")
        here = os.path.dirname(os.path.abspath(__file__))
        QTimer.singleShot(100, lambda: subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy",
                          "Bypass", "-File", os.path.join(here, "restart_bg.ps1"), "-Quick", "-Now"], cwd=here, creationflags=0x08000000))

    def toggle_big(self):
        QTimer.singleShot(650, self.app._edge_refresh)     # edge glow follows the chat size
        """Going small from big: the tool circles first slide right and merge into the tools button (~350 ms)."""
        st = self.tstrip
        self._toggle_big_now()      # user 2026-12-05 13:43: circles stay in every size, no fold into a tools button
        save_cfg(chat_size="big" if self.big else "small")   # reopen / restart in this size (user 2026-12-06)

    # ---- live token label (user 2026-12-05): the number rolls smoothly to each new value, "+N" = this request ----
    def tok_target(self, c, req):
        self._tk_goal, self._tk_req = float(c), int(req)
        if not hasattr(self, "_tk_val"):
            self._tk_val = float(c); self._tk_paint()
        if abs(self._tk_goal - self._tk_val) >= 1 and not getattr(self, "_tk_t", None):
            self._tk_t = QTimer(self); self._tk_t.timeout.connect(self._tk_step); self._tk_t.start(30)
        elif not getattr(self, "_tk_t", None):
            self._tk_paint()

    def _tk_step(self):
        d = self._tk_goal - self._tk_val
        self._tk_val += d * 0.12 if abs(d) > 8 else d
        if abs(self._tk_goal - self._tk_val) < 1:
            self._tk_val = self._tk_goal; self._tk_t.stop(); self._tk_t = None
        self._tk_paint()

    def _tk_roll(self, lb, prev, cur):
        """Slot-machine roll (user 2026-12-05): changed digits slide up and out, the new ones come up from below."""
        import time as _t
        from PySide6.QtGui import QPainter, QColor
        if not getattr(lb, "_roll_on", False):
            lb._roll_on = True
            def pe(e, lb=lb):
                p = QPainter(lb); p.setRenderHint(QPainter.TextAntialiasing); p.setFont(lb.font())
                p.setPen(QColor((getattr(self, "_tk_col", None) or ("#ff9f43",))[0])); fm = p.fontMetrics()
                cur, prev = lb.text(), getattr(lb, "_prev", "")
                pr = min(1.0, (_t.perf_counter() - getattr(lb, "_t0", 0)) / 0.32); ez = 1 - (1 - pr) ** 3
                h = lb.height(); base = int((h + fm.ascent() - fm.descent()) / 2); x = lb.width() - fm.horizontalAdvance(cur)
                p.setClipRect(lb.rect())
                for i, ch in enumerate(cur):
                    j = len(cur) - 1 - i; pch = prev[len(prev) - 1 - j] if j < len(prev) else ""
                    if pr >= 1 or ch == pch:
                        p.drawText(x, base, ch)
                    else:
                        if pch:      # old digit rises out of the top, fading out
                            p.setOpacity(1 - ez); p.drawText(x, int(base - ez * h * 0.8), pch)
                        p.setOpacity(ez); p.drawText(x, int(base + (1 - ez) * h * 0.8), ch); p.setOpacity(1.0)   # new one rises in, fading in
                    x += fm.horizontalAdvance(ch)
                p.end()
                if pr >= 1 and getattr(lb, "_an", None):
                    lb._an.stop()
            lb.paintEvent = pe
            lb._an = QTimer(lb); lb._an.timeout.connect(lb.update)
        lb._prev, lb._t0 = prev, _t.perf_counter(); lb._an.start(16)

    def _tk_paint(self):
        c = int(self._tk_val); req = getattr(self, "_tk_req", 0); lb = self.tok_lbl
        col = "#ff2e63" if c >= 300000 else "#ff6a3d" if c >= 150000 else "#ff9f43"
        k = lambda n: (f"{n // 1000:,}k".replace(",", " ") if n >= 1000 else str(n))   # thousands only: 35k, 36k ... 1 250k
        txt = f"{k(c)} TKNS"     # no "+N used"; "TKNS" not "tokens" (user 2026-12-05 12:18)
        if lb.text() != txt:
            self._tk_roll(lb, lb.text(), txt); lb.setText(txt)
        sty = (col, getattr(self, "_tk_pt", 8.5))
        if getattr(self, "_tk_col", None) != sty:
            self._tk_col = sty; lb.setStyleSheet(f"color:{col};background:transparent;font:bold {sty[1]}pt 'Segoe UI'")
        lb.show()

    # ---- Shards pane (user 2026-12-05): slides out of the left edge; the chat text re-wraps once (not per frame) ----
    def _shards_rect(self, x=None):
        from PySide6.QtCore import QRect
        g = self._mid.geometry(); w = min(self.shards.W, max(200, int(self.width() * 0.42)))
        return QRect(g.x() if x is None else x, g.y(), w, max(80, g.height()))

    def _place_shards(self):
        if self.shards_open and self._shan is None and not getattr(self, "_frozen", False):
            r = self._shards_rect(); self.shards.setGeometry(r)
            if self._shsp.width() != r.width() + 8:
                self._shsp.setFixedWidth(r.width() + 8)

    def _steps_rect(self, x=None):
        from PySide6.QtCore import QRect
        g = self._mid.geometry(); return QRect(g.x() + 2 if x is None else x, g.y() + 4, self.stepsp.wnow(), min(self.stepsp.hnow(), g.height() - 8))

    def _place_steps(self, anim=False):
        """anim = hide/show arrow or step click: glide to the new size (user 12-11); resize = snap."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        if not getattr(self, "_st_on", False) or self._stan is not None:
            return
        pn, sp, r1 = self.stepsp, self._stsp, self._steps_rect(); s1 = r1.width() + 14
        if not anim:
            pn.setGeometry(r1); sp.setFixedWidth(s1); return
        r0, s0 = pn.geometry(), sp.width(); an = self._stan = QVariantAnimation(self)
        an.setDuration(int(cfg().get("steps_anim_ms", 280))); an.setEasingCurve(QEasingCurve.InOutCubic); an.setStartValue(0.0); an.setEndValue(1.0)
        def step(v):
            pn.setGeometry(r1.x(), r1.y(), int(r0.width() + (r1.width() - r0.width()) * v), int(r0.height() + (r1.height() - r0.height()) * v))
            sp.setFixedWidth(int(s0 + (s1 - s0) * v))
        def fin():
            self._stan = None; self._place_steps()   # catch a resize that happened mid-glide
        an.valueChanged.connect(step); an.finished.connect(fin); an.start()

    def _poll_steps(self):
        st = file_steps()
        if st and st != self.stepsp.steps:
            self.set_steps(st)

    def set_steps(self, st=None):
        """Steps of the current job (user 12-11): slide in from the left like Shards; out when a turn has none, on another
        tab, or while Shards is open (both on the left pushed the text twice). st=None = re-check with the same list."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        st = self.stepsp.steps if st is None else st; self.stepsp.set(st)
        on = bool(st) and not self.shards_open and getattr(self.tabbar, "cur", "borg") == "borg"
        if on == getattr(self, "_st_on", False):
            return
        self._st_on = on; st = on
        if self._stan is not None:
            self._stan.stop(); self._stan = None
        sp, pn = self._stsp, self.stepsp; end = self._steps_rect(); x_out = -StepsPane.WIDE - 8
        if st:
            if not pn.isVisible():
                pn.setGeometry(x_out, end.y(), end.width(), end.height())
            pn.show(); pn.raise_()
        x0, s0 = pn.x(), sp.width(); x1, s1 = (end.x(), end.width() + 14) if st else (x_out, 0)
        an = self._stan = QVariantAnimation(self); an.setDuration(int(cfg().get("shards_anim_ms", 650)))
        an.setEasingCurve(QEasingCurve.InOutCubic); an.setStartValue(0.0); an.setEndValue(1.0); hires(True)
        def step(v):
            pn.setGeometry(int(round(x0 + (x1 - x0) * v)), end.y(), end.width(), end.height()); sp.setFixedWidth(int(round(s0 + (s1 - s0) * v)))
        def fin():
            hires(False); self._stan = None
            if not self._st_on:
                pn.hide()
        an.valueChanged.connect(step); an.finished.connect(fin); an.start()

    def toggle_shards(self, open_=None):
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        from PySide6.QtWidgets import QTextEdit
        op = (not self.shards_open) if open_ is None else bool(open_)
        if op == self.shards_open or getattr(self, "_frozen", False):
            return
        if op and not self.big:      # small chat is too short: grow to big first, then Shards slides out
            self.toggle_big(); QTimer.singleShot(int(cfg().get("panel_anim_ms", 400)) + 350, lambda: self.big and self.toggle_shards(True)); return
        self.shards_open = op; self.shard_b.on = op; self.shard_b.update(); self.set_steps()
        if self._shan is not None:
            self._shan.stop(); self._shan = None
        end = self._shards_rect(); W = end.width(); x_in, x_out = end.x(), -W - 4
        sh, sp = self.shards, self._shsp
        views = [v for v in (self.text, self.hview, self.lview) if v.isVisible()]
        if op:
            self.shards.reload()
            if not sh.isVisible():
                sh.setGeometry(x_out, end.y(), W, end.height())
            sh.show(); sh.raise_()
        x0, s0 = sh.x(), sp.width(); x1, s1 = (x_in, W + 8) if op else (x_out, 0)
        an = self._shan = QVariantAnimation(self); an.setDuration(int(cfg().get("shards_anim_ms", 650)))
        an.setEasingCurve(QEasingCurve.InOutCubic); an.setStartValue(0.0); an.setEndValue(1.0); hires(True)
        def step(v):
            sh.setGeometry(int(round(x0 + (x1 - x0) * v)), end.y(), W, end.height())
            sp.setFixedWidth(int(round(s0 + (s1 - s0) * v)))
        def fin():
            hires(False); self._shan = None
            if self.shards_open:
                self._place_shards()
            else:
                sh.hide(); sp.setFixedWidth(0)
        an.valueChanged.connect(step); an.finished.connect(fin); an.start(); log("shards:", "open" if op else "closed")

    def _anim_geo(self, target, then=None, ms=None, dock=True, unfreeze=True):
        """Every size / place change of the chat glides (user 2026-12-04: interface changes always animate, never jump).
        The docked sphere fades out at the start and pops in at its new slot at the end; the chat re-renders once at the end."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve, QRect, QPropertyAnimation
        old = getattr(self, "_pgeo", None)
        if old is not None:
            old.stop(); self._pgeo = None
        a = self.app; g0 = QRect(self.geometry()); target = QRect(target)
        if not self.isVisible() or g0 == target:
            self.setGeometry(target)
            if then:
                then()
            return
        r = a.ring
        if dock and a._ring_home is not None and r.isVisible() and r.windowOpacity() > 0.05:
            rf = self._rfade = QPropertyAnimation(r, b"windowOpacity", self); rf.setDuration(140); rf.setStartValue(r.windowOpacity()); rf.setEndValue(0.0); rf.start()
        self._freeze(True); self._ft = []
        if not getattr(self, "_hr", False):
            self._hr = True; hires(True)
        an = QVariantAnimation(self); an.setDuration(int(ms or cfg().get("panel_anim_ms", 400))); an.setEasingCurve(QEasingCurve.OutCubic)
        an.setStartValue(0.0); an.setEndValue(1.0)
        def step(v):
            self._ft.append(time.perf_counter())
            L = lambda p, q: int(round(p + (q - p) * v))
            self.setGeometry(L(g0.x(), target.x()), L(g0.y(), target.y()), L(g0.width(), target.width()), L(g0.height(), target.height()))
        def fin():
            self._pgeo = None; self.setGeometry(target)
            if getattr(self, "_hr", False):
                self._hr = False; hires(False)
            if unfreeze:
                self._freeze(False)      # (closing: stays frozen while hidden - showEvent / next open restores it)
            if self._rpend_anim:
                self._rpend_anim = False; self._render_now()
            if dock and self.isVisible():   # sphere pops in only after glass + content have settled (no heavy work on its frames)
                QTimer.singleShot(170, lambda: self.isVisible() and self._pgeo is None and a.dock_ring(True))
            if then:
                then()
        an.valueChanged.connect(step); an.finished.connect(fin); self._pgeo = an
        QTimer.singleShot(0, lambda: self._pgeo is an and an.start())   # hiding the content happens before the first moving frame

    def _freeze(self, on):
        """During a size animation the text keeps its wrapping (no re-wrap every frame = fluid) and the glass may shrink
        below its normal minimum (grow out of / shrink into the sphere). Restored once at the end."""
        from PySide6.QtWidgets import QLayout
        if on == getattr(self, "_frozen", False):
            return
        self._frozen = on; lay = self.layout()
        if on:      # only the glass shell animates (user 2026-12-04: text lagged) - content hidden, no relayout per frame
            fw = QApplication.focusWidget()
            self._hid = [w for w in self.findChildren(QWidget, options=Qt.FindDirectChildrenOnly) if w.isVisible()]
            self._hfocus = fw if fw is not None and self.isAncestorOf(fw) else None
            for w in self._hid:
                w.hide()
            lay.setEnabled(False); lay.setSizeConstraint(QLayout.SetNoConstraint); self.setMinimumSize(0, 0)
        else:
            lay.setSizeConstraint(QLayout.SetDefaultConstraint); lay.setEnabled(True); lay.activate()
            ws, self._hid = getattr(self, "_hid", []), []
            for w in ws:
                w.show()
            if self._hfocus is not None:
                self._hfocus.setFocus()
            if self.isVisible() and self.windowOpacity() > 0.05 and ws:
                self._fade_content(ws)
            self.update()      # user 12-07: repaint the whole bottom glow at once (was only behind the shown widgets = red boxes, then a jump)

    def _fade_content(self, ws):
        """Content comes back with a short fade (~150 ms) once the glass has its final size."""
        from PySide6.QtCore import QVariantAnimation
        from PySide6.QtWidgets import QGraphicsOpacityEffect
        effs = []
        for w in ws:
            e = QGraphicsOpacityEffect(w); e.setOpacity(0.0); w.setGraphicsEffect(e); effs.append(e)
        a = self._cfade = QVariantAnimation(self); a.setDuration(150); a.setStartValue(0.0); a.setEndValue(1.0)
        a.valueChanged.connect(lambda v: [e.setOpacity(float(v)) for e in effs])
        a.finished.connect(lambda: ([w.setGraphicsEffect(None) for w in ws], setattr(self, "_cfade", None)))
        a.start()

    def _toggle_big_now(self, geo=True):
        """Big chat mode: the glass panel fills most of the screen, big text, sphere in its corner."""
        a = self.app
        if not hasattr(self, "_css"):
            self._css = (self.title.styleSheet(), self.text.styleSheet(), self.box.styleSheet())
        t, x, b = self._css
        self.big = not self.big
        if self.big:
            self._small_ring = a.ring.pos()
            scr = QApplication.primaryScreen().availableGeometry()
            self.title.setStyleSheet(t.replace("10pt", "13pt"))
            self.text.setStyleSheet(x.replace("10.5pt", "13pt").replace("'Segoe UI'", "'Segoe UI Variable Text','Segoe UI'"))
            self.status.setStyleSheet("color:#e6e9ef;font:11pt 'Segoe UI'"); self.stats.setStyleSheet("color:#d6d8e0;font:10.5pt 'Segoe UI'"); self._tk_pt = 10.5; hasattr(self, '_tk_val') and self._tk_paint()
            self.box.setStyleSheet(b.replace("10pt", "11.5pt").replace("padding:7px 10px", "padding:6px 12px").replace("border-radius:12px", "border-radius:14px"))
            self.layout().setContentsMargins(30, 18, 24, 20)
            self._topmost(False)   # big chat = normal window: files can be dragged in from folders
            self.box.setMaximumWidth(self.box.fontMetrics().averageCharWidth() * 95)   # ~70-75 chars per line (readability studies)
            for b_ in self.rbtns:
                b_.setFixedSize(40, 40)
            self.box.set_inner(self.dict_b, 30)
            self.tstrip.show(); self.helper.setFont(QFont("Segoe UI", 10)); self.helper.setFixedHeight(22)
            self.clip_b.hide(); self.shard_b.show(); self.tstrip.set_small(False); self.tabbar.set_big(True)
            self._slot(True)
            if geo:
                self._anim_geo(self._big_rect())
        else:
            self.title.setStyleSheet(t); self.text.setStyleSheet(x); self.box.setStyleSheet(b)
            self.status.setStyleSheet("color:#e6e9ef;font:9pt 'Segoe UI'"); self.stats.setStyleSheet("color:#d6d8e0;font:8.5pt 'Segoe UI'"); self._tk_pt = 8.5; hasattr(self, '_tk_val') and self._tk_paint()
            self.layout().setContentsMargins(12, 8, 10, 10)
            self._slot(False); self.fullscr = False; self._topmost(True); self.box.setMaximumWidth(16777215)
            for b_ in self.rbtns:
                b_.setFixedSize(34, 34)
            self.box.set_inner(self.dict_b, 26)
            self.tstrip.show(); self.tstrip.set_small(True); self.helper.setFont(QFont("Segoe UI", 8)); self.helper.setFixedHeight(18)
            self.clip_b.hide(); self.shard_b.hide(); self.tabbar.set_big(False)   # small: call notes + record only (user 2026-12-05)
            self.shards_open and self.toggle_shards(False)
            if geo:
                self._anim_geo(a._panel_rect())
        self.full_b.sync(); self._render(); self.update()

    def _toggle_code(self):
        save_cfg(show_code=self.code_b.isChecked()); self._code_style(); self._render()

    def _code_style(self):
        """</> button: pulses orange while Borg works (on or off); glowing = code shown."""
        import math
        busy = bool(getattr(getattr(self, "app", None), "busy", False)); on = self.code_b.isChecked()
        self._pulse = (self._pulse + 0.16) if busy else 0.0
        k = (0.5 + 0.5 * math.sin(self._pulse)) if busy else 0.0
        if (on, round(k, 2)) != getattr(self, "_code_last", None):
            self._code_last = (on, round(k, 2)); self.code_b.on = on; self.code_b.pulse = k * 0.9; self.code_b.update()

    def cycle_view(self):
        if not self.big:
            self.toggle_big()
        elif not self.fullscr:
            self.full_screen()
        else:
            self.toggle_big()

    def _big_rect(self):
        scr = QApplication.primaryScreen().availableGeometry(); mx, my = int(scr.width() * 0.07), int(scr.height() * 0.07)
        return scr.adjusted(mx, my, -mx, -my)

    def set_size(self, lv):
        """Size switch: go straight to small / big / full screen (one smooth glide each)."""
        cur = "full" if self.fullscr else "big" if self.big else "small"
        if lv == cur:
            return
        if lv == "small":
            self.toggle_big()
        elif lv == "full":
            self.full_screen()
        elif not self.big:
            self.toggle_big()
        else:              # full -> big
            self.fullscr = False; self.full_b.sync(); self._anim_geo(self._big_rect()); save_cfg(chat_size="big")

    def full_screen(self):
        QTimer.singleShot(650, self.app._edge_refresh)
        """Chat takes the whole PC screen (user 2026-12-03 22:13)."""
        if not self.big:
            self._toggle_big_now(geo=False)      # one glide straight to full screen (tool circles unfold right away)
        self.fullscr = True; self.full_b.sync(); save_cfg(chat_size="full")
        self.raise_(); self._anim_geo(QApplication.primaryScreen().availableGeometry())   # above the taskbar, else it hides the bottom row

    def ring_to_corner(self, anim=False):
        self.app.dock_ring(anim)

    def _slot(self, big):
        """Room in the status row for the docked sphere (small chat ~60 %, big chat / full screen ~80 % of his size)."""
        d = int(self.app.home_d * self.app._dock_scale(big)); self.orb.setFixedSize(d + 6, d + 4)

    def _mic_or_stop(self):
        a = self.app
        if a.state == "speaking" or a.speaker.busy():
            a.stop_voice()
        else:
            a.mic_button()

    def open_tools(self):
        self.app.tools_ring()

    def toggle_mute(self):
        m = not cfg().get("mute"); save_cfg(mute=m); self.mute_b.set_icon("mute" if m else "speaker")
        if m:
            self.app.stop_voice()

    # ---- helper tabs (context/helpers/<id>.json + .md, written by scripts/helper_status.py) ----
    def _poll_helpers(self):
        d = HELPERS; items = []; now = time.time(); actv = {}
        try:
            files = sorted(d.glob("*.json"), key=lambda f: f.stat().st_ctime) if d.exists() else []
        except OSError:
            files = []
        for f in files:
            hid = f.stem
            if hid == "closed":
                continue          # context/helpers/closed.json = closed tabs (B22), not a helper
            try:
                st = json.loads(f.read_text(encoding="utf-8-sig")); mt = f.stat().st_mtime
            except Exception:
                continue
            ts = float(st.get("ts") or mt); act = bool(st.get("active")) and now - ts < 180
            if act:
                actv[hid] = ts
            if hid in self._closed:
                if act and ts > self._closed[hid]:
                    del self._closed[hid]; self._save_closed()      # same helper started a new job -> its tab comes back
                else:
                    continue
            if not act and now - mt > 24 * 3600:
                continue          # old finished helpers don't come back after a day
            ac = float(cfg().get("helper_autoclose_min", 10) or 0)
            if ac > 0 and not act and now - ts > ac * 60 and hid != self.tabbar.cur:
                self._closed[hid] = now; self._save_closed()    # finished > N min and not being read: tab closes itself
                log("helper tab auto-closed:", hid); continue    # (report stays in context/helpers; new job -> tab returns)
            items.append((hid, str(st.get("display") or hid)[:24], act))
        if self._lib_open:
            items.append(("library", "Library", False))
        self.app.ring.set_helpers(actv)      # helpers/doctors/agents show in the sphere as small coloured diamonds
        self.tabbar.set_helpers(items)
        if self.tabbar.cur not in ("borg", "cyber"):
            if not any(i[0] == self.tabbar.cur for i in items):
                self.show_tab("borg")
            elif self.tabbar.cur == "library":
                self._render_library()
            else:
                self._render_helper()

    def show_tab(self, hid):
        prev = self.tabbar.cur; self.tabbar.cur = hid; self.tabbar.update()
        if getattr(self, "tabrow", None) is not None:
            self.tabrow.toggle(False); self.tabrow.sync()      # picking a tab folds the second row
        if hid == "borg":
            self.hview.hide(); self.lview.hide(); self.text.show(); self._jump_vis()
        elif hid == "cyber":
            self.hview.setStyleSheet(self.text.styleSheet()); self.text.hide(); self.lview.hide(); self.jump_b.hide(); self.hview.show()
            self._cysig = None; self._render_cyber(force=True)
            if getattr(self, "_cyt", None) is None:
                self._cyt = QTimer(self); self._cyt.timeout.connect(lambda: self.tabbar.cur == "cyber" and self._render_cyber())
            self._cyt.start(1000)
        elif hid == "library":
            self.lview.setStyleSheet(self.text.styleSheet()); self.text.hide(); self.hview.hide(); self.jump_b.hide(); self.lview.show()
            self._render_library(force=True)
            if prev != hid and not getattr(self, "_frozen", False):
                self._fade_content([self.lview])
        else:
            self.hview.setStyleSheet(self.text.styleSheet()); self.text.hide(); self.lview.hide(); self.hview.show()
            self._render_helper(force=True)
        self.update(); QTimer.singleShot(30, self.update)   # whole glass repainted (else parts of the panel stayed see-through, B18)
        self.set_steps(); log("tab:", hid)

    # B22: closed tabs are remembered across restarts (context/helpers/closed.json = {helper id: time closed})
    def _load_closed(self):
        try:
            d = json.loads((HELPERS / "closed.json").read_text(encoding="utf-8-sig"))
            return {str(k): float(v) for k, v in d.items()} if isinstance(d, dict) else {}
        except Exception:
            return {}

    def _save_closed(self):
        try:
            HELPERS.mkdir(parents=True, exist_ok=True)
            (HELPERS / "closed.json").write_text(json.dumps(self._closed), encoding="utf-8")
        except OSError:
            log("closed tabs not saved", traceback.format_exc())

    # ---- Library inside the app (user 2026-12-05): context/projects/<name>/ = notes.md + files; no Explorer window ----
    def open_library(self, project=""):
        self._lib_open, self._lib = True, project
        if not self.isVisible():
            self.app.toggle_panel()
        self._poll_helpers(); self.show_tab("library")

    def _lib_root(self):
        return CTX / "projects"

    def _hlink(self, url):   # .log -> full-page live log inside Cyberspace (user 12-11); other links as before
        import subprocess; from PySide6.QtGui import QDesktopServices
        if url.toString() == "cy:back" or (url.isLocalFile() and url.toLocalFile().endswith(".log")):   # log full-page inside Cyberspace, live (user 12-11)
            self._cyterm = None if url.toString() == "cy:back" else Path(url.toLocalFile()); self._render_cyber(force=True)
        else:
            QDesktopServices.openUrl(url)

    def _lib_link(self, url):
        s = url.toString(); log("library link:", s)
        if not s.startswith("lib:"):
            from PySide6.QtGui import QDesktopServices
            QDesktopServices.openUrl(url); return
        kind, _, arg = s[4:].partition(":")
        if kind == "home":
            self._lib = ""
        elif kind == "p" and arg.isdigit() and int(arg) < len(getattr(self, "_lib_names", [])):
            self._lib = self._lib_names[int(arg)]
        elif kind == "f" and arg.isdigit() and int(arg) < len(getattr(self, "_lib_files", [])):
            self._startfile(str(self._lib_files[int(arg)])); return       # default app (Word, Photos, player...)
        elif kind == "ask":
            self.box.setText(arg and f"open project {self._lib}" or "new project "); self.app._type_focus(); return
        self._render_library(force=True)
        if not getattr(self, "_frozen", False):
            self._fade_content([self.lview])

    def _place_lib_btns(self):
        b = getattr(self, "lib_btns", None)
        if not b:
            return
        show = ("back", "ask") if self._lib else ("new",)
        x = self.lview.width() - 12; pt = 10.0 if self.big else 8.5
        for k in ("new", "ask", "back"):
            w = b[k]
            if k in show:
                if abs(w.font().pointSizeF() - pt) > 0.01:
                    w.set_font_pt(pt)
                x -= w.width(); w.move(x, 2); w.show(); x -= 4
            else:
                w.hide()

    def _render_library(self, force=False):
        root = self._lib_root(); proj = root / self._lib if self._lib else None
        if proj is not None and not proj.is_dir():
            self._lib, proj = "", None
        try:
            base = proj or root
            sig = (self._lib, self.big, tuple((f.name, f.stat().st_mtime) for f in sorted(base.iterdir()))) if base.exists() else (self._lib, self.big)
        except OSError:
            sig = None
        if sig == self._lib_sig and not force:
            return
        self._lib_sig = sig; fs = "10.5pt" if self.big else "9pt"
        org, dim, txt = "#ff9f43", "#8a919c", "#f2f2f7"
        a = lambda href, label, col=org: f"<a href='{href}' style='color:{col};text-decoration:none'>{label}</a>"
        out = []
        if proj is None:
            names = sorted(d.name for d in root.iterdir() if d.is_dir()) if root.exists() else []
            self._lib_names = names
            out.append(f"<p style='margin:9px 0 10px 0'><span style='color:{org};font-weight:600'>Library</span>"
                       f"<span style='color:{dim}'> &nbsp;{len(names)} project{'s' if len(names) != 1 else ''}</span></p>")
            if not names:
                out.append(f"<p style='color:{dim}'>No projects yet. Click 'New project' "
                           f"(or say 'new project &lt;name&gt;').</p>")
            for i, n in enumerate(names):
                d = root / n; nf = sum(1 for f in d.iterdir() if f.is_file() and f.name != "notes.md")
                first = ""
                try:
                    first = next((l.strip("# ").strip() for l in (d / "notes.md").read_text(encoding="utf-8-sig").splitlines()
                                  if l.strip() and not l.startswith("# ")), "")
                except OSError:
                    pass
                out.append(f"<p style='margin:8px 0 0 6px'>{a(f'lib:p:{i}', '&#9656; ' + html.escape(n))}"
                           f"<span style='color:{dim};font-size:{fs}'> &nbsp;{nf} file{'s' if nf != 1 else ''}</span></p>")
                if first:
                    out.append(f"<p style='margin:1px 0 0 22px;color:#c9ced8;font-size:{fs}'>{html.escape(first[:140])}</p>")
        else:
            out.append(f"<p style='margin:{40 if self.big else 34}px 0 8px 0'>"
                       f"<span style='color:{org};font-weight:600'>{html.escape(self._lib)}</span></p>")
            try:
                notes = (proj / "notes.md").read_text(encoding="utf-8-sig")
            except OSError:
                notes = ""
            for ln in notes.splitlines()[:400]:
                if ln.startswith("#"):
                    out.append(f"<p style='margin:10px 0 2px 0'><span style='color:{org};font-weight:600'>{html.escape(ln.lstrip('# '))}</span></p>")
                elif ln.strip():
                    out.append(f"<p style='margin:2px 0 0 6px;color:{txt}'>{self._md(ln)}</p>")
            if not notes.strip():
                out.append(f"<p style='color:{dim}'>(no notes.md yet)</p>")
            files = sorted((f for f in proj.rglob("*") if f.is_file() and f.name != "notes.md"), key=lambda f: str(f).lower())[:300]
            self._lib_files = files
            out.append(f"<p style='margin:14px 0 4px 0'><span style='color:{org};font-weight:600'>Files</span>"
                       f"<span style='color:{dim}'> &nbsp;{len(files)} &middot; click = open</span></p>")
            for i, f in enumerate(files):
                rel = html.escape(str(f.relative_to(proj)))
                out.append(f"<p style='margin:3px 0 0 6px'><span style='color:{dim}'>&#9643;</span> {a(f'lib:f:{i}', rel, '#e6e6ea')}</p>")
        sb = self.lview.verticalScrollBar(); v = sb.value() if not force else 0
        self.lview.setHtml("".join(out)); sb.setValue(v); self._place_lib_btns(); self.update()

    def _render_cyber(self, force=False):
        """Cyberspace page (user 12-09): live view of what the app itself is doing = tail of hotkey.log, newest at the bottom."""
        f = HERE / "hotkey.log"
        try:
            st = f.stat(); sig = (st.st_mtime, st.st_size, self.big)
        except OSError:
            st, sig = None, None
        # Terminal (user 12-11): newest background run log context\run\*.log, shown live under the app log
        rl = max(CTX.glob("run/*.log"), key=lambda q: q.stat().st_mtime, default=None)
        ct = getattr(self, "_cyterm", None)
        if ct:   # full-page terminal view: only this log, same look
            rl, st = ct, None
        sig = (sig, rl and (rl, rl.stat().st_mtime if rl.exists() else 0), ct)
        if sig == getattr(self, "_cysig", None) and not force:
            return
        self._cysig = sig; lines = []
        if st is not None:
            try:
                with open(f, "rb") as fh:
                    fh.seek(max(0, st.st_size - 40000)); lines = fh.read().decode("utf-8", "replace").splitlines()[1:][-220:]
            except OSError:
                lines = ["(log not readable)"]
        fs = "9.5pt" if self.big else "8pt"; out = [f"<p style='margin:9px 0 8px 0'><span style='color:{NEON};font-weight:600'>Cyberspace</span>"
                                                   f"<span style='color:#8a919c'> &nbsp;what the app is doing, live</span></p>"]
        for ln in lines:
            m_ = re.match(r"(\d\d:\d\d:\d\d)\s+(.*)", ln)
            tm, body = (m_.group(1), m_.group(2)) if m_ else ("", ln)
            lo = body.lower()
            col = ("#ff6b6b" if any(k in lo for k in ("error", "failed", "traceback", "exception")) else
                   "#ffffff" if lo.startswith(("heard:", "you:")) else NEON if lo.startswith(("tab", "restart", "helper", "state")) else "#cdd3dc")
            out.append(f"<p style='margin:1px 0 0 4px'><span style='font-family:{self.MONO};font-size:{fs}'>"
                       f"<span style='color:#6f7682'>{html.escape(tm)}</span>&nbsp; <span style='color:{col}'>{html.escape(body)}</span></span></p>")
        if rl:   # shortcut: shows only the newest run log, list all if several run at once
            try:
                b = rl.read_bytes(); tl = b[-(60000 if ct else 12000):].decode("utf-16-le" if b[:2] == b"\xff\xfe" else "utf-8", "replace").lstrip("\ufeff").splitlines()[-(400 if ct else 60):]
            except OSError:
                tl = ["(not readable)"]
            out.append(f"<p style='margin:12px 0 4px 0'><span style='color:{NEON};font-weight:600'>Terminal</span> &nbsp;" +
                       (f"<span style='color:#8a919c'>{html.escape(rl.name)}</span> &nbsp;<a href='cy:back' style='color:#8a919c'>back</a></p>" if ct else
                        f"<a href='{rl.resolve().as_uri()}' style='color:#8a919c'>{html.escape(rl.name)} - open</a></p>"))
            out += [f"<p style='margin:1px 0 0 4px'><span style='font-family:{self.MONO};font-size:{fs};color:{'#ff6b6b' if any(k in t.lower() for k in ('error', 'failed', 'traceback', 'exception')) else '#cdd3dc'}'>{html.escape(t)}</span></p>" for t in tl]
        sb = self.hview.verticalScrollBar(); follow = force or sb.value() >= sb.maximum() - 4; v = sb.value()
        self.hview.setHtml("".join(out)); sb.setValue(sb.maximum() if follow else v); self.update()

    def close_tab(self, hid):
        if hid == "library":
            self._lib_open = False
            if self.tabbar.cur == hid:
                self.show_tab("borg")
            self._poll_helpers(); return
        self._closed[hid] = time.time(); self._save_closed()
        if self.tabbar.cur == hid:
            self.show_tab("borg")
        self._poll_helpers()

    def _render_helper(self, force=False):
        f = HELPERS / f"{self.tabbar.cur}.md"
        try:
            sig = (f.stat().st_mtime, f.stat().st_size, self.big)
        except OSError:
            sig = None
        if sig == getattr(self, "_hsig", None) and not force:
            return
        self._hsig = sig
        try:
            txt = f.read_text(encoding="utf-8-sig")[-60000:]
        except OSError:
            txt = "(no log yet)"
        fs = "10pt" if self.big else "8.5pt"; parts = []
        lab = next((t["label"] for t in self.tabbar.tabs if t["id"] == self.tabbar.cur), self.tabbar.cur)
        hcol = helper_color(lab)          # job titles in the helper's own colour (same as its tab dot)
        for ln in txt.splitlines():
            e = html.escape(ln)
            if ln.startswith("## "):
                parts.append(f"<p style='margin:12px 0 2px 0'><span style='color:{hcol};font-weight:600'>{e[3:]}</span></p>")
            elif ln.startswith("> "):
                m_ = re.match(r"(\d\d:\d\d(?::\d\d)?)\s+(.*)", ln[2:])
                tm, body = (html.escape(m_.group(1)), html.escape(m_.group(2))) if m_ else ("", e[2:])
                parts.append(f"<p style='margin:3px 0 0 14px'><span style='font-family:{self.MONO};font-size:{fs}'>"
                             f"<span style='color:#8a919c'>{tm}</span>&nbsp; <span style='color:#cdd3dc'>\u25b8 {body}</span></span></p>")
            elif ln.startswith("$ "):
                parts.append(f"<p style='margin:1px 0 2px 30px'><span style='font-family:{self.MONO};font-size:{fs};color:{cfg().get('code_color', '#ff9f43')}'>{e}</span></p>")
            elif ln.strip():
                m_ = re.match(r"(\d\d:\d\d:\d\d)\s+(.*)", ln)
                if m_:
                    parts.append(f"<p style='margin:3px 0 0 14px'><span style='color:#8a919c;font-size:{fs}'>{m_.group(1)}</span>&nbsp; "
                                 f"<span style='color:#f6eee6'>{self._md(m_.group(2))}</span></p>")
                else:
                    parts.append(f"<p style='margin:2px 0 0 14px'><span style='color:#f6eee6'>{self._md(ln)}</span></p>")
        if self.hkeep.set_html("".join(parts), force):
            self.update()

    def show_ask(self, raw):
        """[[ASK]]{json}[[/ASK]] in a reply -> question card over the bottom of the chat (user 2026-12-10)."""
        try:
            import ask_card
            qs = ask_card.parse(raw)
            if not qs:
                return
            old = getattr(self, "ask", None)
            if old is not None:
                try:
                    old.close_card()
                except Exception:
                    pass
            pts, cur = ask_card.meta(raw)
            self.ask = ask_card.AskCard(self, qs, lambda t: self.app.ask_text(t), lambda: setattr(self, "ask", None), points=pts, current=cur)
            self._lay.insertWidget(self._ask_at, self.ask)   # docked: chat shrinks, nothing covered, no focus grab (user 2026-12-10)
            self.ask.show()
            self.box.ask_get = lambda: getattr(self, "ask", None)
            if self.isActiveWindow():
                self.box.setFocus()                      # arrows work at once (user 2026-12-11)
            log("ask card:", len(qs), "questions")
        except Exception:
            log("ask card failed", traceback.format_exc()[-400:])

    def _place_ask(self):
        a = getattr(self, "ask", None)
        if a is None:
            if getattr(self, "_ask_t", None):
                self._ask_t.stop()
            return
        try:
            bt = self.box.mapTo(self, self.box.rect().topLeft()).y()
            h = max(220, min(int(self.height() * 0.62), 460)); w = self.width() - 28
            g = (14, max(8, bt - h - 8), w, max(120, min(h, bt - 16)))
            if a.geometry().getRect() != g:
                a.setGeometry(*g)
        except RuntimeError:
            self.ask = None

    def _typed(self):
        t = self.box.text().strip()
        if t or self.files:
            if self.files:
                t = self.take_files(t)
            self.box.clear(); self.box.unpin(); self.app.ask_text(t)

    def take_files(self, t):
        """Add the attached files to this message (typed or spoken), then empty the tray."""
        if not self.files:
            return t
        t = (t or "Have a look at this.") + "\n[Attached files: " + " ; ".join(self.files) + \
            " - inspect them: pictures with `borg image`, audio/video by analysing the file, documents by reading them]"
        self.files = []; self.app.ui(self._chips); return t

    # ---- attachments: + button or drag & drop, any file type ----
    FDLG_TITLE = "Add files for Borg"

    def pick_files(self):
        """'+' (user 2026-12-05 11:57): opens the real Windows File Explorer (his normal folders). Dragging files from it
        onto the chat attaches them. The old in-app picker stays below as _pick_files_qt."""
        try:
            _d = os.path.expanduser("~\\Desktop"); subprocess.Popen(["explorer.exe"] + ([_d] if os.path.isdir(_d) else [])); log("plus: file explorer opened")
        except Exception as e:
            log("plus: explorer failed", e); self._pick_files_qt()

    def _pick_files_qt(self):
        """'+' (B25): NON-modal, owner-less file window beside the chat. The modal one froze the chat, so files dragged out
        of it were refused; now the chat stays usable: drag files from it into the chat, or pick + Open (attaches too)."""
        from PySide6.QtWidgets import QFileDialog
        import file_preview as _fp
        d = getattr(self, "_fdlg", None)
        h = _fp.find_dialog(self.FDLG_TITLE) if d is not None else 0
        if h:                                   # already open: bring it next to the chat again
            _fp.place_beside(h, int(self.winId())); return
        d = self._fdlg = QFileDialog(None, self.FDLG_TITLE, getattr(self, "_fdir", None) or os.path.expanduser("~"))
        d.setFileMode(QFileDialog.ExistingFiles); d.setWindowModality(Qt.NonModal)
        d.filesSelected.connect(self._picked); d.show(); self._fdlg_tries = 0
        QTimer.singleShot(150, self._place_fdlg)

    def _place_fdlg(self):
        import file_preview as _fp
        h = _fp.find_dialog(self.FDLG_TITLE)
        if h:
            _fp.place_beside(h, int(self.winId())); log("file window open beside the chat (non-modal)")
        elif self._fdlg_tries < 20:
            self._fdlg_tries += 1; QTimer.singleShot(100, self._place_fdlg)

    def _picked(self, fs):
        if fs:
            self._fdir = os.path.dirname(fs[0])
        self._attach(fs)
        if not self.isVisible():
            self.app.toggle_panel()

    def _paste_files(self, md):
        """Clipboard holds files (Explorer copy) or a picture (screenshot) -> file cards. False = paste as text."""
        import file_preview as _fp
        fs = _fp.clipboard_files(md, CTX / "attachments")
        if not fs:
            return False
        self._attach(fs); log("paste:", len(fs), "file(s) attached"); return True

    def _paste_any(self):
        """Ctrl+V anywhere in the chat window (chat text, tabs...): files -> cards, text -> into the chat bar."""
        md = QApplication.clipboard().mimeData()
        if not self._paste_files(md):
            self.activateWindow(); self.box.setFocus(Qt.ShortcutFocusReason); self.box.paste()

    def _attach(self, fs):
        for f in fs:
            f = os.path.normpath(f)
            if os.path.exists(f) and f not in self.files:      # files AND folders (Borg can look inside a folder)
                self.files.append(f)
        self._chips()

    def _unattach(self, f):
        if f in self.files:
            self.files.remove(f)
        self._chips()

    def _open_file(self, f):
        """File card click (B25): smooth glass preview inside the chat ('Open in app' there = _startfile)."""
        try:
            self.preview.show_file(f)
        except Exception:
            log("preview failed", f, traceback.format_exc()); self._startfile(f)

    def _startfile(self, f):
        try:
            os.startfile(f)   # opens in its normal app (Word, Photos, player...)
        except OSError as e:
            log("open file failed", f, e)

    def _chips(self):
        if not self.files:
            self.chips.hide(); return
        ico = lambda f: "\U0001F3B5" if f.lower().endswith((".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg", ".m4a")) else \
            "\U0001F3AC" if f.lower().endswith((".mp4", ".mov", ".mkv", ".avi", ".webm")) else \
            "\U0001F5BC" if f.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")) else \
            "\U0001F4C1" if os.path.isdir(f) else "\U0001F4C4"
        was = self.chips.isVisible()
        while self._chip_lay.count():
            it = self._chip_lay.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        big = getattr(self, "big", False); fs = "10pt" if big else "9pt"
        import file_preview as _fp
        from PySide6.QtGui import QPixmap
        for f in self.files:
            card = QWidget(); card.setObjectName("chip"); vl = QVBoxLayout(card); vl.setContentsMargins(0, 0, 0, 0); vl.setSpacing(2)
            th = _fp.thumb_file(f, CTX / "attachments" / "thumbs", 96 if big else 80)   # user 2026-12-07: see what was pasted
            if th:
                pic = QLabel(); pic.setPixmap(QPixmap(th[0])); pic.setAlignment(Qt.AlignCenter); pic.setCursor(Qt.PointingHandCursor)
                pic.setToolTip("Click to open: " + f); pic.setStyleSheet("QLabel{border:1px solid rgba(255,190,130,90);border-radius:6px;padding:2px}")
                pic.mousePressEvent = (lambda e, f=f: self._open_file(f)); vl.addWidget(pic, 0, Qt.AlignHCenter)
            hl = QHBoxLayout(); hl.setContentsMargins(0, 0, 0, 0); hl.setSpacing(0)
            name = os.path.basename(f); n_ = 16 if th else 28; short = name if len(name) <= n_ else name[:n_ - 3] + "..."
            nb = glass_ui.GlassButton("Click to open: " + f, (lambda _=False, f=f: self._open_file(f)), text=short, font_pt=10 if big else 9)
            xb = GlyphButton("close", "Remove", (lambda _=False, f=f: self._unattach(f)), 24 if big else 22)
            hl.addWidget(nb); hl.addWidget(xb); vl.addLayout(hl); self._chip_lay.addWidget(card, 0, Qt.AlignBottom)
        self._chip_lay.addStretch(1)
        self.chips.show()
        if not was and not getattr(self, "_frozen", False) and self.isVisible():     # card row slides in (no jump)
            from PySide6.QtCore import QVariantAnimation, QEasingCurve
            h = max(24, self.chips.sizeHint().height()); self.chips.setMaximumHeight(0)
            an = self._chip_an = QVariantAnimation(self); an.setDuration(180); an.setEasingCurve(QEasingCurve.OutCubic)
            an.setStartValue(0); an.setEndValue(h); an.valueChanged.connect(lambda v: self.chips.setMaximumHeight(int(v)))
            an.finished.connect(lambda: self.chips.setMaximumHeight(16777215)); an.start()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self._attach([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])
        self.activateWindow(); self.box.setFocus()

    def set_title(self, mode, state, extra=None):
        m = MODES[mode]
        col = glass_ui.COLORS.get(state, "#fff")
        self.orb.set_state(state)
        dic = state == "listening" and bool(getattr(self.app, "dictate", False))
        self.mic_b.set_icon("stop" if state == "speaking" else "mic"); self.mic_b.on = state == "listening" and not dic; self.mic_b.update()
        self.dict_b.on = dic; self.dict_b.update()
        txt = extra or (random.choice(BORG_VERBS) + "..." if state == "thinking" else
                        "Type only" if state == "ready" and cfg().get("text_only") else STATUS.get(state, state))
        self.status.setText(f"<span style='color:{col}'>{html.escape(txt)}</span>")
        self.tabbar.set_main(m["name"], col)
        self.title.setText(f"<span style='color:{col}'>\u25cf</span> <span style='color:{m['color']}'>{m['name']}</span>"); return
        self.title.setText(f"<span style='color:{col}'>●</span> <span style='color:{m['color']}'>{m['name']}</span>"
                           f" <span style='color:#bbb'>— {html.escape(extra or STATUS.get(state, state))}</span>")

    # ---- CLI-style transcript: coloured speakers, inline work steps with live code, timing ----
    U_NAME, U_TXT, B_NAME, B_TXT = "#5fd7ff", "#9fdcff", "#ff9f43", "#f6eee6"
    MONO = "Cascadia Mono,Consolas,monospace"

    def _numbered(self, code, col, esc=True, fs=None, tail="", margin="0"):
        """Code with a dim line number on the left of every line (user 2026-12-07); table rows so wrapped code stays under the code, not the number (user 12-11)."""
        ls = code.split("\n")
        if len(ls) > 1 and ls[-1] == "":
            ls = ls[:-1]
        w = len(str(len(ls)))
        rows = "".join(f"<tr><td valign='top' style='color:#6b7280;white-space:pre'>{str(i + 1).rjust(w)} \u2502 </td>"
                       f"<td style='color:{col};white-space:pre-wrap'>{html.escape(l) if esc else l}{tail if i == len(ls) - 1 else ''}</td></tr>" for i, l in enumerate(ls))
        return (f"<table cellspacing='0' cellpadding='0' style='margin:{margin};font-family:{self.MONO}{';font-size:' + fs if fs else ''}'>{rows}</table>")

    @staticmethod
    def _nlines(code):
        return len(code.rstrip("\n").split("\n")) if code.strip() else 0

    def _inline(self, t):
        t = re.sub(r"`([^`\n]+)`", lambda m: "<span style=\"font-family:%s;color:%s\">%s</span>" % (self.MONO, cfg().get("code_color","#ff9f43"), m.group(1)), t)
        return re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)

    _TSEP = re.compile(r"^\s*\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")

    def _md_tables(self, txt):
        """Markdown tables (| a | b | + |---|---|) -> placeholders, drawn by _table_html (user 12-10)."""
        lines = txt.split("\n"); out, tabs, i, fence = [], [], 0, False
        row = lambda l: [c.strip() for c in l.strip().strip("|").split("|")]
        while i < len(lines):
            l = lines[i]
            if l.lstrip().startswith("```"):
                fence = not fence
            if (not fence and "|" in l and i + 1 < len(lines) and "|" in lines[i + 1] and self._TSEP.match(lines[i + 1])):
                head, body = row(l), []; i += 2
                while i < len(lines) and "|" in lines[i] and lines[i].strip():
                    body.append(row(lines[i])); i += 1
                tabs.append((head, body)); out.append("\x00T%d\x00" % (len(tabs) - 1))
            else:
                out.append(l); i += 1
        return "\n".join(out), tabs

    def _table_html(self, head, body):
        """Clean grid: orange lines + orange header (user 12-10). Colour: config table_color."""
        oc = cfg().get("table_color", "#ff9f43")
        n = max([len(head)] + [len(r) for r in body])
        def cells(r, th):
            r = r + [""] * (n - len(r)); st = f"color:{oc};font-weight:600;" if th else ""
            return "".join(f"<td align='center' style='{st}'>{self._inline(html.escape(c))}</td>" for c in r)
        rows = f"<tr>{cells(head, True)}</tr>" + "".join(f"<tr>{cells(r, False)}</tr>" for r in body)
        return (f"<table align='center' border='1' cellspacing='0' cellpadding='10' "
                f"style='border-color:{oc};border-style:solid;border-collapse:collapse;margin-top:6px;margin-bottom:6px'>{rows}</table>")

    def _md(self, txt):
        txt, tabs = self._md_tables(txt)
        t = html.escape(txt)
        t = re.sub(r"```[a-zA-Z]*\n?(.*?)```", lambda m: self._numbered(m.group(1), cfg().get("code_color","#ff9f43"), esc=False), t, flags=re.S)
        t = self._inline(t).replace("\n", "<br>")
        if tabs:
            t = re.sub(r"(?:<br>)?\x00T(\d+)\x00(?:<br>)?", lambda m: self._table_html(*tabs[int(m.group(1))]), t)
        return t

    def _render(self):
        """Several updates in one go (text + thought + step) -> one rebuild (during a size animation: once at its end)."""
        if getattr(self, "_pgeo", None) is not None:
            self._rpend_anim = True; return
        if not self._rpend:
            self._rpend = True; QTimer.singleShot(0, self._render_now)

    def _file_cells(self, fs, fs_code):
        """Sent files in the chat (user 2026-12-07): small preview pictures with the name under them; click = open."""
        import file_preview as _fp
        from PySide6.QtCore import QUrl
        cells = []
        for f in fs:
            f = f.strip(); nm = html.escape(os.path.basename(f)); nm = nm if len(nm) <= 22 else nm[:19] + "..."
            th = _fp.thumb_file(f, CTX / "attachments" / "thumbs", 120) if os.path.exists(f) else None
            href = html.escape(QUrl.fromLocalFile(f).toString(), quote=True)
            if th:
                src = html.escape(QUrl.fromLocalFile(th[0]).toString(), quote=True)
                cells.append(f"<td valign='bottom' style='padding:4px 10px 0 0'><a href='{href}'><img src='{src}' width='{th[1]}' height='{th[2]}'></a>"
                             f"<br><span style='color:#ffd2a6;font-size:{fs_code}'>{nm}</span></td>")
            else:
                cells.append(f"<td valign='bottom' style='padding:4px 10px 0 0'><span style='color:#ffd2a6'>\U0001F4CE {nm}</span></td>")
        return "<table cellspacing='0' cellpadding='0'><tr>" + "".join(cells) + "</tr></table>" if cells else ""

    def _render_now(self):
        self._rpend = False
        big, parts = self.big, []
        fs_code = "10pt" if big else "8.5pt"
        items = self.history + ([{"k": "msg", "who": self.live[0], "txt": self.live[1], "col": self.live[2]}] if self.live else [])
        tot = 0; live_i = None
        for h in items:
            if self.live and h is items[-1]:
                live_i = len(parts)                   # my live answer starts here (no-jump check below)
            if h["k"] == "msg":
                you = h["who"].startswith("You")
                tline = ""
                if you:
                    tot = 0
                elif tot:
                    tline = f"<span style='color:#8b949e;font-size:{fs_code}'>&nbsp;&nbsp;\u00b7 wrote {tot} line{'s' if tot != 1 else ''} of code</span>"; tot = 0
                borg = h["who"].startswith("Borg")
                nc = cfg().get("user_color", self.U_NAME) if you else (self.B_NAME if borg else h["col"])
                tc = self.U_TXT if you else self.B_TXT
                txt = h["txt"]
                m_ = re.search(r"\n?\[Attached files: (.*?) - inspect them.*?\]", txt, re.S)
                files = ""
                if m_:
                    txt = txt[:m_.start()]
                    files = self._file_cells(m_.group(1).split(" ; "), fs_code)
                tstamp = h.get("time", "")
                old = " <span style='color:#aab2bd'>(earlier)</span>" if h.get("old") else ""
                parts.append(f"<table width='100%' cellspacing='0' cellpadding='0' style='margin-top:12px'><tr>"
                             f"<td width='3' bgcolor='{nc}'></td><td width='12'></td><td>"
                             f"<span style='color:{nc};font-weight:600'>{html.escape(h['who'])}</span>"
                             f"<span style='color:#b4bcc8;font-size:{fs_code}'>&nbsp;&nbsp;{tstamp}</span>{tline}{old}<br>"
                             f"<span style='color:{tc}'>{self._md(txt)}</span>{files}</td></tr></table>")
            elif h["k"] == "step":
                st = h.get("status") or "pending"
                if h.get("real"):
                    tot += self._nlines(h.get("code") or "")
                _c = h.get("code") or ""; _k = self._nlines(_c[:h.get("typed", len(_c))])
                nl_ = f"<span style='color:#8b949e'> \u00b7 {_k} line{'s' if _k != 1 else ''}</span>" if _k and h.get("real") and cfg().get("show_code", True) else ""
                ic, icol = {"completed": ("\u2713", "#7ee787"), "failed": ("\u2717", "#ff6b6b")}.get(st, ("\u25cb", "#ffb86b"))
                parts.append(f"<p style='margin:3px 0 0 0px'><span style='font-family:{self.MONO};font-size:{fs_code}'>"
                             f"<span style='color:{icol}'>{ic}</span> <span style='color:{cfg().get('tool_color','#d2a8ff')}'>{html.escape(h['tool'])}</span> <span style='color:#cdd3dc'>{html.escape(h['title'])}</span>{nl_}</span></p>")
                show = bool(cfg().get("show_code", True))
                if show and h.get("code") and cfg().get("code_glass", "none") == "none":
                    n = h.get("typed", len(h["code"])); typing = n < len(h["code"])
                    parts.append(self._numbered(h['code'][:n], cfg().get('code_color','#ff9f43'), fs=fs_code, margin="1px 0 3px 0",
                                                tail='<span style=background-color:#ff9f43>&nbsp;</span>' if typing else ''))   # cursor INSIDE the mono span, a plain coloured space: no bigger font -> line spacing never breathes (user 12-10)
                elif show and h.get("code"):
                    parts.append(f"<table width='100%' cellpadding='{GlassText.PAD}' cellspacing='0' border='0' style='margin:4px 6px 6px 0px'><tr><td>"
                                 f"{self._numbered(h['code'], cfg().get('code_color','#ff9f43'), fs=fs_code)}</td></tr></table>")
                if show and h.get("out"):
                    parts.append(f"<pre style='white-space:pre-wrap;margin:0 0 4px 0px'><span style='font-family:{self.MONO};font-size:{fs_code};color:#b8bfc9'>{html.escape(h['out'])}</span></pre>")
            elif h["k"] == "meta":
                parts.append(f"<p style='margin:4px 0 0 0px'><span style='font-family:{self.MONO};font-size:{fs_code};color:#b4bcc8'>{html.escape(h['txt'])}</span></p>")
        if self.thought or self.live:   # anti-jump (user 2026-12-09): ONE line, kept (empty) for the whole turn, so the answer never jumps up/down
            _th = self.thought.replace("\n", " ")[-70:]
            parts.append(f"<p style='margin:4px 0 0 0px'><span style='color:#d2d6e0;font-style:italic;font-size:{fs_code}'>{('\u2234 ' + html.escape(_th)) if _th else '&nbsp;'}</span></p>")
        html_ = "".join(parts)
        if html_ == self._last_html:
            return
        tb = self.text; sb = tb.verticalScrollBar(); vp = tb.viewport(); v = sb.value()
        if not self._follow and self._hold is not None:
            v = self._hold                                     # reading older messages: this exact spot stays
        cur = tb.textCursor(); sel = (cur.anchor(), cur.position()) if cur.hasSelection() else None
        self._prog = True; tb.setUpdatesEnabled(False)       # nothing is painted until the new text sits at the right place
        try:
            tb.setHtml(html_); self._last_html = html_
            doc = tb.document(); doc.documentLayout().blockBoundingRect(doc.lastBlock())   # full layout now (Qt lays out lazily)
            sb.setRange(0, max(0, int(math.ceil(doc.size().height())) - vp.height()))     # -> the final scroll range at once
            if sel:
                n = doc.characterCount() - 1; c2 = tb.textCursor()
                c2.setPosition(min(sel[0], n)); c2.setPosition(min(sel[1], n), c2.MoveMode.KeepAnchor); tb.setTextCursor(c2)
            sb.setValue(v)
            live_ = re.sub(r"\u00b7 wrote \d+ lines? of code", "", parts[live_i]) if live_i is not None else None   # label may change, height does not
            if self._follow and live_ is not None and live_ == getattr(self, "_last_live", None):
                if self._anim_on():
                    self._sanim.stop()
                sb.setValue(sb.maximum())             # code grew ABOVE my answer: snap before painting -> answer stays still (user 12-10)
            elif self._follow:
                self._glide_to_bottom(170)            # my answer itself grew: smooth glide
            self._last_live = live_
        finally:
            self._prog = False; tb.setUpdatesEnabled(True)
        self._jump_vis()

    # ---- scrolling ----
    def _glide_to_bottom(self, ms):
        """Pinned to the bottom: glide the last few pixels instead of jumping (retargets when more text arrives)."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        sb = self.text.verticalScrollBar(); tgt = sb.maximum()
        if sb.value() >= tgt:
            return
        a = self._sanim
        if a is not None:
            a.stop()
        if not self.isVisible() or tgt - sb.value() > 4000:
            sb.setValue(tgt); return
        s0 = float(sb.value())
        a = self._sanim = QVariantAnimation(self); a.setDuration(ms); a.setEasingCurve(QEasingCurve.OutCubic)
        a.setStartValue(0.0); a.setEndValue(1.0)
        def step(k):     # target = the CURRENT bottom, so more text arriving mid-glide is followed too
            self._prog = True; sb.setValue(int(round(s0 + (sb.maximum() - s0) * k))); self._prog = False
        def fin():
            if self._follow:
                self._prog = True; sb.setValue(sb.maximum()); self._prog = False
            self._jump_vis()
        a.valueChanged.connect(step); a.finished.connect(fin)
        a.start()

    def _anim_on(self):
        return self._sanim is not None and self._sanim.state() == self._sanim.State.Running

    def _user_scrolled(self, action):     # wheel, keys, scrollbar drag: he decides; stop any glide
        if self._anim_on():
            self._sanim.stop()
        QTimer.singleShot(0, self._check_follow)

    def _check_follow(self):            # only HIS scrolling (wheel, keys, scrollbar) decides follow / hold
        sb = self.text.verticalScrollBar(); self._follow = sb.value() >= sb.maximum() - 4
        self._hold = None if self._follow else sb.value(); self._jump_vis()

    def _sb_changed(self, v):
        if not self._prog and not self._anim_on() and self._hold is not None and sb_drag(self.text):
            self._hold = v          # dragging the scrollbar handle

    def _sb_range(self, lo, hi):          # late layout / resize: stay at the bottom, or stay exactly where he reads
        if self._prog or self._anim_on():
            return
        sb = self.text.verticalScrollBar(); self._prog = True
        if self._follow:
            sb.setValue(hi)
        elif self._hold is not None:
            sb.setValue(min(self._hold, hi))
        self._prog = False; self._jump_vis()

    def jump_to_bottom(self):
        self._follow, self._hold = True, None; self.jump_b.hide(); self._glide_to_bottom(380)

    def _place_jump(self):
        t = self.text; b = self.jump_b
        b.move(t.width() - b.width() - 14, max(0, t.height() - b.height() - min(10, max(0, t.height() - b.height())))); b.raise_()   # stays inside even in a very short chat

    def _jump_vis(self):
        sb = self.text.verticalScrollBar()
        show = (not self._follow) and sb.value() < sb.maximum() - 4
        if show != self.jump_b.isVisible():
            self._place_jump(); self.jump_b.setVisible(show)

    def _restore(self, n=None):
        """Show the last few messages of the Borg transcript, so the chat never looks empty after a restart."""
        n = int(cfg().get("restore_msgs", 8) if n is None else n)
        f = CTX / "borg_transcript.md"
        if not f.exists() or n <= 0:
            return
        with open(f, "rb") as fh:
            fh.seek(max(0, f.stat().st_size - 40000)); tail = fh.read().decode("utf-8", "replace").replace("\r\n", "\n")
        tail = tail.split("\n# Fresh start")[-1] if cfg().get("restore_after_fresh", False) else tail
        msgs = []
        parts = re.split(r"\n## (\d{4}-\d\d-\d\d \d\d:\d\d)\n", tail)
        for i in range(1, len(parts) - 1, 2):
            when, body = parts[i][-5:], parts[i + 1].split("\n---\n")[0]
            for who, txt in re.findall(r"\*\*(User|Borg):\*\*\s*(.*?)(?=\n\*\*(?:User|Borg):\*\*|\Z)", body, re.S):
                txt = re.sub(r"</?say>", "", txt).strip()
                if txt:
                    msgs.append({"k": "msg", "who": "You" if who == "User" else "Borg", "txt": txt if len(txt) < 700 else txt[:700] + " ...",
                                 "col": self.U_NAME if who == "User" else self.B_NAME, "time": when, "old": True})
        self.history = msgs[-n:]
        if self.history:
            QTimer.singleShot(0, self._render)

    def add(self, who, txt, col):
        self.history.append({"k": "msg", "who": who, "txt": txt, "col": col, "time": time.strftime("%H:%M")}); self.history = self.history[-300:]; self._render()

    def stream(self, who, txt, col, done=False):
        if done:
            self.live = None; self.thought = ""; self.add(who, txt, col)
        else:
            self.live = (who, txt, col); self._render()

    def step_event(self, up):
        """ACP tool_call / tool_call_update -> one live step line (+ its code and a bit of output)."""
        sid = up.get("toolCallId") or str(len(self.history))
        h = next((x for x in reversed(self.history) if x["k"] == "step" and x["id"] == sid), None)
        if h is None:
            h = {"k": "step", "id": sid, "tool": "", "title": "", "code": "", "out": "", "status": "pending"}
            self.history.append(h)
        ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
        if ri or up.get("title"):
            act = str(ri.get("action") or "")
            h["tool"] = str(up.get("kind") or act or "tool")
            h["title"] = (act + " \u00b7 " if act and act != h["tool"] else "") + str(up.get("title") or "")[:120]
            h["real"] = bool(ri.get("cmd") or ri.get("code") or ri.get("content") or ri.get("new_string") or ri.get("newText"))   # real code, not settings/search (user 12-07)
            code = ri.get("cmd") or ri.get("code") or ri.get("content") or ri.get("new_string") or ri.get("pattern") or ri.get("query") or ri.get("path")
            if not code and ri:
                code = json.dumps({k: v for k, v in ri.items() if k not in ("action",)}, ensure_ascii=False, indent=1)
            if code:
                code = str(code); code = code if len(code) < 1500 else code[:1500] + "\n..."
                if code != h["code"]:
                    h["code"], h["typed"] = code, 0; self._typewriter()
        if up.get("status"):
            h["status"] = up["status"]
        out = ""
        for c in up.get("content") or []:
            if isinstance(c, dict):
                cc = c.get("content") if isinstance(c.get("content"), dict) else c
                out += str(cc.get("text") or "")
        if out:
            out = out.strip(); h["out"] = out if len(out) < 500 else out[:500] + " ..."
        self._render()

    def _typewriter(self):
        """Commands appear letter by letter (about 1 s each), as if typed in a terminal."""
        if getattr(self, "_tw", None) is None:
            self._tw = QTimer(self); self._tw.timeout.connect(self._tw_tick)
        if not self._tw.isActive():
            self._tw.start(33)

    def _tw_tick(self):
        busy = False
        for h in self.history[-12:]:
            if h["k"] == "step" and h.get("typed", 10 ** 9) < len(h["code"]):
                h["typed"] += max(2, len(h["code"]) // 30); busy = True
        if busy:
            self._render()
        else:
            self._tw.stop()

    def think(self, t):
        self.thought = (self.thought + t)[-220:]; self._render()

    def meta(self, txt):
        self.history.append({"k": "meta", "txt": txt}); self._render()

    def set_turn(self, txt, flash=False):
        self._turn_flash = flash; css = live_css("turnline", self._live["turnline"][1])
        self.turnline.setStyleSheet(css + ";color:#ffb15c" if flash else css); self.turnline.setText(txt)

    def _acct_tick(self):
        """Read `borg accounts --json` in a thread (no tokens), show 'name . 97%' (weekly left) top right (user 2026-12-09)."""
        threading.Thread(target=self._acct_read, daemon=True).start()   # label is applied by _live_poll within 1 s of the result

    def _acct_read(self, publish=True):
        """Body of _acct_tick; publish=False returns (label, tip) so a switch can show name + usage together (user 2026-12-09)."""
        if True:
            try:
                exe = os.environ.get("BORG_AGENT_CLI") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Borg", "bin", "borg.exe")
                out = subprocess.run([exe, "accounts", "--json"], capture_output=True, text=True, timeout=20,
                                     creationflags=0x08000000).stdout
                d = json.loads(out); d = d.get("lanes", []) if isinstance(d, dict) else d   # 0.28.4: {"lanes": [{"lane": ...}]}
                lanes = [x for x in d if (x.get("provider") or x.get("lane")) == "claude"]
                txt, tip, rows = "", [], []
                nick = cfg().get("account_names") or {}   # nicknames, e.g. second -> account 2 (user 2026-12-09)
                for a in (lanes[0]["accounts"] if lanes else []):
                    w = {x["label"]: 100 - x.get("used_percent", 0) for x in ((a.get("usage") or {}).get("windows") or [])}
                    wk = w.get("Weekly", "?"); h5 = w.get("5-hour", "?")
                    tip.append(("* " if a.get("active") else "  ") + f"{nick.get(a['name'], a['name'])} ({a['name']}): week {wk}% left, 5-hour {h5}% left")
                    rows.append((a["name"], bool(a.get("active")), h5, wk))
                    if a.get("active"):
                        txt = f"{nick.get(a['name'], a['name'])} \u00b7 {wk}%"
                to = None if time.time() < MANUAL_ACCT[0] else pick_switch(rows, float(cfg().get("switch_at_5h", 80)), float(cfg().get("min_weekly_left", 10)),
                                 float(cfg().get("weekly_switch_at", 1)))
                if to:   # 80% rule: hand over to the other login for the next turns (user 2026-12-09)
                    subprocess.run([exe, "accounts", "use", "claude", to], capture_output=True, timeout=20, creationflags=0x08000000)
                    log("account switch", f"limit near -> {to}")
                    wk_to = next((r[3] for r in rows if r[0] == to), "?")
                    txt = f"{nick.get(to, to)} \u00b7 {wk_to}%"
                val = (txt, "Claude accounts (80% rule):\n" + "\n".join(tip))
                if publish:
                    self._acct = val
                return val
            except Exception:
                log("account label failed", traceback.format_exc())

    def _live_poll(self):
        """config.json changed -> re-apply ui_style overrides at once, no restart (user 2026-12-06)."""
        if self._acct[0] and self.acctline.text() != self._acct[0]:   # account label: shown within 1 s of a check/switch
            self.acctline.setText(self._acct[0]); self.acctline.setToolTip(self._acct[1])
        try:
            mt = CFG_FILE.stat().st_mtime
            if mt == self._live_mt:
                return
            self._live_mt = mt
            for name, (w, default) in self._live.items():
                if name == "turnline" and self._turn_flash:
                    continue
                w.setStyleSheet(live_css(name, default))
        except Exception:
            log("live style failed", traceback.format_exc())



class BorgApp:
    HOLD = 0.6

    def __init__(self, qapp):
        self.qapp = qapp
        self.bridge = Bridge(); self.bridge.run.connect(lambda f: f())
        geo = qapp.primaryScreen().geometry()
        self.geo, self.cm = geo, glass_ui.px_per_cm(qapp, cfg().get("screen_width_cm", 30))
        self.ring = Ring(int(cfg().get("ring_cm", 1.5) * self.cm), max(2, int(0.2 * self.cm)))
        rx, ry = cfg().get("ring_x"), cfg().get("ring_y")
        self.ring.pinned = bool(cfg().get("ring_pinned", True))   # circle always bottom-right (user 2026-12-03)
        if rx is None or self.ring.pinned:
            rx = int(geo.right() - 2.5 * self.cm - self.ring.width() / 2)
            ry = int(geo.bottom() - 2.5 * self.cm - self.ring.height() / 2)
        self.ring.move(rx, ry)
        self.ring.doubleClicked.connect(self._ring_dbl)
        self.ring.clicked.connect(self._ring_click)
        self.ring.dragged.connect(self._ring_dragged)
        self.ring.speed_level = int(cfg().get("speed_level", 0))
        self.ring.moved.connect(self._ring_moved)
        self.ring.resized.connect(self._ring_resized)
        self.home_d, self._ring_home = self.ring.d, None   # his own sphere size; docked sizes derive from it
        self.dim, self.pointer, self.panel = Dim(geo), Pointer(geo), Panel(self)
        try:
            self._anchor = TaskAnchor(self)      # taskbar eye icon + open-dot while the chat is open (user 2026-12-06)
        except Exception:
            log("task anchor failed", traceback.format_exc())
        self.dim.ring = self.ring        # edge glow follows the haze in the sphere while waiting
        self.full = FullView(geo)
        it = QTimer(); it.timeout.connect(self._idle_check); it.start(400); self._it = it
        self.state, self.mode, self.busy, self.gen = "closed", "borg", False, 0
        self.last_tap_up, self.swallow_up, self.down_at, self.opened_now = 0.0, False, 0.0, False
        self.rec, self.stt = Recorder(), STT()
        self.speaker = Speaker(lambda s: self.ui(lambda: self._voice_state(s)))
        self.speaker.hold = lambda: bool(getattr(getattr(self, 'rec', None), 'on', False))   # never talk while the user records
        self.acp = {}
        threading.Thread(target=self._connect, args=("coach",), daemon=True).start()
        threading.Thread(target=self._connect, args=("borg",), daemon=True).start()
        threading.Thread(target=self._keys, daemon=True).start()
        threading.Thread(target=self._pointer_server, daemon=True).start()
        self.guide = None; threading.Thread(target=self._guide_watch, daemon=True).start()
        self.bg_busy = False; threading.Thread(target=self._bg_watch, daemon=True).start()
        lv = QTimer(); lv.timeout.connect(self._level); lv.start(40); self._lv = lv
        st_ = QTimer(); st_.timeout.connect(self._stats); st_.start(1000); self._st = st_
        self._hb, self._doc_bad = time.time(), {}           # Borg Doctor (bugs.md B2): heartbeat + self-heal
        dt = QTimer(); dt.timeout.connect(self._doctor); dt.start(2000); self._dt = dt
        # B1/B42 self-restart: the APP decides when it is idle (no outside timer guessing). See _restart_check.
        self.restarting, self._in_ask, self._turn_lock = False, 0, threading.Lock()
        rq = QTimer(); rq.timeout.connect(self._restart_check); rq.start(500); self._rq = rq
        threading.Thread(target=self._doctor_watch, daemon=True).start()
        threading.Thread(target=self._fetch_usage, daemon=True).start()
        threading.Thread(target=self._token_loop, daemon=True).start()     # live token count
        threading.Thread(target=self._health_loop, daemon=True).start()    # live usage + limit guard + freeze doctor (health.py)

    def ui(self, fn):
        self.bridge.run.emit(fn)

    # ---------- B1/B42 (2026-12-07, systematic-debugging): restart only when the app itself is idle ----------
    def _restart_check(self):
        """restart_bg.ps1 only drops context/restart_request.json. The app restarts at a moment its OWN state says
        idle (no turn, no helper, no speech, no mic, no speech-to-text, no topic switch). Same lock as ask(): a question
        arriving after this point is parked in restart_held.json and asked right after the restart - nothing is lost."""
        rf = CTX / "restart_request.json"
        if self.restarting or not rf.exists():
            return
        with self._turn_lock:
            idle = (self.state in ("ready", "closed") and not self.busy and not self._in_ask
                    and not getattr(self, "bg_busy", False) and not getattr(self, "jobs", 0)
                    and not getattr(self, "switching", False) and not getattr(self, "dictate", False)
                    and not self.speaker.busy() and not self.rec.on)   # B45: never while the mic records
            if not idle:
                return
            self.restarting = True
        try:
            req = json.loads(rf.read_text(encoding="utf-8") or "{}")
        except Exception:
            req = {}
        try:
            rf.unlink()
        except Exception:
            pass
        log("restart: app idle -> restarting now", json.dumps(req))
        bg = Path(__file__).with_name("restart_bg.ps1")
        cmd = ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-ExecutionPolicy", "Bypass", "-File", str(bg), "-Now"]
        if req.get("quick"):
            cmd.append("-Quick")
        # 2026-12-07: warn first (user: "I was never told you're going to restart"), then restart ~4 s later
        msg = "Restarting to apply my changes. Back in a few seconds."
        try:
            self.ui(lambda: self.panel.meta(msg))
            self.speaker.say(msg)
        except Exception as e:
            log("restart warn failed:", e)
        threading.Timer(4.0, lambda: subprocess.Popen(cmd, cwd=str(bg.parent), creationflags=0x08000000)).start()    # CREATE_NO_WINDOW

    def _park(self, text):
        f = CTX / "restart_held.json"
        try:
            held = json.loads(f.read_text(encoding="utf-8")) if f.exists() else []
        except Exception:
            held = []
        f.write_text(json.dumps(held + [text]), encoding="utf-8"); log("held during restart:", (text or "")[:120])
        self.ui(lambda: self.panel.meta("Restarting - I'll answer this right after."))

    def replay_held(self):
        f = CTX / "restart_held.json"
        if not f.exists():
            return
        try:
            held = json.loads(f.read_text(encoding="utf-8")); f.unlink()
        except Exception:
            log("replay held failed", traceback.format_exc()); return
        for t in held:
            log("replay after restart:", t[:120]); threading.Thread(target=self.ask, args=(t,), daemon=True).start()

    # ---------- Borg Doctor: heartbeat, invisible-window self-heal, freeze clues (context/bugs.md) ----------
    def _doctor(self):
        self._hb = time.time()
        info = {"t": time.strftime("%Y-%m-%d %H:%M:%S"), "state": self.state, "busy": self.busy,
                "speaking": bool(self.speaker.busy()), "pid": os.getpid()}
        try:
            for nm, w in (("ring", self.ring), ("panel", self.panel)):
                vis, op = w.isVisible(), round(w.windowOpacity(), 2)
                info[nm] = {"vis": vis, "op": op, "geo": list(w.geometry().getRect())}
                fa = getattr(w, "_fade_anim", None)
                moving = (fa is not None and fa.state() == fa.State.Running) or (nm == "panel" and getattr(self, "_panim", None))
                if vis and op < 0.05 and not moving:          # shown but fully see-through, and no animation running = stuck
                    n = self._doc_bad.get(nm, 0) + 1; self._doc_bad[nm] = n
                    if n >= 2:
                        log(f"DOCTOR: {nm} shown but invisible (opacity {op}) - healing", json.dumps(info))
                        w.setWindowOpacity(1.0); w.raise_(); w.update(); self.ring.raise_()
                        self._doc_bad[nm] = 0; info["healed"] = nm
                else:
                    self._doc_bad[nm] = 0
            (CTX / "ui_health.json").write_text(json.dumps(info), encoding="utf-8")
        except Exception:
            log("doctor failed", traceback.format_exc())

    def _doctor_watch(self):
        """Other thread: if the screen thread stops ticking (frozen = nothing drawn), save where it is stuck."""
        import faulthandler
        dumped = 0.0
        while True:
            time.sleep(3)
            late = time.time() - self._hb
            if late > 10 and time.time() - dumped > 120:
                dumped = time.time()
                log(f"DOCTOR: screen thread frozen for {late:.0f} s - stack dump in context/doctor_freeze.txt")
                try:
                    with open(CTX / "doctor_freeze.txt", "a", encoding="utf-8") as f:
                        f.write(f"\n=== {time.strftime('%Y-%m-%d %H:%M:%S')} frozen {late:.0f} s ===\n"); f.flush()
                        faulthandler.dump_traceback(file=f, all_threads=True)
                except Exception:
                    log("doctor dump failed", traceback.format_exc())

    # ---------- state ----------
    def set_state(self, st, extra=None):
        if self.state == "closed" and st not in ("listening", "ready", "closed") and not self.busy and not getattr(self, "bg_busy", False):
            return
        prev = self.state; self.state = st
        if getattr(self, "full", None) is not None:
            self.full.ring.set_state(st if st != "closed" else "ready")
        if st != "speaking":
            self.ring.paused = False
        self._send_keys()
        if st == "closed":
            if prev != "closed":
                save_cfg(chat_was_open=self.panel.isVisible())     # the next Copilot press reopens it the way it closed (user 12-07)
            if self.panel.isVisible():
                save_cfg(chat_open=False)
            if not self._vanish():
                glass_ui.fade(self.ring, 0, 450); glass_ui.fade(self.panel, 0, 300) if self.panel.isVisible() else None
                QTimer.singleShot(480, lambda: self.undock_ring(False))
            self.dim.set_state("closed"); return
        fx = getattr(self, "_wind", None)
        if fx is not None and fx.running and getattr(fx, "vanish", False):      # reopened while vanishing: stop it, show again
            fx.stop(); self._panim = None
            if self.panel.isVisible():
                self.panel.setWindowOpacity(1.0); self.panel._freeze(False)
        if prev == "closed" and not self.ring.isVisible() and not self.panel.isVisible() and not getattr(self, "_panim", None):
            self._gather()      # user 12-07: first appearance = the vanish in reverse (dust drifts in and forms the sphere)
        elif (not self.ring.isVisible() or self.ring.windowOpacity() < 1) and not getattr(self, "_panim", None):   # (wind owns the sphere's fade)
            glass_ui.fade(self.ring, 1, 320)
        self.ring.set_state(st)
        self._edge_refresh()
        self.panel.set_title(self.mode, st, extra); self.panel.update()

    def _gather(self):
        """Open (user 12-07): the reverse of _vanish - particles blow in from all around and form the sphere."""
        r = self.ring
        fx = getattr(self, "_wind", None)
        if fx is None:
            fx = self._wind = glass_ui.WindFx()
        an_ = getattr(r, "_fade_anim", None)
        if an_ is not None:
            an_.stop()
        r.setWindowOpacity(0.0); r.show()
        def done():
            if self._panim is fx:
                self._panim = None
        kw = dict(dot=max(1.8, self.home_d * 0.02), glow=float(cfg().get("ring_glow", 1.0)))
        fx.play(True, r.geometry().center(), getattr(r, "d", self.home_d) / 2, None, ring=r.setWindowOpacity, done=done, gather=True, **kw)
        self._panim = fx

    def _end_gather(self):
        """The chat opens / closes while the sphere is still gathering: finish the gather at once (wind is needed)."""
        fx = getattr(self, "_wind", None)
        if fx is not None and fx.running and getattr(fx, "gather", False):
            fx.stop(); fx.gather = False; self.ring.setWindowOpacity(1.0)
            cb = fx.cb or {}
            if cb.get("glass"):      # chat gather: finish it (glass fully in, content back)
                cb["glass"](1.0); cb.get("done") and cb["done"]()
            if getattr(self, "_panim", None) is fx:
                self._panim = None

    def _vanish(self):
        """Close (user 12-07): the sphere / chat bursts into particles that blow outward and fade into nothing."""
        P, r = self.panel, self.ring
        self._end_gather()
        fx = getattr(self, "_wind", None)
        if fx is None:
            fx = self._wind = glass_ui.WindFx()
        if fx.running or not (r.isVisible() or P.isVisible()):
            return False
        for an_ in (getattr(P, "_fade_anim", None), getattr(r, "_fade_anim", None)):
            if an_ is not None:
                an_.stop()
        vis = P.isVisible()
        if vis:
            P._freeze(True)
        def done():
            self._panim = None
            if vis:
                P.hide(); P.setWindowOpacity(1.0); P._freeze(False)
            r.hide(); self.undock_ring(False)
        kw = dict(dot=max(1.8, self.home_d * 0.02), glow=float(cfg().get("ring_glow", 1.0)))
        rad = getattr(r, "d", self.home_d) / 2
        fx.play(False, r.geometry().center(), rad, P.geometry() if vis else None, glass=P.setWindowOpacity if vis else None,
                ring=r.setWindowOpacity, done=done, vanish=True, **kw)
        self._panim = fx
        return True

    def _edge_refresh(self):
        """Screen-edge glow only when the chat is hidden (sphere) or small (user 12:03); big / full screen = the chat's
        own bottom glow only (deeper colour), never lines around the screen."""
        p = self.panel; st = self.state
        self.dim.set_state("ready" if (p.isVisible() and (p.big or getattr(p, "fullscr", False)) and st != "closed") else st)
        p.update()

    def _level(self):
        self.ring.level = min(1.0, self.rec.level() * 14) if self.rec.on else 0.0
        self.dim.level = self.ring.level
        if self.full.isVisible():
            self.full.ring.level = self.ring.level
        au = getattr(self, "auto", None)
        if au and self.state == "listening" and self.rec.on:
            now, lv = time.time(), self.ring.level
            # B44 (2026-12-07): a short quiet "yes" stayed under the fixed 0.2 bar -> mic stayed red, then the audio was
            # thrown away. Now the bar follows the room noise (floor = quietest smoothed level) and is never above config.
            # B46 (2026-12-07): "Yes. Yes." bug - after one short "yes" the mic waited the full 3 s pause, stayed red, so he
            # said it again. (1) floor ignores the first 0.4 s / empty buffer (it was stuck at 0.000); (2) a short answer
            # (under 1.2 s of speech) ends after 1.0 s of quiet; long talk keeps the configured pause.
            if self.rec.frames and now - au["t0"] > 0.4:
                au["ema"] = lv if au.get("ema") is None else 0.7 * au["ema"] + 0.3 * lv
                au["floor"] = min(au.get("floor", 1.0), au["ema"])
            au["peak"] = max(au.get("peak", 0.0), lv)
            fl = au["floor"] if au.get("floor", 1.0) < 1.0 else 0.0
            thr = min(cfg().get("auto_listen_level", 0.2), max(cfg().get("auto_listen_min", 0.08), 3 * fl))
            quiet = min(0.75 * thr, max(min(0.15, 0.75 * thr), 1.5 * fl))
            if lv > thr:
                au["spoke"], au["quiet_since"] = True, None
                au["first_loud"] = au.get("first_loud") or now; au["last_loud"] = now
            elif au["spoke"] and lv < quiet and not getattr(self, "key_held", False):
                au["quiet_since"] = au["quiet_since"] or now
                short = au["last_loud"] - au["first_loud"] < cfg().get("short_answer_seconds", 1.2)
                need = cfg().get("short_answer_pause", 1.0) if short else cfg().get("auto_listen_pause", 2.0)
                if now - au["quiet_since"] > need:
                    log(f"listen end: pause{' (short)' if short else ''} peak={au['peak']:.3f} floor={fl:.3f} bar={thr:.3f}")
                    self.auto = None; threading.Thread(target=self._finish, daemon=True).start()
            if self.auto and au["timeout"] and not au["spoke"] and now - au["t0"] > cfg().get("auto_listen_timeout", 10):
                # B44: never throw the recording away unread - speech-to-text decides if anything was said
                log(f"listen end: timeout peak={au['peak']:.3f} floor={fl:.3f} bar={thr:.3f}")
                self.auto = None; threading.Thread(target=self._finish, daemon=True).start()
        elif au and self.state != "listening":
            self.auto = None

    def _voice_state(self, s):
        if s == "speaking" and self.state in ("thinking", "speaking", "ready"):
            self.set_state("speaking")
        elif s == "spoken" and self.state == "speaking":
            self.set_state("thinking" if self.busy else "ready")
            self._maybe_listen()

    def _stats(self):
        parts = []
        if self.busy and getattr(self, "t_start", None):
            s = int(time.time() - self.t_start); parts.append("\u23f1 %d:%02d" % (s // 60, s % 60))
        elif getattr(self, "last_dur", None):
            s = int(self.last_dur); parts.append("last task %d:%02d" % (s // 60, s % 60))
        tl = getattr(self, "tokens_live", None)
        if tl:
            self.panel.tok_target(*tl)
        _k = int(tl[0]) // 1000 if tl else 0          # teal 'Chat Xk of 60k' redraws live (token leak fix 2026-12-06)
        if _k != getattr(self, "_teal_k", None) and time.time() > getattr(self, "_flash_until", 0):
            self._teal_k = _k; self._turn_ui()
        ut = getattr(self, "usage_txt", "") if self.panel.big else getattr(self, "usage_small", "")   # small chat: 5-hour % only (user 2026-12-05)
        if ut:
            parts.append(ut)
        self.panel.stats.setTextFormat(Qt.RichText); self.panel.stats.setText("  \u00b7  ".join(parts))

    def _token_loop(self):
        """Live token count (user 2026-12-05) from the ACP connection's usage updates (Borg's own numbers): how big this
        chat is now + how much the current task used. (borg call can't be used: it only works inside a Borg tool.)"""
        last_total, logged = None, False
        while True:
            try:
                acp = self.acp.get(getattr(self, "mode", "borg")) if isinstance(getattr(self, "acp", None), dict) else None
                u = getattr(acp, "last_usage", None)
                if u:
                    if not logged:
                        log("usage update:", json.dumps(u)[:300]); logged = True
                    flat = {}
                    def walk(o, d=0):
                        if isinstance(o, dict) and d < 5:
                            for kk, vv in o.items():
                                if isinstance(vv, (int, float)) and not isinstance(vv, bool):
                                    flat[kk.lower()] = vv
                                else:
                                    walk(vv, d + 1)
                    walk(u)
                    ctx = flat.get("context_tokens") or flat.get("used") or flat.get("input_tokens")
                    if ctx:
                        ctx = int(ctx); busy = getattr(self, "busy", False)
                        if busy and getattr(self, "_tok_c0", None) is None:
                            self._tok_c0 = last_total if last_total is not None else ctx      # size when this request began
                        if not busy:
                            self._tok_c0 = None
                        c0 = getattr(self, "_tok_c0", None)
                        if c0 is not None:
                            self._tok_req = max(0, ctx - c0)          # kept after the request ends ("+N used")
                        last_total = ctx
                        self.tokens_live = (ctx, getattr(self, "_tok_req", 0))
            except Exception as e:
                log("token read failed", e)
            time.sleep(0.5)

    def _fetch_usage(self):
        try:
            from acp_client import BORG
            r = subprocess.run([BORG, "accounts", "--json"], capture_output=True, timeout=30, creationflags=0x08000000)
            d = json.loads(r.stdout.decode("utf-8", "replace")); d = d.get("lanes", []) if isinstance(d, dict) else d   # Borg 0.28+: {"lanes": [...]}
            cl = next(p for p in d if (p.get("provider") or p.get("lane")) == "claude")
            acc = next((a for a in cl["accounts"] if a.get("active")), cl["accounts"][0])
            out = []; self.usage_small = ""
            for w in (acc.get("usage") or {}).get("windows", []):
                lab = "5-hour" if w["label"].startswith("5") else "week" if w["label"].lower().startswith("week") else w["label"]
                when = ""
                try:
                    import datetime
                    dt = datetime.datetime.fromisoformat(w["resets_at"].replace("Z", "+00:00")).astimezone()
                    when = " (resets %s)" % (dt.strftime("%H:%M") if lab == "5-hour" else dt.strftime("%a %H:%M"))
                except Exception:
                    pass
                pc = w["used_percent"]; col = "#ff6b6b" if pc >= 80 else "#ffd166" if pc >= 50 else "#ffffff"
                out.append("%s: <b style='color:%s;font-size:10pt'>%d%% used</b>%s" % (lab, col, pc, when))
                if lab == "5-hour":
                    self.usage_small = "5-hour: <b style='color:%s;font-size:10pt'>%d%% used</b>" % (col, pc)
            self.usage_txt = "  \u00b7  ".join(out)
            global USAGE_LOCAL; USAGE_LOCAL = "; ".join(re.sub("<[^>]+>", "", x) for x in out)
        except Exception as e:
            log("usage fetch failed", e)

    # ---------- Health (health.py, no AI tokens): live usage, limit guard, freeze doctor for Borg + helpers ----------
    def _doc_note(self, msg, speak=False):
        log("HEALTH:", msg)
        self.ui(lambda: self.panel.add("Doctor", msg, "#7bd88f"))
        if speak:
            self.speaker.say(msg.split(". ")[0].rstrip(".") + ".")

    def _explain_failure(self, mode):
        try:
            import health
            msg = health.diagnose_main(self.acp.get(mode))
            if "still working" not in msg:
                self._doc_note(msg, speak=True)
        except Exception:
            log("explain failure failed", traceback.format_exc())

    def _health_loop(self):
        """Every 5 s: usage refresh (20 s busy / 60 s idle, no restart needed), limit warnings (80% / out / back),
        main chat quiet > 90 s -> plain diagnosis, > 180 s -> offer a Haiku doctor; helpers silent > 5 min -> note."""
        import health
        warned_turn, warned_help, lim_state, last_fetch = {}, {}, cfg().get("lim_state"), 0.0   # remembered: say a usage note once, not after every restart (user 12-11)
        while True:
            time.sleep(5)
            try:
                now = time.time(); a = self.acp.get("borg")
                if now - last_fetch >= (20 if self.busy else 60):
                    last_fetch = now
                    self._fetch_usage()
                    u = health.usage(); self.usage_info = u
                    health.report(a, u)
                    w5 = next((w for w in u if w["label"] == "5-hour"), None); hit = health.limit_hit(u)
                    st = "out" if hit else "high" if (w5 and w5["pct"] >= 80) else "ok"
                    if u and st != lim_state:
                        msg = ""
                        if st == "out":
                            msg = "Usage limit reached (%s). I'm back at %s. The app's own buttons still work." % (hit["label"], hit["resets"].strftime("%H:%M") if hit["resets"] else "the reset")
                        elif st == "high" and lim_state in (None, "ok"):
                            msg = "5-hour usage is at %d%%. Say clear soon to save tokens." % w5["pct"]
                        elif st == "ok" and lim_state == "out":
                            msg = "Usage limit has reset. I'm back."
                        if msg:
                            self._doc_note(msg, speak=True)
                        lim_state = st; save_cfg(lim_state=st)
                # Idle fresh start (user 2026-12-06): the 1-hour cache dies after 60 min of silence -> at ~50 min,
                # while the cache is still warm (cheap read), file notes + start a fresh small chat.
                _lt = getattr(self, "last_dur_end", 0); _tl = int((getattr(self, "tokens_live", None) or (0, 0))[0] or 0)
                if (_lt and not self.busy and not self.jobs and not getattr(self, "_idle_done", True) and getattr(self, "topic", None)
                        and now - _lt >= 60 * float(cfg().get("idle_fresh_minutes", 50)) and _tl >= int(cfg().get("idle_fresh_min_tokens", 15000))):
                    self._idle_done = True; _u, _r = getattr(self, "_last_ex", ("", ""))
                    log(f"idle fresh start: {_tl} tokens, quiet {int((now - _lt) / 60)} min")
                    self._topic_switch("borg", self.topic, self.topic, _u, _r)
                # Job-done wake-up (user 12-16 'don't go dark'): a job finished after my turn -> send me back to report it.
                if a is not None and getattr(a, "bg_done", None) and not self.busy and not getattr(self, "switching", False) and not getattr(self, "restarting", False):
                    _jd, a.bg_done = a.bg_done, []
                    log("job-done wake-up:", _jd)
                    threading.Thread(target=self.ask, args=("[Job done - automatic, from the app, not the user.] Background job(s) finished: " + ", ".join(_jd)
                                     + ". Get the result (blocking), then tell him in a <say>: done or what failed + what is next.",), daemon=True).start()
                # Deferred fresh start (user 2026-12-09): run it once the old chat's background jobs are done.
                _fw = getattr(self, "_fresh_wait", None)
                if (_fw and a is not None and not self.busy and not getattr(self, "switching", False)
                        and not getattr(a, "bg_jobs", None) and not getattr(self, "restarting", False)):
                    self._fresh_wait = None; _u, _r = getattr(self, "_last_ex", ("", ""))
                    log(f"deferred fresh start: background jobs done -> {_fw}")
                    self._topic_switch("borg", _fw[0], _fw[1], _u, _r)
                # Self-check (user 2026-12-06 'the doctor should notice and fix this in real time'): a background job
                # with no traffic at all for stale_bg_minutes while idle = stuck 'working' -> drop it + green note.
                _bj = dict(getattr(a, "bg_jobs", {}) or {}) if a else {}
                _lim = 60 * float(cfg().get("stale_bg_minutes", 10))
                if _bj and not self.busy and now - getattr(a, "bg_last", 0) > _lim:
                    _old = [w for w, v in _bj.items() if now - v[1] > _lim]
                    for w in _old:
                        a.__dict__.setdefault("bg_done", []).extend([a.bg_jobs.pop(w, ("a job",))[0]])
                    if _old:
                        log(f"self-fix: dropped {len(_old)} stale background job(s): {[_bj[w][0] for w in _old]}")
                        self._doc_note("Fixed it myself: the sphere was stuck on 'working' with nothing running. Back to normal.")
                        try:
                            with open(CTX / "bugs.md", "a", encoding="utf-8") as f:
                                f.write(f"\n- {time.strftime('%Y-%m-%d %H:%M')} SELF-FIX: stuck 'working' - dropped stale background job(s) "
                                        f"{[_bj[w][0] for w in _old]} (no traffic > {int(_lim // 60)} min). Status: fixed automatically.\n")
                        except Exception:
                            pass
                # Spin doctor (user 2026-12-09): every 30 s - sphere shows 'thinking' but nothing real runs (no own turn,
                # no traffic 30 s, turn ended > 30 s ago, no speech/mic, no hidden programs) -> drop phantom jobs, back to ready.
                if now - getattr(self, "_spin_chk", 0) >= float(cfg().get("spin_doctor_seconds", 30)):
                    self._spin_chk = now; _q = float(cfg().get("spin_doctor_seconds", 30))
                    try:
                        import stats_bar as _sb; _acts = _sb.read_activity()
                    except Exception:
                        _acts = {}
                    try:
                        _spk = bool(self.speaker.busy())
                    except Exception:
                        _spk = False
                    if (self.state == "thinking" and not self.busy and not self.jobs and not _acts and not _spk
                            and not self.rec.on and not getattr(self, "decoding", False) and not getattr(self, "switching", False) and not getattr(self, "restarting", False)
                            and (a is None or (now - getattr(a, "bg_last", 0) > _q and now - getattr(a, "turn_end", 0) > _q))):
                        _names = [v[0] for v in dict(getattr(a, "bg_jobs", {}) or {}).values()] if a else []
                        if a is not None and getattr(a, "bg_jobs", None):
                            a.__dict__.setdefault("bg_done", []).extend(_names); a.bg_jobs.clear()   # job ended unseen (no ACP msg after my turn) -> wake me to report (12-16)
                        log(f"spin doctor: sphere spinning with nothing running -> ready (dropped jobs: {_names})")
                        write_status(main={"state": "idle", "since": time.strftime("%H:%M:%S")})
                        self.ui(lambda: self.set_state("ready"))
                        self._doc_note("Doctor: the sphere was spinning with nothing running. Stopped it.")
                        try:
                            with open(CTX / "bugs.md", "a", encoding="utf-8") as f:
                                f.write(f"\n- {time.strftime('%Y-%m-%d %H:%M')} SPIN DOCTOR: phantom 'working' stopped (jobs {_names}). Status: fixed automatically.\n")
                        except Exception:
                            pass
                bs = getattr(a, "busy_since", None)
                if self.busy and a is not None and bs:
                    quiet, lv = now - getattr(a, "last_event_ts", bs), warned_turn.get(bs, 0)
                    if quiet > 180 and lv < 2:
                        warned_turn[bs] = 2
                        self._doc_note(health.diagnose_main(a) + " Still stuck? Say 'doctor' and a cheap Haiku doctor will look.", speak=True)
                    elif quiet > 90 and lv < 1:
                        warned_turn[bs] = 1
                        self._doc_note(health.diagnose_main(a))
                for h in health.helpers(now):
                    if h["stuck"] and not warned_help.get(h["name"]):
                        warned_help[h["name"]] = True
                        self._doc_note("Helper %s has been silent for %d min (last: %s). Maybe stuck - say 'doctor' to check it." % (h["name"], h["silent_s"] // 60, h["step"][:60]))
                    elif not h["stuck"]:
                        warned_help.pop(h["name"], None)
            except Exception:
                log("health loop", traceback.format_exc()); time.sleep(30)

    def _maybe_listen(self):
        """Auto-open the mic when the reply ended with a question (stops by itself after a pause)."""
        if getattr(self, "want_answer", False) and self.state == "ready" and not self.busy and not self.speaker.busy():
            self.want_answer = False
            self.listen(why="auto: reply ended with a question")
            if self.auto:
                self.auto["timeout"] = True

    def _send_keys(self):
        """B26 (2026-12-05): voice keys removed - Space/arrows are never taken from other programs. Click the sphere instead."""
        return
        try:
            self._ks = getattr(self, "_ks", None) or socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            pn = getattr(self, "panel", None)
            typing = bool(pn and pn.isVisible() and pn.box.hasFocus())
            self._ks.sendto(b"on" if self.state == "speaking" and not typing else b"off", ("127.0.0.1", 9880))
        except (OSError, AttributeError):
            pass

    def _panel_rect(self):
        """Where the panel goes: the sphere tucked into its bottom-right corner, next to the typing box."""
        from PySide6.QtCore import QRect
        c = self.ring.geometry().center(); half = int(self.ring.d / 2)
        w, h = int(cfg().get("qt_panel_w", 440)), int(cfg().get("qt_panel_h", 300))
        x = max(8, min(self.geo.right() - w - 8, c.x() + half + 12 - w)); y = max(8, min(self.geo.bottom() - h - 8, c.y() + half + 10 - h))
        pp = cfg().get("panel_pos")
        if pp:
            x = max(self.geo.left(), min(self.geo.right() - w, int(pp[0]))); y = max(self.geo.top(), min(self.geo.bottom() - h, int(pp[1])))
        return QRect(x, y, w, h)

    def _dock_scale(self, big=None):
        big = self.panel.big if big is None else big
        return float(cfg().get("dock_big_scale", 0.8)) if big else float(cfg().get("dock_small_scale", 0.6))

    def _ring_resized(self, d):
        if self._ring_home is not None:   # docked: the size is set by the view, wheel does nothing
            self.dock_ring(); return
        self.home_d = int(d); save_cfg(ring_cm=round(d / self.cm, 2))

    def dock_ring(self, anim=False):
        """Chat open -> the sphere glides + shrinks into its slot in the chat (status row). Its own spot is kept for later."""
        if not self.panel.isVisible():
            return
        if self._ring_home is None:
            self._ring_home = self.ring.geometry().center()
        self.ring.set_docked(True)
        c = self.panel.orb.mapToGlobal(self.panel.orb.rect().center())
        self._glide(int(self.home_d * self._dock_scale()), c, anim)

    def undock_ring(self, anim=True):
        h = self._ring_home
        if h is not None:
            self._ring_home = None; self.ring.set_docked(False); self._glide(self.home_d, h, anim)

    def _glide(self, d, c, anim):
        """Sphere changes place by fading/shrinking out where it is and fading/growing in at the new spot (user 2026-12-04: no gliding)."""
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        old = getattr(self, "_ganim", None)
        if old is not None:
            old.stop(); self._ganim = None; hires(False)
        r = self.ring; r.pscale = 1.0
        hidden = r.windowOpacity() < 0.05      # faded out by a size animation -> only grow/fade in at the new spot
        if not anim or not r.isVisible():
            if r.d != d:
                r._set_d(d)
            r.move(c.x() - r.width() // 2, c.y() - r.height() // 2); r.raise_(); return
        d0, c0 = r.d, r.geometry().center()
        if (c0 - c).manhattanLength() <= 3 and not hidden:    # same place, only the size changes
            if r.d != d:
                r._set_d(d)
            r.move(c.x() - r.width() // 2, c.y() - r.height() // 2); r.raise_(); return
        an = QVariantAnimation(); an.setDuration(int(cfg().get("pop_ms", 520))); an.setStartValue(0.0); an.setEndValue(1.0)
        OUT = 0.0 if hidden else 0.42; swapped = []; self._rft = []; hires(True)
        if hidden:      # already invisible: resize + move now, before the first frame
            r.pscale = 0.4; swapped.append(1)
            if r.d != d:
                r._set_d(d)
            r.move(c.x() - r.width() // 2, c.y() - r.height() // 2)
        def step(v):
            self._rft.append(time.perf_counter())
            if v >= OUT and not swapped:      # gone -> resize + move the window ONCE, then grow in (drawing scaled, no resize per frame)
                swapped.append(1); r.setWindowOpacity(0.0); r.pscale = 0.4
                if r.d != d:
                    r._set_d(d)
                r.move(c.x() - r.width() // 2, c.y() - r.height() // 2)
            if v < OUT:                       # shrink + fade out where it is
                k = v / OUT; k = k * k; r.pscale, op = 1 - 0.6 * k, 1 - k
            else:                             # grow + fade in at the new spot
                k = (v - OUT) / (1 - OUT); k = 1 - (1 - k) ** 3; r.pscale, op = 0.4 + 0.6 * k, k
            r.setWindowOpacity(max(0.0, min(1.0, op))); r.update()
        def fin():
            self._ganim = None; r.pscale = 1.0; r.setWindowOpacity(1.0); hires(False)
            if r.d != d:
                r._set_d(d)
            r.move(c.x() - r.width() // 2, c.y() - r.height() // 2)
            self._ring_home is not None and self.dock_ring()
        an.valueChanged.connect(step); an.finished.connect(fin)
        self._ganim = an; an.start(); r.raise_()

    def _ring_dragged(self):
        """Dragging the sphere while the chat is open drags the chat along."""
        if not self.panel.isVisible() or getattr(self, "_panim", None):
            return
        o = self.panel.orb.mapToGlobal(self.panel.orb.rect().center())
        self.panel.move(self.panel.pos() + (self.ring.geometry().center() - o))

    def _ring_moved(self, x, y):
        if self.panel.isVisible():
            if not self.panel.big:
                save_cfg(panel_pos=[self.panel.x(), self.panel.y()])
            self.dock_ring()
        else:
            save_cfg(ring_x=x, ring_y=y)

    def place_panel(self):
        if getattr(self.panel, "big", False):
            self.panel.ring_to_corner(); return
        self.panel.setGeometry(self._panel_rect())
        if self.panel.isVisible():
            self.dock_ring(True); self.ring.raise_()

    def toggle_full(self):
        if self.full.isVisible():
            self.full.close_view()
        else:
            self._open_full()

    def _open_full(self):
        self._panel_was = self.panel.isVisible()
        if self._panel_was:
            self.panel.hide()
        self.full.on_close = self._full_closed
        self.full.open(self.state if self.state != "closed" else "ready")

    def _full_closed(self):
        if getattr(self, "_panel_was", False) and self.state != "closed":
            self.place_panel(); self.panel.setWindowOpacity(1.0); self.panel.show(); self.ring.raise_()

    def _idle_check(self):
        import ctypes
        f = self.full
        if f.isVisible() and f.windowOpacity() > 0.9 and f.shown_at_input is not None and last_input_tick() != f.shown_at_input:
            f.close_view(); return
        mins = 0   # big black screen removed (user, 2026-12-03)
        if not mins or f.isVisible():
            return
        idle = (ctypes.windll.kernel32.GetTickCount() - last_input_tick()) & 0xFFFFFFFF
        if idle > mins * 60000 and not foreground_is_fullscreen(self.geo):   # don't cover videos / full-screen apps
            self._open_full()

    def get_tools(self):
        if getattr(self, "tools", None) is None:
            import tools as _tools
            self.tools = _tools.Tools(self)
        return self.tools

    def tools_ring(self):
        self.get_tools().show_ring()

    def toggle_panel(self, *_a, want=None):
        self._end_gather()
        _w = getattr(self, "_wind", None)       # want=True/False: only open / only close (also reverses a running wind)
        if want is not None and ((not _w.opening) if (_w is not None and _w.running) else not self.panel.isVisible()) != bool(want):
            return
        QTimer.singleShot(700, self._edge_refresh)     # edge glow follows chat open / closed
        """Particles stream out of the sphere and draw the box outline, then the real box fades in (and back)."""
        if getattr(self.panel, "big", False) and self.panel.isVisible() and not getattr(getattr(self, "_wind", None), "running", False):
            self.panel._toggle_big_now(geo=False)      # closing from big: small styles first (then frozen), the wind starts from the big glass
        fx = getattr(self, "_wind", None)
        if fx is None:
            fx = self._wind = glass_ui.WindFx()        # wind: particles blow sphere <-> chat outline (demo_wind.py, approved 14:14)
        P, r = self.panel, self.ring
        opening = (not fx.opening) if fx.running else not P.isVisible()     # pressed again mid-way -> reverse
        for an_ in (getattr(P, "_fade_anim", None), getattr(P, "_pgeo", None), getattr(self, "_ganim", None)):
            if an_ is not None:
                an_.stop()
        P._pgeo = None
        if getattr(P, "_hr", False):
            P._hr = False; hires(False)
        if getattr(self, "_ganim", None) is not None:
            self._ganim = None; hires(False); r.pscale = 1.0
        target = self._panel_rect(); hc = self._ring_home or r.geometry().center()
        kw = dict(dot=max(1.8, self.home_d * 0.02), glow=float(cfg().get("ring_glow", 1.0)))
        def ring_op(a):
            r.setWindowOpacity(a)
        save_cfg(chat_open=bool(opening))      # restart reopens the chat in place if it was open (user 2026-12-06)
        if opening:
            lv = cfg().get("chat_size", "small")      # reopen in the remembered size (user 2026-12-06)
            if not P.isVisible():      # (also when reversing a close whose glass is already hidden)
                import types as _ty
                P._pgeo = _ty.SimpleNamespace(stop=lambda: None)     # 'opening glide' marker: showEvent keeps the content hidden
                P._freeze(True); P.setGeometry(target); P.setWindowOpacity(0.0); P.show(); P.raise_()
                target = self._open_size(lv)     # particles draw the FINAL size (user 2026-12-06: no small-then-big pop)
            def done():
                self._panim = None; P._pgeo = None; P.setWindowOpacity(1.0); P._freeze(False); P.raise_()
                QTimer.singleShot(170, lambda: P.isVisible() and self._panim is None and self.dock_ring(True))
            fx.play(True, hc, self.home_d / 2, target, glass=P.setWindowOpacity, ring=ring_op, done=done, **kw)
        else:
            P._freeze(True); rect = P.geometry()
            def swap():         # glass gone: the sphere goes home (invisible), the particles gather there
                P.hide(); r.setWindowOpacity(0.0); self.undock_ring(anim=False)     # chat counts as closed from here
            def done():
                self._panim = None; P.hide(); P.setGeometry(target); r.setWindowOpacity(1.0)
            fx.play(False, hc, self.home_d / 2, rect, glass=P.setWindowOpacity, ring=ring_op, swap=swap, done=done, **kw)
        self._panim = fx

    def _open_size(self, lv):
        """Chat shown (invisible, frozen): give it its remembered size's styles + rect BEFORE the particles fly."""
        P = self.panel
        if lv in ("big", "full"):
            if not P.big:
                P._toggle_big_now(geo=False)
            P.fullscr = lv == "full"
            try:
                P.full_b.sync()
            except Exception:
                pass
            rect = QApplication.primaryScreen().availableGeometry() if lv == "full" else P._big_rect()
        else:
            if P.big:
                P._toggle_big_now(geo=False)
            P.fullscr = False; rect = self._panel_rect()
        P.setGeometry(rect)
        return rect

    def _reopen_chat(self):
        """Copilot key while closed (user 12-07): the chat comes back straight in place - no sphere flash first."""
        fx = getattr(self, "_wind", None)
        if self.state != "closed" or self.panel.isVisible() or (fx is not None and fx.running):
            self.set_state("ready"); self.toggle_panel(want=True); return     # mid-animation: old path
        self.state = "ready"; save_cfg(chat_open=True); self.open_in_place(); self.set_state("ready")

    def open_in_place(self):
        """After a restart with the chat open (user 2026-12-06): no sphere first - the particles burst from the chat's own
        centre and draw its outline in place, the glass fades in, then the sphere appears in its chat slot."""
        P, r = self.panel, self.ring
        if P.isVisible() or getattr(getattr(self, "_wind", None), "running", False):
            return
        fx = getattr(self, "_wind", None)
        if fx is None:
            fx = self._wind = glass_ui.WindFx()
        target = self._panel_rect(); lv = cfg().get("chat_size", "small")
        if self._ring_home is None:
            self._ring_home = r.geometry().center()
        r.setWindowOpacity(0.0)
        import types as _ty
        P._pgeo = _ty.SimpleNamespace(stop=lambda: None)
        P._freeze(True); P.setGeometry(target); P.setWindowOpacity(0.0); P.show(); P.raise_()
        target = self._open_size(lv)
        def done():
            self._panim = None; P._pgeo = None; P.setWindowOpacity(1.0); P._freeze(False); P.raise_()
            def ring_in():
                if P.isVisible() and self._panim is None:
                    self.dock_ring(False); glass_ui.fade(r, 1, 320)
            QTimer.singleShot(120, ring_in)
            QTimer.singleShot(200, self._type_focus)
        kw = dict(dot=max(1.8, self.home_d * 0.02), glow=float(cfg().get("ring_glow", 1.0)))
        c = target.center(); rad = max(20, min(target.width(), target.height()) // 4)
        self._panim = fx      # user 12-07: the chat's close (vanish) played backwards - dust drifts in, forms the outline, glass fades in
        fx.play(True, c, rad, target, glass=P.setWindowOpacity, ring=lambda a: None, done=done, gather=True, **kw)
        QTimer.singleShot(700, self._edge_refresh)

    # ---------- keys ----------
    def _keys(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 9878))
        t = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:                                   # key listener runs on its own and outlives the app; start it only if missing
            t.bind(("127.0.0.1", 9880)); t.close()
            subprocess.Popen([str(HERE / ".venv" / "Scripts" / "pythonw.exe"), str(HERE / "keyhook.py")],
                             cwd=str(HERE), creationflags=0x00000008 | 0x00000200)
        except OSError:
            t.close(); log("key listener already running")
        log("coach v3 listening for Copilot key")
        while True:
            d, _ = s.recvfrom(64)
            if d in (b"down", b"key"):
                self.ui(self._down)
            elif d == b"up":
                self.ui(self._up)
            elif d == b"space":
                self.ui(self._toggle_pause)
            elif d in (b"left", b"right"):
                self.ui(lambda d=d: self._speed(10 if d == b"right" else -10))

    def _ring_click(self, where):
        if self.state != "speaking":
            if where == "center":      # user 12-07: one mouse click on the sphere opens / hides the chat
                self._ring_tog_at = time.time(); self.toggle_panel()
            return
        if where == "center":
            self._toggle_pause()
        else:
            self._speed(10 if where == "right" else -10)

    def _ring_dbl(self):
        if time.time() - getattr(self, "_ring_tog_at", 0) < 0.8:
            return      # the first click of this double-click already toggled the chat
        self.toggle_panel()

    def _toggle_pause(self):
        sp = self.speaker; sp.paused = not sp.paused; self.ring.paused = sp.paused
        self.panel.set_title(self.mode, "speaking", "Paused - press Space to continue" if sp.paused else None)

    def _speed(self, step):
        from borg_core import SPEED_LEVELS
        lvl = max(-3, min(3, int(cfg().get("speed_level", 0)) + (1 if step > 0 else -1)))
        save_cfg(speed_level=lvl, rate=SPEED_LEVELS[lvl])
        self.ring.speed_level = lvl; self.ring.flash = ("right" if step > 0 else "left", time.time())
        self.speaker.rerate()
        from borg_core import SPEED_LABELS
        self.panel.set_title(self.mode, "speaking", "Speed %s" % SPEED_LABELS[lvl])

    def _down(self):
        now = time.time(); self.key_held = True
        if now - self.last_tap_up < cfg().get("double_tap_seconds", 1.2) and self.state != "closed":
            self.last_tap_up, self.swallow_up = 0.0, True
            self.close(); return
        self.swallow_up, self.down_at, self.opened_now = False, now, False
        if cfg().get("text_only") and (self.state == "closed" or (self.state == "ready" and not self.panel.isVisible())):
            # type-only mode: the Copilot key just opens the chat (user 12-07: otherwise key = mic only, sphere click = chat)
            self.opened_now = True; self.swallow_up = True; self.last_tap_up = now
            self._reopen_chat()
            QTimer.singleShot(1500 if getattr(self, "_panim", None) else 750, self._type_focus); return
        if self.state == "closed" and cfg().get("chat_was_open"):
            # user 12-07: the chat was open when it closed -> it comes back open, mic on
            self.opened_now = True; self._reopen_chat()
            self.listen(why="Copilot key (reopen with chat)"); return
        if self.state in ("closed", "ready", "speaking"):
            self.stop_voice(); self.opened_now = True; self.listen(why="Copilot key (state %s)" % self.state)
        elif self.state == "thinking":
            self.opened_now = True; self.listen(why="Copilot key while thinking")     # extra request: runs in parallel with the current work

    def _up(self):
        self.key_held = False
        if self.swallow_up:
            self.swallow_up = False; return
        held = time.time() - self.down_at
        if held < self.HOLD:
            self.last_tap_up = time.time()
        if self.state == "listening" and (held >= self.HOLD or not self.opened_now):
            threading.Thread(target=self._finish, daemon=True).start()

    def mic_button(self):
        if self.state == "listening":
            threading.Thread(target=self._finish, daemon=True).start()
        elif self.state != "thinking":
            self.stop_voice(); self.listen(why="mic button / sphere click (state %s)" % self.state)

    def close(self):
        self.gen += 1; self.rec.cancel(); self.speaker.stop()
        a = self.acp.get(self.mode)
        if self.busy and a:
            a.cancel()
        self.set_state("closed")

    def stop_voice(self):
        self.speaker.stop()
        if self.state == "speaking":
            self.set_state("thinking" if self.busy else "ready")

    # ---------- listening ----------
    def set_text_only(self, on):
        """Type-only mode (user 2026-12-04): the mic never opens; the Copilot key just opens the chat for typing."""
        on = bool(on); save_cfg(text_only=on); log("type only:", on)
        b = self.panel.txt_b; b.on = on; b.update()
        if on and self.state == "listening":
            self.rec.cancel(); self.auto = None; self.set_state("ready")
        elif self.state == "ready":
            self.set_state("ready")

    def _type_focus(self):
        import ctypes
        p = self.panel
        if not p.isVisible():
            return
        p.raise_(); p.activateWindow(); ctypes.windll.user32.SetForegroundWindow(int(p.winId())); p.box.setFocus(Qt.OtherFocusReason)
        QTimer.singleShot(0, self.ring.raise_)

    def dictate_toggle(self):
        """Dictation button inside the chat box: click -> talk -> words typed into the box (never sent). Click again = stop now.
        Works in type-only mode too (he clicked it on purpose)."""
        if self.state == "listening":
            if getattr(self, "dictate", False):
                self.auto = None; threading.Thread(target=self._finish, daemon=True).start()
            else:
                self.dictate = True; self.set_state("listening", "Dictating - your words go into the box")
            return
        self.dictate = True; self.speaker.stop()
        self.listen(force=True, why="dictation")
        if self.state == "listening":
            self.set_state("listening", "Dictating - talk, your words go into the box")
        else:
            self.dictate = False

    def listen(self, force=False, why="?"):
        self.auto = None; self.want_answer = False
        if not force:
            self.dictate = False
        if cfg().get("text_only") and not force:         # type-only: never open the mic, open the chat for typing instead
            log("type only: mic stays off")
            if self.state in ("closed", "ready", "speaking"):
                self.set_state("ready")
            self.toggle_panel(want=True)              # opens it, or turns a closing wind around
            QTimer.singleShot(1500 if getattr(self, "_panim", None) else 750, self._type_focus); return
        try:
            log("mic:", self.rec.start(), "| opened by:", why)   # trace who opened the mic (user 2026-12-07)
        except Exception as e:
            log("mic failed", e); self.set_state("ready", "Microphone problem"); return
        self.set_state("listening")
        self.auto = {"t0": time.time(), "spoke": False, "quiet_since": None, "timeout": False}
        if not getattr(self, "dictate", False):      # dictation only types words: no screenshot needed
            threading.Thread(target=self._grab_context, daemon=True).start()

    def _grab_context(self):
        try:
            self.ring_hidden_for_shot = True
            hotkey.screenshot(str(CTX / "latest.png"))
            snap = hotkey.snapshot(); snap["captured_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            (CTX / "latest.json").write_text(json.dumps(snap, indent=1, ensure_ascii=False), encoding="utf-8")
            self.sel = snap.get("selection") or {}
        except Exception as e:
            log("context failed", e); self.sel = {}

    def _finish(self):
        if not self.rec.on:
            return
        g = self.gen
        self.ui(lambda: g == self.gen and self.set_state("thinking", "Borg-decoding what you said."))   # red ring shrinks to a point, turns purple there, opens purple
        self.decoding = True   # spin doctor must not reset the sphere while speech is decoding
        try:
            audio = self.rec.stop()
            text = self.stt.text(audio) if len(audio) > 8000 else ""
        finally:
            self.decoding = False
        log("heard:", text)
        if g != self.gen:
            return
        if getattr(self, "dictate", False):   # dictation tool: words go into the chat bar, nothing is sent
            self.dictate = False
            def put():
                if text:
                    self.panel.box.setText((self.panel.box.text() + " " + text).strip())
                self._type_focus()
                self.set_state("thinking" if self.busy else "ready", "Dictated - edit, then press send" if text else "Didn't catch that - click the dictation button and try again")
            self.ui(put); return
        if not text:
            self.ui(lambda: g == self.gen and self.set_state("ready", "Didn't catch that — tap and try again")); return
        self.ask(self.panel.take_files(text))

    _online_ok = 0.0

    def online(self):
        """Can we reach Claude? TCP connect to the API (1.5 s max). A success is trusted for 30 s (no delay per question)."""
        if time.time() - self._online_ok < 30:
            return True
        for host in ("api.anthropic.com", "1.1.1.1"):
            try:
                socket.create_connection((host, 443), timeout=1.5).close()
                self._online_ok = time.time(); return True
            except OSError:
                continue
        log("offline: no connection to api.anthropic.com / 1.1.1.1")
        return False

    def _stop_now(self):
        """/stop (user 2026-12-06): cut the current answer at once - like closing, but the chat stays open. Free."""
        was = self.busy
        self.gen += 1; self.speaker.stop()
        a = self.acp.get("borg")
        if was and a:
            a.cancel()
        self._stop_gen = getattr(self, "_stop_gen", 0) + 1; nj = 0
        for w in list(getattr(self, "_live_w", set())):     # /stop = supreme order: parallel jobs too (user 2026-12-07)
            try:
                w.cancel(); nj += 1
            except Exception:
                log("stop worker failed", traceback.format_exc()[-200:])
        was = was or nj > 0
        log("slash stop, busy was", was, "jobs cancelled", nj)
        self.ui(lambda: (self.panel.meta("Stopped." + ("" if was else " (I wasn't working.)") + "  /retry for a new answer \u00b7 free"),
                         self.set_state("ready", "Stopped")))

    def quit_all(self, why="button"):
        """Quit everything (user 2026-12-07): voice, mic, AI engines, parallel jobs, then the app. keyhook.py stays
        running on purpose, so the Copilot key starts Borg again (else Windows opens Microsoft Copilot)."""
        import subprocess
        log("QUIT requested:", why)
        try:
            save_cfg(chat_open=False)
        except Exception:
            pass
        try:
            self.gen += 1; self.speaker.stop(); self.rec.cancel()
        except Exception:
            pass
        procs = list(self.acp.values()) + list(getattr(self, "workers", []) or []) + list(getattr(self, "_live_w", set()) or [])
        for a in procs:
            pid = getattr(getattr(a, "p", None), "pid", None)
            if pid:
                try:   # /T = also the engine's own children; hidden window
                    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=5, creationflags=0x08000000)
                except Exception:
                    log("quit: kill failed", pid, traceback.format_exc()[-200:])
        self.ui(lambda: (self.panel.hide(), QTimer.singleShot(150, QApplication.instance().quit)))   # GUI thread, from anywhere
        threading.Timer(3.0, lambda: os._exit(0)).start()    # safety net if a thread keeps the app alive

    def _again(self):
        """/again: speak the last answer again (free, no model call)."""
        says = [x.strip() for x in (getattr(self, "_last_says", None) or []) if x.strip()]
        if not says:
            self.panel.meta("Nothing to repeat yet."); return
        self.speaker.stop()
        for x in says:
            self.speaker.say(x)
        self.panel.meta("Saying it again" + (" - but my voice is muted (/unmute)" if cfg().get("mute") else "") + " \u00b7 free")

    def _doctor_now(self):
        """/doctor (user 2026-12-06): the app checks itself with health.py - works even when Borg is stuck. Free."""
        head = "Doctor check failed - see hotkey.log."; msg = head
        try:
            import health
            a = self.acp.get("borg"); lines = health.report(a if self.busy else None, getattr(self, "usage_info", None))
            if not self.busy:
                eng = getattr(a, "p", None)
                lines.append("main chat: " + ("engine STOPPED - restart the app" if eng is not None and eng.poll() is not None else "idle, ready"))
            if self.speaker.busy():
                lines.append("voice: speaking")
            bad = [x for x in lines if any(w in x for w in ("DOWN", "STUCK", "STOPPED", "stopped", "limit reached", "not connected", "100% used"))]
            head = "All good." if not bad else "Problem: " + bad[0]
            msg = f"**{head}**\n\n" + "\n".join("- " + x for x in lines) + "\n\nStill weird? `/doctor` + the problem = AI check (tokens)."
        except Exception:
            log("doctor cmd failed", traceback.format_exc())
        self._doc_note(msg); self.speaker.say(head[:120])

    def ask_text(self, t):
        x = expand_slash(t)     # slash/dash shortcuts (user 2026-12-06)
        if x != t:
            log("slash:", t[:40], "->", x[:80])
            try:
                c = slash_find(SLASH_RX.match(t).group(1).lower()); u = dict(cfg().get("slash_use") or {})
                u[c[0]] = u.get(c[0], 0) + 1; save_cfg(slash_use=u)     # 'Most used' in the popup
            except Exception:
                pass
        if x.startswith("__"):
            sp, _, rest = x.partition(" ")
            if sp == "__stop__":
                self._stop_now(); return
            if sp == "__again__":
                self._again(); return
            if sp == "__quit__":
                if self.busy and time.time() - getattr(self, "_quit_arm", 0) > 10:
                    self._quit_arm = time.time()
                    self.panel.meta("I'm still working - type /quit again to quit anyway \u00b7 free"); return
                self.quit_all("slash"); return
            if sp == "__doctor__" and not rest:
                self.panel.add("You", t, "#cfe6ff"); threading.Thread(target=self._doctor_now, daemon=True).start(); return
            if sp == "__doctor__":
                x = "Doctor (read skills\\doctor\\SKILL.md first): " + rest
            elif sp == "__retry__":
                q = getattr(self, "_last_q", "")
                if not q:
                    self.panel.meta("Nothing to retry yet."); return
                x = ("Retry: I didn't like your last answer. Think again and give a better, different one"
                     + (f" ({rest})" if rest else "") + ". My message was: " + q)
        t = x
        # B28 (fixed 2026-12-05 night): typed while Borg is busy used to vanish. Now it goes through ask() like a spoken
        # message: shown at once, and handled by a parallel helper (same path as voice) - never dropped.
        if self.state == "closed":
            self.set_state("ready")
        if self.busy:
            log("typed while busy -> parallel:", t[:120])
        threading.Thread(target=self.ask, args=(t,), daemon=True).start()

    # ---------- modes ----------
    def _route(self, text):
        low = text.lower().strip()
        m = re.match(r"^\W*(hey\W+)?(ableton|able\s*ton)\b[\s,.!?:-]*(.*)$", low, re.S)
        if m and cfg().get("coach_enabled", False):   # Coach retired: Borg does it all (user 2026-12-05)
            return "coach", text[len(text) - len(m.group(3)):] if m.group(3) else ""
        m = re.match(r"^\W*(hey\W+)?(borg|bork|board)\b[\s,.!?:-]*(.*)$", low, re.S)
        if m:
            return "borg", text[len(text) - len(m.group(3)):] if m.group(3) else ""
        return (self.mode if cfg().get("coach_enabled", False) else "borg"), text

    TYPE_ON = re.compile(r"^\W*(type[\s-]*only|text[\s-]*(only|mode)|typing[\s-]*mode)(\s+(mode|on|please))*\W*$", re.I)
    TYPE_OFF = re.compile(r"^\W*(voice[\s-]*(mode|on)|talk[\s-]*mode)(\s+(on|please))*\W*$", re.I)

    def _local(self, text, kind, arg):
        """Free local command (token saver 2026-12-06): answered by the app itself, no model call, 0 tokens."""
        name, mcol = MODES["borg"]["name"], MODES["borg"]["color"]
        log("local cmd:", kind, text)
        self.ui(lambda: self.panel.add("You", text, "#cfe6ff"))
        try:
            if kind == "time":
                msg = time.strftime("It's %H:%M, %A %d %B.")
            elif kind == "usage":
                self._fetch_usage(); u = re.sub(r"<[^>]+>", "", getattr(self, "usage_txt", "") or "")
                msg = ("Usage: " + u + ".") if u else "I couldn't read the usage right now."
            elif kind in ("mute", "unmute"):
                want = kind == "mute"
                msg = "Muted. Say unmute to hear me again." if want else "Voice is back on."
                if bool(cfg().get("mute")) != want:
                    self.ui(self.panel.toggle_mute)
            elif kind == "volup":
                _vol_keys(0xAF, 5); msg = "Volume up."
            elif kind == "voldown":
                _vol_keys(0xAE, 5); msg = "Volume down."
            elif kind == "volset":
                n = max(0, min(100, int(arg))); _vol_keys(0xAE, 50); _vol_keys(0xAF, n // 2); msg = f"Volume set to {n} percent."
            elif kind == "open":
                os.startfile(str(arg)); msg = f"Opening {arg.stem}."
            else:
                msg = "Done."
        except Exception as e:
            log("local cmd failed", e); msg = "That didn't work, sorry."
        self.ui(lambda: (self.panel.add(name, msg + "  (free, 0 tokens)", mcol), self.set_state("ready")))
        if kind != "mute":
            self.speaker.say(msg)

    def ask(self, text, _shown=False):
        with self._turn_lock:                 # B42: decided under the same lock as _restart_check
            if self.restarting:
                self._park(text); return
            self._in_ask += 1
        try:
            return self._ask(text, _shown)
        finally:
            with self._turn_lock:
                self._in_ask -= 1

    def _ask(self, text, _shown=False):
        for rx, on in ((self.TYPE_ON, True), (self.TYPE_OFF, False)):
            if rx.match(text or ""):
                self.ui(lambda on=on: (self.set_text_only(on), self.panel.meta("Type only is ON - the mic stays off, just type." if on else "Voice mode is ON - the mic works again.")))
                return
        acc = cc_account(text)
        if acc:   # 'account 1/2' -> switch login at once, no model call (user 2026-12-09)
            n = "1" if acc == "default" else "2"
            try:
                exe = os.environ.get("BORG_AGENT_CLI") or os.path.join(os.environ.get("LOCALAPPDATA", ""), "Borg", "bin", "borg.exe")
                r = subprocess.run([exe, "accounts", "use", "claude", acc], capture_output=True, text=True, timeout=20, creationflags=0x08000000)
                msg = f"Switched to account {n}." if r.returncode == 0 else f"Switch to account {n} failed: {(r.stderr or r.stdout)[:200]}"
            except Exception as e:
                msg = f"Switch to account {n} failed: {e}"
            log("account switch (typed):", acc, msg)
            MANUAL_ACCT[0] = time.time() + 1800   # pause the 80% rule so his choice sticks (user 12-13)
            val = None
            if msg.startswith("Switched"):   # name + usage numbers fetched first, then shown in the same UI step (user 2026-12-09)
                val = self.panel._acct_read(publish=False); self._fetch_usage()
            def show(val=val):
                if val and val[0]:
                    self.panel._acct = val; self.panel.acctline.setText(val[0])
                self._stats(); self.panel.add("You", text, "#cfe6ff"); self.panel.meta(msg)
            self.ui(show)
            self.speaker.say(msg); return
        if OPEN_UI_RE.match(text or ""):      # 'UI' / 'open the UI' -> open the chat at once, no model call
            log("open-ui:", text); self.ui(lambda: self.set_state("ready")); return
        lc = local_cmd(text)
        if lc:
            self._local(text, *lc); return
        mode, rest = self._route(text)
        switched = mode != self.mode
        self.mode = mode
        col = "#cfe6ff"
        if not _shown:
            self.ui(lambda: self.panel.add("You", text, col))
        if not rest.strip():
            hello = "Coach here. What do you want to work on in Ableton?" if mode == "coach" else "Borg here. What can I do for you?"
            self.ui(lambda: (self.set_state("ready"), self.panel.add(MODES[mode]["name"], hello, MODES[mode]["color"])))
            self.speaker.say(hello); return
        pc, self.pending_clear = getattr(self, "pending_clear", False), False
        if re.match(r"^\s*clear\s+(and\s+)?save\b", rest, re.I):     # /clear save = old full save (user 2026-12-07)
            self._fresh(mode, save=True); return
        if is_clear_cmd(rest) or (pc and YES_RE.match(rest) and len(rest.split()) <= 6):
            self._fresh(mode); return
        if getattr(self, "switching", False):   # spoke during a topic switch -> hold it for the new chat, no helper (user 2026-12-07)
            self._held = getattr(self, "_held", []) + [text]; log("held during switch:", text[:120])
            self.ui(lambda: self.panel.meta("Got it - I'll answer right after the topic switch."))
            return
        if mode == "borg" and not self.busy:
            ps, self._pending_switch = getattr(self, "_pending_switch", None), None
            if ps and YES_RE.match(rest) and len(rest.split()) <= 6:
                gate_log(f"asked {ps[0]} -> YES | {ps[1][:80]!r}"); self._pre_switch(mode, ps[0]); text = rest = ps[1]
            elif ps and NO_SW_RE.match(rest) and len(rest.split()) <= 6:
                gate_log(f"asked {ps[0]} -> NO | {ps[1][:80]!r}")
                self._gate_no = getattr(self, "_gate_no", set()) | {ps[0]}; text = rest = ps[1]
            elif ps:
                gate_log(f"asked {ps[0]} -> other answer, dropped | {rest[:80]!r}")
            elif GOBACK_RE.match(rest) and getattr(self, "_prev", None):
                self._go_back(mode); return
            else:
                gt = topic_gate(rest, getattr(self, "topic", None))
                if gt and gt[0] == "switch":
                    gate_log(f"SWITCH {self.topic} -> {gt[1]} (phrase + '{gt[2]}') | {rest[:80]!r}"); self._pre_switch(mode, gt[1])
                elif gt:   # user 2026-12-22: no 'Switch to X? Yes or no?' - it dropped his question 4x; answer here, the reply's [[TOPIC]] tag switches after
                    gate_log(f"no ask, answer here ({gt[1]}) | {rest[:80]!r}")
        if self.busy:
            self._ask_parallel(mode, text, rest); return
        if not self.online():          # offline mode message (build queue #7, 2026-12-05 night): don't hang 6 min on the watchdog
            self.ui(lambda: (self.panel.add(MODES[mode]["name"], OFFLINE_MSG, MODES[mode]["color"]), self.set_state("ready", "Offline")))
            self.speaker.say(OFFLINE_SAY); return
        self.busy = True; self.t_start = time.time(); self.tokens_txt = ""; STEPS_SINCE[0] = self.t_start
        if mode == "borg" and not rest.startswith("Retry: "):
            self._last_q = rest              # for /retry
        self.ui(lambda: self.set_state("thinking"))
        write_status(main={"state": "busy", "since": time.strftime("%H:%M:%S"), "question": rest[:200]})
        g = self.gen; do_clear = False; topic_switch = None
        try:
            while not getattr(self.acp.get(mode), "sid", None):
                time.sleep(0.2)
            sel = getattr(self, "sel", {}) or {}
            where = (sel.get("track") or {}).get("name", "?")
            dev, par = (sel.get("device") or {}).get("name"), (sel.get("parameter") or {}).get("name")
            prompt = (f"[{now_tag()}. Voice ({MODES[mode]['name']} mode{' - just switched' if switched else ''})."
                      + ((f" Ableton selection: track '{where}'" + (f", device '{dev}'" if dev else "") + (f", knob '{par}'" if par else "") + ".") if where != "?" else "")
                      + f" Context: context\\latest.json + context\\latest.png. Follow {MODES[mode]['rules']}: "
                      "speak inside <say>…</say>, start with a short <say> right away." + slang_tag(mode) + (skill_tag(rest) if mode == "borg" else "") + "]\n" + rest)
            _note, self._fresh_note = getattr(self, "_fresh_note", None), None
            if _note and mode == "borg":
                prompt = _note + "\n\n" + prompt          # rules for a fresh chat ride along with the first message (no warm-up turn)
            full, fs = [], FastSay(self.speaker.say); self.n_steps = 0
            name, mcol = MODES[mode]["name"], MODES[mode]["color"]
            acts_ = []                                   # proof receipt (user 2026-12-07): real actions of this turn
            try:
                import proof as _proof; snap_ = _proof.snapshot()
            except Exception:
                _proof = snap_ = None

            def on_text(t):
                if g != self.gen:
                    return
                if not full and t.strip():
                    _tf.append(time.time())   # timing log: first words
                    self.ui(self.ring.burst)          # answer starts: bright burst
                full.append(t); fs.feed(t)
                if mode == "borg" and "[[" in "".join(full[-3:]):
                    _st = parse_steps("".join(full))
                    if _st != getattr(self, "_st_last", None):
                        self._st_last = _st; self.ui(lambda st=_st: self.panel.set_steps(st))
                shown = split_suggest(re.sub(r"</?say>|\[\[CLEAR\]\]", "", "".join(full)))[0]
                self.ui(lambda: self.panel.stream(name, shown, mcol))

            def on_event(up):
                k_ = up.get("sessionUpdate")
                if k_ == "tool_call" and g == self.gen and _proof:
                    try:
                        acts_.append(_proof.act_text(up))
                    except Exception:
                        pass
                if g == self.gen and k_ in ("tool_call", "tool_call_update"):
                    self.ui(lambda u=dict(up): self.panel.step_event(u)); self.n_steps += 1 if k_ == "tool_call" else 0
                elif g == self.gen and k_ == "agent_thought_chunk":
                    self.ui(lambda t=str((up.get("content") or {}).get("text", "")): self.panel.think(t))
                if up.get("sessionUpdate") == "tool_call":
                    self.ui(self.ring.pulse)          # each work step: a small glow pulse
                if up.get("sessionUpdate") == "tool_call" and self.state == "thinking":
                    ri = up.get("rawInput") if isinstance(up.get("rawInput"), dict) else {}
                    tt = str(ri.get("action") or up.get("title") or up.get("kind") or "")[:50]
                    self.ui(lambda: self.panel.set_title(self.mode, "thinking", borg_word(tt)))
            _tf, _t0 = [], time.time()
            reply = self.acp[mode].prompt(prompt, on_text=on_text, on_event=on_event)
            log(f"timing: first words {(_tf[0] - _t0) if _tf else -1:.1f} s, done {time.time() - _t0:.1f} s, {type(self.acp[mode]).__name__}")
            says = re.findall(r"<say>(.*?)</say>", reply, re.S)
            if g == self.gen and mode == "borg" and says:
                self._last_says = says           # for /again
            do_clear = g == self.gen and "[[CLEAR]]" in reply and mode == "borg"
            self.want_answer = g == self.gen and not do_clear and any(x.strip().endswith("?") for x in says)   # any question -> reopen mic
            self.pending_clear = bool(says) and not do_clear and re.search(r"clear (the|this|our)? ?(chat|conversation)[^<]*\?", says[-1], re.I) is not None
            log(f"{mode} replied:", reply.replace("\n", " | ")[:1500])
            try:
                if save_tags(reply):
                    self.ui(lambda: self.panel.meta("Saved to notes \u00b7 free"))
            except Exception:
                log("save tag failed", traceback.format_exc()[-300:])
            shown, sug = split_suggest(re.sub(r"</?say>|\[\[CLEAR\]\]", "", reply))
            self.ui(lambda: (self.panel.stream(name, shown, mcol, done=True), self.panel.box.suggest_next(sug)))
            if mode == "borg" and g == self.gen:      # no steps this turn -> the list slides away
                _st = parse_steps(reply) or file_steps(); self._st_last = _st; self.ui(lambda st=_st: self.panel.set_steps(st))
            _ask = ASK_RX.findall(reply)
            if _ask and g == self.gen:
                self.ui(lambda a=_ask[-1]: self.panel.show_ask(a))
            _d, _n = time.time() - (self.t_start or time.time()), self.n_steps
            self.ui(lambda: self.panel.meta(f"answered in {_d:.1f} s \u00b7 {_n} step{'s' if _n != 1 else ''} \u00b7 {time.strftime('%H:%M')}"))
            if _proof and g == self.gen:
                try:
                    _jd = bool(getattr(self, "_st_last", None)) and all(x.get("done") for x in self._st_last)
                    _rc, _rw = _proof.check(text, reply, acts_, snap_, job_done=_jd)
                    _sw = [w for w in _rw if w.startswith("spec")]
                    if _sw and not (text or "").startswith("[Spec gate"):   # spec gate (user 12-15): send Borg back once
                        self._gate_msg = ("[Spec gate - automatic, from the app, not the user.] Your job did not pass: " + "; ".join(_sw)
                                          + ". Fix it now (or write the missing spec.md lines with check:/review:), then give the **Spec check:**."
                                          " If you cannot fix it, tell him plainly which order is missed.")
                    elif _sw:
                        self._turn_ui(flash="\u26a0 Spec gate still failing: " + "; ".join(_sw)[:200])
                    self.ui(lambda: self.panel.meta(_rc)); log("receipt:", _rc)
                    _fg = mode == "borg" and not do_clear and _proof.finish_gate(reply, len(getattr(self.acp[mode], "bg_jobs", None) or {}), getattr(self, "_st_last", None))
                    if _fg and not getattr(self, "_gate_msg", None) and not (text or "").startswith("[Finish guard"):   # finish guard (user 12-16): send back once
                        self._gate_msg = ("[Finish guard - automatic, from the app, not the user.] You stopped without reporting: " + _fg
                                          + (" (still running: " + ", ".join(v[0] for v in dict(getattr(self.acp[mode], "bg_jobs", None) or {}).values()) + " - wait for it with a blocking exec poll, then give the result)" if getattr(self.acp[mode], "bg_jobs", None) else "")
                                          + ". Finish the job now (run commands blocking, never park), then end with a <say> saying Done or what failed + what is next.")
                    elif _fg and (text or "").startswith("[Finish guard"):
                        self._turn_ui(flash="\u26a0 Borg stopped without reporting: " + _fg[:150])
                except Exception:
                    log("receipt failed", traceback.format_exc()[-300:])
            with open(CTX / f"{mode}_transcript.md", "a", encoding="utf-8") as f:
                f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')}\n**User:** {text}\n\n**{name}:** {shown}\n")
            tops = TOPIC_RX.findall(reply); new_t = norm_topic(tops[-1]) if tops and tops[-1].strip() else None
            if mode == "borg" and g == self.gen:
                _tw = check_topic(new_t, text)                          # free topic checker (user 2026-12-07)
                if _tw:
                    self._turn_ui(flash="\u26a0 " + _tw)
            if mode == "borg" and not new_t and g == self.gen:   # tag missing -> keep last topic, so size check + topic line still work (user 2026-12-07)
                new_t = norm_topic(getattr(self, "topic", None)) or "general"; log("no [[TOPIC]] tag - kept topic", new_t)
            if mode == "borg" and new_t and g == self.gen:
                log_topic_chat(new_t, text, shown)
                self._last_ex = (text, shown); self._idle_done = False   # for the idle fresh start
                self.n_turns = getattr(self, "n_turns", 0) + 1; old_t = norm_topic(getattr(self, "topic", None)) or None
                if not do_clear and old_t and new_t != old_t:
                    topic_switch = (old_t, new_t, text, shown); self.switching = True   # topic changed -> file notes, fresh chat
                elif not do_clear and int((getattr(self, "tokens_live", None) or (0, 0))[0] or 0) >= int(cfg().get("chat_max_tokens", 60000)):
                    topic_switch = (new_t, new_t, text, shown); self.switching = True   # chat too BIG (tokens, not turns; user 2026-12-06) -> summary + fresh chat
                if topic_switch and getattr(self.acp[mode], "bg_jobs", None):
                    # User 2026-12-09: a background job of THIS chat could never report 'done' in a new chat -> wait for it
                    # (watcher loop switches once bg_jobs is empty; bg_jobs self-clears after 10 min, so the wait is bounded).
                    _w = getattr(self, "_fresh_wait", None)
                    self._fresh_wait = (_w[0] if _w else topic_switch[0], topic_switch[1])
                    log(f"fresh start waits for {len(self.acp[mode].bg_jobs)} background job(s): {self._fresh_wait}")
                    topic_switch = None; self.switching = False
                    self._turn_ui(flash="\u23f3 New chat waits until the background job finishes")
                self.topic = new_t
                save_cfg(chat_topic=new_t, chat_turns=self.n_turns, chat_sid=self.acp[mode].sid)   # survives restart
                self._turn_ui()
            if "<say>" not in reply and reply.strip() and g == self.gen:
                for s_ in re.split(r"(?<=[.!?])\s+", reply)[:2]:
                    self.speaker.say(s_)
        except TimeoutError as e:
            log("ask stuck - watchdog cancelled:", e)
            threading.Thread(target=self._explain_failure, args=(mode,), daemon=True).start()
            msg = "Sorry, I got stuck and stopped myself. Please ask me again."
            self.ui(lambda: (self.panel.add(MODES[mode]["name"], msg + " (watchdog: no activity for 6 minutes)", MODES[mode]["color"]),
                             self.set_state("ready", "Stopped a stuck request")))
            self.speaker.say(msg)
        except Exception:
            log("ask failed", traceback.format_exc())
            self._online_ok = 0.0
            if not self.online():
                self.ui(lambda: (self.panel.add(MODES[mode]["name"], OFFLINE_MSG, MODES[mode]["color"]), self.set_state("ready", "Offline")))
                self.speaker.say(OFFLINE_SAY); return
            threading.Thread(target=self._explain_failure, args=(mode,), daemon=True).start()
            self.ui(lambda: self.set_state("ready", "Something went wrong — see hotkey.log"))
        finally:
            self.busy = False
            write_status(main={"state": "idle", "last_done": time.strftime("%H:%M:%S"), "last_question": rest[:200]})
            self.ui(lambda: self.state == "thinking" and not self.jobs and self.set_state("speaking" if self.speaker.busy() else "ready"))
            self.ui(self._maybe_listen)
            self.last_dur = time.time() - (self.t_start or time.time()); self.t_start = None
            self.last_dur_end = time.time()
            self.tokens_txt = token_text(getattr(self.acp.get(mode), "last_result", None), getattr(self.acp.get(mode), "last_usage", None))
            threading.Thread(target=self._fetch_usage, daemon=True).start()
            _gm, self._gate_msg = getattr(self, "_gate_msg", None), None
            if _gm and not do_clear and not topic_switch:
                log("spec gate send-back:", _gm[:300]); threading.Thread(target=self.ask, args=(_gm,), daemon=True).start()
        if do_clear:                      # Borg decided (from context) that the user wants to clear the chat
            self._fresh(mode)
        elif topic_switch:
            self._topic_switch(mode, *topic_switch)
        self._drain_held()

    # ---------- parallel requests ----------
    jobs = 0
    workers = []      # idle extra Borg sessions, reused

    def _worker(self):
        while self.workers:
            w = self.workers.pop()
            if w.p.poll() is None:
                return w
        w = self._conn()
        w.prompt(f"You are an extra parallel helper of the voice app. Read {HERE}\\BORG_VOICE.md and "
                 "context\\memory\\profile.md, log.md, todo.md now. Other Borg sessions may be working at the same time: "
                 "do NOT run restart.ps1 (tell the user a restart is needed instead) and avoid editing a file another task is "
                 "editing. context\\status.json shows what the main Borg is doing. Never claim something is done or describe "
                 "the current state without checking it in your own turn. Reply only: ok")
        return w

    def _ask_parallel(self, mode, text, rest):
        self.jobs += 1; n = self.jobs + 1; t0 = time.time()
        name = f"{MODES[mode]['name']} #{n}"; mcol = helper_color(name)     # parallel job: its own colour, not Borg orange
        self.ui(lambda: (self.set_state("thinking", f"Borging on {self.jobs + (1 if self.busy else 0)} things"),
                         self.panel.add(name, "On it, working on this at the same time.", mcol)))
        self.speaker.say("Okay, I'll work on that at the same time.")
        try:
            w = self._worker(); sg = getattr(self, "_stop_gen", 0)
            self._live_w = getattr(self, "_live_w", set()); self._live_w.add(w)
            reply = w.prompt(f"[{now_tag()}. Voice ({MODES[mode]['name']} mode) - parallel task while the main conversation is busy. "
                             f"Context: context\\latest.json + context\\latest.png. Follow {MODES[mode]['rules']}: speak inside "
                             "<say>.</say>; keep it short; don't restart the app.]\n" + rest)
            self.workers.append(w); self._live_w.discard(w)
            if getattr(self, "_stop_gen", 0) != sg:      # /stop while it worked -> drop its answer quietly
                log(f"parallel {name} stopped by /stop"); return
            try:
                save_tags(reply)
            except Exception:
                pass
            shown, sug = split_suggest(re.sub(r"</?say>", "", reply).strip()); shown = shown or "(no answer)"
            if sug:
                self.ui(lambda: self.panel.box.suggest_next(sug))
            s = int(time.time() - t0)
            self.ui(lambda: self.panel.add(f"{name} ({s // 60}:{s % 60:02d})", shown, mcol))
            log(f"parallel {name} replied:", reply.replace("\n", " | ")[:800])
            with open(CTX / f"{mode}_transcript.md", "a", encoding="utf-8") as f:
                f.write(f"\n## {time.strftime('%Y-%m-%d %H:%M')} (parallel)\n**User:** {text}\n\n**{name}:** {shown}\n")
            says = re.findall(r"<say>(.*?)</say>", reply, re.S) or re.split(r"(?<=[.!?])\s+", reply)[:2]
            for s_ in says:
                self.speaker.say(s_)
        except Exception:
            log("parallel failed", traceback.format_exc())
            self.ui(lambda: self.panel.add(name, "Sorry, that parallel task failed (see hotkey.log).", mcol))
        finally:
            self.jobs -= 1
            self.ui(lambda: self.state == "thinking" and not self.busy and not self.jobs
                    and self.set_state("speaking" if self.speaker.busy() else "ready"))
            threading.Thread(target=self._fetch_usage, daemon=True).start()

    def _turn_ui(self, flash=None):
        """Fixed line under the top bar: 'Turn N of 15 · topic X' (user 2026-12-06). flash = short orange note first."""
        def show():
            if not hasattr(self, "panel"):
                return
            n, t = getattr(self, "n_turns", 0), getattr(self, "topic", None) or "?"
            _c = int((getattr(self, "tokens_live", None) or (0, 0))[0] or 0); _m = int(cfg().get("chat_max_tokens", 60000))
            norm = f"Chat {_c // 1000}k of {_m // 1000}k \u00b7 topic {t}"     # size-based fresh start (user 2026-12-06)
            if flash:
                self._flash_until = time.time() + 6.5
                self.panel.set_turn(flash, True); QTimer.singleShot(6000, lambda: self.panel.set_turn(norm))
            elif time.time() > getattr(self, "_flash_until", 0):   # don't wipe a showing warning (topic checker)
                self.panel.set_turn(norm)
        self.ui(show)

    def _drain_held(self):
        """Messages spoken during a topic switch go to the NEW chat once it's ready (user 2026-12-07), not to a helper."""
        held, self._held = getattr(self, "_held", []), []
        if held and not getattr(self, "switching", False):
            t = " ".join(held); log("sending held message:", t[:120])
            threading.Thread(target=self.ask, args=(t,), kwargs={"_shown": True}, daemon=True).start()
        elif held:
            self._held = held

    def _pre_switch(self, mode, new):
        """Free topic gate said 'new topic': switch BEFORE answering, so the answer lands in the right chat."""
        self.speaker.say(f"Switching to {new}.")
        u, r = getattr(self, "_last_ex", ("", ""))
        self._topic_switch(mode, getattr(self, "topic", None) or new, new, u, r, pre=True)
        self.busy = False               # ask() continues right away in the new chat (not to a helper)

    def _go_back(self, mode):
        """'go back' / 'wrong topic' -> return to the chat before the last switch (still loaded in this app run)."""
        a = self.acp[mode]; sid, t = self._prev; self._prev = (a.sid, getattr(self, "topic", None))
        a.sid = sid; a.bg_jobs, a.cur_step = {}, None; a.last_usage = None; self.tokens_live = None; self._fresh_note = None
        self.topic = t; save_cfg(**{MODES[mode]["cfgkey"]: sid}, chat_topic=t, chat_sid=sid)
        gate_log(f"GO BACK -> {t} ({sid})"); log(f"go back -> {t}: session {sid}")
        msg = f"Back to the previous chat ({t})."
        self.ui(lambda: (self.panel.add(MODES[mode]["name"], msg + "  (free, 0 tokens)", MODES[mode]["color"]), self.set_state("ready")))
        self._turn_ui(); self.speaker.say(msg)

    def _topic_switch(self, mode, old, new, last_user, last_reply, pre=False):
        def _clip(t, n):
            # User 2026-12-09: the handover cut my reply mid-word at 1200 chars. Drop hidden [[...]] tags,
            # allow more text, and cut at a sentence/line end with a visible '(cut)' mark.
            t = re.sub(r"\[\[[A-Z]+:?[^\]]*\]\]", "", t or "").strip()
            if len(t) <= n:
                return t
            c = t[:n]; k = max(c.rfind(". "), c.rfind("\n"), c.rfind("? "), c.rfind("! "))
            return (c[:k + 1] if k > n * 0.6 else c).rstrip() + " ...(cut)"
        """User 2026-12-06 (token saving): the topic tag changed, or 15 turns on one topic -> file a short summary in that
        topic's library folder (notes.md), then continue quietly in a fresh session that gets only the rules, the topic
        and the last exchange. Runs right after the answer (while he listens), so no waiting and no repeated request."""
        m = MODES[mode]; a = self.acp[mode]
        self.busy = True; self.switching = True; t0 = time.time()
        self.ui(lambda: self.set_state("thinking", f"Filing notes: {old}"))
        try:
            fo = topic_folder(old); fo.mkdir(parents=True, exist_ok=True)
            a.prompt(f"[Automatic topic filing - not from the user, do not speak.] Append to {fo / 'notes.md'} (create if missing) "
                     f"a section '## Chat summary {time.strftime('%Y-%m-%d %H:%M')} ({old})' of 3-8 short lines about topic "
                     f"'{old}' only: what we discussed, decisions, results, next step. Lasting preferences -> "
                     "context\\memory\\profile.md. Reply only: ok")
            old_sid = a.sid; self._prev = (old_sid, old)
            a.sid = a.call("session/new", {"cwd": a.cwd, "mcpServers": []})["sessionId"]
            a.bg_jobs, a.cur_step = {}, None   # new chat: old chat's background jobs can never report done (bug 2026-12-06)
            save_cfg(**{m["cfgkey"]: a.sid}); a.last_usage = None; self.tokens_live = None; self._tok_c0 = None; self._tok_req = 0   # new chat: drop old size
            log(f"{mode} topic switch {old} -> {new}: session {old_sid} -> {a.sid}")
            with open(CTX / f"{mode}_transcript.md", "a", encoding="utf-8") as f:
                f.write(f"\n\n---\n# New topic {new} {time.strftime('%Y-%m-%d %H:%M')} (session {a.sid})\n")
            self._fresh_note = (self._model_line(a) + f"Read {HERE}\\{m['rules']} now and follow it from now on. Do NOT read the memory "
                     "files now. This is an automatic fresh start to save tokens (topic change or long chat) - the user "
                     f"continues seamlessly, don't mention it. Current topic: {new}; its library folder {topic_folder(new)} has "
                     "notes.md with past summaries - open it only if needed. Last exchange before the fresh start:\n"
                     f"User: {_clip(last_user, 1200)}\nYou: {_clip(last_reply, 3000)}\nNow answer the user's message below.")
            self.n_turns = 0; self.topic = new
            save_cfg(chat_topic=new, chat_turns=0, chat_sid=a.sid)
            _msg = (f"\U0001F504 New chat started to save tokens \u00b7 notes filed in {topic_folder(old).name}\\notes.md "
                    f"\u00b7 topic {new} \u00b7 turn 0 of 15")
            self.ui(lambda: self.panel.add(m["name"], _msg, m["color"]))
            self._turn_ui(f"\U0001F504 New chat started \u00b7 notes filed in {topic_folder(old).name}\\notes.md")
            log(f"topic switch done in {time.time() - t0:.1f} s")
        except Exception:
            log("topic switch failed", traceback.format_exc())
        finally:
            self.switching = False
            if not pre:                  # pre-switch: ask() goes on with the answer, stays busy
                self.busy = False
                self._drain_held()
            self.ui(lambda: self.state == "thinking" and self.set_state("speaking" if self.speaker.busy() else "ready"))
            threading.Thread(target=self._fetch_usage, daemon=True).start()

    def _model_line(self, a):
        """New chats start on the app-start model; if the picker chose another, the first prompt makes Borg switch itself."""
        c = cfg(); m, e = c.get("model", "claude-opus-5-5"), c.get("effort", "medium")
        return "" if (m, e) == (a.model, a.effort) else f"Before anything else, silently call configure_agent with target session:{a.sid}, model {m}, effort {e}. "

    def pick_model(self, model=None, effort=None):
        """Model picker (user 12-22): save the choice, then the live chat switches itself via configure_agent (chat kept)."""
        c = cfg(); model = model or c.get("model", "claude-opus-5-5"); effort = effort or c.get("effort", "medium")
        save_cfg(model=model, effort=effort); self.panel.model_ui()
        def run():
            while self.busy or self.restarting:   # shortcut: no lock, a turn starting in the same 0.5 s could overlap
                time.sleep(0.5)
            a = self.acp.get("borg")
            if not a or not getattr(a, "sid", None):
                return
            self.busy = True
            try:
                if (type(a).__name__ == "BorgD") != (model == "claude-opus-5-6"):   # 5.6 lives on the other connector: reconnect (new chat)
                    if hasattr(a.p, "kill"):
                        a.p.kill()   # old ACP child process only
                    self._connect("borg"); a = self.acp["borg"]
                    self.ui(lambda: self.panel.meta(f"Switched to {dict(Panel.MODELS).get(cfg().get('model'), model)} \u00b7 {effort} (new chat)"))
                    log("model picker (reconnect):", cfg().get("model"), effort, a.sid); return
                a.prompt(f"[Model picker - not from the user, do not speak.] Call configure_agent with target session:{a.sid}, "
                         f"model {model}, effort {effort}. Reply only: ok")
                self.ui(lambda: self.panel.meta(f"Switched to {dict(Panel.MODELS).get(model, model)} \u00b7 {effort}"))
                log("model picker:", model, effort)
            except Exception:
                log("model switch failed", traceback.format_exc())
            finally:
                self.busy = False; self._drain_held()
        threading.Thread(target=run, daemon=True).start()

    def _fresh(self, mode, save=False):
        """Voice 'new topic' / 'clear': save notes to context/memory, then start a new conversation that reads them."""
        m = MODES[mode]; a = self.acp[mode]; name, mcol = m["name"], m["color"]
        self.busy = True; self.t_start = time.time()
        self.ui(lambda: self.set_state("thinking", "Saving notes, then starting fresh." if save else "Starting fresh."))
        self.speaker.say("Okay. Saving my notes, then starting fresh." if save else "Okay, clearing.")
        try:
            while not getattr(a, "sid", None):
                time.sleep(0.2)
            if save: a.prompt("[Fresh start requested by the user.] Before this conversation is cleared, update the memory files in "
                     "context\\memory\\ (create them if missing): append to log.md a dated entry of 3-8 short lines (what we did, "
                     "decisions, results); rewrite todo.md with the open tasks/ideas; update profile.md only with new lasting "
                     "preferences. Be concise. Reply only: <say>Notes saved.</say>")
            old = a.sid
            a.sid = a.call("session/new", {"cwd": a.cwd, "mcpServers": []})["sessionId"]
            a.bg_jobs, a.cur_step = {}, None   # new chat: old chat's background jobs can never report done (bug 2026-12-06)
            save_cfg(**{m["cfgkey"]: a.sid}); self.n_turns = 0; a.last_usage = None; self.tokens_live = None; self._tok_c0 = None; self._tok_req = 0   # new chat: drop old size
            save_cfg(chat_topic=getattr(self, "topic", None), chat_turns=0, chat_sid=a.sid); self._turn_ui()
            log(f"{mode} fresh session {old} -> {a.sid}")
            with open(CTX / f"{mode}_transcript.md", "a", encoding="utf-8") as f:
                f.write(f"\n\n---\n# Fresh start {time.strftime('%Y-%m-%d %H:%M')} (new session {a.sid})\n")
            a.prompt(f"Read {HERE}\\{m['rules']} now and follow it from now on. Do NOT read the memory "
                     "files (context\\memory\\profile.md, log.md, todo.md) now - open them only when a question needs them. " + self._model_line(a) + "Reply only: ok")
            msg = ("Fresh start. I kept my notes, so I still know you and what we're working on." if save
                   else "Fresh chat. Important things were already saved as we went.")
            def show():
                self.panel.history, self.panel.live = [], None
                self.panel.add(name, msg, mcol)
            self.ui(show); self.speaker.say(msg)
        except Exception:
            log("fresh start failed", traceback.format_exc())
            self.ui(lambda: self.set_state("ready", "Fresh start failed - see hotkey.log"))
        finally:
            self.busy = False; self.last_dur = time.time() - self.t_start; self.t_start = None
            self.ui(lambda: self.state == "thinking" and self.set_state("speaking" if self.speaker.busy() else "ready"))
            threading.Thread(target=self._fetch_usage, daemon=True).start()

    def _conn(self, old=None):
        """Opus 5.6 only runs on Borg 0.28 (borgd_client); the rest stays on the old ACP. 5.6 fails -> back to 5.5 on ACP."""
        c = cfg(); m, e = c.get("model", "claude-opus-5-5"), c.get("effort", "medium")
        if m == "claude-opus-5-6" or not os.path.exists(PIN):   # new installs have only Borg 0.28+ (no ACP): use borgd
            try:
                from borgd_client import BorgD
                a = BorgD(str(HERE), model=m, effort=e); a.start(old); return a
            except Exception:
                log("Opus 5.6 (borgd) failed, back to 5.5", traceback.format_exc()); m = "claude-opus-5-5"   # this chat only: saved model stays 5.6 (user 12-22)
                self.ui(lambda: hasattr(self, "panel") and (self.panel.model_ui(), self.panel.meta("Opus 5.6 failed - back on Opus 5.5")))
        a = ACP(str(HERE), model=m, effort=e); a.start(old); return a

    def _connect(self, mode):
        try:
            c = cfg(); m = MODES[mode]
            old = c.get(m["cfgkey"])
            a = self._conn(old); sid = a.sid
            a.bg_last, a.bg_step = 0, ""        # replayed old updates (session load) must not look like live work
            if sid != old:
                save_cfg(**{m["cfgkey"]: sid})
            ver = f"{mode}_rules_version"
            if c.get(ver) != 5 or sid != old:   # new chat (e.g. connector switch) must read the rules too
                a.prompt(f"Read {HERE}\\{m['rules']} now (it was updated) and follow it from now on. Reply only: ok")
                save_cfg(**{ver: 5})
            self.acp[mode] = a
            log(f"{mode} session", sid)
            if mode == "borg" and sid == old and c.get("chat_sid") == sid:   # restart: same chat -> keep topic + turn count
                self.n_turns = int(c.get("chat_turns") or 0); self.topic = c.get("chat_topic")
                note = f"Continuing old chat \u00b7 topic {self.topic or '?'} "
                log(note)
                self.ui(lambda: hasattr(self, "panel") and self.panel.meta(note))
            if mode == "borg":
                self._turn_ui()
        except Exception:
            log(f"ACP {mode} failed", traceback.format_exc())

    # ---------- background work: Borg still working on a turn the app didn't start (e.g. after a restart) ----------
    def _bg_watch(self):
        """User 2026-12-05 23:07: 'show on the interface when you're working - after a restart it looked idle'. The ACP
        client notes updates that arrive outside our own prompt (bg_last / bg_step). While they keep coming (< 20 s
        apart) the sphere + title show 'thinking' with the current step; 20 s quiet -> back to how it was."""
        prev, step_shown = None, None
        while True:
            time.sleep(1)
            try:
                a = self.acp.get("borg")
                last = getattr(a, "bg_last", 0) if a else 0
                jobs = {w: v for w, v in dict(getattr(a, "bg_jobs", {}) or {}).items()} if a else {}
                now_ = time.time()
                if a and not self.busy and jobs and now_ - getattr(a, "turn_end", now_) > 180 and now_ - last > 20:
                    a.__dict__.setdefault("bg_done", []).extend(v[0] for v in jobs.values()); a.bg_jobs.clear(); jobs = {}    # purple fix 2026-12-07: finished jobs never reported -> stop showing 'working'
                try:      # hidden programs Borg started (scripts/activity.py) - user 2026-12-06
                    import stats_bar as _sb
                    acts = _sb.read_activity()
                except Exception:
                    acts = {}
                rec_ = any(v[1] == "record" for v in acts.values())
                if bool(getattr(self.ring, "rec", False)) != rec_:
                    self.ui(lambda v_=rec_: (setattr(self.ring, "rec", v_), self.ring.update()))
                for k_, v_ in acts.items():
                    jobs["act:" + k_] = (("\u25cf " if v_[1] == "record" else "") + v_[0], v_[2])
                if self.busy:       # own turn: show the running step + seconds, and any background jobs (user 2026-12-06)
                    cs = getattr(a, "cur_step", None) if a else None
                    if self.state == "thinking" and (cs or jobs):
                        txt = (borg_word(cs[0]) + " \u00b7 %d s" % int(now_ - cs[1])) if cs and now_ - cs[1] >= 2 else None
                        if jobs:
                            txt = (txt + " \u00b7 " if txt else "") + "%d in background" % len(jobs)
                        if txt:
                            self.ui(lambda t_=txt: self.state == "thinking" and self.panel.set_title(self.mode, "thinking", t_))
                    continue
                active = time.time() - last < 20 or bool(jobs)
                if active:
                    step = getattr(a, "bg_step", "") or ""
                    if jobs:
                        lab, t0 = max(jobs.values(), key=lambda v: v[1])
                        step = "Background: %s \u00b7 %d s" % (lab, int(now_ - t0)) + (" (+%d more)" % (len(jobs) - 1) if len(jobs) > 1 else "")
                    if not self.bg_busy:
                        prev = self.state; self.bg_busy = True
                        log("background work seen -> showing 'working'")
                        write_status(main={"state": "busy", "since": time.strftime("%H:%M:%S"), "question": "(continuing a task)"})
                    if self.state == "listening" or self.rec.on:
                        pass        # never cut him off while he talks
                    elif self.state != "thinking":
                        step_shown = step
                        self.ui(lambda s_=step: self.set_state("thinking", (s_ if s_.startswith("Background") else borg_word(s_)) if s_ else "Still working on my task"))
                    elif step != step_shown:
                        step_shown = step
                        self.ui(lambda s_=step: self.panel.set_title(self.mode, "thinking", s_ if s_.startswith("Background") else borg_word(s_)))
                elif self.bg_busy:
                    self.bg_busy = False; step_shown = None
                    if self.state == "listening" or self.rec.on:
                        log("background work quiet 20 s -> he is talking, state kept")   # never cut him off (user 2026-12-06)
                    elif not self.busy:
                        back = prev if prev in ("closed", "ready") else "ready"
                        if self.panel.isVisible():
                            back = "ready"         # chat open: don't close it under him
                        log("background work quiet 20 s -> back to", back)
                        write_status(main={"state": "idle", "since": time.strftime("%H:%M:%S")})
                        self.ui(lambda b_=back: self.set_state(b_))
            except Exception:
                log("bg watch", traceback.format_exc()[-300:])

    # ---------- guide mode: his click inside the outline -> next step automatically ----------
    def _guide_watch(self):
        import ctypes, ctypes.wintypes as wt
        u32 = ctypes.windll.user32; was = False
        while True:
            time.sleep(0.03)
            g = self.guide
            if not g:
                was = False; continue
            if time.time() > g["until"]:
                self.guide = None; continue
            down = bool(u32.GetAsyncKeyState(0x01) & 0x8000)
            if was and not down:   # click released
                pt = wt.POINT(); u32.GetCursorPos(ctypes.byref(pt)); pad = 10
                if any(b["x"] - pad <= pt.x <= b["x"] + b["w"] + pad and b["y"] - pad <= pt.y <= b["y"] + b["h"] + pad for b in g["boxes"]):
                    self.guide = None
                    log("guide: click in box", pt.x, pt.y)
                    self.ui(lambda: (self.pointer.show_marks([], 0), self.pointer.hide()))
                    threading.Thread(target=self._guide_next, daemon=True).start()
            was = down

    def _guide_next(self):
        time.sleep(1.0)            # let the window react to the click
        if self.busy or self.rec.on:
            return
        self._grab_context()
        if self.state == "closed":
            self.ui(lambda: self.set_state("ready"))
        self.ask("[guide] Clicked the outlined spot. Next step: one short <say> + new outline (point.py --guide --box). No explanation unless asked.")

    # ---------- pointers (agents -> UDP 9879) ----------
    def _pointer_server(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind(("127.0.0.1", 9879))
        while True:
            d, _ = s.recvfrom(65536)
            if not d.lstrip().startswith(b"{"):
                continue
            try:
                msg = json.loads(d)
                if msg.get("cmd") == "open":     # Borg can open the chat: {"cmd":"open"} to UDP 9879
                    self.ui(lambda: self.set_state("ready")); continue
                if msg.get("cmd") == "close":    # hide the chat (guide routes / tests need the screen free)
                    self.ui(lambda: self.toggle_panel(want=False)); continue
                if msg.get("cmd") == "say":      # live-eyes guide route speaks its step (guide_run.py, no model call)
                    t_ = str(msg.get("text", ""))[:200]
                    if t_:
                        self.speaker.say(t_)
                    continue
                if msg.get("cmd") == "guide_stuck":   # route can't find its next target -> Borg looks (as text) and helps
                    m_ = msg
                    def _stuck(m_=m_):
                        if self.busy or self.rec.on:
                            return
                        if self.state == "closed":
                            self.ui(lambda: self.set_state("ready"))
                        self.ask("[guide] Route '%s' stuck at step %s (wanted '%s'). Look with `eyes.py look` (text, cheap; "
                                 "screenshot only if that shows nothing) and help: one short <say> + new box (eyes.py box / point.py --guide)."
                                 % (m_.get("route"), m_.get("step"), m_.get("want")))
                    threading.Thread(target=_stuck, daemon=True).start(); continue
                dpr = self.qapp.primaryScreen().devicePixelRatio()
                raw = msg.get("marks", [])
                marks = [dict(m, **{k: m[k] / dpr for k in ("x", "y", "w", "h", "r") if k in m}) for m in raw]
                self.ui(lambda: self.pointer.show_marks(marks, msg.get("seconds", 15)))
                # guide mode: watch for his click inside an outlined box (physical px), then ask Borg for the next step
                self.guide = {"boxes": [m for m in raw if "w" in m], "until": time.time() + msg.get("seconds", 15)} if msg.get("guide") else None
            except Exception as e:
                log("pointer msg failed", e)


_SINGLE = None


def _single_instance(wait_ms=6000):
    """2026-12-10: only ONE app copy (boot ran the BorgCopilotKey task AND the Startup shortcut -> 2 copies fought).
    Named mutex; Windows frees it when the owner dies. Waits a bit so restart.ps1 (kill old, start new) never trips it."""
    global _SINGLE
    try:
        import ctypes
        k = ctypes.windll.kernel32
        k.CreateMutexW.restype = ctypes.c_void_p
        k.WaitForSingleObject.argtypes = (ctypes.c_void_p, ctypes.c_uint32)
        h = k.CreateMutexW(None, False, "Local\\BorgUI_single_instance")
        if not h:
            return True
        r = k.WaitForSingleObject(h, wait_ms) & 0xFFFFFFFF
        if r in (0, 0x80):          # got it (0x80 = old owner died without releasing)
            _SINGLE = h; return True
        return False
    except Exception:
        return True                  # never block the app because the check itself failed


def main():
    if not _single_instance():
        log("second copy refused - app already running", sys.argv[1:]); return
    import traceback as _tb      # Borg Doctor: uncaught errors (pythonw has no console) go to hotkey.log
    sys.excepthook = lambda t, v, b: log("UNCAUGHT", "".join(_tb.format_exception(t, v, b))[-1500:])
    try:   # own taskbar group + Borg eye icon instead of Python's (user 2026-12-06)
        import ctypes; ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Borg.Assistant")
    except Exception:
        pass
    try:
        from PySide6 import QtWebEngineWidgets   # noqa: must load before QApplication (built-in browser, user 12-11)
    except Exception as _e:
        log("webengine missing:", _e)
    qapp = QApplication(sys.argv)
    try:
        from PySide6.QtGui import QIcon
        _ico = Path(__file__).with_name("borg.ico")
        if _ico.exists():
            qapp.setWindowIcon(QIcon(str(_ico)))
    except Exception:
        log("icon failed", traceback.format_exc())
    qapp.setQuitOnLastWindowClosed(False)
    app = BorgApp(qapp)
    qapp._coach = app
    _chat = "--chat" in sys.argv or ("--open" in sys.argv and bool(cfg().get("chat_open", False)))
    if _chat:                                 # chat was open: it just arrives in place, no sphere first (user 2026-12-06)
        def _arrive():
            app.state = "ready"; app.open_in_place()
            QTimer.singleShot(1600, lambda: app.set_state("ready", "Back - restarted."))
        QTimer.singleShot(250, _arrive)
    elif "--open" in sys.argv:                # after a restart: open right away so the user sees it's back
        QTimer.singleShot(1500, lambda: app.set_state("ready", "Back - restarted."))
    QTimer.singleShot(3500, app.replay_held)  # B42: questions asked during the restart
    qapp.exec()


if __name__ == "__main__":
    main()



