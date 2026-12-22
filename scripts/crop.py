import sys
from PySide6.QtGui import QImage
for src, x, y, w, h, dst in [a.split(",") for a in sys.argv[1:]] if False else [tuple(a.split(",")) for a in sys.argv[1:]]:
    im = QImage(src); k = im.width() / 1280
    im.copy(int(int(x)*k), int(int(y)*k), int(int(w)*k), int(int(h)*k)).save(dst)