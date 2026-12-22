"""Question card (user 2026-12-10): Claude-Code-style multiple choice. Borg writes [[ASK]]{json}[[/ASK]] in a reply:
{"questions":[{"header":"X37","q":"Question?","options":[{"label":"...","why":"...","rec":true}, ...]}]}
Keys: Left/Right = question tabs, Up/Down = option, Enter = pick + next, 1-9 = pick, Esc = close.
Last tab = summary with Send. Every question also has a 'type your own answer' line."""
from PySide6.QtCore import Qt, QTimer, QPoint, QRectF, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QFont, QPainter, QColor, QPainterPath, QFontMetricsF, QPixmap, QRegion
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QScrollArea, QFrame, QGraphicsOpacityEffect

ACC = "#ff9f43"
SLIDE_MS, GROW_MS, PAGE_MS = 260, 300, 340   # PAGE = content sliding sideways between tabs (user 2026-12-11)
#    # underline slide + card height, eased like the top Borg/Cyberspace tabs (user 2026-12-10)


class _Slide:
    """One orange underline that glides from where it is to a target widget (target followed live)."""
    def __init__(self, card):
        self.card, self.frm, self.get, self.t = card, None, None, 1.0
        self.an = QVariantAnimation(card); self.an.setDuration(SLIDE_MS); self.an.setEasingCurve(QEasingCurve.InOutCubic)
        self.an.setStartValue(0.0); self.an.setEndValue(1.0); self.an.valueChanged.connect(self._tick)

    def _tick(self, v):
        self.t = float(v); self.card.update()

    def now(self):
        try:
            tg = self.get() if self.get else None
        except RuntimeError:        # target widget already deleted
            tg = None
        if tg is None:
            return None
        if self.frm is None or self.t >= 1.0:
            return tg
        f, t = self.frm, self.t
        return QRectF(f.x() + (tg.x() - f.x()) * t, f.y() + (tg.y() - f.y()) * t,
                      f.width() + (tg.width() - f.width()) * t, f.height() + (tg.height() - f.height()) * t)

    def freeze(self):               # remember the painted spot before the old widgets go
        self.frm = self.now()

    def to(self, getter):
        self.get = getter; self.an.stop(); self.t = 0.0 if self.frm is not None else 1.0
        if self.frm is not None:
            self.an.start()
        self.card.update()


def parse(raw):
    import json
    d = json.loads(raw)
    qs = d.get("questions", d) if isinstance(d, dict) else d
    out = []
    for i, q in enumerate(qs or []):
        if not isinstance(q, dict):
            continue
        opts = []
        for o in q.get("options") or []:
            o = o if isinstance(o, dict) else {"label": str(o)}
            opts.append({"label": str(o.get("label", "")).strip(), "why": str(o.get("why", "") or o.get("description", "")).strip(),
                         "rec": bool(o.get("rec") or o.get("recommended"))})
        out.append({"header": str(q.get("header") or f"Q{i + 1}")[:18], "q": str(q.get("q") or q.get("question") or ""), "options": opts,
                    "locked": str(q.get("locked") or "") if q.get("locked") not in (None, False) else ""})
    return out


def meta(raw):
    """Point-by-point mode (user 2026-12-10): {"points":true,"current":2,"questions":[...,{"locked":"chosen answer"}]}."""
    import json
    d = json.loads(raw)
    if not isinstance(d, dict):
        return False, 0
    return bool(d.get("points")), int(d.get("current") or 0)


class _Row(QFrame):
    def __init__(self, card, idx):
        super().__init__(); self.card, self.idx = card, idx; self.setCursor(Qt.PointingHandCursor)

    def mousePressEvent(self, e):
        self.card._click(self.idx)


class AskCard(QWidget):
    def __init__(self, parent, questions, on_send, on_close=None, points=False, current=0):
        super().__init__(parent)
        self.qs, self.on_send, self.on_close, self.points = questions, on_send, on_close, points
        self.ans = [None] * len(questions)          # (index, text)
        self.own = [""] * len(questions)
        self.tab, self.cur = 0, [0] * len(questions)
        for i, q in enumerate(questions):           # start on the recommended option
            self.cur[i] = next((k for k, o in enumerate(q["options"]) if o["rec"]), 0)
            if q.get("locked"):
                self.ans[i] = (-1, q["locked"])
        if points:
            self.tab = max(0, min(len(questions) - 1, current))
        self.setFocusPolicy(Qt.ClickFocus); self.setStyleSheet("QLabel{background:transparent}")
        lay = QVBoxLayout(self); lay.setContentsMargins(12, 7, 12, 7); lay.setSpacing(4)
        self.tabs = QHBoxLayout(); self.tabs.setSpacing(6); lay.addLayout(self.tabs)
        self.title = QLabel(); self.title.setWordWrap(True); self.title.setStyleSheet("color:#f2f4f8;font:600 10pt 'Segoe UI'")
        # everything below the tab row lives in one 'page' that slides left/right on a tab change (user 2026-12-11)
        self.page = QWidget(); pl = QVBoxLayout(self.page); pl.setContentsMargins(0, 0, 0, 0); pl.setSpacing(4)
        lay.addWidget(self.page, 1); pl.addWidget(self.title)
        self.body = QWidget(); self.bl = QVBoxLayout(self.body); self.bl.setContentsMargins(0, 0, 0, 0); self.bl.setSpacing(5)
        pl.addWidget(self.body)   # no scroll area: card grows so every option shows (user 2026-12-10)
        self.own_in = QLineEdit(); self.own_in.setPlaceholderText("Or type your own answer, then Enter")
        self.own_in.setStyleSheet("QLineEdit{background:rgba(255,255,255,0.06);color:#e6e9ef;border:1px solid rgba(255,255,255,0.14);"
                                  "border-radius:6px;padding:5px 8px;font:9.5pt 'Segoe UI'}QLineEdit:focus{border-color:%s}" % ACC)
        self.own_in.returnPressed.connect(self._own_done); self.own_in.installEventFilter(self)
        pl.addWidget(self.own_in); pl.addStretch(1)
        foot = QHBoxLayout(); self.hint = QLabel(); self.hint.setStyleSheet("color:rgba(255,255,255,0.45);font:8pt 'Segoe UI'")
        foot.addWidget(self.hint, 1)
        self.send_b = QPushButton("Send answers"); self.send_b.setCursor(Qt.PointingHandCursor); self.send_b.clicked.connect(self._send)
        self.send_b.setStyleSheet("QPushButton{background:%s;color:#1a1208;border:none;border-radius:6px;padding:5px 14px;"
                                  "font:600 9.5pt 'Segoe UI'}QPushButton:hover{background:#ffb36b}" % ACC)
        x = QPushButton("\u2715"); x.setCursor(Qt.PointingHandCursor); x.setFixedSize(24, 24); x.clicked.connect(self.close_card)
        x.setStyleSheet("QPushButton{background:transparent;color:rgba(255,255,255,0.5);border:none;font:11pt 'Segoe UI'}"
                        "QPushButton:hover{color:white}")
        foot.addWidget(self.send_b); foot.addWidget(x); pl.addLayout(foot)
        self._tab_ul, self._opt_ul, self._h_an = _Slide(self), _Slide(self), None
        self._fx = QGraphicsOpacityEffect(self.page); self._fx.setEnabled(False); self.page.setGraphicsEffect(self._fx)
        self._pm_old = self._pm_new = self._ul_old = None; self._st, self._dir, self._fixed_w = 1.0, 1, -1
        self._measuring = self._routing = False
        self._pg_an = QVariantAnimation(self); self._pg_an.setDuration(PAGE_MS); self._pg_an.setEasingCurve(QEasingCurve.OutCubic)
        self._pg_an.setStartValue(0.0); self._pg_an.setEndValue(1.0)
        self._pg_an.valueChanged.connect(lambda v: (setattr(self, "_st", float(v)), self.update()))
        self._pg_an.finished.connect(self._slide_done)
        self.render()

    # ---- drawing ----
    def paintEvent(self, e):
        p = QPainter(self); p.setRenderHint(QPainter.Antialiasing)
        path = QPainterPath(); path.addRoundedRect(self.rect().adjusted(1, 1, -1, -1), 12, 12)
        p.setPen(QColor(255, 159, 67, 220)); p.drawPath(path)   # outline only, chat background shows (user 2026-12-10)
        p.setPen(Qt.NoPen); p.setBrush(QColor(ACC))
        sliding = self._pm_old is not None
        for ul in ((self._tab_ul,) if sliding else (self._tab_ul, self._opt_ul)):   # sliding underlines, no boxes (user 2026-12-10)
            r = ul.now()
            if r is not None and r.width() > 1:
                p.drawRoundedRect(r, 1, 1)
        if sliding:                                  # old page leaves one side, new page arrives from the other (user 2026-12-11)
            g = self.page.geometry(); W = self.width() - 6; t, d = self._st, self._dir
            p.setClipRect(QRectF(3, g.y() - 4, W, g.height() + 6))
            ox, nx = -d * W * t, d * W * (1 - t)
            p.drawPixmap(QPoint(int(g.x() + ox), g.y()), self._pm_old)
            if self._ul_old is not None:
                p.drawRoundedRect(self._ul_old.translated(ox, 0), 1, 1)
            if self._pm_new is not None:
                p.drawPixmap(QPoint(int(g.x() + nx), g.y()), self._pm_new)
                r = self._opt_ul.now()
                if r is not None and r.width() > 1:
                    p.drawRoundedRect(r.translated(nx, 0), 1, 1)
        p.end()

    def _snap(self):
        dpr = self.devicePixelRatioF(); sz = self.page.size()
        pm = QPixmap(max(1, int(sz.width() * dpr)), max(1, int(sz.height() * dpr))); pm.setDevicePixelRatio(dpr); pm.fill(Qt.transparent)
        en = self._fx.isEnabled(); self._fx.setEnabled(False)
        self.page.render(pm, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
        self._fx.setEnabled(en); return pm

    def _slide_done(self):
        self._pm_old = self._pm_new = self._ul_old = None; self._fx.setEnabled(False); self.update()

    def _fit_height(self):
        """ONE fixed card size = the tallest tab, so switching never resizes (user 2026-12-11)."""
        w = self.width()
        if w <= 50 or w == self._fixed_w or self._measuring:
            return
        self._fixed_w, self._measuring, keep, best = w, True, self.tab, 0
        lay = self.layout()
        try:
            for i in range(len(self.qs) + (0 if self.points else 1)):
                self.tab = i; self.render(); lay.activate()
                best = max(best, lay.totalHeightForWidth(w) if lay.hasHeightForWidth() else lay.totalSizeHint().height())
            self.tab = keep; self.render()
        finally:
            self._measuring = False
        for ul in (self._tab_ul, self._opt_ul):
            ul.an.stop(); ul.frm, ul.t = None, 1.0
        if best > 0:
            self.setFixedHeight(best + 6)

    def resizeEvent(self, e):
        super().resizeEvent(e); QTimer.singleShot(0, self._fit_height)

    def showEvent(self, e):
        super().showEvent(e); QTimer.singleShot(0, self._fit_height)

    def _summary(self):
        return not self.points and self.tab == len(self.qs)

    def render(self, slide=False):
        slide = slide and self.isVisible() and not self._measuring and self.page.width() > 10
        self._tab_ul.freeze(); self._opt_ul.freeze()
        if slide:
            if self._pg_an.state() == QVariantAnimation.Running:   # switched again mid-slide: start from what shows now
                self._pg_an.stop(); self._slide_done()
            self._pm_old, self._ul_old = self._snap(), self._opt_ul.frm
        while self.tabs.count():
            w = self.tabs.takeAt(0).widget()
            if w:
                w.hide(); w.deleteLater()
        names = [q["header"] for q in self.qs] + ([] if self.points else ["Summary"])
        for i, n in enumerate(names):
            done = i < len(self.qs) and self.ans[i] is not None
            lb = QLabel(("\u2713 " if done else "") + n); lb.setCursor(Qt.PointingHandCursor)
            on = i == self.tab
            lb.setStyleSheet("QLabel{padding:2px 9px 5px 9px;font:600 8.5pt 'Segoe UI';color:%s;background:transparent;border:none}" % (
                ACC if on else ("rgba(159,224,168,0.8)" if done else "rgba(255,159,67,0.5)")))
            lb.mousePressEvent = lambda e, i=i: self.go(i)
            self.tabs.addWidget(lb); lb.show()
            if on:
                self._tab_ul.to(lambda lb=lb: QRectF(lb.mapTo(self, QPoint(9, lb.height() - 2)).x(), lb.mapTo(self, QPoint(0, lb.height() - 2)).y(),
                                                       lb.width() - 18, 2))
        self.tabs.addStretch(1)
        while self.bl.count():
            it = self.bl.takeAt(0); w = it.widget()
            if w:
                w.hide(); w.deleteLater()
        opt_target = None
        if self._summary():
            self.title.setText("Summary \u2014 check, then Send (Enter)")
            for i, q in enumerate(self.qs):
                a = self.ans[i][1] if self.ans[i] else "(no answer \u2014 skipped)"
                lb = QLabel(f"<b style='color:{ACC}'>{q['header']}</b> &nbsp;<span style='color:#cfd3dc'>{_esc(q['q'])}</span><br>"
                            f"<span style='color:{'#f2f4f8' if self.ans[i] else '#888'}'>\u2192 {_esc(a)}</span>")
                lb.setWordWrap(True); lb.setStyleSheet("font:9.5pt 'Segoe UI';padding:3px 2px")
                lb.mousePressEvent = lambda e, i=i: self.go(i)
                self.bl.addWidget(lb); lb.show()
            self.own_in.hide(); self.send_b.show()
            self.hint.setText("\u2190 \u2192 questions \u00b7 Enter send \u00b7 Esc close")
        else:
            q = self.qs[self.tab]
            self.title.setText(q["q"] + (f"  <span style='color:#9fe0a8'>\u2713 locked: {_esc(q['locked'])}</span>" if q.get("locked") else ""))
            for k, o in enumerate(q["options"]):
                r = _Row(self, k); rl = QVBoxLayout(r); rl.setContentsMargins(2, 3, 8, 5); rl.setSpacing(0)
                picked = self.ans[self.tab] is not None and self.ans[self.tab][0] == k
                on = k == self.cur[self.tab]
                top = QLabel(f"<span style='color:{ACC if on else 'rgba(255,255,255,0.45)'}'>{k + 1}.</span> {_esc(o['label'])}"
                             + (f" <span style='color:{ACC};font-size:8pt'>\u2605 Recommended</span>" if o["rec"] else "")
                             + (" <span style='color:#9fe0a8'>\u2713</span>" if picked else "")
                             + (f" <span style='color:rgba(255,255,255,0.5);font-size:8.5pt'>\u2014 {_esc(o['why'])}</span>" if o["why"] else ""))
                top.setWordWrap(False); top.setStyleSheet("color:%s;font:9.5pt 'Segoe UI'" % ("#ffffff" if on else "#c9ced8")); rl.addWidget(top)
                r.setStyleSheet("_Row{background:transparent;border:none}")   # no boxes, just the sliding underline (user 2026-12-10)
                if on:
                    lead = f"{k + 1}. {o['label']}"
                    opt_target = lambda top=top, lead=lead: QRectF(top.mapTo(self, QPoint(0, 0)).x(), top.mapTo(self, QPoint(0, top.height() + 1)).y(),
                                                                   QFontMetricsF(top.font()).horizontalAdvance(lead), 2)
                wrap = QWidget(); wl = QHBoxLayout(wrap); wl.setContentsMargins(0, 0, 0, 0)
                wl.addWidget(r); wl.addStretch(1)   # box ends at the last word (user 2026-12-10)
                self.bl.addWidget(wrap); wrap.show()
            self.own_in.show(); self.own_in.setText(self.own[self.tab]); self.send_b.hide()
            self.hint.setText("Click an option to tell Borg \u00b7 or just talk \u00b7 card stays until the topic is done" if self.points else
                              "\u2191 \u2193 choose \u00b7 Enter pick + next \u00b7 \u2190 \u2192 questions \u00b7 type + Enter = message to Borg")
        if slide:
            self._opt_ul.frm = None                      # the option underline rides with its page instead of gliding
        self._opt_ul.to(opt_target)
        if slide:
            self.layout().activate(); self._pm_new = self._snap()
            self._fx.setOpacity(0.0); self._fx.setEnabled(True); self._st = 0.0; self._pg_an.start()

    def _grow(self, old_h):
        """Card height glides to its new size instead of jumping (user 2026-12-10)."""
        lay = self.layout(); lay.activate()
        new_h = lay.totalHeightForWidth(self.width()) if lay.hasHeightForWidth() else lay.totalSizeHint().height()
        if self._h_an is not None:
            self._h_an.stop()
        if old_h is None or new_h <= 0 or abs(new_h - old_h) < 3:
            self.setMinimumHeight(0); self.setMaximumHeight(16777215); return
        a = self._h_an = QVariantAnimation(self); a.setDuration(GROW_MS); a.setEasingCurve(QEasingCurve.InOutCubic)
        a.setStartValue(old_h); a.setEndValue(new_h); self.setFixedHeight(old_h)
        a.valueChanged.connect(lambda v: self.setFixedHeight(int(v)))
        a.finished.connect(lambda: (self.setMinimumHeight(0), self.setMaximumHeight(16777215)))
        a.start()

    # ---- actions ----
    def go(self, i):
        n = max(0, min(len(self.qs) - (1 if self.points else 0), i))
        if n != self.tab:
            self._dir = 1 if n > self.tab else -1      # forward = old goes left, new comes from the right; back = reverse
        ch = n != self.tab; self.tab = n; self.render(slide=ch)
        if not self._routing:                          # keys from the chat box: the box keeps its cursor
            self.setFocus()

    def route_key(self, e, typed):
        """Chat box hands keys to the card (user 2026-12-11): Up/Down = choose, and with an EMPTY box Enter = validate + next,
        Left/Right = tabs. With text in the box, Enter sends the message to Borg as usual."""
        try:
            if not self.isVisible():
                return False
        except RuntimeError:
            return False
        if e.modifiers() & (Qt.ControlModifier | Qt.AltModifier | Qt.ShiftModifier | Qt.MetaModifier):
            return False
        k, empty = e.key(), not typed.strip()
        if not ((k in (Qt.Key_Up, Qt.Key_Down) and "\n" not in typed)
                or (empty and k in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Return, Qt.Key_Enter))):
            return False
        self._routing = True
        try:
            self.keyPressEvent(e)
        finally:
            self._routing = False
        return True

    def _click(self, k):
        self.cur[self.tab] = k; self.pick(k)

    def pick(self, k):
        q = self.qs[self.tab]
        if self.points and 0 <= k < len(q["options"]):
            self.cur[self.tab] = k; self.render(); self.on_send(f"{q['header']}: {q['options'][k]['label']}"); return
        if 0 <= k < len(q["options"]):
            self.ans[self.tab] = (k, q["options"][k]["label"]); self.own[self.tab] = ""
            self.go(self.tab + 1)

    def _own_done(self):
        t = self.own_in.text().strip()
        if t and self.points:
            self.own_in.clear(); self.on_send(f"{self.qs[self.tab]['header']}: {t}"); return
        if t and not self._summary():
            self.own[self.tab] = t; self.ans[self.tab] = (-1, t); self.go(self.tab + 1)

    def eventFilter(self, o, e):
        from PySide6.QtCore import QEvent
        if o is self.own_in and e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Up, Qt.Key_Down, Qt.Key_Escape):
            self.setFocus(); self.keyPressEvent(e); return True
        return False

    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            return self.close_card()
        if k == Qt.Key_Left:
            return self.go(self.tab - 1)
        if k == Qt.Key_Right:
            return self.go(self.tab + 1)
        if self._summary():
            if k in (Qt.Key_Return, Qt.Key_Enter):
                self._send()
            return
        n = len(self.qs[self.tab]["options"])
        if k in (Qt.Key_Up, Qt.Key_Down) and n:
            self.cur[self.tab] = (self.cur[self.tab] + (1 if k == Qt.Key_Down else -1)) % n; self.render()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self.pick(self.cur[self.tab])
        elif Qt.Key_1 <= k <= Qt.Key_9:
            self.cur[self.tab] = k - Qt.Key_1; self.pick(k - Qt.Key_1)
        elif e.text() and e.text().isprintable():     # start typing = own answer
            self.own_in.setFocus(); self.own_in.setText(self.own_in.text() + e.text())

    def answer_text(self):
        lines = ["My answers:"]
        for i, q in enumerate(self.qs):
            a = self.ans[i]
            lines.append(f"- {q['header']}: " + ("(skipped)" if not a else (a[1] + (" [own answer]" if a[0] < 0 else ""))))
        return "\n".join(lines)

    def _send(self):
        if getattr(self, "_sent", False):
            return
        self._sent = True; t = self.answer_text(); self.close_card(); self.on_send(t)

    def close_card(self):
        self.hide(); self.deleteLater()
        if self.on_close:
            self.on_close()


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
