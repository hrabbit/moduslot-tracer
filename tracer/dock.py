"""Independent dockable panel widgets for the Tracer module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import shiboken6
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import DockPanelSpec
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from tracer.models import (
    CAL_MODE_AUTO_WIDTH,
    CAL_MODE_RULER,
    DEFAULT_BEAM_WIDTH,
    DEFAULT_MAX_GAP_MM,
    FLOW_DIRECTION_FORWARD,
    FLOW_DIRECTION_REVERSE,
    SEG_MODE_ADAPTIVE,
    SEG_MODE_AUTO_BG,
    SEG_MODE_DARK_TRACK,
    SEG_MODE_LIGHT_TRACK,
    SEG_MODE_ROADBED_GRAY,
    TRACK_MODE_ANALOG,
    TRACK_MODE_DIGITAL,
    BomEntry,
    ExtractedTrack,
    SolveResult,
)

_SEG_LABELS: tuple[tuple[str, str, str], ...] = (
    (SEG_MODE_AUTO_BG, "tracer.seg.auto_bg", "Auto Background (Lab)"),
    (SEG_MODE_ROADBED_GRAY, "tracer.seg.roadbed_gray", "Roadbed Gray (Photo / Turf)"),
    (SEG_MODE_DARK_TRACK, "tracer.seg.dark_track", "Dark Track on Light"),
    (SEG_MODE_LIGHT_TRACK, "tracer.seg.light_track", "Light Track on Dark"),
    (SEG_MODE_ADAPTIVE, "tracer.seg.adaptive", "Adaptive Lighting"),
)


class TracerDock(QObject):
    """Coordinator for Tracer's independent dockable panels (never wrapped in ``QDockWidget``)."""

    brand_changed = Signal(str)
    system_changed = Signal(str)
    opacity_changed = Signal(int)
    segmentation_changed = Signal(str, int, int)
    calibration_changed = Signal(str, float)
    extract_requested = Signal()
    clear_perspective_requested = Signal()
    clear_touchup_requested = Signal()
    brush_radius_changed = Signal(int)
    soft_radius_changed = Signal(int)
    straighten_pins_requested = Signal()
    smooth_line_requested = Signal()
    clear_pins_requested = Signal()
    flip_powerbase_requested = Signal()
    reset_powerbase_requested = Signal()
    fit_requested = Signal(float, int)
    track_mode_changed = Signal(str)
    flow_direction_changed = Signal(str)
    send_to_designer_requested = Signal()
    save_track_requested = Signal()
    export_bom_csv_requested = Signal()
    export_bom_json_requested = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TracerDock")

        self.calibrate_panel = self._build_calibrate_panel()
        self.fit_panel = self._build_fit_panel()
        self.bom_panel = self._build_bom_panel()

    def get_dock_panels(self) -> list[DockPanelSpec]:
        """Return independent ``DockPanelSpec`` entries for ModuSlot's multi-dock shell."""
        i18n = get_i18n()
        specs: list[DockPanelSpec] = []
        if shiboken6.isValid(self.calibrate_panel):
            specs.append(
                DockPanelSpec(
                    panel_id="calibrate",
                    title=i18n.t("tracer.tab.calibrate", default="1. Calibrate"),
                    widget=self.calibrate_panel,
                    area=Qt.DockWidgetArea.RightDockWidgetArea,
                )
            )
        if shiboken6.isValid(self.fit_panel):
            specs.append(
                DockPanelSpec(
                    panel_id="fit_export",
                    title=i18n.t("tracer.tab.fit", default="2. Fit & Export"),
                    widget=self.fit_panel,
                    area=Qt.DockWidgetArea.RightDockWidgetArea,
                    tabify_with="calibrate",
                )
            )
        if shiboken6.isValid(self.bom_panel):
            specs.append(
                DockPanelSpec(
                    panel_id="bom",
                    title=i18n.t("tracer.tab.bom", default="3. BOM"),
                    widget=self.bom_panel,
                    area=Qt.DockWidgetArea.RightDockWidgetArea,
                    tabify_with="calibrate",
                )
            )
        return specs

    def focus_calibrate_panel(self) -> None:
        """Raise the Calibrate dock panel when mounted inside a tabified ``QDockWidget``."""
        if not shiboken6.isValid(self.calibrate_panel):
            return
        parent = self.calibrate_panel.parentWidget()
        if parent is not None and shiboken6.isValid(parent):
            parent.raise_()

    def focus_fit_panel(self) -> None:
        """Raise the Fit & Export dock panel when mounted inside a tabified ``QDockWidget``."""
        if not shiboken6.isValid(self.fit_panel):
            return
        parent = self.fit_panel.parentWidget()
        if parent is not None and shiboken6.isValid(parent):
            parent.raise_()

    # ------------------------------------------------------------------
    # Panel 1: Image & Calibrate
    # ------------------------------------------------------------------

    def _build_calibrate_panel(self) -> QWidget:
        i18n = get_i18n()
        tab = QWidget()
        tab.setObjectName("TracerCalibratePanel")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        form = QFormLayout()

        self.brand_combo = QComboBox(tab)
        self.brand_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.brand",
                default=(
                    "Choose the slot car brand whose catalog parts will be fitted onto the track."
                ),
            )
        )
        self.brand_combo.currentIndexChanged.connect(self._on_brand_index_changed)
        form.addRow(i18n.t("tracer.dock.brand", default="Brand:"), self.brand_combo)

        self.system_combo = QComboBox(tab)
        self.system_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.system",
                default=(
                    "Choose the Track System standard (scale, nominal roadbed width, "
                    "and available straights, curves, and powerbases)."
                ),
            )
        )
        self.system_combo.currentIndexChanged.connect(self._on_system_index_changed)
        form.addRow(i18n.t("tracer.dock.system", default="Track System:"), self.system_combo)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, tab)
        self.opacity_slider.setRange(10, 100)
        self.opacity_slider.setValue(75)
        self.opacity_slider.setToolTip(
            i18n.t(
                "tracer.tooltip.opacity",
                default=(
                    "Adjust the transparency of the overhead track image so you can "
                    "inspect the mask, centerline, and fitted parts."
                ),
            )
        )
        self.opacity_slider.valueChanged.connect(self.opacity_changed.emit)
        form.addRow(i18n.t("tracer.dock.opacity", default="Image Opacity:"), self.opacity_slider)

        self.seg_mode_combo = QComboBox(tab)
        for key, i18n_key, default_label in _SEG_LABELS:
            self.seg_mode_combo.addItem(i18n.t(i18n_key, default=default_label), key)
        self.seg_mode_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.segmentation",
                default=(
                    "Choose how the track surface is separated from the background: "
                    "Auto Background for diagrams, Roadbed Gray for real floor/turf photos, "
                    "or Dark/Light/Adaptive for monochrome or shadowed photos."
                ),
            )
        )
        self.seg_mode_combo.currentIndexChanged.connect(self._emit_segmentation)
        form.addRow(
            i18n.t("tracer.dock.segmentation", default="Segmentation:"),
            self.seg_mode_combo,
        )

        self.threshold_spin = QSpinBox(tab)
        self.threshold_spin.setRange(-80, 80)
        self.threshold_spin.setValue(0)
        self.threshold_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.threshold",
                default=(
                    "Fine-tune segmentation sensitivity. Positive values include more "
                    "pixels in the track mask; negative values tighten the mask."
                ),
            )
        )
        self.threshold_spin.valueChanged.connect(self._emit_segmentation)
        form.addRow(
            i18n.t("tracer.dock.threshold", default="Threshold Offset:"),
            self.threshold_spin,
        )

        self.morph_spin = QSpinBox(tab)
        self.morph_spin.setRange(3, 21)
        self.morph_spin.setSingleStep(2)
        self.morph_spin.setValue(5)
        self.morph_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.morph",
                default=(
                    "Morphological cleanup kernel size (px). Larger values close wider "
                    "slot-rail gaps and remove larger background specks."
                ),
            )
        )
        self.morph_spin.valueChanged.connect(self._emit_segmentation)
        form.addRow(
            i18n.t("tracer.dock.cleanup_kernel", default="Cleanup Kernel:"),
            self.morph_spin,
        )

        self.cal_mode_combo = QComboBox(tab)
        self.cal_mode_combo.addItem(
            i18n.t("tracer.cal.auto_width", default="Auto Track Width"),
            CAL_MODE_AUTO_WIDTH,
        )
        self.cal_mode_combo.addItem(
            i18n.t("tracer.cal.ruler", default="Reference Ruler"),
            CAL_MODE_RULER,
        )
        self.cal_mode_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.calibration",
                default=(
                    "Choose how pixels convert to millimeters: Auto Track Width matches "
                    "the system roadbed width; Reference Ruler uses a line drawn on the image."
                ),
            )
        )
        self.cal_mode_combo.currentIndexChanged.connect(self._emit_calibration)
        form.addRow(
            i18n.t("tracer.dock.calibration", default="Calibration:"),
            self.cal_mode_combo,
        )

        self.ruler_row_widget = QWidget(tab)
        ruler_row = QHBoxLayout(self.ruler_row_widget)
        ruler_row.setContentsMargins(0, 0, 0, 0)
        self.ruler_len_spin = QDoubleSpinBox(self.ruler_row_widget)
        self.ruler_len_spin.setRange(10.0, 50000.0)
        self.ruler_len_spin.setValue(1000.0)
        self.ruler_len_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.ruler_length",
                default=(
                    "Enter the known real-world distance between the two endpoints "
                    "of your Reference Ruler line."
                ),
            )
        )
        self.ruler_len_spin.valueChanged.connect(self._emit_calibration)
        self.ruler_unit_combo = QComboBox(self.ruler_row_widget)
        self.ruler_unit_combo.addItem(i18n.t("tracer.unit.mm", default="mm"), 1.0)
        self.ruler_unit_combo.addItem(i18n.t("tracer.unit.cm", default="cm"), 10.0)
        self.ruler_unit_combo.addItem(i18n.t("tracer.unit.in", default="in"), 25.4)
        self.ruler_unit_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.ruler_unit",
                default="Select the measurement unit (mm, cm, or in) for the Reference Ruler.",
            )
        )
        self.ruler_unit_combo.currentIndexChanged.connect(self._emit_calibration)
        ruler_row.addWidget(self.ruler_len_spin, 1)
        ruler_row.addWidget(self.ruler_unit_combo)
        self.lbl_ruler_length = QLabel(
            i18n.t("tracer.dock.ruler_length", default="Ruler Length:"),
            tab,
        )
        form.addRow(self.lbl_ruler_length, self.ruler_row_widget)
        self.set_ruler_length_visible(False)

        layout.addLayout(form)

        self.lbl_extract_info = QLabel(
            i18n.t("tracer.dock.prompt_load", default="Load an overhead track image to begin."),
            tab,
        )
        self.lbl_extract_info.setWordWrap(True)
        self.lbl_extract_info.setProperty("role", "muted")
        layout.addWidget(self.lbl_extract_info)

        self.btn_extract = QPushButton(
            i18n.t("tracer.dock.btn_extract", default="Extract Track"),
            tab,
        )
        self.btn_extract.setObjectName("btn_extract_track")
        self.btn_extract.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_extract",
                default=(
                    "Segment the track, calibrate scale, trace the centerline, and detect "
                    "bridge crossings and powerbase position."
                ),
            )
        )
        self.btn_extract.clicked.connect(self.extract_requested.emit)
        layout.addWidget(self.btn_extract)

        reset_row = QHBoxLayout()
        self.btn_clear_quad = QPushButton(
            i18n.t("tracer.dock.btn_reset_perspective", default="Reset Perspective"),
            tab,
        )
        self.btn_clear_quad.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_clear_quad",
                default="Remove the 4-corner perspective warp/crop and restore the original image.",
            )
        )
        self.btn_clear_quad.clicked.connect(self.clear_perspective_requested.emit)
        self.btn_clear_mask = QPushButton(
            i18n.t("tracer.dock.btn_clear_brush", default="Clear Brush"),
            tab,
        )
        self.btn_clear_mask.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_clear_mask",
                default="Erase all manual Mask Brush and Eraser touch-ups and reset undo history.",
            )
        )
        self.btn_clear_mask.clicked.connect(self.clear_touchup_requested.emit)
        reset_row.addWidget(self.btn_clear_quad)
        reset_row.addWidget(self.btn_clear_mask)
        layout.addLayout(reset_row)

        # Centerline sculpting, brush size & powerbase controls
        line_form = QFormLayout()
        brush_row = QHBoxLayout()
        self.brush_size_slider = QSlider(Qt.Orientation.Horizontal, tab)
        self.brush_size_slider.setRange(2, 80)
        self.brush_size_slider.setValue(12)
        self.brush_size_slider.setToolTip(
            i18n.t(
                "tracer.tooltip.brush_size",
                default=(
                    "Adjust the radius (2–80 px) for the Mask Brush and Mask Eraser tools. "
                    "Also adjustable with [ / ] or Shift + Mouse Wheel."
                ),
            )
        )
        self.lbl_brush_size = QLabel(
            f"12 {i18n.t('tracer.unit.px', default='px')}",
            tab,
        )
        self.brush_size_slider.valueChanged.connect(self._on_brush_size_changed)
        brush_row.addWidget(self.brush_size_slider, 1)
        brush_row.addWidget(self.lbl_brush_size)
        line_form.addRow(
            i18n.t("tracer.dock.brush_size", default="Brush Size:"),
            brush_row,
        )

        self.soft_radius_spin = QSpinBox(tab)
        self.soft_radius_spin.setRange(2, 40)
        self.soft_radius_spin.setValue(12)
        self.soft_radius_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.soft_radius",
                default=(
                    "Set how many neighboring centerline points move together when dragging "
                    "in Edit Line mode (also [ / ] or Shift + Mouse Wheel)."
                ),
            )
        )
        self.soft_radius_spin.valueChanged.connect(self.soft_radius_changed.emit)
        line_form.addRow(
            i18n.t("tracer.dock.soft_radius", default="Line Drag Radius:"),
            self.soft_radius_spin,
        )
        layout.addLayout(line_form)

        line_row1 = QHBoxLayout()
        self.btn_straighten_pins = QPushButton(
            i18n.t("tracer.dock.btn_straighten_pins", default="Straighten Pins"),
            tab,
        )
        self.btn_straighten_pins.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_straighten_pins",
                default=(
                    "Snap the centerline segment between the last two right-click pinned "
                    "anchors into a dead-straight line."
                ),
            )
        )
        self.btn_straighten_pins.clicked.connect(self.straighten_pins_requested.emit)
        self.btn_smooth_line = QPushButton(
            i18n.t("tracer.dock.btn_smooth_line", default="Smooth Line"),
            tab,
        )
        self.btn_smooth_line.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_smooth_line",
                default=(
                    "Apply a gentle smoothing pass along the centerline while keeping all "
                    "pinned anchors locked in place."
                ),
            )
        )
        self.btn_smooth_line.clicked.connect(self.smooth_line_requested.emit)
        line_row1.addWidget(self.btn_straighten_pins)
        line_row1.addWidget(self.btn_smooth_line)
        layout.addLayout(line_row1)

        line_row2 = QHBoxLayout()
        self.btn_clear_pins = QPushButton(
            i18n.t("tracer.dock.btn_clear_pins", default="Clear Pins"),
            tab,
        )
        self.btn_clear_pins.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_clear_pins",
                default="Remove all yellow diamond pin anchors from the centerline.",
            )
        )
        self.btn_clear_pins.clicked.connect(self.clear_pins_requested.emit)
        self.btn_flip_powerbase = QPushButton(
            i18n.t("tracer.dock.btn_flip_powerbase", default="Flip Powerbase (F)"),
            tab,
        )
        self.btn_flip_powerbase.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_flip_powerbase",
                default=(
                    "Mirror the Powerbase piece so its protruding control box faces the "
                    "opposite side of the track (also Right-click or F in Powerbase mode)."
                ),
            )
        )
        self.btn_flip_powerbase.clicked.connect(self.flip_powerbase_requested.emit)
        line_row2.addWidget(self.btn_clear_pins)
        line_row2.addWidget(self.btn_flip_powerbase)
        layout.addLayout(line_row2)

        self.btn_auto_powerbase = QPushButton(
            i18n.t("tracer.dock.btn_auto_powerbase", default="Auto Powerbase"),
            tab,
        )
        self.btn_auto_powerbase.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_auto_powerbase",
                default=(
                    "Unlock a manually pinned Powerbase location and return to automatic "
                    "protrusion detection."
                ),
            )
        )
        self.btn_auto_powerbase.clicked.connect(self.reset_powerbase_requested.emit)
        layout.addWidget(self.btn_auto_powerbase)

        self.chk_auto_fit = QCheckBox(
            i18n.t("tracer.dock.chk_auto_fit", default="Auto-Fit on Release"),
            tab,
        )
        self.chk_auto_fit.setChecked(False)
        self.chk_auto_fit.setToolTip(
            i18n.t(
                "tracer.tooltip.chk_auto_fit",
                default=(
                    "Automatically re-run catalog part fitting whenever you finish dragging "
                    "the centerline, flipping a crossing, or moving/flipping the Powerbase."
                ),
            )
        )
        layout.addWidget(self.chk_auto_fit)

        layout.addStretch(1)
        return tab

    # ------------------------------------------------------------------
    # Panel 2: Fit & Export
    # ------------------------------------------------------------------

    def _build_fit_panel(self) -> QWidget:
        i18n = get_i18n()
        tab = QWidget()
        tab.setObjectName("TracerFitPanel")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        form = QFormLayout()

        self.gap_spin = QDoubleSpinBox(tab)
        self.gap_spin.setRange(1.0, 100.0)
        self.gap_spin.setSuffix(f" {i18n.t('tracer.unit.mm', default='mm')}")
        self.gap_spin.setValue(DEFAULT_MAX_GAP_MM)
        self.gap_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.max_gap",
                default=(
                    "Maximum endpoint gap (mm) allowed for the fitted circuit to be "
                    "considered a closed loop."
                ),
            )
        )
        form.addRow(i18n.t("tracer.dock.max_gap", default="Max Closure Gap:"), self.gap_spin)

        self.beam_spin = QSpinBox(tab)
        self.beam_spin.setRange(4, 64)
        self.beam_spin.setValue(DEFAULT_BEAM_WIDTH)
        self.beam_spin.setToolTip(
            i18n.t(
                "tracer.tooltip.beam_width",
                default=(
                    "Number of candidate part chains explored in parallel by the solver. "
                    "Higher values improve fit quality at slightly longer solve time."
                ),
            )
        )
        form.addRow(
            i18n.t("tracer.dock.beam_width", default="Solver Beam Width:"),
            self.beam_spin,
        )

        self.track_mode_combo = QComboBox(tab)
        self.track_mode_combo.addItem(
            i18n.t("tracer.track_mode.analog", default="Analog"),
            TRACK_MODE_ANALOG,
        )
        self.track_mode_combo.addItem(
            i18n.t("tracer.track_mode.digital", default="Digital"),
            TRACK_MODE_DIGITAL,
        )
        self.track_mode_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.track_mode",
                default=(
                    "Select whether the exported track layout operates in Analog or Digital "
                    "mode (saved in metadata.track_mode)."
                ),
            )
        )
        self.track_mode_combo.currentIndexChanged.connect(self._on_track_mode_index_changed)
        form.addRow(
            i18n.t("tracer.dock.track_mode", default="Track Mode:"),
            self.track_mode_combo,
        )

        self.flow_direction_combo = QComboBox(tab)
        self.flow_direction_combo.addItem(
            i18n.t("tracer.flow_direction.forward", default="Forward"),
            FLOW_DIRECTION_FORWARD,
        )
        self.flow_direction_combo.addItem(
            i18n.t("tracer.flow_direction.reverse", default="Reverse"),
            FLOW_DIRECTION_REVERSE,
        )
        self.flow_direction_combo.setToolTip(
            i18n.t(
                "tracer.tooltip.flow_direction",
                default=(
                    "Select travel direction relative to the start-grid / powerbase anchor "
                    "(saved in metadata.flow_direction)."
                ),
            )
        )
        self.flow_direction_combo.currentIndexChanged.connect(self._on_flow_direction_index_changed)
        form.addRow(
            i18n.t("tracer.dock.flow_direction", default="Flow Direction:"),
            self.flow_direction_combo,
        )

        layout.addLayout(form)

        self.btn_fit = QPushButton(
            i18n.t("tracer.dock.btn_fit", default="Fit Catalog Parts"),
            tab,
        )
        self.btn_fit.setObjectName("btn_fit_parts")
        self.btn_fit.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_fit",
                default=(
                    "Fit standard 2-lane straights, flat curves, bridges, and a single "
                    "Powerbase from the selected catalog onto the centerline."
                ),
            )
        )
        self.btn_fit.clicked.connect(self._on_fit_clicked)
        layout.addWidget(self.btn_fit)

        self.lbl_status = QLabel(
            i18n.t("tracer.dock.status_idle", default="Status: Not fitted yet"),
            tab,
        )
        self.lbl_pieces = QLabel(
            i18n.t("tracer.dock.pieces_empty", default="Pieces: —"),
            tab,
        )
        self.lbl_length = QLabel(
            i18n.t("tracer.dock.length_empty", default="Track Length: —"),
            tab,
        )
        self.lbl_deviation = QLabel(
            i18n.t("tracer.dock.deviation_empty", default="Mean Deviation: —"),
            tab,
        )
        self.lbl_gap = QLabel(
            i18n.t("tracer.dock.gap_empty", default="Closure Gap: —"),
            tab,
        )
        self.lbl_bridges = QLabel(
            i18n.t("tracer.dock.bridges_empty", default="Bridges / Overpasses: —"),
            tab,
        )
        for lbl in (
            self.lbl_status,
            self.lbl_pieces,
            self.lbl_length,
            self.lbl_deviation,
            self.lbl_gap,
            self.lbl_bridges,
        ):
            layout.addWidget(lbl)

        self.btn_send_designer = QPushButton(
            i18n.t("tracer.dock.btn_send_designer", default="Send to Track Designer"),
            tab,
        )
        self.btn_send_designer.setObjectName("btn_send_to_track_designer")
        self.btn_send_designer.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_send_designer",
                default="Export the fitted layout and open it directly inside Track Designer.",
            )
        )
        self.btn_send_designer.setEnabled(False)
        self.btn_send_designer.clicked.connect(self.send_to_designer_requested.emit)
        layout.addWidget(self.btn_send_designer)

        self.btn_save_track = QPushButton(
            i18n.t("tracer.dock.btn_save_track", default="Save Track JSON..."),
            tab,
        )
        self.btn_save_track.setObjectName("btn_save_track_json")
        self.btn_save_track.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_save_track",
                default=(
                    "Save the fitted layout as a ModuSlot Track JSON file under "
                    "~/.moduslot/documents/tracks/."
                ),
            )
        )
        self.btn_save_track.setEnabled(False)
        self.btn_save_track.clicked.connect(self.save_track_requested.emit)
        layout.addWidget(self.btn_save_track)

        layout.addStretch(1)
        return tab

    # ------------------------------------------------------------------
    # Panel 3: Bill of Materials
    # ------------------------------------------------------------------

    def _build_bom_panel(self) -> QWidget:
        i18n = get_i18n()
        tab = QWidget()
        tab.setObjectName("TracerBomPanel")
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        self.bom_table = QTableWidget(0, 4, tab)
        self.bom_table.setToolTip(
            i18n.t(
                "tracer.tooltip.bom_table",
                default=(
                    "Itemized Bill of Materials listing each catalog part SKU, name, "
                    "quantity, and total length in millimeters."
                ),
            )
        )
        self.bom_table.setHorizontalHeaderLabels(
            [
                i18n.t("tracer.bom.col_sku", default="SKU"),
                i18n.t("tracer.bom.col_name", default="Part Name"),
                i18n.t("tracer.bom.col_qty", default="Qty"),
                i18n.t("tracer.bom.col_length", default="Length (mm)"),
            ]
        )
        self.bom_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.bom_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.bom_table, 1)

        btn_row = QHBoxLayout()
        self.btn_export_csv = QPushButton(
            i18n.t("tracer.bom.btn_export_csv", default="Export CSV..."),
            tab,
        )
        self.btn_export_csv.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_export_csv",
                default="Export the itemized Bill of Materials as a CSV file.",
            )
        )
        self.btn_export_csv.setEnabled(False)
        self.btn_export_csv.clicked.connect(self.export_bom_csv_requested.emit)
        self.btn_export_json = QPushButton(
            i18n.t("tracer.bom.btn_export_json", default="Export JSON..."),
            tab,
        )
        self.btn_export_json.setToolTip(
            i18n.t(
                "tracer.tooltip.btn_export_json",
                default="Export the itemized Bill of Materials and totals as a JSON file.",
            )
        )
        self.btn_export_json.setEnabled(False)
        self.btn_export_json.clicked.connect(self.export_bom_json_requested.emit)
        btn_row.addWidget(self.btn_export_csv)
        btn_row.addWidget(self.btn_export_json)
        layout.addLayout(btn_row)
        return tab

    # ------------------------------------------------------------------
    # Populate & Update API
    # ------------------------------------------------------------------

    def populate_brands(self, brands: Sequence[dict[str, Any]], active_brand: str) -> None:
        self.brand_combo.blockSignals(True)
        self.brand_combo.clear()
        for b in brands:
            bid = str(b.get("brand_id", ""))
            name = str(b.get("name", bid))
            self.brand_combo.addItem(name, bid)
        idx = self.brand_combo.findData(active_brand)
        if idx >= 0:
            self.brand_combo.setCurrentIndex(idx)
        self.brand_combo.blockSignals(False)

    def populate_systems(self, systems: Sequence[dict[str, Any]], active_system: str) -> None:
        self.system_combo.blockSignals(True)
        self.system_combo.clear()
        for s in systems:
            sid = str(s.get("system_id", ""))
            name = str(s.get("name", sid))
            self.system_combo.addItem(name, sid)
        idx = self.system_combo.findData(active_system)
        if idx >= 0:
            self.system_combo.setCurrentIndex(idx)
        self.system_combo.blockSignals(False)

    def set_busy(self, busy: bool) -> None:
        self.btn_extract.setEnabled(not busy)
        self.btn_fit.setEnabled(not busy)

    def update_extraction_summary(self, extracted: ExtractedTrack) -> None:
        i18n = get_i18n()
        status = (
            i18n.t("tracer.dock.extract_closed", default="Closed loop")
            if extracted.is_closed
            else i18n.t("tracer.dock.extract_open", default="Open path")
        )
        msg = i18n.t(
            "tracer.dock.extract_summary",
            default=(
                "{status} | {pts} pts | Width: {width_px:.1f} px | "
                "Scale: {scale:.2f} mm/px | Crossings: {crossings}"
            ),
            status=status,
            pts=len(extracted.centerline_mm),
            width_px=extracted.estimated_width_px,
            scale=extracted.mm_per_px,
            crossings=len(extracted.crossings),
        )
        if extracted.warnings:
            msg += "\n" + " ".join(extracted.warnings)
        self.lbl_extract_info.setText(msg)

    def update_solve_result(self, result: SolveResult) -> None:
        i18n = get_i18n()
        if not result.success:
            self.lbl_status.setText(
                i18n.t(
                    "tracer.dock.status_failed",
                    default="Status: Failed ({reason})",
                    reason=result.failure_reason
                    or i18n.t("tracer.dock.unknown_reason", default="unknown"),
                )
            )
            self.btn_send_designer.setEnabled(False)
            self.btn_save_track.setEnabled(False)
            self.populate_bom([])
            return

        loop_label = (
            i18n.t("tracer.dock.status_closed", default="Closed Circuit")
            if result.is_closed
            else i18n.t("tracer.dock.status_open", default="Open / Gap Exceeds Tolerance")
        )
        self.lbl_status.setText(
            i18n.t("tracer.dock.status_fmt", default="Status: {status}", status=loop_label)
        )
        self.lbl_pieces.setText(
            i18n.t(
                "tracer.dock.pieces_fmt",
                default="Pieces: {count}",
                count=len(result.pieces),
            )
        )
        self.lbl_length.setText(
            i18n.t(
                "tracer.dock.length_fmt",
                default="Track Length: {fitted_m:.2f} m (target {target_m:.2f} m)",
                fitted_m=result.fitted_length_mm / 1000.0,
                target_m=result.target_length_mm / 1000.0,
            )
        )
        self.lbl_deviation.setText(
            i18n.t(
                "tracer.dock.deviation_fmt",
                default="Mean Deviation: {dev_mm:.1f} mm",
                dev_mm=result.mean_deviation_mm,
            )
        )
        self.lbl_gap.setText(
            i18n.t(
                "tracer.dock.gap_fmt",
                default="Closure Gap: {gap_mm:.1f} mm ({angle_deg:.1f}°)",
                gap_mm=result.gap_mm,
                angle_deg=result.angle_deflection_deg,
            )
        )
        self.lbl_bridges.setText(
            i18n.t(
                "tracer.dock.bridges_fmt",
                default="Bridges / Overpasses: {count}",
                count=result.bridge_count,
            )
        )
        self.btn_send_designer.setEnabled(True)
        self.btn_save_track.setEnabled(True)
        self.populate_bom(result.bom)

    def populate_bom(self, bom: Sequence[BomEntry]) -> None:
        self.bom_table.setRowCount(len(bom))
        for row, item in enumerate(bom):
            self.bom_table.setItem(row, 0, QTableWidgetItem(item.part_number))
            self.bom_table.setItem(row, 1, QTableWidgetItem(item.name))
            self.bom_table.setItem(row, 2, QTableWidgetItem(str(item.quantity)))
            self.bom_table.setItem(row, 3, QTableWidgetItem(f"{item.total_length_mm:.1f}"))
        has_bom = len(bom) > 0
        self.btn_export_csv.setEnabled(has_bom)
        self.btn_export_json.setEnabled(has_bom)

    # ------------------------------------------------------------------
    # Internal Signal Relays
    # ------------------------------------------------------------------

    def set_brush_size(self, radius_px: int) -> None:
        """Sync the brush size slider and label without emitting a redundant signal."""
        clamped = max(2, min(80, int(radius_px)))
        px_unit = get_i18n().t("tracer.unit.px", default="px")
        self.brush_size_slider.blockSignals(True)
        self.brush_size_slider.setValue(clamped)
        self.brush_size_slider.blockSignals(False)
        self.lbl_brush_size.setText(f"{clamped} {px_unit}")

    def _on_brush_size_changed(self, value: int) -> None:
        px_unit = get_i18n().t("tracer.unit.px", default="px")
        self.lbl_brush_size.setText(f"{value} {px_unit}")
        self.brush_radius_changed.emit(int(value))

    def _on_track_mode_index_changed(self, _idx: int) -> None:
        mode = self.track_mode_combo.currentData()
        if isinstance(mode, str) and mode:
            self.track_mode_changed.emit(mode)

    def _on_flow_direction_index_changed(self, _idx: int) -> None:
        direction = self.flow_direction_combo.currentData()
        if isinstance(direction, str) and direction:
            self.flow_direction_changed.emit(direction)

    def _on_brand_index_changed(self, _idx: int) -> None:
        bid = self.brand_combo.currentData()
        if isinstance(bid, str) and bid:
            self.brand_changed.emit(bid)

    def _on_system_index_changed(self, _idx: int) -> None:
        sid = self.system_combo.currentData()
        if isinstance(sid, str) and sid:
            self.system_changed.emit(sid)

    def _emit_segmentation(self) -> None:
        mode = str(self.seg_mode_combo.currentData() or SEG_MODE_AUTO_BG)
        self.segmentation_changed.emit(
            mode,
            int(self.threshold_spin.value()),
            int(self.morph_spin.value()),
        )

    def set_ruler_length_visible(self, visible: bool) -> None:
        """Show the Ruler Length controls only when Reference Ruler calibration is selected."""
        flag = bool(visible)
        self.lbl_ruler_length.setVisible(flag)
        self.ruler_row_widget.setVisible(flag)

    def format_ruler_length_text(self) -> str:
        """Return a formatted string of the current Reference Ruler length and unit."""
        val = float(self.ruler_len_spin.value())
        unit = self.ruler_unit_combo.currentText()
        if abs(val - round(val)) < 1e-6:
            return f"{int(round(val))} {unit}"
        return f"{val:.1f} {unit}"

    def _emit_calibration(self) -> None:
        mode = str(self.cal_mode_combo.currentData() or CAL_MODE_AUTO_WIDTH)
        self.set_ruler_length_visible(mode == CAL_MODE_RULER)
        unit_mult = float(self.ruler_unit_combo.currentData() or 1.0)
        length_mm = float(self.ruler_len_spin.value()) * unit_mult
        self.calibration_changed.emit(mode, length_mm)

    def _on_fit_clicked(self) -> None:
        self.fit_requested.emit(float(self.gap_spin.value()), int(self.beam_spin.value()))
