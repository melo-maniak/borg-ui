"""Shards (user 2026-12-05): left side pane INSIDE the chat - folders + past chats + search.
Opened / closed by the shard button at the bottom left of the chat bar (Panel.toggle_shards)."""
import os, re, json, datetime
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QPointF, QTimer, Signal, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QColor, QPainterPath, QPen, QFont, QLinearGradient, QFontMetrics
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QScrollArea, QLabel, QPushButton
from glass_ui import HoverAnim, smooth_scrollbar     # one shared progressive hover fade for the whole UI (user 12-10 15:41)


def fade_button(btn, css):
    """Stylesheet button whose hover glow fades in/out instead of popping; css(h) returns the sheet for hover 0..1."""
    btn.setStyleSheet(css(0.0)); btn._hov = HoverAnim(btn, on_change=lambda h: btn.setStyleSheet(css(h)))
    btn.enterEvent = lambda e: (btn._hov.to(1.0), QPushButton.enterEvent(btn, e))
    btn.leaveEvent = lambda e: (btn._hov.to(0.0), QPushButton.leaveEvent(btn, e))

ORANGE, SILVER, WHITE = QColor("#ff9f43"), QColor("#c9ced8"), QColor(235, 238, 244)
ROOT = Path(__file__).resolve().parent
CTX = ROOT / "context"
# Folder colours (user 12-10): add your project folders here (name -> colour).
COLORS = {"Borg app": "#ff9f43", "General": "#dcdcdc"}
HEADBG = {}   # optional header fill per folder, e.g. {"Music": QColor(0, 0, 0, 190)}


# User 12-10: folder order (drag) + folders he creates (own colour) live here.
LAYOUT_FILE = CTX / "shards_layout.json"
SPARE = ["#ff5c8a", "#2ec4d6", "#ffd23f", "#a3e635", "#f97316", "#e879f9", "#60a5fa", "#fb7185"]
# Thin orange scroll bar, rounder + fatter (user 12-10); borg_ui uses the same look for the chat.
SB = ("QScrollBar:vertical{width:12px;background:transparent;margin:4px 1px 4px 1px}"
      "QScrollBar::handle:vertical{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,200,150,0.42),stop:1 rgba(255,159,67,0.26));"
      "border:1px solid rgba(255,215,170,0.45);border-radius:3px;min-height:30px;margin:0 2px}"
      "QScrollBar::handle:vertical:hover,QScrollBar::handle:vertical:pressed{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(255,205,155,0.62),stop:1 rgba(255,159,67,0.42));"
      "border-color:rgba(255,230,195,0.70);border-radius:4px;margin:0 1px}"
      "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0px}"
      "QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical{background:transparent}")  # slim see-through glass bar, rim light, grows a bit on hover (user 12-10 15:39)


def load_layout():
    try:
        d = json.load(open(LAYOUT_FILE, encoding="utf-8"))
        return {"order": list(d.get("order", [])), "colors": dict(d.get("colors", {}))}
    except Exception:
        return {"order": [], "colors": {}}


def save_layout(d):
    try:
        LAYOUT_FILE.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def proj_color(name):
    return QColor(COLORS.get(name) or load_layout()["colors"].get(name, "#ff9f43"))


def shade(c, depth):
    """Same colour, lighter per subfolder level (deeper = closer to white)."""
    k = min(0.6, 0.22 * depth); return QColor(int(c.red() + (255 - c.red()) * k), int(c.green() + (255 - c.green()) * k), int(c.blue() + (255 - c.blue()) * k))


FOLDERS = [("Borg app", "Borg app")]


def shard_path(r, cut):
    """Rectangle with the top-left and bottom-right corners cut off (the shard shape used everywhere)."""
    p = QPainterPath(); p.moveTo(r.left() + cut, r.top()); p.lineTo(r.right(), r.top())
    p.lineTo(r.right(), r.bottom() - cut); p.lineTo(r.right() - cut, r.bottom())
    p.lineTo(r.left(), r.bottom()); p.lineTo(r.left(), r.top() + cut); p.closeSubpath(); return p


def load_chats(path=CTX / "borg_transcript.md"):
    try:
        txt = open(path, encoding="utf-8", errors="replace").read()
    except Exception:
        return []
    parts = re.split(r"^## (\d{4}-\d{2}-\d{2} \d{2}:\d{2})\s*$", txt, flags=re.M)
    turns = []
    for i in range(1, len(parts) - 1, 2):
        try:
            t = datetime.datetime.strptime(parts[i], "%Y-%m-%d %H:%M")
        except Exception:
            continue
        m = re.search(r"\*\*User:\*\*\s*(.+)", parts[i + 1])
        turns.append((t, m.group(1).strip() if m else ""))
    chats, cur = [], []
    for t, u in turns:
        if cur and (t - cur[-1][0]).total_seconds() > 40 * 60:
            chats.append(cur); cur = []
        cur.append((t, u))
    if cur:
        chats.append(cur)
    out = []
    for c in reversed(chats):
        first = next((u for _, u in c if len(u) > 12), c[0][1]) or "(voice chat)"
        low = " ".join(u.lower() for _, u in c)
        proj = ("Ableton" if any(k in low for k in ("ableton", "drum", "clip", "beat", "chord")) else
                "Thesis" if "thesis" in low else "UE5 game" if "unreal" in low else "Borg app")
        out.append(dict(date=c[0][0].strftime("%a %d %b  %H:%M"), when=c[0][0].strftime("%Y-%m-%d %H:%M"),
                        title=first[:60], n=len(c), proj=proj, summary=" / ".join(u[:80] for _, u in c[:3] if u)))
    return out


class Shard(QWidget):
    clicked = Signal(object)

    def __init__(self, chat):
        super().__init__(); self.c, self.sel = chat, False
        self.setFixedHeight(56); self.setCursor(Qt.PointingHandCursor); self.hov = HoverAnim(self)

    @property
    def h(self):
        return self.hov.h

    def enterEvent(self, e):
        self.hov.to(1.0)

    def leaveEvent(self, e):
        self.hov.to(0.0)

    def mousePressEvent(self, e):
        self.clicked.emit(self)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(3, 3, -4, -3); path = QPainterPath(); path.addRoundedRect(r, 10, 10)
        k = max(self.h, 1.0 if self.sel else 0.0)
        p.fillPath(path, QColor(255, 255, 255, int(14 + 22 * k)))
        p.fillPath(path, QColor(255, 159, 67, int(40 * k)))
        rim = QColor(255, int(255 - 96 * k), int(255 - 188 * k), int(40 + 180 * k))   # white rim melts into orange (no flip)
        p.setPen(QPen(rim, 1)); p.drawPath(path)
        f = QFont("Segoe UI", 9); f.setWeight(QFont.DemiBold); p.setFont(f); p.setPen(WHITE)
        p.drawText(QPointF(r.left() + 11, r.top() + 20), QFontMetrics(f).elidedText(self.c["title"], Qt.ElideRight, int(r.width() - 18)))
        f2 = QFont("Segoe UI", 8); p.setFont(f2); p.setPen(SILVER)
        p.drawText(QPointF(r.left() + 11, r.top() + 38), f'{self.c["date"]}   {self.c["n"]} msgs')
        p.setPen(proj_color(self.c["proj"])); w = QFontMetrics(f2).horizontalAdvance(self.c["proj"])
        p.drawText(QPointF(r.right() - w - 11, r.top() + 38), self.c["proj"])


class Folder(QWidget):
    """One project folder. Subfolders open in place (back row), 10 items then 'show all' (user 12-10)."""
    ROW = 28
    HEAD = 38
    LIMIT = 10

    def __init__(self, name, folder, on_open=None):
        super().__init__(); self.name, self.base, self.dir, self.open = name, folder, folder, False
        self.hov = HoverAnim(self)
        self.on_open, self.all, self.rows = on_open, False, []
        self.setCursor(Qt.PointingHandCursor); self.setMouseTracking(True); self._fit()

    def refresh(self):
        try:
            kids = sorted((k for k in self.dir.iterdir() if not k.name.startswith(".")), key=lambda k: (k.is_file(), k.name.lower()))
        except Exception:
            kids = []
        rows = []
        if self.dir != self.base:
            rows.append(("back", None, "\u25c2 back  (" + self.dir.name + ")"))
        shown = kids if self.all else kids[:self.LIMIT]
        rows += [("item", k, ("\u25b8 " if k.is_dir() else "") + k.name) for k in shown]
        if len(kids) > len(shown):
            rows.append(("more", None, f"show all ({len(kids) - len(shown)} more)"))
        if not kids:
            rows.append(("none", None, "(empty - ask Borg to add things)"))
        self.rows = rows; self._fit(self.open); self.update()

    def set_open(self, v):
        if v == self.open:
            return
        self.open = v
        if v:
            self.refresh()
        self._fit(True); self.update()

    def _fit(self, animate=False):
        """Smooth unroll / roll-up of the folder content (user 12-10 15:36)."""
        to = self.HEAD + (self.ROW * max(1, len(self.rows)) if self.open else 0)
        a = getattr(self, "_anim", None)
        if a:
            a.stop()
        if not animate or not self.isVisible():
            self.setFixedHeight(to); return
        a = self._anim = QVariantAnimation(self); a.setDuration(420); a.setEasingCurve(QEasingCurve.OutCubic)
        a.setStartValue(float(self.height())); a.setEndValue(float(to))
        a.valueChanged.connect(lambda v: (self.setFixedHeight(round(v)), self.update())); a.start()

    @property
    def h(self):
        return self.hov.h

    def enterEvent(self, e):
        self.hov.to(1.0)

    def leaveEvent(self, e):
        self.hov.to(0.0)

    def mousePressEvent(self, e):
        y = e.position().y()
        if y < self.HEAD:
            self._press, self._drag = e.position(), False      # decide click vs drag on release / move
            return
        i = int((y - self.HEAD) // self.ROW)
        if not (0 <= i < len(self.rows)):
            return
        kind, k, _ = self.rows[i]
        if kind == "back":
            self.dir, self.all = self.dir.parent, False; self.refresh()
        elif kind == "more":
            self.all = True; self.refresh()
        elif kind == "item" and k.is_dir():
            self.dir, self.all = k, False; self.refresh()       # subfolder opens in place
        elif kind == "item":
            try:
                os.startfile(str(k))      # file -> its default app
            except Exception:
                pass

    def mouseMoveEvent(self, e):
        pr = getattr(self, "_press", None)
        if pr is None or not (e.buttons() & Qt.LeftButton):
            return
        if not self._drag and (e.position() - pr).manhattanLength() > 8:
            self._drag = True; self.setCursor(Qt.ClosedHandCursor)
        if self._drag and getattr(self, "pane", None):
            self.pane.drag_move(self, e.globalPosition().toPoint())

    def mouseReleaseEvent(self, e):
        pr = getattr(self, "_press", None); self._press = None
        if pr is None:
            return
        if getattr(self, "_drag", False):
            self._drag = False; self.setCursor(Qt.PointingHandCursor)
            if getattr(self, "pane", None):
                self.pane.drag_drop(self, e.globalPosition().toPoint())
            return
        self.set_open(not self.open)
        if self.open and self.on_open:
            self.on_open(self)
        if self.open and getattr(self, "pane", None):
            self.pane.glide_to(self)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        col = proj_color(self.name); H = self.HEAD
        if getattr(self, "_drag", False):
            p.setOpacity(0.55)
        hp = QPainterPath(); hp.addRoundedRect(QRectF(2, 3, self.width() - 6, H - 6), 9, 9)
        p.fillPath(hp, HEADBG.get(self.name, QColor(col.red(), col.green(), col.blue(), 45)))
        if self.h > 0.01:
            p.fillPath(hp, QColor(255, 255, 255, int(26 * self.h)))
        p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), int(110 + 90 * max(self.h, 1.0 if self.open else 0.0))), 1.2)); p.drawPath(hp)
        f = QFont("Segoe UI", 11); f.setWeight(QFont.DemiBold); p.setFont(f)
        cx, cy = 17, H / 2; dia = QPainterPath(); dia.moveTo(cx, cy - 6); dia.lineTo(cx + 5, cy); dia.lineTo(cx, cy + 6); dia.lineTo(cx - 5, cy); dia.closeSubpath()
        p.setPen(QPen(col, 1.4))
        if self.open:
            p.fillPath(dia, col)
        p.drawPath(dia); p.setPen(WHITE); p.drawText(QPointF(32, H / 2 + 6), self.name)
        p.setPen(SILVER); p.drawText(QPointF(self.width() - 22, H / 2 + 6), "-" if self.open else "+")
        if self.open:
            try:
                depth = len(self.dir.relative_to(self.base).parts)
            except Exception:
                depth = 0
            sub = shade(col, depth + 1); ind = 12 * depth
            p.setFont(QFont("Segoe UI", 10))
            fm = p.fontMetrics()
            for i, (kind, k, t) in enumerate(self.rows):
                y = H + self.ROW * i + 19
                vis = (self.height() - (H + self.ROW * i)) / self.ROW      # rows fade in as they unroll
                if vis <= 0:
                    break
                p.setOpacity(min(1.0, vis) ** 1.5)
                p.setPen(QPen(QColor(sub.red(), sub.green(), sub.blue(), 120), 1)); p.drawLine(QPointF(17 + ind, y - 22), QPointF(17 + ind, y - 5)); p.drawLine(QPointF(17 + ind, y - 5), QPointF(27 + ind, y - 5))
                p.setPen(col if kind in ("back", "more") else sub if (k is not None and k.is_dir()) else SILVER)
                p.drawText(QPointF(33 + ind, y), fm.elidedText(t, Qt.ElideRight, self.width() - 40 - ind))


class GroupHead(QLabel):
    """Clickable date header (Today / This week / Older) that folds its chats."""
    def __init__(self, name, pane):
        super().__init__(); self.name, self.pane, self.folded, self.n = name, pane, False, 0
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("color:#ff9f43;font:bold 7.5pt 'Segoe UI';letter-spacing:1px;padding:6px 2px 2px 2px;background:transparent")
        self._txt()

    def _txt(self):
        self.setText(("\u25b8 " if self.folded else "\u25be ") + f"{self.name}  ({self.n})")

    def mousePressEvent(self, e):
        self.folded = not self.folded; self._txt(); self.pane.filter(self.pane.search.text())


class ShardsPane(QWidget):
    """Child of the chat panel; Panel slides it in/out from the left edge (no own window)."""
    W = 300

    def __init__(self, panel):
        super().__init__(panel); self.panel, self._mt = panel, None
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 10, 10, 10); lay.setSpacing(6)
        t = QLabel("SHARDS"); f = QFont("Segoe UI", 13); f.setWeight(QFont.Bold); f.setLetterSpacing(QFont.AbsoluteSpacing, 4)
        t.setFont(f); t.setStyleSheet("color:#ff9f43;background:transparent"); lay.addWidget(t)
        self.search = QLineEdit(); self.search.setPlaceholderText("Search shards...")
        self.search.setStyleSheet("QLineEdit{background:rgba(255,255,255,0.08);color:#ebeef4;border:1px solid rgba(255,255,255,0.18);"
                                  "border-radius:10px;padding:5px 9px;font:9pt 'Segoe UI'}QLineEdit:focus{border-color:#ff9f43}")
        self.search.textChanged.connect(self.filter); lay.addWidget(self.search)
        sc = QScrollArea(); sc.setWidgetResizable(True); sc.setFrameShape(QScrollArea.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        sc.setStyleSheet("QScrollArea{background:transparent}" + SB); smooth_scrollbar(sc.verticalScrollBar())   # fades, no pop
        body = QWidget(); body.setStyleSheet("background:transparent"); bl = QVBoxLayout(body)
        bl.setContentsMargins(0, 0, 4, 0); bl.setSpacing(4)       # whole pane scrolls as one (user 12-10)
        hrow = QWidget(); hrow.setStyleSheet("background:transparent"); hl = QHBoxLayout(hrow); hl.setContentsMargins(0, 0, 6, 0)
        hl.addWidget(self._head("FOLDERS")); hl.addStretch()
        self.addb = QPushButton("+"); self.addb.setCursor(Qt.PointingHandCursor); self.addb.setFixedSize(24, 22)
        self.addb.setToolTip("New folder")
        fade_button(self.addb, lambda h: f"QPushButton{{color:#ff9f43;background:rgba(255,159,67,{int(22 + 48 * h)});border:1px solid rgba(255,159,67,0.55);"
                                         "border-radius:8px;font:bold 11pt 'Segoe UI';padding:0 0 2px 0}")
        self.addb.clicked.connect(self._ask_new); hl.addWidget(self.addb); bl.addWidget(hrow)
        self.newbox = QLineEdit(); self.newbox.setPlaceholderText("New folder name, then Enter (Esc = cancel)")
        self.newbox.setStyleSheet("QLineEdit{background:rgba(255,255,255,0.10);color:#ebeef4;border:1px solid #ff9f43;"
                                  "border-radius:10px;padding:5px 9px;font:9pt 'Segoe UI'}")
        self.newbox.returnPressed.connect(self._make_new); self.newbox.hide(); bl.addWidget(self.newbox)
        self.newbox.installEventFilter(self)
        names = [n for _, n in FOLDERS]
        extra = []
        try:
            extra = [(d.name, d.name) for d in sorted((CTX / "projects").iterdir()) if d.is_dir() and d.name not in names]
        except Exception:
            pass
        self.folders = [Folder(lbl, CTX / "projects" / d, self._one_open) for lbl, d in FOLDERS + extra]
        order = load_layout()["order"]          # his saved order; unknown folders keep their place at the end
        pos = {id(f): n for n, f in enumerate(self.folders)}; self.folders.sort(key=lambda f: order.index(f.name) if f.name in order else len(order) + pos[id(f)])
        self.bl, self.fstart = bl, bl.count()
        for fo in self.folders:
            fo.pane = self; bl.addWidget(fo)
        self.dropline = QWidget(body); self.dropline.setFixedHeight(3); self.dropline.hide()
        self.dropline.setStyleSheet("background:#ff9f43;border-radius:1px")
        self.chead = self._head("PAST CHATS"); bl.addWidget(self.chead)
        cbox = QWidget(); cbox.setStyleSheet("background:transparent"); self.vl = QVBoxLayout(cbox)
        self.vl.setContentsMargins(0, 0, 0, 0); self.vl.setSpacing(1); bl.addWidget(cbox); bl.addStretch()
        sc.setWidget(body); lay.addWidget(sc, 1); self.scroll = sc
        self.detail = QLabel(""); self.detail.setWordWrap(True); self.detail.hide()
        self.detail.setStyleSheet("color:#c9ced8;font:8.5pt 'Segoe UI';padding:4px;background:transparent"); lay.addWidget(self.detail)
        self.cont = QPushButton("Continue this chat"); self.cont.setCursor(Qt.PointingHandCursor); self.cont.hide()
        fade_button(self.cont, lambda h: f"QPushButton{{color:#ff9f43;background:rgba(255,159,67,{int(25 + 35 * h)});border:1px solid rgba(255,159,67,0.7);border-radius:10px;"
                                         "padding:6px;font:bold 9pt 'Segoe UI'}")
        self.cont.clicked.connect(self._continue); lay.addWidget(self.cont)
        self.shards, self.heads, self.cur = [], [], None
        self.hide()

    def _head(self, s):
        l = QLabel(s); l.setStyleSheet("color:#8a909c;font:bold 7.5pt 'Segoe UI';letter-spacing:2px;padding-top:4px;background:transparent"); return l

    def reload(self):
        """Re-read the chat history only when it changed (cheap when opened again)."""
        try:
            mt = (CTX / "borg_transcript.md").stat().st_mtime
        except Exception:
            mt = 0
        if mt == self._mt:
            return
        self._mt = mt
        for w in self.shards + self.heads:
            w.setParent(None); w.deleteLater()
        self.shards, self.heads = [], []
        chats = load_chats()
        today = datetime.date.today(); groups = {}
        for c in chats:
            d = datetime.datetime.strptime(c["when"], "%Y-%m-%d %H:%M").date()
            g = "TODAY" if d == today else "THIS WEEK" if (today - d).days < 7 else "OLDER"
            groups.setdefault(g, []).append(c)
        for g in ("TODAY", "THIS WEEK", "OLDER"):
            if g not in groups:
                continue
            h = GroupHead(g, self); h.n = len(groups[g]); h.folded = g == "OLDER"; h._txt()
            self.vl.addWidget(h); self.heads.append(h)
            for c in groups[g]:
                s = Shard(c); s.grp = h; s.clicked.connect(self.pick); self.vl.addWidget(s); self.shards.append(s)
        self.chead.setText(f"PAST CHATS  ({len(chats)})"); self.filter(self.search.text())

    # ---- folder order by drag (user 12-10) ----
    def _drop_index(self, fo, gpos):
        y = fo.parentWidget().mapFromGlobal(gpos).y()
        others = [f for f in self.folders if f is not fo]
        i = sum(1 for f in others if y > f.y() + f.height() / 2)
        return i, others

    def drag_move(self, fo, gpos):
        i, others = self._drop_index(fo, gpos)
        if not others:
            return
        ly = others[i].y() - 3 if i < len(others) else others[-1].y() + others[-1].height() + 1
        self.dropline.setGeometry(4, int(ly), fo.parentWidget().width() - 14, 3); self.dropline.show(); self.dropline.raise_()

    def drag_drop(self, fo, gpos):
        i, others = self._drop_index(fo, gpos); self.dropline.hide()
        others.insert(i, fo); self.folders = others
        for f in self.folders:
            self.bl.removeWidget(f)
        for n, f in enumerate(self.folders):
            self.bl.insertWidget(self.fstart + n, f)
        d = load_layout(); d["order"] = [f.name for f in self.folders]; save_layout(d)

    # ---- new folder from the + (user 12-10) ----
    def _ask_new(self):
        self.newbox.setVisible(not self.newbox.isVisible())
        if self.newbox.isVisible():
            self.newbox.clear(); self.newbox.setFocus()

    def eventFilter(self, o, e):
        if o is self.newbox and e.type() == e.Type.KeyPress and e.key() == Qt.Key_Escape:
            self.newbox.hide(); return True
        return super().eventFilter(o, e)

    def _make_new(self):
        name = re.sub(r'[<>:"/\\|?*]+', "", self.newbox.text()).strip()[:40]
        self.newbox.hide()
        if not name or any(f.name.lower() == name.lower() for f in self.folders):
            return
        try:
            (CTX / "projects" / name).mkdir(parents=True, exist_ok=True)
        except Exception:
            return
        d = load_layout(); used = set(COLORS.values()) | set(d["colors"].values())
        d["colors"][name] = next((c for c in SPARE if c not in used), SPARE[len(d["colors"]) % len(SPARE)])
        try:                                   # so Borg can file chats on this topic into the new folder
            tf = CTX / "projects" / "topics.json"; t = json.load(open(tf, encoding="utf-8-sig"))
            t.setdefault(name.lower(), name); tf.write_text(json.dumps(t, indent=1, ensure_ascii=False), encoding="utf-8")
        except Exception:
            pass
        fo = Folder(name, CTX / "projects" / name, self._one_open); fo.pane = self
        self.folders.append(fo); self.bl.insertWidget(self.fstart + len(self.folders) - 1, fo)
        d["order"] = [f.name for f in self.folders]; save_layout(d)

    def glide_to(self, fo):
        """Open folder glides to the top of the pane while it unrolls (user 12-10 15:36)."""
        sb = self.scroll.verticalScrollBar(); start = sb.value()
        a = getattr(self, "_glide", None)
        if a:
            a.stop()
        a = self._glide = QVariantAnimation(self); a.setDuration(480); a.setEasingCurve(QEasingCurve.InOutCubic)
        a.setStartValue(0.0); a.setEndValue(1.0)
        a.valueChanged.connect(lambda v: sb.setValue(round(start + (max(0, fo.y() - 2) - start) * v))); a.start()

    def _one_open(self, fo):
        """Only one folder open at a time (user 12-10)."""
        for o in self.folders:
            if o is not fo:
                o.set_open(False)

    def filter(self, t):
        t = t.lower()
        for s in self.shards:
            hit = not t or t in (s.c["title"] + s.c["summary"] + s.c["proj"] + s.c["date"]).lower()
            s.setVisible(hit and (bool(t) or not s.grp.folded))   # searching ignores folding
        for h in self.heads:
            h.setVisible(any(s.grp is h and (not s.isHidden() or (h.folded and not t)) for s in self.shards))

    def pick(self, s):
        for o in self.shards:
            o.sel = o is s; o.update()
        self.cur = s.c; self.detail.setText(s.c["summary"] or "(no text)"); self.detail.show(); self.cont.show()

    def _continue(self):
        c = self.cur
        if not c:
            return
        b = self.panel.box
        b.setText(f'Continue our chat from {c["when"]} ("{c["title"][:50]}"): read context\\borg_transcript.md around that time, recap in 2 sentences, then carry on.')
        b.setFocus()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1); path = QPainterPath(); path.addRoundedRect(r, 14, 14)
        p.fillPath(path, QColor(255, 135, 40, 46))                      # warm orange tint over the chat's own glass
        sh = QLinearGradient(0, 0, 0, r.height() * 0.45); sh.setColorAt(0, QColor(255, 255, 255, 22)); sh.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(path, sh)
        rim = QLinearGradient(r.topLeft(), r.bottomRight())
        rim.setColorAt(0, QColor(255, 210, 160, 150)); rim.setColorAt(0.35, QColor(255, 190, 130, 40))
        rim.setColorAt(0.7, QColor(255, 190, 130, 22)); rim.setColorAt(1, QColor(255, 170, 100, 80))
        p.setPen(QPen(rim, 1.3)); p.drawPath(path)