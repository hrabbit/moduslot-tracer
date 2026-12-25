# ModuSlot Tracer (`tracer`)

A third-party **[ModuSlot](https://github.com/hrabbit/moduslot)** module (Module API `v1.0.0`) that traces overhead slot car track photos and diagrams into ModuSlot catalog parts, Track Designer layouts, and itemized Bills of Materials (BOM).

> **Main Application**: Looking for the ModuSlot desktop workbench? Visit the main repository at [https://github.com/hrabbit/moduslot](https://github.com/hrabbit/moduslot).

## Features

- **Image Preparation & Perspective Correction**: Load PNG/JPG/BMP/WebP overhead photos or track diagrams and straighten angled shots with a 4-corner perspective warp.
- **Segmentation & Mask Touch-Up**: Multiple segmentation modes (`Auto Background (Lab)`, `Roadbed Gray`, `Dark Track`, `Light Track`, `Adaptive Lighting`) plus interactive **Brush** / **Eraser** tools with full Undo/Redo (`Ctrl+Z` / `Ctrl+Y`).
- **Scale Calibration**: Calibrate real-world scale automatically from the active Track System's roadbed width or with an interactive **Reference Ruler** (`mm`, `cm`, `in`).
- **Interactive Centerline Sculpting**: Edit the extracted centerline with soft-drag falloff, a curvature tightness heatmap, right-click pin straightening, smoothing, bridge/overpass Over/Under flipping, and Powerbase placement/flipping.
- **Catalog Part Fitting**: Fits discrete 2-lane straights, flat curves, bridges, and a Powerbase from `parts_manager` using a beam-search solver.
- **Track Layout Export & Hand-Off**:
  - Set `metadata.track_mode` (`analog` / `digital`) and `metadata.flow_direction` (`forward` / `reverse`) per layout (with configurable defaults in Preferences).
  - Send fitted tracks directly to **Track Designer** or save ModuSlot Track JSON files to `~/.moduslot/documents/tracks/`.
  - Export itemized Bills of Materials to **CSV** or **JSON**.
- **Integrated Help & Localization**: Full `i18n` support (`tracer/i18n/en.json`) and built-in `F1` Help Browser documentation (`tracer/docs/help/`).

## Requirements

- **[ModuSlot](https://github.com/hrabbit/moduslot)** supporting Module API `v1.0.0` (Python `>= 3.11`, PySide6)
- **Peer ModuSlot Modules** (enabled):
  - `parts_manager` (`^1.0.0`)
  - `track_designer` (`^1.0.0`)
- **Python Dependencies** (automatically provisioned by ModuSlot's `VenvManager` into `~/.moduslot/venv/`):
  - `numpy>=1.26.0`
  - `opencv-python-headless>=4.9.0`

## Installation (ModuSlot Plugin)

ModuSlot discovers third-party modules under `~/.moduslot/modules/<module_id>/`. Only the `tracer/` subfolder is the distributable plugin package.

### Option 1 — Clone and Symlink (Recommended for easy updates)

```bash
git clone https://github.com/hrabbit/moduslot-tracer.git
mkdir -p ~/.moduslot/modules
ln -s "$(pwd)/moduslot-tracer/tracer" ~/.moduslot/modules/tracer
```

*(Using SSH: `git clone git@github.com:hrabbit/moduslot-tracer.git`)*

### Option 2 — Copy Plugin Folder

```bash
git clone https://github.com/hrabbit/moduslot-tracer.git
mkdir -p ~/.moduslot/modules
cp -r moduslot-tracer/tracer ~/.moduslot/modules/tracer
```

### Enable in ModuSlot

1. Restart **ModuSlot**.
2. ModuSlot's `VenvManager` will automatically install `numpy` and `opencv-python-headless` into `~/.moduslot/venv/` if not already present.
3. Open **Preferences → Installed Modules** to verify **Tracer** is enabled, then select **Tracer** from the left navigation sidebar.

## Development & Testing

```bash
git clone https://github.com/hrabbit/moduslot-tracer.git
cd moduslot-tracer
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Run the quality gates before committing:

```bash
ruff check .
ruff format --check .
QT_QPA_PLATFORM=offscreen pytest
```

All tests are strictly isolated with `tmp_path` / `monkeypatch` and never read from or write to `~/.moduslot/`.

## Documentation

- **User & F1 Help Docs**: [tracer/docs/help/overview.md](tracer/docs/help/overview.md) and [tracer/docs/help/calibration_and_fitting.md](tracer/docs/help/calibration_and_fitting.md)
- **Host Framework References**: [docs/ModuSlot_Module_Developer_Handbook.md](docs/ModuSlot_Module_Developer_Handbook.md) (`v1.0.8`) and [docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md](docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md)

## License

This project is licensed under the **GNU General Public License v3.0** — see the [LICENSE](LICENSE) file for details.
