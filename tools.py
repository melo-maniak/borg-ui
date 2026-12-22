"""Borg tools (rework step 5): the tools ring overlay + the tools it launches.
Ring: click the orbit symbol left of the chat bar -> it zooms, the screen behind blurs, tool circles arrive in a slow spiral.
Hover = circle lights up and grows; click = run; click outside / Esc = circles fly back."""
import math, os, random, subprocess, sys, threading, time, traceback
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QRadialGradient, QConicalGradient, QFont
from PySide6.QtWidgets import QWidget, QApplication
import glass_ui
from borg_core import cfg, log, CTX

HERE = Path(__file__).parent
NOWIN, BELOW = 0x08000000, 0x00004000
PYW = str(HERE / ".venv" / "Scripts" / "pythonw.exe") if (HERE / ".venv" / "Scripts" / "pythonw.exe").exists() else sys.executable
TOOLS = [  # id, label, deep haze colour (moody: teal, wine, ember, forest, night blue)
    ("meeting", "Call notes", (122, 26, 58)),      # renamed from 'Meeting notes' (user 2026-12-05); id kept, behaviour unchanged
    ("record", "Screen record", (140, 40, 22)),
]   # 'Add files' = '+' button next to </>; Dictation = button inside the chat box (user 2026-12-05)


def ease(k):
    k = max(0.0, min(1.0, k)); return 1 - (1 - k) ** 3


def step_hover(h, tg, dt):
    """Shared glass hover timing (glass_ui.GLASS_MS): linear progress, eased when drawn (hov_k)."""
    d = dt * 1000.0 / glass_ui.GLASS_MS
    return min(tg, h + d) if tg > h else max(tg, h - d)


def hov_k(h):
    return h * h * (3 - 2 * h)


class ToolsRing(QWidget):
    def __init__(self, app, tools):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.app, self.tools = app, tools
        self.setAttribute(Qt.WA_TranslucentBackground); self.setMouseTracking(True); self.setFocusPolicy(Qt.StrongFocus)
        self.v, self.dir, self.t, self.hi, self.then = 0.0, 0, 0.0, -1, None
        self.hover = [0.0] * len(TOOLS); rg = random.Random(5)
        self.parts = [[(rg.uniform(0.3, 0.95), rg.uniform(0, 6.283), rg.uniform(0.15, 0.55) * rg.choice((-1, 1)), rg.uniform(0.7, 1.7))
                       for _ in range(18)] for _ in TOOLS]
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick); self._last = time.time(); self._glassed = False

    # ---- open / close ----
    def open_at(self, center):
        scr = QApplication.screenAt(center) or QApplication.primaryScreen(); g = scr.geometry()
        self.setGeometry(g); self.c = QPointF(center.x() - g.x(), center.y() - g.y())
        # user 2026-12-04: no blur/dim, circles as big as the big-chat tool row, on an arc OUTSIDE the chat (side with room)
        self.r = 16.0; self.iscale = 1.95; n = len(TOOLS); self.dx = 0.0
        pn = getattr(self.app, "panel", None)
        pr = pn.geometry().translated(-g.x(), -g.y()) if pn is not None and pn.isVisible() else None
        scr = QRectF(0, 0, g.width(), g.height()).adjusted(self.r + 12, self.r + 12, -self.r - 12, -self.r - 30)
        best = None
        for mid in (180, 90, 270, 135, 225, 0):           # left, below, above, diagonals, right (degrees, y down)
            angs = [math.radians(mid - 70 + 140 * i / (n - 1)) for i in range(n)]
            for R in range(40, 420, 6):
                pts = [QPointF(self.c.x() + R * math.cos(a), self.c.y() + R * math.sin(a)) for a in angs]
                if all(scr.contains(p) for p in pts) and (pr is None or not any(
                        QRectF(pr).adjusted(-self.r - 8, -self.r - 8, self.r + 8, self.r + 8).contains(p) for p in pts)):
                    if best is None or R < best[0]:
                        best = (R, angs)
                    break
        self.R, self.ang = best if best else (110, [math.radians(-160 + 35 * i) for i in range(n)])
        self.v, self.dir, self.hi, self.then = 0.0, 1, -1, None
        self.setWindowOpacity(1.0); self.show(); self.raise_(); self.activateWindow(); self.setFocus()
        self._last = time.time(); self.timer.start(16)

    def close_ring(self, then=None):
        self.then = then; self.dir = -1; self.timer.start(16)

    def _tick(self):
        now = time.time(); dt = min(0.05, now - self._last); self._last = now; self.t += dt
        if self.dir > 0:
            self.v = min(1.0, self.v + dt / 1.1)
        elif self.dir < 0:
            self.v = max(0.0, self.v - dt / 0.6)
        for i in range(len(TOOLS)):
            self.hover[i] = step_hover(self.hover[i], 1.0 if i == self.hi else 0.0, dt)
        if self.dir > 0 and self.v >= 1.0 and all(abs(hv - (1.0 if i == self.hi else 0.0)) < 0.01 for i, hv in enumerate(self.hover)):
            self.update(); self.timer.stop(); return       # fully open + nothing moving -> no timer (CPU)
        if self.dir < 0 and self.v <= 0:
            self.timer.stop(); self.hide(); self.dir = 0
            if self.then:
                t, self.then = self.then, None
                QTimer.singleShot(30, lambda: self.tools.run(t))
            return
        self.update()

    def _pos(self, i):
        k = ease((self.v - i * 0.07) / 0.72); a = self.ang[i] + (1 - k) * 1.4     # spiral out anticlockwise (back = clockwise)
        rr = self.R * k
        return QPointF(self.c.x() + self.dx * k + rr * math.cos(a), self.c.y() + rr * math.sin(a)), k

    # ---- input ----
    def mouseMoveEvent(self, e):
        p = e.position(); hi = -1
        for i in range(len(TOOLS)):
            q, k = self._pos(i)
            if k > 0.8 and (p - q).manhattanLength() < self.r * 1.5 and math.hypot(p.x() - q.x(), p.y() - q.y()) < self.r * 1.1:
                hi = i
        if hi != self.hi:
            self.hi = hi; self.setCursor(Qt.PointingHandCursor if hi >= 0 else Qt.ArrowCursor); self.timer.start(16)

    def mousePressEvent(self, e):
        self.mouseMoveEvent(e)
        self.close_ring(TOOLS[self.hi][0] if self.hi >= 0 else None)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close_ring()

    # ---- drawing ----
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        p.fillRect(self.rect(), QColor(0, 0, 0, 1))   # invisible, but catches 'click outside' (no blur / dim any more)
        z = ease(self.v); c = self.c
        f = QFont("Segoe UI"); f.setPointSizeF(9.0); p.setFont(f); self.nolabel = True
        for i, (tid, label, col) in enumerate(TOOLS):
            q, k = self._pos(i)
            if k > 0.01:
                self._circle(p, i, q, k, tid, label, col)
                if self.hover[i] > 0.3:     # name only for the circle under the mouse
                    tr = QRectF(q.x() - 70, q.y() + self.r + 6, 140, 20)
                    p.setPen(QColor(0, 0, 0, 200)); p.drawText(tr.translated(1, 1), Qt.AlignHCenter | Qt.AlignTop, label)
                    p.setPen(QColor(255, 196, 138)); p.drawText(tr, Qt.AlignHCenter | Qt.AlignTop, label)
        p.end(); return
        # the symbol zooms in: glowing core + tilted chrome orbit + travelling particles
        s = 1.0 + 1.1 * z
        halo = QRadialGradient(c, 34 * s); halo.setColorAt(0, QColor(255, 159, 67, int(110 * z))); halo.setColorAt(1, QColor(255, 159, 67, 0))
        p.setPen(Qt.NoPen); p.setBrush(halo); p.drawEllipse(c, 34 * s, 34 * s)
        core = QRadialGradient(c, 7 * s); core.setColorAt(0, QColor(255, 214, 170)); core.setColorAt(1, QColor(255, 159, 67, 0))
        p.setBrush(core); p.drawEllipse(c, 7 * s, 7 * s)
        p.setPen(Qt.NoPen); p.setBrush(QColor(236, 239, 245, int(235 * z)))
        for dx_ in (-1, 1):
            for dy_ in (-1, 1):
                p.drawEllipse(QPointF(c.x() + dx_ * 6 * s, c.y() + dy_ * 6 * s), 2.6 * s, 2.6 * s)
        f = QFont("Segoe UI"); f.setPointSizeF(9.5); p.setFont(f)
        for i, (tid, label, col) in enumerate(TOOLS):
            q, k = self._pos(i)
            if k <= 0.01:
                continue
            self._circle(p, i, q, k, tid, label, col)
        p.end()

    def _circle(self, p, i, q, k, tid, label, col):
        """Tool circle in the shared glass button look (glass_ui): smoky glass, light rim, silver line icon;
        hover = grows ~8% + brightens (140 ms ease), soft orange halo; running tool = orange accent."""
        h = hov_k(self.hover[i]); r = self.r * (0.35 + 0.65 * k) * (1 + glass_ui.GLASS_GROW * h); a = k
        active = self.tools.active(tid)
        if h > 0.02:
            gr = r * getattr(self, 'glow', 1.6)
            glow = QRadialGradient(q, gr); glow.setColorAt(0, QColor(255, 159, 67, int(55 * h * a))); glow.setColorAt(1, QColor(255, 159, 67, 0))
            p.setPen(Qt.NoPen); p.setBrush(glow); p.drawEllipse(q, gr, gr)
        glass_ui.paint_glass_disc(p, q, r, h, 0.65 if active else 0.0, a=a)
        ic = glass_ui.glyph_color(h, active); ic.setAlphaF(a)
        self._icon(p, tid, q, r / 34.0 * getattr(self, 'iscale', 1.5), ic, active)
        if active:
            label = "Stop " + ("call notes" if tid == "meeting" else "recording")
            if tid != "record":
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 70, 60, int(230 * a))); p.drawEllipse(QPointF(q.x() + r * 0.68, q.y() - r * 0.68), 4, 4)
        if getattr(self, 'nolabel', False):
            return
        tr = QRectF(q.x() - 62, q.y() + r + 6, 124, 40)
        p.setPen(QColor(0, 0, 0, int(200 * a))); p.drawText(tr.translated(1, 1), Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, label)
        lc = QColor(255, 196, 138) if h > 0.4 else QColor(232, 236, 242); lc.setAlphaF(a)
        p.setPen(lc); p.drawText(tr, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, label)

    def _icon(self, p, tid, c, s, col, active=False):
        X, Y = c.x(), c.y(); pen = QPen(col, max(1.5, 1.4 * s), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin); p.setPen(pen); p.setBrush(Qt.NoBrush)
        if tid == "files":        # page with a plus
            path = QPainterPath(); path.moveTo(X - 6 * s, Y - 8 * s); path.lineTo(X + 2 * s, Y - 8 * s); path.lineTo(X + 6 * s, Y - 4 * s)
            path.lineTo(X + 6 * s, Y + 8 * s); path.lineTo(X - 6 * s, Y + 8 * s); path.closeSubpath(); p.drawPath(path)
            p.drawLine(QPointF(X, Y - 1 * s), QPointF(X, Y + 5 * s)); p.drawLine(QPointF(X - 3 * s, Y + 2 * s), QPointF(X + 3 * s, Y + 2 * s))
        elif tid == "meeting":    # notepad with lines
            p.drawRoundedRect(QRectF(X - 6.5 * s, Y - 8 * s, 13 * s, 16 * s), 2 * s, 2 * s)
            for j in range(3):
                yy = Y - 3 * s + j * 3.8 * s; p.drawLine(QPointF(X - 3.5 * s, yy), QPointF(X + (3.5 if j < 2 else 0.5) * s, yy))
            for xx in (-3, 0, 3):
                p.drawLine(QPointF(X + xx * s, Y - 10 * s), QPointF(X + xx * s, Y - 6.5 * s))
        elif tid == "record":     # solid dot in a circle (red while recording)
            p.drawEllipse(c, 8 * s, 8 * s)
            p.setPen(Qt.NoPen); p.setBrush(QColor(255, 70, 60, col.alpha()) if active else col); p.drawEllipse(c, 4 * s, 4 * s)
        elif tid == "library":    # stacked books
            for j in range(3):
                x = X - 7 * s + j * 4.6 * s; p.drawRoundedRect(QRectF(x, Y - 8 * s, 3.4 * s, 16 * s), 0.8 * s, 0.8 * s)
            p.save(); p.translate(X + 7 * s, Y + 8 * s); p.rotate(-18); p.drawRoundedRect(QRectF(-3.4 * s, -16 * s, 3.4 * s, 16 * s), 0.8 * s, 0.8 * s); p.restore()
        elif tid == "dictate":    # mic with text lines
            p.drawRoundedRect(QRectF(X - 7 * s, Y - 9 * s, 6 * s, 11 * s), 3 * s, 3 * s)
            p.drawArc(QRectF(X - 10 * s, Y - 7 * s, 12 * s, 11 * s), 180 * 16, 180 * 16); p.drawLine(QPointF(X - 4 * s, Y + 4 * s), QPointF(X - 4 * s, Y + 7 * s))
            for j in range(3):
                p.drawLine(QPointF(X + 4 * s, Y - 5 * s + j * 4 * s), QPointF(X + (10 - 2 * j) * s, Y - 5 * s + j * 4 * s))

class ToolStrip(QWidget):
    """Big chat / full screen (user 2026-12-04): the tool circles are always shown in a row, left of the tools button.
    Same look as the ring (hover = glow + grow), click runs the tool, name in the tooltip."""
    _circle = ToolsRing._circle
    _icon = ToolsRing._icon

    def __init__(self, app, r=17, gap=8):     # r=17 = same size as the 40 px glass buttons next to it
        super().__init__()
        self.app, self.r, self.nolabel, self.glow = app, r, True, 1.3; self.iscale = 1.95
        self.hi, self.t, self.hover = -1, 0.0, [0.0] * len(TOOLS); rg = random.Random(5)
        self.parts = [[(rg.uniform(0.3, 0.95), rg.uniform(0, 6.283), rg.uniform(0.15, 0.55) * rg.choice((-1, 1)), rg.uniform(0.7, 1.7))
                       for _ in range(10)] for _ in TOOLS]
        self.pitch = int(2 * r * 1.15 + gap); self.setFixedSize(self.pitch * len(TOOLS), 40); self.setMouseTracking(True)
        self.setCursor(Qt.ArrowCursor); self._last = time.time(); self.fold, self._fa = 0.0, None
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick)

    @property
    def tools(self):
        return self.app.get_tools()

    def center(self, i):
        return QPointF(self.pitch / 2 + i * self.pitch, self.height() / 2)

    def showEvent(self, e):
        self.update(); super().showEvent(e)

    def hideEvent(self, e):
        if self.timer.isActive():
            self.timer.stop(); glass_ui.hires(False)
        super().hideEvent(e)

    def _tick(self):
        now = time.time(); dt = min(0.1, now - self._last); self._last = now; self.t += dt
        done = True
        for i in range(len(TOOLS)):
            tg = 1.0 if i == self.hi else 0.0; self.hover[i] = step_hover(self.hover[i], tg, dt)
            if abs(self.hover[i] - tg) < 0.01:
                self.hover[i] = tg
            else:
                done = False
        self.update()
        if done:
            self.timer.stop(); glass_ui.hires(False)          # nothing moving -> no timer (CPU), normal timer resolution

    def _ease(self):
        if not self.timer.isActive():
            self._last = time.time(); glass_ui.hires(True); self.timer.start(16)     # ~60 fps only while a hover eases

    # ---- fold = 0: circles in their row; fold = 1: all merged into the tools button (at the right end) ----
    def fold_to(self, f, then=None):
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        if self._fa is not None:
            self._fa.stop()
        a = QVariantAnimation(self); a.setDuration(350); a.setEasingCurve(QEasingCurve.InOutCubic)
        a.setStartValue(float(self.fold)); a.setEndValue(float(f))
        a.valueChanged.connect(lambda v: (setattr(self, "fold", float(v)), self.update()))
        def fin():
            self.fold, self._fa = float(f), None; self.update()
            if then:
                then()
        a.finished.connect(fin); self._fa = a; a.start()

    def set_small(self, small):
        """Small chat: circles sized like its 34 px buttons; big / full: 40 px (user 2026-12-05)."""
        r, h = (14, 34) if small else (17, 40)
        if (self.r, self.height()) != (r, h):
            self.r = r; self.pitch = int(2 * r * 1.15 + 8); self.setFixedSize(self.pitch * len(TOOLS), h)
        self.fold = 0.0; self.show(); self.update()

    def unfold(self):
        self.fold = 1.0; self.fold_to(0.0)

    def _at(self, p):
        if self.fold > 0.01:
            return -1
        for i in range(len(TOOLS)):
            q = self.center(i)
            if math.hypot(p.x() - q.x(), p.y() - q.y()) < self.r * 1.25:
                return i
        return -1

    def mouseMoveEvent(self, e):
        hi = self._at(e.position())
        if hi != self.hi:
            self.hi = hi; self.setCursor(Qt.PointingHandCursor if hi >= 0 else Qt.ArrowCursor)
            tid, label, _c = TOOLS[hi] if hi >= 0 else ("", "", None)
            if hi >= 0 and self.tools.active(tid):
                label = "Stop " + ("call notes" if tid == "meeting" else "recording")
            self.setToolTip(label); self._ease()

    def enterEvent(self, e):
        self.mouseMoveEvent(e); super().enterEvent(e)

    def leaveEvent(self, e):
        self.hi = -1; self._ease(); super().leaveEvent(e)

    def mousePressEvent(self, e):
        i = self._at(e.position())
        if i >= 0 and e.button() == Qt.LeftButton:
            log("tool strip click:", TOOLS[i][0]); self.tools.run(TOOLS[i][0])

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        f = self.fold; end = self.center(len(TOOLS) - 1)
        for i, (tid, label, col) in enumerate(TOOLS):
            c0 = self.center(i); k = 1.0 - 0.9 * f
            if k > 0.12:
                self._circle(p, i, QPointF(c0.x() + (end.x() - c0.x()) * f, c0.y()), k, tid, label, col)
        if f > 0.35:          # the tools button (4 dots) appears where they merge
            a = (f - 0.35) / 0.65; r = (self.height() / 2 - 1.0) / (1 + glass_ui.GLASS_GROW)    # = the GlassButton tools button
            glass_ui.paint_glass_disc(p, end, r, a=a)
            p.setPen(Qt.NoPen); gc = glass_ui.glyph_color(); gc.setAlphaF(a); p.setBrush(gc); s = r / 17.0
            for dx_ in (-1, 1):
                for dy_ in (-1, 1):
                    p.drawEllipse(QPointF(end.x() + dx_ * 4.2 * s, end.y() + dy_ * 4.2 * s), 2.1 * s, 2.1 * s)
        p.end()



class RecBadge(QWidget):
    """Privacy (user 2026-12-05): red REC badge + timer, always on top at the screen top, whenever call notes or screen record run.
    Shows what is running. Click = open the tools (to stop). Fades in/out smoothly."""
    def __init__(self, tools):
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus)
        self.tools = tools; self.txt = ""; self.ph = 0.0; self.op = 0.0; self.want = False
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setCursor(Qt.PointingHandCursor); self.setToolTip("Recording - click to open the tools and stop it")
        self.f = QFont("Segoe UI", 10, QFont.DemiBold)
        self.fade = QTimer(self); self.fade.setInterval(16); self.fade.timeout.connect(self._fade)

    def set_state(self, txt):
        self.want = bool(txt)
        if txt and txt != self.txt:
            self.txt = txt
            from PySide6.QtGui import QFontMetrics
            w = QFontMetrics(self.f).horizontalAdvance(txt) + 44; h = 30
            g = QApplication.primaryScreen().availableGeometry()
            self.setGeometry(g.center().x() - w // 2, g.top() + 6, w, h)
        self.ph += 1.0
        if self.want and not self.isVisible():
            self.setWindowOpacity(0.0); self.op = 0.0; self.show()
        if self.isVisible():
            self.raise_(); self.update()
        if (self.want and self.op < 1) or (not self.want and self.isVisible()):
            self.fade.start()

    def _fade(self):
        self.op = min(1.0, self.op + 0.08) if self.want else max(0.0, self.op - 0.08)
        self.setWindowOpacity(self.op)
        if self.want and self.op >= 1:
            self.fade.stop()
        elif not self.want and self.op <= 0:
            self.fade.stop(); self.hide(); self.txt = ""

    def mousePressEvent(self, e):
        self.tools.show_ring()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor(255, 90, 90, 200), 1)); p.setBrush(QColor(120, 10, 16, 225)); p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        k = 0.55 + 0.45 * abs(math.sin(self.ph * 0.5 * math.pi / 2))
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 40, 40, int(255 * k))); p.drawEllipse(QPointF(16, r.center().y()), 6, 6)
        p.setPen(QColor(255, 235, 235)); p.setFont(self.f)
        p.drawText(QRectF(28, 0, r.width() - 32, r.height()), Qt.AlignVCenter | Qt.AlignLeft, self.txt)


_NICE = {"msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox", "mstiams": "Teams", "msteams": "Teams", "ms-teams": "Teams",
         "zoom": "Zoom", "discord": "Discord", "obs64": "OBS", "ableton live 12 suite": "Ableton", "whatsapp": "WhatsApp",
         "windowscamera": "Camera app", "skype": "Skype", "bioenrollment": "Windows Hello"}


_MIC_T0 = {}


def _mic_sessions():
    """Active capture sessions on every microphone (pycaw / WASAPI, ~6 ms) -> [(process name, first seen epoch)]."""
    import comtypes, psutil, time as _t
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import IMMDeviceEnumerator, EDataFlow, DEVICE_STATE, IAudioSessionManager2, IAudioSessionControl2, AudioUtilities
    from pycaw.constants import CLSID_MMDeviceEnumerator
    en = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator, comtypes.CLSCTX_INPROC_SERVER)
    col = en.EnumAudioEndpoints(EDataFlow.eCapture.value, DEVICE_STATE.ACTIVE.value)
    names = set()
    for i in range(col.GetCount()):
        cable = 'VB-Audio' in (AudioUtilities.CreateDevice(col.Item(i)).FriendlyName or '')   # Windows 'Listen' (svchost) on VB-Cable = JBL route, not a mic (user 12-14)
        mgr = col.Item(i).Activate(IAudioSessionManager2._iid_, CLSCTX_ALL, None).QueryInterface(IAudioSessionManager2)
        se = mgr.GetSessionEnumerator()
        for j in range(se.GetCount()):
            c = se.GetSession(j).QueryInterface(IAudioSessionControl2)
            if c.GetState() == 1:
                try:
                    n = psutil.Process(c.GetProcessId()).name()
                    if not (cable and n.lower() == 'svchost.exe'):
                        names.add(n)
                except Exception:
                    pass
    now = _t.time()
    for n in list(_MIC_T0):
        if n not in names:
            del _MIC_T0[n]
    return [(n, _MIC_T0.setdefault(n, now)) for n in sorted(names)]


def _ableton_recording():
    """True if Live's record button is on, or if the link can't answer (unknown = keep showing, safe side)."""
    import json, socket
    try:
        with socket.create_connection(("127.0.0.1", 9877), timeout=0.5) as s:
            s.settimeout(0.5); s.sendall(b'{"cmd":"session"}\n'); buf = b""
            while not buf.endswith(b"\n"):
                d = s.recv(1 << 20)
                if not d:
                    break
                buf += d
        return json.loads(buf)["result"].get("recording", True)   # old script without the field -> show
    except Exception:
        return True


def cam_mic_in_use():
    """Privacy (build queue #4, 2026-12-05 night): which apps use the camera / microphone RIGHT NOW. Windows keeps this in
    HKCU ConsentStore: LastUsedTimeStop == 0 = still in use. Our own app (python under BorgUI) is skipped - the sphere
    already shows when Borg listens; call notes have their own REC entry. Returns [("Mic"|"Camera", app name, start epoch)]."""
    import winreg
    out = []
    base = r"Software\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore"
    # Mic: ask the audio system which programs record right now (ConsentStore misses many desktop apps, tested 2026-12-05)
    try:
        for nm, t0 in _mic_sessions():
            if nm.lower().startswith("ableton") and not _ableton_recording():
                continue   # Live always holds the mic open; only flag it while record is on (user 12-14)
            if not nm.lower().startswith("python"):
                base_ = nm.rsplit(".exe", 1)[0]; base_ = "ffmpeg" if base_.lower().startswith("ffmpeg") else base_
                out.append(("Mic", _NICE.get(base_.lower(), base_), t0))
    except Exception:
        pass
    for cap, label in (("webcam", "Camera"),):
        def scan(path):
            try:
                k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, path)
            except OSError:
                return
            with k:
                i = 0
                while True:
                    try:
                        sub = winreg.EnumKey(k, i); i += 1
                    except OSError:
                        break
                    if sub == "NonPackaged":
                        scan(path + "\\" + sub); continue
                    try:
                        with winreg.OpenKey(k, sub) as sk:
                            stop = winreg.QueryValueEx(sk, "LastUsedTimeStop")[0]
                            start = winreg.QueryValueEx(sk, "LastUsedTimeStart")[0]
                    except OSError:
                        continue
                    if stop == 0 and start:
                        low = sub.lower()
                        if "python" in low:
                            continue
                        nm = sub.split("#")[-1].rsplit(".exe", 1)[0] if "#" in sub else sub.split("_")[0].split(".")[-1]
                        nice = _NICE.get(nm.lower(), nm)
                        out.append((label, nice, start / 1e7 - 11644473600))
        scan(base + "\\" + cap)
    return out


class Tools:
    def __init__(self, app):
        self.app, self.ring, self.meet, self.rec = app, None, None, None
        self._ind = QTimer(); self._ind.timeout.connect(self._indicator); self._ph = 0.0   # started by run() only
        QTimer.singleShot(1500, self._restore_rec)
        self.badge = None; self._bt = QTimer(); self._bt.timeout.connect(self._badge_tick); self._bt.start(1000)

    def _badge_tick(self):   # red REC badge + timer (privacy, user 2026-12-05)
        now, parts = time.time(), []
        if self.rec:
            parts.append(("Screen", self.rec.get("t0", now)))
        if self.meet:
            parts.append(("Call notes", self.meet.get("t0", now)))
        if now - getattr(self, "_cm_t", 0) >= 3:          # camera / mic check every 3 s (registry read, ~1 ms)
            self._cm_t = now
            try:
                self._cm = cam_mic_in_use()
            except Exception:
                self._cm = []
        cm = getattr(self, "_cm", [])
        if not parts and not cm and self.badge is None:
            return
        if self.badge is None:
            self.badge = RecBadge(self)
        txt = ""
        if parts:
            t = int(now - min(t0 for _, t0 in parts)); hh, mm, ss = t // 3600, t // 60 % 60, t % 60
            txt = "REC " + (f"{hh}:{mm:02d}:{ss:02d}" if hh else f"{mm:02d}:{ss:02d}") + "  " + " + ".join(n for n, _ in parts)
        if cm:
            dev = " · ".join(f"{lab}: {app}" for lab, app, _ in cm)
            txt = (txt + "   " + dev) if txt else ("IN USE  " + dev)
        self.badge.set_state(txt)

    # ---- B19: a screen recording keeps running across an app restart (context/recording.json) ----
    RECF = CTX / "recording.json"

    @staticmethod
    def _alive(pid, name="ffmpeg"):
        import ctypes
        k = ctypes.windll.kernel32; h = k.OpenProcess(0x1000, False, int(pid))
        if not h:
            return False
        try:
            code = ctypes.c_ulong(); k.GetExitCodeProcess(h, ctypes.byref(code))
            buf = ctypes.create_unicode_buffer(520); n = ctypes.c_ulong(520); k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n))
            return code.value == 259 and name in buf.value.lower()
        finally:
            k.CloseHandle(h)

    def _restore_rec(self):
        import json
        try:
            d = json.loads(self.RECF.read_text(encoding="utf-8"))
        except Exception:
            return
        if self.rec or not self._alive(d.get("pid", 0)):
            if not self.rec:
                self.RECF.unlink(missing_ok=True)
            return
        self.rec = {"p": None, "pid": int(d["pid"]), "out": Path(d["out"]), "log": Path(d.get("log", CTX / "screen_record.log")), "t0": float(d.get("t0", time.time()))}
        self._rec_glow(True); self._ind.start(500); log("screen recording restored, pid", d["pid"])
        self.note("Screen recording is still running (started " + str(d.get("started", "?")) + "). Click Screen record to stop it.")

    @staticmethod
    def _ctrl_c(pid, ev=0):
        """Stop a console program we have no pipe to (ffmpeg after an app restart): Ctrl+C (ev 0) or Ctrl+Break (ev 1, cannot be
        ignored; ffmpeg also finishes the file cleanly on it) into its console, from a helper process."""
        code = ("import ctypes,sys,time;k=ctypes.windll.kernel32;k.FreeConsole();"
                "ok=k.AttachConsole(%d);k.SetConsoleCtrlHandler(None,True);ok and k.GenerateConsoleCtrlEvent(%d,0);time.sleep(0.5);k.FreeConsole()" % (int(pid), ev))
        subprocess.run([PYW, "-c", code], creationflags=NOWIN, timeout=10)

    def _indicator(self):   # tools symbol pulses red-orange while a meeting / screen recording runs
        b = getattr(self.app.panel, "clip_b", None)
        if b is None:
            return
        on = bool(self.meet or self.rec); self._ph += 0.25
        k = (0.45 + 0.45 * math.sin(self._ph)) if on else 0.0
        if on or b.pulse:
            b.pulse = k; b.update()
        if not on:
            self._ind.stop()
        st = getattr(self.app.panel, "tstrip", None)
        if st is not None and st.isVisible():
            st.update()            # red record dot / meeting dot on the strip

    def note(self, txt):
        self.app.ui(lambda: self.app.panel.meta(txt))

    def show_ring(self):
        if self.ring is None:
            self.ring = ToolsRing(self.app, self)
        pn = self.app.panel
        b = pn.clip_b
        c = b.mapToGlobal(b.rect().center()) if pn.isVisible() else self.app.ring.geometry().center()
        log("tools ring open"); self.ring.open_at(c); self.app.ring.raise_()

    def active(self, tid):
        return bool((tid == "meeting" and self.meet) or (tid == "record" and self.rec))

    def run(self, tid):
        log("tool:", tid); QTimer.singleShot(1500, lambda: self._ind.start(500))
        try:
            getattr(self, "t_" + tid)()
        except Exception as e:
            import traceback; log("tool failed", tid, traceback.format_exc()); self.note(f"Tool '{tid}' failed: {e}")

    # ---- tools ----
    def t_files(self):
        self.app.panel.pick_files()

    def t_dictate(self):          # (no longer in the ring: the dictation button sits inside the chat box)
        self.app.dictate_toggle()

    def t_library(self):
        root = CTX / "projects"; root.mkdir(exist_ok=True)
        rd = root / "README.md"
        if not rd.exists():
            rd.write_text("# Borg library\nOne folder per project (context\\projects\\<name>\\) with notes.md and any files.\n"
                          "Say 'open project <name>' and Borg opens it and recaps where you left off.\n", encoding="utf-8")
        self.app.panel.open_library()          # in-app Library tab (user 2026-12-05: no Explorer window)

    def _rec_glow(self, on):
        d = getattr(self.app, "dim", None)
        if d is not None and hasattr(d, "set_recording"):
            self.app.ui(lambda: d.set_recording(on))

    def t_record(self):
        if self.rec:
            r, self.rec = self.rec, None
            self._rec_glow(False); self.RECF.unlink(missing_ok=True)
            if r["p"] is not None:
                try:
                    r["p"].stdin.write(b"q"); r["p"].stdin.flush()
                except Exception:
                    pass
            def wait():
                if r["p"] is None:      # restored after a restart: Ctrl+C, then wait for it to finish the file
                    for ev, tries in ((0, 12), (1, 48)):      # Ctrl+C, then Ctrl+Break, then (last resort) taskkill
                        try:
                            self._ctrl_c(r["pid"], ev)
                        except Exception:
                            log("ctrl event failed", traceback.format_exc())
                        for _ in range(tries):
                            if not self._alive(r["pid"]):
                                break
                            time.sleep(0.25)
                        if not self._alive(r["pid"]):
                            break
                    else:
                        subprocess.run(["taskkill", "/PID", str(r["pid"]), "/F"], creationflags=NOWIN)
                else:
                    try:
                        r["p"].wait(15)
                    except Exception:
                        r["p"].kill()
                ok = r["out"].exists() and r["out"].stat().st_size > 1000
                self.note(("Screen video saved: " + str(r["out"])) if ok else "Screen recording failed - see " + str(r["log"]))
                if ok:
                    subprocess.Popen(["explorer", "/select,", str(r["out"])], creationflags=NOWIN)
            threading.Thread(target=wait, daemon=True).start(); return
        import imageio_ffmpeg
        d = Path.home() / "Videos" / "Borg"; d.mkdir(parents=True, exist_ok=True)
        out = d / time.strftime("screen_%Y-%m-%d_%H%M%S.mp4"); lg = CTX / "screen_record.log"
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-f", "gdigrab", "-framerate", str(cfg().get("record_fps", 30)), "-draw_mouse", "1",
               "-i", "desktop", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26",
               "-pix_fmt", "yuv420p", str(out)]
        p = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=open(lg, "wb"), creationflags=NOWIN | BELOW)
        self.rec = {"p": p, "out": out, "log": lg, "t0": time.time()}
        self._rec_glow(True)
        import json
        self.RECF.write_text(json.dumps({"pid": p.pid, "out": str(out), "log": str(lg), "started": time.strftime("%H:%M"), "t0": self.rec["t0"]}), encoding="utf-8")
        self.note("Recording the screen (video, no sound). Open the tools and click Screen record again to stop.")

    def t_meeting(self):
        if self.meet:
            m, self.meet = self.meet, None; (m["dir"] / "stop").write_text("stop", encoding="utf-8")
            self.note("Call notes stopped - writing the last notes, then Borg summarises the call.")
            def fin():
                for _ in range(240):
                    if (m["dir"] / "done").exists():
                        break
                    time.sleep(0.5)
                self._poll_once(m); tr = m["dir"] / "transcript.md"
                try:
                    subprocess.Popen(["notepad.exe", str(tr)])          # Notepad, not VS Code (user 2026-12-05). Fireflies-style (user 2026-12-05): open the notes at once, summary only if he wants
                except Exception:
                    log("open transcript failed", traceback.format_exc())
                self.app.ask_text(f"[Call notes] A call was just transcribed to {tr} and the file is now open on his screen. "
                                  "Do NOT read or summarise it yet. Just ask, as the last <say>: 'Your call notes are open. "
                                  f"Do you want me to summarise them so you can send them?' If he says yes: read it, write {m['dir'] / 'summary.md'} "
                                  "(short summary, decisions, action items - who does what), open summary.md in Notepad (notepad.exe), and tell him in 1-2 sentences.")
            threading.Thread(target=fin, daemon=True).start(); return
        d = CTX / "meetings" / time.strftime("%Y-%m-%d_%H%M%S"); d.mkdir(parents=True, exist_ok=True)
        p = subprocess.Popen([PYW, str(HERE / "meeting.py"), str(d)], creationflags=NOWIN | BELOW)
        self.meet = {"dir": d, "p": p, "seen": 0, "t0": time.time()}
        self.note("Call notes started (PC sound + your mic, on this PC, nothing goes online). "
                  "Live notes appear here every 30 s; click Call notes again to stop.")
        def poll(m=self.meet):
            while self.meet is m:
                time.sleep(5); self._poll_once(m)
        threading.Thread(target=poll, daemon=True).start()

    def _poll_once(self, m):
        tr = m["dir"] / "transcript.md"
        if not tr.exists():
            return
        lines = [l for l in tr.read_text(encoding="utf-8").splitlines() if l.startswith("[")]
        for l in lines[m["seen"]:]:
            self.note("\u266a " + (l if len(l) < 220 else l[:217] + "..."))
        m["seen"] = len(lines)