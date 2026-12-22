# Recent downloads popup (user 12-11 02:00): click the download circle in the stats bar -> list of the latest files in
# %USERPROFILE%\Downloads (+ ones still in progress). Click a row = open the file, folder icon = show it in Explorer,
# footer = open the Downloads folder. Closes on click outside / Esc (Qt.Popup).
import os, time, subprocess
from PySide6.QtCore import Qt, QPoint, QPropertyAnimation, QEasingCurve
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame

DL_DIR = os.path.join(os.path.expanduser("~"), "Downloads")
PART = (".crdownload", ".part", ".partial", ".download", ".tmp")
_pop = None
_closed_at = [0.0]     # a click on the circle first closes the popup (Qt.Popup), then would reopen it - ignore that


def recent(folder=DL_DIR, n=12):
    '''[(path, size, mtime, in_progress)] newest first. Never raises.'''
    out = []
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.lower() in ("desktop.ini", "thumbs.db") or e.name.startswith("~$"):
                    continue
                try:
                    st = e.stat()
                except OSError:
                    continue
                out.append((e.path, st.st_size if e.is_file() else -1, st.st_mtime, e.name.lower().endswith(PART)))
    except OSError:
        pass
    out.sort(key=lambda r: r[2], reverse=True)
    return out[:n]


def fmt_size(b):
    if b < 0:
        return "folder"
    for u in ("B", "KB", "MB", "GB"):
        if b < 1024 or u == "GB":
            return f"{b:.0f} {u}" if u in ("B", "KB") else f"{b:.1f} {u}"
        b /= 1024.0


def fmt_age(t, now=None):
    d = max(0, (now or time.time()) - t)
    if d < 60: return "just now"
    if d < 3600: return f"{int(d // 60)} min ago"
    if d < 86400: return f"{int(d // 3600)} h ago"
    if d < 7 * 86400: return f"{int(d // 86400)} d ago"
    return time.strftime("%d/%m", time.localtime(t))


class Row(QFrame):
    def __init__(self, path, size, mtime, partial, active, pop):
        super().__init__(); self.path = path; self.pop = pop
        self.setObjectName("row"); self.setCursor(Qt.PointingHandCursor)
        h = QHBoxLayout(self); h.setContentsMargins(10, 6, 6, 6); h.setSpacing(8)
        name = os.path.basename(path)
        for ext in PART:
            if partial and name.lower().endswith(ext):
                name = name[: -len(ext)]
        nl = QLabel(); nl.setObjectName("name"); nl.setToolTip(path)
        nl.setText(nl.fontMetrics().elidedText(name, Qt.ElideMiddle, 250)); nl.setMinimumWidth(250)
        v = QVBoxLayout(); v.setSpacing(1); v.addWidget(nl)
        sub = QLabel(active or ("downloading..." if partial else f"{fmt_size(size)}  \u00b7  {fmt_age(mtime)}"))
        sub.setObjectName("sub_on" if (active or partial) else "sub"); v.addWidget(sub)
        h.addLayout(v, 1)
        f = QPushButton("\U0001F4C2"); f.setObjectName("fold"); f.setToolTip("Show in folder"); f.setCursor(Qt.PointingHandCursor)
        f.clicked.connect(self.reveal); h.addWidget(f)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.LeftButton:
            try:
                os.startfile(self.path)
            except OSError:
                self.reveal(); return
            self.pop.close()

    def reveal(self):
        subprocess.Popen(["explorer", "/select,", os.path.normpath(self.path)]); self.pop.close()


class DownloadsPopup(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground); self.setAttribute(Qt.WA_DeleteOnClose)
        self.setStyleSheet(
            "#box{background:#14161c;border:1px solid #333845;border-radius:12px}"
            "QLabel{background:transparent;color:#f2f2f7;font:10pt 'Segoe UI'}"
            "#title{color:#ff9f43;font:bold 10pt 'Segoe UI'}"
            "#sub{color:#8a8f9c;font:8pt 'Segoe UI'} #sub_on{color:#ff9f43;font:8pt 'Segoe UI'}"
            "#row{background:transparent;border-radius:8px} #row:hover{background:#232733}"
            "#fold{background:transparent;border:none;font:11pt 'Segoe UI Emoji';padding:2px 6px;border-radius:6px}"
            "#fold:hover{background:#2e3342}"
            "#foot{background:transparent;border:none;color:#ff9f43;font:9pt 'Segoe UI';padding:6px}"
            "#foot:hover{color:#ffc489}")
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        box = QFrame(); box.setObjectName("box"); outer.addWidget(box)
        self.lay = QVBoxLayout(box); self.lay.setContentsMargins(8, 10, 8, 6); self.lay.setSpacing(1)
        t = QLabel("Recent downloads"); t.setObjectName("title"); t.setContentsMargins(10, 0, 0, 6); self.lay.addWidget(t)

    def fill(self, active=None):
        '''active: {label: status text} from the stats bar circles (in-progress downloads).'''
        active = active or {}
        rows = recent()
        if not rows:
            e = QLabel("Nothing downloaded yet"); e.setObjectName("sub"); e.setContentsMargins(10, 8, 10, 8); self.lay.addWidget(e)
        for path, size, mt, part in rows:
            nm = os.path.basename(path)
            st = next((s for lbl, s in active.items() if lbl and (lbl == nm or nm.startswith(lbl))), None)
            self.lay.addWidget(Row(path, size, mt, part, st, self))
        f = QPushButton("Open Downloads folder"); f.setObjectName("foot"); f.setCursor(Qt.PointingHandCursor)
        f.clicked.connect(lambda: (os.startfile(DL_DIR), self.close())); self.lay.addWidget(f, 0, Qt.AlignHCenter)
        self.setFixedWidth(360); self.adjustSize()

    def closeEvent(self, e):
        _closed_at[0] = time.time(); super().closeEvent(e)

    def show_at(self, gp: QPoint):
        '''gp = global point under the download circle; the popup hangs below it, kept on screen.'''
        scr = self.screen().availableGeometry() if self.screen() else None
        x, y = gp.x() - self.width() // 2, gp.y() + 6
        if scr is not None:
            x = max(scr.left() + 6, min(scr.right() - self.width() - 6, x))
        self.move(x, y); self.setWindowOpacity(0.0); self.show()
        a = QPropertyAnimation(self, b"windowOpacity", self); a.setDuration(160); a.setStartValue(0.0); a.setEndValue(1.0)
        a.setEasingCurve(QEasingCurve.OutCubic); a.start(); self._a = a


def toggle(anchor_global, active=None, parent=None):
    global _pop
    try:
        if _pop is not None and _pop.isVisible():
            _pop.close(); _pop = None; return
    except RuntimeError:
        pass
    if time.time() - _closed_at[0] < 0.3:
        return
    _pop = DownloadsPopup(parent); _pop.fill(active); _pop.show_at(anchor_global)
