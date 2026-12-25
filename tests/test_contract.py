"""Contract tests for the tracer ModuSlot module."""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

from moduslot.core import paths
from moduslot.core.config import ConfigManager
from moduslot.modules.base import BaseModule, DockPanelSpec, ModuleMetadata
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus
from moduslot.ui.icons import get_icon_manager
from PySide6.QtGui import QAction
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDockWidget,
    QDoubleSpinBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QTableWidget,
    QWidget,
)

_I18N_KEY_RE = re.compile(r"""["'](tracer\.[a-z0-9_.]+)["']""")


def _load_manifest() -> dict[str, object]:
    manifest_path = Path(__file__).resolve().parents[1] / "tracer" / "module.json"
    return json.loads(manifest_path.read_text(encoding="utf-8"))


def test_manifest_and_entry_point_valid() -> None:
    """module.json parses cleanly, declares hard dependencies, and resolves to BaseModule."""
    data = _load_manifest()
    assert data["id"] == "tracer"
    assert data["api_version"] == "1.0.0"
    assert data["entry_point"] == "tracer.module:TracerModule"
    deps = data["dependencies"]
    assert isinstance(deps, dict)
    assert "parts_manager" in deps
    assert "track_designer" in deps
    py_deps = data["python_dependencies"]
    assert isinstance(py_deps, list)
    assert any("numpy" in str(d) for d in py_deps)
    assert any("opencv-python-headless" in str(d) for d in py_deps)

    module_path, class_name = str(data["entry_point"]).split(":", maxsplit=1)
    py_mod = importlib.import_module(module_path)
    cls = getattr(py_mod, class_name)
    assert isinstance(cls, type)
    assert issubclass(cls, BaseModule)


def test_manifest_sidebar_icon_valid(qtbot) -> None:
    """When has_view is true, module.json defines a valid IconManager sidebar icon token."""
    del qtbot
    data = _load_manifest()
    assert data.get("has_view") is True
    icon_name = data.get("icon")
    assert isinstance(icon_name, str) and icon_name.strip()
    icons = get_icon_manager()
    assert icons.has_icon(icon_name) is True
    assert not icons.get_icon(icon_name).isNull()


def test_i18n_en_json_covers_all_referenced_keys() -> None:
    """tracer/i18n/en.json parses cleanly and defines every tracer.* key used in code."""
    pkg_dir = Path(__file__).resolve().parents[1] / "tracer"
    en_path = pkg_dir / "i18n" / "en.json"
    catalog = json.loads(en_path.read_text(encoding="utf-8"))
    assert isinstance(catalog, dict)
    assert len(catalog) > 0

    referenced: set[str] = set()
    for py_file in pkg_dir.glob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        for match in _I18N_KEY_RE.findall(text):
            # Ignore module entry-point / python import paths
            if match in {"tracer.module"}:
                continue
            referenced.add(match)

    missing = sorted(referenced - set(catalog.keys()))
    assert missing == [], f"Missing i18n keys in tracer/i18n/en.json: {missing}"


def test_lifecycle_and_contracts(qtbot, tmp_path: Path, monkeypatch) -> None:
    """Module initializes migrations in tmp_path and satisfies all v1.0.0 contracts."""
    del qtbot
    runtime_root = tmp_path / ".moduslot"
    monkeypatch.setenv(paths.ENV_HOME, str(runtime_root))
    paths.set_runtime_root(runtime_root)
    paths.ensure_runtime_directories()

    data = _load_manifest()
    raw_deps = data.get("dependencies", {})
    deps_map = {str(k): str(v) for k, v in raw_deps.items()} if isinstance(raw_deps, dict) else {}
    metadata = ModuleMetadata(
        id=str(data["id"]),
        name=str(data["name"]),
        version=str(data["version"]),
        description=str(data.get("description", "")),
        author=str(data.get("author", "")),
        icon=str(data.get("icon", "")),
        entry_point=str(data["entry_point"]),
        has_view=bool(data.get("has_view", True)),
        api_version=str(data.get("api_version", "1.0.0")),
        dependencies=deps_map,
    )

    from tracer.module import TracerModule

    db_manager = DatabaseManager()
    event_bus = EventBus()
    cfg = ConfigManager(config_path=runtime_root / "config.json")
    mod = TracerModule(metadata)
    try:
        mod.initialize(event_bus=event_bus, db_manager=db_manager)

        assert mod.get_id() == "tracer"
        assert mod.get_engine() is not None
        assert mod.get_view() is not None

        conn = db_manager.get_connection("tracer")
        tables = {
            row[0]
            for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
        }
        assert "tracer_records" in tables
        assert "import_history" in tables

        assert not hasattr(mod, "get_dock_panel")
        dock_panels = mod.get_dock_panels()
        assert isinstance(dock_panels, list)
        assert len(dock_panels) == 3
        panel_ids = [spec.panel_id for spec in dock_panels]
        assert panel_ids == ["calibrate", "fit_export", "bom"]
        assert len(set(panel_ids)) == len(panel_ids)
        for spec in dock_panels:
            assert isinstance(spec, DockPanelSpec)
            assert isinstance(spec.panel_id, str) and spec.panel_id
            assert isinstance(spec.title, str) and spec.title
            assert isinstance(spec.widget, QWidget)
            assert not isinstance(spec.widget, QDockWidget)
        assert dock_panels[0].tabify_with is None
        assert dock_panels[1].tabify_with == "calibrate"
        assert dock_panels[2].tabify_with == "calibrate"

        # Every interactive control across all dock panels must have hover-over tooltip help
        interactive_types = (
            QComboBox,
            QSlider,
            QSpinBox,
            QDoubleSpinBox,
            QPushButton,
            QCheckBox,
            QTableWidget,
        )
        interactive_controls = [
            ctrl
            for spec in dock_panels
            for cls in interactive_types
            for ctrl in spec.widget.findChildren(cls)
        ]
        assert len(interactive_controls) >= 20
        for ctrl in interactive_controls:
            assert bool(ctrl.toolTip().strip()), (
                f"Dock control {type(ctrl).__name__} ({ctrl.objectName()!r}) is missing a tooltip"
            )

        # Toolbar Icon & Text Parity check
        toolbar_actions = mod.get_toolbar_actions()
        non_sep = [a for a in toolbar_actions if isinstance(a, QAction) and not a.isSeparator()]
        assert len(non_sep) >= 10
        for act in non_sep:
            assert not act.icon().isNull(), f"Toolbar action {act.text()!r} is missing an icon"
            assert bool(act.text().strip()), "Toolbar action is missing a text label"
            assert bool(act.toolTip().strip()), f"Toolbar action {act.text()!r} is missing tooltip"

        # Trigger IconManager theme re-tint signal to verify refresh hook
        get_icon_manager().icons_updated.emit()

        dashboard_events: list[bool] = []
        event_bus.dashboard_changed.connect(lambda: dashboard_events.append(True))

        prefs_a = mod.get_preferences_widget(config_manager=cfg)
        prefs_b = mod.get_preferences_widget(config_manager=cfg)
        assert isinstance(prefs_a, QWidget)
        assert isinstance(prefs_b, QWidget)
        assert prefs_a is not prefs_b
        assert callable(getattr(prefs_a, "save_settings", None))
        prefs_a.save_settings()
        assert cfg.get("tracer", "default_max_gap_mm") is not None
        assert cfg.get("tracer", "default_track_mode") == "analog"
        assert cfg.get("tracer", "default_flow_direction") == "forward"
        assert len(dashboard_events) == 1

        card = mod.get_dashboard_widget(config_manager=cfg)
        assert isinstance(card, QWidget)

        # Hiding the dashboard widget via Preferences suppresses get_dashboard_widget()
        prefs_a.dashboard_section.show_dashboard_checkbox.setChecked(False)
        prefs_a.save_settings()
        assert len(dashboard_events) == 2
        assert mod.get_dashboard_widget(config_manager=cfg) is None

        # Re-enabling restores the summary card immediately
        prefs_a.dashboard_section.show_dashboard_checkbox.setChecked(True)
        prefs_a.save_settings()
        assert len(dashboard_events) == 3
        assert isinstance(mod.get_dashboard_widget(config_manager=cfg), QWidget)
        assert isinstance(mod.get_default_config(), dict)

        menus = mod.get_menu_actions()
        assert "File" in menus
        assert "Edit" in menus
        assert "Tools" in menus
        assert any(a.text() == "Clear Ruler" for a in menus["Edit"])
        assert isinstance(mod.get_status_bar_widgets(), list)
        assert mod.is_dirty() is False
        assert mod.prompt_save_dialog() is True

        # Activating Tracer with no open track defaults focus to the Calibrate dock panel
        raised_panels: list[str] = []
        cal_parent = QWidget()
        dock_panels[0].widget.setParent(cal_parent)
        monkeypatch.setattr(cal_parent, "raise_", lambda: raised_panels.append("calibrate"))
        mod.on_view_activated()
        assert raised_panels == ["calibrate"]
        dock_panels[0].widget.setParent(None)

        mod.deactivate()
        assert mod.get_engine() is None
        assert mod.get_view() is None
        assert mod.get_dock_panels() == []
    finally:
        db_manager.close_all()
        paths.set_runtime_root(None)
