"""Music visualizer: frequency bars that move with whatever is playing.

It listens to the PC's sound output (or the microphone when 🎤 Listen uses the mic), so it
works the same for dropped songs, Spotify, YouTube and anything else. Nothing is recorded or
saved: only the last moment of sound is kept in memory to draw the bars.
"""
import math

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QLinearGradient, QPainter
from PySide6.QtWidgets import QWidget

BANDS = 40
FFT_SIZE = 1024
SR = 16000                  # AudioTap's rate (see live.py)
LOW_HZ, HIGH_HZ = 40, 7500


class Analyzer:
    """Turns the newest audio into BANDS smoothed levels 0..1 (fast rise, slow fall)."""

    def __init__(self, source="pc"):
        from live import AudioTap
        self.source = source
        self.tap = AudioTap(source, keep=2)
        self.tap.start()
        self.levels = [0.0] * BANDS
        self.peak = 0.02                  # running loudness, so quiet and loud songs both fill the bars
        edges = [LOW_HZ * (HIGH_HZ / LOW_HZ) ** (i / BANDS) for i in range(BANDS + 1)]
        self.bins = [(max(1, int(lo * FFT_SIZE / SR)), max(2, int(hi * FFT_SIZE / SR)))
                     for lo, hi in zip(edges, edges[1:])]
        self.window = None

    @property
    def error(self):
        return self.tap.error

    def stop(self):
        self.tap.stop()

    def update(self):
        import numpy as np
        audio, _t = self.tap.snapshot(FFT_SIZE / SR + 0.01)
        if len(audio) < FFT_SIZE:
            target = [0.0] * BANDS
        else:
            if self.window is None:
                self.window = np.hanning(FFT_SIZE).astype("float32")
            spec = np.abs(np.fft.rfft(audio[-FFT_SIZE:] * self.window))
            raw = []
            for lo, hi in self.bins:
                hi = max(hi, lo + 1)
                raw.append(float(spec[lo:hi].mean()) * (1 + 0.15 * len(raw)))   # lift the highs a little
            loud = max(raw) if raw else 0.0
            self.peak = max(loud, self.peak * 0.995, 0.02)
            target = [min(1.0, math.sqrt(v / self.peak)) if loud > 1e-4 else 0.0 for v in raw]
        self.levels = [t if t > l else l * 0.86 + t * 0.14 for l, t in zip(self.levels, target)]
        return self.levels


def paint_bars(p, rect, levels, alpha=255, gap=0.28, radius=2.0):
    """Draw rounded bars from the bottom of rect, purple to yellow."""
    if not levels:
        return
    n = len(levels)
    w = rect.width() / n
    grad = QLinearGradient(rect.left(), rect.bottom(), rect.left(), rect.top())
    grad.setColorAt(0.0, QColor(106, 92, 240, alpha))
    grad.setColorAt(0.6, QColor(190, 110, 220, alpha))
    grad.setColorAt(1.0, QColor(255, 213, 74, alpha))
    p.setPen(Qt.NoPen)
    p.setBrush(grad)
    for i, v in enumerate(levels):
        h = max(2.0, v * rect.height())
        x = rect.left() + i * w + w * gap / 2
        p.drawRoundedRect(QRectF(x, rect.bottom() - h, w * (1 - gap), h), radius, radius)


class VisualizerWidget(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.levels = [0.0] * BANDS
        self.setMinimumHeight(56)
        self.setMaximumHeight(72)

    def set_levels(self, levels):
        self.levels = levels
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        paint_bars(p, QRectF(self.rect()).adjusted(4, 4, -4, -2), self.levels)
