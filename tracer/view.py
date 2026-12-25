"""Primary workspace BaseView wiring TracerCanvas, TracerDock, toolbar, and menus."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from moduslot.core import paths
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseView
from moduslot.services.event_bus import EventBus
from moduslot.ui.icons import get_icon_manager
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import QFileDialog, QMessageBox, QVBoxLayout, QWidget

from tracer.canvas import (
    TOOL_BRUSH,
    TOOL_CENTERLINE,
    TOOL_ERASER,
    TOOL_PAN,
    TOOL_PERSPECTIVE,
    TOOL_POWERBASE,
    TOOL_RULER,
    TracerCanvas,
)
from tracer.dock import TracerDock
from tracer.engine import TracerEngine
from tracer.models import ExtractedTrack, PerspectiveQuad, SolveResult


class TracerView(BaseView):
    """Workspace canvas and action coordinator for the Tracer module."""

    def __init__(
        self,
        engine: BaseEngine | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(engine=engine, parent=parent)
        self.setObjectName("TracerView")
        self._event_bus = event_bus
        self._icon_bindings: list[tuple[QAction, str]] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.canvas = TracerCanvas(self)
        layout.addWidget(self.canvas, 1)

        self.dock = TracerDock(self)
        self._build_actions()
        self._wire_signals()
        self.refresh_catalog_selectors()

    def on_activated(self) -> None:
        """Default to the Calibrate panel when opening Tracer with no track already open."""
        super().on_activated()
        if (
            isinstance(self._engine, TracerEngine)
            and self._engine.raw_bgr is None
            and self._engine.solve_result is None
        ):
            self.dock.focus_calibrate_panel()
            QTimer.singleShot(0, self._focus_calibrate_if_empty)

    def _focus_calibrate_if_empty(self) -> None:
        if (
            isinstance(self._engine, TracerEngine)
            and self._engine.raw_bgr is None
            and self._engine.solve_result is None
        ):
            self.dock.focus_calibrate_panel()

    @property
    def tracer_engine(self) -> TracerEngine:
        assert isinstance(self._engine, TracerEngine)
        return self._engine

    def _make_action(
        self,
        text_key: str,
        default_text: str,
        icon_name: str,
        *,
        tooltip_key: str | None = None,
        default_tooltip: str = "",
        checkable: bool = False,
        checked: bool = False,
    ) -> QAction:
        i18n = get_i18n()
        icons = get_icon_manager()
        label = i18n.t(text_key, default=default_text)
        act = QAction(icons.get_icon(icon_name), label, self)
        if tooltip_key is not None:
            act.setToolTip(i18n.t(tooltip_key, default=default_tooltip or default_text))
        if checkable:
            act.setCheckable(True)
            act.setChecked(checked)
        self._icon_bindings.append((act, icon_name))
        return act

    def _refresh_action_icons(self) -> None:
        icons = get_icon_manager()
        for act, icon_name in self._icon_bindings:
            act.setIcon(icons.get_icon(icon_name))

    def _build_actions(self) -> None:
        self.action_open_image = self._make_action(
            "tracer.action.open_image",
            "Open Image...",
            "file_open",
            tooltip_key="tracer.action.open_image_tooltip",
            default_tooltip="Open an overhead slot car track image or diagram",
        )
        self.action_open_image.setShortcut("Ctrl+O")
        self.action_open_image.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_open_image.triggered.connect(self.open_image_dialog)

        self.action_save_track = self._make_action(
            "tracer.action.save_track",
            "Save Track JSON...",
            "file_save",
            tooltip_key="tracer.action.save_track_tooltip",
            default_tooltip="Save the fitted layout as a ModuSlot Track JSON file",
        )
        self.action_save_track.setShortcut("Ctrl+S")
        self.action_save_track.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_save_track.triggered.connect(self.save_track_dialog)

        self.action_undo = self._make_action(
            "tracer.action.undo",
            "Undo Brush",
            "undo",
            tooltip_key="tracer.action.undo_tooltip",
            default_tooltip="Undo the last mask brush or eraser stroke (Ctrl+Z)",
        )
        self.action_undo.setShortcut(QKeySequence.StandardKey.Undo)
        self.action_undo.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_undo.setEnabled(False)
        self.action_undo.triggered.connect(self.undo_brush)
        self.addAction(self.action_undo)

        self.action_redo = self._make_action(
            "tracer.action.redo",
            "Redo Brush",
            "redo",
            tooltip_key="tracer.action.redo_tooltip",
            default_tooltip="Redo the previously undone brush or eraser stroke (Ctrl+Y)",
        )
        self.action_redo.setShortcuts(
            [QKeySequence.StandardKey.Redo, QKeySequence("Ctrl+Y"), QKeySequence("Ctrl+Shift+Z")]
        )
        self.action_redo.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        self.action_redo.setEnabled(False)
        self.action_redo.triggered.connect(self.redo_brush)
        self.addAction(self.action_redo)

        self.action_extract = self._make_action(
            "tracer.action.extract",
            "Extract Track",
            "calibrate_sensors",
            tooltip_key="tracer.action.extract_tooltip",
            default_tooltip="Segment the track surface and extract its centerline",
        )
        self.action_extract.triggered.connect(self.run_extract)

        self.action_fit = self._make_action(
            "tracer.action.fit",
            "Fit Parts",
            "track_designer",
            tooltip_key="tracer.action.fit_tooltip",
            default_tooltip="Fit catalog straights and curves onto the extracted centerline",
        )
        self.action_fit.triggered.connect(self.run_fit)

        self.action_send_designer = self._make_action(
            "tracer.action.send_designer",
            "Send to Track Designer",
            "send",
            tooltip_key="tracer.action.send_designer_tooltip",
            default_tooltip="Open the fitted track layout in Track Designer",
        )
        self.action_send_designer.triggered.connect(self.export_to_track_designer)

        self.action_fit_view = self._make_action(
            "tracer.action.fit_view",
            "Fit View",
            "zoom_fit",
            tooltip_key="tracer.action.fit_view_tooltip",
            default_tooltip="Zoom canvas to fit the entire track image",
        )
        self.action_fit_view.triggered.connect(self.canvas.zoom_to_fit)

        # Mutually exclusive canvas tool group
        self.tool_group = QActionGroup(self)
        self.tool_group.setExclusive(True)

        self.action_tool_pan = self._make_tool_action(
            "tracer.tool.pan",
            "Pan",
            "tool_select",
            TOOL_PAN,
            tooltip_key="tracer.tool.pan_tooltip",
            default_tooltip="Pan and inspect the overhead track image",
            checked=True,
        )
        self.action_tool_perspective = self._make_tool_action(
            "tracer.tool.perspective",
            "Perspective",
            "vector-polygon",
            TOOL_PERSPECTIVE,
            tooltip_key="tracer.tool.perspective_tooltip",
            default_tooltip="Click 4 corners to straighten an angled photo or crop a diagram",
        )
        self.action_tool_ruler = self._make_tool_action(
            "tracer.tool.ruler",
            "Ruler",
            "tool_ruler",
            TOOL_RULER,
            tooltip_key="tracer.tool.ruler_tooltip",
            default_tooltip=(
                "Drag between two known points to calibrate scale "
                "(hold Ctrl to snap to 15° increments; click ruler and press Delete to clear)"
            ),
        )
        self.action_clear_ruler = self._make_action(
            "tracer.action.clear_ruler",
            "Clear Ruler",
            "close",
            tooltip_key="tracer.action.clear_ruler_tooltip",
            default_tooltip="Clear the active reference ruler line from the canvas",
        )
        self.action_clear_ruler.setEnabled(False)
        self.action_clear_ruler.triggered.connect(self.clear_ruler)

        self.action_tool_brush = self._make_tool_action(
            "tracer.tool.brush",
            "Brush",
            "tool_draw",
            TOOL_BRUSH,
            tooltip_key="tracer.tool.brush_tooltip",
            default_tooltip=(
                "Paint missing track surface onto the mask "
                "(Shift+Click for straight line, Shift+Ctrl+Click to snap to 15°)"
            ),
        )
        self.action_tool_eraser = self._make_tool_action(
            "tracer.tool.eraser",
            "Eraser",
            "delete",
            TOOL_ERASER,
            tooltip_key="tracer.tool.eraser_tooltip",
            default_tooltip=(
                "Erase clutter from the mask "
                "(Shift+Click for straight line, Shift+Ctrl+Click to snap to 15°)"
            ),
        )
        self.action_tool_centerline = self._make_tool_action(
            "tracer.tool.centerline",
            "Edit Line",
            "edit-3",
            TOOL_CENTERLINE,
            tooltip_key="tracer.tool.centerline_tooltip",
            default_tooltip=(
                "Drag centerline (Shift+Wheel or [/] adjusts radius, "
                "Right-click pins, click crossing to flip Over/Under)"
            ),
        )
        self.action_tool_powerbase = self._make_tool_action(
            "tracer.tool.powerbase",
            "Powerbase",
            "power_overlay",
            TOOL_POWERBASE,
            tooltip_key="tracer.tool.powerbase_tooltip",
            default_tooltip=(
                "Click track to pin Powerbase; Right-click or press F to flip protrusion side"
            ),
        )

        # Layer visibility toggles
        self.action_toggle_mask = self._make_action(
            "tracer.layer.mask",
            "Mask",
            "filter",
            tooltip_key="tracer.layer.mask_tooltip",
            default_tooltip="Toggle segmentation mask overlay visibility",
            checkable=True,
            checked=True,
        )
        self.action_toggle_mask.toggled.connect(
            lambda checked: self.canvas.set_layer_visibility(mask=checked)
        )

        self.action_toggle_centerline = self._make_action(
            "tracer.layer.centerline",
            "Centerline",
            "view_2d",
            tooltip_key="tracer.layer.centerline_tooltip",
            default_tooltip="Toggle extracted centerline overlay visibility",
            checkable=True,
            checked=True,
        )
        self.action_toggle_centerline.toggled.connect(
            lambda checked: self.canvas.set_layer_visibility(centerline=checked)
        )

        self.action_toggle_fitted = self._make_action(
            "tracer.layer.fitted",
            "Parts",
            "parts_manager",
            tooltip_key="tracer.layer.fitted_tooltip",
            default_tooltip="Toggle fitted catalog track pieces overlay visibility",
            checkable=True,
            checked=True,
        )
        self.action_toggle_fitted.toggled.connect(
            lambda checked: self.canvas.set_layer_visibility(fitted=checked)
        )

        get_icon_manager().icons_updated.connect(self._refresh_action_icons)

    def _make_tool_action(
        self,
        text_key: str,
        default_text: str,
        icon_name: str,
        mode: str,
        *,
        tooltip_key: str,
        default_tooltip: str,
        checked: bool = False,
    ) -> QAction:
        act = self._make_action(
            text_key,
            default_text,
            icon_name,
            tooltip_key=tooltip_key,
            default_tooltip=default_tooltip,
            checkable=True,
            checked=checked,
        )
        act.triggered.connect(lambda _c=False, m=mode: self.canvas.set_tool_mode(m))
        self.tool_group.addAction(act)
        return act

    def _wire_signals(self) -> None:
        eng = self._engine
        if isinstance(eng, TracerEngine):
            eng.extraction_ready.connect(self._on_extraction_ready)
            eng.solve_ready.connect(self._on_solve_ready)
            eng.busy_changed.connect(self.dock.set_busy)
            eng.error_occurred.connect(self._on_engine_error)
            eng.undo_state_changed.connect(self._on_undo_state_changed)

        self.dock.brand_changed.connect(self._on_brand_changed)
        self.dock.system_changed.connect(self._on_system_changed)
        self.dock.opacity_changed.connect(lambda val: self.canvas.set_image_opacity(val / 100.0))
        self.dock.segmentation_changed.connect(self._on_segmentation_changed)
        self.dock.calibration_changed.connect(self._on_calibration_changed)
        self.dock.extract_requested.connect(self.run_extract)
        self.dock.clear_perspective_requested.connect(self._on_clear_perspective)
        self.dock.clear_touchup_requested.connect(self._on_clear_touchup)
        self.dock.brush_radius_changed.connect(self.canvas.set_brush_radius)
        self.dock.soft_radius_changed.connect(self.canvas.set_soft_drag_radius)
        self.dock.straighten_pins_requested.connect(self.canvas.straighten_between_pins)
        self.dock.smooth_line_requested.connect(self.canvas.smooth_centerline)
        self.dock.clear_pins_requested.connect(self.canvas.clear_pins)
        self.dock.flip_powerbase_requested.connect(self._on_powerbase_flip_requested)
        self.dock.reset_powerbase_requested.connect(self._on_reset_powerbase)
        self.dock.fit_requested.connect(self._on_fit_requested)
        self.dock.track_mode_changed.connect(self._on_track_mode_changed)
        self.dock.flow_direction_changed.connect(self._on_flow_direction_changed)
        self.dock.send_to_designer_requested.connect(self.export_to_track_designer)
        self.dock.save_track_requested.connect(self.save_track_dialog)
        self.dock.export_bom_csv_requested.connect(lambda: self.export_bom_dialog("csv"))
        self.dock.export_bom_json_requested.connect(lambda: self.export_bom_dialog("json"))

        self.canvas.perspective_quad_changed.connect(self._on_perspective_quad_changed)
        self.canvas.ruler_measured.connect(self._on_ruler_measured)
        self.canvas.ruler_cleared.connect(self._on_ruler_cleared)
        self.canvas.brush_stroke_started.connect(self._on_brush_stroke_started)
        self.canvas.brush_applied.connect(self._on_brush_applied)
        self.canvas.brush_line_applied.connect(self._on_brush_line_applied)
        self.canvas.centerline_stroke_started.connect(self._on_centerline_stroke_started)
        self.canvas.centerline_edited.connect(self._on_centerline_edited)
        self.canvas.crossing_flip_requested.connect(self._on_crossing_flip_requested)
        self.canvas.powerbase_placed.connect(self._on_powerbase_placed)
        self.canvas.powerbase_flip_requested.connect(self._on_powerbase_flip_requested)
        self.canvas.brush_radius_changed.connect(self.dock.set_brush_size)
        self.canvas.soft_radius_changed.connect(self._sync_soft_radius_spin)

    def refresh_catalog_selectors(self) -> None:
        """Populate brand and track-system dropdowns from ``TracerEngine.catalog``."""
        if not isinstance(self._engine, TracerEngine):
            return
        brands = self._engine.catalog.get_brands()
        self.dock.populate_brands(brands, self._engine.brand_id)
        systems = self._engine.catalog.get_systems(self._engine.brand_id)
        self.dock.populate_systems(systems, self._engine.system_id)
        self.canvas.set_min_curve_radius_mm(self._engine.get_min_curve_radius_mm())
        self.canvas.set_powerbase_protrusion_side(self._engine.get_powerbase_protrusion_side())

    def get_toolbar_actions(self) -> list[QAction]:
        """Return ordered actions for the shell's top button bar."""
        sep1 = QAction(self)
        sep1.setSeparator(True)
        sep2 = QAction(self)
        sep2.setSeparator(True)
        sep3 = QAction(self)
        sep3.setSeparator(True)
        return [
            self.action_open_image,
            sep1,
            self.action_tool_pan,
            self.action_tool_perspective,
            self.action_tool_ruler,
            self.action_clear_ruler,
            self.action_tool_brush,
            self.action_tool_eraser,
            self.action_tool_centerline,
            self.action_tool_powerbase,
            sep2,
            self.action_toggle_mask,
            self.action_toggle_centerline,
            self.action_toggle_fitted,
            self.action_fit_view,
            sep3,
            self.action_extract,
            self.action_fit,
            self.action_send_designer,
        ]

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Return contextual ``File``, ``Edit``, and ``Tools`` menu actions."""
        i18n = get_i18n()
        return {
            i18n.t("tracer.menu.file", default="File"): [
                self.action_open_image,
                self.action_save_track,
            ],
            i18n.t("tracer.menu.edit", default="Edit"): [
                self.action_undo,
                self.action_redo,
                self.action_clear_ruler,
            ],
            i18n.t("tracer.menu.tools", default="Tools"): [
                self.action_extract,
                self.action_fit,
                self.action_send_designer,
            ],
        }

    # ------------------------------------------------------------------
    # User Actions & Slots
    # ------------------------------------------------------------------

    def load_image_file(self, path: Path) -> bool:
        """Load an overhead track image file into engine and canvas."""
        if not isinstance(self._engine, TracerEngine):
            return False
        i18n = get_i18n()
        try:
            self._engine.load_image(path)
        except Exception as exc:
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.toast.load_failed",
                    default="Could not load image: {error}",
                    error=str(exc),
                ),
                "error",
            )
            return False
        if self._engine.raw_bgr is not None:
            self.canvas.set_background_image(self._engine.raw_bgr)
        self._engine.clear_ruler()
        self.action_clear_ruler.setEnabled(False)
        self.dock.lbl_extract_info.setText(
            i18n.t(
                "tracer.dock.loaded_image",
                default="Loaded: {name}. Click Extract Track.",
                name=path.name,
            )
        )
        return True

    def open_image_dialog(self) -> bool:
        """Prompt the user to pick a track image file."""
        i18n = get_i18n()
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            i18n.t("tracer.dialog.open_image_title", default="Open Overhead Track Image"),
            "",
            i18n.t(
                "tracer.dialog.open_image_filter",
                default="Images (*.png *.jpg *.jpeg *.bmp *.webp);;All Files (*)",
            ),
        )
        if not file_path:
            return False
        return self.load_image_file(Path(file_path))

    def run_extract(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.start_extract_async()

    def run_fit(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_max_gap_mm(float(self.dock.gap_spin.value()))
            self._engine.set_beam_width(int(self.dock.beam_spin.value()))
            self._engine.start_solve_async()

    def _on_fit_requested(self, gap_mm: float, beam_width: int) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_max_gap_mm(gap_mm)
            self._engine.set_beam_width(beam_width)
            self._engine.start_solve_async()

    def _on_track_mode_changed(self, track_mode: str) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_track_mode(track_mode)

    def _on_flow_direction_changed(self, flow_direction: str) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_flow_direction(flow_direction)

    def _on_brand_changed(self, brand_id: str) -> None:
        if not isinstance(self._engine, TracerEngine):
            return
        systems = self._engine.catalog.get_systems(brand_id)
        next_sys = str(systems[0]["system_id"]) if systems else self._engine.system_id
        self._engine.set_track_system(brand_id, next_sys)
        self.dock.populate_systems(systems, next_sys)

    def _on_system_changed(self, system_id: str) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_track_system(self._engine.brand_id, system_id)
            self.canvas.set_min_curve_radius_mm(self._engine.get_min_curve_radius_mm())
            self.canvas.set_powerbase_protrusion_side(self._engine.get_powerbase_protrusion_side())

    def _on_segmentation_changed(self, mode: str, offset: int, morph_k: int) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.segmentation.mode = mode
            self._engine.segmentation.threshold_offset = offset
            self._engine.segmentation.morph_kernel_px = morph_k

    def _on_calibration_changed(self, mode: str, ruler_length_mm: float) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.calibration.mode = mode
            self._engine.calibration.ruler_length_mm = ruler_length_mm
            self.canvas.set_ruler_display_label(self.dock.format_ruler_length_text())
            if self._engine.update_ruler_scale() and self._engine.extracted is not None:
                self.dock.update_extraction_summary(self._engine.extracted)

    def _on_perspective_quad_changed(self, quad: PerspectiveQuad) -> None:
        if isinstance(self._engine, TracerEngine):
            i18n = get_i18n()
            self._engine.set_perspective_quad(quad)
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.toast.perspective_set",
                    default="Perspective quad set. Click Extract Track to warp and segment.",
                ),
                "info",
            )

    def _on_clear_perspective(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.set_perspective_quad(None)
            if self._engine.raw_bgr is not None:
                self.canvas.set_background_image(self._engine.raw_bgr)

    def _on_clear_touchup(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.clear_touchup_masks()
            if self._engine.extracted is not None:
                self.canvas.set_display_mask(self._engine.extracted.mask)

    def _on_brush_stroke_started(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.push_brush_undo_snapshot(self.canvas._display_mask)

    def _on_centerline_stroke_started(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.push_centerline_undo_snapshot(self.canvas._display_mask)

    def _on_undo_state_changed(self, can_undo: bool, can_redo: bool) -> None:
        self.action_undo.setEnabled(bool(can_undo))
        self.action_redo.setEnabled(bool(can_redo))

    def undo_brush(self) -> None:
        """Undo the last brush or centerline edit and refresh canvas overlays."""
        if isinstance(self._engine, TracerEngine):
            restored = self._engine.undo_brush(self.canvas._display_mask)
            if restored is not None:
                self.canvas.set_display_mask(restored)
            if self._engine.extracted is not None:
                self.canvas.set_centerline_pts(self._engine.extracted.centerline_px)

    def redo_brush(self) -> None:
        """Redo the last undone brush or centerline edit and refresh canvas overlays."""
        if isinstance(self._engine, TracerEngine):
            restored = self._engine.redo_brush(self.canvas._display_mask)
            if restored is not None:
                self.canvas.set_display_mask(restored)
            if self._engine.extracted is not None:
                self.canvas.set_centerline_pts(self._engine.extracted.centerline_px)

    def _sync_soft_radius_spin(self, radius: int) -> None:
        self.dock.soft_radius_spin.blockSignals(True)
        self.dock.soft_radius_spin.setValue(radius)
        self.dock.soft_radius_spin.blockSignals(False)

    def _on_crossing_flip_requested(self, crossing_idx: int) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.toggle_crossing_flip(crossing_idx)
            self.canvas.set_flipped_crossings(self._engine.flipped_crossings)
            if self.dock.chk_auto_fit.isChecked():
                self.run_fit()

    def _on_powerbase_placed(self, x_px: float, y_px: float) -> None:
        if isinstance(self._engine, TracerEngine):
            i18n = get_i18n()
            self._engine.set_manual_powerbase_px(x_px, y_px)
            self.canvas.set_powerbase_marker(
                (x_px, y_px),
                locked=True,
                flipped=self._engine.powerbase_flipped,
            )
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.dock.pb_locked",
                    default="Powerbase locked at ({x:.0f}, {y:.0f})",
                    x=x_px,
                    y=y_px,
                ),
                "info",
            )
            if self.dock.chk_auto_fit.isChecked():
                self.run_fit()

    def _on_powerbase_flip_requested(self) -> None:
        if isinstance(self._engine, TracerEngine):
            i18n = get_i18n()
            flipped = self._engine.toggle_powerbase_flip()
            pos = self._engine.manual_powerbase_px or (
                self._engine.extracted.powerbase_pos_px
                if self._engine.extracted is not None
                else None
            )
            self.canvas.set_powerbase_marker(
                pos,
                locked=self._engine.manual_powerbase_px is not None,
                flipped=flipped,
            )
            side = (
                i18n.t("tracer.dock.pb_side_flipped", default="flipped side")
                if flipped
                else i18n.t("tracer.dock.pb_side_default", default="default side")
            )
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.dock.pb_flipped",
                    default="Powerbase protrusion flipped ({side}).",
                    side=side,
                ),
                "info",
            )
            if self.dock.chk_auto_fit.isChecked():
                self.run_fit()

    def _on_reset_powerbase(self) -> None:
        if isinstance(self._engine, TracerEngine):
            i18n = get_i18n()
            self._engine.clear_manual_powerbase()
            auto_pos = (
                self._engine.extracted.powerbase_pos_px
                if self._engine.extracted is not None
                else None
            )
            self.canvas.set_powerbase_marker(auto_pos, locked=False, flipped=False)
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t("tracer.dock.pb_auto", default="Powerbase unlocked (auto-detect)."),
                "info",
            )

    def _on_ruler_measured(self, x0: float, y0: float, x1: float, y1: float) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.calibration.mode = "ruler"
            self._engine.calibration.ruler_p1 = (x0, y0)
            self._engine.calibration.ruler_p2 = (x1, y1)
            idx = self.dock.cal_mode_combo.findData("ruler")
            if idx >= 0:
                self.dock.cal_mode_combo.setCurrentIndex(idx)
            self.dock.set_ruler_length_visible(True)
            self.action_clear_ruler.setEnabled(True)
            self.canvas.set_ruler_display_label(self.dock.format_ruler_length_text())
            if self._engine.update_ruler_scale() and self._engine.extracted is not None:
                self.dock.update_extraction_summary(self._engine.extracted)

    def clear_ruler(self) -> None:
        """Clear the active reference ruler from both the canvas and engine calibration."""
        self.canvas.clear_ruler()
        self._on_ruler_cleared()

    def _on_ruler_cleared(self) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.clear_ruler()
        self.action_clear_ruler.setEnabled(False)

    def _on_brush_applied(self, x: float, y: float, radius: int, erase: bool) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.apply_brush_stroke(x, y, radius, erase=erase)

    def _on_brush_line_applied(
        self,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        radius: int,
        erase: bool,
    ) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.apply_brush_line(x0, y0, x1, y1, radius, erase=erase)

    def _on_centerline_edited(self, points_px: list[tuple[float, float]]) -> None:
        if isinstance(self._engine, TracerEngine):
            self._engine.update_centerline_px(points_px)
            if self.dock.chk_auto_fit.isChecked():
                self.run_fit()

    def _on_extraction_ready(self, extracted: ExtractedTrack) -> None:
        if isinstance(self._engine, TracerEngine):
            self.canvas.set_min_curve_radius_mm(self._engine.get_min_curve_radius_mm())
            self.canvas.set_flipped_crossings(self._engine.flipped_crossings)
            self.canvas.set_powerbase_marker(
                extracted.powerbase_pos_px,
                locked=self._engine.manual_powerbase_px is not None,
                flipped=self._engine.powerbase_flipped,
            )
        self.canvas.display_extracted(extracted)
        self.dock.update_extraction_summary(extracted)

    def _on_solve_ready(self, result: SolveResult) -> None:
        self.canvas.display_solve_result(result)
        self.dock.update_solve_result(result)
        if result.success:
            self.dock.focus_fit_panel()

    def _on_engine_error(self, message: str) -> None:
        i18n = get_i18n()
        self._emit_toast(
            i18n.t("tracer.toast.title", default="Tracer"),
            message,
            "warning",
        )

    # ------------------------------------------------------------------
    # Export & Track Designer Hand-Off
    # ------------------------------------------------------------------

    def export_to_track_designer(self) -> dict[str, Any] | None:
        """Serialize fitted layout and emit ``EventBus.module_switch_requested``."""
        if not isinstance(self._engine, TracerEngine):
            return None
        i18n = get_i18n()
        payload = self._engine.export_handoff_payload()
        if payload is None:
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.toast.fit_before_designer",
                    default="Fit catalog parts before sending to Track Designer.",
                ),
                "warning",
            )
            return None
        if self._event_bus is not None:
            self._event_bus.module_switch_requested.emit("track_designer", payload)
        self._engine.set_dirty(False)
        return payload

    def save_track_dialog(self) -> bool:
        """Save the fitted track layout to ``~/.moduslot/documents/tracks/`` or chosen path."""
        i18n = get_i18n()
        if not isinstance(self._engine, TracerEngine) or self._engine.solve_result is None:
            self._emit_toast(
                i18n.t("tracer.toast.title", default="Tracer"),
                i18n.t(
                    "tracer.toast.fit_before_save",
                    default="Fit parts before saving a track.",
                ),
                "warning",
            )
            return False
        default_dir = paths.get_tracks_dir()
        default_dir.mkdir(parents=True, exist_ok=True)
        stem = self._engine.image_path.stem if self._engine.image_path else "imported_track"
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            i18n.t("tracer.dialog.save_track_title", default="Save ModuSlot Track JSON"),
            str(default_dir / f"{stem}.json"),
            i18n.t("tracer.dialog.save_track_filter", default="ModuSlot Track (*.json)"),
        )
        if not file_path:
            return False
        self._engine.save_track(Path(file_path))
        self._emit_toast(
            i18n.t("tracer.toast.title", default="Tracer"),
            i18n.t(
                "tracer.toast.saved_track",
                default="Saved track to {name}",
                name=Path(file_path).name,
            ),
            "success",
        )
        return True

    def export_bom_dialog(self, fmt: str = "csv") -> bool:
        """Prompt user to export the itemized Bill of Materials as CSV or JSON."""
        if not isinstance(self._engine, TracerEngine) or self._engine.solve_result is None:
            return False
        i18n = get_i18n()
        ext = "json" if fmt.lower() == "json" else "csv"
        filt = (
            i18n.t("tracer.dialog.export_bom_json_filter", default="JSON (*.json)")
            if ext == "json"
            else i18n.t("tracer.dialog.export_bom_csv_filter", default="CSV (*.csv)")
        )
        default_dir = paths.get_exports_dir()
        default_dir.mkdir(parents=True, exist_ok=True)
        stem = self._engine.image_path.stem if self._engine.image_path else "imported_bom"
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            i18n.t(
                "tracer.dialog.export_bom_title",
                default="Export Bill of Materials ({ext})",
                ext=ext.upper(),
            ),
            str(default_dir / f"{stem}_bom.{ext}"),
            filt,
        )
        if not file_path:
            return False
        self._engine.export_bom(Path(file_path), fmt=ext)
        self._emit_toast(
            i18n.t("tracer.toast.title", default="Tracer"),
            i18n.t(
                "tracer.toast.exported_bom",
                default="Exported BOM to {name}",
                name=Path(file_path).name,
            ),
            "success",
        )
        return True

    def _emit_toast(self, title: str, message: str, level: str) -> None:
        if self._event_bus is not None:
            self._event_bus.toast_requested.emit(title, message, level)

    # ------------------------------------------------------------------
    # Dirty State & Safe Shutdown
    # ------------------------------------------------------------------

    def is_dirty(self) -> bool:
        if isinstance(self._engine, TracerEngine):
            return self._engine.is_dirty
        return False

    def prompt_save_dialog(self) -> bool:
        """Prompt to save, discard, or cancel when unsaved fitted edits exist."""
        if not self.is_dirty():
            return True
        i18n = get_i18n()
        reply = QMessageBox.question(
            self,
            i18n.t("tracer.dialog.unsaved_title", default="Unsaved Track Import"),
            i18n.t(
                "tracer.dialog.unsaved_message",
                default="You have unsaved imported track changes. Save before closing?",
            ),
            (
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel
            ),
            QMessageBox.StandardButton.Save,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return False
        if reply == QMessageBox.StandardButton.Save:
            return self.save_track_dialog()
        if isinstance(self._engine, TracerEngine):
            self._engine.set_dirty(False)
        return True
