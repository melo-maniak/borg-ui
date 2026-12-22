# Built-in browser (user 12-11): globe in the stats bar opens it; home = UE5 tracker (its 'Village dev view' tab too).
# Docks as a card on the right of the chat area (under the account line, above Listening/5-hour), slides in from
# the right edge and follows the panel when it moves/resizes.
# user 12-11 02:10: fixes - no window-opacity fade (layered window made WebEngine laggy / see-through), stays ABOVE the
# glass panel (panel kept raising itself over it, swallowing clicks on the nav buttons), real tabs (+ / Ctrl+T,
# middle-click & target=_blank open tabs, Ctrl+W closes), DuckDuckGo for searches and new tabs.
# Downloads go to %USERPROFILE%\Downloads and show in the stats bar circles (DOWNLOADS).
import os, sys, time
# user 12-11 02:23: opens/closes with the exact Shards glide (650 ms InOutCubic + 1 ms timer), the left edge is a drag
# grip for the width (saved as browser_width_frac), and three sizes: docked card / fill the whole Borg UI / full screen
# (buttons, double-click the toolbar, F11; Esc steps back down). Size changes morph smoothly, never jump.
from urllib.parse import quote_plus
from PySide6.QtCore import Qt, QUrl, QEvent, QTimer, QRect, QSize, QPoint, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QRegion, QPainterPath, QKeySequence, QShortcut, QPainter
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLineEdit, QPushButton, QTabWidget
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWebEngineCore import QWebEngineSettings, QWebEngineDownloadRequest, QWebEngineProfile, QWebEnginePage, QWebEngineScript

HOME = QUrl.fromLocalFile(os.path.join(os.path.dirname(os.path.abspath(__file__)), "context", "projects", "UE5 game", "tracker.html"))
SEARCH = "https://duckduckgo.com/?q="
NEWTAB = QUrl("https://duckduckgo.com/")
DL_DIR = os.path.join(os.path.expanduser("~"), "Downloads")
DOWNLOADS = {}       # "web:<id>" -> (label, pct|None, done, t0) - merged into the stats bar download circles
_win = None


def to_url(text):
    t = text.strip()
    if not t:
        return NEWTAB
    low = t.lower()
    if low.startswith(("http://", "https://", "file:", "about:", "localhost")) or os.path.exists(t):
        return QUrl.fromUserInput(t)
    if " " not in t and "." in t and not t.endswith("."):
        return QUrl.fromUserInput(t)
    return QUrl(SEARCH + quote_plus(t))


THIN_SB = ("(function(){var s=document.createElement('style');s.textContent="
           "'::-webkit-scrollbar{width:5px;height:5px;background:transparent}"
           "::-webkit-scrollbar-thumb{background:rgba(255,159,67,.45);border-radius:3px}"
           "::-webkit-scrollbar-thumb:hover{background:rgba(255,159,67,.8)}"
           "::-webkit-scrollbar-track,::-webkit-scrollbar-corner{background:transparent}';"
           "(document.head||document.documentElement).appendChild(s);})();")


class Proxy(QWidget):
    """Snapshot of the browser that slides INSIDE the panel (user 12-11 02:29: moving the real WebEngine window
    per frame is jumpy; a painted child glides like the Shards pane). The real window snaps in at the end."""
    def __init__(self, panel, pix, rad):
        super().__init__(panel); self.pix, self.rad = pix, rad
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)

    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.SmoothPixmapTransform)
        path = QPainterPath(); path.addRoundedRect(0, 0, self.width(), self.height(), self.rad, self.rad)
        p.setClipPath(path); p.drawPixmap(self.rect(), self.pix)


class WebView(QWebEngineView):
    def __init__(self, browser):
        super().__init__()
        self.browser = browser
        s = self.settings()
        s.setAttribute(QWebEngineSettings.LocalContentCanAccessRemoteUrls, True)   # tracker iframes localhost:8765
        s.setAttribute(QWebEngineSettings.ScrollAnimatorEnabled, True)

    def createWindow(self, kind):          # target=_blank, window.open, middle-click / Ctrl+click
        bg = kind == QWebEnginePage.WebBrowserBackgroundTab
        return self.browser.new_tab(None, focus=not bg)


def _cfg():
    try:
        from borg_core import cfg; return cfg()
    except Exception:
        return {}


def _save(**kw):
    try:
        from borg_core import save_cfg; save_cfg(**kw)
    except Exception:
        pass


def _hires(on):
    f = getattr(sys.modules.get("__main__"), "hires", None)
    if f:
        try:
            f(on)
        except Exception:
            pass


class Grip(QWidget):
    """Left-edge handle of the docked card: drag to make the browser wider / narrower."""
    def __init__(self, browser):
        super().__init__(browser)
        self.b = browser; self.setCursor(Qt.SizeHorCursor); self.setToolTip("Drag to resize - double-click = default width")
        self.setAttribute(Qt.WA_StyledBackground, True); self._drag = False; self._hot(False)

    def _hot(self, on):
        self.setStyleSheet("background:%s" % ("#ff9f43" if on else "#232733"))

    def enterEvent(self, e):
        self._hot(True)

    def leaveEvent(self, e):
        if not self._drag:
            self._hot(False)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = True; _hires(True)

    def mouseMoveEvent(self, e):
        if self._drag:
            self.b._drag_width(e.globalPosition().toPoint().x())

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False; _hires(False); self._hot(self.underMouse())
            _save(browser_width_frac=round(self.b._frac, 3))

    def mouseDoubleClickEvent(self, e):
        self.b._frac = Browser.WIDTH_FRAC; _save(browser_width_frac=self.b._frac); self.b._morph_to(self.b._mode)


class Bar(QWidget):
    def __init__(self, browser):
        super().__init__(browser); self.b = browser

    def mouseDoubleClickEvent(self, e):           # double-click an empty part of the toolbar = fill the Borg UI / back
        self.b.toggle_big()


class Browser(QWidget):
    RADIUS = 12
    CSS = ("QWidget#bw{background:#14161c}"
           "QWidget{color:#f2f2f7;font:10pt 'Segoe UI'}"
           "QLineEdit{background:#1f222b;border:1px solid #333845;border-radius:6px;padding:4px 8px}"
           "QPushButton{background:transparent;border:none;border-radius:6px;color:#ff9f43;font:bold 13pt 'Segoe UI'}"
           "QPushButton:hover{background:#262a35;color:#ffc489}"
           "QPushButton:disabled{color:#5a5f6b}"
           "QTabWidget::pane{border:none;background:#14161c}"
           "QTabBar{background:#14161c}"
           "QTabBar::tab{background:#1b1e26;color:#b8bcc8;padding:5px 10px;margin:4px 2px 0 2px;border-top-left-radius:6px;"
           "border-top-right-radius:6px;min-width:90px;max-width:200px}"
           "QTabBar::tab:selected{background:#262a35;color:#f2f2f7}"
           "QTabBar::tab:hover{color:#ffc489}")

    def __init__(self, panel=None):
        # NO Qt parent (user 12-11 02:13): as a Qt child of the translucent panel, the first WebEngine frame made Qt
        # rebuild the PANEL's native window (hide -> new HWND -> show = the flash) and the new HWND lost its blur
        # (= see-through glass). Kept above the panel with a plain Win32 owner link instead (see _own).
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self.panel = panel; self._mask_size = None; self._warm = False; self._owner = None
        self._slide = 1.0; self._san = None      # 0 = off the right edge, 1 = docked (user 12-11 02:20: slide in like the files)
        self._mode = "dock"; self._mfrom = None; self._mt = 1.0; self._man = None    # dock | ui | screen
        try:
            self._frac = max(0.3, min(1.0, float(_cfg().get("browser_width_frac", self.WIDTH_FRAC))))
        except Exception:
            self._frac = self.WIDTH_FRAC
        self.setObjectName("bw"); self.setAttribute(Qt.WA_StyledBackground, True)
        self.setWindowTitle("Borg browser"); self.setStyleSheet(self.CSS)
        self.profile = QWebEngineProfile.defaultProfile()
        self.profile.downloadRequested.connect(self._download)
        if not self.profile.scripts().find("borg_thin_sb"):
            sc = QWebEngineScript(); sc.setName("borg_thin_sb"); sc.setSourceCode(THIN_SB)
            sc.setInjectionPoint(QWebEngineScript.DocumentReady); sc.setRunsOnSubFrames(True)
            sc.setWorldId(QWebEngineScript.ApplicationWorld); self.profile.scripts().insert(sc)
        self._proxy = None; self._pre = False   # _pre: keep the real window off-screen until the snapshot glide starts
        self.ANIM_MS = int(_cfg().get("browser_anim_ms", 1000))   # user 12-11: slower than Shards

        def btn(t, tip, f):
            b = QPushButton(t); b.setToolTip(tip); b.setFixedSize(QSize(32, 30)); b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus); b.clicked.connect(f); return b
        self.b_back = btn("\u2190", "Back (Alt+Left)", lambda: self.cur() and self.cur().back())
        self.b_fwd = btn("\u2192", "Forward (Alt+Right)", lambda: self.cur() and self.cur().forward())
        self.b_rel = btn("\u21bb", "Reload (F5)", lambda: self.cur() and self.cur().reload())
        self.b_home = btn("\u2302", "Home (UE5 tracker)", lambda: self.cur() and self.cur().setUrl(HOME))
        self.addr = QLineEdit(); self.addr.setPlaceholderText("Search DuckDuckGo or type an address")
        self.addr.returnPressed.connect(self._go)
        b_new = btn("+", "New tab (Ctrl+T)", lambda: self.new_tab(NEWTAB))
        self.b_big = btn("\u2922", "Fill the whole Borg UI (double-click the toolbar)", self.toggle_big)
        self.b_full = btn("\u25a3", "Full screen (F11)", self.toggle_full)
        b_x = btn("\u2715", "Close the browser (Esc)", self.close_anim)
        self.barw = Bar(self)
        bar = QHBoxLayout(self.barw); bar.setContentsMargins(6, 6, 6, 4); bar.setSpacing(2)
        for b in (self.b_back, self.b_fwd, self.b_rel, self.b_home):
            bar.addWidget(b)
        bar.addWidget(self.addr, 1); bar.addWidget(b_new); bar.addWidget(self.b_big); bar.addWidget(self.b_full); bar.addWidget(b_x)

        self.tabs = QTabWidget(); self.tabs.setDocumentMode(True); self.tabs.setTabsClosable(True); self.tabs.setMovable(True)
        self.tabs.tabBar().setExpanding(False); self.tabs.tabBar().setElideMode(Qt.ElideRight)
        self.tabs.tabCloseRequested.connect(self.close_tab); self.tabs.currentChanged.connect(self._sync)

        self.lay = lay = QVBoxLayout(self); lay.setContentsMargins(self.GRIP, 0, 0, 0); lay.setSpacing(0)
        lay.addWidget(self.barw); lay.addWidget(self.tabs, 1)
        self.grip = Grip(self)

        for k, f in ((Qt.Key_Escape, self._esc), ("F11", self.toggle_full), ("Ctrl+T", lambda: self.new_tab(NEWTAB)),
                     ("Ctrl+W", lambda: self.close_tab(self.tabs.currentIndex())), ("Ctrl+L", self._focus_addr),
                     ("F5", lambda: self.cur() and self.cur().reload()), ("Alt+Left", lambda: self.cur() and self.cur().back()),
                     ("Alt+Right", lambda: self.cur() and self.cur().forward()),
                     ("Ctrl+Tab", lambda: self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % max(1, self.tabs.count())))):
            QShortcut(QKeySequence(k), self, activated=f)
        if panel is not None:
            panel.installEventFilter(self)
        self._follow = QTimer(self); self._follow.setInterval(30); self._follow.timeout.connect(self._track)
        self.new_tab(HOME)
        self._prewarm()

    def _prewarm(self):
        """Show once far off-screen so WebEngine's first-frame window rebuild happens where nobody sees it."""
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)   # hidden warm-up at app start must not steal focus
        self.setGeometry(-30000, -30000, 800, 600); self.show()
        def done(*_):
            if not self._warm:
                self._warm = True
                if not getattr(self, "_want", False):
                    self.hide()
                else:
                    self.open_anim()
        self.cur().page().loadFinished.connect(done); QTimer.singleShot(2500, done)

    def _own(self):
        """Win32 owner = the panel's current HWND: always drawn above it, no Qt reparenting (the panel never rebuilds)."""
        try:
            import ctypes
            ph = int(self.panel.winId()) if self.panel is not None else 0
            if ph and ph != self._owner:
                ctypes.windll.user32.SetWindowLongPtrW(int(self.winId()), -8, ph); self._owner = ph
        except Exception:
            pass

    def _track(self):          # follow every size / place glide of the panel frame by frame
        if self.panel is not None and not self.panel.isVisible():
            self.hide(); return
        self.dock()

    # ---- tabs ----
    def cur(self):
        return self.tabs.currentWidget()

    def new_tab(self, url, focus=True):
        v = WebView(self)
        i = self.tabs.addTab(v, "New tab")
        v.titleChanged.connect(lambda t, v=v: self._title(v, t))
        v.iconChanged.connect(lambda ic, v=v: self.tabs.setTabIcon(self.tabs.indexOf(v), ic))
        v.urlChanged.connect(lambda u, v=v: v is self.cur() and self._sync())
        v.page().loadFinished.connect(lambda *_: self._sync())
        if url is not None:
            v.setUrl(url)
        if focus:
            self.tabs.setCurrentIndex(i)
            if url == NEWTAB:
                self._focus_addr()
        return v

    def close_tab(self, i):
        if i < 0:
            return
        w = self.tabs.widget(i)
        if self.tabs.count() <= 1:          # last tab: keep the browser, just go back to home
            w.setUrl(HOME); return
        self.tabs.removeTab(i); w.deleteLater()

    def _title(self, v, t):
        i = self.tabs.indexOf(v)
        if i >= 0:
            self.tabs.setTabText(i, (t or "Page")[:40]); self.tabs.setTabToolTip(i, t)

    def _sync(self, *_):
        v = self.cur()
        if v is None:
            return
        if not self.addr.hasFocus():
            u = v.url()
            self.addr.setText("" if u == NEWTAB else u.toString())
        h = v.history()
        self.b_back.setEnabled(h.canGoBack()); self.b_fwd.setEnabled(h.canGoForward())

    def _focus_addr(self):
        self.addr.setFocus(); self.addr.selectAll()

    def _go(self):
        v = self.cur() or self.new_tab(None)
        v.setUrl(to_url(self.addr.text())); v.setFocus()

    # ---- docking (user 12-11 02:20): a card on the RIGHT of the chat area, under the 'Chat .. / account' line and
    # above the Listening + 5-hour row (those stay visible); slides in from the right edge like the files pane on the left ----
    WIDTH_FRAC = 0.62
    GRIP = 5
    ANIM_MS = 650          # same as the Shards pane (shards_anim_ms)
    MORPH_MS = 520

    def _mid_rect(self):
        p = self.panel
        mid = getattr(p, "_mid", None)
        r = mid.geometry() if mid is not None else QRect()
        if not r.isValid() or r.height() < 100:
            r = QRect(0, 60, p.width(), max(200, p.height() - 140))
        return r

    def mode_rect(self, mode):
        p = self.panel
        if p is None:
            return QRect(100, 100, 1280, 820)
        o = p.mapToGlobal(QPoint(0, 0))
        if mode == "screen":
            scr = p.screen() or self.screen()
            return QRect(scr.geometry())
        if mode == "ui":
            return QRect(o.x() + 6, o.y() + 6, p.width() - 12, p.height() - 12)
        r = self._mid_rect()
        w = min(r.width(), max(360, int(r.width() * self._frac)))
        top, bot = r.top() + 4, r.bottom() - 4
        return QRect(o.x() + r.right() + 3 - w, o.y() + top, w, max(200, bot - top + 1))

    def target_rect(self):
        r = self.mode_rect(self._mode)
        if self._mfrom is not None and self._mt < 1.0:      # morphing between sizes
            a, t = self._mfrom, self._mt
            L = lambda x0, x1: int(round(x0 + (x1 - x0) * t))
            r = QRect(L(a.x(), r.x()), L(a.y(), r.y()), L(a.width(), r.width()), L(a.height(), r.height()))
        return r

    def dock(self):
        r = self.target_rect()
        if self._proxy is not None or self._pre:
            g = QRect(-30000, -30000, r.width(), r.height())
            if self.geometry() != g:
                self.setGeometry(g)
            return
        off = int(round((1.0 - max(0.0, min(1.0, self._slide))) * r.width()))   # part still hidden past the right edge
        g = QRect(r.x() + off, r.y(), r.width(), r.height())
        if self.geometry() != g:
            self.setGeometry(g)
        self.grip.setGeometry(0, 0, self.GRIP, r.height())
        vis = max(1, r.width() - off)
        rad = 0 if (self._mode == "screen" and self._mt >= 1.0) else self.RADIUS
        key = (r.width(), r.height(), vis, rad)
        if self._mask_size != key:     # clip to the part inside the panel; rounded card corners
            self._mask_size = key
            path = QPainterPath(); path.addRoundedRect(0, 0, vis, r.height(), rad, rad)
            self.setMask(QRegion(path.toFillPolygon().toPolygon()))

    def _drag_width(self, gx):
        if self._mode != "dock" or self.panel is None:
            return
        r = self._mid_rect(); right = self.panel.mapToGlobal(QPoint(0, 0)).x() + r.right() + 3
        self._frac = max(0.3, min(1.0, (right - gx) / max(1, r.width()))); self.dock()

    def _morph_to(self, mode):
        self._mfrom = QRect(self.geometry()) if (self.isVisible() and self._slide > 0.99) else None
        self._mode = mode
        dockish = mode == "dock"
        self.grip.setVisible(dockish); self.lay.setContentsMargins(self.GRIP if dockish else 0, 0, 0, 0)
        self.b_big.setText("\u2921" if mode == "ui" else "\u2922")
        self.b_big.setToolTip("Back to the side card" if mode == "ui" else "Fill the whole Borg UI (double-click the toolbar)")
        self.b_full.setToolTip("Leave full screen (F11 / Esc)" if mode == "screen" else "Full screen (F11)")
        if self._man is not None:
            self._man.stop(); self._man = None; _hires(False)
        if self._mfrom is None:
            self._mt = 1.0; self._mask_size = None; self.dock(); return
        self._mt = 0.0; _hires(True)
        a = self._man = QVariantAnimation(self); a.setDuration(self.MORPH_MS); a.setEasingCurve(QEasingCurve.InOutCubic)
        a.setStartValue(0.0); a.setEndValue(1.0)
        def step(v):
            self._mt = float(v); self.dock()
        def fin():
            if self._man is not a:
                return
            self._mt = 1.0; self._mfrom = None; self._man = None; _hires(False); self._mask_size = None; self.dock(); self._front()
        a.valueChanged.connect(step); a.finished.connect(fin); a.start(); self.raise_()

    def toggle_big(self):
        self._morph_to("dock" if self._mode == "ui" else "ui")

    def toggle_full(self):
        self._morph_to("dock" if self._mode == "screen" else "screen")

    def _esc(self):
        if self._mode != "dock":
            self._morph_to("dock")
        else:
            self.close_anim()

    def _glide(self, to, then=None):
        """Slide via a snapshot child of the panel (smooth); falls back to moving the window in full-screen mode."""
        if self.panel is None or self._mode == "screen" or self._man is not None:
            return self._animate(to, self.ANIM_MS, QEasingCurve.InOutCubic, then)
        if self._san is not None:
            self._san.stop(); self._san = None; _hires(False)
        r = self.target_rect(); pr = self.panel.rect()
        lr = QRect(self.panel.mapFromGlobal(r.topLeft()), r.size())
        if self._proxy is None:
            px = self.grab(QRect(0, 0, r.width(), r.height()))     # real window is at full size (on- or off-screen)
            self._proxy = Proxy(self.panel, px, self.RADIUS)
        self._pre = False
        pxy = self._proxy; pxy.show(); pxy.raise_()
        self._mask_size = None; self.dock()                         # real window -> off-screen while gliding
        right = pr.width()                                          # hidden = just past the panel's right edge
        x_in = lr.x(); x_out = right + 4
        x0 = pxy.x() if pxy.width() == lr.width() and pxy.isVisible() and self._slide not in (0.0, 1.0) else (x_out if to > 0.5 else x_in)
        x1 = x_in if to > 0.5 else x_out
        a = self._san = QVariantAnimation(self); a.setDuration(self.ANIM_MS); a.setEasingCurve(QEasingCurve.InOutCubic)
        a.setStartValue(0.0); a.setEndValue(1.0); _hires(True)
        def step(v):
            self._slide = to if v >= 1 else 0.5; pxy.setGeometry(int(round(x0 + (x1 - x0) * v)), lr.y(), lr.width(), lr.height())
        def fin():
            if self._san is not a:
                return
            _hires(False); self._san = None; self._slide = float(to); self._proxy = None
            if then:
                then()                                              # close: hidden while still off-screen
            self._mask_size = None; self.dock()                     # real window back in place under the snapshot
            if to > 0.5:
                self._front(); v = self.cur(); v is not None and v.setFocus()
            QTimer.singleShot(120, pxy.deleteLater)                  # drop the snapshot once the real one has painted
        step(0.0); a.valueChanged.connect(step); a.finished.connect(fin); a.start()

    def _animate(self, to, ms, curve, then=None):
        if self._san is not None and self._san.state() == QVariantAnimation.Running:
            self._san.stop(); _hires(False)        # stopped early: its finished() never fires
        a = self._san = QVariantAnimation(self); a.setDuration(ms); a.setEasingCurve(curve)
        a.setStartValue(float(self._slide)); a.setEndValue(float(to)); _hires(True)
        def step(v):
            self._slide = float(v); self.dock()
        def fin():
            _hires(False)
            if then:
                then()
        a.valueChanged.connect(step); a.finished.connect(fin)
        a.start()

    def _front(self):
        if self.isVisible():
            self.raise_()

    def eventFilter(self, o, e):
        if o is self.panel and self.isVisible() and self._warm:
            t = e.type()
            if t == QEvent.WinIdChange:
                QTimer.singleShot(0, self._own)
            if t in (QEvent.Move, QEvent.Resize, QEvent.Show):
                QTimer.singleShot(0, self.dock); QTimer.singleShot(0, self._front)
            elif t in (QEvent.WindowActivate, QEvent.ZOrderChange, QEvent.MouseButtonRelease):
                QTimer.singleShot(0, self._front)     # the glass panel raises itself a lot - stay on top of it
            elif t == QEvent.Hide:
                self.hide()
        return False

    def open_anim(self):
        self._want = True
        if not self._warm:
            return                 # still warming up off-screen; opens by itself when the page is ready
        self._own(); self._mask_size = None
        was = self.isVisible() and self._slide > 0.99 and self._proxy is None
        self._follow.start()
        if not was:
            if self._mode == "screen" or self.panel is None:
                self._slide = 0.0; self.dock(); self.show(); self._animate(1.0, self.ANIM_MS, QEasingCurve.InOutCubic)
            else:                    # render at full size off-screen first, then glide the snapshot in
                self._slide = 0.0; self._pre = True   # else the 30 ms follow timer snaps the real window in before the glide
                r = self.target_rect(); self.setGeometry(-30000, -30000, r.width(), r.height()); self.clearMask()
                self._mask_size = None; self.show()
                QTimer.singleShot(90, lambda: self._want and self._glide(1.0))
        self.raise_(); self.activateWindow()
        v = self.cur()
        if v is not None:
            v.setFocus()
        QTimer.singleShot(50, self._front); QTimer.singleShot(300, self._front)

    def close_anim(self):
        self._want = False
        if not self.isVisible():
            self._follow.stop(); return
        def gone():
            if not self._want:
                self._follow.stop(); self.hide()
        if self._proxy is None:
            self._mask_size = None; self.clearMask()     # snapshot the whole card, not the masked part
        self._glide(0.0, gone)

    # ---- downloads: save to ~/Downloads, report progress to the stats bar ----
    def _download(self, d):
        try:
            d.setDownloadDirectory(DL_DIR); d.accept()
            k = f"web:{d.id()}"; name = d.downloadFileName(); t0 = time.time()

            def upd(*_):
                tot = d.totalBytes(); pct = (100.0 * d.receivedBytes() / tot) if tot > 0 else None
                st = d.state()
                if st in (QWebEngineDownloadRequest.DownloadCancelled, QWebEngineDownloadRequest.DownloadInterrupted):
                    DOWNLOADS.pop(k, None); return
                DOWNLOADS[k] = (name, pct, st == QWebEngineDownloadRequest.DownloadCompleted, t0)
            d.receivedBytesChanged.connect(upd); d.stateChanged.connect(upd); upd()
        except Exception:
            pass


def web_downloads():
    """Entries for the stats bar; finished ones drop out after 10 s (the circle has shown 'done' and faded by then)."""
    now = time.time()
    for k, v in list(DOWNLOADS.items()):
        if v[2]:
            _FIN.setdefault(k, now)
            if now - _FIN[k] > 10:
                DOWNLOADS.pop(k, None)
    return dict(DOWNLOADS)


_FIN = {}


def open_browser(panel=None):
    """Toggle: opens docked in the panel; if it is already open, closes it."""
    global _win
    if _win is None:
        _win = Browser(panel)
    if _win.isVisible() and _win._warm:
        _win.close_anim()
    else:
        _win.open_anim()

def prewarm(panel):
    """Create the browser hidden at app start (user 12-11) so the first click slides at once. ~200 MB RAM."""
    global _win
    if _win is None and panel is not None:
        _win = Browser(panel)
