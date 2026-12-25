# Tracer — Overview & Toolbar Reference

The **Tracer** (`tracer`) converts overhead slot car track images—both downloaded top-down track diagrams and real overhead photographs—into discrete, port-mated ModuSlot catalog parts ready for **Track Designer**.

---

## 3-Step Workflow

1. **Image & Calibrate (`1. Calibrate`)**: Open a `PNG`, `JPG`, `JPEG`, `BMP`, or `WebP` track image, select your **Brand** and **Track System**, choose a **Segmentation** mode, optionally straighten/crop with **Perspective**, and click **Extract Track**.
2. **Refine Mask, Centerline & Powerbase**: Use **Brush / Eraser** (with live green highlight feedback and `Ctrl+Z` / `Ctrl+Y` undo/redo), **Edit Line** (soft-drag sculpting, right-click pins, curvature heatmap, crossing flips), and **Powerbase** placement/flipping until the traced path matches your track.
3. **Fit & Export (`2. Fit & Export` & `3. BOM`)**: Click **Fit Catalog Parts** to match standard 2-lane straights, flat curves, bridges, and a single Powerbase, review the fit metrics and itemized **BOM**, then click **Send to Track Designer** or **Save Track JSON**.

---

## Top Toolbar Reference

| Button | Shortcut / Gesture | What It Does |
| :--- | :--- | :--- |
| **Open Image...** | `Ctrl+O` | Loads an overhead track image (`PNG`, `JPG`, `BMP`, `WebP`) onto the canvas. |
| **Pan** | Drag / Mouse Wheel | Pans and zooms the canvas to inspect the track image and overlays. |
| **Perspective** | Click 4 corners | Defines a 4-corner quadrilateral to straighten angled table photos or crop out app sidebars/legends. |
| **Ruler** | Click & drag (`Ctrl` snaps 15°) | Draws a persistent calibration line with a hovering distance label; hold **`Ctrl`** to snap to 15° increments. Click the ruler to select it, adjust **Ruler Length** in the dock, or press **`Delete`** to remove it. |
| **Clear Ruler** | Click / `Edit → Clear Ruler` | Removes the active reference ruler line from the canvas. |
| **Brush** | Click & drag / `Shift+Click` (`+Ctrl` 15°) | Paints missing track roadbed onto the live green mask overlay. Hold **`Shift`** to preview and click a straight brush-width line from the last point; add **`Ctrl`** to snap to 15° angles. Resize with `[`/`]` or `Shift+Wheel`. |
| **Eraser** | Click & drag / `Shift+Click` (`+Ctrl` 15°) | Erases shadows, cars, or clutter from the mask overlay. Supports **`Shift+Click`** straight-line erasing and **`Shift+Ctrl`** 15° angle snapping, plus `[`/`]` or `Shift+Wheel` resizing. |
| **Edit Line** | Drag / Right-click / Click crossing | Smoothly sculpts the extracted centerline with Gaussian soft-drag falloff, pins anchors (Right-click), flips crossing Over/Under (click crossing circle), or pins Powerbase (`Alt+Click`). |
| **Powerbase** | Left-click / Right-click / `F` | Left-click snaps and locks the single **`PB`** Powerbase marker onto the track; Right-click or press **`F`** to flip its protruding control box to the opposite side. |
| **Mask** | Toggle | Shows or hides the semi-transparent green segmentation mask overlay. |
| **Centerline** | Toggle | Shows or hides the extracted centerline, curvature heatmap, pin diamonds, crossing circles, and **`PB`** badge. |
| **Parts** | Toggle | Shows or hides the fitted catalog track pieces (blue = ground level `z=0`, orange = bridge overpass `z=1`). |
| **Fit View** | Click | Resets zoom and pan so the entire image fits the viewport. |
| **Extract Track** | Click | Runs segmentation, scale calibration, centerline tracing, crossing resolution, and powerbase detection. |
| **Fit Parts** | Click | Runs the discrete catalog part-fitting solver on the current centerline. |
| **Send to Track Designer** | Click | Exports the fitted track and opens it directly inside **Track Designer**. |

---

## Menus & Keyboard Shortcuts

- **File**: **Open Image...** (`Ctrl+O`), **Save Track JSON...** (`Ctrl+S`)
- **Edit**: **Undo Brush** (`Ctrl+Z`), **Redo Brush** (`Ctrl+Y` or `Ctrl+Shift+Z`), and **Clear Ruler**.
- **Tools**: **Extract Track**, **Fit Parts**, **Send to Track Designer**
- **Canvas Shortcuts**:
  - **`[` / `]`** or **`Shift + Mouse Wheel`**: Resize **Brush/Eraser** radius (in Brush/Eraser mode) or **Line Drag Radius** (in Edit Line mode).
  - **Mouse Wheel**: Zoom in/out around cursor.
  - **Right-click** (in Edit Line mode): Pin or unpin a centerline anchor.
  - **`Alt + Click`** (in Edit Line mode): Pin and lock the Powerbase position.
  - **Right-click** or **`F`** (in Powerbase mode): Flip the Powerbase protrusion side.
