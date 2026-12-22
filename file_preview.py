"""In-app file preview + pasted attachments (bugs.md B25, Helper 1 2026-12-05).
PreviewPanel = smoky-glass overlay over the chat text INSIDE the chat window (slides + fades in, X, 'Open in app'):
images scaled, video / audio playable (QtMultimedia; video frames painted from a QVideoSink - a native video window would
stay blank inside the translucent chat window), PDF via QtPdf when installed, text/code/csv/md as text, folders as a list,
anything else (Word, Excel...) = Windows shell thumbnail (IShellItemImageFactory) + file info. Content is built only when
opened (after the slide-in, so the animation stays ~60 fps) and destroyed on close (media stops). A short small chat glides
taller for the preview and back to its size afterwards."""
import re
import os, time, ctypes, threading
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QObject, Signal, QRect, QRectF, QPointF, QUrl, QVariantAnimation, QEasingCurve, QEvent, QFileInfo
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap, QImage, QPen, QLinearGradient, QFontMetrics, QMovie
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPlainTextEdit, QListWidget, QListWidgetItem,
                               QSlider, QGraphicsOpacityEffect, QFileIconProvider, QSizePolicy, QStyle)
import glass_ui

IMG = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".ico", ".tif", ".tiff", ".svg")
VID = (".mp4", ".mov", ".mkv", ".avi", ".webm", ".wmv", ".m4v", ".mpg", ".mpeg")
AUD = (".wav", ".mp3", ".flac", ".aif", ".aiff", ".ogg", ".m4a", ".wma", ".aac", ".opus")
TXT = (".txt", ".md", ".py", ".pyw", ".json", ".csv", ".tsv", ".log", ".ini", ".cfg", ".conf", ".toml", ".yaml", ".yml", ".xml",
       ".html", ".htm", ".css", ".js", ".mjs", ".ts", ".tsx", ".jsx", ".c", ".h", ".cpp", ".hpp", ".cs", ".java", ".rs", ".go",
       ".ps1", ".psm1", ".bat", ".cmd", ".sh", ".sql", ".lua", ".srt", ".vtt", ".gitignore", ".env", ".uproject", ".usf")
SCROLL = ("QScrollBar:vertical{width:6px;background:transparent}"
          "QScrollBar::handle:vertical{background:rgba(255,255,255,0.25);border-radius:3px}"
          "QScrollBar::add-line,QScrollBar::sub-line{height:0;width:0}"
          "QScrollBar:horizontal{height:6px;background:transparent}"
          "QScrollBar::handle:horizontal{background:rgba(255,255,255,0.25);border-radius:3px}")


def kind(f):
    if os.path.isdir(f):
        return "folder"
    e = os.path.splitext(f)[1].lower()
    if e in IMG:
        return "image"
    if e in VID:
        return "video"
    if e in AUD:
        return "audio"
    if e == ".pdf":
        return "pdf"
    if e in TXT:
        return "text"
    try:                      # unknown extension: small file without NUL bytes = text
        if os.path.getsize(f) < 2_000_000:
            with open(f, "rb") as fh:
                b = fh.read(4096)
            if b and b"\0" not in b:
                return "text"
    except OSError:
        pass
    return "other"


def human_size(n):
    for u in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "bytes" else f"{n:.1f} {u}"
        n /= 1024.0


def file_info(f):
    try:
        st = os.stat(f); fi = QFileInfo(f); dot = " \u00b7 "
        typ = QFileIconProvider().type(fi) or (os.path.splitext(f)[1].upper().lstrip(".") + " file")
        when = time.strftime('%Y-%m-%d %H:%M', time.localtime(st.st_mtime))
        if os.path.isdir(f):
            try:
                n = len(os.listdir(f))
            except OSError:
                n = 0
            return f"{typ}{dot}{n} items{dot}{when}"
        return f"{typ}{dot}{human_size(st.st_size)}{dot}{when}"
    except OSError:
        return ""


# ---------------- clipboard ----------------
def clipboard_files(md, folder):
    """Paste (B25): Explorer copy (file URLs) -> those paths; a screenshot / copied picture -> saved as PNG in `folder`.
    None = nothing file-like: paste it as normal text."""
    if md is None:
        return None
    try:
        if md.hasUrls():
            loc = [os.path.normpath(u.toLocalFile()) for u in md.urls() if u.isLocalFile()]
            loc = [f for f in loc if f and os.path.exists(f)]
            if loc:
                return loc
        t = md.text().strip() if md.hasText() else ""
        if t and re.fullmatch(r"(blob:|https?://|data:)\S*", t):       # browser 'Copy image' (WhatsApp...): its text is only the link
            t = ""
        if md.hasImage() and not t:   # Word/Excel text copies carry a picture too: text wins
            img = md.imageData()
            if isinstance(img, QPixmap):
                img = img.toImage()
            if not isinstance(img, QImage) or img.isNull():
                return None
            folder = Path(folder); folder.mkdir(parents=True, exist_ok=True)
            stem = time.strftime("pasted_%Y%m%d_%H%M%S"); f = folder / f"{stem}.png"; n = 1
            while f.exists():
                f = folder / f"{stem}_{n}.png"; n += 1
            if img.save(str(f), "PNG"):
                return [str(f)]
    except Exception:
        pass
    return None



def thumb_file(f, folder, px=120):
    """Small cached preview PNG of any file (user 2026-12-07: see what was pasted): pictures scaled, Word/Excel/PDF/...
    = the Explorer thumbnail. Returns (png_path, w, h) or None. Made once per file version, then read from the cache."""
    try:
        import hashlib
        st = os.stat(f)
        key = hashlib.md5(f"{os.path.normcase(f)}|{st.st_mtime_ns}|{px}".encode("utf-8", "replace")).hexdigest()[:16]
        folder = Path(folder); out = folder / f"{key}.png"
        if out.exists():
            im = QImage(str(out))
            if not im.isNull():
                return str(out), im.width(), im.height()
        im = QImage(f) if kind(f) == "image" else None
        if im is None or im.isNull():
            im = shell_thumb(f, max(256, px * 2))
        if im is None or im.isNull():
            return None
        im = im.scaled(px, px, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        folder.mkdir(parents=True, exist_ok=True)
        if im.save(str(out), "PNG"):
            return str(out), im.width(), im.height()
    except Exception:
        pass
    return None

# ---------------- Windows shell thumbnail (Word/Excel/PDF/... previews as Explorer shows them) ----------------
class _GUID(ctypes.Structure):
    _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort), ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]


class _SIZE(ctypes.Structure):
    _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]


def shell_thumb(path, px=512):
    """QImage of the Explorer thumbnail (or big icon) of any file; None if it fails. Safe in a worker thread."""
    from ctypes import c_void_p, POINTER, byref
    ole = ctypes.windll.ole32; init = ole.CoInitializeEx(None, 2)
    p = c_void_p(); hb = c_void_p()
    try:
        iid = _GUID(); ole.CLSIDFromString("{bcc18b79-ba16-442f-80c4-8a59c30c463b}", byref(iid))   # IShellItemImageFactory
        f = ctypes.windll.shell32.SHCreateItemFromParsingName
        f.argtypes = [ctypes.c_wchar_p, c_void_p, POINTER(_GUID), POINTER(c_void_p)]; f.restype = ctypes.c_long
        if f(os.path.abspath(path), None, byref(iid), byref(p)) != 0 or not p.value:
            return None
        vt = ctypes.cast(p, POINTER(POINTER(c_void_p)))[0]
        get = ctypes.WINFUNCTYPE(ctypes.c_long, c_void_p, _SIZE, ctypes.c_int, POINTER(c_void_p))(vt[3])
        if get(p, _SIZE(px, px), 0, byref(hb)) != 0 or not hb.value:
            return None
        img = QImage.fromHBITMAP(hb.value)
        return img.copy() if img is not None and not img.isNull() else None
    except Exception:
        return None
    finally:
        try:
            if hb.value:
                ctypes.windll.gdi32.DeleteObject(hb)
            if p.value:
                vt = ctypes.cast(p, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]
                ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vt[2])(p)
        except Exception:
            pass
        if init in (0, 1):
            ole.CoUninitialize()


# ---------------- non-modal '+' file window helpers ----------------
def find_dialog(title):
    """HWND of our own visible top-level window with this title (the native file dialog), or 0."""
    U = ctypes.windll.user32; pid = os.getpid(); found = []
    PROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(h, _):
        wp = ctypes.c_ulong(); U.GetWindowThreadProcessId(ctypes.c_void_p(h), ctypes.byref(wp))
        if wp.value == pid and U.IsWindowVisible(ctypes.c_void_p(h)):
            b = ctypes.create_unicode_buffer(256); U.GetWindowTextW(ctypes.c_void_p(h), b, 256)
            if b.value == title:
                found.append(h); return False
        return True
    U.EnumWindows(PROC(cb), 0)
    return found[0] if found else 0


def place_beside(hwnd, owner_hwnd):
    """Put the file window next to the chat (left if there is room, else right) and keep it above the topmost chat, so
    files can be dragged from it into the chat while it stays open."""
    class R(ctypes.Structure):
        _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long), ("r", ctypes.c_long), ("b", ctypes.c_long)]
    U = ctypes.windll.user32; a, d = R(), R()
    U.GetWindowRect(ctypes.c_void_p(owner_hwnd), ctypes.byref(a)); U.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(d))
    w, h = d.r - d.l, d.b - d.t; sw, sh = U.GetSystemMetrics(0), U.GetSystemMetrics(1)
    x = a.l - w - 8 if a.l - w - 8 >= 0 else min(sw - w, a.r + 8)
    y = max(0, min(sh - h - 40, a.t))
    U.SetWindowPos(ctypes.c_void_p(hwnd), ctypes.c_void_p(-1), int(x), int(y), 0, 0, 0x0001 | 0x0040)   # TOPMOST, NOSIZE|SHOWWINDOW
    return int(x), int(y), w, h


# ---------------- small glass widgets ----------------
class GBtn(glass_ui.GlassButton):
    """Shared glass button (Helper 2's GlassButton) with the few glyphs the preview needs."""
    def __init__(self, icon, tip, fn, size=28):
        self.icon = icon; super().__init__(tip, fn, size)

    def set_icon(self, icon):
        self.icon = icon; self.update()

    def paint_glyph(self, p, c, s, col):
        p.setPen(QPen(col, max(1.4, 1.8 * s), Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush)
        x, y = c.x(), c.y()
        if self.icon == "close":
            d = 5.5 * s; p.drawLine(QPointF(x - d, y - d), QPointF(x + d, y + d)); p.drawLine(QPointF(x - d, y + d), QPointF(x + d, y - d))
        elif self.icon == "play":
            d = 6.5 * s; path = QPainterPath(QPointF(x - d * 0.7, y - d)); path.lineTo(x + d, y); path.lineTo(x - d * 0.7, y + d); path.closeSubpath()
            p.setBrush(col); p.drawPath(path)
        elif self.icon == "pause":
            d = 6 * s; p.setBrush(col); p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x - d * 0.85, y - d, d * 0.6, 2 * d), 1.5, 1.5); p.drawRoundedRect(QRectF(x + d * 0.25, y - d, d * 0.6, 2 * d), 1.5, 1.5)
        elif self.icon == "back":
            d = 5.5 * s; p.drawPolyline([QPointF(x + d * 0.4, y - d), QPointF(x - d * 0.6, y), QPointF(x + d * 0.4, y + d)])


class SeekSlider(QSlider):
    """Orange seek bar: a click jumps straight to that spot (not page steps), drag scrubs."""
    seek = Signal(int)

    def __init__(self):
        super().__init__(Qt.Horizontal); self.setCursor(Qt.PointingHandCursor); self.setFocusPolicy(Qt.NoFocus)
        self.setStyleSheet("QSlider{background:transparent;min-height:18px}"
                           "QSlider::groove:horizontal{height:4px;background:rgba(255,255,255,0.16);border-radius:2px}"
                           "QSlider::sub-page:horizontal{background:#ff9f43;border-radius:2px}"
                           "QSlider::handle:horizontal{width:12px;height:12px;margin:-4px 0;border-radius:6px;background:#ffd2a6}")
        self.sliderMoved.connect(self.seek.emit)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.maximum() > 0:
            v = QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(e.position().x()) - 6, max(1, self.width() - 12))
            self.setValue(v); self.seek.emit(v)
        super().mousePressEvent(e)


class ImageView(QWidget):
    """Picture scaled to fit (smooth, aspect kept); rescaled once after a resize settles (no per-frame smooth scaling)."""
    def __init__(self, img=None, path=None):
        super().__init__(); self.src = None; self.scaled = None; self.movie = None
        self._rt = QTimer(self); self._rt.setSingleShot(True); self._rt.timeout.connect(self._rescale)
        if path and path.lower().endswith(".gif"):
            self.movie = QMovie(path, parent=self); self.movie.frameChanged.connect(lambda _=0: self._set(self.movie.currentImage(), False))
            self.movie.start()
        elif img is not None:
            self._set(img)
        elif path:
            self._set(QImage(path))

    def _set(self, img, smooth=True):
        self.src = img if img is not None and not img.isNull() else None
        self._rescale(fast=not smooth)

    def ok(self):
        return self.src is not None

    def _rescale(self, fast=False):
        if self.src is None or self.width() < 4 or self.height() < 4:
            self.scaled = None
        else:
            sw, sh = self.width(), self.height()
            if self.src.width() <= sw and self.src.height() <= sh and self.src.width() >= 96:
                self.scaled = self.src            # small picture: real size (no blur)
            else:
                self.scaled = self.src.scaled(sw, sh, Qt.KeepAspectRatio, Qt.FastTransformation if fast else Qt.SmoothTransformation)
        self.update()

    def resizeEvent(self, e):
        self._rt.start(40)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.SmoothPixmapTransform)
        im = self.scaled if self.scaled is not None else self.src
        if im is None:
            p.setPen(QColor(255, 255, 255, 120)); p.drawText(self.rect(), Qt.AlignCenter, "No preview"); return
        k = min(1.0, self.width() / max(1, im.width()), self.height() / max(1, im.height()))
        tgt = QRectF(0, 0, im.width() * k, im.height() * k); tgt.moveCenter(QRectF(self.rect()).center()); p.drawImage(tgt, im)


class VideoScreen(QWidget):
    """Video frames painted by QPainter (no native child window: the chat window is translucent/layered)."""
    def __init__(self):
        super().__init__(); self.img = None; self.setMinimumHeight(60); self.frames = 0

    def set_frame(self, fr):
        try:
            im = fr.toImage()
        except Exception:
            return
        if not im.isNull():
            self.img = im; self.frames += 1; self.update()

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.SmoothPixmapTransform); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect())
        if self.img is None:
            p.setPen(QColor(255, 255, 255, 110)); p.drawText(self.rect(), Qt.AlignCenter, "Loading video..."); return
        k = min(r.width() / self.img.width(), r.height() / self.img.height()); t = QRectF(0, 0, self.img.width() * k, self.img.height() * k)
        t.moveCenter(r.center()); path = QPainterPath(); path.addRoundedRect(t, 8, 8); p.setClipPath(path); p.drawImage(t, self.img)


class AudioArt(QWidget):
    """Audio: a soft glass disc with a note (static: no idle animation cost)."""
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = min(self.width(), self.height()) * 0.36; c = QPointF(self.width() / 2, self.height() / 2)
        if r < 8:
            return
        glass_ui.paint_glass_disc(p, c, r, 0.3, 0.55)
        s = r / 40.0; col = QColor(255, 210, 166); p.setPen(QPen(col, 3 * s, Qt.SolidLine, Qt.RoundCap)); p.setBrush(col)
        p.drawEllipse(QPointF(c.x() - 8 * s, c.y() + 12 * s), 6 * s, 5 * s)
        p.drawLine(QPointF(c.x() - 2.5 * s, c.y() + 12 * s), QPointF(c.x() - 2.5 * s, c.y() - 16 * s))
        p.drawLine(QPointF(c.x() - 2.5 * s, c.y() - 16 * s), QPointF(c.x() + 10 * s, c.y() - 10 * s))


class MediaView(QWidget):
    """Video / audio player: picture (or disc), glass play/pause, orange seek bar, time."""
    def __init__(self, path, video):
        super().__init__()
        from PySide6.QtMultimedia import QMediaPlayer, QAudioOutput
        self.player = QMediaPlayer(self); self.audio = QAudioOutput(self); self.player.setAudioOutput(self.audio)
        lay = QVBoxLayout(self); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        self.video = video; self._peek = video
        if video:
            from PySide6.QtMultimedia import QVideoSink
            self.screen = VideoScreen(); self.sink = QVideoSink(self); self.player.setVideoSink(self.sink)
            self.sink.videoFrameChanged.connect(self._frame)
        else:
            self.screen = AudioArt()
        lay.addWidget(self.screen, 1)
        row = QHBoxLayout(); row.setSpacing(8)
        self.play_b = GBtn("play", "Play / pause", self.toggle, 30); row.addWidget(self.play_b)
        self.slider = SeekSlider(); self.slider.seek.connect(self.player.setPosition); row.addWidget(self.slider, 1)
        self.time = QLabel("0:00 / 0:00"); self.time.setStyleSheet("color:#d6d8e0;font:8.5pt 'Segoe UI';background:transparent"); row.addWidget(self.time)
        lay.addLayout(row)
        self.player.durationChanged.connect(self._dur); self.player.positionChanged.connect(self._pos)
        self.player.playbackStateChanged.connect(self._state); self.player.errorOccurred.connect(self._err)
        if video:
            self.audio.setMuted(True)       # first frame as a still picture: play muted, pause on the first frame
        self.player.setSource(QUrl.fromLocalFile(path))
        if video:
            self.player.play()

    @staticmethod
    def _fmt(ms):
        s = int(ms // 1000); return f"{s // 60}:{s % 60:02d}"

    def _frame(self, fr):
        self.screen.set_frame(fr)
        if self._peek:
            self._peek = False; self.player.pause(); self.player.setPosition(0); self.audio.setMuted(False); self._state(self.player.playbackState())

    def _dur(self, d):
        self.slider.setRange(0, int(d)); self._pos(self.player.position())

    def _pos(self, ms):
        if not self.slider.isSliderDown():
            self.slider.blockSignals(True); self.slider.setValue(int(ms)); self.slider.blockSignals(False)
        self.time.setText(f"{self._fmt(ms)} / {self._fmt(self.player.duration())}")

    def _state(self, st):
        pl = self.playing(); self.play_b.set_icon("pause" if pl else "play"); self.play_b.on = pl; self.play_b.update()

    def _err(self, *a):
        self.time.setText("can't play this here - 'Open in app'")

    def playing(self):
        from PySide6.QtMultimedia import QMediaPlayer
        return self.player.playbackState() == QMediaPlayer.PlayingState and not self._peek

    def toggle(self):
        if self._peek:
            self._peek = False; self.audio.setMuted(False); self.player.setPosition(0); self.player.play(); return
        if self.playing():
            self.player.pause()
        else:
            self.player.play()

    def stop(self):
        try:
            self.player.stop(); self.player.setSource(QUrl())
        except Exception:
            pass


class _Thumb(QObject):
    done = Signal(object)


# ---------------- the preview panel ----------------
class PreviewPanel(QWidget):
    """Glass preview over the chat text (child of the chat window -> drops / chat bar keep working under it)."""
    NEED = 300          # px of preview height wanted; a shorter small chat glides taller first

    def __init__(self, panel, hires=None, open_fn=None):
        super().__init__(panel)
        self.panel, self.hires, self.open_fn = panel, hires or (lambda on: None), open_fn or os.startfile
        self.path, self.kind, self.body, self.back, self._an, self._ft = None, None, None, [], None, []
        self._grown = None          # (chat rect before, grown rect)
        self.hide()
        lay = QVBoxLayout(self); lay.setContentsMargins(14, 10, 10, 12); lay.setSpacing(8)
        top = QHBoxLayout(); top.setSpacing(6)
        self.back_b = GBtn("back", "Back to the folder", self.go_back, 26); self.back_b.hide(); top.addWidget(self.back_b, 0, Qt.AlignVCenter)
        col = QVBoxLayout(); col.setSpacing(0)
        self.name = QLabel(); self.name.setStyleSheet("color:#ffffff;font:600 10pt 'Segoe UI';background:transparent")
        self.info = QLabel(); self.info.setStyleSheet("color:#b9bcc6;font:8.5pt 'Segoe UI';background:transparent")
        for l in (self.name, self.info):
            l.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred); l.setMinimumWidth(0)
        col.addWidget(self.name); col.addWidget(self.info); top.addLayout(col, 1)
        self.open_b = glass_ui.GlassButton("Open this file in its normal app", self.open_external, text="Open in app", font_pt=9)
        self.close_b = GBtn("close", "Close preview", self.close_preview, 28)
        top.addWidget(self.open_b, 0, Qt.AlignVCenter); top.addWidget(self.close_b, 0, Qt.AlignVCenter)
        lay.addLayout(top)
        self.slot = QVBoxLayout(); self.slot.setContentsMargins(0, 0, 0, 0); lay.addLayout(self.slot, 1)
        for w in (panel.text, getattr(panel, "hview", None), getattr(panel, "lview", None), panel.box, getattr(panel, "chips", None)):
            if w is not None:
                w.installEventFilter(self)

    # -- geometry: between the tab bar and the file cards / chat bar (follows size changes, never during the glide) --
    def target(self):
        """Everything between the tab bar and the file cards / chat bar (chat text + status rows): big enough to preview even
        when the chat text itself is short. None while the chat is mid-glide (content hidden)."""
        p = self.panel
        if getattr(p, "_frozen", False) or not p.tabbar.isVisible():
            return None
        top = p.tabbar.geometry().bottom() + 6
        lows = [w.geometry().top() for w in (getattr(p, "chips", None), p.box, getattr(p, "orb", None)) if w is not None and w.isVisible()]
        # (ends above the status row: the docked sphere sits there and would cover the preview's play button)
        bot = (min(lows) if lows else p.height() - 10) - 6
        m = p.layout().contentsMargins()
        r = QRect(m.left() - 2, top, p.width() - m.left() - m.right() + 4, bot - top)
        return r if r.width() > 120 and r.height() > 60 else None

    def eventFilter(self, w, e):
        if e.type() in (QEvent.Resize, QEvent.Move, QEvent.Show) and self.isVisible() and self._an is None \
                and not getattr(self.panel, "_frozen", False):
            QTimer.singleShot(0, self.place)
        return False

    def place(self):
        r = self.target()
        if r is not None and self._an is None:
            self.setGeometry(r); self.raise_()

    # -- open / close --
    def show_file(self, f, push=False):
        f = os.path.normpath(f)
        if push and self.path:
            self.back.append(self.path)
        elif not push:
            self.back = []
        self.back_b.setVisible(bool(self.back))
        was = self.isVisible() and self._an is None
        self._clear(); self.path, self.kind = f, kind(f)
        nm = os.path.basename(f) or f
        self.name.setText(QFontMetrics(self.name.font()).elidedText(nm, Qt.ElideMiddle, max(80, (self.width() if was else 380) - 200)))
        self.name.setToolTip(f); self.info.setText(file_info(f))
        if was:
            self._build()                    # already open: just swap the content
        elif not self._grow():
            self._slide(True)

    def _grow(self):
        """Small chat too short for a useful preview: it glides taller first (Panel._anim_geo), then the preview slides in."""
        p = self.panel; r = self.target()
        if p.big or getattr(p, "fullscr", False) or not hasattr(p, "_anim_geo") or (r is not None and r.height() >= self.NEED):
            return False
        have = r.height() if r is not None else 0; g0 = QRect(p.geometry()); scr = p.screen().availableGeometry()
        g = QRect(g0); g.setTop(max(scr.top() + 4, g0.top() - (self.NEED - have)))
        if g.height() - g0.height() < 40:
            return False
        self._grown = (g0, QRect(g)); p._anim_geo(g, then=lambda: QTimer.singleShot(200, lambda: self._slide(True)), ms=260)
        return True

    def _shrink(self):
        gr, self._grown = self._grown, None
        p = self.panel
        g = p.geometry()
        same = gr and abs(g.height() - gr[1].height()) <= 16 and abs(g.top() - gr[1].top()) <= 16   # he did not resize it meanwhile
        if same and p.isVisible() and not p.big and not getattr(p, "fullscr", False):
            gr = (QRect(g.x(), g.bottom() - gr[0].height() + 1, g.width(), gr[0].height()), gr[1])
            p._anim_geo(gr[0], ms=240)          # he did not resize it meanwhile: back to his size

    def _slide(self, show):
        if show and not self.path:
            return
        r = self.target() or QRect(self.geometry())
        if self._an is not None:
            self._an.stop(); self._an = None; self.hires(False)
        eff = QGraphicsOpacityEffect(self); self.setGraphicsEffect(eff)
        if show:
            self.setGeometry(r.translated(0, 18)); eff.setOpacity(0.0); self.show(); self.raise_()
        g0 = QRect(self.geometry()); dy = -18 if show else 14
        an = self._an = QVariantAnimation(self); an.setDuration(230 if show else 170)
        an.setEasingCurve(QEasingCurve.OutCubic if show else QEasingCurve.InCubic); an.setStartValue(0.0); an.setEndValue(1.0)
        self._ft = []; self.hires(True)
        def step(v):
            self._ft.append(time.perf_counter())
            eff.setOpacity(v if show else 1.0 - v); self.move(g0.x(), int(round(g0.y() + dy * v)))
        def fin():
            self._an = None; self.hires(False); self.setGraphicsEffect(None)
            if show:
                self.place(); self._build()
            else:
                self.hide(); self._clear(); self.path = None; self._shrink()
        an.valueChanged.connect(step); an.finished.connect(fin); an.start()

    def close_preview(self):
        if not self.isVisible() or (self._an is not None and self.path is None):
            return
        self._stop_media(); self._slide(False)

    def go_back(self):
        if self.back:
            keep, f = self.back[:-1], self.back[-1]
            self.show_file(f); self.back = keep; self.back_b.setVisible(bool(keep))

    def open_external(self):
        if self.path:
            try:
                self.open_fn(self.path)
            except OSError:
                pass

    def _stop_media(self):
        if isinstance(self.body, MediaView):
            self.body.stop()

    def _clear(self):
        self._stop_media()
        if self.body is not None:
            self.slot.removeWidget(self.body); self.body.hide(); self.body.deleteLater(); self.body = None

    # -- content (built on demand) --
    def _build(self):
        f, k = self.path, self.kind
        if not f:
            return
        try:
            w = getattr(self, "_mk_" + k)(f)
        except Exception as ex:
            w = self._msg(f"Can't preview this here ({type(ex).__name__}) - use 'Open in app'.")
        self.body = w; self.slot.addWidget(w, 1); w.show()

    def _msg(self, t):
        l = QLabel(t); l.setWordWrap(True); l.setAlignment(Qt.AlignCenter); l.setStyleSheet("color:#c8cad2;font:9pt 'Segoe UI';background:transparent")
        return l

    def _mk_image(self, f):
        v = ImageView(path=f)
        if v.ok() or v.movie is not None:
            return v
        v.deleteLater(); return self._mk_other(f)

    def _mk_video(self, f):
        return MediaView(f, True)

    def _mk_audio(self, f):
        return MediaView(f, False)

    def _mk_text(self, f):
        with open(f, "rb") as fh:
            raw = fh.read(400_000)
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            t = raw.decode("utf-16", errors="replace")
        else:
            t = raw.decode("utf-8-sig", errors="replace")
        if os.path.getsize(f) > len(raw):
            t += "\n\n... (only the first 400 KB shown - 'Open in app' for the rest)"
        ext = os.path.splitext(f)[1].lower()
        e = QPlainTextEdit(); e.setReadOnly(True); e.setPlainText(t); e.setFrameStyle(0)
        e.setLineWrapMode(QPlainTextEdit.NoWrap if ext in (".csv", ".tsv") else QPlainTextEdit.WidgetWidth)
        fam = "'Segoe UI'" if ext in (".txt", ".md", ".log", ".srt", ".vtt") else "'Cascadia Mono','Consolas'"
        e.setStyleSheet(f"QPlainTextEdit{{background:rgba(0,0,0,0.18);border:1px solid rgba(255,255,255,0.08);border-radius:10px;"
                        f"color:#ececf1;font:9.5pt {fam};padding:6px;selection-background-color:rgba(255,159,67,0.45)}}" + SCROLL)
        return e

    def _mk_pdf(self, f):
        try:
            from PySide6.QtPdf import QPdfDocument
            from PySide6.QtPdfWidgets import QPdfView
        except ImportError:
            return self._mk_other(f)        # QtPdf is not in this PySide6 install: Windows' PDF thumbnail instead
        doc = QPdfDocument(self); doc.load(f); v = QPdfView(); v.setDocument(doc); v.setPageMode(QPdfView.PageMode.MultiPage)
        v.setZoomMode(QPdfView.ZoomMode.FitToWidth); v.setStyleSheet("QPdfView{background:transparent;border:none}" + SCROLL); v._doc = doc
        return v

    def _mk_folder(self, f):
        lw = QListWidget(); lw.setFrameStyle(0); lw.setCursor(Qt.PointingHandCursor)
        lw.setStyleSheet("QListWidget{background:rgba(0,0,0,0.16);border:1px solid rgba(255,255,255,0.08);border-radius:10px;color:#e8e8ee;"
                         "font:9.5pt 'Segoe UI';padding:4px;outline:none}QListWidget::item{padding:3px 4px;border-radius:6px}"
                         "QListWidget::item:hover{background:rgba(255,159,67,0.18)}QListWidget::item:selected{background:rgba(255,159,67,0.32)}" + SCROLL)
        try:
            ents = sorted(os.scandir(f), key=lambda d: (not d.is_dir(), d.name.lower()))
        except OSError as ex:
            return self._msg(f"Can't read this folder: {ex}")
        ip = QFileIconProvider()
        for d in ents[:400]:
            it = QListWidgetItem(ip.icon(QFileInfo(d.path)), d.name + ("\\" if d.is_dir() else "")); it.setData(Qt.UserRole, d.path); lw.addItem(it)
        if len(ents) > 400:
            lw.addItem(f"... and {len(ents) - 400} more")
        if not ents:
            lw.addItem("(empty folder)")
        lw.itemDoubleClicked.connect(lambda it: it.data(Qt.UserRole) and self.show_file(it.data(Qt.UserRole), push=True))
        lw.setToolTip("Double-click to preview")
        return lw

    def _mk_other(self, f):
        """Word / Excel / anything: the Explorer thumbnail (fetched in a worker thread), big icon until it arrives."""
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(6)
        ic = QFileIconProvider().icon(QFileInfo(f)).pixmap(128, 128).toImage()
        iv = ImageView(img=ic); lay.addWidget(iv, 1); w.iv = iv; w.thumb = None
        lay.addWidget(self._msg("Preview picture from Windows - 'Open in app' shows the whole file."))
        sig = _Thumb(w); w._sig = sig
        def got(img, w=w, iv=iv):
            try:
                if img is not None:
                    w.thumb = img; iv._set(img)
            except RuntimeError:
                pass
        sig.done.connect(got)
        threading.Thread(target=lambda: sig.done.emit(shell_thumb(f, 512)), daemon=True).start()
        return w

    # -- look: smoky glass card, orange hairline under the header --
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5); path = QPainterPath(); path.addRoundedRect(r, 14, 14)
        p.fillPath(path, QColor(12, 12, 18, 236))
        sh = QLinearGradient(0, r.top(), 0, r.top() + 60); sh.setColorAt(0, QColor(255, 255, 255, 22)); sh.setColorAt(1, QColor(255, 255, 255, 0))
        p.fillPath(path, sh)
        rim = QLinearGradient(r.topLeft(), r.bottomRight()); rim.setColorAt(0, QColor(255, 255, 255, 120)); rim.setColorAt(0.5, QColor(255, 255, 255, 30))
        rim.setColorAt(1, QColor(255, 159, 67, 110)); p.setPen(QPen(rim, 1.1)); p.setBrush(Qt.NoBrush); p.drawPath(path)
        y = self.layout().itemAt(0).geometry().bottom() + 4
        g = QLinearGradient(r.left(), 0, r.right(), 0); g.setColorAt(0, QColor(255, 159, 67, 0)); g.setColorAt(0.15, QColor(255, 159, 67, 90))
        g.setColorAt(0.85, QColor(255, 159, 67, 90)); g.setColorAt(1, QColor(255, 159, 67, 0))
        p.setPen(QPen(g, 1)); p.drawLine(QPointF(r.left() + 10, y), QPointF(r.right() - 10, y))
