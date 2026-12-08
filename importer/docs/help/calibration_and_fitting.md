# Calibration, Touch-Up & Part Fitting

## Segmentation Modes

- **Auto Background (Lab)**: Estimates the dominant background color along the border (white paper, green turf, table wood) and separates the track by perceptual color distance. Works on grey tracks, green-turf layouts, and color-coded diagrams.
- **Roadbed Gray**: Isolates low-saturation grey/black track asphalt while rejecting green turf and red/white curbs.
- **Dark Track / Light Track**: Luminance thresholding for high-contrast monochrome blueprints.
- **Adaptive Lighting**: Gaussian adaptive threshold for uneven lighting or shadows in real overhead photos.

## Perspective & Scale Calibration

- **Perspective Quad**: Place 4 corners around a tilted table or to crop out legends/sidebars from screenshots.
- **Auto Track Width**: Measures the median roadbed width in pixels via distance transform and maps it to the selected Track System's nominal roadbed width (`mm`).
- **Reference Ruler**: Drag between two known landmarks on the image and enter their real-world distance (`mm`, `cm`, or `in`).

## Overpasses & Track Designer Hand-Off

Figure-8 and crossing junctions are resolved by tangent continuity so the centerline stays continuous. Overlapping spans are automatically assigned `z_index = 1` for bridges when exported to **Track Designer** or saved as a ModuSlot Track JSON file.
