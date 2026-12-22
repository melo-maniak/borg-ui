"""Shards demo - left side library (folders + past chats). Run: python demo_shards.py [seconds]"""
import sys, re, json, datetime
from PySide6.QtCore import Qt, QRect, QRectF, QPointF, QPropertyAnimation, QEasingCurve, QTimer, Signal
from PySide6.QtGui import QPainter, QColor, QPainterPath, QPen, QFont, QLinearGradient, QFontMetrics
from PySide6.QtWidgets import QApplication, QWidget, QVBoxLayout, QLineEdit, QScrollArea, QLabel, QHBoxLayout, QPushButton
import glass_ui

ORANGE, SILVER, BLUE = QColor("#ff9f43"), QColor("#c9ced8"), QColor("#1e90ff")

def load_chats(path="context/borg_transcript.md"):
    try: txt = open(path, encoding="utf-8", errors="replace").read()
    except Exception: return []
    parts = re.split(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*$", txt, flags=re.M)
    turns = []
    for i in range(1, len(parts) - 1, 2):
        try: t = datetime.datetime.strptime(parts[i], "%Y-%m-%d %H:%M")
        except Exception: continue
        m = re.search(r"\*\*User:\*\*\s*(.+)", parts[i + 1])
        turns.append((t, m.group(1).strip() if m else ""))
    chats, cur = [], []
    for t, u in turns:
        if cur and (t - cur[-1][0]).total_seconds() > 40 * 60:
            chats.append(cur); cur = []
        cur.append((t, u))
    if cur: chats.append(cur)
    out = []
    for c in reversed(chats):
        first = next((u for _, u in c if len(u) > 12), c[0][1]) or "(voice chat)"
        title = first[:46] + ("..." if len(first) > 46 else "")
        low = " ".join(u.lower() for _, u in c)
        proj = "Ableton" if any(k in low for k in ("ableton", "drum", "clip", "beat", "chord")) else \
               "Thesis" if "thesis" in low else "UE5 game" if "unreal" in low else "Borg app"
        out.append(dict(date=c[0][0].strftime("%a %d %b  %H:%M"), title=title, n=len(c), proj=proj,
                        summary=" / ".join(u[:70] for _, u in c[:3] if u)))
    return out

class Shard(QWidget):
    clicked = Signal(object)
    def __init__(self, chat, parent=None):
        super().__init__(parent); self.c = chat; self.h = 0.0; self.sel = False
        self.setFixedHeight(58); self.setCursor(Qt.PointingHandCursor); self.setMouseTracking(True)
        self.anim = QTimer(self); self.anim.timeout.connect(self._step); self.target = 0.0
    def enterEvent(self, e): self.target = 1.0; self.anim.start(16)
    def leaveEvent(self, e): self.target = 0.0; self.anim.start(16)
    def _step(self):
        self.h += (self.target - self.h) * 0.22
        if abs(self.target - self.h) < 0.01: self.h = self.target; self.anim.stop()
        self.update()
    def mousePressEvent(self, e): self.clicked.emit(self)
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 3, -4, -3); cut = 10
        path = QPainterPath(); path.moveTo(r.left() + cut, r.top()); path.lineTo(r.right(), r.top())
        path.lineTo(r.right(), r.bottom() - cut); path.lineTo(r.right() - cut, r.bottom())
        path.lineTo(r.left(), r.bottom()); path.lineTo(r.left(), r.top() + cut); path.closeSubpath()
        k = max(self.h, 1.0 if self.sel else 0.0)
        g = QLinearGradient(r.topLeft(), r.bottomRight())
        g.setColorAt(0, QColor(255, 159, 67, int(18 + 40 * k))); g.setColorAt(1, QColor(30, 34, 44, int(120 + 40 * k)))
        p.fillPath(path, g)
        p.setPen(QPen(QColor(255, 159, 67, int(70 + 150 * k)), 1.2)); p.drawPath(path)
        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 159, 67, int(150 + 100 * k)))
        p.drawRect(QRectF(r.left(), r.top() + cut, 2.5, r.height() - cut))
        f = QFont("Segoe UI", 9); f.setWeight(QFont.DemiBold); p.setFont(f); p.setPen(QColor(235, 238, 244))
        fm = QFontMetrics(f); p.drawText(QPointF(r.left() + 12, r.top() + 20), fm.elidedText(self.c["title"], Qt.ElideRight, int(r.width() - 20)))
        f2 = QFont("Segoe UI", 8); p.setFont(f2); p.setPen(SILVER)
        p.drawText(QPointF(r.left() + 12, r.top() + 39), f'{self.c["date"]}   {self.c["n"]} msgs')
        p.setPen(ORANGE); fm2 = QFontMetrics(f2); w = fm2.horizontalAdvance(self.c["proj"])
        p.drawText(QPointF(r.right() - w - 12, r.top() + 39), self.c["proj"])

class Folder(QWidget):
    def __init__(self, name, kids=(), parent=None):
        super().__init__(parent); self.name = name; self.kids = list(kids); self.open = False; self.h = 0.0
        self.setCursor(Qt.PointingHandCursor); self.setMouseTracking(True); self._fit()
    def _fit(self): self.setFixedHeight(28 + (22 * len(self.kids) if self.open else 0))
    def enterEvent(self, e): self.h = 1; self.update()
    def leaveEvent(self, e): self.h = 0; self.update()
    def mousePressEvent(self, e):
        if self.kids: self.open = not self.open; self._fit(); self.update()
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        if self.h: p.setPen(Qt.NoPen); p.setBrush(QColor(255, 159, 67, 28)); p.drawRoundedRect(QRectF(2, 2, self.width() - 4, 24), 6, 6)
        f = QFont("Segoe UI", 9); f.setWeight(QFont.DemiBold); p.setFont(f)
        p.setPen(QPen(ORANGE, 1.4)); cx, cy = 14, 14
        dia = QPainterPath(); dia.moveTo(cx, cy - 5); dia.lineTo(cx + 5, cy); dia.lineTo(cx, cy + 5); dia.lineTo(cx - 5, cy); dia.closeSubpath()
        if self.open: p.fillPath(dia, ORANGE)
        p.drawPath(dia); p.setPen(QColor(235, 238, 244)); p.drawText(QPointF(28, 19), self.name)
        if self.kids:
            p.setPen(SILVER); p.drawText(QPointF(self.width() - 22, 19), "-" if self.open else "+")
        if self.open:
            p.setFont(QFont("Segoe UI", 8))
            for i, k in enumerate(self.kids):
                y = 28 + 22 * i + 15; p.setPen(QPen(QColor(255, 159, 67, 120), 1)); p.drawLine(QPointF(14, y - 18), QPointF(14, y - 4))
                p.drawLine(QPointF(14, y - 4), QPointF(24, y - 4)); p.setPen(SILVER); p.drawText(QPointF(30, y), k)

class Panel(QWidget):
    def __init__(self, geo):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setWindowTitle("Shards demo")
        self.final = geo; glass_ui.glass(self)
        lay = QVBoxLayout(self); lay.setContentsMargins(14, 14, 14, 12); lay.setSpacing(8)
        top = QHBoxLayout(); t = QLabel("SHARDS"); f = QFont("Segoe UI", 15); f.setWeight(QFont.Bold); f.setLetterSpacing(QFont.AbsoluteSpacing, 4)
        t.setFont(f); t.setStyleSheet("color:#ff9f43"); top.addWidget(t); top.addStretch()
        x = QPushButton("x"); x.setFixedSize(24, 24); x.setCursor(Qt.PointingHandCursor)
        x.setStyleSheet("QPushButton{color:#c9ced8;background:transparent;border:1px solid rgba(201,206,216,70);border-radius:12px}QPushButton:hover{color:#ff9f43;border-color:#ff9f43}")
        x.clicked.connect(self.slide_out); top.addWidget(x); lay.addLayout(top)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search shards...")
        self.search.setStyleSheet("QLineEdit{background:rgba(20,22,30,150);color:#ebeef4;border:1px solid rgba(255,159,67,90);border-radius:8px;padding:6px 10px;font:9pt 'Segoe UI'}QLineEdit:focus{border-color:#ff9f43}")
        self.search.textChanged.connect(self.filter); lay.addWidget(self.search)
        lay.addWidget(self._head("FOLDERS"))
        for n, k in [("School", ["(your subjects here)"]), ("Ableton", ["Sound design", "Music theory"]),
                     ("Borg app", []), ("Thesis", ["notes.md"]), ("UE5 game", ["notes.md"])]:
            lay.addWidget(Folder(n, k))
        self.chats = load_chats(); lay.addWidget(self._head(f"PAST CHATS  ({len(self.chats)})"))
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QScrollArea.NoFrame)
        sc.setStyleSheet("QScrollArea{background:transparent}QScrollBar:vertical{width:6px;background:transparent}QScrollBar::handle:vertical{background:rgba(255,159,67,90);border-radius:3px}QScrollBar::add-line,QScrollBar::sub-line{height:0}")
        box = QWidget(); box.setStyleSheet("background:transparent"); self.vl = QVBoxLayout(box); self.vl.setContentsMargins(0, 0, 0, 0); self.vl.setSpacing(2)
        self.shards = []
        for c in self.chats:
            s = Shard(c); s.clicked.connect(self.pick); self.vl.addWidget(s); self.shards.append(s)
        self.vl.addStretch(); sc.setWidget(box); lay.addWidget(sc, 1)
        self.detail = QLabel(""); self.detail.setWordWrap(True); self.detail.setStyleSheet("color:#c9ced8;font:8.5pt 'Segoe UI';padding:6px")
        self.detail.hide(); lay.addWidget(self.detail)
        self.cont = QPushButton("Continue this chat"); self.cont.setCursor(Qt.PointingHandCursor); self.cont.hide()
        self.cont.setStyleSheet("QPushButton{color:#ff9f43;background:rgba(255,159,67,25);border:1px solid #ff9f43;border-radius:8px;padding:6px;font:bold 9pt 'Segoe UI'}QPushButton:hover{background:rgba(255,159,67,60)}")
        lay.addWidget(self.cont)
    def _head(self, s):
        l = QLabel(s); l.setStyleSheet("color:#8a909c;font:bold 7.5pt 'Segoe UI';letter-spacing:2px;padding-top:4px"); return l
    def filter(self, t):
        t = t.lower()
        for s in self.shards: s.setVisible(not t or t in (s.c["title"] + s.c["summary"] + s.c["proj"]).lower())
    def pick(self, s):
        for o in self.shards: o.sel = o is s; o.update()
        self.detail.setText("Summary: " + (s.c["summary"] or "(no text)")); self.detail.show(); self.cont.show()
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1); path = QPainterPath(); path.addRoundedRect(r, 16, 16)
        g = QLinearGradient(r.topLeft(), r.bottomLeft()); g.setColorAt(0, QColor(18, 20, 28, 215)); g.setColorAt(1, QColor(10, 11, 16, 230))
        p.fillPath(path, g); p.setPen(QPen(QColor(255, 159, 67, 60), 1)); p.drawPath(path)
    def slide_in(self):
        start = QRect(self.final.x() - 60, self.final.y(), self.final.width(), self.final.height())
        self.setGeometry(start); self.setWindowOpacity(0); self.show()
        self.a1 = QPropertyAnimation(self, b"geometry"); self.a1.setDuration(420); self.a1.setStartValue(start); self.a1.setEndValue(self.final)
        self.a1.setEasingCurve(QEasingCurve.OutCubic); self.a1.start()
        self.a2 = QPropertyAnimation(self, b"windowOpacity"); self.a2.setDuration(380); self.a2.setStartValue(0.0); self.a2.setEndValue(1.0); self.a2.start()
    def slide_out(self):
        end = QRect(self.final.x() - 60, self.final.y(), self.final.width(), self.final.height())
        self.a1 = QPropertyAnimation(self, b"geometry"); self.a1.setDuration(320); self.a1.setEndValue(end); self.a1.setEasingCurve(QEasingCurve.InCubic); self.a1.start()
        self.a2 = QPropertyAnimation(self, b"windowOpacity"); self.a2.setDuration(300); self.a2.setEndValue(0.0); self.a2.finished.connect(QApplication.quit); self.a2.start()

if __name__ == "__main__":
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 120
    app = QApplication(sys.argv)
    try: cfg = json.load(open("config.json", encoding="utf-8")); px, py = cfg.get("panel_pos", [513, 174])
    except Exception: px, py = 513, 174
    scr = app.primaryScreen().availableGeometry(); w, h = 320, min(720, scr.height() - 80)
    x = max(scr.left() + 10, px - w - 12); y = max(scr.top() + 20, min(py, scr.bottom() - h - 20))
    pnl = Panel(QRect(x, y, w, h)); pnl.slide_in()
    QTimer.singleShot(secs * 1000, pnl.slide_out)
    sys.exit(app.exec())