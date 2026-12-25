"""Per-open Preferences widget for the Tracer module."""

from __future__ import annotations

from typing import Any

from moduslot.core.config import ConfigManager, get_config_manager
from moduslot.core.i18n import get_i18n
from moduslot.services.event_bus import EventBus
from moduslot.ui.preferences.dashboard_section import DashboardWidgetPreferencesSection
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from tracer.models import (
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

DEFAULT_TRACER_CONFIG: dict[str, Any] = {
    "default_brand_id": "scalextric",
    "default_system_id": "scalextric_sport_132",
    "default_segmentation_mode": SEG_MODE_AUTO_BG,
    "default_max_gap_mm": DEFAULT_MAX_GAP_MM,
    "default_beam_width": DEFAULT_BEAM_WIDTH,
    "default_image_opacity": 70,
    "default_track_mode": TRACK_MODE_ANALOG,
    "default_flow_direction": FLOW_DIRECTION_FORWARD,
    "show_dashboard_widget": True,
}

_SEG_MODE_I18N: dict[str, tuple[str, str]] = {
    SEG_MODE_AUTO_BG: ("tracer.seg.auto_bg", "Auto Background (Lab)"),
    SEG_MODE_ROADBED_GRAY: ("tracer.seg.roadbed_gray", "Roadbed Gray (Photo / Turf)"),
    SEG_MODE_DARK_TRACK: ("tracer.seg.dark_track", "Dark Track on Light"),
    SEG_MODE_LIGHT_TRACK: ("tracer.seg.light_track", "Light Track on Dark"),
    SEG_MODE_ADAPTIVE: ("tracer.seg.adaptive", "Adaptive Lighting"),
}

_TRACK_MODE_I18N: dict[str, tuple[str, str]] = {
    TRACK_MODE_ANALOG: ("tracer.track_mode.analog", "Analog"),
    TRACK_MODE_DIGITAL: ("tracer.track_mode.digital", "Digital"),
}

_FLOW_DIRECTION_I18N: dict[str, tuple[str, str]] = {
    FLOW_DIRECTION_FORWARD: ("tracer.flow_direction.forward", "Forward"),
    FLOW_DIRECTION_REVERSE: ("tracer.flow_direction.reverse", "Reverse"),
}


class TracerPreferencesWidget(QWidget):
    """Fresh per-open preferences page persisting settings under ``tracer``."""

    def __init__(
        self,
        config_manager: ConfigManager | None = None,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TracerPreferencesWidget")
        self._config_manager = config_manager
        self._event_bus = event_bus
        i18n = get_i18n()

        layout = QVBoxLayout(self)
        header = QLabel(
            i18n.t("tracer.prefs.title", default="Tracer Defaults"),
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
        saved_mode = str(cfg.get("tracer", "default_segmentation_mode", SEG_MODE_AUTO_BG))
        idx = self.seg_mode_combo.findData(saved_mode)
        if idx >= 0:
            self.seg_mode_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("tracer.prefs.seg_mode", default="Default Segmentation Mode:"),
            self.seg_mode_combo,
        )

        self.gap_spin = QDoubleSpinBox(self)
        self.gap_spin.setRange(1.0, 100.0)
        self.gap_spin.setSingleStep(1.0)
        self.gap_spin.setSuffix(f" {i18n.t('tracer.unit.mm', default='mm')}")
        self.gap_spin.setValue(float(cfg.get("tracer", "default_max_gap_mm", DEFAULT_MAX_GAP_MM)))
        form.addRow(
            i18n.t("tracer.prefs.gap_tolerance", default="Closure Gap Tolerance:"),
            self.gap_spin,
        )

        self.beam_spin = QSpinBox(self)
        self.beam_spin.setRange(4, 64)
        self.beam_spin.setValue(int(cfg.get("tracer", "default_beam_width", DEFAULT_BEAM_WIDTH)))
        form.addRow(
            i18n.t("tracer.prefs.beam_width", default="Solver Beam Width:"),
            self.beam_spin,
        )

        self.opacity_spin = QSpinBox(self)
        self.opacity_spin.setRange(10, 100)
        self.opacity_spin.setSuffix(" %")
        self.opacity_spin.setValue(int(cfg.get("tracer", "default_image_opacity", 70)))
        form.addRow(
            i18n.t("tracer.prefs.image_opacity", default="Default Image Opacity:"),
            self.opacity_spin,
        )

        self.track_mode_combo = QComboBox(self)
        for mode in ALL_TRACK_MODES:
            key, default_label = _TRACK_MODE_I18N[mode]
            self.track_mode_combo.addItem(i18n.t(key, default=default_label), mode)
        saved_track_mode = str(cfg.get("tracer", "default_track_mode", TRACK_MODE_ANALOG))
        idx = self.track_mode_combo.findData(saved_track_mode)
        if idx >= 0:
            self.track_mode_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("tracer.prefs.track_mode", default="Default Track Mode:"),
            self.track_mode_combo,
        )

        self.flow_direction_combo = QComboBox(self)
        for direction in ALL_FLOW_DIRECTIONS:
            key, default_label = _FLOW_DIRECTION_I18N[direction]
            self.flow_direction_combo.addItem(i18n.t(key, default=default_label), direction)
        saved_flow = str(cfg.get("tracer", "default_flow_direction", FLOW_DIRECTION_FORWARD))
        idx = self.flow_direction_combo.findData(saved_flow)
        if idx >= 0:
            self.flow_direction_combo.setCurrentIndex(idx)
        form.addRow(
            i18n.t("tracer.prefs.flow_direction", default="Default Flow Direction:"),
            self.flow_direction_combo,
        )

        layout.addLayout(form)

        self.dashboard_section = DashboardWidgetPreferencesSection(
            "tracer",
            config_manager=config_manager,
            event_bus=event_bus,
            parent=self,
        )
        layout.addWidget(self.dashboard_section)
        layout.addStretch(1)

    def _cfg(self) -> ConfigManager:
        return self._config_manager if self._config_manager is not None else get_config_manager()

    def save_settings(self) -> None:
        """Persist modified preferences into ``ConfigManager`` under ``tracer``."""
        cfg = self._cfg()
        cfg.set("tracer", "default_segmentation_mode", str(self.seg_mode_combo.currentData()))
        cfg.set("tracer", "default_max_gap_mm", float(self.gap_spin.value()))
        cfg.set("tracer", "default_beam_width", int(self.beam_spin.value()))
        cfg.set("tracer", "default_image_opacity", int(self.opacity_spin.value()))
        cfg.set("tracer", "default_track_mode", str(self.track_mode_combo.currentData()))
        cfg.set("tracer", "default_flow_direction", str(self.flow_direction_combo.currentData()))
        self.dashboard_section.save_settings()
