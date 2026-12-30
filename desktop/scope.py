"""Per-stem oscilloscope grid: corrscope-style trigger, period-centred display, auto gain."""
from __future__ import annotations

import math

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

import config

_EPS = 1e-12


def _copy_padded(src, start, out):
    """Copy src[start:start+len(out)] into out, zero-filled outside src."""
    out.fill(0.0)
    a = max(start, 0)
    b = min(start + out.shape[0], src.shape[0])
    if b > a:
        out[a - start:b - start] = src[a:b]


class StemTracer:
    """Display state of one stem. Call update() once per redraw with the playhead frame."""

    def __init__(self, mono, sr, window_ms, center):
        self.mono = mono
        self.center = bool(center)
        dec = config.SCOPE_DECIMATION
        self.dec = dec
        self.dec_sr = sr / dec
        self.W = max(dec, int(round(window_ms * sr / 1000.0)))
        self.half = self.W // 2
        self.Wd = self.W // dec
        self.off = self.half // dec if self.center else 0
        self._hmax = max(self.W, int(config.SCOPE_MAX_SEARCH_S * sr))
        self.period = 0
        self.env = 0.0
        self._since_period = config.PERIOD_UPDATE_S
        region = 2 * self._hmax + self.W + self.half
        self._region = np.zeros(region, np.float32)
        self._dec = np.zeros(region // dec + 1, np.float32)
        self._seg = np.zeros(config.PERIOD_ANALYSIS_SAMPLES, np.float32)
        self._ref = np.zeros(self.Wd, np.float32)
        self._disp = np.zeros(self.W, np.float32)
        self.step = math.ceil(self.W / config.SCOPE_MAX_POINTS)
        self.npts = math.ceil(self.W / self.step)
        self.xs = np.linspace(0.0, 1.0, self.npts, dtype=np.float32)
        self.norm = np.zeros(self.npts, np.float32)
        self.px = np.zeros(self.npts, np.float32)
        self.py = np.zeros(self.npts, np.float32)

    def update(self, p, dt):
        p = int(p)
        self._since_period += dt
        if self._since_period >= config.PERIOD_UPDATE_S:
            self._since_period = 0.0
            self._estimate_period(p)

        H = self.W if self.period == 0 else max(self.W, min(self.period, self._hmax))
        r0 = p - H - self.half
        L = 2 * H + self.W + self.half
        reg = self._region[:L]
        _copy_padded(self.mono, r0, reg)
        M = L // self.dec
        d = self._dec[:M]
        np.mean(reg[:M * self.dec].reshape(M, self.dec), axis=1, out=d)
        d -= d.mean()

        s = p
        cross = np.flatnonzero((d[:-1] < 0) & (d[1:] >= 0)) + 1
        rel = cross * self.dec - (H + self.half)
        ok = (
            (rel >= -H) & (rel < H)
            & (cross - self.off >= 0)
            & (cross - self.off + self.Wd <= M)
        )
        cand = cross[ok]
        rel_ok = rel[ok]
        if cand.size > config.SCOPE_MAX_CANDIDATES:
            keep = np.argsort(np.abs(rel_ok), kind="stable")[:config.SCOPE_MAX_CANDIDATES]
            cand = cand[keep]
            rel_ok = rel_ok[keep]
        if cand.size and self.Wd <= M:
            starts = cand - self.off
            windows = sliding_window_view(d, self.Wd)[starts]
            ref_e = float(np.dot(self._ref, self._ref))
            if ref_e <= _EPS:
                k = int(np.argmin(np.abs(rel_ok)))
            else:
                norms = np.sqrt(np.einsum("ij,ij->i", windows, windows)) + _EPS
                scores = windows @ self._ref / (norms * math.sqrt(ref_e))
                k = int(np.argmax(scores))
            np.multiply(self._ref, 1.0 - config.SCOPE_REF_ALPHA, out=self._ref)
            np.add(self._ref, config.SCOPE_REF_ALPHA * windows[k], out=self._ref)
            s = r0 + self.dec * int(starts[k])

        _copy_padded(self.mono, s, self._disp)

        peak = float(np.max(np.abs(self._disp)))
        self._update_gain(peak, dt)
        if self.env < config.GAIN_FLOOR:
            self.norm.fill(0.0)
        else:
            np.multiply(self._disp[::self.step], config.DISPLAY_PEAK / self.env, out=self.norm)
            np.clip(self.norm, -1.0, 1.0, out=self.norm)

    def _update_gain(self, peak, dt):
        if peak > self.env:
            attack = 1.0 - math.exp(-dt / config.GAIN_ATTACK_S)
            self.env += (peak - self.env) * attack
        else:
            release = math.exp(-dt / config.GAIN_RELEASE_S)
            self.env = max(peak, self.env * release)

    def _estimate_period(self, p):
        """Autocorrelation peak of the next analysis segment, in full-rate samples (0 = none)."""
        seg = self._seg
        _copy_padded(self.mono, p, seg)
        m = seg.shape[0] // self.dec
        d = seg[:m * self.dec].reshape(m, self.dec).mean(axis=1)
        d = d - d.mean()
        ac = np.fft.irfft(np.abs(np.fft.rfft(d, 2 * m)) ** 2, 2 * m)[:m]
        ac0 = float(ac[0])
        lo = max(1, int(math.floor(self.dec_sr / config.PERIOD_MAX_HZ)))
        hi = min(m - 1, int(math.ceil(self.dec_sr / config.PERIOD_MIN_HZ)))
        if ac0 <= _EPS or hi <= lo:
            self.period = 0
            return
        lags = np.arange(lo, hi + 1)
        r = ac[lo:hi + 1] * (m / (m - lags)) / ac0
        k = int(np.argmax(r))
        self.period = int(lags[k]) * self.dec if r[k] >= config.PERIOD_MIN_CORR else 0


class ScopeGrid(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(480, 320)
        self._names = []
        self._monos = []
        self._sr = 44100
        self._tracers = []
        self._columns = config.SCOPE_COLUMNS_DEFAULT
        self._window_ms = config.SCOPE_WINDOW_MS_DEFAULT
        self._center = config.SCOPE_CENTER_DEFAULT
        self._colors = config.SCOPE_COLORS_DEFAULT
        self._last_pos = -1
        self._grid_pen = QPen(QColor(*config.GRID_COLOR), 1)
        self._label_pen = QPen(QColor(*config.LABEL_COLOR), 1)
        self._line_pen = QPen(QColor(*config.LINE_COLOR), 1)
        self._stem_pens = [QPen(QColor(*c), 1) for c in config.STEM_COLORS]
        self._label_font = QFont()
        self._label_font.setPointSize(9)

    def set_song(self, names, monos, sr):
        self._names = list(names)
        self._monos = list(monos)
        self._sr = int(sr)
        self._rebuild()

    def set_settings(self, columns, window_ms, center, colors):
        rebuild = (int(window_ms) != self._window_ms) or (bool(center) != self._center)
        self._columns = int(columns)
        self._window_ms = int(window_ms)
        self._center = bool(center)
        self._colors = bool(colors)
        if rebuild:
            self._rebuild()
        else:
            self.update()

    def _rebuild(self):
        self._tracers = [StemTracer(m, self._sr, self._window_ms, self._center) for m in self._monos]
        self._last_pos = -1
        self.update()

    def tick(self, playhead, dt):
        """Advance the scopes to playhead. Does nothing (no redraw) when the playhead has not moved."""
        if not self._tracers or playhead == self._last_pos:
            return
        for tracer in self._tracers:
            tracer.update(playhead, dt)
        self._last_pos = playhead
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0))
        if not self._tracers:
            painter.setPen(self._label_pen)
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Open a song to see its stems")
            painter.end()
            return
        painter.setFont(self._label_font)
        cols = max(1, self._columns)
        rows = math.ceil(len(self._tracers) / cols)
        cell_w = self.width() / cols
        cell_h = self.height() / rows
        for i, tracer in enumerate(self._tracers):
            r, c = divmod(i, cols)
            x0 = int(c * cell_w)
            y0 = int(r * cell_h)
            w = int((c + 1) * cell_w) - x0
            h = int((r + 1) * cell_h) - y0
            self._draw_cell(painter, i, tracer, x0, y0, w, h)
        painter.end()

    def _draw_cell(self, painter, i, tracer, x0, y0, w, h):
        painter.setPen(self._grid_pen)
        for k in range(1, 8):
            x = x0 + w * k // 8
            painter.drawLine(x, y0, x, y0 + h - 1)
        for k in range(1, 4):
            y = y0 + h * k // 4
            painter.drawLine(x0, y, x0 + w - 1, y)

        cy = y0 + h / 2.0
        amp = h / 2.0 - 8
        np.multiply(tracer.xs, w - 1, out=tracer.px)
        np.add(tracer.px, x0, out=tracer.px)
        np.multiply(tracer.norm, -amp, out=tracer.py)
        np.add(tracer.py, cy, out=tracer.py)
        points = [QPointF(a, b) for a, b in zip(tracer.px.tolist(), tracer.py.tolist())]
        pen = self._stem_pens[i % len(self._stem_pens)] if self._colors else self._line_pen
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF(points))

        painter.setPen(self._label_pen)
        painter.drawText(x0 + 6, y0 + 16, config.stem_label(self._names[i]))
