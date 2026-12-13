"""Per-open Preferences widget for the Track Image Importer module."""

from __future__ import annotations

from typing import Any

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.i18n import get_i18n
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from importer.models import (
    ALL_FLOW_DIRECTIONS,
    ALL_SEG_MODES,
    ALL_TRACK_MODES,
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
)

DEFAULT_IMPORTER_CONFIG: dict[str, Any] = {
    "default_brand_id": "scalextric",
    "default_system_id": "scalextric_sport_132",
    "default_segmentation_mode": SEG_MODE_AUTO_BG,
    "default_max_gap_mm": DEFAULT_MAX_GAP_MM,
    "default_beam_width": DEFAULT_BEAM_WIDTH,
    "default_image_opacity": 70,
    "default_track_mode": TRACK_MODE_ANALOG,
    "default_flow_direction": FLOW_DIRECTION_FORWARD,
}

_SEG_MODE_I18N: dict[str, tuple[str, str]] = {
    SEG_MODE_AUTO_BG: ("importer.seg.auto_bg", "Auto Background (Lab)"),
    SEG_MODE_ROADBED_GRAY: ("importer.seg.roadbed_gray", "Roadbed Gray (Photo / Turf)"),
    SEG_MODE_DARK_TRACK: ("importer.seg.dark_track", "Dark Track on Light"),
    SEG_MODE_LIGHT_TRACK: ("importer.seg.light_track", "Light Track on Dark"),
    SEG_MODE_ADAPTIVE: ("importer.seg.adaptive", "Adaptive Lighting"),
}

_TRACK_MODE_I18N: dict[str, tuple[str, str]] = {
    TRACK_MODE_ANALOG: ("importer.track_mode.analog", "Analog"),
    TRACK_MODE_DIGITAL: ("importer.track_mode.digital", "Digital"),
}

_FLOW_DIRECTION_I18N: dict[str, tuple[str, str]] = {
    FLOW_DIRECTION_FORWARD: ("importer.flow_direction.forward", "Forward"),
    FLOW_DIRECTION_REVERSE: ("importer.flow_direction.reverse", "Reverse"),
}


class ImporterPreferencesWidget(QWidget):
    """Fresh per-open preferences page persisting settings under ``importer``."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ImporterPreferencesWidget")
        self._config_manager = config_manager
        i18n = get_i18n()

        layout = QVBoxLayout(self)
        header = QLabel(
            i18n.t("importer.prefs.title", default="Track Image Importer Defaults"),
            self,
        )
        header.setProperty("role", "section_title")
        layout.addWidget(header)

        form = QFormLayout()
        cfg = self._cfg()

        self.seg_mode_combo = QComboBox(self)
        for mode in ALL_SEG_MODES:
            key, default_label = _SEG_MODE_I18N[mode]
            self.seg_mode_combo.addItem(i18n.t(key, default=default_label), mode)
        saved_mode = str(cfg.get("importer", "default_segmentation_mode", SEG_MODE_AUTO_BG))
        idx = self.seg_mode_combo.findData(saved_mode)
        if idx >= 0:
            self.seg_mode_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("importer.prefs.seg_mode", default="Default Segmentation Mode:"),
            self.seg_mode_combo,
        )

        self.gap_spin = QDoubleSpinBox(self)
        self.gap_spin.setRange(1.0, 100.0)
        self.gap_spin.setSingleStep(1.0)
        self.gap_spin.setSuffix(f" {i18n.t('importer.unit.mm', default='mm')}")
        self.gap_spin.setValue(float(cfg.get("importer", "default_max_gap_mm", DEFAULT_MAX_GAP_MM)))
        form.addRow(
            i18n.t("importer.prefs.gap_tolerance", default="Closure Gap Tolerance:"),
            self.gap_spin,
        )

        self.beam_spin = QSpinBox(self)
        self.beam_spin.setRange(4, 64)
        self.beam_spin.setValue(int(cfg.get("importer", "default_beam_width", DEFAULT_BEAM_WIDTH)))
        form.addRow(
            i18n.t("importer.prefs.beam_width", default="Solver Beam Width:"),
            self.beam_spin,
        )

        self.opacity_spin = QSpinBox(self)
        self.opacity_spin.setRange(10, 100)
        self.opacity_spin.setSuffix(" %")
        self.opacity_spin.setValue(int(cfg.get("importer", "default_image_opacity", 70)))
        form.addRow(
            i18n.t("importer.prefs.image_opacity", default="Default Image Opacity:"),
            self.opacity_spin,
        )

        self.track_mode_combo = QComboBox(self)
        for mode in ALL_TRACK_MODES:
            key, default_label = _TRACK_MODE_I18N[mode]
            self.track_mode_combo.addItem(i18n.t(key, default=default_label), mode)
        saved_track_mode = str(cfg.get("importer", "default_track_mode", TRACK_MODE_ANALOG))
        idx = self.track_mode_combo.findData(saved_track_mode)
        if idx >= 0:
            self.track_mode_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("importer.prefs.track_mode", default="Default Track Mode:"),
            self.track_mode_combo,
        )

        self.flow_direction_combo = QComboBox(self)
        for direction in ALL_FLOW_DIRECTIONS:
            key, default_label = _FLOW_DIRECTION_I18N[direction]
            self.flow_direction_combo.addItem(i18n.t(key, default=default_label), direction)
        saved_flow = str(cfg.get("importer", "default_flow_direction", FLOW_DIRECTION_FORWARD))
        idx = self.flow_direction_combo.findData(saved_flow)
        if idx >= 0:
            self.flow_direction_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("importer.prefs.flow_direction", default="Default Flow Direction:"),
            self.flow_direction_combo,
        )

        layout.addLayout(form)
        layout.addStretch(1)

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def save_settings(self) -> None:
        """Persist modified preferences into ``ConfigManager`` under ``importer``."""
        cfg = self._cfg()
        cfg.set("importer", "default_segmentation_mode", str(self.seg_mode_combo.currentData()))
        cfg.set("importer", "default_max_gap_mm", float(self.gap_spin.value()))
        cfg.set("importer", "default_beam_width", int(self.beam_spin.value()))
        cfg.set("importer", "default_image_opacity", int(self.opacity_spin.value()))
        cfg.set("importer", "default_track_mode", str(self.track_mode_combo.currentData()))
        cfg.set("importer", "default_flow_direction", str(self.flow_direction_combo.currentData()))
