from pathlib import Path
"""Glass UI pieces for Borg UI (PySide6)."""
import ctypes, ctypes.wintypes as wt, math, time
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, Signal, QObject, QPropertyAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QPen, QRadialGradient, QConicalGradient, QLinearGradient, QBrush, QFont, QPainterPath
from PySide6.QtWidgets import QWidget, QApplication, QPushButton

dwm = ctypes.WinDLL("dwmapi")
user32 = ctypes.WinDLL("user32")
SILVER = "#c8ccd2"
COLORS = {"ready": "#30e07a", "listening": "#ff4d4d", "thinking": "#b45cff", "speaking": "#ff9a1f", "hearing": "#b45cff"}


def fade(widget, to, ms=380):
    """Smoothly fade a top-level window in (to=1) or out (to=0, then hide)."""
    old = getattr(widget, "_fade_anim", None)
    if old:
        old.stop()
    if to > 0 and not widget.isVisible():
        widget.setWindowOpacity(0.0); widget.show()
    an = QPropertyAnimation(widget, b"windowOpacity", widget)
    an.setDuration(ms); an.setStartValue(widget.windowOpacity()); an.setEndValue(float(to))
    an.setEasingCurve(QEasingCurve.OutCubic if to > 0 else QEasingCurve.InOutSine)
    if to == 0:
        an.finished.connect(widget.hide)
    widget._fade_anim = an; an.start()


class _ACCENT(ctypes.Structure):
    _fields_ = [("AccentState", ctypes.c_int), ("AccentFlags", ctypes.c_int), ("GradientColor", ctypes.c_uint), ("AnimationId", ctypes.c_int)]


class _WCAD(ctypes.Structure):
    _fields_ = [("Attribute", ctypes.c_int), ("Data", ctypes.c_void_p), ("SizeOfData", ctypes.c_size_t)]


def blur_behind(widget):
    """Frosted glass: strong gaussian blur of whatever is behind the window (colours yes, readable text no)."""
    h = int(widget.winId())
    v = ctypes.c_int(1); dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(v), 4)     # dark mode
    v = ctypes.c_int(2); dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(v), 4)     # rounded corners
    v = ctypes.c_int(1); dwm.DwmSetWindowAttribute(h, 38, ctypes.byref(v), 4)     # no system backdrop
    v = ctypes.c_uint(0xFFFFFFFE); dwm.DwmSetWindowAttribute(h, 34, ctypes.byref(v), 4)   # no Windows border line (user 12-09 corners)
    a = _ACCENT(3, 0, 0, 0); d = _WCAD(19, ctypes.cast(ctypes.pointer(a), ctypes.c_void_p), ctypes.sizeof(a))
    user32.SetWindowCompositionAttribute(h, ctypes.byref(d))


class MARGINS(ctypes.Structure):
    _fields_ = [("l", ctypes.c_int), ("r", ctypes.c_int), ("t", ctypes.c_int), ("b", ctypes.c_int)]


def glass(widget, dark=True):
    """Windows 11 acrylic backdrop + rounded corners behind a translucent Qt window."""
    h = int(widget.winId())
    v = ctypes.c_int(1 if dark else 0); dwm.DwmSetWindowAttribute(h, 20, ctypes.byref(v), 4)      # dark mode
    v = ctypes.c_int(2); dwm.DwmSetWindowAttribute(h, 33, ctypes.byref(v), 4)                      # round corners
    m = MARGINS(-1, -1, -1, -1); dwm.DwmExtendFrameIntoClientArea(h, ctypes.byref(m))
    v = ctypes.c_int(3); dwm.DwmSetWindowAttribute(h, 38, ctypes.byref(v), 4)                      # acrylic


def click_through(widget, on=True):
    h = int(widget.winId())
    ex = user32.GetWindowLongW(h, -20)
    ex = (ex | 0x20 | 0x80000) if on else (ex & ~0x20)
    user32.SetWindowLongW(h, -20, ex | 0x80 | 0x08000000)


def px_per_cm(app, screen_width_cm=30.0):
    """Logical pixels per cm. Windows' reported DPI is wrong on this laptop, so use the real panel width (30 cm)."""
    return app.primaryScreen().geometry().width() / screen_width_cm


class Ring(QWidget):
    """Frosted glass orb with a glowing, colour-shifting core and a soft halo.
    Hold+drag moves it; mouse wheel resizes it; double-click -> doubleClicked signal."""
    doubleClicked = Signal()
    moved = Signal(int, int)
    resized = Signal(int)
    clicked = Signal(str)
    dragged = Signal()      # emitted continuously while the sphere is being dragged   # "center" | "left" | "right" (single click without dragging)
    PALETTE = ["#ff4d4d", "#ff9a1f", "#b45cff", "#4da6ff"]
    SPEED = {"ready": 0.25, "listening": 0.6, "thinking": 1.3, "speaking": 0.8, "hearing": 0.6}
    WANDER = (((0.73, 1.91, 3.07), (0.97, 1.53, 2.71)), ((1.13, 0.61, 2.39), (0.67, 2.17, 1.43)),
              ((0.89, 2.53, 1.27), (1.31, 0.79, 3.31)))

    def __init__(self, diameter_px, stroke_px=2, np=230, bare=False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.sw = stroke_px
        self.state, self.t0, self.level, self.lv = "ready", time.time(), 0.0, 0.0
        self.phase, self.last = 0.0, time.time()
        self.pl, self.bu = 0.0, 0.0; self._drag = None; self._press = None; self.paused = False; self.speed_level = 0; self.flash = (None, 0.0)
        # particle swarm that forms morphing hieroglyphs while thinking / speaking
        import random as _r
        self._rnd = _r.Random(7); self.NP = np; self.bare = bare
        self.k_tr, self.k_set, self.damp, self.dur, self.spread = (0.017, 0.04, 0.88, 7.0, 1.4) if bare else (0.018, 0.05, 0.86, 4.5, 0.9)
        def _sph():
            while True:
                v = [self._rnd.uniform(-1, 1) for _ in range(3)]
                if sum(c * c for c in v) <= 1:
                    return [c * 0.85 for c in v]
        self.home = [_sph() for _ in range(self.NP)]
        self.parts = [list(h) + [0.0, 0.0, 0.0] for h in self.home]       # x, y, z, vx, vy, vz
        self.prev = [list(h) for h in self.home]; self.delay = [0.0] * self.NP
        self.p_alpha, self.g_i, self.g_t, self.g_pts, self._gcache = 0.0, -1, 0.0, None, {}
        try:
            import json as _j; self.naked = _j.load(open(Path(__file__).with_name("config.json"), encoding="utf-8-sig")).get("orb_style") == "naked"
        except Exception:
            self.naked = False
        # "getting closer" effect: build-up while thinking, pulses on work steps, burst when the answer starts
        self.wclock = 0.0; self.g_wt = 0.0; self.energy = 0.0; self.intensity = 0.0
        self.pulse_t = self.burst_t = -99.0; self.think_t0 = None; self.build_secs = 60.0; self.idle_delay = 8.0
        self._ring_on = False; self.flat = 0.0; self.ring_style = "implode"; self.exit_t = -99.0
        try:
            import json as _j2; self.idle_drift = bool(_j2.load(open(Path(__file__).with_name("config.json"), encoding="utf-8-sig")).get("idle_drift", False))
            _c2 = _j2.load(open(Path(__file__).with_name("config.json"), encoding="utf-8-sig")); self.drift_amp, self.drift_speed = float(_c2.get("idle_drift_amp", 0.12)), float(_c2.get("idle_drift_speed", 1.0))
            self.idle_scale = float(_c2.get("idle_ring_scale", 1.0))
            self.band, self.drift_radial = float(_c2.get("ring_band", 1.0)), float(_c2.get("idle_drift_radial", 0.6))
            self.ready_silver = bool(_c2.get("ready_silver", False))
            self.glow = float(_c2.get("ring_glow", 1.0))   # particle brightness of the circles (1 = as approved 16:08)
            if self.ready_silver: COLORS["ready"] = "#c8ccd2"      # waiting = silver white instead of green
        except Exception:
            self.idle_drift = False
        import numpy as _np; self._np = _np; rg = _np.random.default_rng(3); ND = 2600
        wide = rg.random(ND) < 0.18
        self.dust = dict(n=ND, ang=rg.uniform(0, 2 * math.pi, ND),
                         off=_np.where(wide, rg.normal(0, 0.16, ND), rg.normal(0, 0.045, ND)),
                         w1=rg.uniform(0.15, 0.5, ND), p1=rg.uniform(0, 6.3, ND), w2=rg.uniform(0.1, 0.35, ND), p2=rg.uniform(0, 6.3, ND),
                         delay=rg.uniform(0, 0.7, ND), lvl=rg.integers(0, 3, ND))
        self.dust_dir, self.dust_t = 0, -99.0
        D = self.dust; D["vin"] = 1.4 * rg.random(ND) ** 0.5; D["vout"] = 1.3 * rg.random(ND) ** 0.5   # few first, then the rest
        D["jx"], D["jy"] = rg.normal(0, 0.025, ND), rg.normal(0, 0.025, ND)
        self.vac = (0.9 * rg.random(np) ** 0.5).tolist()
        DOT = 0.045                                       # dot cloud size (fraction of R), shared by shapes and dust
        D["jx"], D["jy"] = rg.normal(0, DOT, ND), rg.normal(0, DOT, ND)
        self.dotj = [(float(a) / 0.8, float(b) / 0.8) for a, b in zip(rg.normal(0, DOT, np), rg.normal(0, DOT, np))]
        self._set_d(diameter_px)
        self.docked, self.hel, self._ptl = False, {}, []
        t = self._tm = QTimer(self); t.setTimerType(Qt.PreciseTimer); t.timeout.connect(self._tick); t.start(33)

    # ---------- docked look (user 2026-12-04): clean glowing 4D wireframes only, no particles; helpers = small cyan shapes ----------
    @staticmethod
    def _poly4():
        import itertools
        out = []
        V = [list(v) for v in itertools.product((-1, 1), repeat=4)]          # tesseract
        E = [(i, j) for i in range(16) for j in range(i + 1, 16) if sum(a != b for a, b in zip(V[i], V[j])) == 1]
        out.append(([[c * 0.62 for c in v] for v in V], E))
        V = [[(1 if k == i else 0) * s for k in range(4)] for i in range(4) for s in (1, -1)]   # 16-cell
        E = [(i, j) for i in range(8) for j in range(i + 1, 8) if i // 2 != j // 2]
        out.append(([[c * 1.05 for c in v] for v in V], E))
        V = []
        for i, j in itertools.combinations(range(4), 2):                     # 24-cell
            for a in (1, -1):
                for b in (1, -1):
                    v = [0.0] * 4; v[i], v[j] = a, b; V.append(v)
        E = [(i, j) for i in range(24) for j in range(i + 1, 24) if abs(sum((x - y) ** 2 for x, y in zip(V[i], V[j])) - 2) < 1e-6]
        out.append(([[c * 0.74 for c in v] for v in V], E))
        V = [[math.cos(a), math.sin(a), math.cos(b), math.sin(b)] for a in [k * 2.0944 for k in range(3)] for b in [k * 1.5708 for k in range(4)]]
        E = [(i, j) for i in range(12) for j in range(i + 1, 12)                # 3,4-duoprism
             if (i // 4 == j // 4 and (j - i) % 4 in (1, 3)) or (i % 4 == j % 4)]
        out.append(([[c * 0.72 for c in v] for v in V], E))
        def rings(fns, n=36, sc=1.0):          # user's ring shapes as lines (2026-12-04): list of circle functions
            V, E = [], []
            for f in fns:
                b = len(V)
                for k in range(n):
                    V.append([c * sc for c in f(2 * math.pi * k / n)]); E.append((b + k, b + (k + 1) % n))
            return V, E
        r2 = 0.7071                                                            # 4: clifford torus (shape 3)
        out.append(rings([(lambda b: (lambda a: (r2 * math.cos(a), r2 * math.sin(a), r2 * math.cos(b), r2 * math.sin(b))))(2 * math.pi * j / 8) for j in range(8)]
                         + [(lambda a: (lambda b: (r2 * math.cos(a), r2 * math.sin(a), r2 * math.cos(b), r2 * math.sin(b))))(2 * math.pi * j / 8) for j in range(8)], sc=0.95))
        hf = []                                                                # 5: hopf fibration (shape 6)
        for et in (0.45, 0.78, 1.1):
            for j in range(6):
                ph = 2 * math.pi * j / 6 + et
                hf.append((lambda c1, s1, ph: (lambda t: (c1 * math.cos(t), c1 * math.sin(t), s1 * math.cos(t + ph), s1 * math.sin(t + ph))))(math.cos(et), math.sin(et), ph))
        out.append(rings(hf, sc=0.95))
        gl = []                                                                # 6: glome / 3-sphere (shape 7)
        for k in (-0.6, 0.0, 0.6):
            r = math.sqrt(1 - k * k)
            gl.append((lambda r, k: (lambda t: (r * math.cos(t), r * math.sin(t), k, 0.0)))(r, k))
            gl.append((lambda r, k: (lambda t: (r * math.cos(t), 0.0, r * math.sin(t), k)))(r, k))
            gl.append((lambda r, k: (lambda t: (k, r * math.cos(t), 0.0, r * math.sin(t))))(r, k))
        out.append(rings(gl, sc=0.95))
        return out

    def _proj(self, V, t, R, cx, cy):
        pts = []
        for v in V:
            x, y, z, w = self._rot4(v, t); k = 1.0 / (2.4 - w)
            x, y, z = x * k, y * k, z * k
            ca, sa = math.cos(t * 0.21), math.sin(t * 0.21)
            x, z = x * ca - z * sa, x * sa + z * ca
            pts.append(QPointF(cx + x * R * 1.55, cy + y * R * 1.55))
        return pts

    def _wire_path(self, poly, t, R, cx, cy):
        V, E = poly; P = self._proj(V, t, R, cx, cy); path = QPainterPath()
        for i, j in E:
            path.moveTo(P[i]); path.lineTo(P[j])
        return path

    def _glow_lines(self, p, path, col, a, w=1.3):
        from PySide6.QtGui import QPen
        for width, al in ((w * 4.2, 0.13), (w * 2.2, 0.3), (w, 0.95)):
            c = QColor(col); c.setAlphaF(max(0.0, min(1.0, a * al)))
            p.setPen(QPen(c, width, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.drawPath(path)

    def _depth_lines(self, p, poly, t, R, cx, cy, col, a):
        """Thin, clean lines with volume: near edges brighter/thicker, far edges faint/thin (user 13:16)."""
        from PySide6.QtGui import QPen
        V, E = poly; pts, zs = [], []
        for v in V:
            x, y, z, w = self._rot4(v, t); k = 1.0 / (2.4 - w)
            x, y, z = x * k, y * k, z * k
            ca, sa = math.cos(t * 0.21), math.sin(t * 0.21)
            x, z = x * ca - z * sa, x * sa + z * ca
            pts.append(QPointF(cx + x * R * 1.55, cy + y * R * 1.55)); zs.append(z)
        lo, hi = min(zs), max(zs); sp = (hi - lo) or 1.0
        buckets = [QPainterPath(), QPainterPath(), QPainterPath()]
        for i, j in E:
            d = ((zs[i] + zs[j]) / 2 - lo) / sp
            b = buckets[0 if d < 0.34 else (1 if d < 0.67 else 2)]
            b.moveTo(pts[i]); b.lineTo(pts[j])
        sc = max(0.55, min(1.0, R / 40.0))
        for n, (wd, al) in enumerate(((0.8, 1.0), (0.8, 1.0), (0.8, 1.0))):   # user 13:18: all lines same intensity
            c = QColor(col)
            if True:                                    # same soft glow on every edge
                g = QColor(c); g.setAlphaF(max(0.0, min(1.0, a * 0.18)))
                p.setPen(QPen(g, wd * sc * 3.0, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.drawPath(buckets[n])
            c.setAlphaF(max(0.0, min(1.0, a * al)))
            p.setPen(QPen(c, wd * sc, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.drawPath(buckets[n])

    def _paint_wire(self, p, cx, cy, R, st):
        now = time.time()
        if not hasattr(self, "_polys"):
            self._polys = self._poly4(); self._wt0 = now
        t = self.wclock * 0.8 + 0.3 * (now - self._wt0)
        hold, fade = 7.0, 1.4; el = now - self._wt0; n = len(self._polys)
        want = {"thinking": 5, "speaking": 6, "listening": 3}.get(self.state, 1)   # user 13:20: rest = chrome 16-cell, listening = red duoprism    # user: idle=shape 3, thinking=6 (spins), speaking=7
        MD = getattr(self, "morph_secs", 1.2)     # shape cross-fade length (user 12-09: smoother)
        if getattr(self, "_wk", None) != want:
            cf = min(1.0, (now - getattr(self, "_wkt", 0)) / MD) if getattr(self, "_wprev", want) != getattr(self, "_wk", want) else 1.0
            if want == getattr(self, "_wprev", None) and cf < 1.0:     # cut off mid-fade: glide back from where it is
                self._wprev, self._wk, self._wkt = self._wk, want, now - (1.0 - cf) * MD
            else:
                self._wprev, self._wk, self._wkt = getattr(self, "_wk", want), want, now
        k, n = self._wprev, len(self._polys); f = min(1.0, (now - self._wkt) / MD) if self._wprev != want else 0.0
        if f >= 1.0:
            self._wprev, f = want, 0.0; k = want
        k2 = want
        if self.state == "thinking":
            t *= 1.8
        trw = 1.0 if (self.state in ("ready", "hearing") and not self.hel) else 0.0
        dtw = min(0.1, now - getattr(self, "_rwt", now)); self._rwt = now
        rw = getattr(self, "_rw", trw); rw += (trw - rw) * (1 - math.exp(-dtw / 0.45)); self._rw = rw
        if rw > 0.002:     # chrome: slow silver/white sheen, faded in/out (user 12-09: no colour snaps)
            sh = 0.5 + 0.5 * math.sin(now * 1.3)
            st = QColor(int(st.red() + (170 + 85 * sh - st.red()) * rw), int(st.green() + (180 + 75 * sh - st.green()) * rw), int(st.blue() + (196 + 59 * sh - st.blue()) * rw))
        lit = QColor(st)      # dimmer (user 10:09): no lightening
        WB = 0.85              # wire brightness (thin lines -> a bit more alpha)
        halo = QRadialGradient(QPointF(cx, cy), R * 1.15); hc = QColor(st); hc.setAlpha(int(22 + 20 * self.pl))
        halo.setColorAt(0, hc); hc2 = QColor(st); hc2.setAlpha(0); halo.setColorAt(1, hc2)
        p.setPen(Qt.NoPen); p.setBrush(halo); p.drawEllipse(QPointF(cx, cy), R * 1.15, R * 1.15); p.setBrush(Qt.NoBrush)
        if f > 0:      # morph = smooth cross-fade into the next shape
            ff = f * f * (3 - 2 * f)
            self._depth_lines(p, self._polys[k], t, R, cx, cy, lit, WB * (1 - ff))
            self._depth_lines(p, self._polys[k2], t, R, cx, cy, lit, WB * ff)
        else:
            self._depth_lines(p, self._polys[k], t, R, cx, cy, lit, WB)

    def set_helpers(self, act):
        """act = {helper id: time of its last step}. New -> fades in; new step -> short pulse; gone -> fades out."""
        now = time.time(); H = self.hel
        for hid, ts in act.items():
            h = H.get(hid)
            if h is None:
                H[hid] = dict(a=0.0, to=1.0, ts=ts, pulse=now, ph=len(H) * 2.1)
            else:
                h["to"] = 1.0
                if ts != h["ts"]:
                    h["ts"], h["pulse"] = ts, now
        for hid, h in H.items():
            if hid not in act:
                h["to"] = 0.0

    KIND_COL = {"doctor": (255, 110, 125), "agent": (95, 255, 155), "helper": (90, 195, 255)}

    _ws = ("edge", 0.0)

    def _wstyle(self):
        """config worker_style (read live, once a second): 'edge' = glowing dots on the rim, 'particles' = shape dots take worker colours."""
        st, t = Ring._ws
        if time.time() - t > 1.0:
            try:
                import json
                st = json.load(open(Path(__file__).with_name("config.json"), encoding="utf-8-sig")).get("worker_style", "edge")
            except Exception:
                pass
            Ring._ws = (st, time.time())
        return st

    def _workers(self):
        out = []
        for hid, h in sorted(self.hel.items()):
            if h["a"] < 0.01:
                continue
            k = hid.lower(); kind = "doctor" if k.startswith("doc") else "agent" if k.startswith("agent") else "helper"
            out.append((hid, h, QColor(*self.KIND_COL[kind])))
        return out

    def _paint_helpers(self, p, cx, cy, R):
        """User 2026-12-06: workers = evenly spaced comets circling just outside the sphere (shape stays clean).
        Doctors red, helpers blue, agents green. New step -> short pulse. worker_style 'particles' -> tint in _draw_particles."""
        if not self.hel or self._wstyle() == "particles":
            return
        vis = self._workers(); n = len(vis)
        if not n:
            return
        # user 2026-12-06: comets just OUTSIDE the glass (colour shows against the desktop), evenly spaced, glowing tails
        now = time.time(); orb = R * 1.3; tilt = 0.55; base = now * 0.9
        for i, (hid, h, col) in enumerate(vis):
            pk = max(0.0, 1 - (now - h["pulse"]) / 0.8); pk = pk * pk
            tgt = 2 * math.pi * i / n; cur = h.get("slot", tgt)
            d = (tgt - cur + math.pi) % (2 * math.pi) - math.pi; h["slot"] = cur + d * 0.08
            ang = base + h["slot"]; A = h["a"]
            pos = lambda t: (cx + orb * math.cos(t), cy + orb * tilt * math.sin(t))
            K = 18; span = 1.0 + 0.3 * pk                               # tail length in radians
            pts = [pos(ang - span * k / K) for k in range(K + 1)]
            for k in range(K):                                          # tapering, fading tail
                u = k / K; c = QColor(col); c.setAlphaF(max(0.0, min(1.0, A * 0.9 * (1 - u) ** 1.6)))
                p.setPen(QPen(c, max(0.6, R * 0.09 * (1 - u) * (1 + 0.3 * pk)), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(QPointF(*pts[k]), QPointF(*pts[k + 1]))
            x, y = pts[0]
            front = 0.75 + 0.25 * math.sin(ang)                         # a little brighter in front of the sphere
            self._soft(p, x, y, R * (0.26 + 0.1 * pk), col, 0.7 * A * front * (1 + 0.4 * pk))
            core = QColor(int(col.red() + (255 - col.red()) * 0.6), int(col.green() + (255 - col.green()) * 0.6),
                          int(col.blue() + (255 - col.blue()) * 0.6))
            core.setAlphaF(min(1.0, A)); p.setPen(Qt.NoPen); p.setBrush(core)
            r = R * 0.06 * (1 + 0.4 * pk); p.drawEllipse(QPointF(x, y), r, r)

    def set_docked(self, on):
        on = bool(on)
        if on != self.docked:
            self.docked = on; self._tm.setInterval(16 if on else 33); self.update()

    GLYPHS = ["\U00013080", "\U000132F9", "\U000131A3", "\U00013079", "\U000131F3", "\U00013153",
              "\U000130ED", "\U000132BD", "\U0001309D", "\U000131CB"]   # eye of Horus, ankh, scarab, eye, sun, owl...

    def _glyph(self, ch):
        if ch in self._gcache:
            return self._gcache[ch]
        path = QPainterPath(); path.addText(0, 0, QFont("Segoe UI Historic", 120), ch)
        br = path.boundingRect(); pts = []
        if br.width() > 5 and br.height() > 5:
            s = max(br.width(), br.height()) / 2; cx, cy = br.center().x(), br.center().y(); tries = 0
            while len(pts) < self.NP and tries < self.NP * 80:
                tries += 1
                x, y = self._rnd.uniform(br.left(), br.right()), self._rnd.uniform(br.top(), br.bottom())
                if path.contains(QPointF(x, y)):
                    pts.append([(x - cx) / s, (y - cy) / s])
        if len(pts) < self.NP // 2:
            pts = None
        else:
            while len(pts) < self.NP:
                pts.append(list(pts[len(pts) % len(pts)]))
            self._rnd.shuffle(pts)
        self._gcache[ch] = pts
        return pts

    # ---------- shape library: 4D, 3D and sign/language fusions (targets can move over time) ----------
    @staticmethod
    def _rot4(p, t):
        x, y, z, w = p
        a, b, c = t * 0.7, t * 0.45, t * 0.3
        x, w = x * math.cos(a) - w * math.sin(a), x * math.sin(a) + w * math.cos(a)
        y, z = y * math.cos(b) - z * math.sin(b), y * math.sin(b) + z * math.cos(b)
        z, w = z * math.cos(c) - w * math.sin(c), z * math.sin(c) + w * math.cos(c)
        return x, y, z, w

    def _wire4(self, V, E, s):
        per = -(-self.NP // len(E))
        def fn(i, t):
            e = E[min(len(E) - 1, i // per)]; u = ((i % per) + 0.5) / per
            p = [V[e[0]][c] + (V[e[1]][c] - V[e[0]][c]) * u for c in range(4)]
            x, y, z, w = self._rot4(p, t); kk = s / (3.0 - w)
            return [x * kk, y * kk, z * kk]
        return fn

    def _wire3(self, V, E, s):
        per = -(-self.NP // len(E))
        def fn(i, t):
            e = E[min(len(E) - 1, i // per)]; u = ((i % per) + 0.5) / per
            return [(V[e[0]][c] + (V[e[1]][c] - V[e[0]][c]) * u) * s for c in range(3)]
        return fn

    def _letter(self, ch, m, font="Segoe UI"):
        T = QPainterPath(); T.addText(0, 0, QFont(font, 200, QFont.Bold), ch); br = T.boundingRect()
        s = 2.0 / max(br.width(), br.height(), 1); out = []
        for i in range(m):
            q = T.pointAtPercent((i + 0.5) / m)
            out.append(((q.x() - br.center().x()) * s, (q.y() - br.center().y()) * s))
        return out

    LETTERS = [("\u03a3", "Segoe UI"), ("\u03a9", "Segoe UI"), ("\u03a6", "Segoe UI"), ("\u03a8", "Segoe UI"), ("\u03bb", "Segoe UI"),
               ("\u03c0", "Segoe UI"), ("\u03b1", "Segoe UI"), ("\u0394", "Segoe UI"), ("\u03b8", "Segoe UI"), ("\u03be", "Segoe UI"),
               ("\u16a0", "Segoe UI Historic"), ("\u16df", "Segoe UI Historic"), ("\u16c9", "Segoe UI Historic"), ("\u16de", "Segoe UI Historic"),
               ("\u2135", "Segoe UI Symbol"), ("\u221e", "Segoe UI Symbol")]

    SHAPE_NAMES = ["tesseract", "5cell", "clifford", "16cell", "duoprism", "hopf", "tesseract", "glome"]     # small sphere: ONLY 4D shapes (no letters/symbols)

    def _face(self, style):
        """Abstract face from mathematical curves: head, blinking eyes, wandering pupils, brows, a moving mouth."""
        import bisect
        n = self.NP
        comps = [("head", .32), ("eyeL", .13), ("eyeR", .13), ("pupL", .06), ("pupR", .06), ("browL", .06), ("browR", .06), ("mouth", .18)]
        bounds, acc = [], 0.0
        for _, w in comps:
            acc += w; bounds.append(int(acc * n))
        bounds[-1] = n
        starts = [0] + bounds[:-1]
        def fn(i, t):
            c = min(len(comps) - 1, bisect.bisect_right(bounds, i)); name = comps[c][0]
            s0, s1 = starts[c], bounds[c]; u = (i - s0 + 0.5) / max(1, s1 - s0); a = 2 * math.pi * u
            blink = 1 - 0.92 * max(0.0, math.sin(t * 0.8)) ** 60
            look = (0.06 * math.cos(t * 0.6), 0.04 * math.sin(t * 0.45))
            if name == "head":
                if style == 0:
                    return [0.62 * math.cos(a), 0.82 * math.sin(a), 0.06 * math.sin(3 * a + t)]
                if style == 1:
                    m = 6; k = math.cos(math.pi / m) / math.cos((a % (2 * math.pi / m)) - math.pi / m)
                    return [0.72 * k * math.cos(a + math.pi / 6), 0.8 * k * math.sin(a + math.pi / 6), 0.0]
                cs, sn = math.cos(a), math.sin(a)
                return [0.66 * math.copysign(abs(cs) ** 0.5, cs), 0.84 * math.copysign(abs(sn) ** 0.5, sn), 0.0]
            side = -1 if name.endswith("L") else 1
            ex, ey = 0.26 * side, -0.16
            if name.startswith("eye"):
                if style == 2:          # triangle eyes
                    P = [(0, -0.13), (0.14, 0.1), (-0.14, 0.1)]; seg = u * 3; q = int(seg) % 3; f = seg - int(seg)
                    x0, y0 = P[q]; x1, y1 = P[(q + 1) % 3]
                    return [ex + x0 + (x1 - x0) * f, ey + (y0 + (y1 - y0) * f) * blink, 0.05]
                w = 0.16 if style == 0 else 0.2
                return [ex + w * math.cos(a), ey + 0.1 * math.sin(a) * blink * (1.0 if style == 0 else abs(math.sin(a)) ** 0.3), 0.05]
            if name.startswith("pup"):
                r = 0.045 * blink
                return [ex + look[0] + r * math.cos(a), ey + look[1] + r * math.sin(a), 0.08]
            if name.startswith("brow"):
                x = ex + (u - 0.5) * 0.3
                return [x, ey - 0.2 - 0.04 * math.cos((u - 0.5) * 3) + 0.03 * math.sin(t * 0.7) * side, 0.05]
            x = (u - 0.5) * 0.62                                           # mouth: a living sine curve
            return [x, 0.4 + 0.07 * math.sin(x * 9 + t * 1.4) * (0.5 + 0.5 * math.sin(t * 0.35)) - 0.12 * (0.25 - x * x) * math.sin(t * 0.2), 0.05]
        return fn

    def _next_shape(self, k):
        n, R_ = self.NP, self._rnd
        names = self.SHAPE_NAMES
        name = names[k % len(names)]
        if name == "face":
            return self._face(R_.randrange(3))
        if name == "tesseract":
            V = [[(1 if (q >> b) & 1 else -1) for b in range(4)] for q in range(16)]
            E = [(a, b) for a in range(16) for b in range(a + 1, 16) if sum(x != y for x, y in zip(V[a], V[b])) == 1]
            return self._wire4(V, E, 1.25)
        if name == "16cell":
            V = []
            for d in range(4):
                for s in (1.5, -1.5):
                    v = [0.0] * 4; v[d] = s; V.append(v)
            E = [(a, b) for a in range(8) for b in range(a + 1, 8) if a // 2 != b // 2]
            return self._wire4(V, E, 1.35)
        if name == "clifford":
            def fn(i, t):
                a, b = 2 * math.pi * (i % 23) / 23, 2 * math.pi * (i // 23) / max(1, n // 23)
                x, y, z, w = self._rot4([math.cos(a), math.sin(a), math.cos(b), math.sin(b)], t); kk = 1.5 / (3.0 - w)
                return [x * kk, y * kk, z * kk]
            return fn
        if name == "5cell":                  # 4D simplex: 5 corners, every corner joined
            r5 = 5 ** -0.5
            V = [[1, 1, 1, -r5], [1, -1, -1, -r5], [-1, 1, -1, -r5], [-1, -1, 1, -r5], [0, 0, 0, 4 * r5]]
            V = [[c * 0.8 for c in v] for v in V]
            return self._wire4(V, [(a, b) for a in range(5) for b in range(a + 1, 5)], 1.35)
        if name == "duoprism":               # 3-5 duoprism: a triangle swept around a pentagon in 4D
            V = [[math.cos(2 * math.pi * i / 3), math.sin(2 * math.pi * i / 3), math.cos(2 * math.pi * j / 5), math.sin(2 * math.pi * j / 5)]
                 for i in range(3) for j in range(5)]
            E = []
            for i in range(3):
                for j in range(5):
                    E += [(i * 5 + j, ((i + 1) % 3) * 5 + j), (i * 5 + j, i * 5 + (j + 1) % 5)]
            return self._wire4(V, E, 1.45)
        if name == "hopf":                   # Hopf fibration: linked great circles of the 4D sphere
            fib = [(eta, d) for eta in (0.55, 1.0) for d in (0.0, 2.09, 4.19)]
            per = -(-n // len(fib))
            def fn(i, t):
                eta, d = fib[min(len(fib) - 1, i // per)]; a = 2 * math.pi * ((i % per) + 0.5) / per + t * 0.4
                x, y, z, w = self._rot4([math.cos(eta) * math.cos(a), math.cos(eta) * math.sin(a),
                                         math.sin(eta) * math.cos(a + d), math.sin(eta) * math.sin(a + d)], t * 0.8)
                kk = 1.45 / (2.2 - w)
                return [x * kk, y * kk, z * kk]
            return fn
        if name == "glome":                  # 4D sphere: rings that grow and shrink as it passes through our space
            rings = 5; per = -(-n // rings)
            def fn(i, t):
                k = min(rings - 1, i // per); a = 2 * math.pi * ((i % per) + 0.5) / per
                ph = 2 * math.pi * k / rings + t * 0.5; r = math.sin(ph) * 0.95; h = math.cos(ph)
                x, y, z, w = self._rot4([r * math.cos(a), r * math.sin(a), h * 0.6, h * 0.8], t * 0.6)
                kk = 1.9 / (2.6 - w)
                return [x * kk, y * kk, z * kk]
            return fn
        if name == "trefoil":
            return lambda i, t: [(math.sin(s) + 2 * math.sin(2 * s)) / 3.3, (math.cos(s) - 2 * math.cos(2 * s)) / 3.3, -math.sin(3 * s) / 3.3] \
                if (s := 2 * math.pi * i / n + t * 0.25) is not None else None
        if name == "torusknot":
            def fn(i, t):
                s = 2 * math.pi * i / n + t * 0.2; r = 0.55 + 0.25 * math.cos(7 * s)
                return [r * math.cos(3 * s), 0.25 * math.sin(7 * s), r * math.sin(3 * s)]
            return fn
        if name == "lissajous":
            return lambda i, t: [0.8 * math.sin(3 * 2 * math.pi * i / n + t * 0.4), 0.8 * math.sin(4 * 2 * math.pi * i / n + t * 0.25), 0.8 * math.sin(5 * 2 * math.pi * i / n)]
        if name == "mobius":
            def fn(i, t):
                u = 2 * math.pi * (i % 46) / 46 + t * 0.2; v = -0.32 + 0.64 * (i // 46) / max(1, n // 46 - 1)
                return [(0.6 + v * math.cos(u / 2)) * math.cos(u), v * math.sin(u / 2), (0.6 + v * math.cos(u / 2)) * math.sin(u)]
            return fn
        if name == "icosa":
            f = (1 + 5 ** 0.5) / 2; V = []
            for a in (-1, 1):
                for b in (-f, f):
                    V += [[0, a, b], [a, b, 0], [b, 0, a]]
            E = [(a, b) for a in range(12) for b in range(a + 1, 12) if abs(sum((V[a][c] - V[b][c]) ** 2 for c in range(3)) - 4) < 0.01]
            return self._wire3(V, E, 0.45)
        if name == "lorenz":
            if not hasattr(self, "_lor"):
                x, y, z, L = 0.1, 0.0, 0.0, []
                for st in range(6000):
                    dx, dy, dz = 10 * (y - x), x * (28 - z) - y, x * y - 8 / 3 * z
                    x, y, z = x + dx * 0.006, y + dy * 0.006, z + dz * 0.006
                    if st > 500:
                        L.append([x / 24, -(z - 25) / 28, y / 30])
                self._lor = L
            L = self._lor; step = len(L) // n
            return lambda i, t: L[(i * step + int(t * 40)) % len(L)]
        if name == "fusion_ring":            # a letter/rune floating inside a spinning tilted ring
            ch, font = self.LETTERS[R_.randrange(len(self.LETTERS))]; m = int(n * 0.62)
            pts = self._letter(ch, m, font); tilt = R_.uniform(0.6, 1.3)
            def fn(i, t):
                if i < m:
                    return [pts[i][0] * 0.55, pts[i][1] * 0.55, 0.0]
                a = 2 * math.pi * (i - m) / (n - m) + t * 0.9
                return [0.85 * math.cos(a), 0.85 * math.sin(a) * math.sin(tilt), 0.85 * math.sin(a) * math.cos(tilt)]
            return fn
        # fusion_cross: two letters/runes crossing at right angles - as it turns, one becomes the other
        (c1, f1), (c2, f2) = R_.sample(self.LETTERS, 2); h = n // 2
        A, B = self._letter(c1, h, f1), self._letter(c2, n - h, f2)
        return lambda i, t: [A[i][0] * 0.75, A[i][1] * 0.75, 0.0] if i < h else [0.0, B[i - h][1] * 0.75, B[i - h][0] * 0.75]

    def _swarm(self):
        """Spring physics + swirl: particles chase (moving) targets; each new shape forms as a wave from top to bottom."""
        now = time.time(); active = self.state in ("thinking", "speaking") or getattr(self, "always_shapes", False) or (getattr(self, "naked", False) and self.state == "listening")
        ring = getattr(self, "naked", False) and self.ring_style != "off" and self.state in ("ready", "listening", "hearing")
        sm = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        if ring and not self._ring_on:          # waiting: shapes implode to one dot, dust bursts out into a soft circle
            self._ring_on = True; self.ring_t = now; self.ring_from = [list(q[:3]) for q in self.parts]
            if now - getattr(self, "_shown_t", -99.0) < 1.5 and self.p_alpha < 0.15:             # nothing visible yet (sphere just opened): fade in as a dot and expand
                self.dust_dir, self.dust_t = 1, now - 0.1; self.ring_t = now - 3.0; self.p_alpha = 0.0; self.open_t = now
            else:
                self.dust_dir, self.dust_t = 1, now + 1.65
        elif not ring and self._ring_on:        # work starts: dust pulls straight back in, shapes open from the dot
            self._ring_on = False; self.exit_t = now
            self.ring_from = [list(q[:3]) for q in self.parts]; self.dust_dir, self.dust_t = -1, now
        if ring:
            self._last_ring_state = self.state
        self.flat += ((1.0 if self._ring_on else 0.0) - self.flat) * 0.05
        if self._ring_on:
            el = now - self.ring_t
            for i, q in enumerate(self.parts):
                x = max(0.0, min(1.0, (el - self.vac[i]) / 0.8)); a = x * x       # slow start, then sucked in
                f = self.ring_from[i]; jx, jy = self.dotj[i]
                q[0], q[1], q[2] = f[0] * (1 - a) + jx * a, f[1] * (1 - a) + jy * a, f[2] * (1 - a); q[3] = q[4] = q[5] = 0.0
            self.p_alpha = 1.0 - sm((el - 1.65) / 0.45)    # cross-fade: shape dots -> dust, same cloud
            return
        if now - self.exit_t < 2.35:           # the dust is pulled in; the dot is the dust itself, shapes take over after
            for i, q in enumerate(self.parts):
                q[0], q[1] = self.dotj[i]; q[2] = 0.0; q[3] = q[4] = q[5] = 0.0
            self.p_alpha = sm((now - self.exit_t - 1.85) / 0.45)    # cross-fade: dust -> shape dots, same cloud
            self.g_fn = None; self.g_t = now - 999
            return
        if active and (getattr(self, "g_fn", None) is None or now - self.g_t > self.dur):
            self.g_i = (self.g_i + 1) % len(self.SHAPE_NAMES)
            self.g_fn = self._next_shape(self.g_i); self.g_t = now; self.g_wt = self.wclock
            self.prev = [list(p[:3]) for p in self.parts]
            self.delay = [0.1 + self.spread * (self.g_fn(i, 0.0)[1] + 1) / 2 + self._rnd.uniform(0, 0.3 * self.spread) for i in range(self.NP)]
        elif not active and getattr(self, "g_fn", None) is not None:
            self.g_fn = None; self.g_t = now
            self.prev = [list(p[:3]) for p in self.parts]; self.delay = [self._rnd.uniform(0, 0.4) for _ in range(self.NP)]
        self.p_alpha += ((1.0 if active else 0.0) - self.p_alpha) * (0.06 if active else 0.04)
        el = now - self.g_t; e = 0.6 + self.lv; fn = getattr(self, "g_fn", None)
        for i, p in enumerate(self.parts):
            started = el >= self.delay[i]
            t = (fn(i, self.wclock - self.g_wt) if fn else self.home[i]) if started else self.prev[i]
            settled = started and el > self.delay[i] + 1.2
            k = self.k_set if settled else self.k_tr
            sw = (0.0008 if settled else 0.0035) * e
            fx = (t[0] - p[0]) * k + sw * math.sin(p[1] * 3.1 + now * 1.3 + i)
            fy = (t[1] - p[1]) * k + sw * math.cos(p[0] * 2.7 + now * 1.1 + i * 0.7)
            fz = (t[2] - p[2]) * k + sw * math.sin(p[0] * 2.3 - now * 0.9 + i * 1.3)
            for kk, f in ((3, fx), (4, fy), (5, fz)):
                p[kk] = (p[kk] + f) * self.damp
            p[0] += p[3]; p[1] += p[4]; p[2] += p[5]

    def _set_d(self, d):
        self.d, self.pad = int(d), int(d * 0.45)
        self.wide = int(self.d * 1.25)            # extra room left/right for the speed arrows
        self.resize(self.d + 2 * self.wide, self.d + 2 * self.pad)

    def set_state(self, s):
        self.state, self.t0 = s, time.time(); self.update()

    def showEvent(self, e):                    # sphere really just opened: allow the dot->circle opening effect
        self._shown_t = time.time(); super().showEvent(e)

    def _tick(self):
        now = time.time(); dt = min(0.05, now - self.last); self.last = now   # cap: a stalled frame never makes the shapes jump (user 12-09)
        tgt = self.level if self.state == "listening" else 0.0
        self.lv += (tgt - self.lv) * (0.5 if tgt > self.lv else 0.12)
        if self.state == "thinking":
            if self.think_t0 is None:
                self.think_t0 = now
            tgt_e = min(1.0, (now - self.think_t0) / self.build_secs)
        else:
            self.think_t0 = None; tgt_e = 0.0
        self.energy += (tgt_e - self.energy) * (0.05 if tgt_e > self.energy else 0.02)
        pl = max(0.0, 1 - (now - self.pulse_t) / 0.9); bu = max(0.0, 1 - (now - self.burst_t) / 2.8)
        self.pl, self.bu = pl, bu
        self.intensity = min(1.8, self.energy + 0.45 * pl + 1.1 * bu * bu)
        mult = 1 + 1.6 * self.intensity
        self.phase += dt * (self.SPEED.get(self.state, 0.4) + 1.5 * self.lv) * mult
        self.wclock += dt * (mult + 3.0 * self.lv)     # voice spins the shapes
        self.rot = getattr(self, 'rot', 0.0) + dt * 0.45 * (mult + 3.0 * self.lv) * (1.0 - getattr(self, 'flat', 0.0))
        for hid in [k for k, h in self.hel.items() if h["to"] == 0.0 and h["a"] < 0.01]:
            del self.hel[hid]
        for h in self.hel.values():
            h["a"] += (h["to"] - h["a"]) * min(1.0, dt * 2.5)
        if self.isVisible() and not self.docked:
            self._swarm()           # (docked: lines only, the particle swarm is skipped - light on CPU)
        if self.isVisible():
            self.update()

    def _ring_fn(self, style):
        """Targets for the waiting circle. style: sweep (enter at one random side, fan out around),
        spiral (unwind outward from the centre), fly (swing in from far away on a random side)."""
        N, R1, rnd = self.NP, 1.25, self._rnd
        e0 = rnd.uniform(0, 2 * math.pi)
        cur = [math.atan2(q[1], q[0]) for q in self.parts]
        order = sorted(range(N), key=lambda i: (cur[i] - e0) % (2 * math.pi))
        slot = [0.0] * N
        for rank, i in enumerate(order):
            slot[i] = e0 + 2 * math.pi * (rank + 0.5) / N
        lag = [rnd.uniform(0, 0.8) for _ in range(N)]
        sm = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        if style == "gather":
            # 1) everything flows into one dot  2) the dot drifts gently to a random side
            # 3) it unwinds in a smooth spiral  4) a soft, never-perfect circle that keeps breathing
            dx, dy = 0.35 * math.cos(e0), 0.35 * math.sin(e0)
            jit = [(rnd.uniform(-1, 1) * 0.03, rnd.uniform(-1, 1) * 0.03) for _ in range(N)]
            frac = [rank / N for rank in range(N)]; rk = [0] * N
            for rank, i in enumerate(order):
                rk[i] = frac[rank]
            def gfn(i, el):
                a = slot[i] + el * 0.05
                wob = 1 + 0.07 * math.sin(3 * a + el * 0.45) + 0.045 * math.sin(5 * a - el * 0.33) + 0.03 * math.sin(2 * a + el * 0.21)
                if self.state == "listening":     # your voice makes the circle shiver before it becomes the shapes
                    wob += (0.06 + 0.25 * self.lv) * math.sin(9 * a + el * 6.0 + i)
                r = R1 * wob
                drift = sm((el - 1.2) / 1.6)                     # dot moves to the side
                s = sm((el - 2.6 - 0.9 * rk[i]) / 3.4)          # spiral unwinding, inner part first
                ox, oy = dx * drift * (1 - s), dy * drift * (1 - s)
                ang = a + (1 - s) * 3.0 * math.pi
                rr = 0.03 + (r - 0.03) * s
                return [ox + jit[i][0] * (1 - s) + rr * math.cos(ang), oy + jit[i][1] * (1 - s) + rr * math.sin(ang), 0.0]
            return gfn
        def fn(i, el):
            a = slot[i] + el * 0.04
            r = R1 * (1 + 0.015 * math.sin(el * 0.7 + slot[i] * 3))
            if style == "sweep":
                d = ((slot[i] - e0 + math.pi) % (2 * math.pi)) - math.pi
                ang = e0 + el * 0.04 + d * sm((el - 0.5) / 2.4)
                rr = r * sm(el / 0.9) + 0.2 * (1 - sm(el / 0.9))
                return [rr * math.cos(ang), rr * math.sin(ang), 0.0]
            if style == "spiral":
                s = sm((el - lag[i] * 0.5) / 3.2)
                ang = a + (1 - s) * 2.5 * math.pi; rr = 0.15 + (r - 0.15) * s
                return [rr * math.cos(ang), rr * math.sin(ang), 0.0]
            # fly: first swing far out on one side, then glide into place
            if el < 0.6 + lag[i]:
                return [2.1 * math.cos(e0) + 0.25 * math.cos(slot[i]), 1.4 * math.sin(e0) + 0.25 * math.sin(slot[i]), 0.0]
            return [r * math.cos(a), r * math.sin(a), 0.0]
        return fn

    def pulse(self):
        """A work step happened (tool call): short glow + spin kick."""
        self.pulse_t = time.time()

    def burst(self):
        """The answer is starting: bright burst that fades into speaking."""
        self.burst_t = time.time()

    def _pal(self, x):
        """Smoothly cycling palette colour at position x (wraps)."""
        n = len(self.PALETTE); x %= n
        a, b = QColor(self.PALETTE[int(x)]), QColor(self.PALETTE[(int(x) + 1) % n]); f = x - int(x)
        return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                      int(a.blue() + (b.blue() - a.blue()) * f))

    def _blob(self, p, x, y, r, col, a):
        g = QRadialGradient(QPointF(x, y), r)
        k = QColor(col); k.setAlphaF(min(1.0, a)); g.setColorAt(0, k)
        k2 = QColor(col); k2.setAlphaF(0.0); g.setColorAt(1, k2)
        p.setPen(Qt.NoPen); p.setBrush(QBrush(g)); p.drawEllipse(QPointF(x, y), r, r)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        sc = getattr(self, "pscale", 1.0)
        if sc != 1.0:     # pop animations scale the drawing, not the window (no resize per frame = smooth)
            c_ = QPointF(self.width() / 2, self.height() / 2); p.translate(c_); p.scale(sc, sc); p.translate(-c_)
        st = QColor(COLORS.get(self.state, "#ffffff"))
        if getattr(self, "naked", False):      # colours glide slowly; ring -> work: lighter and lighter to silver at the dot, then silver -> new colour as it opens
            now_ = time.time(); dt_ = min(0.1, now_ - getattr(self, "_ct", now_)); self._ct = now_
            cc = getattr(self, "_cc", None) or [float(st.red()), float(st.green()), float(st.blue())]
            ex = now_ - self.exit_t; sm_ = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
            if not self._ring_on and 0 <= ex < 3.6 and self.state in ("thinking", "speaking"):
                sil = QColor(SILVER); src = QColor(COLORS.get(getattr(self, "_last_ring_state", "listening"), SILVER))
                if ex < 1.7:
                    f, A, B = sm_(ex / 1.7), src, sil
                else:
                    f, A, B = sm_((ex - 1.7) / 1.9), sil, st
                cc = [A.red() + (B.red() - A.red()) * f, A.green() + (B.green() - A.green()) * f, A.blue() + (B.blue() - A.blue()) * f]
            else:
                k_ = 1 - math.exp(-dt_ / getattr(self, "glide_secs", 0.9))
                cc = [c + (tg - c) * k_ for c, tg in zip(cc, (st.red(), st.green(), st.blue()))]
            self._cc = cc
            st = QColor(int(cc[0]), int(cc[1]), int(cc[2]))
        else:      # docked / glass: same smooth colour glide between states (user 12-09)
            now_ = time.time(); dt_ = min(0.1, now_ - getattr(self, "_ct", now_)); self._ct = now_
            cc = getattr(self, "_cc", None) or [float(st.red()), float(st.green()), float(st.blue())]
            k_ = 1 - math.exp(-dt_ / 0.45)
            cc = [c + (tg - c) * k_ for c, tg in zip(cc, (st.red(), st.green(), st.blue()))]
            self._cc = cc; st = QColor(int(cc[0]), int(cc[1]), int(cc[2]))
        if self.bare:
            W, H = self.width(), self.height(); tt = time.time()
            # slow colour nebula behind the particles
            for k in range(3):
                col = QColor(st) if k == 0 else self._pal(tt * 0.05 + k * 1.3)
                x = W / 2 + W * 0.28 * math.sin(tt * 0.07 + k * 2.1); y = H / 2 + H * 0.25 * math.cos(tt * 0.06 + k * 1.7)
                self._blob(p, x, y, H * (0.55 + 0.1 * k), col, 0.2 * self.p_alpha)
            self._draw_particles(p, W / 2, H / 2, H * 0.47, 2.1, st, colorful=True)
            return
        ph, lv = self.phase, self.lv
        cx, cy = self.width() / 2, self.height() / 2
        R = self.d / 2 * (1 + 0.06 * lv)
        breath = 0.5 + 0.5 * math.sin((time.time() - self.t0) * 1.6)
        if self.docked:
            self._ptl.append(time.perf_counter()); del self._ptl[:-400]
            self._paint_wire(p, cx, cy, R, st)
        elif self.naked:
            self._paint_naked(p, cx, cy, R, ph, lv, breath, st)
        else:
            self._paint_glass(p, cx, cy, R, ph, lv, breath, st)
        self._paint_helpers(p, cx, cy, R)
        self._paint_controls(p, cx, cy, R)
        # (red background dot on the sphere removed, user 2026-12-06: tell him in words instead)

    NAKED_PAL = ["#e0115f", "#00d68f", "#2f6bff", "#a23bff", "#ff8a00", "#00c2d1"]   # wine-pink, emerald, blue, violet, amber, teal

    def _npal(self, x):
        n = len(self.NAKED_PAL); x %= n
        a, b = QColor(self.NAKED_PAL[int(x)]), QColor(self.NAKED_PAL[(int(x) + 1) % n]); f = x - int(x)
        return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                      int(a.blue() + (b.blue() - a.blue()) * f))

    def _soft(self, p, x, y, r, col, a):
        """Colour cloud with a strong centre and a long soft fade (no visible edge)."""
        g = QRadialGradient(QPointF(x, y), r)
        for pos, k in ((0.0, 1.0), (0.35, 0.75), (0.7, 0.25), (1.0, 0.0)):
            c = QColor(col); c.setAlphaF(max(0.0, min(1.0, a * k))); g.setColorAt(pos, c)
        p.setPen(Qt.NoPen); p.setBrush(QBrush(g)); p.drawEllipse(QPointF(x, y), r, r)

    def _paint_naked(self, p, cx, cy, R, ph, lv, breath, st):
        """No glass, rim, halo or edge: only vivid shifting colour clouds + the moving 4D shapes."""
        tt = time.time()
        # ONE clear colour per mode (green ready, red listening, purple thinking, orange speaking): only gentle shades of it
        h0, s0, v0 = st.hsvHueF(), st.hsvSaturationF(), st.valueF()
        idle = 0.0
        if self.state == "ready":   # idle: after a calm green moment, blend into a living multi-colour mix
            idle = max(0.0, min(1.0, (tt - self.t0 - self.idle_delay) / 6.0))
        self._idle_s = getattr(self, "_idle_s", idle)          # fade the colour haze in/out slowly (no snap silver -> red)
        self._idle_s += (idle - self._idle_s) * (0.025 if idle < self._idle_s else 1.0)
        idle = self._idle_s
        def shade(dh, dv, ds=0.0):
            return QColor.fromHsvF((h0 + dh) % 1.0, max(0.0, min(1.0, s0 + ds)), max(0.0, min(1.0, v0 + dv)))
        def mix(a, b, f):
            return QColor(int(a.red() + (b.red() - a.red()) * f), int(a.green() + (b.green() - a.green()) * f),
                          int(a.blue() + (b.blue() - a.blue()) * f))
        cols = (shade(0.0, -0.5, 0.3), shade(0.0, 0.0, 0.15), shade(0.025 * math.sin(tt * 0.21), -0.35, 0.15),
                shade(-0.03 * math.sin(tt * 0.17 + 1), -0.15, 0.1))
        sizes = (1.05, 0.85, 0.75, 0.6)
        if idle > 0.002:
            if self.state == "ready":
                self._idle_el0 = self.t0
            el = tt - getattr(self, "_idle_el0", self.t0); base = h0 + el * 0.015
            icol, isz = [], []
            for i in range(4):
                hue = (base + i * 0.27 + 0.09 * math.sin(el * (0.07 + 0.023 * i) + i * 2.1)) % 1.0
                icol.append(QColor.fromHsvF(hue, 0.95, 0.55 if i == 0 else 0.9))
                dom = 0.5 + 0.5 * math.sin(el * 0.12 * (1 + 0.31 * i) + i * 1.6)      # who takes the most space, in turns
                isz.append(0.45 + 0.75 * dom)
            cols = tuple(mix(c, ic, idle) for c, ic in zip(cols, icol))
            sizes = tuple(a + (b - a) * idle for a, b in zip(sizes, isz))
        reach = 0.35 + 0.2 * idle
        self._clouds = []
        for i, col in enumerate(cols):
            fx, fy = self.WANDER[i % 3]; off = i * 1.9
            bx = 0.55 * math.sin(ph * fx[0] + off) + 0.30 * math.sin(ph * fx[1] + off * 2.3) + 0.15 * math.sin(ph * fx[2] + 1.1)
            by = 0.55 * math.sin(ph * fy[0] + off * 1.7) + 0.30 * math.sin(ph * fy[1] + 0.4) + 0.15 * math.sin(ph * fy[2] + off)
            sz = sizes[i] * (1 + 0.15 * math.sin(ph * (0.9 + 0.37 * i) + off)) * (1 + 0.25 * lv)
            a = max(0.0, min(1.0, (tt - getattr(self, 'open_t', -99.0) - 1.8) / 1.5)) * ((0.95 if i < 2 else 0.85) * (0.85 + 0.15 * breath) + 0.15 * lv) * (0.7 + 0.45 * self.intensity) * (1 + 0.45 * idle)
            self._soft(p, cx + bx * R * reach, cy + by * R * reach, R * sz * (1 + 0.12 * self.bu), col, a)
            self._clouds.append((cx + bx * R * reach, cy + by * R * reach, R * sz, col, a * (0.4 if i == 0 else 1.0)))
        if self.bu > 0.02:   # burst: bright core that blooms out and fades
            self._soft(p, cx, cy, R * (0.5 + 0.9 * (1 - self.bu)), QColor(st).lighter(175), 0.9 * self.bu)
            self._soft(p, cx, cy, R * (0.9 + 0.6 * (1 - self.bu)), QColor(st).lighter(140), 0.7 * self.bu)
        if self.pl > 0.02:
            self._soft(p, cx, cy, R * 0.8, QColor(st).lighter(130), 0.35 * self.pl)
        self._paint_dust(p, cx, cy, R, cols[1])
        # your voice (listening): shapes swell with loudness
        self._draw_particles(p, cx, cy, R * 0.8 * (1 + 0.12 * self.lv), min(2.4, max(1.0, self.d * 0.011)), st, bright=True, tint=cols[1])
        # invisible hit area so the whole area stays clickable
        p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, 1)); p.drawEllipse(QPointF(cx, cy), R, R)

    def _paint_dust(self, p, cx, cy, R, tint):
        """Thousands of faint particles: burst straight out from the centre dot into a soft living circle,
        and pull straight back in. No spin. Tinted by the colour behind them."""
        if self.dust_dir == 0:
            return
        np_, D = self._np, self.dust; now = time.time(); el = now - self.dust_t
        sm = lambda x: np_.clip(x, 0, 1) ** 2 * (3 - 2 * np_.clip(x, 0, 1))
        fade = 1.0
        if self.dust_dir > 0:          # out: a few leave first, the rest follow; fast start, gentle arrival
            x = np_.clip((el - D["vout"]) / 1.3, 0, 1); s = 1 - (1 - x) ** 2
            fade = min(1.0, max(0.0, (el + 0.1) / 0.45))
        else:                          # in: vacuum - a few first, then the rest; slow start, sucked in fast
            x = np_.clip((el - D["vin"]) / 0.7, 0, 1); s = 1 - x * x
            fade = 1.0 - min(1.0, max(0.0, (el - 1.85) / 0.45))
            if el > 2.35:
                self.dust_dir = 0; return
        if el < 0 and self.dust_dir > 0:
            return
        vo = 0.08 * self.lv * np_.sin(D["ang"] * 6 + now * 5.0) + 0.06 * self.lv if self.state == "listening" else 0.0
        isc = getattr(self, "idle_scale", 1.0) if self.state == "ready" else 1.0    # smaller ring while idle (config idle_ring_scale)
        self._isc = getattr(self, "_isc", isc); self._isc += (isc - self._isc) * 0.04
        rr = R * 0.86 * self._isc * (1 + D["off"] * getattr(self, "band", 1.0) + 0.025 * np_.sin(now * D["w1"] + D["p1"]) + vo) * s
        an = D["ang"] + 0.03 * np_.sin(now * D["w2"] + D["p2"])
        xs, ys = cx + rr * np_.cos(an) + R * D["jx"] * (1 - s), cy + rr * np_.sin(an) + R * D["jy"] * (1 - s)   # soft dot of dust
        # idle float (config idle_drift): while green/ready the circle stays round, but every grain of dust
        # floats on its own - a bit up, a bit down, sideways - each with its own slow random path
        if getattr(self, "idle_drift", False):
            on = 1.0 if self.state in ("ready", "listening", "hearing") else 0.0     # every circle floats
            self._drift = getattr(self, "_drift", 0.0); self._drift += (on - self._drift) * 0.03
            if self._drift > 0.001:
                if "fw" not in D:
                    rg2 = np_.random.default_rng(7); n_ = len(D["ang"])
                    D["fw"] = rg2.uniform(0.5, 1.4, (4, n_)); D["fp"] = rg2.uniform(0, 6.3, (4, n_))
                    D["fa"] = rg2.uniform(0.3, 1.0, n_)
                W, P, A = D["fw"] * getattr(self, "drift_speed", 1.0), D["fp"], D["fa"] * R * self._isc * getattr(self, "drift_amp", 0.12) * self._drift
                dx = A * (np_.sin(now * W[0] + P[0]) + 0.5 * np_.sin(now * W[1] * 1.9 + P[1]))
                dy = A * (np_.sin(now * W[2] + P[2]) + 0.5 * np_.sin(now * W[3] * 1.7 + P[3]))
                ux, uy = np_.cos(an), np_.sin(an)            # keep the band thin: mostly move along the ring, little in/out
                rad, tan = dx * ux + dy * uy, -dx * uy + dy * ux
                rad = rad * getattr(self, "drift_radial", 0.6)
                xs = xs + ux * rad - uy * tan; ys = ys + uy * rad + ux * tan
        # colour each part of the circle like the colour cloud nearest to it (blue above -> blue ring on top...)
        mt = 1.0 if (getattr(self, "mono", False) or (getattr(self, "ready_silver", False) and self.state == "ready")) else 0.0
        self._mono = getattr(self, "_mono", mt); self._mono += (mt - self._mono) * 0.022; mk = self._mono
        NS, wh = 32, 0.28
        rel = np_.arctan2(ys - cy, xs - cx); sec = ((rel + math.pi) / (2 * math.pi) * NS).astype(int) % NS
        pw = max(1.8, self.d * 0.02); p.setBrush(Qt.NoBrush)
        for k in range(NS):
            ang = -math.pi + (k + 0.5) * 2 * math.pi / NS
            px_, py_ = cx + R * 0.86 * math.cos(ang), cy + R * 0.86 * math.sin(ang)
            r_ = g_ = b_ = wsum = 0.0
            for (bx_, by_, br_, bc_, ba_) in getattr(self, "_clouds", []):
                w = ba_ * math.exp(-(math.hypot(px_ - bx_, py_ - by_) / max(1.0, br_ * 0.75)) ** 2)
                r_ += bc_.red() * w; g_ += bc_.green() * w; b_ += bc_.blue() * w; wsum += w
            bc = QColor(tint) if wsum < 1e-4 else QColor(int(r_ / wsum), int(g_ / wsum), int(b_ / wsum))
            h_, s_, v_ = bc.hsvHueF(), bc.hsvSaturationF(), bc.valueF()
            bc = QColor.fromHsvF(max(0.0, h_), min(1.0, 0.25 + s_ * 1.2), min(1.0, 0.3 + v_))    # keep the hue strong
            if mk > 0.01:                             # chrome/silver look (always with mono, or while waiting with ready_silver)
                sv = QColor.fromHsvF(0.58, 0.06, min(1.0, 0.55 + v_ * 0.45))
                bc = QColor(int(bc.red() + (sv.red() - bc.red()) * mk), int(bc.green() + (sv.green() - bc.green()) * mk),
                            int(bc.blue() + (sv.blue() - bc.blue()) * mk))
            col = QColor(int(bc.red() + (255 - bc.red()) * wh), int(bc.green() + (255 - bc.green()) * wh),
                         int(bc.blue() + (255 - bc.blue()) * wh))
            ms = sec == k
            for lv_, al in ((0, 0.22), (1, 0.36), (2, 0.52)):
                m = ms & (D["lvl"] == lv_)
                if not m.any():
                    continue
                c = QColor(col); c.setAlphaF(min(1.0, al * fade * getattr(self, "glow", 1.0))); pen = QPen(c, pw); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
                p.drawPoints([QPointF(x, y) for x, y in zip(xs[m].tolist(), ys[m].tolist())])

    def _paint_glass(self, p, cx, cy, R, ph, lv, breath, st):
        # soft halo outside the glass (state colour + a drifting second colour)
        self._blob(p, cx, cy, R + self.pad * 0.95, st, 0.22 + 0.10 * breath + 0.25 * lv)
        self._blob(p, cx + R * 0.15 * math.cos(ph), cy + R * 0.15 * math.sin(ph), R + self.pad * 0.7,
                   self._pal(ph * 0.5 + 2), 0.10 + 0.05 * breath)
        # glass body
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 255, 255, 16)); p.drawEllipse(QPointF(cx, cy), R, R)
        # glowing core: three colour blobs orbiting inside, clipped to the disc
        clip = QPainterPath(); clip.addEllipse(QPointF(cx, cy), R, R); p.setClipPath(clip)
        blobs = ((st, 0.0, 0.70, 0.75), (self._pal(ph * 0.35), 2.1, 0.62, 0.65), (self._pal(ph * 0.35 + 2), 4.2, 0.50, 0.55))
        for i, (col, off, size, a) in enumerate(blobs):
            # free, organic wandering: each blob mixes unrelated slow waves on x and y (no circular orbit)
            fx, fy = self.WANDER[i]
            bx = 0.55 * math.sin(ph * fx[0] + off) + 0.30 * math.sin(ph * fx[1] + off * 2.3) + 0.15 * math.sin(ph * fx[2] + 1.1)
            by = 0.55 * math.sin(ph * fy[0] + off * 1.7) + 0.30 * math.sin(ph * fy[1] + 0.4) + 0.15 * math.sin(ph * fy[2] + off)
            sz = size * (1 + 0.15 * math.sin(ph * (0.9 + 0.37 * i) + off)) * (1 + 0.25 * lv)
            self._blob(p, cx + bx * R * 0.42, cy + by * R * 0.42, R * sz, col, a + 0.2 * lv)
        self._draw_particles(p, cx, cy, R * 0.8, min(3.2, max(0.9, self.d * 0.013)), st)
        p.setClipping(False)
        # frosted highlight + thin rim + specular arc
        g = QRadialGradient(QPointF(cx - R * 0.35, cy - R * 0.45), R * 1.3)
        g.setColorAt(0, QColor(255, 255, 255, 55)); g.setColorAt(0.6, QColor(255, 255, 255, 10)); g.setColorAt(1, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(g)); p.drawEllipse(QPointF(cx, cy), R, R)
        p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255, 255, 255, 120), 1.3)); p.drawEllipse(QPointF(cx, cy), R, R)
        p.setPen(QPen(QColor(255, 255, 255, 150), 1.3))
        m = max(4.0, R * 0.1)
        p.drawArc(QRectF(cx - R + m, cy - R + m, 2 * (R - m), 2 * (R - m)), 100 * 16, 70 * 16)
        # invisible hit area so the whole disc is clickable
        p.setPen(Qt.NoPen); p.setBrush(QColor(0, 0, 0, 1)); p.drawEllipse(QPointF(cx, cy), R, R)

    def _paint_controls(self, p, cx, cy, R):
        if self.state == "speaking":
            # speed arrows: 1 each side at normal speed; extra stacked arrows show the level (x1..x4)
            s_ = max(4.5, self.d * 0.085); gap = s_ * 1.5
            lvl = self.speed_level; fl_side, fl_t = self.flash
            for sgn, side in ((-1, "left"), (1, "right")):
                n = 1 + max(0, lvl * sgn)
                lit = fl_side == side and time.time() - fl_t < 0.25
                base_x = cx + sgn * (R + self.pad * 0.45)
                p.setPen(Qt.NoPen); p.setBrush(QColor(255, 255, 255, 1))
                p.drawRoundedRect(QRectF(min(base_x, base_x + sgn * gap * 4) - s_ * 1.5, cy - s_ * 2, gap * 4 + s_ * 3, s_ * 4), 6, 6)
                for k in range(n):
                    x = base_x + sgn * gap * k
                    al = 255 if lit else (215 if k == 0 else 235)
                    col = QColor(255, 255, 255, al) if k == 0 else QColor(COLORS["speaking"]).lighter(130)
                    if lit:
                        col = QColor(255, 255, 255, 255)
                    path = QPainterPath(); path.moveTo(x + sgn * s_, cy); path.lineTo(x - sgn * s_ * 0.6, cy - s_); path.lineTo(x - sgn * s_ * 0.6, cy + s_); path.closeSubpath()
                    p.setBrush(col); p.drawPath(path)
            if False:   # speed number hidden (user 2026-12-03): stacked arrows show the level
                f = QFont("Segoe UI Semibold", max(7, int(self.d * 0.1))); p.setFont(f); p.setPen(QColor(255, 255, 255, 220))
                mult = {-3: "x0.7", -2: "x0.8", -1: "x0.9", 0: "x1", 1: "x1.15", 2: "x1.3", 3: "x1.5"}.get(lvl, "")
                p.drawText(QRectF(cx - R, cy + R + 2, 2 * R, self.pad - 2), Qt.AlignHCenter | Qt.AlignTop, mult)
            if self.paused:
                w, h = R * 0.14, R * 0.55
                p.setBrush(QColor(255, 255, 255, 230))
                p.drawRoundedRect(QRectF(cx - w * 1.8, cy - h / 2, w, h), 2, 2); p.drawRoundedRect(QRectF(cx + w * 0.8, cy - h / 2, w, h), 2, 2)

    def _draw_particles(self, p, cx, cy, sc, dot, st, colorful=False, bright=False, tint=None):
        if self.p_alpha > 0.02:
            # gentle 3D sway + slow vertical drift, perspective projection, far dots smaller/dimmer
            tt = time.time(); fl = 1.0 - getattr(self, 'flat', 0.0); th = getattr(self, 'rot', 0.0); tx = 0.3 * math.sin(tt * 0.31 + 1) * fl
            ct, s_t, cx2, sx2 = math.cos(th), math.sin(th), math.cos(tx), math.sin(tx)
            drift = 0.07 * math.sin(tt * 0.37)
            if bright and tint is not None:     # same soft tinted white as the waiting-circle dust
                pc = QColor(int(tint.red() + (255 - tint.red()) * 0.72), int(tint.green() + (255 - tint.green()) * 0.72),
                            int(tint.blue() + (255 - tint.blue()) * 0.72))
            else:
                pc = QColor(255, 252, 248) if bright else QColor(st).lighter(170)
            proj = []
            for i, q in enumerate(self.parts):
                x, y, z = q[0], q[1] + drift, q[2]
                x, z = x * ct + z * s_t, -x * s_t + z * ct
                y, z = y * cx2 - z * sx2, y * sx2 + z * cx2
                f = 1.0 / (1.0 + 0.45 * z)
                proj.append((z, cx + x * sc * f, cy + y * sc * f, f, i))
            proj.sort(reverse=True)
            if bright and proj:      # never leave the colour zone
                m = max(math.hypot(x - cx, y - cy) for _, x, y, _, _ in proj); lim = sc * 1.12
                if m > lim:
                    k = lim / m; proj = [(z, cx + (x - cx) * k, cy + (y - cy) * k, f, i) for z, x, y, f, i in proj]
            p.setPen(Qt.NoPen)
            wk = self._workers() if self.hel and self._wstyle() == "particles" else []
            share = min(0.45, 0.14 * len(wk))       # user 2026-12-06 option 3: each worker colours its own share of the dots
            for z, x, y, f, i in proj:
                c = QColor(pc) if not colorful else QColor(self._pal(i / self.NP * 4 + tt * 0.08)).lighter(118)
                al = self.p_alpha * (0.35 + 0.65 * min(1.0, f)) * (0.7 + 0.3 * ((i * 37) % 10) / 10) * (0.55 if bright else 1.0)
                dd = dot
                if wk and ((i * 37) % 100) / 100 < share:
                    _, h, wc = wk[i % len(wk)]; m = h["a"]
                    c = QColor(int(c.red() + (wc.red() - c.red()) * m), int(c.green() + (wc.green() - c.green()) * m),
                               int(c.blue() + (wc.blue() - c.blue()) * m))
                    al = al + (min(1.0, self.p_alpha) - al) * m; dd = dot * (1 + 0.5 * m)
                c.setAlphaF(max(0.0, min(1.0, al)))
                p.setBrush(c); p.drawEllipse(QPointF(x, y), dd * f, dd * f)

    def wheelEvent(self, e):
        steps = e.angleDelta().y() / 120.0
        if not steps:
            return
        c = self.geometry().center()
        self._set_d(max(24, min(320, self.d * (1.1 ** steps))))
        self.move(c.x() - self.width() // 2, c.y() - self.height() // 2)
        self.resized.emit(self.d); self.moved.emit(self.x(), self.y())

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._press = e.globalPosition().toPoint()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton and not getattr(self, "pinned", False):
            self.move(e.globalPosition().toPoint() - self._drag); self.dragged.emit()

    def mouseReleaseEvent(self, e):
        if self._press is not None and (e.globalPosition().toPoint() - self._press).manhattanLength() < 5:
            dx = e.position().x() - self.width() / 2
            if abs(dx) <= self.d / 2 and self.state == "speaking" and self._top_zone(e):
                pass   # upper part while speaking = double-click zone for the panel, single click does nothing
            else:
                self.clicked.emit("center" if abs(dx) <= self.d / 2 else ("right" if dx > 0 else "left"))
        elif self._drag is not None:
            self.moved.emit(self.x(), self.y())
        self._drag = None; self._press = None

    def _top_zone(self, e):
        dy = e.position().y() - self.height() / 2
        return dy < -self.d * 0.15

    def mouseDoubleClickEvent(self, e):
        # fast repeated clicks on the arrows (or anything while speaking) are clicks, not "show text"
        dx = e.position().x() - self.width() / 2
        if abs(dx) > self.d / 2:
            self.clicked.emit("right" if dx > 0 else "left")
        elif self.state == "speaking" and not self._top_zone(e):
            self.clicked.emit("center")
        else:
            self.doubleClicked.emit()


class _EdgeStrip(QWidget):
    """One click-through strip along a screen edge; painted by its Dim owner."""
    def __init__(self, owner, side):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.owner, self.side = owner, side

    def paintEvent(self, e):
        self.owner.paint_strip(self)


class Dim:
    """Coloured glow all around the screen edges, always on while the app is open.
    Calm, slowly flowing waves when ready / thinking / speaking; ripples with the user's voice while listening.
    (Name kept for compatibility; it no longer darkens the screen.)"""
    ALPHA = {"ready": 0.30, "listening": 0.55, "thinking": 0.48, "speaking": 0.48, "hearing": 0.48}
    LAYERS = 8

    def __init__(self, geo):
        self.geo = geo
        self.base = max(16, int(geo.width() * 0.014))           # average glow depth (px)
        self.T = int(self.base * 3.2)                           # strip thickness = max depth
        W, H, T = geo.width(), geo.height(), self.T
        x0, y0 = geo.x(), geo.y()
        self.strips = []
        for side, rect in (("top", (x0, y0, W, T)), ("bottom", (x0, y0 + H - T, W, T)),
                           ("left", (x0, y0, T, H)), ("right", (x0 + W - T, y0, T, H))):
            s = _EdgeStrip(self, side); s.setGeometry(*rect); self.strips.append(s)
        self.state, self.level, self.vis = "closed", 0.0, 0.0
        self._v0, self._vt0, self._vt = 0.0, time.time(), 0.0
        self.alpha, self.color = 0.0, QColor(COLORS["ready"])
        self.target_color = QColor(self.color); self.energy = 0.0
        self.t0 = time.time(); self.shown = False
        t = QTimer(); t.timeout.connect(self._step); t.start(33); self._t = t

    def set_state(self, st):
        self.state = st
        if st in COLORS:
            self.target_color = QColor(COLORS[st])
            if not self.shown:
                self.alpha = self.ALPHA.get(st, 0.4); self.color = QColor(COLORS[st]); self.vis = 0.0
                for s in self.strips:
                    s.show(); click_through(s)
                self.shown = True

    def fade(self, on):  # backwards-compatible
        self.set_state("listening" if on else "closed")

    def set_recording(self, on):
        """Screen recording running: pulsing red glow all around the screen (hidden from the video itself)."""
        self.recording = bool(on)
        if on and not self.shown:
            for s in self.strips:
                s.show(); click_through(s)
            self.shown = True
        try:
            import ctypes
            for s in self.strips:   # WDA_EXCLUDEFROMCAPTURE while recording, normal afterwards
                ctypes.windll.user32.SetWindowDisplayAffinity(int(s.winId()), 0x11 if on else 0)
        except Exception:
            pass

    def _step(self):
        now = time.time()
        rec = getattr(self, "recording", False)
        vt = 0.0 if (self.state == "closed" and not rec) else 1.0
        if vt != self._vt:
            self._v0, self._vt0, self._vt = self.vis, now, vt
        dur = 0.35 if vt else 0.6
        f = min(1.0, (now - self._vt0) / dur); ease = f * f * (3 - 2 * f)
        self.vis = self._v0 + (vt - self._v0) * ease
        self._t.setInterval(16 if f < 1 else 33)
        if self.state != "closed" and not rec:
            ta = self.ALPHA.get(self.state, 0.4)
            if self.state == "ready" and getattr(getattr(self, "ring", None), "ready_silver", False):
                ta = 0.0                               # silver & waiting: no glow around the screen
            self.alpha += (ta - self.alpha) * 0.06
        rg_ = getattr(self, "ring", None)
        if rec:
            self.alpha = 0.42 + 0.22 * math.sin((now - self.t0) * 3.0)      # slow red heartbeat
            self.color = QColor(255, 36, 54)
        elif rg_ is not None and getattr(rg_, "_cc", None) and getattr(rg_, "naked", False):
            c_ = rg_._cc; self.color = QColor(int(c_[0]), int(c_[1]), int(c_[2]))     # exactly the circle's colour, same moment
        else:
            c, t = self.color, self.target_color
            self.color = QColor(int(c.red() + (t.red() - c.red()) * 0.12), int(c.green() + (t.green() - c.green()) * 0.12),
                                int(c.blue() + (t.blue() - c.blue()) * 0.12))
        lv = self.level if self.state == "listening" else 0.0
        self.energy += (lv - self.energy) * (0.5 if lv > self.energy else 0.12)
        if vt == 0 and f >= 1 and self.shown:
            for s in self.strips:
                s.hide()
            self.shown = False; return
        if self.shown:
            if self.alpha < 0.005 and self.vis >= 0.999:   # invisible (silver waiting): clear once, then stop repainting
                if not getattr(self, "_blank", False):
                    self._blank = True
                    for s in self.strips:
                        s.update()
                return
            self._blank = False
            op = max(0.0, min(1.0, self.vis))
            for s in self.strips:
                if getattr(s, "_op", None) != op:
                    s.setWindowOpacity(op); s._op = op
                s.update()

    def _depth(self, g, t):
        """Glow depth at perimeter position g (px) and time t."""
        b = self.base
        d = b * (1 + 0.30 * math.sin(g / 170 + t * 0.7) + 0.18 * math.sin(g / 83 - t * 1.1))
        e = self.energy
        if e > 0.01:
            d += b * e * (1.1 + 0.6 * math.sin(g / 45 + t * 7) + 0.4 * math.sin(g / 23 - t * 11))
        return max(2.0, min(self.T - 1, d))

    def paint_strip(self, w):
        if self.alpha < 0.005:
            return
        from PySide6.QtGui import QTransform
        p = QPainter(w); p.setRenderHint(QPainter.Antialiasing)
        W, H, T = self.geo.width(), self.geo.height(), self.T
        side = w.side
        if side in ("top", "bottom"):
            L = W
        else:
            L = H
        # map (s along edge, d into screen) -> strip pixels
        tr = {"top": QTransform(1, 0, 0, 1, 0, 0), "bottom": QTransform(1, 0, 0, -1, 0, T),
              "left": QTransform(0, 1, 1, 0, 0, 0), "right": QTransform(0, 1, -1, 0, T, 0)}[side]
        off = {"top": 0, "right": W, "bottom": W + H, "left": 2 * W + H}[side]
        p.setTransform(tr)
        t = time.time() - self.t0
        step = 16
        n = int(L / step) + 2
        depths = [self._depth(off + i * step, t) for i in range(n)]
        p.setPen(Qt.NoPen)
        a_layer = self.alpha / self.LAYERS * 1.6
        for j in range(self.LAYERS, 0, -1):
            f = j / self.LAYERS
            path = QPainterPath(); path.moveTo(0, 0)
            for i in range(n):
                path.lineTo(i * step, depths[i] * f)
            path.lineTo((n - 1) * step, 0); path.closeSubpath()
            c = QColor(self.color); c.setAlphaF(min(1.0, a_layer))
            p.setBrush(c); p.drawPath(path)


class Pointer(QWidget):
    """Full-screen click-through overlay: soft glowing rounded outline hugging each area (no circles/labels/bars).
    marks: {x, y, w, h} = area, or {x, y[, r]} = single point -> small tight outline."""
    def __init__(self, geo):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setGeometry(geo); self.marks, self.until, self.t0 = [], 0, 0
        t = QTimer(self); t.timeout.connect(self._tick); t.start(33)

    def show_marks(self, marks, seconds=12):
        self.marks, self.t0, self.until = marks, time.time(), time.time() + seconds
        self.show(); click_through(self); self.update()

    def _tick(self):
        if self.marks and time.time() > self.until:
            self.marks = []; self.hide()
        elif self.marks:
            self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        now = time.time()
        fade = min(1.0, (now - self.t0) / 0.45) * min(1.0, max(0.0, (self.until - now) / 0.6))
        k = 0.5 + 0.5 * math.sin((now - self.t0) * 2.2)
        col = QColor("#ffa63a")
        for m in self.marks:
            if "w" in m and "h" in m:
                x, y, w, h = m["x"], m["y"], m["w"], m["h"]
            else:
                r = m.get("r", 14); x, y, w, h = m["x"] - r, m["y"] - r, 2 * r, 2 * r
            pad = 5 + 1.5 * k
            rr = min(12.0, 0.5 * min(w, h) + pad)
            path = QPainterPath(); path.addRoundedRect(QRectF(x - pad, y - pad, w + 2 * pad, h + 2 * pad), rr, rr)
            p.setBrush(Qt.NoBrush)
            for width, a in ((16, 0.06), (10, 0.10), (6, 0.18)):
                c = QColor(col); c.setAlphaF(a * fade * (0.7 + 0.3 * k)); p.setPen(QPen(c, width)); p.drawPath(path)
            fill = QColor(col); fill.setAlphaF(0.07 * fade); p.fillPath(path, fill)
            c = QColor(255, 214, 160); c.setAlphaF(0.95 * fade); p.setPen(QPen(c, 1.6)); p.drawPath(path)


if __name__ == "__main__":
    import sys
    app = QApplication(sys.argv)
    cm = px_per_cm(app)
    geo = app.primaryScreen().geometry()
    ring = Ring(int(1.5 * cm), max(2, int(0.2 * cm)))
    ring.move(int(geo.right() - 2.5 * cm - ring.width() / 2), int(geo.bottom() - 2.5 * cm - ring.height() / 2))
    ring.show()
    dim = Dim(geo); ptr = Pointer(geo)
    states = ["ready", "listening", "thinking", "speaking"]
    i = [0]
    def cycle():
        s = states[i[0] % 4]; ring.set_state(s); dim.set_state(s); i[0] += 1
    t = QTimer(); t.timeout.connect(cycle); t.start(2500); cycle()
    QTimer.singleShot(1000, lambda: ptr.show_marks([{"x": 400, "y": 300, "label": "Click here: EQ Eight"}], 8))
    QTimer.singleShot(int(sys.argv[1]) * 1000 if len(sys.argv) > 1 else 12000, app.quit)
    print("cm px", round(cm, 1), "ring", ring.geometry())
    app.exec()






class FullSwarm(QWidget):
    """Full-screen particle shapes, numpy-vectorised: thousands of tiny coloured dots, slow fluid morphing."""
    DUR = 12.0
    SHOW = ["wyvern", "tiger", "hare", "rooster", "snake", "horse", "goat", "monkey2", "boar", "rat", "dog", "buffalo", "dragon2"]   # zodiac creatures drawn from real pictures
    ANIM = {  # living motion per creature: blinking/reshaping eyes, opening jaw, swaying crest, flicking tongue
        "tiger":   {"eyes": [(-0.27, -0.2), (0.27, -0.2)], "jaw": 0.33},
        "rooster": {"eyes": [(-0.04, -0.23)], "crest": -0.45, "jaw": 0.0, "jawx": (0.25, 1.0)},
        "goat":    {"eyes": [(-0.36, -0.14)], "jaw": 0.25},
        "snake":   {"eyes": [(-0.71, -0.04)], "tongue": ((-0.9, 0.05), (-1.0, 0.0))},
        "buffalo": {"eyes": [(-0.57, -0.5), (0.68, -0.46)], "jaw": 0.45},
        "boar":    {"jaw": 0.35},
        "dog":     {"jaw": 0.25, "crest": -0.5},
        "wyvern":  {"flap": 0.1, "crest": -0.55, "wave": 0.02},
        "dragon2": {"wave": 0.045, "crest": -0.6},
        "hare":    {"eyes": [(0.21, 0.04)], "crest": -0.35},
        "horse":   {"eyes": [(-0.11, -0.21)], "jaw": 0.55, "crest": -0.7},
        "monkey2": {"eyes": [(-0.08, -0.64), (0.02, -0.64)], "jaw": -0.5, "jawx": (-0.2, 0.15), "wave": 0.015},
        "rat":     {"eyes": [(0.71, -0.04)], "crest": -0.2, "wave": 0.012},
    }

    def _creature_fn(self, name):
        P = self.creatures[name]
        return lambda i, t: self._deform(P[i:i + 1], t, name)[0].tolist()

    def _deform(self, P, t, name):
        """Vectorised living motion applied to (n,2) points -> (n,3)."""
        np = self.np; a = self.ANIM.get(name, {}); x, y = P[:, 0].astype(float).copy(), P[:, 1].astype(float).copy()
        x0, y0 = x.copy(), y.copy()
        b = 1 + 0.015 * math.sin(t * 0.9); x *= b; y *= b
        blink = max(0.0, math.sin(t * 0.75 + 1.0)) ** 40                     # quick blink every ~8 s
        squint = 0.25 * (0.5 + 0.5 * math.sin(t * 0.33))                     # eyes slowly narrow and widen
        for ex, ey in a.get("eyes", []):
            d = np.hypot(x0 - ex, y0 - ey); m = np.clip(1 - d / 0.14, 0, 1)
            y -= (y0 - ey) * m * (0.9 * blink + squint) * b
            x += (x0 - ex) * m * 0.12 * math.sin(t * 1.3)                    # eye shape breathes sideways
        if a.get("jaw") is not None:
            jy = a["jaw"]; lo, hi = a.get("jawx", (-1.0, 1.0)); open_ = max(0.0, math.sin(t * 0.55)) ** 3
            m = (y0 > jy) & (x0 > lo) & (x0 < hi)
            y[m] += (y0[m] - jy) * 0.28 * open_ + 0.04 * open_
        if a.get("crest") is not None:
            m = np.clip((a["crest"] - y0) / 0.4, 0, 1); x += m * 0.035 * np.sin(t * 1.7 + y0 * 4)
        if a.get("flap") is not None:                                         # wings beat slowly
            m = np.clip((x0 - a["flap"]) / 0.6, 0, 1); y += m * 0.09 * math.sin(t * 2.0); x -= m * 0.03 * (1 + math.sin(t * 2.0))
        if a.get("wave"):                                                       # serpentine body undulation
            x += a["wave"] * np.sin(y0 * 7 - t * 1.6); y += a["wave"] * 0.5 * np.sin(x0 * 6 - t * 1.3)
        z = 0.05 * np.sin(x0 * 3 + t * 0.7) + 0.03 * np.cos(y0 * 4 - t * 0.5)
        return np.stack([x, y, z], 1)

    def __init__(self, parent, n=None):
        import numpy as np, os
        _sf = os.path.join(os.path.dirname(os.path.abspath(__file__)), "creatures", "stipple.npz")
        if n is None:
            n = 7000 if os.path.exists(_sf) else 2600
        super().__init__(parent); self.np, self.n = np, n
        self.f = Ring(60, np=n)                       # used only as a shape factory, never shown
        rnd = np.random.default_rng(3); self.rnd = rnd
        v = rnd.normal(size=(n, 3)); v /= np.linalg.norm(v, axis=1)[:, None]; v *= (rnd.random((n, 1)) ** (1 / 3)) * 0.9
        self.home, self.P, self.V = v, v.copy(), np.zeros((n, 3))
        self.prev, self.delay, self.T0 = v.copy(), np.zeros(n), v
        self.idx = np.arange(n); self.hue = self.idx / n * 4.0
        self.fn, self.g_t, self.g_i, self.state, self.level, self.alpha = None, time.time(), -1, "ready", 0.0, 0.0
        import os
        f = os.path.join(os.path.dirname(os.path.abspath(__file__)), "creatures", "lines.npz")
        self.creatures = dict(np.load(f)) if os.path.exists(f) else {}
        self.hatches = {k[:-7]: v for k, v in self.creatures.items() if k.endswith("__hatch")}
        self.inten, self.stip_on = None, False
        if os.path.exists(_sf) and n == 7000:                 # light painting: creatures as thousands of light points
            st = dict(np.load(_sf)); self.creatures = {k: v[:, :2] for k, v in st.items()}; self.inten = {k: v[:, 2] for k, v in st.items()}
        self.cnames = [c for c in self.SHOW if c in self.creatures]; self.cur = None
        self.tk = 0; self.T = v
        self.timer = QTimer(self); self.timer.timeout.connect(self._tick); self.timer.start(20)

    def set_state(self, s):
        self.state = s

    def _targets(self, el):
        fn = self.fn
        return self.np.array([fn(i, el) for i in range(self.n)], dtype=float)

    def _tick(self):
        if not self.isVisible():
            return
        np, now = self.np, time.time()
        if self.fn is None or now - self.g_t > self.DUR:
            if self.cnames:
                self.g_i = (self.g_i + 1) % len(self.cnames); self.cur = self.cnames[self.g_i]; self.fn = self._creature_fn(self.cur)
                self.base = self.creatures[self.cur]
            else:
                self.g_i = (self.g_i + 1) % len(Ring.SHAPE_NAMES); self.fn = self.f._next_shape(self.g_i); self.cur = None
            self.g_t = now
            self.V[:, 0] += np.where(self.rnd.random(self.n) < 0.5, self.rnd.normal(0.03, 0.01, self.n), 0.0)   # some stream off to the right
            self.prev = self.P.copy(); self.T0 = self._deform(self.base, 0.0, self.cur) if self.cur else self._targets(0.0); self.T = self.T0
            self.delay = 0.2 + 2.6 * (self.T0[:, 1] + 1) / 2 + self.rnd.random(self.n) * 0.8
        el = now - self.g_t; self.tk += 1
        if self.cur:
            self.T = self._deform(self.base, el, self.cur)
        elif self.tk % 2 == 0:
            self.T = self._targets(el)
        started = (el >= self.delay)[:, None]; settled = (el > self.delay + 2.5)[:, None]
        tgt = np.where(started, self.T, self.prev)
        k = np.where(settled, 0.022, 0.0075)
        P, i = self.P, self.idx
        sw = np.where(settled, 0.0004, 0.0016) * (0.7 + self.level)
        swirl = np.stack([np.sin(P[:, 1] * 3.1 + now * 0.9), np.cos(P[:, 0] * 2.7 + now * 0.8),
                          np.sin(P[:, 0] * 2.3 - now * 0.6)], axis=1)      # coherent flow -> smooth lines
        self.V = (self.V + (tgt - P) * k + swirl * sw) * 0.9
        self.P = P + self.V
        lim = (self.width() / 2) / max(1.0, self.height() * 0.62) + 0.15          # leave on the right -> come back on the left
        out = self.P[:, 0] > lim
        if out.any():
            self.P[out, 0] -= 2 * lim
        out = self.P[:, 0] < -lim
        if out.any():
            self.P[out, 0] += 2 * lim
        self.alpha += (1.0 - self.alpha) * 0.03
        self.update()

    MOODS = [(150, 22, 48), (22, 110, 62), (24, 66, 140), (96, 28, 124), (160, 92, 16), (12, 104, 112)]   # wine, forest, deep blue, plum, amber, teal

    def _mood(self, now):
        L = self.MOODS; x = (now / 16.0) % len(L); a, b = L[int(x)], L[(int(x) + 1) % len(L)]; f = x - int(x)
        f = f * f * (3 - 2 * f)
        return QColor(*[int(a[k] + (b[k] - a[k]) * f) for k in range(3)])

    def paintEvent(self, e):
        """Connected glowing lines with soft trails; deep colours that blend slowly, occasional bright splashes."""
        from PySide6.QtGui import QImage
        from PySide6.QtCore import QLineF
        np = self.np; W, H, now = self.width(), self.height(), time.time()
        buf = getattr(self, "_buf", None)
        if buf is None or buf.width() != W or buf.height() != H:
            buf = self._buf = QImage(W, H, QImage.Format_ARGB32_Premultiplied); buf.fill(QColor(0, 0, 0))
        p = QPainter(buf); p.fillRect(0, 0, W, H, QColor(0, 0, 0, 110 if getattr(self, 'stip_on', False) else 48))          # fade old frame -> soft trails
        p.setRenderHint(QPainter.Antialiasing)
        th, tx = 0.35 * math.sin(now * 0.1), 0.18 * math.sin(now * 0.11)      # gentle sway, the creature stays readable
        x, y, z = self.P[:, 0], self.P[:, 1], self.P[:, 2]
        x, z = x * math.cos(th) + z * math.sin(th), -x * math.sin(th) + z * math.cos(th)
        y, z = y * math.cos(tx) - z * math.sin(tx), y * math.sin(tx) + z * math.cos(tx)
        zoom = (0.44 if self.cur else 0.62) + 0.05 * math.sin(now * 0.09)                                   # slow breathing zoom: pulls you in
        f = 1.0 / (1.0 + 0.5 * z); sc = H * zoom
        X, Y = W / 2 + x * sc * f, H / 2 + y * sc * f
        n = self.n; dx, dy = X[1:] - X[:-1], Y[1:] - Y[:-1]
        ok = (dx * dx + dy * dy) < (H * 0.06) ** 2
        self.stip_on = self.inten is not None and self.cur in self.inten
        if self.stip_on:
            ok = np.zeros_like(ok)                                   # only join true neighbours
        near = ((z[1:] + z[:-1]) < 0)
        idx = self.idx[:-1]
        mood = self._mood(now); acc = QColor.fromHsvF((now * 0.02) % 1.0, 0.7, 1.0)
        ph = (now % 13.0) / 3.0                                                    # soft colour wave sweeping along the shape
        wave = np.clip(1.0 - np.abs(idx / n - (ph - 0.15)) / 0.15, 0.0, 1.0) if ph < 1.3 else np.zeros(len(idx))
        lvl = np.minimum(3, (wave * 4).astype(int))
        for L in range(4):
            mix = L / 3.0 * 0.85
            base = QColor(int(mood.red() + (acc.red() - mood.red()) * mix), int(mood.green() + (acc.green() - mood.green()) * mix),
                          int(mood.blue() + (acc.blue() - mood.blue()) * mix))
            for d, w, al in ((False, 1.0, 0.7), (True, 1.5, 0.95)):
                sel = ok & (near == d) & (lvl == L)
                if not sel.any():
                    continue
                c = QColor(base.lighter(170) if d else base.lighter(125)); c.setAlphaF(min(1.0, self.alpha * al))
                pen = QPen(c, w); pen.setCapStyle(Qt.FlatCap); p.setPen(pen)
                ii = np.nonzero(sel)[0]
                p.drawLines([QLineF(a, b, c2, d2) for a, b, c2, d2 in zip(X[ii].tolist(), Y[ii].tolist(), X[ii + 1].tolist(), Y[ii + 1].tolist())])
        if self.stip_on:
            from PySide6.QtGui import QPolygonF
            from PySide6.QtCore import QPointF as QP
            I = self.inten[self.cur]; lvl = np.minimum(3, (I * 3.99).astype(int)); nr = (z < 0)
            for L in range(4):
                for d in (False, True):
                    m = (lvl == L) & (nr == d)
                    if not m.any():
                        continue
                    c = QColor(mood.lighter(170 + 60 * L + (30 if d else 0))); c.setAlphaF(min(1.0, self.alpha * (0.55 + 0.15 * L)))
                    pen = QPen(c, 1.9 if d else 1.5); pen.setCapStyle(Qt.RoundCap); p.setPen(pen)
                    p.drawPoints(QPolygonF([QP(a, b) for a, b in zip(X[m].tolist(), Y[m].tolist())]))
        el2 = now - self.g_t
        if self.cur and el2 > 2.0:
            k = min(1.0, (el2 - 2.0) / 2.5) * self.alpha
            rng = np.random.default_rng(int(now / 0.12))                         # "boiling" pencil: strokes re-jitter ~8x/s
            def proj(px, py, pz=None):
                pz = np.zeros_like(px) if pz is None else pz
                X1, Z1 = px * math.cos(th) + pz * math.sin(th), -px * math.sin(th) + pz * math.cos(th)
                Y1, Z1 = py * math.cos(tx) - Z1 * math.sin(tx), py * math.sin(tx) + Z1 * math.cos(tx)
                F = 1.0 / (1.0 + 0.5 * Z1); return W / 2 + X1 * sc * F, H / 2 + Y1 * sc * F
            # extra sketchy pencil passes along the contours
            sel = np.nonzero(ok)[0]; pc = QColor(mood.lighter(150))
            for jit, al in ((1.3, 0.28), (2.4, 0.16)):
                c = QColor(pc); c.setAlphaF(al * k); pen = QPen(c, 0.8); p.setPen(pen)
                o = rng.normal(0, jit, (4, len(sel)))
                p.drawLines([QLineF(a1, b1, c1, d1) for a1, b1, c1, d1 in zip((X[sel] + o[0]).tolist(), (Y[sel] + o[1]).tolist(),
                                                                              (X[sel + 1] + o[2]).tolist(), (Y[sel + 1] + o[3]).tolist())])
            # pencil shading: many little hatch strokes that move with the creature
            Hh = None if self.stip_on else self.hatches.get(self.cur)
            if Hh is not None:
                D = self._deform(Hh[:, :2], el2, self.cur); hx, hy = proj(D[:, 0], D[:, 1], D[:, 2])
                ang = Hh[:, 2] + rng.normal(0, 0.08, len(Hh)); ln = H * 0.012 * Hh[:, 3]
                dx, dy = np.cos(ang) * ln, np.sin(ang) * ln
                c = QColor(mood.lighter(170)); c.setAlphaF(0.42 * k); p.setPen(QPen(c, 0.9))
                p.drawLines([QLineF(a1, b1, c1, d1) for a1, b1, c1, d1 in zip((hx - dx).tolist(), (hy - dy).tolist(), (hx + dx).tolist(), (hy + dy).tolist())])
            # snake: forked tongue flicks out, quivers, and comes back in
            tg = self.ANIM.get(self.cur, {}).get("tongue")
            if tg:
                ph = (el2 % 3.2) / 3.2; out = max(0.0, math.sin(min(1.0, ph / 0.45) * math.pi)) if ph < 0.45 else 0.0
                if out > 0.02:
                    (ox, oy), (dxx, dyy) = tg; L = 0.32 * out; s = np.linspace(0, 1, 14)
                    tx_ = ox + dxx * L * s; ty_ = oy + dyy * L * s + 0.025 * np.sin(s * 9 + now * 25) * s
                    fx, fy = tx_[-1], ty_[-1]; fork = 0.07 * out
                    xs = np.concatenate([tx_, [fx + dxx * fork, np.nan, fx, fx + dxx * fork * 0.9]])
                    ys = np.concatenate([ty_, [fy - fork * 0.6, np.nan, fy, fy + fork * 0.6]])
                    sx, sy = proj(np.nan_to_num(xs), np.nan_to_num(ys))
                    c = QColor(200, 30, 45); c.setAlphaF(0.95 * self.alpha); p.setPen(QPen(c, 1.6))
                    pts = list(zip(sx.tolist(), sy.tolist())); bad = set(np.nonzero(np.isnan(xs))[0].tolist())
                    p.drawLines([QLineF(*pts[i], *pts[i + 1]) for i in range(len(pts) - 1) if i not in bad and i + 1 not in bad])
        p.end()
        q = QPainter(self); q.drawImage(0, 0, buf)


# ======================================================================================================================
# Shared button look (user 2026-12-05): EVERY button/tool uses this - smoky glass like the chat panel, subtle light rim,
# silver glyphs, Borg-orange accents (no purple). Hover: grows ~8% and brightens together (140 ms ease, reversed on leave).
# The growth is painted (scale inside the widget's fixed slot), so the layout never moves.
#   GlassButton(tip, fn, size)          - QPushButton subclass; override paint_glyph(p, c, s, col) for the icon,
#                                         or pass text="Label" for a pill-shaped text button (width from the text).
#   HoverAnim(widget)                   - just the 0..1 hover value (.h) for custom-painted widgets; .to(1/0) animates.
#   paint_glass_disc(p, c, r, h, on, pulse) / paint_glass_pill(p, rect, h, on) - the shared painting.
#   glyph_color(h, on, pulse)           - silver -> bright on hover, orange when on / pulsing.
# ======================================================================================================================
GLASS_GROW, GLASS_MS = 0.08, 340   # user 12-10 15:41: everything progressive, never a pop (was 140)
SILVER = QColor(222, 226, 234)
ORANGE = QColor(255, 159, 67)
_HR = [0]


def hires(on):
    """1 ms Windows timer resolution only while a hover animation runs (Windows ref-counts timeBeginPeriod)."""
    try:
        if on:
            if _HR[0] == 0:
                ctypes.windll.winmm.timeBeginPeriod(1)
            _HR[0] += 1
        elif _HR[0] > 0:
            _HR[0] -= 1
            if _HR[0] == 0:
                ctypes.windll.winmm.timeEndPeriod(1)
    except Exception:
        pass


class HoverAnim(QObject):
    """Smooth 0..1 hover value for a widget (OutCubic in, InOutCubic out, ~140 ms). Calls widget.update() per frame;
    the 1 ms timer resolution is held only while it moves. Optional on_change(h) callback."""
    def __init__(self, widget, ms=GLASS_MS, on_change=None):
        super().__init__(widget)
        from PySide6.QtCore import QVariantAnimation, QEasingCurve
        self.w, self.h, self.ms, self.cb, self._hr = widget, 0.0, ms, on_change, False
        a = self._a = QVariantAnimation(self); a.setEasingCurve(QEasingCurve.InOutSine)   # gentle start + gentle landing
        a.valueChanged.connect(self._val); a.finished.connect(self._fin)

    def to(self, tgt):
        tgt = float(tgt); a = self._a
        if a.state() == a.State.Running:
            if a.endValue() == tgt:
                return
            a.stop()
        if abs(self.h - tgt) < 0.001:
            return
        if not self.w.isVisible():
            self._val(tgt); return
        a.setDuration(max(60, int(self.ms * (1.4 if tgt < self.h else 1.0) * abs(tgt - self.h))))   # fade-out a bit slower
        a.setStartValue(self.h); a.setEndValue(tgt)
        if not self._hr:
            self._hr = True; hires(True)
        a.start()

    def reset(self):
        self._a.stop(); self._val(0.0); self._fin()

    def _val(self, v):
        self.h = float(v); self.w.update()
        if self.cb:
            self.cb(self.h)

    def _fin(self):
        if self._hr:
            self._hr = False; hires(False)


SB_CSS = ("QScrollBar:vertical{width:12px;background:transparent;margin:4px 1px 4px 1px}"
          "QScrollBar::handle:vertical{background:transparent;border:none;min-height:30px;margin:0px}"
          "QScrollBar::handle:vertical:hover,QScrollBar::handle:vertical:pressed{background:transparent;border:none}"
          "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px}"
          "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent}")
SB_FADE_MS = 650     # slow, soft glow-up on the handle (user 12-10 15:48)


def scrollbar_css(h=0.0):
    """Kept for callers: the handle itself is now painted by _SbFade (sub-pixel smooth, user 12-10 15:52)."""
    return SB_CSS


class _SbFade(QObject):
    """Paints the scrollbar handle itself with float geometry so the hover glow grows continuously at frame rate
    (stylesheet margins are whole pixels -> visible steps). Lights ONLY while the cursor is on the handle; stays lit
    while dragged. Glow sits around the edges of the handle; growth is subtle."""
    def __init__(self, sb):
        super().__init__(sb); self.sb, self.on, self.down = sb, False, False
        self.hov = HoverAnim(sb, ms=SB_FADE_MS)                 # calls sb.update() each frame
        sb.setStyleSheet(SB_CSS); sb.setMouseTracking(True); sb.installEventFilter(self)
        sb.valueChanged.connect(lambda _v: self._check())

    def _handle_rect(self):
        from PySide6.QtWidgets import QStyleOptionSlider, QStyle
        opt = QStyleOptionSlider(); self.sb.initStyleOption(opt)
        return self.sb.style().subControlRect(QStyle.CC_ScrollBar, opt, QStyle.SC_ScrollBarSlider, self.sb)

    def _check(self, pos=None):
        from PySide6.QtGui import QCursor
        if pos is None:
            pos = self.sb.mapFromGlobal(QCursor.pos())
        self.on = self.sb.underMouse() and self._handle_rect().adjusted(-3, 0, 3, 0).contains(pos)
        self.hov.to(1.0 if (self.on or self.down) else 0.0)

    def _paint(self):
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QPainter, QColor, QPen, QLinearGradient
        r = self._handle_rect()
        if r.isEmpty() or self.sb.maximum() <= self.sb.minimum():
            return
        h = self.hov.h; e = h * h * (3 - 2 * h)                 # smoothstep: no visible start/end kink
        w = 6.0 + 1.6 * e                                       # 6px -> ~7.6px, float = no steps
        cx = r.center().x() + 0.5
        hr = QRectF(cx - w / 2, r.top() + 0.5, w, r.height() - 1.0)
        rad = w / 2
        p = QPainter(self.sb); p.setRenderHint(QPainter.Antialiasing)
        for i in range(3, 0, -1):                               # soft orange halo around the edges, fades in with h
            a = int(46 * e / i)
            if a:
                p.setPen(QPen(QColor(255, 170, 90, a), i * 1.4)); p.setBrush(Qt.NoBrush)
                p.drawRoundedRect(hr.adjusted(-i * 0.5, -i * 0.5, i * 0.5, i * 0.5), rad + i * 0.5, rad + i * 0.5)
        L = lambda x, y: x + (y - x) * e
        g = QLinearGradient(hr.left(), 0, hr.right(), 0)
        g.setColorAt(0, QColor(255, int(L(200, 208)), int(L(150, 158)), int(255 * L(0.42, 0.60))))
        g.setColorAt(1, QColor(255, 159, 67, int(255 * L(0.26, 0.40))))
        p.setBrush(g); p.setPen(QPen(QColor(255, int(L(215, 232)), int(L(170, 198)), int(255 * L(0.45, 0.80))), 1.0))
        p.drawRoundedRect(hr, rad, rad); p.end()

    def eventFilter(self, o, e):
        from PySide6.QtCore import QEvent
        t = e.type()
        if t == QEvent.Paint:
            self._paint(); return True
        if t in (QEvent.MouseMove, QEvent.HoverMove, QEvent.Enter):
            self._check(e.position().toPoint() if hasattr(e, "position") else None)
        elif t == QEvent.Leave:
            self.on = False; self.hov.to(1.0 if self.down else 0.0)
        elif t == QEvent.MouseButtonPress:
            self.down = self._handle_rect().contains(e.position().toPoint()); self._check()
        elif t == QEvent.MouseButtonRelease:
            self.down = False; self._check()
        return False


def smooth_scrollbar(sb):
    """Give a QScrollBar the progressive hover fade (idempotent)."""
    if not getattr(sb, "_fade", None):
        sb._fade = _SbFade(sb)
    return sb


def glyph_color(h=0.0, on=False, pulse=0.0):
    """Silver glyph that brightens towards white on hover; orange (brighter on hover) when on / pulsing."""
    k = max(0.65 if on else 0.0, pulse)
    if k > 0.3:
        b = 1.0 + 0.25 * h
        return QColor(min(255, int(255 * b)), min(255, int(170 * b)), min(255, int(90 * b)))
    c = QColor(int(SILVER.red() + (255 - SILVER.red()) * h), int(SILVER.green() + (255 - SILVER.green()) * h),
               int(SILVER.blue() + (255 - SILVER.blue()) * h))
    return c


def _glass_fill(p, path, rect, h, on=0.0, a=1.0):
    from PySide6.QtGui import QLinearGradient, QRadialGradient, QPen
    # smoky glass body (same recipe as the chat panel: dark tint + top sheen + light rim from the top-left)
    p.fillPath(path, QColor(10, 10, 16, int((120 + 10 * h) * a)))
    p.fillPath(path, QColor(255, 255, 255, int((10 + 22 * h) * a)))
    sh = QLinearGradient(0, rect.top(), 0, rect.top() + rect.height() * 0.55)
    sh.setColorAt(0, QColor(255, 255, 255, int((30 + 26 * h) * a))); sh.setColorAt(1, QColor(255, 255, 255, 0)); p.fillPath(path, sh)
    if on > 0.01:
        hz = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.6)
        hz.setColorAt(0, QColor(255, 159, 67, int(120 * on * a))); hz.setColorAt(1, QColor(255, 120, 40, int(18 * on * a)))
        p.fillPath(path, hz)
    rim = QLinearGradient(rect.topLeft(), rect.bottomRight()); b = 1.0 + 0.5 * h
    rim.setColorAt(0, QColor(255, 255, 255, int(min(255, 150 * b) * a))); rim.setColorAt(0.4, QColor(255, 255, 255, int(40 * b * a)))
    rim.setColorAt(0.7, QColor(255, 255, 255, int(26 * b * a))); rim.setColorAt(1, QColor(255, 255, 255, int(80 * b * a)))
    if on > 0.01:
        rim.setColorAt(1, QColor(255, 159, 67, int(min(255, (80 + 110 * on) * b) * a)))
    p.setBrush(Qt.NoBrush); p.setPen(QPen(rim, 1.2)); p.drawPath(path)


def _style():
    try:
        import json
        return json.load(open(Path(__file__).with_name("config.json"), encoding="utf-8")).get("button_style", "shard")
    except Exception:
        return "shard"
BUTTON_STYLE = _style()      # user 2026-12-05: Cyberpunk 'shard' aesthetic - angled cut corners, thin orange edges
if BUTTON_STYLE == "naked":  # user 2026-12-05 12:37: no zone/mat behind buttons; hover = light follows the cursor + pops out
    GLASS_GROW = 0.16


def _naked_glow(p, rect, h, on=0.0, a=1.0):
    """No body, no visible edge (user 2026-12-05 12:48): a soft round light that always fades out INSIDE the widget,
    centred near the cursor. The button itself just gets bigger and brighter."""
    from PySide6.QtGui import QRadialGradient, QCursor
    from PySide6.QtWidgets import QWidget as _W
    h = 0.0                     # user 12:58: hover never lights a zone - the widget itself grows + glows
    k = max(h, on * 0.6) * a
    if k <= 0.01:
        return
    c = rect.center(); w = p.device(); lim = None
    inv, ok = p.transform().inverted()
    if isinstance(w, _W) and ok:
        if h > 0.01:
            q = inv.map(QPointF(w.mapFromGlobal(QCursor.pos())))
            m = min(rect.width(), rect.height()) * 0.12
            c = QPointF(min(rect.right() - m, max(rect.left() + m, q.x())) if rect.width() > 2 * m else c.x(),
                        min(rect.bottom() - m, max(rect.top() + m, q.y())) if rect.height() > 2 * m else c.y())
        d = inv.mapRect(QRectF(w.rect()))
        lim = min(c.x() - d.left(), d.right() - c.x(), c.y() - d.top(), d.bottom() - c.y())
    rad = max(rect.width(), rect.height()) * 0.6
    if lim is not None:
        rad = min(rad, lim - 1.0)        # the light ends before the widget edge -> no square/rectangle ever shows
    if rad < 3:
        return
    g = QRadialGradient(c, rad)
    col = QColor(255, 175, 100) if on > 0.01 and h < 0.5 else QColor(255, 236, 214)
    g.setColorAt(0, QColor(col.red(), col.green(), col.blue(), int(80 * k)))
    g.setColorAt(0.45, QColor(col.red(), col.green(), col.blue(), int(28 * k)))
    g.setColorAt(1, QColor(col.red(), col.green(), col.blue(), 0))
    p.save(); p.setPen(Qt.NoPen); p.setBrush(g); p.drawEllipse(c, rad, rad); p.restore()


def _shard_path(rect, cut):
    p = QPainterPath(); r = rect
    p.moveTo(r.left() + cut, r.top()); p.lineTo(r.right(), r.top()); p.lineTo(r.right(), r.bottom() - cut)
    p.lineTo(r.right() - cut, r.bottom()); p.lineTo(r.left(), r.bottom()); p.lineTo(r.left(), r.top() + cut); p.closeSubpath()
    return p


def _shard_fill(p, path, rect, h, on=0.0, a=1.0):
    from PySide6.QtGui import QLinearGradient, QRadialGradient, QPen
    g = QLinearGradient(rect.topLeft(), rect.bottomRight())
    g.setColorAt(0, QColor(255, 159, 67, int((14 + 34 * h) * a))); g.setColorAt(1, QColor(14, 16, 24, int((150 + 30 * h) * a)))
    p.fillPath(path, g)
    if on > 0.01:
        hz = QRadialGradient(rect.center(), max(rect.width(), rect.height()) * 0.6)
        hz.setColorAt(0, QColor(255, 159, 67, int(110 * on * a))); hz.setColorAt(1, QColor(255, 120, 40, int(14 * on * a)))
        p.fillPath(path, hz)
    p.setBrush(Qt.NoBrush); p.setPen(QPen(QColor(255, 159, 67, int(min(255, 70 + 150 * h + 90 * on) * a)), 1.1)); p.drawPath(path)


def paint_glass_disc(p, c, r, h=0.0, on=0.0, pulse=0.0, a=1.0):
    """Button body centred at c, half-size r (already hover-scaled by the caller if wanted): shard or round glass."""
    if BUTTON_STYLE == "naked":
        _naked_glow(p, QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), h, max(on, pulse), a); return
    if BUTTON_STYLE == "shard":
        rr = QRectF(c.x() - r * 0.92, c.y() - r * 0.92, r * 1.84, r * 1.84)
        _shard_fill(p, _shard_path(rr, r * 0.42), rr, h, max(on, pulse), a); return
    path = QPainterPath(); path.addEllipse(c, r, r)
    _glass_fill(p, path, QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), h, max(on, pulse), a)


def paint_glass_pill(p, rect, h=0.0, on=0.0, a=1.0, radius=None):
    """Pill / rounded-rect smoky-glass body (text buttons, size switch, file cards)."""
    rect = QRectF(rect)
    if BUTTON_STYLE == "naked":
        _naked_glow(p, rect, h, on, a); return
    if BUTTON_STYLE == "shard":
        _shard_fill(p, _shard_path(rect, min(rect.height() * 0.32, 9.0)), rect, h, on, a); return
    rad = rect.height() / 2 if radius is None else radius
    path = QPainterPath(); path.addRoundedRect(rect, rad, rad)
    _glass_fill(p, path, rect, h, on, a)


PROX_RANGE = 80.0      # px: from this distance the widget starts to react, full at the edge / inside


class _Prox(QObject):
    """One shared poller: for each registered widget, .prox (0..1) = how close the cursor is (smoothed), then update().
    Polls every 33 ms when idle, 16 ms while something is moving; nothing to do -> no repaints."""
    def __init__(self):
        super().__init__()
        import weakref
        from PySide6.QtCore import QTimer
        self.ws = weakref.WeakSet(); self.last = None
        self.t = QTimer(self); self.t.timeout.connect(self.tick); self.t.start(33)

    def add(self, w):
        w.prox = 0.0; self.ws.add(w)

    def tick(self):
        from PySide6.QtGui import QCursor
        cp = QCursor.pos(); moving = False
        for w in list(self.ws):
            try:
                if not w.isVisible():
                    if w.prox:
                        w.prox = 0.0
                    continue
                tl = w.mapToGlobal(w.rect().topLeft()); br = w.mapToGlobal(w.rect().bottomRight())
                dx = max(tl.x() - cp.x(), 0, cp.x() - br.x()); dy = max(tl.y() - cp.y(), 0, cp.y() - br.y())
                d = (dx * dx + dy * dy) ** 0.5
                tgt = max(0.0, 1.0 - d / PROX_RANGE) ** 1.6       # gentle far away, stronger close by
                v = w.prox + (tgt - w.prox) * 0.22
                if abs(tgt - v) < 0.004:
                    v = tgt
                if v != w.prox or (v > 0 and cp != self.last):
                    w.prox = v; w.update(); moving = True
                    cb = getattr(w, "on_prox", None)
                    if cb:
                        cb(v)
            except RuntimeError:
                pass
        self.last = cp
        want = 16 if moving else 33
        if self.t.interval() != want:
            self.t.setInterval(want)


_PROX = []


def prox_register(w):
    if not _PROX:
        _PROX.append(_Prox())
    _PROX[0].add(w)


def paint_glyph_glow(paint_fn, p, c, s, k):
    """The icon itself glows (no zone): soft warm copies of the glyph around it, stronger as k -> 1."""
    if k <= 0.02:
        return
    import math as _m
    col = QColor(255, 214, 170, int(38 * k))
    rr = 1.6 * s * (0.6 + 0.4 * k)
    for i in range(8):
        a = i * _m.pi / 4
        p.save(); p.translate(_m.cos(a) * rr, _m.sin(a) * rr); paint_fn(p, c, s, col); p.restore()


class GlassButton(QPushButton):
    """THE shared button: smoky glass disc (or pill with text=...), silver glyph, orange accents, hover grow+brighten.
    on = lit (checkable state / mode); pulse = 0..1 extra orange glow (e.g. the </> button while Borg works).
    Checkable buttons light up automatically while checked. Subclasses draw their icon in paint_glyph()."""
    def __init__(self, tip="", fn=None, size=34, text=None, parent=None, font_pt=9.0):
        super().__init__(parent)
        self.on, self.pulse, self.label = False, 0.0, text
        self.hov = HoverAnim(self)
        self.setToolTip(tip); self.setCursor(Qt.PointingHandCursor); self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("QPushButton{background:transparent;border:none}")
        self.setMouseTracking(True)
        if BUTTON_STYLE == "naked":
            prox_register(self)           # grows gradually as the cursor comes closer
        if text is not None:
            self.set_font_pt(font_pt)
        else:
            self.setFixedSize(size, size)
        if fn is not None:
            self.clicked.connect(fn)

    def set_font_pt(self, pt):
        from PySide6.QtGui import QFont
        f = QFont("Segoe UI"); f.setPointSizeF(pt); self.setFont(f)
        fm = self.fontMetrics(); hh = fm.height() + 10
        self.setFixedSize(int((fm.horizontalAdvance(self.label or "") + 22) * (1 + GLASS_GROW)), int(hh * (1 + GLASS_GROW)) + 1)

    def setText(self, t):          # text buttons keep their label in .label (we paint it ourselves)
        if self.label is not None:
            self.label = t; self.set_font_pt(self.font().pointSizeF()); self.update()
        else:
            super().setText(t)

    def enterEvent(self, e):
        self.hov.to(1.0); super().enterEvent(e)

    def leaveEvent(self, e):
        self.hov.to(0.0); super().leaveEvent(e)

    def mouseMoveEvent(self, e):
        if BUTTON_STYLE == "naked" and self.hov.h > 0.01:
            self.update()
        super().mouseMoveEvent(e)

    def hideEvent(self, e):
        self.hov.reset(); super().hideEvent(e)

    @property
    def _h(self):
        return self.hov.h

    def lit(self):
        return bool(self.on or (self.isCheckable() and self.isChecked() and getattr(self, "lit_when_checked", True)))

    def paint_glyph(self, p, c, s, col):
        """Override: draw the icon centred at c, s = scale (1.0 = 34 px button)."""

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        h = max(self.hov.h, getattr(self, "prox", 0.0)) if BUTTON_STYLE == "naked" else self.hov.h
        g = 1.0 + GLASS_GROW * h; on = 0.65 if self.lit() else 0.0
        if self.isDown():
            g *= 0.97
        W, H = self.width(), self.height(); c = QPointF(W / 2, H / 2)
        if self.label is not None:          # pill text button
            bw, bh = W / (1 + GLASS_GROW) - 1, H / (1 + GLASS_GROW) - 1
            r = QRectF(c.x() - bw * g / 2, c.y() - bh * g / 2, bw * g, bh * g)
            paint_glass_pill(p, r, h, max(on, self.pulse))
            f = self.font(); f.setPointSizeF(f.pointSizeF() * g); p.setFont(f)
            if BUTTON_STYLE == "naked" and h > 0.02:
                import math as _m
                for i in range(8):
                    a_ = i * _m.pi / 4; p.setPen(QColor(255, 214, 170, int(38 * h)))
                    p.drawText(r.translated(_m.cos(a_) * 1.4, _m.sin(a_) * 1.4), Qt.AlignCenter, self.label)
            p.setPen(glyph_color(h, self.lit(), self.pulse)); p.drawText(r, Qt.AlignCenter, self.label)
        else:
            r = (min(W, H) / 2 - 1.0) / (1 + GLASS_GROW) * g
            paint_glass_disc(p, c, r, h, on, self.pulse)
            sc = (min(W, H) / 34.0) * g
            if BUTTON_STYLE == "naked":
                paint_glyph_glow(self.paint_glyph, p, c, sc, h)
            self.paint_glyph(p, c, sc, glyph_color(h, self.lit(), self.pulse))
        p.end()


# ---------- wind open/close effect (user 2026-12-05 14:02, demo approved 14:14; demo_wind.py) ----------
class WindFx(QWidget):
    """The sphere's particles get blown across the screen on curved, swirling paths, build the chat's outline,
    then the glass appears (open); the chat breaks into particles that blow back into the sphere (close).
    Click-through overlay; numpy, batched drawing; 1 ms timer only while playing. Calling play() again while it runs
    reverses from where the particles are. Callbacks: glass(a), ring(a), swap() (close, once the glass is gone), done()."""
    N_RIM, N_BAR, N_FILL = 180, 44, 100
    GATHER_END = 1.12      # same length as the vanish

    def __init__(self):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_ShowWithoutActivating)
        import numpy as np
        self.np = np; self.rng = np.random.default_rng(11); self.N = self.N_RIM + self.N_BAR + self.N_FILL
        self.running, self.opening, self.cb = False, True, {}
        self.kind = np.array([0] * self.N_RIM + [1] * self.N_BAR + [2] * self.N_FILL)
        self.col = np.where(self.rng.random(self.N) < 0.68, 0, self.rng.integers(1, 5, self.N))
        t0 = [QColor(236, 240, 248)] + [QColor(c) for c in ("#e0115f", "#00c2d1", "#2f6bff", "#a23bff")]
        self.tints = [t0[0]] + [QColor(int(c.red() + (255 - c.red()) * 0.55), int(c.green() + (255 - c.green()) * 0.55),
                                       int(c.blue() + (255 - c.blue()) * 0.55)) for c in t0[1:]]
        self.curlw = []
        for lam, wt_ in ((520, 1.0), (300, 0.6), (170, 0.35)):
            an = self.rng.uniform(0, 2 * math.pi); k = 2 * math.pi / lam
            self.curlw.append((k * math.cos(an), k * math.sin(an), self.rng.uniform(1.6, 3.0), self.rng.uniform(0, 6.3), wt_ / k))
        self.tm = QTimer(self); self.tm.setTimerType(Qt.PreciseTimer); self.tm.setInterval(16); self.tm.timeout.connect(self._tick)
        self.frames = []

    # -- points --
    def _ring_pts(self, c, r):
        np = self.np; a = self.rng.uniform(0, 2 * math.pi, self.N); rr = r * 0.86 * (1 + self.rng.normal(0, 0.045, self.N))
        return np.column_stack([c.x() + rr * np.cos(a), c.y() + rr * np.sin(a)])

    def _panel_pts(self, rect):
        np = self.np; R = QRectF(rect)
        bar = QRectF(R.left() + 14, R.bottom() - 14 - 38, R.width() - 28, 38)
        def along(rc, rad, n):
            pth = QPainterPath(); pth.addRoundedRect(rc, rad, rad); off = self.rng.uniform(0, 1.0 / n); out = []
            for k in range(n):
                q = pth.pointAtPercent((off + k / n) % 1.0); out.append((q.x(), q.y()))
            return out
        pts = along(R.adjusted(1, 1, -1, -1), 16, self.N_RIM) + along(bar, 19, self.N_BAR)
        fill = np.column_stack([self.rng.uniform(R.left() + 18, R.right() - 18, self.N_FILL),
                                self.rng.uniform(R.top() + 18, max(R.top() + 19, bar.top() - 8), self.N_FILL)])
        return np.vstack([np.array(pts), fill])

    def _curl(self, x, y, t):
        np = self.np; vx = np.zeros_like(x); vy = np.zeros_like(x)
        for kx, ky, w, ph, a in self.curlw:
            c = np.cos(kx * x + ky * y + w * t + ph) * a; vx += ky * c; vy -= kx * c
        return vx, vy

    def _scatter(self, S):
        """Vanish (user 12-07): every particle blows outward from the shape's centre and fades into nothing."""
        np, rng = self.np, self.rng; c = S.mean(0); v = S - c
        u = v / np.maximum(np.linalg.norm(v, axis=1), 1e-6)[:, None] + rng.normal(0, 0.35, S.shape)
        u = u / np.maximum(np.linalg.norm(u, axis=1), 1e-6)[:, None]
        return S + u * rng.uniform(140, 340, len(S))[:, None]

    def _flight(self, S, T, reverse, keep=False):
        np, rng, N = self.np, self.rng, self.N
        rot = lambda v, th: np.column_stack([v[:, 0] * np.cos(th) - v[:, 1] * np.sin(th), v[:, 0] * np.sin(th) + v[:, 1] * np.cos(th)])
        d = T.mean(0) - S.mean(0); d = d / max(1e-6, float(np.linalg.norm(d))); perp = np.array([-d[1], d[0]])
        if keep:         # vanish: each particle flies straight out from where it is
            self.kind_f, self.col_f = self.kind, self.col
        elif reverse:      # particles are already in the air: each keeps its identity, gets a new target
            si = np.argsort(S @ perp); ti = np.argsort(T @ perp); T2 = np.empty_like(T); T2[si] = T[ti]; T = T2
        else:
            si, ti = np.argsort(S @ perp), np.argsort(T @ perp); j = ti.copy()
            for k in range(0, N - 6, 3):
                a, b = k + rng.integers(0, 6), k + rng.integers(0, 6); j[a], j[b] = j[b], j[a]
            S = S[si]; T = T[j]; self.kind_f, self.col_f = self.kind[j], self.col[j]
        L = np.linalg.norm(T - S, axis=1)[:, None]; dv = (T - S) / np.maximum(L, 1e-6)
        th = 0.62 + rng.normal(0, 0.16, N)
        f = dict(S=S, T=T)
        f["P1"] = S + rot(dv, th) * L * rng.uniform(0.38, 0.55, N)[:, None] + perp * rng.normal(0, 0.05, N)[:, None] * L
        f["P2"] = T - rot(dv, -th * 0.7) * L * rng.uniform(0.25, 0.38, N)[:, None]
        front = S @ d; front = (front - front.min()) / max(1e-6, float(np.ptp(front)))
        if keep:
            f["dl"] = rng.uniform(0, 0.12, N); f["D"] = rng.uniform(0.7, 0.95, N)
        elif reverse:
            f["dl"] = 0.1 * (1 - front) + rng.uniform(0, 0.05, N); f["D"] = rng.uniform(0.62, 0.78, N)
        elif self.opening:
            f["dl"] = 0.04 + 0.30 * (1 - front) + rng.uniform(0, 0.07, N); f["D"] = rng.uniform(0.72, 0.88, N)
        else:
            f["dl"] = 0.12 + 0.30 * (1 - front) + rng.uniform(0, 0.07, N); f["D"] = rng.uniform(0.68, 0.82, N)
        f["amp"] = rng.uniform(0.6, 1.3, N) * min(85.0, 0.09 * float(np.median(L)))
        f["fw"], f["fp"] = rng.uniform(5, 9, N), rng.uniform(0, 6.3, N)
        return f

    def _pos(self, t):
        np, f = self.np, self.fl
        x = np.clip((t - f["dl"]) / f["D"], 0, 1); u = x ** 3 * (x * (6 * x - 15) + 10)
        a, b = (1 - u)[:, None], u[:, None]
        B = a ** 3 * f["S"] + 3 * a * a * b * f["P1"] + 3 * a * b * b * f["P2"] + b ** 3 * f["T"]
        env = np.clip(np.sin(np.pi * u), 0.0, 1.0) ** 1.2 * f["amp"]      # sin can dip a hair below 0 -> NaN particles
        vx, vy = self._curl(B[:, 0], B[:, 1], t); fl = 0.12 * np.sin(f["fw"] * t + f["fp"])
        B[:, 0] += env * (vx + fl); B[:, 1] += env * (vy - fl)
        return B, x

    # -- public --
    def play(self, opening, ring_c, ring_r, rect, glass=None, ring=None, swap=None, done=None, dot=1.8, glow=1.0, vanish=False, gather=False):
        """ring_c (QPoint/QPointF global), ring_r (px), rect (QRect global, the chat).
        gather=True (user 12-07): the vanish played backwards - dust drifts in from all around and forms the sphere."""
        scr = QApplication.screenAt(QPointF(ring_c).toPoint()) or QApplication.primaryScreen()
        g = scr.geometry(); self.og = QPointF(g.topLeft())
        rc = QPointF(ring_c) - self.og; rr = QRectF(rect).translated(-self.og) if rect is not None else None
        if gather and self.running:
            self.tm.stop(); hires(False); self.running = False
        reverse = self.running
        self.vanish = bool(vanish and not opening and not reverse)
        self.gather = bool(gather)
        if self.gather:
            self.opening, self.cb, self.dot, self.glow = True, dict(ring=ring, glass=glass, done=done), dot, glow
            self.g0, self.r0, self.rev, self.swapped = 0.0, 0.0, False, True
            T = self._panel_pts(rr) if rr is not None else self._ring_pts(rc, ring_r); S = self._scatter(T)      # rect: the chat's outline
            f = self._flight(T, S, False, keep=True)      # the vanish flight (ring -> outward) ...
            f["S"], f["T"], f["P1"], f["P2"] = f["T"], f["S"], f["P2"], f["P1"]      # ... run backwards (smootherstep is symmetric)
            f["dl"] = self.GATHER_END - f["dl"] - f["D"]
            self.fl = f; self.ga, self.ra = 0.0, 0.0
            if self.geometry() != g:
                self.setGeometry(g)
            self.t0 = time.perf_counter(); self.running = True
            if not self.isVisible():
                self.show(); click_through(self)
            self.raise_(); hires(True); self.tm.start(); self._tick()
            return
        if reverse:      # keep what is on screen: particles + current glass / sphere opacity
            B, _ = self._pos(self._t()); g0, r0 = self.ga, self.ra; self.tm.stop(); hires(False)
        else:
            g0, r0 = (0.0, 1.0) if opening else (1.0, 0.0)
        self.opening, self.cb, self.dot, self.glow = opening, dict(glass=glass, ring=ring, swap=swap, done=done), dot, glow
        if self.vanish:
            g0, r0 = (1.0 if rr is not None else 0.0), 1.0
        self.g0, self.r0, self.rev, self.swapped = g0, r0, reverse, self.vanish
        if self.vanish:
            S = self._panel_pts(rr) if rr is not None else self._ring_pts(rc, ring_r); T = self._scatter(S)
        elif opening:
            S = B if reverse else self._ring_pts(rc, ring_r); T = self._panel_pts(rr)
        else:
            S = B if reverse else self._panel_pts(rr); T = self._ring_pts(rc, ring_r)
        if self.vanish:
            self.fl = self._flight(S, T, False, keep=True)
        elif reverse:
            self.fl = self._flight(S, T, True)
        else:
            self.fl = self._flight(S, T, False)
        self.ga, self.ra = g0, r0
        if self.geometry() != g:
            self.setGeometry(g)
        self.t0 = time.perf_counter(); self.running = True
        if not self.isVisible():
            self.show(); click_through(self)
        self.raise_(); hires(True); self.tm.start(); self._tick()

    def stop(self):
        if self.running:
            self.running = False; self.tm.stop(); hires(False)
        self.hide()

    def _t(self):
        return time.perf_counter() - self.t0

    def _tick(self):
        np = self.np; t = self._t(); sm = lambda x: 0.0 if x <= 0 else 1.0 if x >= 1 else x * x * (3 - 2 * x)
        bl = 1 - sm(t / 0.25)          # blend from the values at (re)start
        if getattr(self, "gather", False):      # vanish reversed: the sphere fades in as the dust lands
            E = self.GATHER_END; self.ra = sm((t - (E - 0.25)) / 0.25); self.ga = sm((t - (E - 0.3)) / 0.3)
            self.cb.get("ring") and self.cb["ring"](self.ra)
            self.cb.get("glass") and self.cb["glass"](self.ga)
            self.update()
            if t >= E + 0.05:
                self.running = False; self.gather = False; self.tm.stop(); hires(False); self.hide()
                self.cb.get("ring") and self.cb["ring"](1.0)
                self.cb.get("glass") and self.cb["glass"](1.0)
                self.cb.get("done") and self.cb["done"]()
            return
        if getattr(self, "vanish", False):
            gf, rf, end = 1 - sm(t / 0.3), 1 - sm(t / 0.25), 1.12
        elif self.opening:
            if self.rev:
                gf, rf = sm((t - 0.62) / 0.3), 0.0
            else:
                gf, rf = sm((t - 0.92) / 0.33), 1 - sm(t / 0.35)
            end = (0.95 if self.rev else 1.30)
        else:
            gf = 1 - sm(t / 0.28)
            rf = sm((t - (0.62 if self.rev else 0.92)) / 0.33) if t > 0.3 else (0.0 if self.rev else 1 - sm(t / 0.28))
            end = (0.98 if self.rev else 1.30)
            if t >= 0.3 and not self.swapped:
                self.swapped = True; self.cb.get("swap") and self.cb["swap"]()
        self.ga = max(0.0, min(1.0, gf + (self.g0 - self._gf0()) * bl))
        self.ra = max(0.0, min(1.0, rf + (self.r0 - self._rf0()) * bl))
        self.cb.get("glass") and self.cb["glass"](self.ga)
        self.cb.get("ring") and self.cb["ring"](self.ra)
        self.update()
        if t >= end + 0.05:
            self.running = False; self.tm.stop(); hires(False); self.hide()
            self.cb.get("done") and self.cb["done"]()

    def _gf0(self):      # glass curve value at t=0 for the current phase
        return 0.0 if self.opening else 1.0

    def _rf0(self):
        if self.opening:
            return 0.0 if self.rev else 1.0
        return 0.0 if self.rev else 1.0

    def paintEvent(self, e):
        if not self.running:
            return
        self.frames.append(time.perf_counter()); del self.frames[:-600]
        np, f, t = self.np, self.fl, self._t()
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        B, x = self._pos(t); Bp, _ = self._pos(max(0.0, t - 0.026))
        kind = self.kind_f
        if getattr(self, "gather", False):
            tv = self.GATHER_END - t      # vanish alpha, time-reversed
            a = sm_np(np, tv / 0.15) * (1 - sm_np(np, (tv - 0.3) / 0.75)) * np.ones(self.N)
        elif self.opening:
            g0 = 0.62 if self.rev else 0.92
            a = (np.ones(self.N) if self.rev else sm_np(np, t / 0.12) * np.ones(self.N))
            a = a * (1 - np.where(kind == 2, sm_np(np, (t - g0) / 0.22), sm_np(np, (t - g0 - 0.1) / 0.26)))
        elif getattr(self, "vanish", False):
            a = sm_np(np, t / 0.15) * (1 - sm_np(np, (t - 0.3) / 0.75)) * np.ones(self.N)
        else:
            a0 = np.ones(self.N) if self.rev else sm_np(np, t / 0.2) * np.ones(self.N)
            a = a0 * (1 - sm_np(np, (t - (0.7 if self.rev else 1.0)) / 0.28))
        land = np.where(x >= 1, np.exp(-np.maximum(0, t - (f["dl"] + f["D"])) / 0.12), 0.0)
        a = np.clip(a * (0.55 + 0.35 * np.sin(np.pi * x) + 0.4 * land) * self.glow * 0.62, 0, 1)
        ALV = 6; lv = np.minimum(ALV - 1, (a * ALV).astype(int))
        o = self.og; xs, ys = (B[:, 0]).tolist(), (B[:, 1]).tolist(); xp, yp = Bp[:, 0].tolist(), Bp[:, 1].tolist()
        from PySide6.QtCore import QLineF
        buckets = {}
        cols = self.col_f
        for i in range(self.N):
            if a[i] >= 0.02:
                buckets.setdefault((int(cols[i]), int(lv[i])), []).append(QLineF(xp[i], yp[i], xs[i] + 0.01, ys[i]))
        for (ci, l), lines in buckets.items():
            al = (l + 0.5) / ALV; c = QColor(self.tints[ci])
            c.setAlphaF(min(1.0, al * 0.09)); pen = QPen(c, self.dot * 3.0); pen.setCapStyle(Qt.RoundCap); p.setPen(pen); p.drawLines(lines)
            c.setAlphaF(min(1.0, al)); pen = QPen(c, self.dot * 0.9); pen.setCapStyle(Qt.RoundCap); p.setPen(pen); p.drawLines(lines)


def sm_np(np, x):
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)
