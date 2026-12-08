"""Single right-hand tabbed properties dock for the Track Image Importer module."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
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
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from importer.models import (
    CAL_MODE_AUTO_WIDTH,
    CAL_MODE_RULER,
    DEFAULT_BEAM_WIDTH,
    DEFAULT_MAX_GAP_MM,
    SEG_MODE_ADAPTIVE,
    SEG_MODE_AUTO_BG,
    SEG_MODE_DARK_TRACK,
    SEG_MODE_LIGHT_TRACK,
    SEG_MODE_ROADBED_GRAY,
    BomEntry,
    ExtractedTrack,
    SolveResult,
)

_SEG_LABELS: tuple[tuple[str, str], ...] = (
    (SEG_MODE_AUTO_BG, "Auto Background (Lab)"),
    (SEG_MODE_ROADBED_GRAY, "Roadbed Gray (Photo / Turf)"),
    (SEG_MODE_DARK_TRACK, "Dark Track on Light"),
    (SEG_MODE_LIGHT_TRACK, "Light Track on Dark"),
    (SEG_MODE_ADAPTIVE, "Adaptive Lighting"),
)


class ImporterDock(QWidget):
    """Tabbed right-hand dock panel (never wrapped in a ``QDockWidget``)."""

    brand_changed = Signal(str)
    system_changed = Signal(str)
    opacity_changed = Signal(int)
    segmentation_changed = Signal(str, int, int)
    calibration_changed = Signal(str, float)
    extract_requested = Signal()
    clear_perspective_requested = Signal()
    clear_touchup_requested = Signal()
    fit_requested = Signal(float, int)
    send_to_designer_requested = Signal()
    save_track_requested = Signal()
    export_bom_csv_requested = Signal()
    export_bom_json_requested = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ImporterDock")

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        self.tabs = QTabWidget(self)
        root.addWidget(self.tabs)

        self._build_calibrate_tab()
        self._build_fit_tab()
        self._build_bom_tab()

    # ------------------------------------------------------------------
    # Tab 1: Image & Calibrate
    # ------------------------------------------------------------------

    def _build_calibrate_tab(self) -> None:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        form = QFormLayout()

        self.brand_combo = QComboBox(tab)
        self.brand_combo.currentIndexChanged.connect(self._on_brand_index_changed)
        form.addRow("Brand:", self.brand_combo)

        self.system_combo = QComboBox(tab)
        self.system_combo.currentIndexChanged.connect(self._on_system_index_changed)
        form.addRow("Track System:", self.system_combo)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal, tab)
        self.opacity_slider.setRange(10, 100)
        self.opacity_slider.setValue(75)
        self.opacity_slider.valueChanged.connect(self.opacity_changed.emit)
        form.addRow("Image Opacity:", self.opacity_slider)

        self.seg_mode_combo = QComboBox(tab)
        for key, label in _SEG_LABELS:
            self.seg_mode_combo.addItem(label, key)
        self.seg_mode_combo.currentIndexChanged.connect(self._emit_segmentation)
        form.addRow("Segmentation:", self.seg_mode_combo)

        self.threshold_spin = QSpinBox(tab)
        self.threshold_spin.setRange(-80, 80)
        self.threshold_spin.setValue(0)
        self.threshold_spin.valueChanged.connect(self._emit_segmentation)
        form.addRow("Threshold Offset:", self.threshold_spin)

        self.morph_spin = QSpinBox(tab)
        self.morph_spin.setRange(3, 21)
        self.morph_spin.setSingleStep(2)
        self.morph_spin.setValue(5)
        self.morph_spin.valueChanged.connect(self._emit_segmentation)
        form.addRow("Cleanup Kernel:", self.morph_spin)

        self.cal_mode_combo = QComboBox(tab)
        self.cal_mode_combo.addItem("Auto Track Width", CAL_MODE_AUTO_WIDTH)
        self.cal_mode_combo.addItem("Reference Ruler", CAL_MODE_RULER)
        self.cal_mode_combo.currentIndexChanged.connect(self._emit_calibration)
        form.addRow("Calibration:", self.cal_mode_combo)

        ruler_row = QHBoxLayout()
        self.ruler_len_spin = QDoubleSpinBox(tab)
        self.ruler_len_spin.setRange(10.0, 50000.0)
        self.ruler_len_spin.setValue(1000.0)
        self.ruler_len_spin.valueChanged.connect(self._emit_calibration)
        self.ruler_unit_combo = QComboBox(tab)
        self.ruler_unit_combo.addItem("mm", 1.0)
        self.ruler_unit_combo.addItem("cm", 10.0)
        self.ruler_unit_combo.addItem("in", 25.4)
        self.ruler_unit_combo.currentIndexChanged.connect(self._emit_calibration)
        ruler_row.addWidget(self.ruler_len_spin, 1)
        ruler_row.addWidget(self.ruler_unit_combo)
        form.addRow("Ruler Length:", ruler_row)

        layout.addLayout(form)

        self.lbl_extract_info = QLabel("Load an overhead track image to begin.", tab)
        self.lbl_extract_info.setWordWrap(True)
        self.lbl_extract_info.setProperty("role", "muted")
        layout.addWidget(self.lbl_extract_info)

        self.btn_extract = QPushButton("Extract Track", tab)
        self.btn_extract.setObjectName("btn_extract_track")
        self.btn_extract.clicked.connect(self.extract_requested.emit)
        layout.addWidget(self.btn_extract)

        reset_row = QHBoxLayout()
        self.btn_clear_quad = QPushButton("Reset Perspective", tab)
        self.btn_clear_quad.clicked.connect(self.clear_perspective_requested.emit)
        self.btn_clear_mask = QPushButton("Clear Brush", tab)
        self.btn_clear_mask.clicked.connect(self.clear_touchup_requested.emit)
        reset_row.addWidget(self.btn_clear_quad)
        reset_row.addWidget(self.btn_clear_mask)
        layout.addLayout(reset_row)

        layout.addStretch(1)
        self.tabs.addTab(tab, "1. Calibrate")

    # ------------------------------------------------------------------
    # Tab 2: Fit & Export
    # ------------------------------------------------------------------

    def _build_fit_tab(self) -> None:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        form = QFormLayout()

        self.gap_spin = QDoubleSpinBox(tab)
        self.gap_spin.setRange(1.0, 100.0)
        self.gap_spin.setSuffix(" mm")
        self.gap_spin.setValue(DEFAULT_MAX_GAP_MM)
        form.addRow("Max Closure Gap:", self.gap_spin)

        self.beam_spin = QSpinBox(tab)
        self.beam_spin.setRange(4, 64)
        self.beam_spin.setValue(DEFAULT_BEAM_WIDTH)
        form.addRow("Solver Beam Width:", self.beam_spin)

        layout.addLayout(form)

        self.btn_fit = QPushButton("Fit Catalog Parts", tab)
        self.btn_fit.setObjectName("btn_fit_parts")
        self.btn_fit.clicked.connect(self._on_fit_clicked)
        layout.addWidget(self.btn_fit)

        self.lbl_status = QLabel("Status: Not fitted yet", tab)
        self.lbl_pieces = QLabel("Pieces: —", tab)
        self.lbl_length = QLabel("Track Length: —", tab)
        self.lbl_deviation = QLabel("Mean Deviation: —", tab)
        self.lbl_gap = QLabel("Closure Gap: —", tab)
        self.lbl_bridges = QLabel("Bridges / Overpasses: —", tab)
        for lbl in (
            self.lbl_status,
            self.lbl_pieces,
            self.lbl_length,
            self.lbl_deviation,
            self.lbl_gap,
            self.lbl_bridges,
        ):
            layout.addWidget(lbl)

        self.btn_send_designer = QPushButton("Send to Track Designer", tab)
        self.btn_send_designer.setObjectName("btn_send_to_track_designer")
        self.btn_send_designer.setEnabled(False)
        self.btn_send_designer.clicked.connect(self.send_to_designer_requested.emit)
        layout.addWidget(self.btn_send_designer)

        self.btn_save_track = QPushButton("Save Track JSON...", tab)
        self.btn_save_track.setObjectName("btn_save_track_json")
        self.btn_save_track.setEnabled(False)
        self.btn_save_track.clicked.connect(self.save_track_requested.emit)
        layout.addWidget(self.btn_save_track)

        layout.addStretch(1)
        self.tabs.addTab(tab, "2. Fit & Export")

    # ------------------------------------------------------------------
    # Tab 3: Bill of Materials
    # ------------------------------------------------------------------

    def _build_bom_tab(self) -> None:
        tab = QWidget(self)
        layout = QVBoxLayout(tab)
        layout.setSpacing(8)

        self.bom_table = QTableWidget(0, 4, tab)
        self.bom_table.setHorizontalHeaderLabels(["SKU", "Part Name", "Qty", "Length (mm)"])
        self.bom_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.bom_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        layout.addWidget(self.bom_table, 1)

        btn_row = QHBoxLayout()
        self.btn_export_csv = QPushButton("Export CSV...", tab)
        self.btn_export_csv.setEnabled(False)
        self.btn_export_csv.clicked.connect(self.export_bom_csv_requested.emit)
        self.btn_export_json = QPushButton("Export JSON...", tab)
        self.btn_export_json.setEnabled(False)
        self.btn_export_json.clicked.connect(self.export_bom_json_requested.emit)
        btn_row.addWidget(self.btn_export_csv)
        btn_row.addWidget(self.btn_export_json)
        layout.addLayout(btn_row)

        self.tabs.addTab(tab, "3. BOM")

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
        status = "Closed loop" if extracted.is_closed else "Open path"
        msg = (
            f"{status} | {len(extracted.centerline_mm)} pts | "
            f"Width: {extracted.estimated_width_px:.1f} px | "
            f"Scale: {extracted.mm_per_px:.2f} mm/px | "
            f"Crossings: {len(extracted.crossings)}"
        )
        if extracted.warnings:
            msg += "\n" + " ".join(extracted.warnings)
        self.lbl_extract_info.setText(msg)

    def update_solve_result(self, result: SolveResult) -> None:
        if not result.success:
            self.lbl_status.setText(f"Status: Failed ({result.failure_reason or 'unknown'})")
            self.btn_send_designer.setEnabled(False)
            self.btn_save_track.setEnabled(False)
            self.populate_bom([])
            return

        loop_label = "Closed Circuit" if result.is_closed else "Open / Gap Exceeds Tolerance"
        self.lbl_status.setText(f"Status: {loop_label}")
        self.lbl_pieces.setText(f"Pieces: {len(result.pieces)}")
        self.lbl_length.setText(
            f"Track Length: {result.fitted_length_mm / 1000.0:.2f} m "
            f"(target {result.target_length_mm / 1000.0:.2f} m)"
        )
        self.lbl_deviation.setText(f"Mean Deviation: {result.mean_deviation_mm:.1f} mm")
        self.lbl_gap.setText(
            f"Closure Gap: {result.gap_mm:.1f} mm ({result.angle_deflection_deg:.1f}°)"
        )
        self.lbl_bridges.setText(f"Bridges / Overpasses: {result.bridge_count}")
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

    def _emit_calibration(self) -> None:
        mode = str(self.cal_mode_combo.currentData() or CAL_MODE_AUTO_WIDTH)
        unit_mult = float(self.ruler_unit_combo.currentData() or 1.0)
        length_mm = float(self.ruler_len_spin.value()) * unit_mult
        self.calibration_changed.emit(mode, length_mm)

    def _on_fit_clicked(self) -> None:
        self.fit_requested.emit(float(self.gap_spin.value()), int(self.beam_spin.value()))
