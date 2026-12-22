"""Real OS drag & drop for the self-test: a separate process starts a genuine OLE drag (like Explorer) carrying files and
drops them at a screen point (physical pixels). Usage: drag_drop.py X Y FILE [FILE...]"""
import sys, ctypes, threading, time
from PySide6.QtWidgets import QApplication, QWidget
from PySide6.QtCore import Qt, QTimer, QMimeData, QUrl
from PySide6.QtGui import QDrag
U = ctypes.windll.user32
tx, ty, files = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
app = QApplication(sys.argv)
class PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]
def mover():
    time.sleep(0.4)
    p = PT(); U.GetCursorPos(ctypes.byref(p)); x0, y0 = p.x, p.y
    for i in range(1, 41):
        U.SetCursorPos(int(x0 + (tx - x0) * i / 40), int(y0 + (ty - y0) * i / 40)); U.mouse_event(1, 0, 0, 0, 0); time.sleep(0.025)
    for _ in range(10):
        U.SetCursorPos(tx, ty); U.mouse_event(1, 0, 0, 0, 0); time.sleep(0.05)
    U.mouse_event(4, 0, 0, 0, 0)
class Src(QWidget):
    def mousePressEvent(self, e):      # the drag starts from a REAL press (as in Explorer)
        md = QMimeData(); md.setUrls([QUrl.fromLocalFile(f) for f in files])
        d = QDrag(self); d.setMimeData(md); threading.Thread(target=mover, daemon=True).start()
        r = d.exec(Qt.CopyAction | Qt.MoveAction | Qt.LinkAction)
        print("drag result", int(r.value) if hasattr(r, "value") else r, flush=True); QTimer.singleShot(50, app.quit)
w = Src(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool); w.setStyleSheet("background:#333")
w.setGeometry(40, 300, 60, 60); w.show(); w.raise_()
def press():
    c = w.mapToGlobal(w.rect().center()); dpr = w.screen().devicePixelRatio(); sg = w.screen().geometry()
    U.SetCursorPos(int(sg.x() + (c.x() - sg.x()) * dpr), int(sg.y() + (c.y() - sg.y()) * dpr)); time.sleep(0.15)
    U.mouse_event(2, 0, 0, 0, 0)
QTimer.singleShot(500, press); QTimer.singleShot(15000, app.quit)
app.exec()
