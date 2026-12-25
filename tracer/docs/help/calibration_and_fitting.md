# Properties Panel, Calibration & Part Fitting Guide

The **Tracer** workspace provides three independent dockable panels (**1. Calibrate**, **2. Fit & Export**, and **3. BOM**) that default to tabbed right-hand panels and can be split, stacked, or floated freely (restore the default arrangement via **View → Reset Panel Layout**). Hover over any control in a panel to see a quick tooltip summary.

---

## Tab 1 — `1. Calibrate`

### Catalog & Display
- **Brand**: Selects the slot car manufacturer from `parts_manager`.
- **Track System**: Selects the specific track tooling standard (scale, nominal roadbed width in `mm`, and available 2-lane straights, flat curves, and powerbases). Changing this also updates the centerline curvature heatmap's minimum radius threshold.
- **Image Opacity**: Adjusts the transparency (`10%–100%`) of the underlying overhead image so you can clearly see the mask, centerline, and fitted pieces.

### Segmentation
- **Segmentation**: Chooses how the track surface is separated from the background:
  - **Auto Background (Lab)**: Estimates the dominant border color in CIE Lab space and separates by perceptual color distance. Best for clean diagrams, white backgrounds, and color-coded layout plans.
  - **Roadbed Gray (Photo / Turf)**: Isolates neutral-to-cool grey/black plastic roadbed in CIE Lab space while rejecting warm wood floors, green turf, red/white curbs, and cars. Best for real overhead floor/table photos.
  - **Dark Track on Light** / **Light Track on Dark**: Luminance Otsu thresholding for high-contrast monochrome blueprints.
  - **Adaptive Lighting**: Local Gaussian adaptive thresholding for photos with heavy uneven shadows.
- **Threshold Offset** (`-80` to `+80`): Positive values expand the detected mask to include more pixels; negative values tighten it.
- **Cleanup Kernel** (`3` to `21 px`): Morphological close/open kernel size. Larger values bridge wider white slot-rail gaps and remove larger background specks.

### Scale Calibration
- **Calibration**:
  - **Auto Track Width**: Measures the median roadbed width in pixels via distance transform and maps it to the active Track System's nominal roadbed width (`mm`).
  - **Reference Ruler**: Uses the line dragged with the **Ruler** toolbar tool (hold **`Ctrl`** to snap in 15° steps) divided by **Ruler Length** to compute exact `mm/px`. The ruler stays visible with a hovering distance badge and can be clicked to select, fine-tuned via **Ruler Length**, or deleted with **`Delete`** / **Clear Ruler**.
- **Ruler Length & Unit (`mm` / `cm` / `in`)**: Shown only when **Reference Ruler** calibration is selected; adjusts the real-world distance represented by the ruler line live.

### Extraction & Mask Touch-Up
- **Status Summary**: Displays whether the extracted path is a closed loop or open path, point count, estimated roadbed width (`px`), calibrated scale (`mm/px`), and detected bridge crossings.
- **Extract Track**: Runs segmentation, scale calibration, skeleton thinning, crossover resolution, and automatic powerbase detection.
- **Reset Perspective**: Clears the 4-corner perspective warp and restores the original unwarped image.
- **Clear Brush**: Clears all manual Brush/Eraser mask strokes and resets brush undo history.
- **Brush Size** (`2–80 px`): Slider + pixel readout controlling the **Brush** and **Eraser** radius (synced with `[` / `]` and `Shift + Wheel`).

### Centerline Sculpting & Powerbase Controls
- **Curvature Heatmap Colors** (rendered directly on the centerline):
  - **Cyan**: Turn radius fits cleanly within the selected Track System's catalog curves.
  - **Amber**: Borderline tightness (75%–95% of minimum catalog curve radius).
  - **Red**: Tighter than the system's tightest curve (pull wider with **Edit Line** so catalog curves can fit).
- **Line Drag Radius** (`2–40` points): Sets the Gaussian soft-drag falloff width in **Edit Line** mode (synced with `[` / `]` and `Shift + Wheel`, shown as a dashed cyan ring around the cursor).
- **Straighten Pins**: Right-click two points on the centerline in **Edit Line** mode to place yellow diamond pins, then click **Straighten Pins** to snap the span between them into a dead-straight line.
- **Smooth Line**: Applies a gentle moving-average smoothing pass along the centerline while keeping all pinned anchors locked.
- **Clear Pins**: Removes all yellow diamond pin anchors.
- **Flip Powerbase (F)**: Mirrors the Powerbase piece (`is_flipped`) so its protruding control box faces the opposite side of the track (indicated by the side nub on the **`PB`** badge). Also available via Right-click or **`F`** in **Powerbase** mode.
- **Auto Powerbase**: Unlocks a manually pinned **`PB`** marker (emerald) and returns to automatic protrusion detection (cyan-green).
- **Auto-Fit on Release**: When checked, releasing a centerline drag, flipping a crossing, or moving/flipping the Powerbase automatically re-runs **Fit Catalog Parts**.

### Bridge / Crossing Over-Under Flipping
- Orange circles mark detected bridge/overpass crossings.
- Click any crossing circle in **Edit Line** mode to flip which span is elevated (`z_index = 1`); flipped crossings display as a dashed purple circle.

---

## Tab 2 — `2. Fit & Export`

- **Max Closure Gap** (`mm`): Maximum endpoint gap allowed for the fitted circuit to be marked as a **Closed Circuit** (default `15.0 mm`).
- **Solver Beam Width** (`4–64`): Number of candidate part chains explored in parallel. Higher values improve fit accuracy on intricate layouts at a modest increase in solve time.
- **Track Mode** (`Analog` / `Digital`): Sets `metadata.track_mode` in exported Track JSON documents and Track Designer hand-offs (defaults to `analog`).
- **Flow Direction** (`Forward` / `Reverse`): Sets `metadata.flow_direction` relative to the primary start-grid / powerbase anchor (defaults to `forward`).
- **Fit Catalog Parts**: Fits standard 2-lane straights, flat curves, bridge elevations, and at most one Powerbase (excluding specialty chicanes, squeeze tracks, and banked curves).
- **Fit Metrics**: Shows Closed/Open status, total piece count, fitted vs. target track length (`m`), mean centerline deviation (`mm`), closure gap (`mm` & angle deflection `°`), and bridge/overpass count.
- **Send to Track Designer**: Exports the fitted track and immediately switches to **Track Designer** with all ports mated.
- **Save Track JSON...**: Saves the layout as a ModuSlot Track JSON file under `~/.moduslot/documents/tracks/`.

---

## Tab 3 — `3. BOM`

- **Bill of Materials Table**: Lists every catalog part used in the fitted layout (**SKU**, **Part Name**, **Qty**, and **Length (mm)**).
- **Export CSV...**: Saves the BOM as a spreadsheet-ready `.csv` file.
- **Export JSON...**: Saves the BOM along with track name, brand/system IDs, total pieces, and total track length as `.json`.

---

## Preferences (`Edit -> Preferences -> Tracer`)

Configure default values persisted under `tracer` in `config.json`:
- **Default Segmentation Mode**
- **Closure Gap Tolerance (`mm`)**
- **Solver Beam Width**
- **Default Image Opacity (`%`)**
- **Default Track Mode (`Analog` / `Digital`)**
- **Default Flow Direction (`Forward` / `Reverse`)**
- **Dashboard Widget (`Show widget on Dashboard`)**: Shows or hides the Tracer summary card on the ModuSlot Dashboard home screen with immediate live refresh.
