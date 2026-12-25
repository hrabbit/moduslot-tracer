"""Interactive QGraphicsView canvas for track image calibration, touch-up, and fit preview."""

from __future__ import annotations

import math

import cv2
import numpy as np
import shiboken6
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QImage,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QGraphicsEllipseItem,
    QGraphicsItemGroup,
    QGraphicsLineItem,
    QGraphicsPathItem,
    QGraphicsPixmapItem,
    QGraphicsPolygonItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QWidget,
)

from tracer.models import ExtractedTrack, PerspectiveQuad, SolveResult

TOOL_PAN = "pan"
TOOL_PERSPECTIVE = "perspective"
TOOL_RULER = "ruler"
TOOL_BRUSH = "brush"
TOOL_ERASER = "eraser"
TOOL_CENTERLINE = "centerline"
TOOL_POWERBASE = "powerbase"


def bgr_to_pixmap(bgr: np.ndarray) -> QPixmap:
    """Convert an OpenCV BGR ``uint8`` image to a ``QPixmap`` safely."""
    rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    h, w, ch = rgb.shape
    bytes_per_line = ch * w
    qimg = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


def mask_to_overlay_pixmap(mask: np.ndarray) -> QPixmap:
    """Convert a binary ``uint8`` mask into a semi-transparent RGBA overlay ``QPixmap``."""
    h, w = mask.shape[:2]
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    active = mask > 0
    rgba[active, 0] = 34
    rgba[active, 1] = 197
    rgba[active, 2] = 94
    rgba[active, 3] = 105
    qimg = QImage(rgba.data, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()
    return QPixmap.fromImage(qimg)


def _local_turn_radius_mm(
    pts: list[tuple[float, float]],
    idx: int,
    *,
    is_closed: bool,
    mm_per_px: float,
) -> float:
    """Estimate local circumradius in mm at ``idx`` over a 2-step window."""
    n = len(pts)
    if n < 5:
        return float("inf")
    step = 2
    if is_closed:
        p0 = pts[(idx - step) % n]
        p1 = pts[idx]
        p2 = pts[(idx + step) % n]
    else:
        if idx < step or idx >= n - step:
            return float("inf")
        p0, p1, p2 = pts[idx - step], pts[idx], pts[idx + step]

    a = math.hypot(p1[0] - p0[0], p1[1] - p0[1]) * mm_per_px
    b = math.hypot(p2[0] - p1[0], p2[1] - p1[1]) * mm_per_px
    c = math.hypot(p2[0] - p0[0], p2[1] - p0[1]) * mm_per_px
    area2 = abs((p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0])) * (
        mm_per_px * mm_per_px
    )
    if area2 < 1e-3:
        return float("inf")
    return (a * b * c) / (2.0 * area2)


def snap_point_to_angle_step(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    step_deg: float = 15.0,
) -> tuple[float, float]:
    """Snap ``(x1, y1)`` relative to ``(x0, y0)`` onto the nearest ``step_deg`` ray."""
    dx = x1 - x0
    dy = y1 - y0
    dist = math.hypot(dx, dy)
    if dist < 1e-6 or step_deg <= 0.0:
        return (x1, y1)
    angle_deg = math.degrees(math.atan2(dy, dx))
    snapped_rad = math.radians(round(angle_deg / step_deg) * step_deg)
    return (x0 + dist * math.cos(snapped_rad), y0 + dist * math.sin(snapped_rad))


def _point_to_segment_dist(
    px: float,
    py: float,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
) -> float:
    """Compute Euclidean distance from ``(px, py)`` to segment ``(x0, y0)-(x1, y1)``."""
    dx, dy = x1 - x0, y1 - y0
    seg_len2 = dx * dx + dy * dy
    if seg_len2 < 1e-9:
        return math.hypot(px - x0, py - y0)
    t = max(0.0, min(1.0, ((px - x0) * dx + (py - y0) * dy) / seg_len2))
    return math.hypot(px - (x0 + t * dx), py - (y0 + t * dy))


class TracerCanvas(QGraphicsView):
    """Layered interactive canvas rendering overhead image, mask, centerline, and fitted parts."""

    perspective_quad_changed = Signal(object)
    ruler_measured = Signal(float, float, float, float)
    ruler_cleared = Signal()
    ruler_selection_changed = Signal(bool)
    brush_stroke_started = Signal()
    brush_applied = Signal(float, float, int, bool)
    brush_line_applied = Signal(float, float, float, float, int, bool)
    centerline_stroke_started = Signal()
    centerline_edited = Signal(list)
    crossing_flip_requested = Signal(int)
    powerbase_placed = Signal(float, float)
    powerbase_flip_requested = Signal()
    brush_radius_changed = Signal(int)
    soft_radius_changed = Signal(int)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TracerCanvas")
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setMouseTracking(True)

        self._tool_mode: str = TOOL_PAN
        self._brush_radius_px: int = 12
        self._soft_drag_radius: int = 12
        self._min_curve_radius_mm: float = 156.0
        self._image_opacity: float = 0.75

        self._image_item: QGraphicsPixmapItem | None = None
        self._mask_item: QGraphicsPixmapItem | None = None
        self._centerline_group: QGraphicsItemGroup | None = None
        self._fitted_group: QGraphicsItemGroup | None = None
        self._quad_group: QGraphicsItemGroup | None = None
        self._ruler_group: QGraphicsItemGroup | None = None
        self._brush_cursor_item: QGraphicsEllipseItem | None = None
        self._brush_preview_band: QGraphicsLineItem | None = None
        self._brush_preview_center: QGraphicsLineItem | None = None

        self._quad_points: list[tuple[float, float]] = []
        self._ruler_start: tuple[float, float] | None = None
        self._ruler_points: tuple[tuple[float, float], tuple[float, float]] | None = None
        self._ruler_selected: bool = False
        self._ruler_display_label: str = ""
        self._painting: bool = False
        self._last_brush_pt: tuple[float, float] | None = None
        self._brush_anchor_pt: tuple[float, float] | None = None
        self._last_cursor_scene_pt: tuple[float, float] | None = None
        self._display_mask: np.ndarray | None = None
        self._centerline_pts: list[tuple[float, float]] = []
        self._pinned_indices: list[int] = []
        self._flipped_crossings: set[int] = set()
        self._powerbase_pos_px: tuple[float, float] | None = None
        self._powerbase_locked: bool = False
        self._powerbase_flipped: bool = False
        self._powerbase_protrusion_side: int = 1
        self._dragging_waypoint: int | None = None
        self._last_drag_pt: tuple[float, float] | None = None
        self._last_extracted: ExtractedTrack | None = None

        self._show_image = True
        self._show_mask = True
        self._show_centerline = True
        self._show_fitted = True

    @property
    def tool_mode(self) -> str:
        return self._tool_mode

    @property
    def soft_drag_radius(self) -> int:
        return self._soft_drag_radius

    @property
    def pinned_indices(self) -> list[int]:
        return list(self._pinned_indices)

    def set_min_curve_radius_mm(self, radius_mm: float) -> None:
        self._min_curve_radius_mm = max(20.0, float(radius_mm))
        if self._centerline_pts:
            self._redraw_centerline(self._last_extracted)

    def set_soft_drag_radius(self, radius_pts: int) -> None:
        clamped = max(2, min(40, int(radius_pts)))
        if clamped != self._soft_drag_radius:
            self._soft_drag_radius = clamped
            self.soft_radius_changed.emit(clamped)
            if (
                self._tool_mode == TOOL_CENTERLINE
                and self._brush_cursor_item is not None
                and shiboken6.isValid(self._brush_cursor_item)
                and self._brush_cursor_item.isVisible()
            ):
                center = self._brush_cursor_item.rect().center()
                self._move_tool_cursor(center.x(), center.y())

    def set_powerbase_protrusion_side(self, side: int) -> None:
        self._powerbase_protrusion_side = 1 if side >= 0 else -1
        if self._centerline_pts:
            self._redraw_centerline(self._last_extracted)

    def set_powerbase_marker(
        self,
        pos_px: tuple[float, float] | None,
        *,
        locked: bool,
        flipped: bool = False,
    ) -> None:
        self._powerbase_pos_px = pos_px
        self._powerbase_locked = bool(locked)
        self._powerbase_flipped = bool(flipped)
        if self._centerline_pts:
            self._redraw_centerline(self._last_extracted)

    def set_flipped_crossings(self, flipped: set[int]) -> None:
        self._flipped_crossings = set(flipped)
        if self._centerline_pts:
            self._redraw_centerline(self._last_extracted)

    def set_tool_mode(self, mode: str) -> None:
        """Switch the active interactive canvas tool."""
        self._tool_mode = mode
        if mode == TOOL_PAN:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._hide_brush_cursor()
        elif mode in {TOOL_BRUSH, TOOL_ERASER}:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setCursor(Qt.CursorShape.BlankCursor)
            self._update_brush_cursor_style()
        elif mode == TOOL_CENTERLINE:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self._update_brush_cursor_style()
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self._hide_brush_cursor()
        if mode == TOOL_PERSPECTIVE:
            self._quad_points.clear()
            self._redraw_quad()
        if mode not in {TOOL_BRUSH, TOOL_ERASER}:
            self._hide_brush_line_preview()

    def set_brush_radius(self, radius_px: int) -> None:
        clamped = max(2, min(80, int(radius_px)))
        if clamped != self._brush_radius_px:
            self._brush_radius_px = clamped
            self.brush_radius_changed.emit(clamped)
        if (
            self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}
            and self._brush_cursor_item is not None
            and shiboken6.isValid(self._brush_cursor_item)
        ):
            center = self._brush_cursor_item.rect().center()
            r = float(self._brush_radius_px)
            self._brush_cursor_item.setRect(center.x() - r, center.y() - r, r * 2.0, r * 2.0)

    def _soft_cursor_radius_px(self) -> float:
        """Estimate visual pixel radius for the centerline soft-drag influence circle."""
        if len(self._centerline_pts) >= 2:
            p0, p1 = self._centerline_pts[0], self._centerline_pts[1]
            step_px = max(3.0, math.hypot(p1[0] - p0[0], p1[1] - p0[1]))
            return max(10.0, self._soft_drag_radius * step_px * 0.55)
        return float(self._soft_drag_radius * 4.0)

    def _ensure_brush_cursor_item(self) -> QGraphicsEllipseItem:
        if self._brush_cursor_item is None or not shiboken6.isValid(self._brush_cursor_item):
            r = float(self._brush_radius_px)
            item = QGraphicsEllipseItem(-r, -r, r * 2.0, r * 2.0)
            item.setZValue(60)
            item.setBrush(QBrush(Qt.BrushStyle.NoBrush))
            self._scene.addItem(item)
            self._brush_cursor_item = item
        return self._brush_cursor_item

    def _update_brush_cursor_style(self) -> None:
        item = self._ensure_brush_cursor_item()
        if self._tool_mode == TOOL_CENTERLINE:
            pen = QPen(QColor(56, 189, 248, 190), 1.5, Qt.PenStyle.DashLine)
        elif self._tool_mode == TOOL_ERASER:
            pen = QPen(QColor(239, 68, 68), 1.8)
        else:
            pen = QPen(QColor(34, 197, 94), 1.8)
        pen.setCosmetic(True)
        item.setPen(pen)

    def _move_tool_cursor(self, x: float, y: float) -> None:
        item = self._ensure_brush_cursor_item()
        self._update_brush_cursor_style()
        r = (
            self._soft_cursor_radius_px()
            if self._tool_mode == TOOL_CENTERLINE
            else float(self._brush_radius_px)
        )
        item.setRect(x - r, y - r, r * 2.0, r * 2.0)
        item.setVisible(True)

    def _hide_brush_cursor(self) -> None:
        if self._brush_cursor_item is not None and shiboken6.isValid(self._brush_cursor_item):
            self._brush_cursor_item.setVisible(False)
        self._hide_brush_line_preview()

    def _hide_brush_line_preview(self) -> None:
        if self._brush_preview_band is not None and shiboken6.isValid(self._brush_preview_band):
            self._brush_preview_band.setVisible(False)
        if self._brush_preview_center is not None and shiboken6.isValid(self._brush_preview_center):
            self._brush_preview_center.setVisible(False)

    def _update_brush_line_preview(
        self,
        x: float,
        y: float,
        modifiers: Qt.KeyboardModifier,
    ) -> tuple[float, float]:
        """Show/update the Shift straight-line preview for Brush/Eraser; return target point."""
        if (
            self._tool_mode not in {TOOL_BRUSH, TOOL_ERASER}
            or self._brush_anchor_pt is None
            or not bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        ):
            self._hide_brush_line_preview()
            return (x, y)

        ax, ay = self._brush_anchor_pt
        tx, ty = (
            snap_point_to_angle_step(ax, ay, x, y, 15.0)
            if bool(modifiers & Qt.KeyboardModifier.ControlModifier)
            else (x, y)
        )

        is_erase = self._tool_mode == TOOL_ERASER
        band_color = QColor(239, 68, 68, 95) if is_erase else QColor(34, 197, 94, 95)
        center_color = QColor(239, 68, 68, 220) if is_erase else QColor(34, 197, 94, 220)

        band_pen = QPen(band_color, float(max(2, self._brush_radius_px) * 2))
        band_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        center_pen = QPen(center_color, 1.8, Qt.PenStyle.DashLine)
        center_pen.setCosmetic(True)

        if self._brush_preview_band is None or not shiboken6.isValid(self._brush_preview_band):
            self._brush_preview_band = self._scene.addLine(ax, ay, tx, ty, band_pen)
            self._brush_preview_band.setZValue(55)
        else:
            self._brush_preview_band.setPen(band_pen)
            self._brush_preview_band.setLine(ax, ay, tx, ty)
        self._brush_preview_band.setVisible(True)

        if self._brush_preview_center is None or not shiboken6.isValid(self._brush_preview_center):
            self._brush_preview_center = self._scene.addLine(ax, ay, tx, ty, center_pen)
            self._brush_preview_center.setZValue(56)
        else:
            self._brush_preview_center.setPen(center_pen)
            self._brush_preview_center.setLine(ax, ay, tx, ty)
        self._brush_preview_center.setVisible(True)
        return (tx, ty)

    @property
    def has_ruler(self) -> bool:
        """Return True when a reference ruler line is present on the canvas."""
        return self._ruler_points is not None

    @property
    def ruler_selected(self) -> bool:
        """Return True when the persistent reference ruler is currently selected."""
        return self._ruler_selected and self._ruler_points is not None

    def set_ruler_display_label(self, label: str) -> None:
        """Update the calibrated reference distance shown on the hovering ruler badge."""
        self._ruler_display_label = label.strip()
        if self._ruler_points is not None:
            self._redraw_ruler(
                self._ruler_points[0],
                self._ruler_points[1],
                dragging=False,
            )

    def set_ruler_selected(self, selected: bool) -> None:
        """Select or deselect the persistent reference ruler."""
        new_state = bool(selected) and self._ruler_points is not None
        if new_state != self._ruler_selected:
            self._ruler_selected = new_state
            self.ruler_selection_changed.emit(new_state)
            if self._ruler_points is not None:
                self._redraw_ruler(
                    self._ruler_points[0],
                    self._ruler_points[1],
                    dragging=False,
                )

    def clear_ruler(self) -> None:
        """Remove the reference ruler overlay and notify listeners."""
        had_ruler = self._ruler_points is not None or self._ruler_start is not None
        was_selected = self._ruler_selected
        self._ruler_start = None
        self._ruler_points = None
        self._ruler_selected = False
        self._safe_remove_item(self._ruler_group)
        self._ruler_group = None
        if was_selected:
            self.ruler_selection_changed.emit(False)
        if had_ruler:
            self.ruler_cleared.emit()

    def _redraw_ruler(
        self,
        p0: tuple[float, float],
        p1: tuple[float, float],
        *,
        dragging: bool,
    ) -> None:
        """Render the reference ruler line, endpoints, selection halo, and hovering distance."""
        self._safe_remove_item(self._ruler_group)
        self._ruler_group = None

        x0, y0 = p0
        x1, y1 = p1
        dist_px = math.hypot(x1 - x0, y1 - y0)

        group = QGraphicsItemGroup()
        group.setZValue(48)

        # Selection halo behind the main ruler line
        if self._ruler_selected and not dragging:
            halo_pen = QPen(QColor(56, 189, 248, 150), 7.0)
            halo_pen.setCosmetic(True)
            halo_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            halo = QGraphicsLineItem(x0, y0, x1, y1)
            halo.setPen(halo_pen)
            group.addToGroup(halo)

        line_color = (
            QColor(56, 189, 248) if (self._ruler_selected and not dragging) else QColor(239, 68, 68)
        )
        line_style = Qt.PenStyle.DashLine if dragging else Qt.PenStyle.SolidLine
        line_pen = QPen(line_color, 2.4, line_style)
        line_pen.setCosmetic(True)
        line_item = QGraphicsLineItem(x0, y0, x1, y1)
        line_item.setPen(line_pen)
        group.addToGroup(line_item)

        # Endpoint markers
        ep_pen = QPen(line_color, 1.8)
        ep_pen.setCosmetic(True)
        ep_brush = QBrush(QColor(255, 255, 255, 220))
        for ex, ey in ((x0, y0), (x1, y1)):
            dot = QGraphicsEllipseItem(ex - 4.0, ey - 4.0, 8.0, 8.0)
            dot.setPen(ep_pen)
            dot.setBrush(ep_brush)
            group.addToGroup(dot)

        # Hovering distance badge above midpoint
        if self._ruler_display_label:
            badge_text = f"{dist_px:.1f} px ({self._ruler_display_label})"
        else:
            badge_text = f"{dist_px:.1f} px"

        mx = (x0 + x1) * 0.5
        my = (y0 + y1) * 0.5
        txt = QGraphicsSimpleTextItem(badge_text)
        txt.setBrush(QBrush(QColor(255, 255, 255)))
        bounds = txt.boundingRect()
        pad_x, pad_y = 6.0, 3.0
        bg_w = bounds.width() + pad_x * 2.0
        bg_h = bounds.height() + pad_y * 2.0
        bg = QGraphicsRectItem(
            mx - bg_w * 0.5,
            my - bg_h - 8.0,
            bg_w,
            bg_h,
        )
        bg_pen = QPen(line_color, 1.2)
        bg_pen.setCosmetic(True)
        bg.setPen(bg_pen)
        bg.setBrush(QBrush(QColor(15, 23, 42, 215)))
        txt.setPos(mx - bounds.width() * 0.5, my - bg_h - 8.0 + pad_y)
        group.addToGroup(bg)
        group.addToGroup(txt)

        self._scene.addItem(group)
        self._ruler_group = group

    def set_display_mask(self, mask: np.ndarray | None) -> None:
        """Replace the live display mask overlay (used by Undo/Redo and Clear Brush)."""
        if mask is None:
            return
        self._display_mask = mask.copy()
        if self._mask_item is not None and shiboken6.isValid(self._mask_item):
            self._mask_item.setPixmap(mask_to_overlay_pixmap(self._display_mask))
            self._mask_item.setVisible(self._show_mask)

    def set_centerline_pts(self, pts: list[tuple[float, float]]) -> None:
        """Replace the active centerline polyline and redraw (used by Undo/Redo)."""
        self._centerline_pts = list(pts)
        self._pinned_indices = [i for i in self._pinned_indices if 0 <= i < len(pts)]
        self._redraw_centerline(self._last_extracted)

    def clear_pins(self) -> None:
        """Remove all pinned centerline anchor handles."""
        self._pinned_indices.clear()
        if self._centerline_pts:
            self._redraw_centerline(self._last_extracted)

    def straighten_between_pins(self) -> bool:
        """Linearly straighten the shorter centerline arc between the last two pinned points."""
        n = len(self._centerline_pts)
        if n < 4 or len(self._pinned_indices) < 2:
            return False
        i0, i1 = self._pinned_indices[-2], self._pinned_indices[-1]
        if i0 == i1 or not (0 <= i0 < n and 0 <= i1 < n):
            return False

        self.centerline_stroke_started.emit()
        is_closed = self._last_extracted.is_closed if self._last_extracted is not None else False
        if is_closed:
            fwd = (i1 - i0) % n
            bwd = (i0 - i1) % n
            if fwd <= bwd:
                indices = [(i0 + k) % n for k in range(fwd + 1)]
            else:
                indices = [(i0 - k) % n for k in range(bwd + 1)]
        else:
            lo, hi = min(i0, i1), max(i0, i1)
            indices = list(range(lo, hi + 1))

        if len(indices) < 3:
            return False
        x0, y0 = self._centerline_pts[indices[0]]
        x1, y1 = self._centerline_pts[indices[-1]]
        span = len(indices) - 1
        for k, idx in enumerate(indices):
            t = k / span
            self._centerline_pts[idx] = (x0 + (x1 - x0) * t, y0 + (y1 - y0) * t)

        self._redraw_centerline(self._last_extracted)
        self.centerline_edited.emit(list(self._centerline_pts))
        return True

    def smooth_centerline(self, window: int = 5) -> bool:
        """Apply a gentle moving-average smoothing pass while keeping pinned anchors fixed."""
        n = len(self._centerline_pts)
        if n < 5:
            return False
        self.centerline_stroke_started.emit()
        is_closed = self._last_extracted.is_closed if self._last_extracted is not None else False
        pins = set(self._pinned_indices)
        half = max(1, window // 2)
        src = list(self._centerline_pts)
        out: list[tuple[float, float]] = []
        for i in range(n):
            if i in pins:
                out.append(src[i])
                continue
            sx = 0.0
            sy = 0.0
            cnt = 0
            for d in range(-half, half + 1):
                idx = i + d
                if is_closed:
                    idx %= n
                elif idx < 0 or idx >= n:
                    continue
                sx += src[idx][0]
                sy += src[idx][1]
                cnt += 1
            out.append((sx / cnt, sy / cnt))
        self._centerline_pts = out
        self._redraw_centerline(self._last_extracted)
        self.centerline_edited.emit(list(self._centerline_pts))
        return True

    def _safe_remove_item(self, item: object | None) -> None:
        if item is not None and shiboken6.isValid(item):
            self._scene.removeItem(item)

    def _reset_scene_refs(self) -> None:
        self._image_item = None
        self._mask_item = None
        self._centerline_group = None
        self._fitted_group = None
        self._quad_group = None
        self._ruler_group = None
        self._brush_cursor_item = None
        self._brush_preview_band = None
        self._brush_preview_center = None

    def set_image_opacity(self, opacity: float) -> None:
        self._image_opacity = max(0.0, min(1.0, float(opacity)))
        if self._image_item is not None and shiboken6.isValid(self._image_item):
            self._image_item.setOpacity(self._image_opacity)

    def set_layer_visibility(
        self,
        *,
        image: bool | None = None,
        mask: bool | None = None,
        centerline: bool | None = None,
        fitted: bool | None = None,
    ) -> None:
        if image is not None:
            self._show_image = bool(image)
            if self._image_item is not None and shiboken6.isValid(self._image_item):
                self._image_item.setVisible(self._show_image)
        if mask is not None:
            self._show_mask = bool(mask)
            if self._mask_item is not None and shiboken6.isValid(self._mask_item):
                self._mask_item.setVisible(self._show_mask)
        if centerline is not None:
            self._show_centerline = bool(centerline)
            if self._centerline_group is not None and shiboken6.isValid(self._centerline_group):
                self._centerline_group.setVisible(self._show_centerline)
        if fitted is not None:
            self._show_fitted = bool(fitted)
            if self._fitted_group is not None and shiboken6.isValid(self._fitted_group):
                self._fitted_group.setVisible(self._show_fitted)

    def clear_all(self) -> None:
        """Reset all scene items and transient overlays."""
        self._scene.clear()
        self._reset_scene_refs()
        self._quad_points.clear()
        self._centerline_pts.clear()
        self._pinned_indices.clear()
        self._flipped_crossings.clear()
        self._powerbase_pos_px = None
        self._powerbase_locked = False
        self._powerbase_flipped = False
        self._display_mask = None
        self._last_brush_pt = None
        self._brush_anchor_pt = None
        self._last_drag_pt = None
        self._last_extracted = None
        self._ruler_start = None
        self._ruler_points = None
        self._ruler_selected = False

    def set_background_image(self, bgr: np.ndarray) -> None:
        """Display ``bgr`` as the base image layer and fit the viewport."""
        self.clear_all()
        pix = bgr_to_pixmap(bgr)
        self._image_item = self._scene.addPixmap(pix)
        self._image_item.setZValue(0)
        self._image_item.setOpacity(self._image_opacity)
        self._image_item.setVisible(self._show_image)
        self._display_mask = np.zeros(bgr.shape[:2], dtype=np.uint8)
        self._mask_item = self._scene.addPixmap(mask_to_overlay_pixmap(self._display_mask))
        self._mask_item.setZValue(10)
        self._mask_item.setVisible(self._show_mask)
        self._scene.setSceneRect(QRectF(pix.rect()))
        self.zoom_to_fit()

    def display_extracted(self, extracted: ExtractedTrack) -> None:
        """Render rectified image, segmentation mask, centerline, crossing & PB markers."""
        self._last_extracted = extracted
        self._scene.clear()
        self._reset_scene_refs()

        pix = bgr_to_pixmap(extracted.rectified_bgr)
        self._image_item = self._scene.addPixmap(pix)
        self._image_item.setZValue(0)
        self._image_item.setOpacity(self._image_opacity)
        self._image_item.setVisible(self._show_image)
        self._scene.setSceneRect(QRectF(pix.rect()))

        self._display_mask = extracted.mask.copy()
        mask_pix = mask_to_overlay_pixmap(self._display_mask)
        self._mask_item = self._scene.addPixmap(mask_pix)
        self._mask_item.setZValue(10)
        self._mask_item.setVisible(self._show_mask)

        self._centerline_pts = list(extracted.centerline_px)
        self._pinned_indices.clear()
        if extracted.powerbase_pos_px is not None:
            self._powerbase_pos_px = extracted.powerbase_pos_px
        self._redraw_centerline(extracted)
        if self._ruler_points is not None:
            self._redraw_ruler(self._ruler_points[0], self._ruler_points[1], dragging=False)
        self.zoom_to_fit()

    def _paint_live_mask_line(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        radius_px: int,
        *,
        erase: bool,
    ) -> None:
        """Draw a straight brush/eraser segment of diameter ``2 * radius_px`` onto the live mask."""
        if self._display_mask is None:
            return
        p0 = (int(round(x0)), int(round(y0)))
        p1 = (int(round(x1)), int(round(y1)))
        color = 0 if erase else 255
        r = max(2, int(radius_px))
        cv2.line(self._display_mask, p0, p1, color, thickness=r * 2)
        cv2.circle(self._display_mask, p0, r, color, -1)
        cv2.circle(self._display_mask, p1, r, color, -1)
        if self._mask_item is not None and shiboken6.isValid(self._mask_item):
            self._mask_item.setPixmap(mask_to_overlay_pixmap(self._display_mask))
            self._mask_item.setVisible(self._show_mask)

    def _paint_live_mask(
        self,
        x: float,
        y: float,
        radius_px: int,
        *,
        erase: bool,
    ) -> None:
        """Immediately update the live green mask overlay under the mouse cursor."""
        if self._display_mask is None:
            return
        pt = (int(round(x)), int(round(y)))
        color = 0 if erase else 255
        r = max(2, int(radius_px))
        if self._last_brush_pt is not None:
            prev = (int(round(self._last_brush_pt[0])), int(round(self._last_brush_pt[1])))
            cv2.line(self._display_mask, prev, pt, color, thickness=r * 2)
        cv2.circle(self._display_mask, pt, r, color, -1)
        if self._mask_item is not None and shiboken6.isValid(self._mask_item):
            self._mask_item.setPixmap(mask_to_overlay_pixmap(self._display_mask))
            self._mask_item.setVisible(self._show_mask)

    def _redraw_centerline(self, extracted: ExtractedTrack | None = None) -> None:
        self._safe_remove_item(self._centerline_group)
        self._centerline_group = None
        n = len(self._centerline_pts)
        if n < 2:
            return
        group = QGraphicsItemGroup()
        group.setZValue(20)

        is_closed = extracted.is_closed if extracted is not None else False
        mm_per_px = extracted.mm_per_px if extracted is not None else 1.0
        min_r = self._min_curve_radius_mm

        pen_ok = QPen(QColor(56, 189, 248), 2.5)
        pen_ok.setCosmetic(True)
        pen_warn = QPen(QColor(245, 158, 11), 2.8)
        pen_warn.setCosmetic(True)
        pen_tight = QPen(QColor(239, 68, 68), 3.0)
        pen_tight.setCosmetic(True)

        seg_count = n if is_closed else n - 1
        for i in range(seg_count):
            p0 = self._centerline_pts[i]
            p1 = self._centerline_pts[(i + 1) % n]
            r_mm = _local_turn_radius_mm(
                self._centerline_pts, i, is_closed=is_closed, mm_per_px=mm_per_px
            )
            if r_mm < min_r * 0.75:
                seg_pen = pen_tight
            elif r_mm < min_r * 0.95:
                seg_pen = pen_warn
            else:
                seg_pen = pen_ok
            seg_item = QGraphicsLineItem(p0[0], p0[1], p1[0], p1[1])
            seg_item.setPen(seg_pen)
            group.addToGroup(seg_item)

        # Draw crossing markers (solid orange = default, dashed purple = flipped Over/Under)
        if extracted is not None:
            for c_idx, cp in enumerate(extracted.crossings):
                is_flipped = c_idx in self._flipped_crossings
                if is_flipped:
                    c_pen = QPen(QColor(168, 85, 247), 2.5, Qt.PenStyle.DashLine)
                    c_brush = QBrush(QColor(168, 85, 247, 130))
                else:
                    c_pen = QPen(QColor(245, 158, 11), 2.5)
                    c_brush = QBrush(QColor(245, 158, 11, 140))
                c_pen.setCosmetic(True)
                marker = QGraphicsEllipseItem(cp.x_px - 8, cp.y_px - 8, 16, 16)
                marker.setPen(c_pen)
                marker.setBrush(c_brush)
                group.addToGroup(marker)

        # Draw pinned anchor handles (yellow diamonds)
        if self._pinned_indices:
            pin_pen = QPen(QColor(250, 204, 21), 2.0)
            pin_pen.setCosmetic(True)
            pin_brush = QBrush(QColor(250, 204, 21, 210))
            for idx in self._pinned_indices:
                if 0 <= idx < n:
                    px, py = self._centerline_pts[idx]
                    diamond = QPolygonF(
                        [
                            QPointF(px, py - 6.0),
                            QPointF(px + 6.0, py),
                            QPointF(px, py + 6.0),
                            QPointF(px - 6.0, py),
                        ]
                    )
                    handle = QGraphicsPolygonItem(diamond)
                    handle.setPen(pin_pen)
                    handle.setBrush(pin_brush)
                    group.addToGroup(handle)

        # Draw Powerbase marker ("PB" badge + side protrusion indicator nub)
        if self._powerbase_pos_px is not None:
            pbx, pby = self._powerbase_pos_px
            pb_color = QColor(16, 185, 129) if self._powerbase_locked else QColor(34, 211, 238)
            pb_pen = QPen(pb_color, 2.5)
            pb_pen.setCosmetic(True)
            pb_brush = QBrush(QColor(pb_color.red(), pb_color.green(), pb_color.blue(), 160))
            # Draw a small side nub indicating which side the powerbase box protrudes toward
            pb_idx = self._nearest_centerline_index(pbx, pby, max_dist=60.0)
            if pb_idx is not None and n >= 3:
                p_prev = self._centerline_pts[(pb_idx - 1) % n]
                p_next = self._centerline_pts[(pb_idx + 1) % n]
                tdx, tdy = p_next[0] - p_prev[0], p_next[1] - p_prev[1]
                tmag = math.hypot(tdx, tdy)
                if tmag > 1e-6:
                    # Local +X maps to (+tdy, -tdx) for travel along local +Y
                    side = -1.0 if self._powerbase_flipped else 1.0
                    side *= float(self._powerbase_protrusion_side)
                    nx, ny = (tdy / tmag) * side, (-tdx / tmag) * side
                    nub = QGraphicsEllipseItem(
                        pbx + nx * 13.0 - 4.0,
                        pby + ny * 13.0 - 4.0,
                        8.0,
                        8.0,
                    )
                    nub.setPen(pb_pen)
                    nub.setBrush(pb_brush)
                    group.addToGroup(nub)
            badge = QGraphicsEllipseItem(pbx - 10, pby - 10, 20, 20)
            badge.setPen(pb_pen)
            badge.setBrush(pb_brush)
            group.addToGroup(badge)
            lbl = QGraphicsSimpleTextItem("PB")
            lbl.setBrush(QBrush(QColor(255, 255, 255)))
            lbl.setPos(pbx - 7, pby - 7)
            group.addToGroup(lbl)

        self._scene.addItem(group)
        group.setVisible(self._show_centerline)
        self._centerline_group = group

    def display_solve_result(self, result: SolveResult) -> None:
        """Overlay fitted catalog pieces on top of the overhead image."""
        self._safe_remove_item(self._fitted_group)
        self._fitted_group = None
        if not result.success or not result.pieces:
            return

        if self._last_extracted is not None and self._last_extracted.centerline_px:
            mm_per_px = max(1e-6, self._last_extracted.mm_per_px)
            cx = sum(p[0] for p in self._last_extracted.centerline_px) / len(
                self._last_extracted.centerline_px
            )
            cy = sum(p[1] for p in self._last_extracted.centerline_px) / len(
                self._last_extracted.centerline_px
            )
        else:
            mm_per_px = 1.0
            cx, cy = 0.0, 0.0

        group = QGraphicsItemGroup()
        group.setZValue(30)

        ground_pen = QPen(QColor(59, 130, 246), 2.0)
        ground_pen.setCosmetic(True)
        ground_brush = QBrush(QColor(59, 130, 246, 75))

        bridge_pen = QPen(QColor(249, 115, 22), 2.5)
        bridge_pen.setCosmetic(True)
        bridge_brush = QBrush(QColor(249, 115, 22, 115))

        for piece in result.pieces:
            if piece.boundary_polygon:
                qpoly = QPolygonF(
                    [
                        QPointF(cx + x / mm_per_px, cy + y / mm_per_px)
                        for x, y in piece.boundary_polygon
                    ]
                )
                item = QGraphicsPolygonItem(qpoly)
                if piece.z_index > 0:
                    item.setPen(bridge_pen)
                    item.setBrush(bridge_brush)
                    item.setZValue(35)
                else:
                    item.setPen(ground_pen)
                    item.setBrush(ground_brush)
                    item.setZValue(30)
                group.addToGroup(item)
            else:
                x0 = cx + piece.entry_world_pos[0] / mm_per_px
                y0 = cy + piece.entry_world_pos[1] / mm_per_px
                x1 = cx + piece.exit_world_pos[0] / mm_per_px
                y1 = cy + piece.exit_world_pos[1] / mm_per_px
                line = QGraphicsLineItem(x0, y0, x1, y1)
                line.setPen(bridge_pen if piece.z_index > 0 else ground_pen)
                group.addToGroup(line)

        self._scene.addItem(group)
        group.setVisible(self._show_fitted)
        self._fitted_group = group

    def _redraw_quad(self) -> None:
        self._safe_remove_item(self._quad_group)
        self._quad_group = None
        if not self._quad_points:
            return
        group = QGraphicsItemGroup()
        group.setZValue(40)
        pen = QPen(QColor(234, 179, 8), 2.0)
        pen.setCosmetic(True)
        brush = QBrush(QColor(234, 179, 8))

        for idx, (x, y) in enumerate(self._quad_points):
            dot = QGraphicsEllipseItem(x - 5, y - 5, 10, 10)
            dot.setPen(pen)
            dot.setBrush(brush)
            group.addToGroup(dot)
            lbl = QGraphicsSimpleTextItem(str(idx + 1))
            lbl.setBrush(brush)
            lbl.setPos(x + 6, y - 10)
            group.addToGroup(lbl)

        if len(self._quad_points) >= 2:
            path = QPainterPath()
            path.moveTo(self._quad_points[0][0], self._quad_points[0][1])
            for x, y in self._quad_points[1:]:
                path.lineTo(x, y)
            if len(self._quad_points) == 4:
                path.closeSubpath()
            pitem = QGraphicsPathItem(path)
            pitem.setPen(pen)
            group.addToGroup(pitem)

        self._scene.addItem(group)
        self._quad_group = group

    def zoom_to_fit(self) -> None:
        """Scale viewport to fit the entire scene rect."""
        rect = self._scene.sceneRect()
        if not rect.isNull() and rect.width() > 0 and rect.height() > 0:
            self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)

    def _nearest_centerline_index(self, x: float, y: float, max_dist: float = 28.0) -> int | None:
        best_i = -1
        best_d2 = max_dist * max_dist
        for i, (cx, cy) in enumerate(self._centerline_pts):
            d2 = (cx - x) ** 2 + (cy - y) ** 2
            if d2 < best_d2:
                best_d2 = d2
                best_i = i
        return best_i if best_i >= 0 else None

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            delta = 2 if event.angleDelta().y() > 0 else -2
            if self._tool_mode == TOOL_CENTERLINE:
                self.set_soft_drag_radius(self._soft_drag_radius + delta)
                return
            if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
                self.set_brush_radius(self._brush_radius_px + delta)
                return
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_BracketLeft:
            if self._tool_mode == TOOL_CENTERLINE:
                self.set_soft_drag_radius(self._soft_drag_radius - 2)
                return
            if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
                self.set_brush_radius(self._brush_radius_px - 2)
                return
        if event.key() == Qt.Key.Key_BracketRight:
            if self._tool_mode == TOOL_CENTERLINE:
                self.set_soft_drag_radius(self._soft_drag_radius + 2)
                return
            if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
                self.set_brush_radius(self._brush_radius_px + 2)
                return
        if event.key() == Qt.Key.Key_F and self._tool_mode == TOOL_POWERBASE:
            self.powerbase_flip_requested.emit()
            return
        if (
            event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace}
            and self._ruler_points is not None
            and self._ruler_selected
        ):
            self.clear_ruler()
            return
        if event.key() == Qt.Key.Key_Shift:
            self._refresh_modifier_preview(event.modifiers() | Qt.KeyboardModifier.ShiftModifier)
        elif event.key() == Qt.Key.Key_Control:
            self._refresh_modifier_preview(event.modifiers() | Qt.KeyboardModifier.ControlModifier)
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_Shift:
            self._refresh_modifier_preview(event.modifiers() & ~Qt.KeyboardModifier.ShiftModifier)
        elif event.key() == Qt.Key.Key_Control:
            self._refresh_modifier_preview(event.modifiers() & ~Qt.KeyboardModifier.ControlModifier)
        super().keyReleaseEvent(event)

    def _refresh_modifier_preview(self, modifiers: Qt.KeyboardModifier) -> None:
        """Refresh active Shift/Ctrl line previews immediately on modifier press/release."""
        if self._last_cursor_scene_pt is None:
            return
        cx, cy = self._last_cursor_scene_pt
        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER} and not self._painting:
            tx, ty = self._update_brush_line_preview(cx, cy, modifiers)
            self._move_tool_cursor(tx, ty)
        elif self._tool_mode == TOOL_RULER and self._ruler_start is not None:
            x0, y0 = self._ruler_start
            tx, ty = (
                snap_point_to_angle_step(x0, y0, cx, cy, 15.0)
                if bool(modifiers & Qt.KeyboardModifier.ControlModifier)
                else (cx, cy)
            )
            self._redraw_ruler((x0, y0), (tx, ty), dragging=True)

    def _hit_test_ruler(self, x: float, y: float, tolerance: float = 12.0) -> bool:
        if self._ruler_points is None:
            return False
        (x0, y0), (x1, y1) = self._ruler_points
        return _point_to_segment_dist(x, y, x0, y0, x1, y1) <= tolerance

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pt = self.mapToScene(event.position().toPoint())
        x, y = float(pt.x()), float(pt.y())

        # Right-click in Powerbase mode flips the protruding side of the powerbase
        if event.button() == Qt.MouseButton.RightButton and self._tool_mode == TOOL_POWERBASE:
            self.powerbase_flip_requested.emit()
            return

        # Right-click in Edit Line mode toggles a pin anchor on the nearest waypoint
        if event.button() == Qt.MouseButton.RightButton and self._tool_mode == TOOL_CENTERLINE:
            idx = self._nearest_centerline_index(x, y, max_dist=28.0)
            if idx is not None:
                if idx in self._pinned_indices:
                    self._pinned_indices.remove(idx)
                else:
                    self._pinned_indices.append(idx)
                self._redraw_centerline(self._last_extracted)
            return

        if event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return

        self._last_cursor_scene_pt = (x, y)

        if self._tool_mode == TOOL_PAN:
            if self._hit_test_ruler(x, y):
                self.set_ruler_selected(True)
                self.setFocus()
                return
            if self._ruler_selected:
                self.set_ruler_selected(False)
            super().mousePressEvent(event)
            return

        if self._tool_mode == TOOL_POWERBASE or (
            self._tool_mode == TOOL_CENTERLINE
            and bool(event.modifiers() & Qt.KeyboardModifier.AltModifier)
        ):
            idx = self._nearest_centerline_index(x, y, max_dist=48.0)
            target = self._centerline_pts[idx] if idx is not None else (x, y)
            self._powerbase_pos_px = target
            self._powerbase_locked = True
            self._redraw_centerline(self._last_extracted)
            self.powerbase_placed.emit(target[0], target[1])
            return

        if self._tool_mode == TOOL_PERSPECTIVE:
            if len(self._quad_points) >= 4:
                self._quad_points.clear()
            self._quad_points.append((x, y))
            self._redraw_quad()
            if len(self._quad_points) == 4:
                quad = PerspectiveQuad(
                    corners=(
                        self._quad_points[0],
                        self._quad_points[1],
                        self._quad_points[2],
                        self._quad_points[3],
                    )
                )
                self.perspective_quad_changed.emit(quad)
            return

        if self._tool_mode == TOOL_RULER:
            if self._hit_test_ruler(x, y):
                self.set_ruler_selected(True)
                self.setFocus()
                return
            self.set_ruler_selected(False)
            self._ruler_start = (x, y)
            self._redraw_ruler((x, y), (x, y), dragging=True)
            return

        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
            erase = self._tool_mode == TOOL_ERASER
            modifiers = event.modifiers()
            if (
                bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
                and self._brush_anchor_pt is not None
            ):
                ax, ay = self._brush_anchor_pt
                tx, ty = (
                    snap_point_to_angle_step(ax, ay, x, y, 15.0)
                    if bool(modifiers & Qt.KeyboardModifier.ControlModifier)
                    else (x, y)
                )
                self.brush_stroke_started.emit()
                self._paint_live_mask_line(ax, ay, tx, ty, self._brush_radius_px, erase=erase)
                self.brush_line_applied.emit(ax, ay, tx, ty, self._brush_radius_px, erase)
                self._brush_anchor_pt = (tx, ty)
                self._last_brush_pt = None
                self._move_tool_cursor(tx, ty)
                self._hide_brush_line_preview()
                return

            self.brush_stroke_started.emit()
            self._painting = True
            self._last_brush_pt = (x, y)
            self._brush_anchor_pt = (x, y)
            self._hide_brush_line_preview()
            self._move_tool_cursor(x, y)
            self._paint_live_mask(x, y, self._brush_radius_px, erase=erase)
            self.brush_applied.emit(x, y, self._brush_radius_px, erase)
            return

        if self._tool_mode == TOOL_CENTERLINE and self._centerline_pts:
            # First check if clicking an existing crossing marker to flip Over/Under
            if self._last_extracted is not None:
                for c_idx, cp in enumerate(self._last_extracted.crossings):
                    if math.hypot(cp.x_px - x, cp.y_px - y) <= 14.0:
                        self.crossing_flip_requested.emit(c_idx)
                        return

            idx = self._nearest_centerline_index(x, y, max_dist=24.0)
            if idx is not None and idx not in self._pinned_indices:
                self.centerline_stroke_started.emit()
                self._dragging_waypoint = idx
                self._last_drag_pt = (x, y)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._tool_mode == TOOL_PAN:
            super().mouseMoveEvent(event)
            return

        pt = self.mapToScene(event.position().toPoint())
        x, y = float(pt.x()), float(pt.y())
        self._last_cursor_scene_pt = (x, y)

        if self._tool_mode == TOOL_RULER and self._ruler_start is not None:
            x0, y0 = self._ruler_start
            tx, ty = (
                snap_point_to_angle_step(x0, y0, x, y, 15.0)
                if bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                else (x, y)
            )
            self._redraw_ruler((x0, y0), (tx, ty), dragging=True)
            return

        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
            if self._painting:
                self._hide_brush_line_preview()
                self._move_tool_cursor(x, y)
                erase = self._tool_mode == TOOL_ERASER
                self._paint_live_mask(x, y, self._brush_radius_px, erase=erase)
                self._last_brush_pt = (x, y)
                self._brush_anchor_pt = (x, y)
                self.brush_applied.emit(x, y, self._brush_radius_px, erase)
            else:
                tx, ty = self._update_brush_line_preview(x, y, event.modifiers())
                self._move_tool_cursor(tx, ty)
            return

        if self._tool_mode == TOOL_CENTERLINE:
            self._move_tool_cursor(x, y)
            if self._dragging_waypoint is not None and self._last_drag_pt is not None:
                dx = x - self._last_drag_pt[0]
                dy = y - self._last_drag_pt[1]
                self._last_drag_pt = (x, y)
                self._apply_soft_centerline_drag(self._dragging_waypoint, dx, dy)
                self._redraw_centerline(self._last_extracted)

    def _apply_soft_centerline_drag(
        self,
        center_idx: int,
        dx: float,
        dy: float,
        *,
        influence_radius: int | None = None,
    ) -> None:
        """Apply a smooth Gaussian falloff drag respecting pinned centerline anchors."""
        n = len(self._centerline_pts)
        if n == 0:
            return
        pins = set(self._pinned_indices)
        if center_idx in pins:
            return
        is_closed = self._last_extracted.is_closed if self._last_extracted is not None else False
        req_radius = self._soft_drag_radius if influence_radius is None else influence_radius
        radius = min(req_radius, max(2, n // 4))
        sigma = max(1.5, radius / 2.2)

        # Move center vertex
        cx, cy = self._centerline_pts[center_idx]
        self._centerline_pts[center_idx] = (cx + dx, cy + dy)

        # Propagate outward in both directions, stopping cleanly at any pinned anchor
        for direction in (-1, 1):
            for step in range(1, radius + 1):
                idx = center_idx + direction * step
                if is_closed:
                    idx %= n
                elif idx < 0 or idx >= n:
                    break
                if idx in pins:
                    break
                weight = math.exp(-0.5 * (step / sigma) ** 2)
                px, py = self._centerline_pts[idx]
                self._centerline_pts[idx] = (px + dx * weight, py + dy * weight)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._tool_mode == TOOL_PAN:
            super().mouseReleaseEvent(event)
            return

        pt = self.mapToScene(event.position().toPoint())
        x, y = float(pt.x()), float(pt.y())

        if self._tool_mode == TOOL_RULER and self._ruler_start is not None:
            x0, y0 = self._ruler_start
            self._ruler_start = None
            tx, ty = (
                snap_point_to_angle_step(x0, y0, x, y, 15.0)
                if bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier)
                else (x, y)
            )
            if math.hypot(tx - x0, ty - y0) < 2.0:
                self.clear_ruler()
                return
            self._ruler_points = ((x0, y0), (tx, ty))
            self._ruler_selected = True
            self._redraw_ruler((x0, y0), (tx, ty), dragging=False)
            self.ruler_selection_changed.emit(True)
            self.ruler_measured.emit(x0, y0, tx, ty)
            return

        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
            self._painting = False
            self._last_brush_pt = None
            return

        if self._tool_mode == TOOL_CENTERLINE and self._dragging_waypoint is not None:
            self._dragging_waypoint = None
            self._last_drag_pt = None
            self.centerline_edited.emit(list(self._centerline_pts))

    def leaveEvent(self, event: QEvent) -> None:
        self._hide_brush_cursor()
        super().leaveEvent(event)
