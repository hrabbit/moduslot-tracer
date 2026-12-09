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
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
    QWidget,
)

from importer.models import ExtractedTrack, PerspectiveQuad, SolveResult

TOOL_PAN = "pan"
TOOL_PERSPECTIVE = "perspective"
TOOL_RULER = "ruler"
TOOL_BRUSH = "brush"
TOOL_ERASER = "eraser"
TOOL_CENTERLINE = "centerline"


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


class ImporterCanvas(QGraphicsView):
    """Layered interactive canvas rendering overhead image, mask, centerline, and fitted parts."""

    perspective_quad_changed = Signal(object)
    ruler_measured = Signal(float, float, float, float)
    brush_stroke_started = Signal()
    brush_applied = Signal(float, float, int, bool)
    centerline_edited = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ImporterCanvas")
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
        self._image_opacity: float = 0.75

        self._image_item: QGraphicsPixmapItem | None = None
        self._mask_item: QGraphicsPixmapItem | None = None
        self._centerline_group: QGraphicsItemGroup | None = None
        self._fitted_group: QGraphicsItemGroup | None = None
        self._quad_group: QGraphicsItemGroup | None = None
        self._ruler_item: QGraphicsLineItem | None = None
        self._brush_cursor_item: QGraphicsEllipseItem | None = None

        self._quad_points: list[tuple[float, float]] = []
        self._ruler_start: tuple[float, float] | None = None
        self._painting: bool = False
        self._last_brush_pt: tuple[float, float] | None = None
        self._display_mask: np.ndarray | None = None
        self._centerline_pts: list[tuple[float, float]] = []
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
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setCursor(Qt.CursorShape.CrossCursor)
            self._hide_brush_cursor()
        if mode == TOOL_PERSPECTIVE:
            self._quad_points.clear()
            self._redraw_quad()

    def set_brush_radius(self, radius_px: int) -> None:
        self._brush_radius_px = max(2, int(radius_px))
        if self._brush_cursor_item is not None and shiboken6.isValid(self._brush_cursor_item):
            center = self._brush_cursor_item.rect().center()
            r = float(self._brush_radius_px)
            self._brush_cursor_item.setRect(center.x() - r, center.y() - r, r * 2.0, r * 2.0)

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
        color = QColor(239, 68, 68) if self._tool_mode == TOOL_ERASER else QColor(34, 197, 94)
        pen = QPen(color, 1.8)
        pen.setCosmetic(True)
        item.setPen(pen)

    def _move_brush_cursor(self, x: float, y: float) -> None:
        item = self._ensure_brush_cursor_item()
        self._update_brush_cursor_style()
        r = float(self._brush_radius_px)
        item.setRect(x - r, y - r, r * 2.0, r * 2.0)
        item.setVisible(True)

    def _hide_brush_cursor(self) -> None:
        if self._brush_cursor_item is not None and shiboken6.isValid(self._brush_cursor_item):
            self._brush_cursor_item.setVisible(False)

    def set_display_mask(self, mask: np.ndarray | None) -> None:
        """Replace the live display mask overlay (used by Undo/Redo and Clear Brush)."""
        if mask is None:
            return
        self._display_mask = mask.copy()
        if self._mask_item is not None and shiboken6.isValid(self._mask_item):
            self._mask_item.setPixmap(mask_to_overlay_pixmap(self._display_mask))
            self._mask_item.setVisible(self._show_mask)

    def _safe_remove_item(self, item: object | None) -> None:
        if item is not None and shiboken6.isValid(item):
            self._scene.removeItem(item)

    def _reset_scene_refs(self) -> None:
        self._image_item = None
        self._mask_item = None
        self._centerline_group = None
        self._fitted_group = None
        self._quad_group = None
        self._ruler_item = None
        self._brush_cursor_item = None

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
        self._display_mask = None
        self._last_brush_pt = None
        self._last_drag_pt = None
        self._last_extracted = None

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
        """Render rectified image, segmentation mask, centerline, and crossing markers."""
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
        self._redraw_centerline(extracted)
        self.zoom_to_fit()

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
        if not self._centerline_pts:
            return
        group = QGraphicsItemGroup()
        group.setZValue(20)

        path = QPainterPath()
        path.moveTo(self._centerline_pts[0][0], self._centerline_pts[0][1])
        for x, y in self._centerline_pts[1:]:
            path.lineTo(x, y)
        if extracted is not None and extracted.is_closed:
            path.closeSubpath()

        pen = QPen(QColor(56, 189, 248), 2.5)
        pen.setCosmetic(True)
        path_item = QGraphicsPathItem(path)
        path_item.setPen(pen)
        group.addToGroup(path_item)

        if extracted is not None:
            cross_pen = QPen(QColor(245, 158, 11), 2.5)
            cross_pen.setCosmetic(True)
            cross_brush = QBrush(QColor(245, 158, 11, 140))
            for cp in extracted.crossings:
                marker = QGraphicsEllipseItem(cp.x_px - 8, cp.y_px - 8, 16, 16)
                marker.setPen(cross_pen)
                marker.setBrush(cross_brush)
                group.addToGroup(marker)

        self._scene.addItem(group)
        group.setVisible(self._show_centerline)
        self._centerline_group = group

    def display_solve_result(self, result: SolveResult) -> None:
        """Overlay fitted catalog pieces on top of the overhead image."""
        self._safe_remove_item(self._fitted_group)
        self._fitted_group = None
        if not result.success or not result.pieces:
            return

        # Map mm coordinates back into image-pixel coordinates around centerline centroid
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

    def wheelEvent(self, event: QWheelEvent) -> None:
        factor = 1.15 if event.angleDelta().y() > 0 else 1.0 / 1.15
        self.scale(factor, factor)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() != Qt.MouseButton.LeftButton or self._tool_mode == TOOL_PAN:
            super().mousePressEvent(event)
            return

        pt = self.mapToScene(event.position().toPoint())
        x, y = float(pt.x()), float(pt.y())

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
            self._ruler_start = (x, y)
            self._safe_remove_item(self._ruler_item)
            self._ruler_item = None
            pen = QPen(QColor(239, 68, 68), 2.0, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            self._ruler_item = self._scene.addLine(x, y, x, y, pen)
            self._ruler_item.setZValue(45)
            return

        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
            self.brush_stroke_started.emit()
            self._painting = True
            self._last_brush_pt = (x, y)
            erase = self._tool_mode == TOOL_ERASER
            self._move_brush_cursor(x, y)
            self._paint_live_mask(x, y, self._brush_radius_px, erase=erase)
            self.brush_applied.emit(x, y, self._brush_radius_px, erase)
            return

        if self._tool_mode == TOOL_CENTERLINE and self._centerline_pts:
            # Find nearest centerline vertex within 24px
            best_i = -1
            best_d2 = 24.0 * 24.0
            for i, (cx, cy) in enumerate(self._centerline_pts):
                d2 = (cx - x) ** 2 + (cy - y) ** 2
                if d2 < best_d2:
                    best_d2 = d2
                    best_i = i
            self._dragging_waypoint = best_i if best_i >= 0 else None
            self._last_drag_pt = (x, y) if best_i >= 0 else None

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._tool_mode == TOOL_PAN:
            super().mouseMoveEvent(event)
            return

        pt = self.mapToScene(event.position().toPoint())
        x, y = float(pt.x()), float(pt.y())

        if (
            self._tool_mode == TOOL_RULER
            and self._ruler_start is not None
            and self._ruler_item is not None
            and shiboken6.isValid(self._ruler_item)
        ):
            self._ruler_item.setLine(self._ruler_start[0], self._ruler_start[1], x, y)
            return

        if self._tool_mode in {TOOL_BRUSH, TOOL_ERASER}:
            self._move_brush_cursor(x, y)
            if self._painting:
                erase = self._tool_mode == TOOL_ERASER
                self._paint_live_mask(x, y, self._brush_radius_px, erase=erase)
                self._last_brush_pt = (x, y)
                self.brush_applied.emit(x, y, self._brush_radius_px, erase)
            return

        if (
            self._tool_mode == TOOL_CENTERLINE
            and self._dragging_waypoint is not None
            and self._last_drag_pt is not None
        ):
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
        influence_radius: int = 12,
    ) -> None:
        """Apply a smooth Gaussian falloff drag to neighboring centerline points."""
        n = len(self._centerline_pts)
        if n == 0:
            return
        is_closed = self._last_extracted.is_closed if self._last_extracted is not None else False
        radius = min(influence_radius, max(2, n // 6))
        sigma = max(1.5, radius / 2.2)
        for offset in range(-radius, radius + 1):
            idx = center_idx + offset
            if is_closed:
                idx %= n
            elif idx < 0 or idx >= n:
                continue
            weight = math.exp(-0.5 * (offset / sigma) ** 2)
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
            self.ruler_measured.emit(x0, y0, x, y)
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
