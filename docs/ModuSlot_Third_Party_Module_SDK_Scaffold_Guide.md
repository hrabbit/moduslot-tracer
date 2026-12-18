# ModuSlot Third-Party Module SDK & Scaffold Guide (v1.0.5)

**Target API**: ModuSlot Module API `v1.0.0`  
**Companion References**: `ModuSlot_Module_Developer_Handbook.md`, `ModuSlot_IO_Discovery_Contract.md`  
**Recommended Setup**: Importable `moduslot` package in an isolated virtual environment (Option A)

This guide gives a developer or AI coding agent (`agy`) everything needed to bootstrap, develop, test, and smoke-test a standalone third-party ModuSlot module from a clean directory—**without modifying or having write access to the main ModuSlot framework repository**.

---

## 1. Recommended Architecture: Isolated Plugin Repository

Keep the module in its **own repository** separate from the ModuSlot application codebase. Place tooling, tests, and documentation at the repository root, and keep the distributable plugin inside a single `<module_id>/` subfolder:

```text
moduslot-<module-slug>/
├── AGENTS.md                                      # Scoped rules for agy
├── README.md
├── pyproject.toml                                 # ruff + pytest + coverage config
├── .gitignore
├── docs/
│   ├── ModuSlot_Module_Developer_Handbook.md
│   ├── ModuSlot_IO_Discovery_Contract.md
│   └── ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md
├── <module_id>/                                   # Distributable plugin directory
│   ├── __init__.py
│   ├── module.json
│   ├── module.py
│   ├── docs/                                      # Module-owned specs, manuals & F1 help
│   │   ├── README.md
│   │   ├── help.json                              # Declarative Help Browser index
│   │   └── help/
│   │       └── overview.md                        # Starter F1 help page
│   ├── migrations/
│   │   └── 001_initial_schema.sql
│   └── i18n/
│       └── en.json
└── tests/
    ├── __init__.py
    └── test_contract.py
```

**Why keep `<module_id>/` as a subfolder?**  
When `<module_id>/` is linked into `~/.moduslot/modules/<module_id>`, ModuSlot only sees the clean plugin package—not `.git/`, `.venv/`, `tests/`, or `docs/`.

**Repo-root `docs/` vs. `<module_id>/docs/`**:
* `docs/` (repo root) holds **host framework** references (`ModuSlot_Module_Developer_Handbook.md`, `ModuSlot_IO_Discovery_Contract.md`, `ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md`).
* `<module_id>/docs/` holds **module-owned** documentation (file format specs, catalog manuals, architecture notes), matching built-in `modules/<module_id>/docs/`.

---

## 2. Bootstrapping a New Module Workspace

### Path A — Using the ModuSlot CLI (`init-module`)
If the installed ModuSlot CLI includes `init-module` (Task 116):

```bash
python -m moduslot init-module my_plugin --dir ~/dev/moduslot-my-plugin
cd ~/dev/moduslot-my-plugin
```

For headless background/hardware modules with no central canvas, pass `--no-view`.

### Path B — Manual Bootstrap from an Empty Directory
When starting in an empty directory without the CLI generator, create the layout in Section 1 using the starter templates in Section 5 below.

---

## 3. Environment Setup (`.venv` + `moduslot` Package)

Create a local virtual environment inside the plugin repository and install `moduslot` as a non-editable dependency (or wheel) alongside the test/lint toolchain (`pytest`, `pytest-qt`, `pytest-cov`, `ruff`).

### Important Dependency Rule (`.venv` vs. `~/.moduslot/venv/`)
* **During development (`pytest`)**: The module runs inside this repo's `.venv/`, so any third-party libraries the module imports must be listed in `pyproject.toml` (`dependencies` / `optional-dependencies`) and installed in `.venv/`.
* **At runtime for end-users**: ModuSlot's `VenvManager` reads `python_dependencies` from `<module_id>/module.json` and provisions them into `~/.moduslot/venv/`. Keep both lists in sync.

---

## 4. Two-Layer Testing & Isolated Live Smoke Runs

### Layer 1 — Fast Headless Unit & Contract Tests (`pytest`)
Run after every edit:

```bash
QT_QPA_PLATFORM=offscreen pytest
ruff check .
ruff format --check .
```

All tests must be strictly isolated:
* Never read from or write to `~/.moduslot/`.
* Use `pytest`'s `tmp_path` and `monkeypatch` fixtures for SQLite databases, config files, and documents.
* Verify `get_dock_panels()` returns `list[DockPanelSpec]`, `get_preferences_widget()` repeated open/close safety, `teardown()`, and `is_dirty()` / `prompt_save_dialog()` cancel handling.

### Layer 2 — Live App Integration Smoke Test (Isolated `HOME`)
Never launch ModuSlot against the user's personal `~/.moduslot/` directory during automated agent runs. Instead, use a temporary directory as an isolated `HOME` (for example, via `init-module --symlink --moduslot-home <temp_home>/.moduslot`), then launch ModuSlot headlessly with `QT_QPA_PLATFORM=offscreen python -m moduslot` and `HOME` pointing to `<temp_home>`.

Inspect `<temp_home>/.moduslot/logs/moduslot.log` to confirm:
1. `ModuleManager` discovered `<module_id>` and validated `module.json`.
2. `DependencyResolver` satisfied all `dependencies` / `soft_dependencies`.
3. `VenvManager` mounted `python_dependencies` without errors.
4. `initialize()` and `teardown()` completed cleanly with zero uncaught exceptions.

---

## 5. Starter Templates (Ready to Copy)

### 5.1 `AGENTS.md` (Place at Repo Root)
Include scoped guidelines for `agy` at the root of the plugin repository:
- Target **ModuSlot Module API `v1.0.0`** and reference `docs/ModuSlot_Module_Developer_Handbook.md` (and `docs/ModuSlot_IO_Discovery_Contract.md` for hardware/sensor/actuator I/O).
- Keep all edits strictly inside the plugin repository (do not touch installed `moduslot` packages).
- **Sidebar Icon**: Every module with `"has_view": true` **must** declare a valid `IconManager` icon token in `<module_id>/module.json` (`"icon": "..."`) for the 56px left sidebar and Preferences list.
- **Toolbar Icon & Text Parity**: Every `QAction` returned by `get_toolbar_actions()` **must** provide both an `IconManager` icon and a translated text label so `ToolButtonIconOnly`, `ToolButtonTextOnly`, and `ToolButtonTextBesideIcon` modes all render cleanly.
- **Mandatory `i18n` Usage**: All user-facing strings (menus, toolbar actions, dock titles, labels, buttons, tooltips, dialogs, status badges, and dynamic help titles) **must** live in `<module_id>/i18n/en.json` and be resolved via `self.context.i18n.t("<module_id>.<key>", default="...")`.
- Isolate all tests with `tmp_path` / `monkeypatch` rather than `~/.moduslot/`.
- Use ModuSlot QSS CSS variables (`var(--bg-surface)`, `var(--text-primary)`) rather than hardcoded hex colors, and return a fresh widget on every `get_preferences_widget()` call.
- Require `ruff check .`, `ruff format --check .`, and `QT_QPA_PLATFORM=offscreen pytest` (`>= 90%` coverage) before committing.

### 5.2 `pyproject.toml` (Place at Repo Root)
```toml
[project]
name = "moduslot-my-plugin"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = []

[project.optional-dependencies]
dev = ["pytest>=8.0", "pytest-qt>=4.4", "pytest-cov>=5.0", "ruff>=0.6"]

[tool.ruff]
line-length = 100
target-version = "py311"

[tool.ruff.lint]
select = ["E", "F", "I", "W"]

[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "--cov=my_plugin --cov-report=term-missing --cov-fail-under=90"
```

---

### 5.3 `<module_id>/module.json`
```json
{
  "id": "my_plugin",
  "name": "My Plugin",
  "version": "0.1.0",
  "api_version": "1.0.0",
  "description": "Third-party ModuSlot module.",
  "author": "Third-Party Developer",
  "icon": "puzzle",
  "entry_point": "my_plugin.module:MyPluginModule",
  "has_view": true,
  "dependencies": {},
  "soft_dependencies": {},
  "service_dependencies": [],
  "python_dependencies": []
}
```

### 5.4 `<module_id>/migrations/001_initial_schema.sql`
```sql
CREATE TABLE IF NOT EXISTS plugin_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### 5.5 `<module_id>/i18n/en.json`
```json
{
  "my_plugin.title": "My Plugin",
  "my_plugin.workspace_title": "My Plugin Workspace",
  "my_plugin.dock_title": "My Plugin Properties",
  "my_plugin.run_check": "Run Check"
}
```

### 5.6 `<module_id>/docs/help.json` & `<module_id>/docs/help/overview.md`

Register module help pages declaratively so `Help -> ModuSlot Help` (`F1`) discovers them automatically without extra Python boilerplate (or override `BaseModule.get_help_topics()` for localized/dynamic topics):

```json
{
  "topics": [
    {
      "id": "overview",
      "title": "Overview",
      "file": "help/overview.md",
      "order": 10,
      "keywords": ["overview", "getting started"]
    }
  ]
}
```

```markdown
# My Plugin

Welcome to **My Plugin**. Use this space to document workflows, shortcuts, and settings.

![My Plugin Panel](images/panel.png)
```

#### Optional Inline Tooltips & `?` Click-Through Help

To pair localized tooltips with a compact `?` button that jumps straight to your module's help page (using `EventBus.help_requested`, with zero imports from `MainWindow`):

```python
from moduslot.ui.widgets.help_link import HelpLinkButton, attach_help_tooltip_key

attach_help_tooltip_key(
    my_checkbox,
    "my_plugin.help.enable_feature",
    "Enable live telemetry streaming for this controller.",
    i18n=i18n,
)

help_btn = HelpLinkButton(
    "my_plugin.overview",
    i18n.t("my_plugin.help.overview_topic", default="Open My Plugin help."),
    event_bus=event_bus,
    i18n=i18n,
    parent=self,
)
```

> **Legacy Compatibility Note:** Inline tooltips, `HelpLinkButton`, and `docs/help/images/` are completely opt-in. Existing or minimal modules that omit them continue to load and pass validation cleanly.

### 5.7 `tests/test_contract.py`
```python
from pathlib import Path
from types import SimpleNamespace
import json

from my_plugin.module import MyPluginModule


class _StubDbManager:
    def __init__(self) -> None:
        self.migrated: list[tuple[Path, Path]] = []

    def run_migrations(self, db_path: Path, migrations_dir: Path) -> None:
        self.migrated.append((db_path, migrations_dir))


def _make_context(tmp_path: Path) -> SimpleNamespace:
    db_manager = _StubDbManager()
    app = SimpleNamespace(db_manager=db_manager)
    return SimpleNamespace(
        module_id="my_plugin",
        app=app,
        db_path=tmp_path / "my_plugin.db",
        event_bus=None,
        mqtt_service=None,
        i18n=SimpleNamespace(t=lambda _k, default="": default),
        venv_manager=None,
    )


def test_manifest_valid() -> None:
    manifest_path = Path(__file__).resolve().parents[1] / "my_plugin" / "module.json"
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert data["id"] == "my_plugin"
    assert data["api_version"] == "1.0.0"
    assert data["entry_point"] == "my_plugin.module:MyPluginModule"
    assert isinstance(data.get("icon"), str) and data["icon"].strip()


def test_lifecycle_and_contracts(qtbot, tmp_path: Path) -> None:
    ctx = _make_context(tmp_path)
    mod = MyPluginModule(ctx)
    mod.initialize()

    assert mod.get_id() == "my_plugin"
    assert mod.get_view() is not None

    dock_panels = mod.get_dock_panels()
    assert isinstance(dock_panels, list)

    prefs_a = mod.get_preferences_widget()
    prefs_b = mod.get_preferences_widget()
    if prefs_a is not None and prefs_b is not None:
        assert prefs_a is not prefs_b
        assert hasattr(prefs_a, "save_settings")

    assert mod.is_dirty() is False
    assert mod.prompt_save_dialog() is True

    mod.teardown()
```

---

## 6. Agent Bootstrapping & Compliance Checklist

When handing a fresh directory to `agy`, confirm these items are present and enforced:
1. `docs/ModuSlot_Module_Developer_Handbook.md` and `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md` in `docs/`.
2. `AGENTS.md` and `pyproject.toml` at the repository root.
3. `<module_id>/module.json` defines an explicit `icon` token when `"has_view": true`.
4. Every `QAction` returned by `get_toolbar_actions()` sets both an `IconManager` icon and `i18n.t(...)` text (`ToolButtonIconOnly`, `ToolButtonTextOnly`, `ToolButtonTextBesideIcon`).
5. All user-facing strings are stored in `<module_id>/i18n/en.json` and resolved via `self.context.i18n.t(...)`.
6. `.venv/` activated with `moduslot`, `pytest`, `pytest-qt`, `pytest-cov`, and `ruff` installed, and `QT_QPA_PLATFORM=offscreen pytest` passes before any feature work begins.
