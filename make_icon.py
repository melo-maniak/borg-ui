"""Draws borg.ico: one soft colour haze (same inside and outside) with a chrome ring in the middle."""
import sys, math, os, random
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QRadialGradient, QConicalGradient, QPen, QPainterPath
from PySide6.QtCore import Qt, QPointF
app = QGuiApplication(sys.argv)
S = 256
img = QImage(S, S, QImage.Format_ARGB32); img.fill(Qt.transparent)
p = QPainter(img); p.setRenderHint(QPainter.Antialiasing)
c = QPointF(S / 2, S / 2)
clip = QPainterPath(); clip.addEllipse(c, 126, 126); p.setClipPath(clip)          # round icon
rnd = random.Random(11)
PAL = [(150, 40, 220), (0, 170, 160), (200, 30, 90), (60, 70, 230), (120, 30, 140), (20, 140, 110), (230, 90, 40)]
for k in range(70):                                   # soft haze everywhere, same texture inside and outside
    ang = rnd.uniform(0, 2 * math.pi); rad = 125 * math.sqrt(rnd.random())
    x, y = c.x() + rad * math.cos(ang), c.y() + rad * math.sin(ang); r = rnd.uniform(34, 56)
    col = PAL[k % len(PAL)]
    g = QRadialGradient(QPointF(x, y), r); g.setColorAt(0, QColor(*col, 150)); g.setColorAt(1, QColor(*col, 0))
    p.setBrush(g); p.setPen(Qt.NoPen); p.drawEllipse(QPointF(x, y), r, r)
p.setClipping(False)
p.setCompositionMode(QPainter.CompositionMode_DestinationIn)                     # soft round fade at the edge
fade = QRadialGradient(c, 127); fade.setColorAt(0, QColor(0, 0, 0, 255)); fade.setColorAt(0.82, QColor(0, 0, 0, 255)); fade.setColorAt(1, QColor(0, 0, 0, 0))
p.setBrush(fade); p.setPen(Qt.NoPen); p.drawEllipse(c, 128, 128)
p.setCompositionMode(QPainter.CompositionMode_SourceOver); p.setBrush(Qt.NoBrush)
R = 80
p.setPen(QPen(QColor(0, 0, 0, 90), 24)); p.drawEllipse(c, R, R)                  # soft shadow so the ring pops out
cg = QConicalGradient(c, 35)                                                      # chrome: bright/dark bands around the ring
for pos, v in [(0, 250), (0.08, 120), (0.18, 235), (0.3, 90), (0.42, 255), (0.55, 140), (0.65, 230), (0.78, 80), (0.9, 220), (1, 250)]:
    cg.setColorAt(pos, QColor(v, v, min(255, v + 12)))
p.setPen(QPen(cg, 16)); p.drawEllipse(c, R, R)
p.setPen(QPen(QColor(40, 40, 50, 200), 1.5)); p.drawEllipse(c, R + 8, R + 8); p.drawEllipse(c, R - 8, R - 8)   # crisp edges
p.setPen(QPen(QColor(255, 255, 255, 230), 1.6)); p.drawArc(int(c.x() - R - 4), int(c.y() - R - 4), 2 * (R + 4), 2 * (R + 4), 40 * 16, 100 * 16)  # highlight
p.end()
out = os.environ.get("ICON_OUT", "borg.ico"); img.save(out); img.save("context/borg_icon_preview.png"); print("icon ok")
