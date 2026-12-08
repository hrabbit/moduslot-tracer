# Importer (`importer`) — Agent Directives

## 1. Required Reading
Before modifying any code, read both bundled reference documents in `docs/`:
- `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md`
- `docs/ModuSlot_Module_Developer_Handbook.md`

## 2. Repository Boundaries & Target API
- Stay strictly inside this standalone plugin repository; never edit installed `moduslot`
  packages in `site-packages`.
- Place module-specific specifications, user manuals, and Help Browser topics in
  `importer/docs/` (via `docs/help.json` or `BaseModule.get_help_topics()`).
- Target **ModuSlot Module API `v1.0.0`** (`api_version = "1.0.0"` in `importer/module.json`).
- Keep `BaseEngine` strictly decoupled from PySide6 widgets; all UI belongs in `BaseView`
  and Qt widgets on the main thread.
- Return a fresh `QWidget` instance on every `get_preferences_widget()` call
  (never cache destroyed Qt widgets).

## 3. Test Isolation & Quality Gates
- Isolate all automated tests using `tmp_path` and `monkeypatch`; never read from or write
  to the user's real `~/.moduslot/` directory.
- Before committing any change, all three checks must pass cleanly:
  - `ruff check .`
  - `ruff format --check .`
  - `QT_QPA_PLATFORM=offscreen pytest`
