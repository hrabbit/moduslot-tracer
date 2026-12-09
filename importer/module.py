"""ModuSlot module entry point for the Track Image Importer (``importer``)."""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

import shiboken6
from moduslot.core.config import ConfigManager
from moduslot.core.i18n import get_i18n
from moduslot.modules.base import BaseEngine, BaseModule, BaseView, ModuleMetadata
from moduslot.modules.loader import get_module_manager
from moduslot.services.db import DatabaseManager
from moduslot.services.event_bus import EventBus, get_event_bus
from PySide6.QtCore import Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QPushButton, QVBoxLayout, QWidget

from importer.engine import ImporterEngine
from importer.preferences import DEFAULT_IMPORTER_CONFIG, ImporterPreferencesWidget
from importer.view import ImporterView

_I18N_DIR = Path(__file__).resolve().parent / "i18n"


class ImporterSummaryCard(QWidget):
    """Dashboard quick-launch summary card contributed by the Importer module."""

    def __init__(
        self,
        import_count: int = 0,
        event_bus: EventBus | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ImporterSummaryCard")
        self._event_bus = event_bus if event_bus is not None else get_event_bus()
        i18n = get_i18n()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        title = QLabel(i18n.t("importer.card.title", default="Track Image Importer"), self)
        title.setProperty("role", "card_title")
        layout.addWidget(title)

        sub_key = (
            "importer.card.subtitle_one" if import_count == 1 else "importer.card.subtitle_many"
        )
        sub_default = (
            "{count} import completed" if import_count == 1 else "{count} imports completed"
        )
        subtitle = QLabel(i18n.t(sub_key, default=sub_default, count=import_count), self)
        subtitle.setProperty("role", "muted")
        layout.addWidget(subtitle)
        layout.addStretch(1)

        btn = QPushButton(
            i18n.t("importer.card.open_button", default="Import Track Image"),
            self,
        )
        btn.setObjectName("btn_open_importer")
        btn.setProperty("role", "quick_launch")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: self._event_bus.active_module_changed.emit("importer"))
        layout.addWidget(btn)


class ImporterModule(BaseModule):
    """Loadable ModuSlot microkernel module for overhead track image importing."""

    def __init__(self, metadata: ModuleMetadata) -> None:
        super().__init__(metadata)

    def get_id(self) -> str:
        """Return the module identifier."""
        return self.metadata.id

    def create_engine(self) -> BaseEngine:
        """Create the decoupled background ``ImporterEngine``."""
        return ImporterEngine()

    def create_view(self, engine: BaseEngine) -> BaseView | None:
        """Create the main ``ImporterView`` workspace canvas."""
        return ImporterView(engine=engine, event_bus=self._event_bus)

    def get_engine(self) -> BaseEngine | None:
        """Return the active engine instance."""
        return self._engine

    def get_view(self) -> BaseView | None:
        """Return the active view instance."""
        return self._view

    def initialize(
        self,
        event_bus: EventBus,
        db_manager: DatabaseManager,
        *,
        parts_engine: Any = None,
    ) -> None:
        """Register i18n, apply SQLite migrations, wire ``parts_manager``, and build UI."""
        if _I18N_DIR.is_dir():
            i18n = get_i18n()
            for lang_file in sorted(_I18N_DIR.glob("*.json")):
                if lang_file.is_file():
                    with contextlib.suppress(OSError, ValueError):
                        data = json.loads(lang_file.read_text(encoding="utf-8"))
                        if isinstance(data, dict):
                            i18n.register_module_dictionary(
                                self.metadata.id,
                                lang_file.stem,
                                data,
                            )

        migrations_dir = Path(__file__).resolve().parent / "migrations"
        if migrations_dir.is_dir():
            scripts = [
                sql_file.read_text(encoding="utf-8")
                for sql_file in sorted(migrations_dir.glob("*.sql"))
                if sql_file.is_file()
            ]
            if scripts:
                db_manager.run_migrations(self.metadata.id, scripts)

        super().initialize(event_bus=event_bus, db_manager=db_manager)

        resolved_parts = parts_engine
        if resolved_parts is None:
            pm = get_module_manager().get_module("parts_manager")
            if pm is not None:
                resolved_parts = pm.get_engine()

        if isinstance(self._engine, ImporterEngine) and resolved_parts is not None:
            self._engine.set_parts_engine(resolved_parts)
        if isinstance(self._view, ImporterView):
            self._view.refresh_catalog_selectors()

    def deactivate(self) -> None:
        """Deactivate the module and release runtime resources."""
        self.teardown()

    def teardown(self) -> None:
        """Halt background execution and release widget references."""
        if isinstance(self._engine, ImporterEngine):
            with contextlib.suppress(RuntimeError):
                self._engine.wait_for_worker(2000)
        super().teardown()

    def get_dock_panel(self) -> tuple[str, QWidget | None]:
        """Return ``(title, widget)`` for the shell's right properties dock."""
        if isinstance(self._view, ImporterView) and shiboken6.isValid(self._view.dock):
            title = get_i18n().t("importer.dock_title", default="Track Image Importer")
            return (title, self._view.dock)
        return ("", None)

    def get_toolbar_actions(self) -> list[QAction | QWidget]:
        """Return contextual actions for the shell's top button bar."""
        if isinstance(self._view, ImporterView) and shiboken6.isValid(self._view):
            return list(self._view.get_toolbar_actions())
        return []

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        """Return contextual ``File`` and ``Tools`` menu actions."""
        if isinstance(self._view, ImporterView) and shiboken6.isValid(self._view):
            return self._view.get_menu_actions()
        return {}

    def get_preferences_widget(
        self,
        parent: QWidget | None = None,
        config_manager: ConfigManager | None = None,
    ) -> QWidget:
        """Return a fresh preferences widget instance on every call."""
        return ImporterPreferencesWidget(config_manager=config_manager, parent=parent)

    def get_default_config(self) -> dict[str, Any]:
        """Return default configuration values under ``importer``."""
        return dict(DEFAULT_IMPORTER_CONFIG)

    def get_dashboard_widget(self) -> QWidget | None:
        """Return a Dashboard summary card showing completed import count."""
        count = 0
        if isinstance(self._engine, ImporterEngine):
            count = self._engine.history.count_imports()
        return ImporterSummaryCard(import_count=count, event_bus=self._event_bus)

    def get_status_bar_widgets(self) -> list[QWidget]:
        """Return optional status bar widgets."""
        return []

    def is_dirty(self) -> bool:
        """Return True if the module has unsaved imported track changes."""
        return super().is_dirty()

    def prompt_save_dialog(self) -> bool:
        """Prompt to save unsaved changes; return True when safe to proceed."""
        return super().prompt_save_dialog()
