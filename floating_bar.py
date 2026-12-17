"""The always-on-top lyrics bar: previous line, current line (big), next line.

By default it draws only the words, with an outline so they stay readable on anything.
Every second it looks at what's behind the bar and picks light or dark text to match.
Hover over it to see a faint panel you can drag; right-click for options.
"""
from PySide6.QtCore import QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import (QAction, QActionGroup, QColor, QFont, QFontMetricsF, QPainter,
                           QPainterPath, QPen)
from PySide6.QtWidgets import QApplication, QMenu, QWidget

# (current line fill, other lines fill, outline) for each text colour mode
PALETTES = {
    "light": (QColor("#ffd54a"), QColor(255, 255, 255, 215), QColor(0, 0, 0, 210)),
    "dark": (QColor("#4a2fc4"), QColor(25, 25, 35, 225), QColor(255, 255, 255, 220)),
}


class FloatingBar(QWidget):
    moved = Signal(QPoint)
    hidden_by_user = Signal()
    style_changed = Signal(int, int)      # font size, width
    look_changed = Signal(str, bool)      # colour mode ("auto"/"light"/"dark"), backdrop on/off
    viz_toggled = Signal(bool)            # visualizer strip under the words on/off
    VIZ_H = 26

    def __init__(self, font_size=16, width=620, family="Segoe UI", colour="auto", backdrop=False):
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("HumAlong bar")
        self.font_size, self.bar_width, self.family = font_size, width, family
        self.colour, self.backdrop = colour, backdrop
        self.auto_tone = "light"          # what "auto" picked last
        self.lines = ("", "♪  HumAlong", "")
        self.show_viz = False             # set by the main window when the visualizer is on
        self.viz_wanted = True            # user's choice (right-click menu)
        self.levels = []
        self._drag = None
        self._hover = False
        self._layout = []                 # [(font, [text rows], current?)]
        self._relayout()

        self._probe = QTimer(self)        # re-check the background behind the bar
        self._probe.timeout.connect(self._check_background)
        self._probe.start(1000)

    # ------------------------------------------------------------------ text
    def set_viz(self, on):
        on = bool(on)
        if on != self.show_viz:
            self.show_viz = on
            self._relayout()

    def set_levels(self, levels):
        self.levels = levels
        if self.show_viz and self.isVisible():
            self.update()

    def set_family(self, family):
        self.family = family
        self._relayout()

    def set_lines(self, prev, cur, nxt):
        new = (prev or "", cur or "♪", nxt or "")
        if new != self.lines:
            self.lines = new
            self._relayout()

    def _fonts(self):
        small = QFont(self.family, max(9, int(self.font_size * 0.62)))
        small.setWeight(QFont.DemiBold)
        big = QFont(self.family, self.font_size)
        big.setBold(True)
        return small, big

    def _wrap(self, text, font, width):
        """Split text into rows that fit `width` (no wrapping inside a word)."""
        fm = QFontMetricsF(font)
        rows, cur = [], ""
        for word in text.split():
            trial = f"{cur} {word}".strip()
            if fm.horizontalAdvance(trial) <= width or not cur:
                cur = trial
            else:
                rows.append(cur)
                cur = word
        if cur or not rows:
            rows.append(cur)
        return rows

    def _relayout(self):
        small, big = self._fonts()
        inner = self.bar_width - 36
        self._layout = [(small, self._wrap(self.lines[0], small, inner), False),
                        (big, self._wrap(self.lines[1], big, inner), True),
                        (small, self._wrap(self.lines[2], small, inner), False)]
        h = 14
        for font, rows, _ in self._layout:
            h += QFontMetricsF(font).lineSpacing() * len(rows) + 4
        if self.show_viz:
            h += self.VIZ_H
        self.setFixedSize(self.bar_width, int(h + 10))
        self.update()

    # ------------------------------------------------------------------ colours
    def _tone(self):
        return self.auto_tone if self.colour == "auto" else self.colour

    def _check_background(self):
        """Median brightness of the screen behind the bar. The median ignores our own letters,
        which only cover a small part of the area."""
        if self.colour != "auto" or not self.isVisible():
            return
        scr = self.screen() or QApplication.primaryScreen()
        if scr is None:
            return
        g = self.frameGeometry()
        sg = scr.geometry()
        img = scr.grabWindow(0, g.x() - sg.x(), g.y() - sg.y(), g.width(), g.height())
        if img.isNull():
            return
        img = img.toImage().scaled(48, 12)
        lum = sorted(0.2126 * QColor(img.pixel(x, y)).redF() + 0.7152 * QColor(img.pixel(x, y)).greenF()
                     + 0.0722 * QColor(img.pixel(x, y)).blueF()
                     for y in range(img.height()) for x in range(img.width()))
        median = lum[len(lum) // 2]
        # Hysteresis so it doesn't flicker on mid-grey backgrounds
        tone = self.auto_tone
        if median > 0.62:
            tone = "dark"
        elif median < 0.45:
            tone = "light"
        if tone != self.auto_tone:
            self.auto_tone = tone
            self.update()

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(Qt.NoPen)
        if self.backdrop:
            p.setBrush(QColor(16, 16, 22, 200))
        elif self._hover:
            p.setBrush(QColor(128, 128, 140, 70))           # faint panel so you can see where to drag
        else:
            p.setBrush(QColor(0, 0, 0, 1))                  # invisible, but keeps the bar clickable
        p.drawRoundedRect(r, 14, 14)

        cur_fill, other_fill, outline = PALETTES["light" if self.backdrop else self._tone()]
        y = 10.0
        for font, rows, current in self._layout:
            fm = QFontMetricsF(font)
            for row in rows:
                y += fm.ascent()
                x = (self.width() - fm.horizontalAdvance(row)) / 2
                path = QPainterPath()
                path.addText(QPointF(x, y), font, row)
                if not self.backdrop:
                    pen = QPen(outline, 4.0 if current else 3.0)
                    pen.setJoinStyle(Qt.RoundJoin)
                    p.strokePath(path, pen)
                p.fillPath(path, cur_fill if current else other_fill)
                y += fm.descent() + fm.leading()
            y += 4
        if self.show_viz and self.levels:
            from visualizer import paint_bars
            paint_bars(p, QRectF(18, self.height() - self.VIZ_H - 8, self.width() - 36, self.VIZ_H),
                       self.levels, alpha=210, radius=1.5)

    # ------------------------------------------------------------------ mouse
    def enterEvent(self, _):
        self._hover = True
        self.update()

    def leaveEvent(self, _):
        self._hover = False
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._drag is not None and e.buttons() & Qt.LeftButton:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        if self._drag is not None:
            self._drag = None
            self.moved.emit(self.pos())
            QTimer.singleShot(50, self._check_background)

    def wheelEvent(self, e):
        """Scroll on the bar to change the text size."""
        self._resize_font(1 if e.angleDelta().y() > 0 else -1)

    def _resize_font(self, step):
        self.font_size = max(10, min(48, self.font_size + step))
        self._relayout()
        self.style_changed.emit(self.font_size, self.bar_width)

    def _resize_width(self, step):
        self.bar_width = max(400, min(1800, self.bar_width + step))
        self._relayout()
        self.style_changed.emit(self.font_size, self.bar_width)

    def _set_look(self, colour=None, backdrop=None):
        if colour is not None:
            self.colour = colour
        if backdrop is not None:
            self.backdrop = backdrop
        self.update()
        self._check_background()
        self.look_changed.emit(self.colour, self.backdrop)

    def contextMenuEvent(self, e):
        m = QMenu(self)
        for text, fn in (("Bigger text", lambda: self._resize_font(2)),
                         ("Smaller text", lambda: self._resize_font(-2)),
                         ("Wider", lambda: self._resize_width(120)),
                         ("Narrower", lambda: self._resize_width(-120))):
            a = QAction(text, m)
            a.triggered.connect(fn)
            m.addAction(a)
        m.addSeparator()
        colours = m.addMenu("Text colour")
        group = QActionGroup(colours)
        for key, label in (("auto", "Auto (match the background)"), ("light", "Light"), ("dark", "Dark")):
            a = QAction(label, colours, checkable=True, checked=self.colour == key)
            a.triggered.connect(lambda _=False, k=key: self._set_look(colour=k))
            group.addAction(a)
            colours.addAction(a)
        bd = QAction("Dark panel behind the words", m, checkable=True, checked=self.backdrop)
        bd.triggered.connect(lambda on: self._set_look(backdrop=on))
        m.addAction(bd)
        vz = QAction("Visualizer under the words", m, checkable=True, checked=self.viz_wanted)
        vz.triggered.connect(lambda on: self.viz_toggled.emit(on))
        m.addAction(vz)
        m.addSeparator()
        hide = QAction("Hide bar  (Ctrl+Alt+L)", m)
        hide.triggered.connect(self._hide)
        m.addAction(hide)
        m.exec(e.globalPos())

    def _hide(self):
        self.hide()
        self.hidden_by_user.emit()
