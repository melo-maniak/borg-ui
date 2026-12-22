r"""Wind demo (Helper 2, 2026-12-05): the sphere's particles get blown across the screen, build the chat's outline,
then the glass chat materialises where they settled. Closing = the chat breaks into particles that blow back into the sphere.
Usage: .venv\Scripts\python.exe demo_wind.py [seconds=20] [--shots] [--noveil]
  --shots : save frames of the first cycle to context\demo_wind_*.png     --noveil : no dark veil behind the demo
Nothing in the real app is changed; stop it only by its own command line (demo_wind.py)."""
import sys, json, math, time
from pathlib import Path
HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import numpy as np
from PySide6.QtWidgets import QApplication, QWidget, QLabel
from PySide6.QtCore import Qt, QTimer, QPointF, QRectF, QLineF, QRect, QPoint
from PySide6.QtGui import QPainter, QColor, QPen, QPainterPath, QLinearGradient, QFont, QPixmap, QRegion
import glass_ui

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
SECS = float(ARGS[0]) if ARGS else 20.0
SHOTS = "--shots" in sys.argv
VEIL = "--noveil" not in sys.argv
OPEN_S, CLOSE_S = 1.30, 1.30          # each way
HOLD_CHAT, HOLD_SPHERE, FIRST_HOLD = 1.6, 1.5, 2.0


def cfg():
    try:
        return json.load(open(HERE / "config.json", encoding="utf-8-sig"))
    except Exception:
        return {}


def sm(x):                       # smoothstep on arrays or floats
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3 - 2 * x)


app = QApplication(sys.argv)
geo = app.primaryScreen().geometry()
C = cfg()
cm = glass_ui.px_per_cm(app, C.get("screen_width_cm") or 30)

# ---- the real sphere (same class + look as the app) at the real spot ----
ring = glass_ui.Ring(int(C.get("ring_cm", 1.5) * cm), max(2, int(0.2 * cm)))
if C.get("ring_x") is None or C.get("ring_pinned", True):
    rx = int(geo.right() - 2.5 * cm - ring.width() / 2); ry = int(geo.bottom() - 2.5 * cm - ring.height() / 2)
else:
    rx, ry = int(C["ring_x"]), int(C["ring_y"])
ring.move(rx, ry)
RC = np.array([rx + ring.width() / 2.0, ry + ring.height() / 2.0]); RR = ring.d / 2.0

# ---- the small chat rect, same rule as CoachApp._panel_rect ----
pw_, ph_ = int(C.get("qt_panel_w", 440)), int(C.get("qt_panel_h", 300))
half = int(ring.d / 2)
px = max(8, min(geo.right() - pw_ - 8, int(RC[0]) + half + 12 - pw_)); py = max(8, min(geo.bottom() - ph_ - 8, int(RC[1]) + half + 10 - ph_))
if C.get("panel_pos"):
    pp = C["panel_pos"]; px = max(geo.left(), min(geo.right() - pw_, int(pp[0]))); py = max(geo.top(), min(geo.bottom() - ph_, int(pp[1])))
PANEL = QRectF(px, py, pw_, ph_)
BAR = QRectF(px + 14, py + ph_ - 14 - 38, pw_ - 28, 38)        # mock chat bar (pill) at the bottom

# ---- particle look: same as the sphere's dust (silver-white, faint colour tints, round dots) ----
DOT = max(1.8, ring.d * 0.02)
GLOW = float(C.get("ring_glow", 1.0))
TINTS = [QColor(236, 240, 248)] + [QColor(c) for c in ("#e0115f", "#00c2d1", "#2f6bff", "#a23bff")]
TINTS = [TINTS[0]] + [QColor(int(c.red() + (255 - c.red()) * 0.55), int(c.green() + (255 - c.green()) * 0.55),
                             int(c.blue() + (255 - c.blue()) * 0.55)) for c in TINTS[1:]]
ALV = 6                                            # alpha levels (batched drawing: few pens per frame)

rng = np.random.default_rng(11)
N_RIM, N_BAR, N_FILL = 180, 44, 100
N = N_RIM + N_BAR + N_FILL


def path_pts(rect, rad, n):
    pth = QPainterPath(); pth.addRoundedRect(rect, rad, rad)
    off = rng.uniform(0, 1.0 / n)
    return [(pth.pointAtPercent((off + k / n) % 1.0).x(), pth.pointAtPercent((off + k / n) % 1.0).y()) for k in range(n)]


def panel_points():
    pts = path_pts(PANEL.adjusted(1, 1, -1, -1), 16, N_RIM) + path_pts(BAR, 19, N_BAR)
    fill = np.column_stack([rng.uniform(PANEL.left() + 18, PANEL.right() - 18, N_FILL),
                            rng.uniform(PANEL.top() + 18, BAR.top() - 8, N_FILL)])
    return np.vstack([np.array(pts), fill])


def ring_points():
    a = rng.uniform(0, 2 * math.pi, N); r = RR * 0.86 * (1 + rng.normal(0, 0.045, N))
    return np.column_stack([RC[0] + r * np.cos(a), RC[1] + r * np.sin(a)])


KIND = np.array([0] * N_RIM + [1] * N_BAR + [2] * N_FILL)        # 0 rim, 1 chat bar, 2 fill
COL = np.where(rng.random(N) < 0.68, 0, rng.integers(1, len(TINTS), N))

# curl noise: a few big slow swirls -> neighbours move together like real wind
CURL = []
for lam, wt in ((520, 1.0), (300, 0.6), (170, 0.35)):
    ang = rng.uniform(0, 2 * math.pi); k = 2 * math.pi / lam
    CURL.append((k * math.cos(ang), k * math.sin(ang), rng.uniform(1.6, 3.0), rng.uniform(0, 6.3), wt / k))


def curl(x, y, t):
    vx = np.zeros_like(x); vy = np.zeros_like(x)
    for kx, ky, w, ph, a in CURL:
        c = np.cos(kx * x + ky * y + w * t + ph) * a
        vx += ky * c; vy -= kx * c
    return vx, vy


def rot(v, th):
    c, s = np.cos(th), np.sin(th)
    return np.column_stack([v[:, 0] * c - v[:, 1] * s, v[:, 0] * s + v[:, 1] * c])


class Flight:
    """One gust: N particles from S to T on curved (cubic) paths + curl-noise turbulence, staggered starts."""
    def __init__(s, S, T, opening):
        d = T.mean(0) - S.mean(0); d /= max(1e-6, np.linalg.norm(d)); perp = np.array([-d[1], d[0]])
        # laminar-ish streams: pair starts and targets by their position across the wind
        si, ti = np.argsort(S @ perp), np.argsort(T @ perp)
        j = ti.copy()
        for k in range(0, N - 6, 3):                       # a little mixing, not chaos
            a, b = k + rng.integers(0, 6), k + rng.integers(0, 6); j[a], j[b] = j[b], j[a]
        S = S[si]; T = T[j]; s.kind, s.col = KIND[j], COL[j]
        L = np.linalg.norm(T - S, axis=1)[:, None]; dv = (T - S) / np.maximum(L, 1e-6)
        th = 0.62 + rng.normal(0, 0.16, N)                 # gust angle (C-shaped sweep)
        s.S, s.T = S, T
        s.P1 = S + rot(dv, th) * L * rng.uniform(0.38, 0.55, N)[:, None] + perp * rng.normal(0, 0.05, N)[:, None] * L
        s.P2 = T - rot(dv, -th * 0.7) * L * rng.uniform(0.25, 0.38, N)[:, None]
        front = S @ d; front = (front - front.min()) / max(1e-6, np.ptp(front))      # leading edge leaves first
        if opening:
            s.dl = 0.04 + 0.30 * (1 - front) + rng.uniform(0, 0.07, N); s.D = rng.uniform(0.72, 0.88, N)
        else:
            s.dl = 0.12 + 0.30 * (1 - front) + rng.uniform(0, 0.07, N); s.D = rng.uniform(0.68, 0.82, N)
        s.amp = rng.uniform(0.6, 1.3, N) * min(85.0, 0.09 * float(np.median(L)))
        s.fw, s.fp = rng.uniform(5, 9, N), rng.uniform(0, 6.3, N)

    def pos(s, t):
        x = np.clip((t - s.dl) / s.D, 0, 1); u = x ** 3 * (x * (6 * x - 15) + 10)
        a, b = (1 - u)[:, None], u[:, None]
        B = a ** 3 * s.S + 3 * a * a * b * s.P1 + 3 * a * b * b * s.P2 + b ** 3 * s.T
        env = np.sin(np.pi * u) ** 1.2 * s.amp
        vx, vy = curl(B[:, 0], B[:, 1], t)
        fl = 0.12 * np.sin(s.fw * t + s.fp)
        B[:, 0] += env * (vx + fl); B[:, 1] += env * (vy - fl)
        return B, x


class Overlay(QWidget):
    def __init__(s):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        s.setAttribute(Qt.WA_TranslucentBackground); s.setAttribute(Qt.WA_ShowWithoutActivating)
        s.setGeometry(geo); s.fl, s.opening, s.t, s.glass_a, s.content_a, s.veil = None, True, 0.0, 0.0, 0.0, 0.0
        s.frames = []

    def paintEvent(s, e):
        s.frames.append(time.perf_counter())
        p = QPainter(s); p.setRenderHint(QPainter.Antialiasing); p.translate(-geo.left(), -geo.top())
        if s.veil > 0:
            p.fillRect(QRectF(geo), QColor(0, 0, 0, int(105 * s.veil)))
        if s.glass_a > 0.003:
            s._glass(p, s.glass_a, s.content_a)
        if s.fl is not None:
            s._particles(p)

    def _glass(s, p, a, ca):
        """Mock of Panel.paintEvent (same radius/tint/sheen/rim) + a little fake content."""
        r = PANEL.adjusted(1, 1, -1, -1); path = QPainterPath(); path.addRoundedRect(r, 16, 16)
        p.fillPath(path, QColor(6, 6, 10, int(150 * a)))
        sh = QLinearGradient(0, r.top(), 0, r.top() + r.height() * 0.45)
        sh.setColorAt(0, QColor(255, 255, 255, int(22 * a))); sh.setColorAt(1, QColor(255, 255, 255, 0)); p.fillPath(path, sh)
        rim = QLinearGradient(r.topLeft(), r.bottomRight())
        for pos_, al in ((0, 140), (0.35, 35), (0.7, 20), (1, 70)):
            rim.setColorAt(pos_, QColor(255, 255, 255, int(al * a)))
        p.setPen(QPen(rim, 1.3)); p.setBrush(Qt.NoBrush); p.drawPath(path)
        if ca > 0.003:
            p.setPen(QColor(222, 226, 234, int(220 * ca))); p.setFont(QFont("Segoe UI Semibold", 10))
            p.drawText(QRectF(r.left() + 16, r.top() + 10, 200, 22), Qt.AlignLeft | Qt.AlignVCenter, "Borg")
            for (bx, by, bw, bh, me) in ((0.30, 46, 0.62, 30, True), (0.05, 86, 0.70, 46, False), (0.42, 142, 0.50, 30, True)):
                br = QRectF(r.left() + r.width() * bx, r.top() + by, r.width() * bw, bh); bp = QPainterPath(); bp.addRoundedRect(br, 11, 11)
                p.fillPath(bp, QColor(255, 159, 67, int(38 * ca)) if me else QColor(255, 255, 255, int(20 * ca)))
            bp = QPainterPath(); bp.addRoundedRect(BAR, 19, 19); p.fillPath(bp, QColor(255, 255, 255, int(16 * ca)))
            p.setPen(QPen(QColor(255, 255, 255, int(60 * ca)), 1)); p.drawPath(bp)
            p.setPen(QColor(222, 226, 234, int(110 * ca))); p.setFont(QFont("Segoe UI", 9))
            p.drawText(BAR.adjusted(16, 0, -16, 0), Qt.AlignLeft | Qt.AlignVCenter, "Type to Borg...")

    def _particles(s, p):
        f, t = s.fl, s.t
        B, x = f.pos(t); Bp, _ = f.pos(max(0.0, t - 0.026))          # short trail = visible wind streak
        if s.opening:
            a = sm(t / 0.12) * np.ones(N)
            a *= 1 - np.where(f.kind == 2, sm((t - 0.92) / 0.22), sm((t - 1.02) / 0.26))
        else:
            a = sm(t / 0.2) * (1 - sm((t - 1.0) / 0.28)) * np.ones(N)
        land = np.where(x >= 1, np.exp(-np.maximum(0, t - (f.dl + f.D)) / 0.12), 0.0)    # sparkle when a dot lands
        fly = np.sin(np.pi * x)
        a = np.clip(a * (0.55 + 0.35 * fly + 0.4 * land) * GLOW * 0.62, 0, 1)
        lv = np.minimum(ALV - 1, (a * ALV).astype(int))
        xs, ys, xp, yp = B[:, 0].tolist(), B[:, 1].tolist(), Bp[:, 0].tolist(), Bp[:, 1].tolist()
        buckets = {}
        for i in range(N):
            if a[i] < 0.02:
                continue
            buckets.setdefault((int(f.col[i]), int(lv[i])), []).append(QLineF(xp[i], yp[i], xs[i] + 0.01, ys[i]))
        for (ci, l), lines in buckets.items():
            al = (l + 0.5) / ALV
            c = QColor(TINTS[ci]); c.setAlphaF(min(1.0, al * 0.09)); pen = QPen(c, DOT * 3.0); pen.setCapStyle(Qt.RoundCap)
            p.setPen(pen); p.drawLines(lines)                            # soft glow
            c.setAlphaF(min(1.0, al)); pen = QPen(c, DOT * 0.9); pen.setCapStyle(Qt.RoundCap); p.setPen(pen); p.drawLines(lines)


ov = Overlay()
lab = QLabel("DEMO (Helper 2) - wind: sphere -> chat -> sphere.  Click here to close.")
lab.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
lab.setStyleSheet("background:#000; color:#fff; font: 12pt 'Segoe UI'; padding:8px")
lab.adjustSize(); lab.move(geo.center().x() - lab.width() // 2, geo.top() + 14)
lab.mousePressEvent = lambda e: app.quit()

BG = app.primaryScreen().grabWindow(0) if SHOTS else None      # clean desktop for composited shots
(HERE / "context").mkdir(exist_ok=True)
SHOT_AT = {"open": [(0.45, "open_1"), (0.80, "open_2"), (1.15, "open_3")], "close": [(0.30, "close_1"), (0.70, "close_2")]}
shots_done, saved = set(), []


def shot(name):
    pm = QPixmap(BG); p = QPainter(pm)
    ov.render(p, QPoint(ov.x() - geo.left(), ov.y() - geo.top()), QRegion(), QWidget.RenderFlag.DrawChildren)
    if ring.windowOpacity() > 0.01:
        p.setOpacity(ring.windowOpacity()); ring.render(p, QPoint(ring.x() - geo.left(), ring.y() - geo.top()), QRegion(), QWidget.RenderFlag.DrawChildren)
    p.end()
    k = pm.devicePixelRatio(); b = PANEL.toRect().united(ring.geometry()).adjusted(-90, -90, 90, 90)
    box = QRect(int(b.x() * k), int(b.y() * k), int(b.width() * k), int(b.height() * k)).intersected(QRect(0, 0, pm.width(), pm.height()))
    fn = HERE / "context" / ("demo_wind_%s.png" % name); pm.copy(box).save(str(fn)); saved.append(str(fn))


state = {"phase": None, "t0": 0.0, "cycle": 0}
tm = QTimer(); tm.setTimerType(Qt.PreciseTimer); tm.setInterval(16)


def start(phase):
    state.update(phase=phase, t0=time.perf_counter())
    ov.opening = phase == "open"
    ov.fl = Flight(ring_points(), panel_points(), True) if ov.opening else Flight(panel_points(), ring_points(), False)
    ov.t = 0.0; glass_ui.hires(True); tm.start(); tick()


def tick():
    ph = state["phase"]; t = time.perf_counter() - state["t0"]; ov.t = t
    ov.veil = 1.0 if VEIL else 0.0
    if ph == "open":
        ring.setWindowOpacity(float(1 - sm(t / 0.35)))
        ov.glass_a = float(sm((t - 0.92) / 0.33)); ov.content_a = float(sm((t - 1.12) / 0.18))
        end = OPEN_S + 0.05
    else:
        ov.glass_a = float(1 - sm(t / 0.28)); ov.content_a = float(1 - sm(t / 0.12))
        ring.setWindowOpacity(float(sm((t - 0.92) / 0.33)))
        end = CLOSE_S + 0.05
    ov.update()
    if SHOTS and state["cycle"] == 0:
        for at, name in SHOT_AT[ph]:
            if t >= at and name not in shots_done:
                shots_done.add(name); ov.repaint(); shot(name)
    if t >= end:
        tm.stop(); glass_ui.hires(False); ov.fl = None; ov.update()
        if ph == "open":
            QTimer.singleShot(int(HOLD_CHAT * 1000), lambda: start("close"))
        else:
            state["cycle"] += 1
            QTimer.singleShot(int(HOLD_SPHERE * 1000), lambda: start("open"))


tm.timeout.connect(tick)


def report():
    fr = ov.frames
    if len(fr) > 10:
        d = np.diff(np.array(fr)); d = d[d < 0.1]
        if len(d):
            print("anim frames: %d, median %.1f ms, p95 %.1f ms" % (len(d), np.median(d) * 1000, np.percentile(d, 95) * 1000))
    for s_ in saved:
        print("saved", s_)
    app.quit()


ov.veil = 1.0 if VEIL else 0.0
ov.show(); glass_ui.click_through(ov); ring.show(); ring.raise_(); lab.show(); lab.raise_()
QTimer.singleShot(int(FIRST_HOLD * 1000), lambda: start("open"))
QTimer.singleShot(int(SECS * 1000), report)
app.exec()
