# Live demo of the token count roll (user 2026-12-05). Runs ~25 s bottom-right, then closes.
import sys, time
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtGui import QPainter, QColor, QFont
from PySide6.QtCore import Qt, QTimer
app = QApplication(sys.argv)
class W(QWidget):
    def __init__(s):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        s.setAttribute(Qt.WA_TranslucentBackground); s.resize(330, 70)
        g = app.primaryScreen().availableGeometry(); s.move(g.right() - 380, g.bottom() - 160)
        s.n, s.cur, s.prev, s.t0 = 35, "35k tokens", "", 0
        s.f = QFont("Segoe UI", 10); s.f.setBold(True)
        QTimer(s, timeout=s.update, interval=16).start()
        s.step = QTimer(s, timeout=s.tick, interval=700); s.step.start(); s.start = time.time()
    def tick(s):
        e = time.time() - s.start
        if e > 24: app.quit(); return
        s.n += 1 if e < 10 else 7 if e < 17 else 1   # slow, then a fast burst, then slow again
        if s.n >= 1000: pass
        k = f"{s.n:,}".replace(",", " ") + "k tokens"
        s.prev, s.cur, s.t0 = s.cur, k, time.perf_counter()
        s.step.setInterval(700 if e < 10 or e >= 17 else 160)
    def paintEvent(s, e):
        p = QPainter(s); p.setRenderHint(QPainter.Antialiasing)
        p.setBrush(QColor(20, 18, 24, 215)); p.setPen(QColor(255, 255, 255, 30)); p.drawRoundedRect(s.rect().adjusted(1,1,-1,-1), 16, 16)
        p.setPen(QColor(230, 233, 239, 150)); p.setFont(QFont("Segoe UI", 8)); p.drawText(14, 20, "demo: token count roll")
        p.setFont(s.f); p.setPen(QColor("#ff9f43")); fm = p.fontMetrics()
        pr = min(1.0, (time.perf_counter() - s.t0) / 0.32); ez = 1 - (1 - pr) ** 3
        h = 26; top = 30; base = int(top + (h + fm.ascent() - fm.descent()) / 2); x = s.width() - 20 - fm.horizontalAdvance(s.cur)
        p.setClipRect(0, top, s.width(), h)
        cur, prev = s.cur, s.prev
        for i, ch in enumerate(cur):
            j = len(cur) - 1 - i; pch = prev[len(prev) - 1 - j] if j < len(prev) else ""
            if pr >= 1 or ch == pch:
                p.drawText(x, base, ch)
            else:
                if pch: p.setOpacity(1 - ez); p.drawText(x, int(base - ez * h * 0.8), pch)
                p.setOpacity(ez); p.drawText(x, int(base + (1 - ez) * h * 0.8), ch); p.setOpacity(1.0)
            x += fm.horizontalAdvance(ch)
w = W(); w.show(); app.exec()
