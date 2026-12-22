# Stats bar (user 2026-12-05 12:37): centred at the top of the chat, level with the 'Borg' tab and X. No zone behind it,
# fixed slots (nothing moves when values change). Hover: soft light follows the cursor, the item under it pops out.
# tokens (rolling digits) . CPU . GPU . RAM . down/up (animated down-arrow + speed while downloading) . download circles
# Download circles (user 2026-12-05 14:02, replaced the battery): one orange circle per active download, oldest first.
# Sources: context\downloads.json (written by scripts\dl_status.py) + browser part-files in %USERPROFILE%\Downloads,
# polled in sample() (1 s). Painting only reads the in-memory DlModel; the 60 fps timer runs only while something animates.
import os, time, json, math, threading, subprocess
import psutil
from PySide6.QtWidgets import QWidget
from PySide6.QtGui import QPainter, QColor, QFont, QPen, QCursor, QRadialGradient
from PySide6.QtCore import Qt, QTimer, QRectF, QPointF, QEvent

_gpu = [0]


def _gpu_loop():      # one light PowerShell reader of the Windows GPU counter; it exits by itself when the app is gone
    ps = (f"$pp={os.getpid()}; while(Get-Process -Id $pp -EA SilentlyContinue){{ try{{ $s=(Get-Counter "
          "'\\GPU Engine(*engtype_3D)\\Utilization Percentage' -EA Stop).CounterSamples | Measure-Object CookedValue -Sum; "
          "[int]$s.Sum } catch { -1 }; Start-Sleep 1 }")
    try:
        p = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps], stdout=subprocess.PIPE, text=True, creationflags=0x08000000)
        for line in p.stdout:
            try:
                v = int(line.strip())
                if v >= 0:
                    _gpu[0] = min(100, v)
            except ValueError:
                pass
    except Exception:
        pass


# ---------------- downloads (pure logic, testable without a GUI) ----------------
DL_JSON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "context", "downloads.json")
DL_DIR = os.path.join(os.path.expanduser("~"), "Downloads")
DL_EXT = (".crdownload", ".part", ".partial", ".download")
DL_STALE = 600.0          # entries / part-files without an update for 10 min are dropped
DL_D, DL_GAP, DL_SLOT = 16.0, 6.0, 34.0      # circle 16 px with an arrow (user 2026-12-06)      # circle diameter, gap, fixed slot width (keeps the bar halves balanced)


def read_dl_json(path=DL_JSON, now=None):
    '''{id: (label, pct|None, done, t0)} from downloads.json; stale and long-finished entries dropped. Never raises.'''
    now = time.time() if now is None else now
    try:
        with open(path, "r", encoding="utf-8-sig") as fh:
            d = json.load(fh)
    except Exception:
        return {}
    out = {}
    for k, v in (d.items() if isinstance(d, dict) else ()):
        try:
            t = float(v.get("t", 0)); done = bool(v.get("done"))
            if now - t > (20.0 if done else DL_STALE):      # an old 'done' is history, not something to show
                continue
            pct = v.get("pct"); pct = None if pct is None else max(0.0, min(100.0, float(pct)))
            out[str(k)] = (str(v.get("label") or k), pct, done, float(v.get("t0", t)))
        except Exception:
            continue
    return out


def scan_browser_dl(folder=DL_DIR, now=None):
    '''Browser downloads in progress (part-files), progress unknown. Never raises.'''
    now = time.time() if now is None else now; out = {}
    try:
        with os.scandir(folder) as it:
            for e in it:
                n = e.name; low = n.lower()
                if not low.endswith(DL_EXT):
                    continue
                try:
                    st = e.stat()
                except OSError:
                    continue
                if now - st.st_mtime > DL_STALE:      # abandoned part-file
                    continue
                out["file:" + n] = (n[: n.rfind(".")] or n, None, False, st.st_ctime)
    except OSError:
        pass
    return out


class DlTrack:
    __slots__ = ("id", "label", "pct", "done", "t0", "shown", "a", "x", "done_t", "gone_t")

    def __init__(self, id_, label, pct, done, t0, x):
        self.id, self.label, self.pct, self.done, self.t0 = id_, label, pct, done, t0
        self.shown = 0.0 if pct is None else pct / 100.0
        self.a, self.x, self.done_t, self.gone_t = 0.0, x, None, None


class DlModel:
    '''Download circles. sync() once per second with fresh entries; step() per frame (no I/O).'''
    HOLD, FADE, APPEAR = 0.45, 0.6, 0.25

    def __init__(self):
        self.tracks = {}; self.busy = False; self._last = None

    def sync(self, entries, now):
        for k, (label, pct, done, t0) in entries.items():
            tr = self.tracks.get(k)
            if tr is None:
                if done:                  # finished before we ever saw it: skip
                    continue
                xs = [t.x for t in self.tracks.values()]
                tr = self.tracks[k] = DlTrack(k, label, pct, done, t0, (max(xs) + DL_D + DL_GAP) if xs else 0.0)
            tr.label = label
            if tr.done_t is None and tr.gone_t is None:
                tr.pct = pct
                if done:
                    tr.done = True; tr.done_t = now
        for k, tr in self.tracks.items():
            if k not in entries and tr.done_t is None and tr.gone_t is None:
                if k.startswith("file:"):     # part-file vanished = browser finished it
                    tr.done = True; tr.done_t = now
                else:                         # json entry vanished (stale / failed): just fade, no 'complete'
                    tr.gone_t = now
        self.busy = self.busy or bool(self.tracks)

    def order(self):
        return sorted(self.tracks.values(), key=lambda t: (t.t0, t.id))

    def pitch(self, n):
        return DL_D + DL_GAP if n <= 1 else min(DL_D + DL_GAP, (DL_SLOT - DL_D) / (n - 1))

    def alpha(self, tr, now):
        a = tr.a
        end = tr.done_t + self.HOLD if tr.done_t is not None else tr.gone_t
        if end is not None:
            a *= max(0.0, 1.0 - max(0.0, now - end) / self.FADE)
        return a

    def step(self, now, dt=None):
        if dt is None:
            dt = 0.016 if self._last is None else min(0.1, max(0.0, now - self._last))
        self._last = now
        busy = False; trs = self.order(); pitch = self.pitch(len(trs))
        k = 1.0 - math.exp(-dt * 12.0)         # smooth exponential easing, frame-rate independent
        for i, tr in enumerate(trs):
            tx = i * pitch
            if abs(tr.x - tx) > 0.05:
                tr.x += (tx - tr.x) * k; busy = True
            else:
                tr.x = tx
            if tr.a < 1.0:
                tr.a = min(1.0, tr.a + dt / self.APPEAR); busy = True
            goal = 1.0 if tr.done else (tr.pct / 100.0 if tr.pct is not None else None)
            if goal is None:
                busy = True                    # rotating arc
            elif abs(tr.shown - goal) > 0.002:
                tr.shown += (goal - tr.shown) * (1.0 - math.exp(-dt * 8.0)); busy = True
            else:
                tr.shown = goal
            if tr.done_t is not None or tr.gone_t is not None:
                busy = True
                if self.alpha(tr, now) <= 0.0:
                    del self.tracks[tr.id]
        self.busy = busy
        return busy


def _arrow(p, c, col):
    """Small down-arrow in the download circle (replaced the square, user 2026-12-06)."""
    p.save(); p.setPen(QPen(col, 1.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)); p.setBrush(Qt.NoBrush)
    p.drawLine(QPointF(c.x(), c.y() - 3.8), QPointF(c.x(), c.y() + 3.4))
    p.drawLine(QPointF(c.x() - 3.0, c.y() + 0.5), QPointF(c.x(), c.y() + 3.5)); p.drawLine(QPointF(c.x() + 3.0, c.y() + 0.5), QPointF(c.x(), c.y() + 3.5))
    p.restore()


def read_activity():
    try:
        import sys as _s, os as _o
        _d = _o.path.join(_o.path.dirname(_o.path.abspath(__file__)), "scripts")
        if _d not in _s.path:
            _s.path.insert(0, _d)
        import activity
        return activity.active()
    except Exception:
        return {}


def fmt_rate(b):
    return f"{b/1e6:.1f} MB/s" if b >= 1e6 else f"{b/1e3:.0f} KB/s"


def fmt4(b):
    """Fixed 4-digit speed (user 2026-12-06): 0000 KB/s ... 9999 KB/s, then 10.0 MB/s - the width never changes."""
    kb = b / 1e3
    return f"{int(round(kb)):04d} KB/s" if kb < 9999.5 else f"{min(99.9, b / 1e6):04.1f} MB/s"


def _web_dl():      # downloads from the built-in browser (only if it was ever opened - no WebEngine import otherwise)
    import sys
    b = sys.modules.get("browser")
    try:
        return b.web_downloads() if b is not None else {}
    except Exception:
        return {}


class StatsBar(QWidget):
    MIN_PANEL_W = 760      # small chat: hidden (no room next to the tabs)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        QTimer.singleShot(3000, lambda: __import__("browser").prewarm(self.panel))   # warm browser, hidden
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False); self.setMouseTracking(True)
        self.f = QFont("Segoe UI", 9); self.fb = QFont("Segoe UI", 9); self.fb.setBold(True); self.fs = QFont("Segoe UI", 7)
        psutil.cpu_percent(None); n = psutil.net_io_counters(); self.n0, self.t0 = (n.bytes_recv, n.bytes_sent), time.time()
        self.cpu = self.ram = 0.0; self.down = self.up = 0.0; self.dl = DlModel(); self._dl_rect = QRectF()
        self.tok = self.tokprev = None; self.tt = 0.0; self.hov = 0.0; self.gx = self.gy = 0; self.pops = {}
        threading.Thread(target=_gpu_loop, daemon=True).start()
        self._fast = QTimer(self); self._fast.timeout.connect(self._frame)
        QTimer(self, timeout=self.sample, interval=1000).start()
        self.resize(self._layout_w(), 54); panel.installEventFilter(self); self.sample(); self.place()

    # ---- placement: centred on the panel, same height as the tab row ----
    def eventFilter(self, o, e):
        if o is self.panel and e.type() in (QEvent.Resize, QEvent.Show):
            QTimer.singleShot(0, self.place)
        return False

    def place(self):
        p = self.panel      # only in big / full screen (user 2026-12-05 12:48), never in the small chat
        show = bool(getattr(p, "big", False) or getattr(p, "fullscr", False)) and p.width() >= self.MIN_PANEL_W and not getattr(p, "_frozen", False)
        tb = getattr(p, "tabbar", None)
        y = (tb.geometry().center().y() if tb is not None else 21) - self.height() // 2
        scr = p.screen().geometry() if p.screen() else None      # user 12:56: tokens under the camera = screen centre
        mid = p.mapFromGlobal(scr.center()).x() if scr is not None else p.width() / 2
        x = int(mid - getattr(self, 'tok_cx', self.width() / 2))
        x = max(0, min(p.width() - self.width(), x))
        moved = (self.pos().x(), self.pos().y(), self.isVisible()) != (x, max(0, y), show)
        self.move(x, max(0, y))
        self.setVisible(show); self.raise_()
        if moved and tb is not None:
            tb.update()      # the top tab row ends at the stats bar's left edge
        tl = getattr(p, "tok_lbl", None)       # tokens live here now: squeeze the old label in the status row while shown
        if tl is not None:
            tl.setMaximumWidth(0 if show else 16777215)

    def sample(self):
        self.cpu = psutil.cpu_percent(None); self.ram = psutil.virtual_memory().percent
        n = psutil.net_io_counters(); t = time.time(); dt = max(0.2, t - self.t0)
        self.down, self.up = (n.bytes_recv - self.n0[0]) / dt, (n.bytes_sent - self.n0[1]) / dt
        self.n0, self.t0 = (n.bytes_recv, n.bytes_sent), t
        ds, us = fmt4(self.down), fmt4(self.up)      # rolling speed digits (user 2026-12-06)
        if (ds, us) != (getattr(self, "dn_s", None), getattr(self, "up_s", None)):
            self.dn_p, self.up_p = getattr(self, "dn_s", ds), getattr(self, "up_s", us)
            self.dn_s, self.up_s, self.nt = ds, us, time.perf_counter(); self._kick()
        now = time.time(); e = read_dl_json(now=now); e.update(scan_browser_dl(now=now)); e.update(_web_dl()); self.dl.sync(e, time.perf_counter())
        if self.dl.tracks:
            if self.isVisible():
                self._kick()
            else:
                self.dl.step(time.perf_counter())      # hidden: keep fades/removal going without a frame timer
        g = getattr(self.panel, "_tk_goal", None)
        if g is not None:
            k = int(round(g / 1000.0))
            if self.tok is None:
                self.tok = self.tokprev = k
            elif k != self.tok:
                self.tokprev, self.tok, self.tt = self.tok, k, time.perf_counter(); self._kick()
        self.place()      # cheap; also catches the end of size animations (frozen panel)
        if self.downloading():
            self._kick()
        self.update()

    def downloading(self):
        return self.down > 250e3

    def _kick(self):
        if not self._fast.isActive():
            self._fast.start(16)

    def _frame(self):
        if self.dl.tracks:
            self.dl.step(time.perf_counter())
        busy = (self.dl.busy and self.isVisible()) or self.downloading() or self.hov > 0 or any(v > 0 for v in self.pops.values()) or time.perf_counter() - max(self.tt, getattr(self, "nt", 0)) < 0.4
        self.update()
        if not busy:
            self._fast.stop()

    def enterEvent(self, e):
        self._kick(); super().enterEvent(e)

    def mouseMoveEvent(self, e):
        self._kick()
        if self._dl_rect.contains(QPointF(e.position())) and not self.dl.tracks:
            tip = "Recent downloads"
        elif self.dl.tracks and self._dl_rect.contains(QPointF(e.position())):
            tip = "\n".join(f"{t.label}  " + ("done" if t.done else "..." if t.pct is None else f"{t.pct:.0f}%") for t in self.dl.order())
        else:
            tip = "Open the built-in browser (UE5 tracker)" if getattr(self, "_web_rect", QRectF()).contains(QPointF(e.position())) else ""
        if tip != self.toolTip():
            self.setToolTip(tip)
        super().mouseMoveEvent(e)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and getattr(self, "_web_rect", QRectF()).contains(QPointF(e.position())):
            import browser; browser.open_browser(self.panel); return
        if e.button() == Qt.LeftButton and self._dl_rect.contains(QPointF(e.position())):      # user 12-11: recent downloads list
            try:
                import downloads_popup
                act = {t.label: ("done" if t.done else "downloading..." if t.pct is None else f"downloading {t.pct:.0f}%") for t in self.dl.order()}
                r = self._dl_rect; downloads_popup.toggle(self.mapToGlobal(QPointF(r.center().x(), self.height() - 8).toPoint()), act)
            except Exception as ex:
                print("downloads popup failed:", ex)
            return
        super().mousePressEvent(e)

    def leaveEvent(self, e):
        self._kick(); super().leaveEvent(e)

    # ---- fixed slots ----
    def _widths(self, p):
        def adv(font, t):
            p.setFont(font); return p.fontMetrics().horizontalAdvance(t)
        return {"tok": adv(self.fb, "999k") + 3 + adv(self.fs, "tkns"), "cpu": adv(self.f, "CPU") + 5 + adv(self.fb, "100%"),
                "gpu": adv(self.f, "GPU") + 5 + adv(self.fb, "100%"), "ram": adv(self.f, "RAM") + 5 + adv(self.fb, "100%"),
                "net": adv(self.fb, "\u21930000 KB/s  \u21910000 KB/s"), "dl": int(DL_SLOT), "web": int(DL_D) + 4}

    GAP, PAD, WEB_GAP = 22, 10, 12

    def _layout_w(self):
        from PySide6.QtGui import QPixmap
        pm = QPixmap(4, 4); p = QPainter(pm); W = self._widths(p); p.end()
        # user 2026-12-06: mirror image - tokens in the middle, RAM->tokens = tokens->speed, CPU's left edge and the
        # download circle's right edge the same distance from the tokens (the side with less content spreads its gaps)
        G = self.GAP; sl = W["cpu"] + W["gpu"] + W["ram"]; sr = W["net"] + W["dl"] + self.WEB_GAP + W["web"]   # globe right of the download circle (user 12-11)
        side = max(sl + 3 * G, sr + 2 * G)                # each half: items + gaps, incl. the gap next to the tokens
        self.gaps = {"cpu": (side - G - sl) / 2, "gpu": (side - G - sl) / 2, "ram": G, "tok": G, "net": side - G - sr, "dl": self.WEB_GAP, "web": 0}
        self.lpad = self.PAD
        self.tok_cx = self.PAD + side + W["tok"] / 2
        return int(2 * (self.PAD + side) + W["tok"])

    def paintEvent(self, ev):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing); p.setRenderHint(QPainter.TextAntialiasing)
        silver = QColor(205, 209, 219); white = QColor(240, 242, 248); orange = QColor("#ff9f43"); base = self.height() // 2 + 5
        def val_col(v): return QColor("#ff2e63") if v >= 90 else QColor("#ff6a3d") if v >= 75 else white
        cur = self.mapFromGlobal(QCursor.pos()); inside = self.rect().contains(cur)
        self.hov = min(1.0, self.hov + 0.05) if inside else max(0.0, self.hov - 0.035)   # progressive (user 12-10 15:41)
        if inside:
            self.gx, self.gy = cur.x(), min(max(cur.y(), self.height() // 2 - 8), self.height() // 2 + 8)
        if self.hov > 0:
            rad = max(4.0, min(46.0, self.gy - 1, self.height() - self.gy - 1, self.gx - 1, self.width() - self.gx - 1))
            rg = QRadialGradient(QPointF(self.gx, self.gy), rad)
            rg.setColorAt(0, QColor(255, 220, 180, int(80 * self.hov))); rg.setColorAt(1, QColor(255, 220, 180, 0))
            p.setPen(Qt.NoPen); p.setBrush(rg); p.drawEllipse(QPointF(self.gx, self.gy), rad, rad)
        W = self._widths(p); x = getattr(self, 'lpad', self.PAD); gap = self.GAP; f, fb, fs = self.f, self.fb, self.fs

        def txt(font, col, xx, t, k=0.0, y=None):
            y = base if y is None else y; p.setFont(font)
            p.setPen(QColor(0, 0, 0, 120)); p.drawText(QPointF(xx + 0.8, y + 1), t)
            c = QColor(col)
            if k:
                c = c.lighter(100 + int(25 * k))
            p.setPen(c); p.drawText(QPointF(xx, y), t); return p.fontMetrics().horizontalAdvance(t)

        gps = getattr(self, "gaps", {})

        def pop(key, draw):
            nonlocal x
            gap = gps.get(key, self.GAP); w = W[key]; r = QRectF(x - 6, 0, w + 12, self.height()); hot = inside and r.contains(QPointF(cur))
            k = self.pops.get(key, 0.0); k = min(1.0, k + 0.055) if hot else max(0.0, k - 0.04); self.pops[key] = k
            p.save(); cx = x + w / 2; sc = 1 + 0.16 * (k * k * (3 - 2 * k))
            p.translate(cx, base - 5); p.scale(sc, sc); p.translate(-cx, -(base - 5)); draw(x, k); p.restore(); x += w + gap

        def tok(xx, k):
            cs = f"{min(999, self.tok or 0):03d}"; ps_ = f"{min(999, self.tokprev or 0):03d}"   # 025k: never moves (user 2026-12-06)
            p.setFont(fb); fm = p.fontMetrics()
            pr = min(1.0, (time.perf_counter() - self.tt) / 0.32); ez = 1 - (1 - pr) ** 3; h = 22
            p.setFont(fs); tw = p.fontMetrics().horizontalAdvance("tkns"); p.setFont(fb)
            full = fm.horizontalAdvance(cs) + fm.horizontalAdvance("k") + 3 + tw
            x0 = xx + (W["tok"] - full) / 2
            p.save(); p.setClipRect(QRectF(xx - 4, 4, 60, self.height() - 6)); cx_ = x0
            for i, ch in enumerate(cs):
                j = len(cs) - 1 - i; pch = ps_[len(ps_) - 1 - j] if j < len(ps_) else ""
                if pr >= 1 or ch == pch:
                    txt(fb, orange, cx_, ch, k)
                else:
                    if pch:
                        p.setOpacity(1 - ez); txt(fb, orange, cx_, pch, k, int(base - ez * h * 0.8))
                    p.setOpacity(ez); txt(fb, orange, cx_, ch, k, int(base + (1 - ez) * h * 0.8)); p.setOpacity(1)
                p.setFont(fb); cx_ += fm.horizontalAdvance(ch)
            p.restore(); xk = x0 + fm.horizontalAdvance(cs); xk += txt(fb, orange, xk, "k", k) + 3
            txt(fs, QColor(255, 170, 90), xk, "tkns", k)

        def stat(label, v, key):
            def d(xx, k):      # label left, value right-aligned in the fixed slot: the item's edges never move
                txt(f, silver, xx, label, k); t = f"{v:.0f}%"; p.setFont(fb)
                txt(fb, val_col(v), xx + W[key] - p.fontMetrics().horizontalAdvance(t), t, k)
            return d

        def roll(xx, cur, prev, t0, font, col, k):
            """Slot-machine digits (same as the tokens): changed characters slide up, new ones rise in."""
            p.setFont(font); fm = p.fontMetrics(); pr = min(1.0, (time.perf_counter() - t0) / 0.32); ez = 1 - (1 - pr) ** 3; h = 22
            p.save(); p.setClipRect(QRectF(xx - 2, 4, fm.horizontalAdvance(cur) + 4, self.height() - 6))
            for i, ch in enumerate(cur):
                pch = prev[i] if len(prev) == len(cur) else ""
                if pr >= 1 or ch == pch:
                    txt(font, col, xx, ch, k)
                else:
                    if pch:
                        p.setOpacity(1 - ez); txt(font, col, xx, pch, k, int(base - ez * h * 0.8))
                    p.setOpacity(ez); txt(font, col, xx, ch, k, int(base + (1 - ez) * h * 0.8)); p.setOpacity(1)
                p.setFont(font); xx += fm.horizontalAdvance(ch)
            p.restore(); return xx

        def net(xx, k):      # fixed 4 digits, rolling (user 2026-12-06); orange while downloading
            dc = orange if self.downloading() else white; t0 = getattr(self, "nt", 0)
            xx += txt(fb, dc, xx, "\u2193", k)
            xx = roll(xx, getattr(self, "dn_s", "0000 KB/s"), getattr(self, "dn_p", ""), t0, fb, dc, k)
            xx += txt(fb, white, xx, "  \u2191", k)
            roll(xx, getattr(self, "up_s", "0000 KB/s"), getattr(self, "up_p", ""), t0, fb, white, k)

        def web(xx, k):      # globe = built-in browser (user 12-11)
            self._web_rect = QRectF(xx - 6, 0, W["web"] + 12, self.height()); r = DL_D / 2; c = QPointF(xx + W["web"] / 2, base - 5)
            p.setPen(QPen(QColor(255, 159, 67, 150 + int(100 * k)), 1.2)); p.setBrush(Qt.NoBrush)
            p.drawEllipse(c, r - 0.6, r - 0.6); p.drawEllipse(c, r * 0.42, r - 0.6)
            p.drawLine(QPointF(c.x() - r + 0.6, c.y()), QPointF(c.x() + r - 0.6, c.y()))

        def dls(xx, k):
            self._dl_rect = QRectF(xx - 4, 0, W["dl"] + 8, self.height())
            if not self.dl.tracks:      # idle (user 2026-12-05 14:14): faint empty ring + centre square, the slot always shows
                r = DL_D / 2; cy = base - 5; c = QPointF(xx + W["dl"] - r, cy)
                p.setPen(QPen(QColor(255, 159, 67, 95), 1.2)); p.setBrush(Qt.NoBrush); p.drawEllipse(QRectF(c.x() - r, cy - r, DL_D, DL_D).adjusted(0.6, 0.6, -0.6, -0.6))
                _arrow(p, c, QColor(255, 159, 67, 135))
                return
            now = time.perf_counter(); r = DL_D / 2; cy = base - 5      # dl.step() runs in _frame/sample
            for tr in self.dl.order():
                a = self.dl.alpha(tr, now)
                if a <= 0:
                    continue
                c = QPointF(xx + W["dl"] - r - tr.x, cy); box = QRectF(c.x() - r, cy - r, DL_D, DL_D)
                full = 0.0 if tr.done_t is None else min(1.0, max(0.0, (now - tr.done_t - 0.12) / 0.18))
                if full < 1.0:
                    p.setOpacity(a * (1 - full))
                    p.setPen(QPen(QColor(255, 159, 67, 120), 1.2)); p.setBrush(Qt.NoBrush); p.drawEllipse(box.adjusted(0.6, 0.6, -0.6, -0.6))
                    if tr.pct is None and not tr.done:      # unknown progress: short arc slowly rotating
                        p.setPen(QPen(orange, 2.0, Qt.SolidLine, Qt.RoundCap))
                        p.drawArc(box.adjusted(1, 1, -1, -1), int((90 - (now * 216) % 360) * 16), -70 * 16)
                    else:                                   # pie + rim arc grow clockwise from 12 o'clock
                        span = -int(360 * 16 * tr.shown)
                        p.setPen(Qt.NoPen); p.setBrush(QColor(255, 159, 67, 90)); p.drawPie(box, 90 * 16, span)
                        p.setPen(QPen(orange, 2.0, Qt.SolidLine, Qt.FlatCap)); p.setBrush(Qt.NoBrush)
                        p.drawArc(box.adjusted(1, 1, -1, -1), 90 * 16, span)
                    _arrow(p, c, orange)
                if full > 0:
                    p.setOpacity(a * full); p.setPen(Qt.NoPen); p.setBrush(orange)
                    rr = r * (0.85 + 0.15 * full); p.drawEllipse(c, rr, rr)
            p.setOpacity(1)

        pop("cpu", stat("CPU", self.cpu, "cpu")); pop("gpu", stat("GPU", _gpu[0], "gpu")); pop("ram", stat("RAM", self.ram, "ram")); pop("tok", tok)
        pop("net", net); pop("dl", dls); pop("web", web)      # no red dot (user 2026-12-06): background work is told in words, not a light
        p.end()
