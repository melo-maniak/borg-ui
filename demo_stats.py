# Demo (user 2026-12-05 12:30): stats bar for the chat's top right - tokens + CPU/GPU/RAM/net/battery + download sign. ~45 s.
import sys, time, threading, subprocess, re, math
import psutil
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QPainter, QColor, QFont, QPen, QPainterPath, QLinearGradient
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF
app = QApplication(sys.argv)
gpu = [0.0]
def gpu_loop():      # one light background reader of the Windows GPU counter
    cmd = ["powershell", "-NoProfile", "-Command",
           "while($true){ try{ $s=(Get-Counter '\\GPU Engine(*engtype_3D)\\Utilization Percentage' -EA Stop).CounterSamples | Measure-Object CookedValue -Sum; [int]$s.Sum } catch { -1 }; Start-Sleep 1 }"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
    for line in p.stdout:
        try: gpu[0] = max(0, min(100, int(line.strip())))
        except ValueError: pass
threading.Thread(target=gpu_loop, daemon=True).start()
def fmt_rate(b):
    return f"{b/1e6:.1f} MB/s" if b >= 1e6 else f"{b/1e3:.0f} KB/s"
class Bar(QWidget):
    def __init__(s):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        s.setAttribute(Qt.WA_TranslucentBackground); s.resize(640, 40)
        g = app.primaryScreen().availableGeometry(); s.cx = g.center().x() + 3; s.move(s.cx - 320, g.top() + 41)   # centred, level with 'Borg' title and X
        s.f = QFont("Segoe UI", 9); s.fb = QFont("Segoe UI", 9); s.fb.setBold(True)
        psutil.cpu_percent(None); n = psutil.net_io_counters(); s.n0, s.t0 = (n.bytes_recv, n.bytes_sent), time.time()
        s.cpu = s.ram = 0; s.down = s.up = 0; s.bat = None; s.tok, s.tokprev, s.tt = 35, 35, 0; s.start = time.time(); s.hov = 0.0; s.gx = s.gy = 0; s.pops = {}
        QTimer(s, timeout=s.sample, interval=1000).start(); QTimer(s, timeout=s.update, interval=16).start(); s.sample()
    def sample(s):
        s.cpu = psutil.cpu_percent(None); s.ram = psutil.virtual_memory().percent
        n = psutil.net_io_counters(); t = time.time(); dt = max(0.2, t - s.t0)
        s.down, s.up = (n.bytes_recv - s.n0[0]) / dt, (n.bytes_sent - s.n0[1]) / dt; s.n0, s.t0 = (n.bytes_recv, n.bytes_sent), t
        b = psutil.sensors_battery(); s.bat = (int(b.percent), b.power_plugged) if b else None
        e = t - s.start
        if e > 45: app.quit()
        if int(e) % 4 == 0: s.tokprev, s.tok, s.tt = s.tok, s.tok + 1, time.perf_counter()
    def downloading(s):
        e = time.time() - s.start
        return s.down > 400e3 or 12 < e < 24       # demo: forced on between 12 and 24 s
    def paintEvent(s, ev):
        # no zone/background; fixed slots so nothing moves; hover = glow follows cursor + item pops out
        p = QPainter(s); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
        silver = QColor(205, 209, 219); white = QColor(240, 242, 248); orange = QColor("#ff9f43"); base = 26
        def val_col(v): return QColor("#ff2e63") if v >= 90 else QColor("#ff6a3d") if v >= 75 else white
        from PySide6.QtGui import QCursor, QRadialGradient
        cur = s.mapFromGlobal(QCursor.pos()); inside = s.rect().contains(cur)
        s.hov = min(1.0, s.hov + 0.12) if inside else max(0.0, s.hov - 0.08)
        if inside: s.gx, s.gy = cur.x(), cur.y()
        if s.hov > 0:   # soft light under the cursor
            rg = QRadialGradient(QPointF(s.gx, s.gy), 46); rg.setColorAt(0, QColor(255, 190, 120, int(70 * s.hov))); rg.setColorAt(1, QColor(255, 190, 120, 0))
            p.setPen(Qt.NoPen); p.setBrush(rg); p.drawEllipse(QPointF(s.gx, s.gy), 46, 46)
        fb, f, fs = s.fb, s.f, QFont("Segoe UI", 7)
        def adv(font, t): p.setFont(font); return p.fontMetrics().horizontalAdvance(t)
        # fixed slot layout: (key, width)
        W = {"tok": adv(fb, "999k") + 3 + adv(fs, "tkns"), "cpu": adv(f, "CPU") + 5 + adv(fb, "100%"),
             "gpu": adv(f, "GPU") + 5 + adv(fb, "100%"), "ram": adv(f, "RAM") + 5 + adv(fb, "100%"),
             "net": adv(fb, "\u2193999 KB/s  \u2191999 KB/s"), "bat": 28 + adv(fb, "100% \u21af")}
        gap = 22; x = 10
        def pop(key, draw):
            nonlocal x
            w = W[key]; r = QRectF(x - gap / 2, 0, w + gap, s.height()); hot = inside and r.contains(QPointF(cur))
            k = s.pops.get(key, 0.0); k = min(1.0, k + 0.15) if hot else max(0.0, k - 0.1); s.pops[key] = k
            p.save(); cx = x + w / 2; sc = 1 + 0.16 * (1 - (1 - k) ** 3)
            p.translate(cx, base - 5); p.scale(sc, sc); p.translate(-cx, -(base - 5))
            draw(x, k); p.restore(); x += w + gap
        def shadowed(font, col, xx, t, k=0.0, y=None):
            y = base if y is None else y; p.setFont(font)
            p.setPen(QColor(0, 0, 0, 120)); p.drawText(QPointF(xx + 0.8, y + 1), t)
            c = QColor(col); 
            if k: c = c.lighter(100 + int(25 * k))
            p.setPen(c); p.drawText(QPointF(xx, y), t); p.setFont(font); return p.fontMetrics().horizontalAdvance(t)
        def tok(xx, k):
            p.setFont(fb); fm = p.fontMetrics(); curs, prev = str(s.tok), str(s.tokprev)
            pr = min(1.0, (time.perf_counter() - s.tt) / 0.32); ez = 1 - (1 - pr) ** 3; h = 22
            numw = fm.horizontalAdvance(curs); x0 = xx + fm.horizontalAdvance("999") - numw   # right-aligned digits
            p.save(); p.setClipRect(QRectF(xx - 4, 6, 60, 26)); cx_ = x0
            for i, ch in enumerate(curs):
                j = len(curs) - 1 - i; pch = prev[len(prev) - 1 - j] if j < len(prev) else ""
                if pr >= 1 or ch == pch: shadowed(fb, orange, cx_, ch, k)
                else:
                    if pch: p.setOpacity(1 - ez); shadowed(fb, orange, cx_, pch, k, int(base - ez * h * 0.8))
                    p.setOpacity(ez); shadowed(fb, orange, cx_, ch, k, int(base + (1 - ez) * h * 0.8)); p.setOpacity(1)
                cx_ += fm.horizontalAdvance(ch)
            p.restore(); xk = xx + fm.horizontalAdvance("999"); xk += shadowed(fb, orange, xk, "k", k) + 3
            shadowed(fs, QColor(255, 170, 90), xk, "tkns", k)
        def stat(label, v):
            def d(xx, k):
                xx += shadowed(f, silver, xx, label, k) + 5; shadowed(fb, val_col(v), xx, f"{v:.0f}%", k)
            return d
        def net(xx, k):
            if s.downloading():
                t = time.perf_counter(); p.save(); p.setClipRect(QRectF(xx - 2, 9, 14, 22))
                for j in range(2):
                    yy = 9 + ((t * 26 + j * 11) % 22)
                    p.setOpacity(max(0.0, 1 - abs(yy - 20) / 11)); p.setPen(QPen(orange, 1.8, Qt.SolidLine, Qt.RoundCap))
                    p.drawLine(QPointF(xx + 1, yy - 4), QPointF(xx + 5, yy)); p.drawLine(QPointF(xx + 9, yy - 4), QPointF(xx + 5, yy))
                p.restore(); d = max(s.down, 4.2e6 if s.down < 400e3 else 0)
                shadowed(fb, orange, xx + 16, fmt_rate(d), k)
            else:
                shadowed(fb, white, xx, f"\u2193{fmt_rate(s.down)}  \u2191{fmt_rate(s.up)}", k)
        def bat(xx, k):
            if not s.bat: return
            pct, plug = s.bat; by = 15
            p.setPen(QPen(silver, 1.2)); p.setBrush(Qt.NoBrush); p.drawRoundedRect(QRectF(xx, by, 20, 11), 2.5, 2.5); p.drawRect(QRectF(xx + 20.5, by + 3.5, 2, 4))
            p.setPen(Qt.NoPen); p.setBrush(QColor("#ff2e63") if pct < 20 else white); p.drawRoundedRect(QRectF(xx + 2, by + 2, 16 * pct / 100, 7), 1.5, 1.5)
            shadowed(fb, white, xx + 28, f"{pct}%" + (" \u21af" if plug else ""), k)
        pop("tok", tok); pop("cpu", stat("CPU", s.cpu)); pop("gpu", stat("GPU", gpu[0])); pop("ram", stat("RAM", s.ram)); pop("net", net); pop("bat", bat)
        want = int(x - gap + 10)
        if s.width() != want: s.setGeometry(s.cx - want // 2, s.y(), want, s.height())   # set once - fixed after that
b = Bar(); b.show(); app.exec()
