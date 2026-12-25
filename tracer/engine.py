"""Decoupled background engine for the Tracer module (zero PySide6 widgets)."""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

import numpy as np
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine
from moduslot.services.event_bus import EventBus
from PySide6.QtCore import QObject, QThread, Signal

from tracer.catalog_adapter import CatalogAdapter
from tracer.exporter import (
    build_handoff_payload,
    export_bom_csv,
    export_bom_json,
    save_track_json,
)
from tracer.models import (
    ALL_FLOW_DIRECTIONS,
    ALL_TRACK_MODES,
    DEFAULT_BEAM_WIDTH,
    DEFAULT_MAX_ANGLE_DEG,
    DEFAULT_MAX_GAP_MM,
    FLOW_DIRECTION_FORWARD,
    TRACK_MODE_ANALOG,
    CalibrationConfig,
    ExtractedTrack,
    PerspectiveQuad,
    SegmentationConfig,
    SolveResult,
)
from tracer.solver import fit_track_parts
from tracer.storage import ImportHistoryRepository
from tracer.vision import extract_track_from_image, load_image_bgr


class _ImportWorker(QThread):
    """Background QThread running either image extraction or discrete part fitting."""

    extraction_done = Signal(object)
    solve_done = Signal(object)
    failed = Signal(str)

    def __init__(
        self,
        task: str,
        fn: Any,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._task = task
        self._fn = fn
        self._cancelled = threading.Event()

    def cancel(self) -> None:
        """Request cooperative cancellation."""
        self._cancelled.set()

    def is_cancelled(self) -> bool:
        """Return True if cancellation was requested."""
        return self._cancelled.is_set()

    def run(self) -> None:
        try:
            result = self._fn(self.is_cancelled)
        except Exception as exc:
            self.failed.emit(str(exc))
            return
        if self._cancelled.is_set():
            return
        if self._task == "extract":
            self.extraction_done.emit(result)
        else:
            self.solve_done.emit(result)


class TracerEngine(BaseEngine):
    """Background computational engine for image calibration, extraction, and part fitting."""

    image_loaded = Signal(str, int, int)
    extraction_ready = Signal(object)
    solve_ready = Signal(object)
    dirty_changed = Signal(bool)
    busy_changed = Signal(bool)
    undo_state_changed = Signal(bool, bool)

    def __init__(
        self,
        parts_engine: Any = None,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._catalog = CatalogAdapter(parts_engine=parts_engine)
        self._history = ImportHistoryRepository()

        self._brand_id: str = "scalextric"
        self._system_id: str = "scalextric_sport_132"
        self._image_path: Path | None = None
        self._raw_bgr: np.ndarray | None = None
        self._perspective_quad: PerspectiveQuad | None = None
        self._calibration = CalibrationConfig()
        self._segmentation = SegmentationConfig()
        self._add_mask: np.ndarray | None = None
        self._erase_mask: np.ndarray | None = None
        self._undo_stack: list[dict[str, Any]] = []
        self._redo_stack: list[dict[str, Any]] = []
        self._manual_powerbase_px: tuple[float, float] | None = None
        self._powerbase_flipped: bool = False
        self._flipped_crossings: set[int] = set()

        self._max_gap_mm: float = DEFAULT_MAX_GAP_MM
        self._max_angle_deg: float = DEFAULT_MAX_ANGLE_DEG
        self._beam_width: int = DEFAULT_BEAM_WIDTH
        self._track_mode: str = TRACK_MODE_ANALOG
        self._flow_direction: str = FLOW_DIRECTION_FORWARD

        self._extracted: ExtractedTrack | None = None
        self._solve_result: SolveResult | None = None
        self._dirty: bool = False
        self._worker: _ImportWorker | None = None

    def initialize(
        self,
        db_conn: sqlite3.Connection | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        """Bind database connection and event bus."""
        super().initialize(db_conn=db_conn, event_bus=event_bus)
        self._history.set_connection(db_conn)

    def teardown(self) -> None:
        """Cancel active worker thread and release references."""
        self.wait_for_worker(2000)
        self._worker = None
        self._history.set_connection(None)
        super().teardown()

    @property
    def catalog(self) -> CatalogAdapter:
        """Return the ``CatalogAdapter``."""
        return self._catalog

    @property
    def history(self) -> ImportHistoryRepository:
        """Return the SQLite ``ImportHistoryRepository``."""
        return self._history

    def set_parts_engine(self, parts_engine: Any) -> None:
        """Bind the live ``PartsManagerEngine``."""
        self._catalog.set_parts_engine(parts_engine)

    @property
    def brand_id(self) -> str:
        return self._brand_id

    @property
    def system_id(self) -> str:
        return self._system_id

    def set_track_system(self, brand_id: str, system_id: str) -> None:
        if brand_id.strip():
            self._brand_id = brand_id.strip()
        if system_id.strip():
            self._system_id = system_id.strip()

    @property
    def image_path(self) -> Path | None:
        return self._image_path

    @property
    def raw_bgr(self) -> np.ndarray | None:
        return self._raw_bgr

    @property
    def calibration(self) -> CalibrationConfig:
        return self._calibration

    @property
    def segmentation(self) -> SegmentationConfig:
        return self._segmentation

    @property
    def perspective_quad(self) -> PerspectiveQuad | None:
        return self._perspective_quad

    def set_perspective_quad(self, quad: PerspectiveQuad | None) -> None:
        self._perspective_quad = quad
        self._add_mask = None
        self._erase_mask = None
        if self._raw_bgr is not None:
            self.set_dirty(True)

    @property
    def extracted(self) -> ExtractedTrack | None:
        return self._extracted

    @property
    def solve_result(self) -> SolveResult | None:
        return self._solve_result

    @property
    def max_gap_mm(self) -> float:
        return self._max_gap_mm

    def set_max_gap_mm(self, gap_mm: float) -> None:
        self._max_gap_mm = max(1.0, float(gap_mm))

    @property
    def beam_width(self) -> int:
        return self._beam_width

    def set_beam_width(self, beam_width: int) -> None:
        self._beam_width = max(4, min(64, int(beam_width)))

    @property
    def track_mode(self) -> str:
        """Return the active layout track mode (``analog`` or ``digital``)."""
        return self._track_mode

    def set_track_mode(self, track_mode: str) -> None:
        """Set the layout track mode (``analog`` or ``digital``) for exported documents."""
        normalized = track_mode if track_mode in ALL_TRACK_MODES else TRACK_MODE_ANALOG
        if normalized != self._track_mode:
            self._track_mode = normalized
            if self._solve_result is not None:
                self.set_dirty(True)

    @property
    def flow_direction(self) -> str:
        """Return the active travel flow direction (``forward`` or ``reverse``)."""
        return self._flow_direction

    def set_flow_direction(self, flow_direction: str) -> None:
        """Set the travel flow direction (``forward`` or ``reverse``) for exported documents."""
        normalized = (
            flow_direction if flow_direction in ALL_FLOW_DIRECTIONS else FLOW_DIRECTION_FORWARD
        )
        if normalized != self._flow_direction:
            self._flow_direction = normalized
            if self._solve_result is not None:
                self.set_dirty(True)

    @property
    def is_dirty(self) -> bool:
        return self._dirty

    def set_dirty(self, dirty: bool) -> None:
        flag = bool(dirty)
        if flag != self._dirty:
            self._dirty = flag
            self.dirty_changed.emit(flag)

    def load_image(self, path: Path) -> tuple[int, int]:
        """Load an overhead track image from disk and reset transient state."""
        bgr = load_image_bgr(path)
        self._image_path = path
        self._raw_bgr = bgr
        self._perspective_quad = None
        self._add_mask = None
        self._erase_mask = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._manual_powerbase_px = None
        self._powerbase_flipped = False
        self._flipped_crossings.clear()
        self.undo_state_changed.emit(False, False)
        self._extracted = None
        self._solve_result = None
        self.set_dirty(False)
        h, w = bgr.shape[:2]
        self.image_loaded.emit(str(path), w, h)
        return (w, h)

    def load_image_array(self, bgr: np.ndarray, *, label: str = "<memory>") -> tuple[int, int]:
        """Load an in-memory BGR array (useful for programmatic use and tests)."""
        self._image_path = Path(label)
        self._raw_bgr = bgr.copy()
        self._perspective_quad = None
        self._add_mask = None
        self._erase_mask = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._manual_powerbase_px = None
        self._powerbase_flipped = False
        self._flipped_crossings.clear()
        self.undo_state_changed.emit(False, False)
        self._extracted = None
        self._solve_result = None
        self.set_dirty(False)
        h, w = bgr.shape[:2]
        self.image_loaded.emit(label, w, h)
        return (w, h)

    def apply_brush_stroke(
        self,
        x_px: float,
        y_px: float,
        radius_px: int,
        *,
        erase: bool = False,
    ) -> None:
        """Paint onto the user touch-up add/erase mask in rectified image coordinates."""
        if self._extracted is not None:
            h, w = self._extracted.rectified_bgr.shape[:2]
        elif self._raw_bgr is not None:
            h, w = self._raw_bgr.shape[:2]
        else:
            return
        if self._add_mask is None or self._add_mask.shape != (h, w):
            self._add_mask = np.zeros((h, w), dtype=np.uint8)
        if self._erase_mask is None or self._erase_mask.shape != (h, w):
            self._erase_mask = np.zeros((h, w), dtype=np.uint8)

        import cv2

        center = (int(round(x_px)), int(round(y_px)))
        r = max(2, int(radius_px))
        if erase:
            cv2.circle(self._erase_mask, center, r, 255, -1)
            cv2.circle(self._add_mask, center, r, 0, -1)
        else:
            cv2.circle(self._add_mask, center, r, 255, -1)
            cv2.circle(self._erase_mask, center, r, 0, -1)
        self.set_dirty(True)

    def apply_brush_line(
        self,
        x0_px: float,
        y0_px: float,
        x1_px: float,
        y1_px: float,
        radius_px: int,
        *,
        erase: bool = False,
    ) -> None:
        """Paint a straight brush/eraser line of diameter ``2 * radius_px`` onto touch-up masks."""
        if self._extracted is not None:
            h, w = self._extracted.rectified_bgr.shape[:2]
        elif self._raw_bgr is not None:
            h, w = self._raw_bgr.shape[:2]
        else:
            return
        if self._add_mask is None or self._add_mask.shape != (h, w):
            self._add_mask = np.zeros((h, w), dtype=np.uint8)
        if self._erase_mask is None or self._erase_mask.shape != (h, w):
            self._erase_mask = np.zeros((h, w), dtype=np.uint8)

        import cv2

        p0 = (int(round(x0_px)), int(round(y0_px)))
        p1 = (int(round(x1_px)), int(round(y1_px)))
        r = max(2, int(radius_px))
        thickness = r * 2
        if erase:
            cv2.line(self._erase_mask, p0, p1, 255, thickness=thickness)
            cv2.circle(self._erase_mask, p0, r, 255, -1)
            cv2.circle(self._erase_mask, p1, r, 255, -1)
            cv2.line(self._add_mask, p0, p1, 0, thickness=thickness)
            cv2.circle(self._add_mask, p0, r, 0, -1)
            cv2.circle(self._add_mask, p1, r, 0, -1)
        else:
            cv2.line(self._add_mask, p0, p1, 255, thickness=thickness)
            cv2.circle(self._add_mask, p0, r, 255, -1)
            cv2.circle(self._add_mask, p1, r, 255, -1)
            cv2.line(self._erase_mask, p0, p1, 0, thickness=thickness)
            cv2.circle(self._erase_mask, p0, r, 0, -1)
            cv2.circle(self._erase_mask, p1, r, 0, -1)
        self.set_dirty(True)

    def clear_ruler(self) -> None:
        """Clear saved reference ruler endpoints."""
        self._calibration.ruler_p1 = None
        self._calibration.ruler_p2 = None

    def update_ruler_scale(self) -> bool:
        """Recompute extracted ``mm_per_px`` & ``centerline_mm`` from the active reference ruler."""
        if (
            self._extracted is None
            or self._calibration.mode != "ruler"
            or self._calibration.ruler_p1 is None
            or self._calibration.ruler_p2 is None
        ):
            return False
        dx = self._calibration.ruler_p2[0] - self._calibration.ruler_p1[0]
        dy = self._calibration.ruler_p2[1] - self._calibration.ruler_p1[1]
        dist_px = float(np.hypot(dx, dy))
        if dist_px < 1e-3 or self._calibration.ruler_length_mm <= 0.0:
            return False
        mm_per_px = self._calibration.ruler_length_mm / dist_px
        self._extracted.mm_per_px = mm_per_px
        pts = self._extracted.centerline_px
        if pts:
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            self._extracted.centerline_mm = [
                ((px - cx) * mm_per_px, (py - cy) * mm_per_px) for px, py in pts
            ]
            if self._manual_powerbase_px is not None:
                self._apply_locked_powerbase(self._extracted)
        self.set_dirty(True)
        return True

    def can_undo_brush(self) -> bool:
        """Return True if an edit (brush or centerline) can be undone."""
        return len(self._undo_stack) > 0

    def can_redo_brush(self) -> bool:
        """Return True if an undone edit (brush or centerline) can be redone."""
        return len(self._redo_stack) > 0

    def _capture_snapshot(self, display_mask: np.ndarray | None = None) -> dict[str, Any]:
        return {
            "add_mask": self._add_mask.copy() if self._add_mask is not None else None,
            "erase_mask": self._erase_mask.copy() if self._erase_mask is not None else None,
            "display_mask": display_mask.copy() if display_mask is not None else None,
            "centerline_px": (
                list(self._extracted.centerline_px) if self._extracted is not None else None
            ),
        }

    def push_brush_undo_snapshot(self, display_mask: np.ndarray | None = None) -> None:
        """Record current mask & centerline state before starting a brush or centerline edit."""
        self._undo_stack.append(self._capture_snapshot(display_mask))
        if len(self._undo_stack) > 50:
            self._undo_stack.pop(0)
        self._redo_stack.clear()
        self.undo_state_changed.emit(True, False)

    def push_centerline_undo_snapshot(self, display_mask: np.ndarray | None = None) -> None:
        """Record current centerline & mask state before starting a centerline edit."""
        self.push_brush_undo_snapshot(display_mask)

    def _restore_snapshot(
        self, snap: dict[str, Any]
    ) -> tuple[np.ndarray | None, list[tuple[float, float]] | None]:
        self._add_mask = snap["add_mask"]
        self._erase_mask = snap["erase_mask"]
        restored_cl: list[tuple[float, float]] | None = snap["centerline_px"]
        if restored_cl is not None and self._extracted is not None:
            self.update_centerline_px(restored_cl)
        return snap["display_mask"], restored_cl

    def undo_brush(self, current_display_mask: np.ndarray | None = None) -> np.ndarray | None:
        """Undo the most recent brush/centerline edit and return the restored display mask."""
        if not self._undo_stack:
            return None
        self._redo_stack.append(self._capture_snapshot(current_display_mask))
        disp_m, _cl = self._restore_snapshot(self._undo_stack.pop())
        self.undo_state_changed.emit(self.can_undo_brush(), self.can_redo_brush())
        return disp_m

    def redo_brush(self, current_display_mask: np.ndarray | None = None) -> np.ndarray | None:
        """Redo the most recently undone brush/centerline edit and return restored display mask."""
        if not self._redo_stack:
            return None
        self._undo_stack.append(self._capture_snapshot(current_display_mask))
        disp_m, _cl = self._restore_snapshot(self._redo_stack.pop())
        self.undo_state_changed.emit(self.can_undo_brush(), self.can_redo_brush())
        return disp_m

    def clear_touchup_masks(self) -> None:
        """Clear all user brush/eraser mask overrides and undo/redo history."""
        self._add_mask = None
        self._erase_mask = None
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.undo_state_changed.emit(False, False)

    @property
    def manual_powerbase_px(self) -> tuple[float, float] | None:
        """Return user-locked powerbase image coordinates, or ``None`` if auto-detected."""
        return self._manual_powerbase_px

    @property
    def powerbase_flipped(self) -> bool:
        """Return True if the powerbase protrusion is flipped to the opposite side."""
        return self._powerbase_flipped

    @property
    def flipped_crossings(self) -> set[int]:
        """Return crossing indices whose Over/Under bridge elevation has been flipped."""
        return set(self._flipped_crossings)

    def set_manual_powerbase_px(self, x_px: float, y_px: float) -> None:
        """Lock the powerbase location in image coordinates so fits do not recalculate it."""
        self._manual_powerbase_px = (float(x_px), float(y_px))
        if self._extracted is not None and self._extracted.centerline_px:
            self._apply_locked_powerbase(self._extracted)
        self.set_dirty(True)

    def toggle_powerbase_flip(self) -> bool:
        """Flip the powerbase protrusion to the opposite side and return the new flip state."""
        self._powerbase_flipped = not self._powerbase_flipped
        self.set_dirty(True)
        return self._powerbase_flipped

    def clear_manual_powerbase(self) -> None:
        """Unlock the manual powerbase override and revert to auto-detection."""
        self._manual_powerbase_px = None
        self._powerbase_flipped = False
        self.set_dirty(True)

    def toggle_crossing_flip(self, crossing_idx: int) -> bool:
        """Flip Over/Under bridge deck order for ``crossing_idx`` and return new flip state."""
        if crossing_idx in self._flipped_crossings:
            self._flipped_crossings.remove(crossing_idx)
            self.set_dirty(True)
            return False
        self._flipped_crossings.add(int(crossing_idx))
        self.set_dirty(True)
        return True

    def get_min_curve_radius_mm(self) -> float:
        """Return the tightest curve radius (mm) available in the active track system."""
        parts = self._catalog.get_parts_for_system(self._system_id)
        radii = [p.radius_mm for p in parts if not p.is_straight and p.radius_mm is not None]
        return min(radii) if radii else 156.0

    def get_powerbase_protrusion_side(self) -> int:
        """Return ``+1`` if the active Powerbase protrudes toward local ``+X``, else ``-1``."""
        parts = self._catalog.get_parts_for_system(self._system_id)
        pbs = [p for p in parts if p.is_powerbase and p.boundary_polygon]
        if not pbs:
            return 1
        pb = sorted(
            pbs,
            key=lambda p: (0 if "arc" in p.name.lower() else 1, -p.length_mm, p.part_number),
        )[0]
        cx = pb.entry_pos[0]
        pos_ext = max((pt[0] - cx for pt in pb.boundary_polygon), default=0.0)
        neg_ext = max((cx - pt[0] for pt in pb.boundary_polygon), default=0.0)
        return 1 if pos_ext >= neg_ext else -1

    def _apply_locked_powerbase(self, extracted: ExtractedTrack) -> None:
        """Apply user-locked powerbase coordinates onto ``extracted`` without recalculating."""
        if self._manual_powerbase_px is None or not extracted.centerline_px:
            return
        px, py = self._manual_powerbase_px
        cx = sum(p[0] for p in extracted.centerline_px) / len(extracted.centerline_px)
        cy = sum(p[1] for p in extracted.centerline_px) / len(extracted.centerline_px)
        extracted.powerbase_pos_px = (px, py)
        extracted.powerbase_pos_mm = (
            (px - cx) * extracted.mm_per_px,
            (py - cy) * extracted.mm_per_px,
        )

    def update_centerline_px(self, points_px: list[tuple[float, float]]) -> None:
        """Replace extracted centerline waypoints after interactive editing."""
        if self._extracted is None or len(points_px) < 4:
            return
        mm_per_px = self._extracted.mm_per_px
        cx = sum(p[0] for p in points_px) / len(points_px)
        cy = sum(p[1] for p in points_px) / len(points_px)
        self._extracted.centerline_px = list(points_px)
        self._extracted.centerline_mm = [
            ((x - cx) * mm_per_px, (y - cy) * mm_per_px) for x, y in points_px
        ]
        if self._manual_powerbase_px is not None:
            self._apply_locked_powerbase(self._extracted)
        self.set_dirty(True)

    def extract_sync(self) -> ExtractedTrack:
        """Synchronously run vision extraction on the currently loaded image."""
        if self._raw_bgr is None:
            msg = "No image loaded."
            raise RuntimeError(msg)
        roadbed_w = self._catalog.get_roadbed_width_mm(self._system_id)
        extracted = extract_track_from_image(
            self._raw_bgr,
            system_roadbed_width_mm=roadbed_w,
            perspective_quad=self._perspective_quad,
            calibration=self._calibration,
            segmentation=self._segmentation,
            add_mask=self._add_mask,
            erase_mask=self._erase_mask,
        )
        self._apply_locked_powerbase(extracted)
        self._extracted = extracted
        self._solve_result = None
        self.set_dirty(True)
        self.extraction_ready.emit(extracted)
        return extracted

    def solve_sync(self, cancel_check: Any = None) -> SolveResult:
        """Synchronously run the discrete part-fitting solver on the extracted centerline."""
        if self._extracted is None or not self._extracted.centerline_mm:
            msg = "Extract a track centerline before fitting parts."
            raise RuntimeError(msg)
        self._apply_locked_powerbase(self._extracted)
        parts = self._catalog.get_parts_for_system(self._system_id)
        result = fit_track_parts(
            self._extracted.centerline_mm,
            parts,
            brand_id=self._brand_id,
            system_id=self._system_id,
            is_closed=self._extracted.is_closed,
            crossings=self._extracted.crossings,
            flipped_crossings=self._flipped_crossings,
            powerbase_pos_mm=self._extracted.powerbase_pos_mm,
            powerbase_flipped=self._powerbase_flipped,
            max_gap_mm=self._max_gap_mm,
            max_angle_deg=self._max_angle_deg,
            beam_width=self._beam_width,
            cancel_check=cancel_check,
        )
        self._solve_result = result
        if result.success:
            self.set_dirty(True)
            self._history.record_import(
                image_path=str(self._image_path or "<memory>"),
                brand_id=self._brand_id,
                system_id=self._system_id,
                piece_count=len(result.pieces),
                gap_mm=result.gap_mm,
                mean_deviation_mm=result.mean_deviation_mm,
                bridge_count=result.bridge_count,
            )
        self.solve_ready.emit(result)
        return result

    def start_extract_async(self) -> None:
        """Run image extraction on a background ``QThread``."""
        if self._raw_bgr is None:
            self.error_occurred.emit(
                get_i18n().t("tracer.error.no_image", default="Load a track image first.")
            )
            return
        self.wait_for_worker(1000)
        bgr = self._raw_bgr.copy()
        roadbed_w = self._catalog.get_roadbed_width_mm(self._system_id)
        quad = self._perspective_quad
        cal = self._calibration
        seg = self._segmentation
        add_m = self._add_mask.copy() if self._add_mask is not None else None
        erase_m = self._erase_mask.copy() if self._erase_mask is not None else None

        def _work(_is_cancelled: Any) -> ExtractedTrack:
            return extract_track_from_image(
                bgr,
                system_roadbed_width_mm=roadbed_w,
                perspective_quad=quad,
                calibration=cal,
                segmentation=seg,
                add_mask=add_m,
                erase_mask=erase_m,
            )

        worker = _ImportWorker("extract", _work)
        worker.extraction_done.connect(self._on_worker_extraction_done)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.busy_changed.emit(True)
        worker.start()

    def start_solve_async(self) -> None:
        """Run part fitting on a background ``QThread``."""
        if self._extracted is None or not self._extracted.centerline_mm:
            self.error_occurred.emit(
                get_i18n().t(
                    "tracer.error.no_centerline",
                    default="Extract a track centerline before fitting parts.",
                )
            )
            return
        self.wait_for_worker(1000)
        self._apply_locked_powerbase(self._extracted)
        centerline = list(self._extracted.centerline_mm)
        is_closed = self._extracted.is_closed
        crossings = list(self._extracted.crossings)
        flipped_crossings = set(self._flipped_crossings)
        powerbase_pos = self._extracted.powerbase_pos_mm
        powerbase_flipped = self._powerbase_flipped
        parts = self._catalog.get_parts_for_system(self._system_id)
        brand_id = self._brand_id
        system_id = self._system_id
        max_gap = self._max_gap_mm
        max_ang = self._max_angle_deg
        bw = self._beam_width

        def _work(is_cancelled: Any) -> SolveResult:
            return fit_track_parts(
                centerline,
                parts,
                brand_id=brand_id,
                system_id=system_id,
                is_closed=is_closed,
                crossings=crossings,
                flipped_crossings=flipped_crossings,
                powerbase_pos_mm=powerbase_pos,
                powerbase_flipped=powerbase_flipped,
                max_gap_mm=max_gap,
                max_angle_deg=max_ang,
                beam_width=bw,
                cancel_check=is_cancelled,
            )

        worker = _ImportWorker("solve", _work)
        worker.solve_done.connect(self._on_worker_solve_done)
        worker.failed.connect(self._on_worker_failed)
        worker.finished.connect(self._on_worker_finished)
        self._worker = worker
        self.busy_changed.emit(True)
        worker.start()

    def _on_worker_extraction_done(self, extracted: ExtractedTrack) -> None:
        self._apply_locked_powerbase(extracted)
        self._extracted = extracted
        self._solve_result = None
        self.set_dirty(True)
        self.extraction_ready.emit(extracted)

    def _on_worker_solve_done(self, result: SolveResult) -> None:
        self._solve_result = result
        if result.success:
            self.set_dirty(True)
            self._history.record_import(
                image_path=str(self._image_path or "<memory>"),
                brand_id=self._brand_id,
                system_id=self._system_id,
                piece_count=len(result.pieces),
                gap_mm=result.gap_mm,
                mean_deviation_mm=result.mean_deviation_mm,
                bridge_count=result.bridge_count,
            )
        self.solve_ready.emit(result)

    def _on_worker_failed(self, msg: str) -> None:
        self.error_occurred.emit(msg)

    def _on_worker_finished(self) -> None:
        self.busy_changed.emit(False)

    def wait_for_worker(self, timeout_ms: int = 2000) -> bool:
        """Cancel and wait for any active background worker thread to finish."""
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            return self._worker.wait(timeout_ms)
        return True

    def save_track(self, path: Path, *, name: str | None = None) -> Path:
        """Save the active ``SolveResult`` as a ModuSlot Track Designer JSON file."""
        if self._solve_result is None or not self._solve_result.success:
            msg = "No fitted track available to save."
            raise RuntimeError(msg)
        track_name = name or (self._image_path.stem if self._image_path else "Imported Track")
        saved = save_track_json(
            self._solve_result,
            path,
            name=track_name,
            source_image=str(self._image_path) if self._image_path else None,
            track_mode=self._track_mode,
            flow_direction=self._flow_direction,
        )
        self.set_dirty(False)
        if self._event_bus is not None:
            self._event_bus.track_saved.emit(str(saved))
        return saved

    def export_handoff_payload(self, *, seed_path: Path | None = None) -> dict[str, Any] | None:
        """Build a Track Designer hand-off payload from the active ``SolveResult``."""
        if self._solve_result is None or not self._solve_result.success:
            return None
        track_name = self._image_path.stem if self._image_path else "Imported Track"
        return build_handoff_payload(
            self._solve_result,
            name=track_name,
            source_image=str(self._image_path) if self._image_path else None,
            seed_path=seed_path,
            track_mode=self._track_mode,
            flow_direction=self._flow_direction,
        )

    def export_bom(self, path: Path, *, fmt: str = "csv") -> Path:
        """Export the active ``SolveResult`` BOM as CSV or JSON."""
        if self._solve_result is None or not self._solve_result.bom:
            msg = "No Bill of Materials available to export."
            raise RuntimeError(msg)
        if fmt.lower() == "json":
            track_name = self._image_path.stem if self._image_path else "Imported Track"
            return export_bom_json(
                self._solve_result.bom,
                path,
                brand_id=self._brand_id,
                system_id=self._system_id,
                track_name=track_name,
            )
        return export_bom_csv(self._solve_result.bom, path)
