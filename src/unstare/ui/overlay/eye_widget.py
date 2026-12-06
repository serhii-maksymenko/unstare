"""Vector-drawn animated eye widget rendered via QPainter (0% CPU when hidden)."""

from __future__ import annotations

import math
import time
from collections.abc import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import QWidget

from unstare.config.schema import OverlayConfig
from unstare.domain.models import OverlayCommand, OverlayKind, OverlayTheme


def _blink_curve(phase: float) -> float:
    """Return eyelid openness in [0.0, 1.0] for a gentle rhythmic slow blink cycle."""
    # Cycle is 2.2s: brief open 0.45s -> smooth close 0.25s -> rest 0.15s -> open 0.35s -> open 1.0s
    t = phase % 2.2
    if t < 0.45:
        return 1.0
    if t < 0.70:
        u = (t - 0.45) / 0.25
        return 0.5 * (1.0 + math.cos(math.pi * u))
    if t < 0.85:
        return 0.0
    if t < 1.20:
        u = (t - 0.85) / 0.35
        return 0.5 * (1.0 - math.cos(math.pi * u))
    return 1.0


class AnimatedEyeOverlayWidget(QWidget):
    """Translucent, non-focus-stealing vector eye window."""

    def __init__(self, on_dismiss: Callable[[OverlayKind], None] | None = None) -> None:
        super().__init__(None)
        self._on_dismiss = on_dismiss
        self._command = OverlayCommand(visible=False)
        self._style = OverlayConfig()
        self._anim_start = time.monotonic()
        self._confirm_until: float | None = None
        self._current_click_through: bool | None = None

        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

        self._timer = QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS only while visible
        self._timer.timeout.connect(self._on_tick)

    def set_dismiss_callback(self, cb: Callable[[OverlayKind], None] | None) -> None:
        self._on_dismiss = cb

    def _apply_window_flags(self, click_through: bool) -> None:
        if self._current_click_through == click_through:
            return
        self._current_click_through = click_through
        was_visible = self.isVisible()
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.ToolTip
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        if click_through:
            flags |= Qt.WindowType.WindowTransparentForInput
        self.setWindowFlags(flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        if was_visible:
            self.show()
            self.raise_()

    @staticmethod
    def _caption_font(style: OverlayConfig) -> QFont:
        font = QFont()
        font.setPointSize(max(9, int(style.size_px * 0.105)))
        font.setWeight(QFont.Weight.Medium)
        return font

    @staticmethod
    def _caption_for(command: OverlayCommand) -> str:
        if command.message:
            return command.message
        if command.kind == OverlayKind.BREAK_20_20_20:
            return "Look 20 ft away"
        return "Blink"

    def _compute_size(self, command: OverlayCommand, style: OverlayConfig) -> tuple[int, int]:
        if command.kind == OverlayKind.BREAK_20_20_20:
            title = self._caption_for(command)
            title_font = self._caption_font(style)
            title_font.setPointSize(max(11, int(style.size_px * 0.13)))
            title_w = QFontMetrics(title_font).horizontalAdvance(title)
            base_w = max(210, int(style.size_px * 2.35))
            w = max(base_w, min(420, title_w + 56))
            h = max(142, int(style.size_px * 1.62))
            return w, h

        base_w = max(140, int(style.size_px * 1.9))
        caption = self._caption_for(command)
        metrics = QFontMetrics(self._caption_font(style))
        text_w = metrics.horizontalAdvance(caption)
        w = max(base_w, min(420, text_w + 48))
        text_h = metrics.height()
        h = max(108, int(style.size_px * 1.24) + text_h + 18)
        return w, h

    def apply_state(self, command: OverlayCommand, style: OverlayConfig) -> None:
        self._style = style
        now = time.monotonic()

        if command.confirm_blink and self.isVisible():
            self._command = OverlayCommand(
                visible=True,
                kind=command.kind,
                intensity=1.0,
                click_through=True,
                confirm_blink=True,
                message="Nice blink!",
            )
            w, h = self._compute_size(self._command, style)
            if self.width() != w or self.height() != h:
                self.resize(w, h)
            self._confirm_until = now + 0.75
            self._apply_window_flags(click_through=True)
            if not self._timer.isActive():
                self._timer.start()
            self.update()
            return

        if not command.visible:
            if self._confirm_until is not None and now < self._confirm_until:
                return
            self._confirm_until = None
            self._command = command
            if self._timer.isActive():
                self._timer.stop()
            if self.isVisible():
                self.hide()
            return

        was_hidden = not self.isVisible()
        self._confirm_until = None
        self._command = command
        w, h = self._compute_size(command, style)
        if self.width() != w or self.height() != h:
            self.resize(w, h)
        self._apply_window_flags(click_through=command.click_through)
        if was_hidden:
            self._anim_start = now
            self.show()
        self.raise_()
        if not self._timer.isActive():
            self._timer.start()
        self.update()

    def _on_tick(self) -> None:
        now = time.monotonic()
        if self._confirm_until is not None and now >= self._confirm_until:
            self._confirm_until = None
            self._command = OverlayCommand(visible=False)
            self._timer.stop()
            self.hide()
            return
        self.update()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if not self._command.click_through and self._on_dismiss is not None:
            self._on_dismiss(self._command.kind)
            event.accept()
            return
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (
            event.key() == Qt.Key.Key_Escape
            and not self._command.click_through
            and self._on_dismiss is not None
        ):
            self._on_dismiss(self._command.kind)
            event.accept()
            return
        super().keyPressEvent(event)

    def _is_dark_theme(self) -> bool:
        return self._style.theme != OverlayTheme.LIGHT

    def paintEvent(self, _event: object) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        now = time.monotonic()
        elapsed = max(0.0, now - self._anim_start)
        fade_in = min(1.0, elapsed / 0.22)

        confirm_fade = 1.0
        is_confirm = self._confirm_until is not None
        if is_confirm and self._confirm_until is not None:
            rem = max(0.0, self._confirm_until - now)
            confirm_fade = min(1.0, rem / 0.35)

        alpha_scale = (
            max(0.15, min(1.0, self._style.opacity))
            * max(0.35, min(1.0, self._command.intensity))
            * fade_in
            * confirm_fade
        )
        painter.setOpacity(alpha_scale)

        dark = self._is_dark_theme()
        bg_color = QColor(20, 26, 36, 225) if dark else QColor(246, 249, 253, 232)
        text_color = QColor(226, 234, 246) if dark else QColor(28, 38, 52)

        if is_confirm:
            accent = QColor(52, 211, 153)  # Calm emerald green
        elif self._command.kind == OverlayKind.BREAK_20_20_20:
            accent = QColor(245, 158, 11)  # Warm amber
        else:
            accent = QColor(56, 189, 248)  # Calm cyan-teal

        # Outer pill card.
        pad = 6.0
        card = QRectF(pad, pad, self.width() - 2 * pad, self.height() - 2 * pad)
        radius = min(22.0, card.height() * 0.24)
        painter.setBrush(bg_color)
        border_pen = QPen(accent, 2.0 if self._command.kind == OverlayKind.BREAK_20_20_20 else 1.8)
        border_color = QColor(accent)
        border_color.setAlpha(
            185
            if self._command.kind == OverlayKind.BREAK_20_20_20
            else (155 if self._command.intensity >= 0.85 else 95)
        )
        border_pen.setColor(border_color)
        painter.setPen(border_pen)
        painter.drawRoundedRect(card, radius, radius)

        if self._command.kind == OverlayKind.BREAK_20_20_20:
            self._paint_break_card(painter, card, accent, text_color, dark)
            painter.end()
            return

        # Eye geometry in upper 70% of card.
        cx = card.center().x()
        cy = card.top() + card.height() * 0.43
        eye_rx = min(card.width() * 0.34, self._style.size_px * 0.56)
        eye_ry_max = eye_rx * 0.56

        if is_confirm:
            openness = 0.12
        elif self._command.kind == OverlayKind.BREAK_20_20_20:
            # Gentle breathing openness during 20-20-20 rest.
            openness = 0.55 + 0.15 * math.sin(elapsed * 2.0)
        else:
            openness = _blink_curve(elapsed)

        eye_ry = eye_ry_max * openness
        left_pt = QPointF(cx - eye_rx, cy)
        right_pt = QPointF(cx + eye_rx, cy)

        # Build almond eye path using cubic Beziers.
        upper_ctrl_y = cy - eye_ry * 1.35
        lower_ctrl_y = cy + eye_ry * 1.35

        eye_path = QPainterPath()
        eye_path.moveTo(left_pt)
        eye_path.cubicTo(
            QPointF(cx - eye_rx * 0.45, upper_ctrl_y),
            QPointF(cx + eye_rx * 0.45, upper_ctrl_y),
            right_pt,
        )
        eye_path.cubicTo(
            QPointF(cx + eye_rx * 0.45, lower_ctrl_y),
            QPointF(cx - eye_rx * 0.45, lower_ctrl_y),
            left_pt,
        )

        # Sclera + iris clipped to eyelids when open enough.
        if openness > 0.06:
            painter.save()
            painter.setClipPath(eye_path)
            sclera = QColor(238, 244, 250) if dark else QColor(255, 255, 255)
            painter.fillPath(eye_path, sclera)

            iris_r = eye_ry_max * 0.72
            grad = QRadialGradient(QPointF(cx, cy), iris_r)
            grad.setColorAt(0.0, accent.lighter(115))
            grad.setColorAt(0.75, accent.darker(125))
            grad.setColorAt(1.0, accent.darker(160))
            painter.setBrush(grad)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.drawEllipse(QPointF(cx, cy), iris_r, iris_r)

            pupil_r = iris_r * 0.44
            painter.setBrush(QColor(15, 23, 34))
            painter.drawEllipse(QPointF(cx, cy), pupil_r, pupil_r)

            # Soft specular highlight.
            painter.setBrush(QColor(255, 255, 255, 215))
            painter.drawEllipse(
                QPointF(cx - iris_r * 0.28, cy - iris_r * 0.26),
                iris_r * 0.16,
                iris_r * 0.16,
            )
            painter.restore()

        # Crisp eyelid contour stroke.
        lid_pen = QPen(accent if is_confirm else text_color, 2.4)
        lid_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(lid_pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if openness <= 0.06:
            closed_path = QPainterPath()
            closed_path.moveTo(left_pt)
            closed_path.quadTo(QPointF(cx, cy + eye_ry_max * 0.24), right_pt)
            painter.drawPath(closed_path)
        else:
            painter.drawPath(eye_path)

        # Caption below eye.
        caption = self._caption_for(self._command)
        painter.setFont(self._caption_font(self._style))
        painter.setPen(text_color)
        text_rect = QRectF(
            card.left() + 14,
            card.bottom() - card.height() * 0.29,
            card.width() - 28,
            card.height() * 0.25,
        )
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
            caption,
        )
        painter.end()

    def _paint_break_card(
        self,
        painter: QPainter,
        card: QRectF,
        accent: QColor,
        text_color: QColor,
        dark: bool,
    ) -> None:
        """Render a distinct warm-amber 20-20-20 break card with large centered countdown."""
        title = self._caption_for(self._command)
        title_font = QFont()
        title_font.setPointSize(max(11, int(self._style.size_px * 0.13)))
        title_font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(title_font)
        painter.setPen(text_color)
        title_rect = QRectF(
            card.left() + 14,
            card.top() + card.height() * 0.10,
            card.width() - 28,
            card.height() * 0.22,
        )
        painter.drawText(title_rect, Qt.AlignmentFlag.AlignCenter, title)

        # Large bold centered countdown number.
        count_font = QFont()
        count_font.setPointSize(max(24, int(self._style.size_px * 0.34)))
        count_font.setWeight(QFont.Weight.Bold)
        painter.setFont(count_font)
        painter.setPen(accent.lighter(120) if dark else accent.darker(115))
        count_rect = QRectF(
            card.left() + 12,
            card.top() + card.height() * 0.31,
            card.width() - 24,
            card.height() * 0.38,
        )
        painter.drawText(
            count_rect,
            Qt.AlignmentFlag.AlignCenter,
            f"{self._command.remaining_seconds}s",
        )

        # Smooth rounded progress bar.
        total = max(1, self._command.total_seconds or self._command.remaining_seconds)
        fraction = max(0.0, min(1.0, self._command.remaining_seconds / float(total)))
        bar_w = card.width() - 40
        bar_h = 6.0
        bar_x = card.left() + 20
        bar_y = card.bottom() - card.height() * 0.25
        track_color = QColor(255, 255, 255, 35) if dark else QColor(15, 23, 42, 30)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), bar_h / 2, bar_h / 2)
        if fraction > 0.0:
            painter.setBrush(accent)
            painter.drawRoundedRect(
                QRectF(bar_x, bar_y, max(bar_h, bar_w * fraction), bar_h),
                bar_h / 2,
                bar_h / 2,
            )

        # Subtle bottom hint.
        hint = "Click to skip" if not self._command.click_through else "Rest your eyes"
        hint_font = QFont()
        hint_font.setPointSize(max(8, int(self._style.size_px * 0.095)))
        painter.setFont(hint_font)
        muted = QColor(text_color)
        muted.setAlpha(155)
        painter.setPen(muted)
        hint_rect = QRectF(
            card.left() + 12,
            card.bottom() - card.height() * 0.18,
            card.width() - 24,
            card.height() * 0.15,
        )
        painter.drawText(hint_rect, Qt.AlignmentFlag.AlignCenter, hint)
