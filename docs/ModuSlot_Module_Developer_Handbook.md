# ModuSlot Module Developer Handbook & API Reference (v1.1.0)

**Document Version**: `1.1.0`  
**Target API**: ModuSlot Module API `v1.1.0`  
**Minimum Runtime**: Python `>= 3.11`, PySide6 (Qt 6), SQLite 3 (WAL mode)

ModuSlot is engineered as a zero-knowledge microkernel desktop workbench rather than a monolithic application. The host shell (`moduslot.ui`) provides window framing, navigation, an embedded MQTT broker, isolated SQLite storage, theming, localization, and dependency resolution without any compile-time imports or hardcoded identifiers for domain modules. Every functional capability—whether a CAD workspace, a hardware telemetry bridge, or a third-party plugin—operates behind the unified `BaseModule` contract.

This handbook documents the complete **ModuSlot Module API `v1.0.0`** specification for building, packaging, testing, and maintaining third-party modules.

---

## 1. Microkernel Architecture & Runtime Topology

The host kernel enforces strict separation between **coordination**, **background execution**, and **presentation** so that switching between workspaces never interrupts active hardware connections or background calculations.

### 1.1 Three-Layer Module Pattern

Every ModuSlot module is structured around three collaborating roles defined in `moduslot.core.base_module`:

1. **`BaseModule` (Coordinator)**: Owns the module's identity, lifecycle hooks, menu/toolbar contributions, preferences factory, and dirty-state checks. It bridges the host shell to the module's engine and view.
2. **`BaseEngine` (Headless Worker)**: Inherits from `QObject` (or manages a dedicated `QThread`) to execute polling, hardware I/O, catalog indexing, or solver math off the GUI thread. Engines continue running uninterrupted when the user switches to another module in the sidebar.
3. **`BaseView` (Workspace Canvas)**: Inherits from `QWidget` and lives inside the shell's central `QStackedWidget`. Views are instantiated once and kept alive across navigation switches, preserving zoom, pan, undo stacks, and unsaved edits.

Modules that provide background services or hardware bridges without a primary canvas—such as `scalextric_arc_pro`—declare `"has_view": false` in `module.json` and return `None` from `get_view()`. The shell omits them from the left navigation sidebar while still mounting their status bar widgets and preferences pages.

### 1.2 User Runtime Directory Layout (`~/.moduslot/`)

All mutable user data, third-party plugins, virtual environments, databases, and logs resolve beneath `~/.moduslot/` via `moduslot.core.paths`. Modules must never write runtime state into the application's source tree or working directory.

| Runtime Path | Purpose | Managed By |
| :--- | :--- | :--- |
| `~/.moduslot/config.json` | Global application settings and per-module preference keys | `ConfigManager` |
| `~/.moduslot/modules/<module_id>/` | Third-party user-installed modules and catalog overlays | `ModuleManager` |
| `~/.moduslot/data/<module_id>.db` | Isolated per-module SQLite database (WAL mode) | `DatabaseManager` |
| `~/.moduslot/documents/` | User-saved workspace files (`spaces/`, `tracks/`, `sketches/`) | Domain Modules |
| `~/.moduslot/venv/` | Shared runtime Python `venv` for third-party `python_dependencies` | `VenvManager` |
| `~/.moduslot/languages/<lang>/overrides.json` | User-level translation overrides | `I18nManager` |
| `~/.moduslot/themes/*.qss` | User-supplied QSS visual stylesheets | `ThemeManager` |
| `~/.moduslot/exports/` | Default destination for CSV, JSON, and PDF exports | Domain Modules |
| `~/.moduslot/logs/moduslot.log` | Rotating operational and diagnostic log file | `Logger` |

---

## 2. Module Discovery, Manifest Schema (`module.json`) & SemVer Dependencies

ModuSlot discovers built-in modules under `modules/<module_id>/` and third-party modules under `~/.moduslot/modules/<module_id>/`. Every module directory must contain a valid `module.json` manifest at its root.

### 2.1 Complete `module.json` Schema

The manifest declares identity, entry point, optional project/update URLs, UI capabilities, and all three dependency tiers (peer modules, Python packages, and core services).

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "id": "lap_analytics",
  "name": "Lap Telemetry Analytics",
  "version": "1.0.0",
  "api_version": "1.0.0",
  "description": "Real-time sector timing, telemetry storage, and race pace charts.",
  "author": "Third-Party Developer",
  "url": "<https-project-or-repo-url>",
  "update_url": "<https-version-manifest-url>",
  "icon": "activity",
  "entry_point": "lap_analytics.module:LapAnalyticsModule",
  "has_view": true,
  "dependencies": {
    "parts_manager": "^1.0.0"
  },
  "soft_dependencies": {
    "spaces": ">=1.0.0, <2.0.0"
  },
  "service_dependencies": ["mqtt"],
  "python_dependencies": ["numpy>=1.26.0"]
}
```

The table below defines each manifest field and its runtime validation behavior in `ModuleManager`:

| Field | Type | Required | Default | Behavior & Validation Rules |
| :--- | :--- | :--- | :--- | :--- |
| `id` | `string` | Yes | — | Unique lowercase snake_case identifier; determines database filename and config namespace. |
| `name` | `string` | Yes | — | Human-readable display name shown in the sidebar, Preferences, and status chips. |
| `version` | `string` | Yes | — | Valid SemVer string (`MAJOR.MINOR.PATCH`); malformed versions fail manifest validation. |
| `api_version` | `string` | No | `"1.0.0"` | Target ModuSlot Module API version (`"1.0.0"`). |
| `description` | `string` | Yes | — | Summary displayed in `Preferences -> Installed Modules`. |
| `author` | `string` | Yes | — | Author or organization name. |
| `url` | `string` | No | `null` | Optional `https://` or `http://` URL to the project owner's homepage or GitHub repository, rendered as a clickable link in `Preferences -> Installed Modules`. |
| `update_url` | `string` | No | `null` | Optional `https://` URL pointing to a JSON version manifest (or remote `module.json`) for on-demand SemVer update checks. |
| `entry_point` | `string` | Yes | — | Python import path in `package.module:ClassName` format pointing to a `BaseModule` subclass. |
| `icon` | `string` | Required when `has_view` is `true` | `"puzzle"` | Valid `IconManager` icon token for the 56px left sidebar and Preferences list. All modules with `"has_view": true` **must** declare an explicit `icon` token; `"puzzle"` remains the runtime fallback if omitted or when `has_view` is `false`. |
| `has_view` | `boolean` | No | `true` | Set to `false` for headless background/hardware modules with no central canvas. |
| `dependencies` | `object` | No | `{}` | Hard peer-module requirements mapped to SemVer constraint strings. |
| `soft_dependencies` | `object` | No | `{}` | Optional peer-module integrations mapped to SemVer constraint strings. |
| `service_dependencies` | `array[str]` | No | `[]` | Core host services required by the module (e.g., `["mqtt"]`). |
| `python_dependencies` | `array[str]` | No | `[]` | PyPI requirement specifiers provisioned automatically into `~/.moduslot/venv/`. |

### 2.2 Semantic Versioning (SemVer) Dependency Resolution

At startup, `DependencyResolver` (`moduslot.core.resolver`) parses every discovered manifest, detects cycles via depth-first search, and computes a topological initialization order. Version constraints use standard SemVer range expressions:

* **Caret (`^1.0.0`)**: Compatible with `>=1.0.0, <2.0.0` (locks major version).
* **Tilde (`~1.2.0`)**: Compatible with `>=1.2.0, <1.3.0` (locks minor version).
* **Explicit Bounds (`>=1.0.0, <2.0.0` or `==1.0.0`)**: Exact comparator clauses joined by commas.

Hard and soft dependencies behave differently when a peer module is missing, disabled, or out of range:

1. **Hard Dependencies (`dependencies`)**: If a required module is missing, disabled, or fails its SemVer check, the dependent module is **blocked from loading** and recorded in `failed_modules` with a diagnostic message surfaced in `Preferences -> Installed Modules`.
2. **Soft Dependencies (`soft_dependencies`)**: If an optional peer module is absent or disabled, the dependent module **still loads normally**. If the peer module *is* present and enabled, `DependencyResolver` validates its SemVer range; an incompatible version logs a warning and disables the optional integration without crashing the module. Always check availability at runtime via `self.context.app.module_manager.get_module("<peer_id>")` before calling peer APIs.

### 2.3 Python Package Provisioning (`VenvManager`)

Before any module code is imported, `ModuleManager.bootstrap_module_dependencies()` inspects `python_dependencies` in `module.json` (and any `requirements.txt` inside `~/.moduslot/modules/<module_id>/`). `VenvManager` creates `~/.moduslot/venv/` if missing, installs declared packages via `pip`, and mounts the isolated `site-packages` directory into `sys.path` via `site.addsitedir()`. If installation fails, `ModuleManager` contains the failure, logs the `pip` output to `moduslot.log`, and disables only the affected module.

### 2.4 Service Dependencies (`service_dependencies`)

Modules that rely on an asynchronous host service such as `mqtt` must declare `"service_dependencies": ["mqtt"]` rather than assuming the broker is connected during `initialize()`. Because the embedded MQTT broker may start after modules initialize—or be toggled off and on at runtime—modules should subscribe to `EventBus.mqtt_status_changed` in `initialize()`, defer publishing until `"connected"` is emitted, halt active publishing on `"disconnected"` or `"error"`, and disconnect their subscription in `teardown()`.

### 2.5 Project Links (`url`) & Remote Version Checking (`update_url`)

Third-party modules can expose optional metadata URLs in `module.json` to surface documentation links and update notifications inside `Preferences -> Installed Modules`:

* **Project / Repository Link (`url`)**: Accepts `http://` or `https://` URLs (all non-HTTP schemes are rejected). When present, the Installed Modules inspector renders a clickable link so users can open the author's homepage, documentation, or GitHub repository in their default browser.
* **Version Check Endpoint (`update_url`)**: Accepts an `https://` URL returning a lightweight JSON document containing at least a SemVer `"version"` field (either a dedicated `version.json` or a remote `module.json`):

```json
{
  "version": "1.2.0",
  "release_url": "<https-release-notes-url>",
  "notes": "Added sector split comparison chart."
}
```

When the user triggers **Check for Updates** in `Preferences -> Installed Modules`, ModuSlot fetches `update_url` asynchronously off the UI thread with a short request timeout, compares the remote `"version"` against the installed `version` using SemVer precedence, and displays an update badge (linking to `release_url` or `url`) if a newer version is available. ModuSlot never downloads or installs packages automatically during an update check.

---

## 3. Module Lifecycle, Background Engines & `is_dirty()` Safe Shutdown

Understanding the exact order in which the host shell calls lifecycle hooks prevents resource leaks, orphaned threads, and lost user edits.

### 3.1 `ModuleContext` Injection

When `ModuleManager` instantiates a `BaseModule` subclass, it passes a `ModuleContext` instance to `__init__(self, context: ModuleContext)`. Avoid heavy I/O or UI construction inside `__init__`; defer resource allocation to `initialize()`.

| `ModuleContext` Attribute | Type | Description |
| :--- | :--- | :--- |
| `module_id` | `str` | Canonical module identifier from `module.json`. |
| `app` | `ModuSlotApplication` | Reference to the host application instance. |
| `db_path` | `Path` | Resolved SQLite path (`~/.moduslot/data/<module_id>.db`). |
| `event_bus` | `EventBus` | Shared Qt Signal/Slot bus for toasts, navigation, and status events. |
| `mqtt_service` | `MqttService` | Shared MQTT client bridge for hardware telemetry and topic subscriptions. |
| `i18n` | `I18nManager` | Localization translator (`t(key, default=...)`). |
| `venv_manager` | `VenvManager` | Runtime virtual environment manager. |

### 3.2 Lifecycle Hook Sequence

The host shell invokes lifecycle hooks deterministically across startup, runtime enable/disable, navigation, and shutdown:

1. **`initialize(self) -> None`**: Called after dependencies are resolved and `VenvManager` has mounted `site-packages`. Run database migrations, load initial configuration from `ConfigManager`, construct the `BaseEngine` and `BaseView`, and connect `EventBus` signals.
2. **`on_view_activated(self) -> None`**: Called whenever the user selects this module in the left sidebar and its `BaseView` becomes current in `QStackedWidget`. Refresh stale read-only views or resume canvas animations here.
3. **`on_view_deactivated(self) -> None`**: Called when the user switches away to another module. Do **not** prompt to save unsaved work here—navigation between modules is strictly non-destructive.
4. **`deactivate(self) -> None` / `teardown(self) -> None`**: Called when the user disables the module in `Preferences -> Installed Modules` or during application shutdown (`aboutToQuit`). Before disabling or cascade-disabling any enabled module, `ModuleManager` first checks `module.is_dirty()` and invokes `module.prompt_save_dialog()`; if `prompt_save_dialog()` returns `False`, deactivation is aborted and the module remains enabled. When deactivation proceeds, stop background `BaseEngine` threads, cancel pending scans, unsubscribe from `EventBus` and `MqttService`, hide status bar widgets, and release hardware handles.

### 3.3 Implementing `is_dirty()` & `prompt_save_dialog()`

Both `MainWindow.closeEvent()` (on application shutdown) and `ModuleManager.set_module_enabled(..., False)` (when disabling a module or cascade-disabling its dependents in `Preferences -> Installed Modules`) check `module.is_dirty()` before unloading.

* **`is_dirty(self) -> bool`**: Return `True` if the module holds uncommitted document edits (for example, an unsaved `QUndoStack` or modified workspace state); otherwise return `False`.
* **`prompt_save_dialog(self) -> bool`**: Called only when `is_dirty()` returns `True`. Present a modal `QMessageBox` offering **Save**, **Discard**, and **Cancel**:
  * If the user chooses **Save** and the save succeeds (or chooses **Discard**), return `True` so shutdown or module deactivation continues.
  * If the user chooses **Cancel** (or cancels a Save As file dialog), return `False` so `MainWindow.closeEvent()` aborts the close—or `ModuleManager` aborts deactivation and reverts the Preferences checkbox—preserving the workspace.

### 3.4 Background Threading with `BaseEngine`

Long-running work (BLE polling, solver beam search, catalog scanning) must run in `BaseEngine` off the main Qt event loop. `BaseEngine` inherits from `QObject` and exposes standard signals:

* `toast_requested = Signal(str, str, str)` — `(title, message, level)` where `level` is `"info"`, `"success"`, `"warning"`, or `"error"`.
* `status_badge_updated = Signal(str, str)` — `(badge_text, state)`.
* `mqtt_publish_requested = Signal(str, bytes, int)` — `(topic, payload, qos)`.

Implement `start(self) -> None`, `stop(self) -> None`, and `is_running(self) -> bool`. Always communicate from worker threads back to `BaseView` via queued Qt signals, never by mutating `QWidget` or `QGraphicsScene` state directly from a background thread.

---

## 4. Desktop Shell UI Integration Contracts

The host shell mounts module UI dynamically into six dedicated zones. Every hook on `BaseModule` has a safe default return value so modules only implement the zones they use.

### 4.1 Native Button Bar (`get_toolbar_actions`)

Directly below the menu bar sits a single-row, non-movable `QToolBar` (~36–40px height). When a module becomes active, the shell clears the previous module's actions and populates the bar from:

```python
def get_toolbar_actions(self) -> list[QAction | QWidget]:
    return []
```

To keep the toolbar responsive across all three user toolbar display preferences (**`ToolButtonIconOnly`**, **`ToolButtonTextOnly`**, **`ToolButtonTextBesideIcon`**) and theme swaps:

* **Icon + Text Parity (Mandatory)**: Every `QAction` (and any custom toolbar button) returned by `get_toolbar_actions()` **must** provide **both**:
  1. An icon fetched from `IconManager` so wireframe icons re-tint automatically on Dark/Light/High-Contrast theme changes (omitting the icon leaves `ToolButtonIconOnly` blank).
  2. A descriptive, translated text label resolved via `self.context.i18n.t(...)` (omitting the text leaves `ToolButtonTextOnly` blank, and `ToolButtonTextBesideIcon` requires both).
* Use `QAction.setCheckable(True)` with an exclusive `QActionGroup` (or a segmented `QButtonGroup` pill widget) for mutually exclusive tool modes such as `[ Select | Draw ]` or `[ 2D | 3D | Split ]`.
* Insert separator actions (`sep = QAction(self); sep.setSeparator(True)`) to group related controls cleanly.

### 4.2 Multi-Panel Dockable Workspace (`get_dock_panels` & `DockPanelSpec`)

The shell provides a native Qt multi-dock workspace (`setDockNestingEnabled(True)`) supporting tabbing (`tabifyDockWidget`), stacking/splitting (`splitDockWidget`), dragging across all four dock areas (`Left`, `Right`, `Top`, `Bottom`), and floating to independent windows. Implement:

```python
from PySide6.QtCore import Qt
from moduslot.modules.base import DockPanelSpec


def get_dock_panels(self) -> list[DockPanelSpec]:
    return [
        DockPanelSpec(
            panel_id="properties",
            title=self.context.i18n.t("my_plugin.dock_title", default="Properties"),
            widget=self.dock_widget,
            area=Qt.DockWidgetArea.RightDockWidgetArea,
        )
    ]
```

* Return one or more `DockPanelSpec` entries (`panel_id`, `title`, `widget`, `area`, optional `split_with` / `split_orientation`, `tabify_with`, `allowed_areas`, and `visible`). Do **not** wrap `widget` in your own `QDockWidget`—the shell creates a `QDockWidget` with deterministic `objectName = f"{module_id}.{panel_id}"`, exposes its `toggleViewAction()` in the **View** menu, and persists the user's layout per module under `ui.dock_layouts.<module_id>` in `ConfigManager`.
* Return `[]` if your module does not use side panels.
* **Contextual Visibility**: Override `should_show_dock_panel(self, panel_id: str = "") -> bool` (default `True`) to hide panels when a sub-view has no editable context (for example, a read-only History tab), and call `self.sync_dock_panels()` whenever that state changes. `MainWindow` hides the panels without overwriting the user's saved layout.
* **Layout Reset & Multi-Monitor Safety**: Users can restore any module's default `DockPanelSpec` arrangement via **View → Reset Panel Layout**, and off-screen floating docks are automatically clamped back into view if a monitor is disconnected.

> **Migrating External Modules from the Legacy Single-Dock Hook**: If an older third-party module returned `(title, widget)` from a single-dock method, replace it with:
> ```python
> def get_dock_panels(self) -> list[DockPanelSpec]:
>     if self._dock is None:
>         return []
>     return [DockPanelSpec(panel_id="properties", title="My Properties", widget=self._dock)]
> ```

### 4.3 Preferences Panel (`get_preferences_widget` & `save_settings`)

`PreferencesDialog` uses a two-column vertical layout: core tabs (`General`, `MQTT Service`, `Installed Modules`), a non-selectable `── MODULE SETTINGS ──` separator, and one dedicated page per enabled module that implements:

```python
def get_preferences_widget(self) -> Optional[QWidget]:
    return None
```

Because `PreferencesDialog` is modal and destroyed when closed, **never return a long-lived cached widget owned by the module**—Qt/Shiboken will delete the C++ object when the dialog closes and raise a `RuntimeError` on the next open. Instead, construct and return a **fresh `QWidget` instance** each time `get_preferences_widget()` is called, initializing its controls from `ConfigManager` under your module's dedicated namespace (`<module_id>.<setting_key>`) to avoid key collisions in `~/.moduslot/config.json`.

Implement a `save_settings(self) -> None` method on your returned preferences widget. When the user clicks **Apply** or **OK**, `PreferencesDialog` calls `save_settings()` on every active module preferences widget, persists `config.json`, and emits preference-change notifications.

### 4.4 Dynamic Menu Additions (`get_menu_actions`)

The host `QMenuBar` provides static top-level menus: `File`, `Edit`, `View`, `Tools`, `Modules`, and `Help`. The `Modules` menu automatically lists every enabled visual (`has_view: true`) module for quick switching (even if the user hides links in the left sidebar via right-click). Active modules inject contextual actions into these menus via:

```python
def get_menu_actions(self) -> dict[str, list[QAction]]:
    return {}
```

* Return a dictionary keyed by menu title (for example, `{"File": [new_act, open_act, recent_menu_act, save_act], "Tools": [validate_act]}`).
* Avoid binding global `File` shortcuts (`Ctrl+N`, `Ctrl+O`, `Ctrl+S`) statically in the shell; attach them to your module's `QAction` instances with `Qt.ShortcutContext.WindowShortcut` so shortcuts belong cleanly to whichever module is active.
* When the user navigates to another module, the shell automatically removes all previously injected actions and restores the baseline host menus.

### 4.5 Global Status Bar & Dashboard Cards

Modules can surface lightweight operational indicators and summary metrics outside their main workspace without pulling focus from the active canvas:

* **Status Bar (`get_status_bar_widgets(self) -> list[QWidget]`)**: Return compact status pills (such as hardware connection LEDs). On `teardown()`, hide your status widgets and stop polling; the shell also toggles visibility automatically via `refresh_status_bar_modules()` when modules are enabled or disabled in Preferences.
* **Dashboard (`get_dashboard_widget(self) -> Optional[QWidget]`)**: Return a compact summary card widget (`QFrame`) for the home `dashboard` module to display live counts, recent documents, or hardware status without `dashboard` needing any static import of your module.
  * **Per-Module Visibility Preference**: Guard `get_dashboard_widget()` with `if not self.is_dashboard_widget_visible(): return None`. `BaseModule.is_dashboard_widget_visible()` checks `module_settings.<module_id>.show_dashboard_widget` (and `modules.<module_id>.show_dashboard_widget`, defaulting to `True`).
  * **Live Refresh (`EventBus.dashboard_changed`)**: Expose a **Dashboard Widget** preference section (`DashboardWidgetPreferencesSection` or `ModuleDashboardPreferencesWidget` from `moduslot.ui.preferences.dashboard_section`) in `get_preferences_widget()` and emit `event_bus.dashboard_changed.emit()` in `save_settings()` so `dashboard` adds or removes the card immediately without restarting.

### 4.6 Integrated Help System (`get_help_topics`, `get_active_help_topic_id` & `docs/help.json`)

ModuSlot provides a unified, searchable, modeless Help Browser (`Help -> ModuSlot Help` / `F1`) backed by `HelpRegistry` (`moduslot.core.help`). Modules integrate into the Help Browser without modifying any host code using either a **declarative** or **programmatic** approach:

1. **Declarative Help (Zero-Boilerplate — Recommended for Static Docs)**:
   Place Markdown help pages under `<module_id>/docs/help/*.md` and list them in `<module_id>/docs/help.json`:
   ```json
   {
     "topics": [
       {
         "id": "overview",
         "title": "Overview",
         "file": "help/overview.md",
         "order": 10,
         "keywords": ["basics", "getting started"]
       }
     ]
   }
   ```
   When `get_help_topics()` returns `[]`, `ModuleManager` automatically calls `HelpRegistry.discover_module_help(module_dir, module_id)` during module initialization (falling back to sorted `<module_id>/docs/help/*.md` files if `help.json` is absent) and unregisters those topics automatically on `teardown()` / `deactivate()`. Paths in `help.json` are resolved strictly relative to `<module_dir>/docs/`.

2. **Programmatic Help (Dynamic / Localized Titles)**:
   Override `get_help_topics(self) -> list[HelpTopic]` on `BaseModule` when topic titles need `i18n.t(...)` translation or dynamic inline Markdown:
   ```python
   from pathlib import Path
   from moduslot.core.help import HelpTopic


   def get_help_topics(self) -> list[HelpTopic]:
       return [
           HelpTopic(
               id="overview",
               title=self.context.i18n.t("my_plugin.help_overview", default="Overview"),
               content_path=Path(__file__).parent / "docs" / "help" / "overview.md",
               order=10,
               keywords=["basics"],
           )
       ]
   ```

3. **Context-Sensitive `F1` Routing**:
   Override `get_active_help_topic_id(self) -> Optional[str]` to return a specific topic ID (for example, based on the active tab or tool) when the user presses `F1`. If omitted (`None`), `F1` opens the Help Browser to your module's first registered topic.

4. **Cross-Topic Links**:
   Inside Markdown help files, link to other registered topics using `moduslot-help://<topic_id>` (for example, `[Snapping](moduslot-help://track_designer.snapping)`). Standard `https://` links open in the system browser.

### 4.7 Opt-In Inline Summaries, Click-Through Help (`HelpLinkButton`) & Illustrated Help Images

ModuSlot provides an **opt-in two-tier in-app help pattern** (`moduslot.ui.widgets.help_link`) so end users can understand controls at a glance and click straight into detailed documentation without coupling modules to `MainWindow`:

1. **Tier 1 — Localized Tooltips (`attach_help_tooltip_key` / `attach_help_tooltip`)**:
   Every tooltip and inline summary **must** be stored in `<module_id>/i18n/en.json` under `<module_id>.help.<key>` and resolved via `i18n.t(...)` (never hardcoded untranslated strings):
   ```python
   from moduslot.ui.widgets.help_link import attach_help_tooltip_key

   attach_help_tooltip_key(
       self.mode_combo,
       "my_plugin.help.mode",
       "Explain what this option changes and why a user would pick it.",
       i18n=self.context.i18n,
   )
   ```
2. **Tier 2 — Compact `?` Click-Through Links (`HelpLinkButton` & `EventBus.help_requested`)**:
   Place a `HelpLinkButton` beside section headers or toolbars to open `HelpDialog` directly to a registered `topic_id` over `EventBus.help_requested(topic_id)`:
   ```python
   from moduslot.ui.widgets.help_link import HelpLinkButton

   help_btn = HelpLinkButton(
       "my_plugin.overview",
       self.context.i18n.t(
           "my_plugin.help.overview_topic",
           default="Open detailed help for My Plugin.",
       ),
       event_bus=self.context.event_bus,
       i18n=self.context.i18n,
       parent=self,
   )
   ```
   Any module widget can also emit `self.context.event_bus.help_requested.emit("<topic_id>")` directly. If an unknown `topic_id` is requested, `HelpDialog` falls back gracefully to the module's overview topic or workbench home without raising.
3. **Illustrated Help Pages (`<module_id>/docs/help/images/`)**:
   Store screenshots and diagrams under `<module_id>/docs/help/images/` and embed them with relative Markdown links such as `![Settings](images/settings.png)`. Both `HelpDialog` and `scripts/sync_wiki.py` resolve and mirror these images automatically (and `scripts/sync_wiki.py --check` validates that every image path and `HelpLinkButton` `topic_id` resolves).
4. **Full Legacy & Third-Party Backwards Compatibility**:
   `HelpLinkButton`, `attach_help_tooltip_key`, `docs/help/`, and `docs/help/images/` are **strictly opt-in**. Legacy or third-party modules without tooltips, `?` buttons, or help files continue to load, validate, and run with zero warnings or errors.

---

## 5. Isolated SQLite Storage & Schema Migrations

Tabular records, device inventories, and telemetry logs must be stored in each module's own SQLite database at `~/.moduslot/data/<module_id>.db`, managed by `DatabaseManager` (`moduslot.services.db`). Cross-module SQLite table access is prohibited; share data across modules only through public Python methods on the module/engine or via `EventBus`.

### 5.1 WAL Mode & Connection Lifecycle

`DatabaseManager` configures every module database with `PRAGMA journal_mode=WAL` and `PRAGMA foreign_keys=ON` to allow concurrent reads without write-lock contention. During application shutdown, `DatabaseManager.close_all()` checkpoints WAL journals and closes all open connections cleanly.

### 5.2 Numbered Schema Migrations

Store schema definitions as ordered, idempotent SQL migration files inside your module's `migrations/` directory (for example, `migrations/001_initial_schema.sql`, `migrations/002_add_notes_column.sql`). On `initialize()`, pass your migrations directory to `DatabaseManager` so pending migrations execute in lexical order and are recorded in the database's `schema_migrations` tracking table.

```sql
-- migrations/001_initial_schema.sql
CREATE TABLE IF NOT EXISTS sensor_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id TEXT NOT NULL,
    lane_id INTEGER NOT NULL,
    lap_time_ms INTEGER NOT NULL,
    recorded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_sensor_events_device
    ON sensor_events(device_id);
```

Always structure repository queries cleanly inside a dedicated `storage.py` or `db.py` module, use parameterized SQL (`?` placeholders) exclusively, and pass `self.context.db_path` (or a `tmp_path` override in tests) into your repository constructor so unit tests remain isolated from `~/.moduslot/data/`.

---

## 6. Event Bus, MQTT Telemetry, Internationalization & Theming

### 6.1 Internal `EventBus` Signals

`EventBus` (`moduslot.services.event_bus`) relays thread-safe Qt signals across the host shell and modules:

| Signal | Signature | Purpose |
| :--- | :--- | :--- |
| `toast_requested` | `(title: str, message: str, level: str)` | Displays a non-blocking animated toast (`info`, `success`, `warning`, `error`). |
| `mqtt_status_changed` | `(state: str)` | Broadcasts `"disconnected"`, `"connecting"`, `"connected"`, or `"error"`. |
| `preferences_requested` | `(module_id: str)` | Opens `PreferencesDialog` directly to the specified module's settings page. |
| `switch_module` | `(module_id: str, payload: dict)` | Navigates to another module and passes an optional hand-off payload. |

### 6.2 External `MqttService` Telemetry

Modules communicating with external hardware or microcontrollers publish and subscribe through `self.context.mqtt_service` using the `moduslot/` topic prefix:

* **Module Telemetry**: `moduslot/hardware/<module_id>/<device_id>/<metric>` (e.g., `status`, `trigger`, `speed`).
* **Toast Bridge**: Publishing to `moduslot/toast` or `moduslot/<module_id>/toast` automatically routes the payload into `EventBus.toast_requested`.
* Always guard `mqtt_service.publish(...)` calls against disconnected states so module teardown never logs spurious publish warnings.

### 6.3 Internationalization (i18n) & QSS Design Tokens

ModuSlot decouples user-facing text and visual styling from module code so third-party plugins inherit active translations and Dark/Light/High-Contrast themes automatically:

* **Mandatory `i18n` Language Files**: **All** user-facing strings—menu items, toolbar actions, dock panel titles, form labels, buttons, tooltips, dialogs, status badges, and dynamic help titles—**must** be defined in `<module_id>/i18n/en.json` and resolved via `self.context.i18n.t("<module_id>.<key>", default="...")`. Never hardcode raw user-facing string literals in Python UI code. The lookup hierarchy checks `~/.moduslot/languages/<lang>/overrides.json`, then module dictionaries, then `default` English fallbacks.
* **Theming**: Never hardcode hex colors (`#0B0F19`, `#FFFFFF`) in widget stylesheets. Use semantic object names (`setObjectName(...)`) and QSS CSS variables (`var(--bg-canvas)`, `var(--bg-surface)`, `var(--bg-card)`, `var(--border-subtle)`, `var(--text-primary)`, `var(--text-secondary)`, `var(--accent)`), and reconnect/refresh custom painted `QGraphicsScene` items on `ThemeManager.theme_changed`.

### 6.4 Reading Track Layout Documents (`~/.moduslot/documents/tracks/*.json`)

Modules that consume saved Track Designer layouts (such as race control or telemetry plugins) should read layout-level settings from the document's `metadata` object rather than inferring them solely from hardware part numbers (for example, dual-mode powerbases like `C8435` can operate in either analog or digital mode):

| Field | Values | Default (if omitted) | Notes |
| :--- | :--- | :--- | :--- |
| `metadata.track_mode` | `"analog"` \| `"digital"` | `"analog"` | Automatically locked to `"digital"` when digital-only parts are installed; user-toggleable when only dual-mode parts are present. |
| `metadata.flow_direction` | `"forward"` \| `"reverse"` | `"forward"` | Travel direction relative to the primary start-grid / powerbase anchor (`port_entry -> port_exit` vs. `port_exit -> port_entry`); locked when directional parts are present. |

Always fall back cleanly to `"analog"` and `"forward"` when reading legacy `.json` track files that omit these keys:

```python
metadata = track_data.get("metadata", {})
track_mode = metadata.get("track_mode", "analog")
flow_direction = metadata.get("flow_direction", "forward")
io_nodes = track_data.get("io_nodes", [])
```

#### Configured Track Sensors & I/O (`io_nodes` + `IoDiscoveryRegistry`)

Track layouts store configured sensors and actuators in the optional top-level `io_nodes` list (see `ModuSlot_Track_Designer_File_Specification` Section 3.5). Each entry describes a logical `role` (`lap_gate`, `sector_gate`, `pit_entry`, `pit_exit`, `speed_trap`, `start_lights`, `flag_indicator`, `power_relay`), its physical anchor (`instance_id`, `lane`, `offset_mm`), and its `bound_endpoint` (`"<module_id>/<device_id>/<endpoint_id>"`).

Because modules never import each other directly, both I/O **providers** (hardware bridges, virtual units, simulators) and **consumers** (race control, telemetry, displays) interface exclusively through `self.context.io_registry` (`IoDiscoveryRegistry`), `self.context.mqtt_service`, and `self.context.event_bus`. See **`ModuSlot_IO_Discovery_Contract.md`** for the complete `IoDeviceManifest` / `IoEndpoint` schemas, standardized `kind` taxonomy (`trigger`, `lights`, `relay`, `race_control`, `car_control`, `display`), MQTT topic patterns, and reactive lifecycle rules:

* **Inspect live devices & endpoints**: Call `io_registry.list_devices(online_only=True)` or `io_registry.list_endpoints(direction="input" | "output")` to check which `bound_endpoint` keys from `io_nodes` are currently online and what `commands` outputs support.
* **Receive sensor triggers**: Connect to `io_registry.io_event_received(endpoint_key: str, payload: dict)` and match `endpoint_key` against the track's `io_nodes` (e.g., `role == "lap_gate"` or `"sector_gate"`).
* **Drive track outputs**: Call `io_registry.send_output_command(self.context.mqtt_service, endpoint_key, payload)` for bound `start_lights`, `flag_indicator`, or `power_relay` nodes.

---

## 7. Testing, Quality Gates & Module API v1.0.0 Reference

### 7.1 Colocated Testing & Quality Standards

All tests for a module live inside `<module_dir>/tests/` and must adhere to the repository's quality gates:

* **Strict Isolation**: Never read from or write to `~/.moduslot/`. Override paths with `pytest`'s `tmp_path` and `monkeypatch` fixtures.
* **Coverage & Linting**: Maintain `>= 90%` branch and line coverage (`pytest --cov=<module> --cov-fail-under=90`), pass `ruff check .` and `ruff format --check .`, and never use `# noqa` or `# type: ignore` suppressions.
* **Contract Tests**: Verify `get_dock_panels()` returns a `list[DockPanelSpec]`, `get_preferences_widget()` can be opened and closed multiple times without Shiboken lifetime errors, `teardown()` halts all worker threads, and `is_dirty()` / `prompt_save_dialog()` handle cancel safely.

### 7.2 Module API `v1.0.0` Contract Summary

The following table summarizes every method on `BaseModule` in **Module API `v1.0.0`**:

| Method | Return Type | Default | Lifecycle / Contract Note |
| :--- | :--- | :--- | :--- |
| `get_id(self)` | `str` | Abstract | Must match `id` in `module.json`. |
| `get_engine(self)` | `Optional[BaseEngine]` | Abstract | Return `None` only if the module has no background worker. |
| `get_view(self)` | `Optional[BaseView]` | Abstract | Return `None` when `"has_view": false` in `module.json`. |
| `initialize(self)` | `None` | No-op | Run migrations, load config, wire `EventBus` & `MqttService`. |
| `teardown(self)` | `None` | No-op | Stop `BaseEngine`, disconnect signals, hide status bar widgets. |
| `deactivate(self)` | `None` | No-op | Invoked when disabled in Preferences; delegates to `teardown()`. |
| `on_view_activated(self)` | `None` | No-op | Called when module view becomes active in `QStackedWidget`. |
| `on_view_deactivated(self)` | `None` | No-op | Called when navigating away; must remain non-destructive. |
| `is_dirty(self)` | `bool` | `False` | Checked by `MainWindow.closeEvent()` before shutdown and `ModuleManager` before deactivation. |
| `prompt_save_dialog(self)` | `bool` | `True` | Return `False` to abort shutdown or module deactivation (user canceled). |
| `get_toolbar_actions(self)` | `list[QAction \| QWidget]` | `[]` | Populates single-row top `QToolBar` (every action needs both `IconManager` icon and `i18n.t(...)` text). |
| `get_menu_actions(self)` | `dict[str, list[QAction]]` | `{}` | Injects actions under `File`, `Edit`, `View`, `Tools`, `Help`. |
| `get_dock_panels(self)` | `list[DockPanelSpec]` | `[]` | Mounts one or more independent dockable `QDockWidget` panels with persisted per-module layouts (`ui.dock_layouts.<module_id>`); never wrap widgets in `QDockWidget`. |
| `should_show_dock_panel(self, panel_id)` | `bool` | `True` | Controls contextual visibility of a panel without overwriting the user's saved layout; notify shell via `sync_dock_panels()`. |
| `get_preferences_widget(self)` | `Optional[QWidget]` | `None` | Return a **fresh** widget per call implementing `save_settings()`. |
| `get_status_bar_widgets(self)` | `list[QWidget]` | `[]` | Compact status pills toggled on enable/disable. |
| `get_dashboard_widget(self)` | `Optional[QWidget]` | `None` | Optional summary card rendered on the home Dashboard. |
| `get_help_topics(self)` | `list[HelpTopic]` | `[]` | Contributes `HelpTopic` entries; falls back to `<module_id>/docs/help.json` when empty. |
| `get_active_help_topic_id(self)` | `Optional[str]` | `None` | Optional context-sensitive topic ID opened when `F1` is pressed while active. |

### 7.3 Minimal Starter Module Template

A minimal compliant third-party module under `~/.moduslot/modules/my_plugin/` includes `module.json`, `module.py`, `migrations/001_initial_schema.sql`, `i18n/en.json`, and `docs/` (for module-owned specifications, file format docs, and user/developer manuals, mirroring built-in `modules/<module_id>/docs/`), alongside `tests/test_contract.py`:

```python
# ~/.moduslot/modules/my_plugin/module.py
from pathlib import Path
from typing import Optional
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QLabel, QVBoxLayout, QWidget

from moduslot.core.base_module import BaseEngine, BaseModule, BaseView, ModuleContext


class MyPluginView(BaseView):
    def __init__(self, title_text: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(title_text))


class MyPluginModule(BaseModule):
    def __init__(self, context: ModuleContext) -> None:
        super().__init__(context)
        self._view: Optional[MyPluginView] = None
        self._dock: Optional[QWidget] = None
        self._dirty = False

    def get_id(self) -> str:
        return "my_plugin"

    def get_engine(self) -> Optional[BaseEngine]:
        return None

    def get_view(self) -> Optional[BaseView]:
        return self._view

    def initialize(self) -> None:
        migrations_dir = Path(__file__).parent / "migrations"
        if migrations_dir.exists():
            self.context.app.db_manager.run_migrations(self.context.db_path, migrations_dir)
        t = self.context.i18n.t
        self._view = MyPluginView(t("my_plugin.workspace_title", default="My Plugin Workspace"))
        self._dock = QLabel(t("my_plugin.dock_placeholder", default="Properties"))

    def teardown(self) -> None:
        self._view = None
        self._dock = None

    def get_dock_panels(self) -> list[DockPanelSpec]:
        if self._dock is None:
            return []
        title = self.context.i18n.t("my_plugin.dock_title", default="My Plugin Properties")
        return [DockPanelSpec(panel_id="properties", title=title, widget=self._dock)]

    def get_menu_actions(self) -> dict[str, list[QAction]]:
        label = self.context.i18n.t("my_plugin.run_check", default="Run Check")
        action = QAction(label, self._view)
        return {"Tools": [action]}

    def is_dirty(self) -> bool:
        return self._dirty

    def prompt_save_dialog(self) -> bool:
        return True
```
