"""Live demo of the sphere look (no app restart). Usage: python demo_orb.py [naked|glass] [seconds]"""
import sys, time, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from PySide6.QtWidgets import QApplication, QLabel
from PySide6.QtCore import QTimer, Qt
import glass_ui
style = sys.argv[1] if len(sys.argv) > 1 else "naked"; secs = int(sys.argv[2]) if len(sys.argv) > 2 else 45
app = QApplication(sys.argv)
geo = app.primaryScreen().geometry()
rings = []
for d, x in ((60, geo.width() // 2 - 260), (220, geo.width() // 2 + 20)):   # real size + big close-up
    r = glass_ui.Ring(d); r.naked = style == "naked"
    r.move(x - r.width() // 2 + d // 2, geo.height() // 2 - r.height() // 2); r.show(); rings.append(r)
lab = QLabel("DEMO - new sphere look (real size left, close-up right). Click here to close.")
lab.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
lab.setStyleSheet("background:#000; color:#fff; font: 13pt 'Segoe UI'; padding:8px")
lab.adjustSize(); lab.move(geo.width() // 2 - lab.width() // 2, geo.height() // 2 + 170); lab.show()
lab.mousePressEvent = lambda e: app.quit()
states = ["thinking", "speaking", "thinking", "ready"]; i = [0]
def cyc():
    for r in rings: r.set_state(states[i[0] % len(states)])
    i[0] += 1
cyc(); QTimer.singleShot(0, cyc) if False else None
t = QTimer(); t.timeout.connect(cyc); t.start(9000)
QTimer.singleShot(secs * 1000, app.quit)
app.exec()
