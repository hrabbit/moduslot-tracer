# Tracer (`tracer`) — Agent Directives

## 1. Required Reading
Before modifying any code, read both bundled reference documents in `docs/`:
- `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md`
- `docs/ModuSlot_Module_Developer_Handbook.md`

## 2. Repository Boundaries & Target API
- Stay strictly inside this standalone plugin repository; never edit installed `moduslot`
  packages in `site-packages`.
- Place module-specific specifications, user manuals, and Help Browser topics in
  `tracer/docs/` (via `docs/help.json` or `BaseModule.get_help_topics()`).
- Target **ModuSlot Module API `v1.0.0`** (`api_version = "1.0.0"` in `tracer/module.json`).
- Keep `BaseEngine` strictly decoupled from PySide6 widgets; all UI belongs in `BaseView`
  and Qt widgets on the main thread.
- Return a fresh `QWidget` instance on every `get_preferences_widget()` call
  (never cache destroyed Qt widgets).

# AGENTS.md — ModuSlot Third-Party Module Guidelines

## Architecture & Scope
- Target **ModuSlot Module API `v1.0.0`**.
- Read `docs/ModuSlot_Module_Developer_Handbook.md` (`v1.0.8`) and
  `docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md` before making changes.
- Keep all edits strictly inside this plugin repository; **never** modify installed
  `moduslot` packages or site-packages.
- Place module-owned specifications, file format docs, and user manuals inside
  `<module_id>/docs/` (and register F1 help topics in `<module_id>/docs/help.json`).

## 3. UI, Icons, Toolbar & Internationalization (Mandatory)
- **Sidebar Icon**: Every module with `"has_view": true` **must** declare a valid
  `IconManager` icon token in `<module_id>/module.json` (`"icon": "..."`) for the
  56px left sidebar and Preferences list.
- **Toolbar Icon & Text Parity**: Every `QAction` returned by `get_toolbar_actions()`
  **must** set both an `IconManager` icon and a translated text label so
  `ToolButtonIconOnly`, `ToolButtonTextOnly`, and `ToolButtonTextBesideIcon` modes
  all render cleanly.
- **Mandatory `i18n` Usage**: All user-facing strings (menu items, toolbar actions,
  dock panel titles, buttons, labels, tooltips, dialogs, status badges, and dynamic
  help titles) **must** be defined in `<module_id>/i18n/en.json` and resolved via
  `self.context.i18n.t("<module_id>.<key>", default="...")`—never hardcode raw UI
  strings in Python code.
- **Theming & Preferences**: Use ModuSlot QSS CSS variables (`var(--bg-surface)`,
  `var(--text-primary)`, etc.) rather than hardcoded hex colors, and return a
  **fresh** `QWidget` on every `get_preferences_widget()` call.
- **Dock Tooltips & F1 Help**: Every interactive widget in `TracerDock` must define
  an i18n-backed tooltip (`tracer.tooltip.*`), and `tracer/docs/help/*.md` must be
  kept in sync with toolbar/dock controls.
- **Qt / Shiboken & Threading Safety**:
  - After `QGraphicsScene.clear()`, reset all cached `QGraphicsItem` references to `None`
    and guard `removeItem()` / visibility / opacity calls with `shiboken6.isValid(...)`.
  - Because ModuSlot moves `BaseEngine` onto a dedicated background `QThread`, never pass
    `self` as the Qt `parent` when constructing child `QThread` workers from GUI-thread calls.

## 4. Test Isolation & Quality Gates
- Isolate all automated tests using `tmp_path` and `monkeypatch`; never read from or write
  to the user's real `~/.moduslot/` directory.
- Before committing any change, all three checks must pass cleanly:
  - `ruff check .`
  - `ruff format --check .`
  - `QT_QPA_PLATFORM=offscreen pytest` (`>= 90%` coverage)
- Tag commits locally with SemVer tags (`vX.Y.Z`) and push tags to the remote repository.

## 5. Session Resumption Convenience
- At the start of a new conversation in this repository, write the active Antigravity
  Conversation ID to `.agy-conversation-id` (ignored by Git) so the user can easily
  resume the session later.
