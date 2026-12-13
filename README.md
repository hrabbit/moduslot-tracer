# ModuSlot Track Image Importer (`importer`)

A third-party **ModuSlot** module (Module API `v1.0.0`) that converts overhead slot car track photos and diagrams into ModuSlot catalog parts, Track Designer layouts, and itemized Bills of Materials (BOM).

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
- **Integrated Help & Localization**: Full `i18n` support (`importer/i18n/en.json`) and built-in `F1` Help Browser documentation (`importer/docs/help/`).

## Requirements

- **ModuSlot** supporting Module API `v1.0.0` (Python `>= 3.11`, PySide6)
- **Peer ModuSlot Modules** (enabled):
  - `parts_manager` (`^1.0.0`)
  - `track_designer` (`^1.0.0`)
- **Python Dependencies** (automatically provisioned by ModuSlot's `VenvManager` into `~/.moduslot/venv/`):
  - `numpy>=1.26.0`
  - `opencv-python-headless>=4.9.0`

## Installation (ModuSlot Plugin)

ModuSlot discovers third-party modules under `~/.moduslot/modules/<module_id>/`. Only the `importer/` subfolder is the distributable plugin package.

### Option 1 — Clone and Symlink (Recommended for easy updates)

```bash
git clone git@github.com:hrabbit/moduslot-importer.git
mkdir -p ~/.moduslot/modules
ln -s "$(pwd)/moduslot-importer/importer" ~/.moduslot/modules/importer
```

*(Using HTTPS: `git clone https://github.com/hrabbit/moduslot-importer.git`)*

### Option 2 — Copy Plugin Folder

```bash
git clone https://github.com/hrabbit/moduslot-importer.git
mkdir -p ~/.moduslot/modules
cp -r moduslot-importer/importer ~/.moduslot/modules/importer
```

### Enable in ModuSlot

1. Restart **ModuSlot**.
2. ModuSlot's `VenvManager` will automatically install `numpy` and `opencv-python-headless` into `~/.moduslot/venv/` if not already present.
3. Open **Preferences → Installed Modules** to verify **Track Image Importer** is enabled, then select it from the left navigation sidebar.

## Development & Testing

```bash
git clone git@github.com:hrabbit/moduslot-importer.git
cd moduslot-importer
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

- **User & F1 Help Docs**: [importer/docs/help/overview.md](importer/docs/help/overview.md) and [importer/docs/help/calibration_and_fitting.md](importer/docs/help/calibration_and_fitting.md)
- **Host Framework References**: [docs/ModuSlot_Module_Developer_Handbook.md](docs/ModuSlot_Module_Developer_Handbook.md) (`v1.0.8`) and [docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md](docs/ModuSlot_Third_Party_Module_SDK_Scaffold_Guide.md)

## License

This project is licensed under the **GNU General Public License v3.0** — see the [LICENSE](LICENSE) file for details.
