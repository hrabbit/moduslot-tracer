"""Tests for the OpenCV overhead track vision pipeline (synthetic + real fixtures)."""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pytest

from importer.models import (
    CAL_MODE_RULER,
    SEG_MODE_ADAPTIVE,
    SEG_MODE_AUTO_BG,
    SEG_MODE_DARK_TRACK,
    SEG_MODE_LIGHT_TRACK,
    SEG_MODE_ROADBED_GRAY,
    CalibrationConfig,
    PerspectiveQuad,
    SegmentationConfig,
)
from importer.vision import (
    apply_perspective_warp,
    compute_mm_per_px,
    extract_track_from_image,
    load_image_bgr,
    segment_track,
)

SAMPLES_DIR = Path(__file__).resolve().parent / "fixtures" / "samples"


def _make_oval_image(
    *,
    width: int = 420,
    height: int = 260,
    bg_color: tuple[int, int, int] = (255, 255, 255),
    track_color: tuple[int, int, int] = (55, 55, 55),
    thickness: int = 24,
) -> np.ndarray:
    img = np.full((height, width, 3), bg_color, dtype=np.uint8)
    pts: list[tuple[int, int]] = []
    cx1, cx2, cy, rad = 110, 310, 130, 75
    for deg in range(-90, 91, 5):
        a = math.radians(deg)
        pts.append((int(round(cx2 + rad * math.cos(a))), int(round(cy + rad * math.sin(a)))))
    for deg in range(90, 271, 5):
        a = math.radians(deg)
        pts.append((int(round(cx1 + rad * math.cos(a))), int(round(cy + rad * math.sin(a)))))
    arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(img, [arr], isClosed=True, color=track_color, thickness=thickness)
    return img


def _make_figure8_image(
    *,
    width: int = 480,
    height: int = 260,
    thickness: int = 20,
) -> np.ndarray:
    img = np.full((height, width, 3), (255, 255, 255), dtype=np.uint8)
    pts: list[tuple[int, int]] = []
    for i in range(180):
        t = 2.0 * math.pi * i / 180.0
        x = 240.0 + 175.0 * math.sin(t)
        y = 130.0 + 80.0 * math.sin(2.0 * t)
        pts.append((int(round(x)), int(round(y))))
    arr = np.array(pts, dtype=np.int32).reshape((-1, 1, 2))
    cv2.polylines(img, [arr], isClosed=True, color=(50, 50, 50), thickness=thickness)
    return img


def test_oval_extraction_auto_width_and_modes() -> None:
    """Oval track extracts a closed centerline and accurately estimates roadbed width."""
    img = _make_oval_image(thickness=24)
    extracted = extract_track_from_image(
        img,
        system_roadbed_width_mm=156.0,
        segmentation=SegmentationConfig(mode=SEG_MODE_AUTO_BG),
    )
    assert extracted.is_closed is True
    assert len(extracted.centerline_mm) >= 20
    assert 18.0 <= extracted.estimated_width_px <= 30.0
    assert extracted.mm_per_px > 4.0

    # Light-on-dark and dark-on-light and adaptive modes all segment cleanly
    inv_img = _make_oval_image(bg_color=(20, 20, 20), track_color=(220, 220, 220), thickness=24)
    for mode, src in (
        (SEG_MODE_DARK_TRACK, img),
        (SEG_MODE_LIGHT_TRACK, inv_img),
        (SEG_MODE_ADAPTIVE, img),
        (SEG_MODE_ROADBED_GRAY, _make_oval_image(bg_color=(70, 160, 70), track_color=(70, 70, 70))),
    ):
        mask = segment_track(src, SegmentationConfig(mode=mode))
        assert int(np.count_nonzero(mask)) > 1000


def test_figure8_crossing_detection() -> None:
    """Figure-8 image resolves the 4-way crossing into a single continuous loop."""
    img = _make_figure8_image()
    extracted = extract_track_from_image(img, system_roadbed_width_mm=156.0)
    assert len(extracted.centerline_mm) >= 30
    assert len(extracted.crossings) >= 1
    assert extracted.is_closed is True


def test_perspective_warp_and_ruler_calibration() -> None:
    """Perspective warp rectifies a quad and ruler calibration sets exact mm/px."""
    img = _make_oval_image(width=400, height=260)
    quad = PerspectiveQuad(corners=((20.0, 20.0), (380.0, 30.0), (370.0, 240.0), (30.0, 230.0)))
    warped = apply_perspective_warp(img, quad)
    assert warped.shape[0] > 100 and warped.shape[1] > 200

    cal = CalibrationConfig(
        mode=CAL_MODE_RULER,
        ruler_p1=(0.0, 0.0),
        ruler_p2=(200.0, 0.0),
        ruler_length_mm=1000.0,
    )
    assert compute_mm_per_px(cal, 25.0, 156.0) == pytest.approx(5.0)


def test_touchup_brush_and_eraser_masks() -> None:
    """User add_mask and erase_mask override automated segmentation."""
    img = _make_oval_image(width=240, height=180)
    erase = np.full((180, 240), 255, dtype=np.uint8)
    mask_empty = segment_track(img, erase_mask=erase)
    assert int(np.count_nonzero(mask_empty)) == 0

    add = np.zeros((180, 240), dtype=np.uint8)
    cv2.circle(add, (120, 90), 30, 255, -1)
    mask_added = segment_track(np.full_like(img, 255), add_mask=add)
    assert int(np.count_nonzero(mask_added)) > 1500


def test_load_image_bgr_and_rgba(tmp_path: Path) -> None:
    """load_image_bgr composites RGBA alpha onto white and raises on missing files."""
    rgba = np.zeros((64, 64, 4), dtype=np.uint8)
    rgba[:, :, :3] = (40, 40, 40)
    rgba[:, :, 3] = 0
    rgba[16:48, 16:48, 3] = 255
    p = tmp_path / "alpha.png"
    cv2.imwrite(str(p), rgba)
    loaded = load_image_bgr(p)
    assert loaded.shape == (64, 64, 3)
    assert tuple(int(c) for c in loaded[0, 0]) == (255, 255, 255)
    assert tuple(int(c) for c in loaded[32, 32]) == (40, 40, 40)

    with pytest.raises(ValueError, match="Failed to load image"):
        load_image_bgr(tmp_path / "does_not_exist.png")


@pytest.mark.parametrize(
    ("filename", "mode", "min_pts", "min_span_px"),
    [
        ("track001.png", SEG_MODE_AUTO_BG, 100, 500.0),
        ("track003.png", SEG_MODE_ROADBED_GRAY, 80, 300.0),
        ("track011.jpg", SEG_MODE_AUTO_BG, 60, 500.0),
        ("track013.png", SEG_MODE_ROADBED_GRAY, 200, 450.0),
        ("track015.png", SEG_MODE_ROADBED_GRAY, 200, 500.0),
    ],
)
def test_real_sample_fixtures_extract_centerline(
    filename: str,
    mode: str,
    min_pts: int,
    min_span_px: float,
) -> None:
    """Real uploaded sample images in tests/fixtures/samples/ extract full-span centerlines."""
    sample_path = SAMPLES_DIR / filename
    if not sample_path.is_file():
        pytest.skip(f"Sample image not present: {sample_path}")
    bgr = load_image_bgr(sample_path)
    extracted = extract_track_from_image(
        bgr,
        system_roadbed_width_mm=156.0,
        segmentation=SegmentationConfig(mode=mode),
    )
    assert len(extracted.centerline_mm) >= min_pts
    xs = [p[0] for p in extracted.centerline_px]
    ys = [p[1] for p in extracted.centerline_px]
    assert max(max(xs) - min(xs), max(ys) - min(ys)) >= min_span_px
    assert extracted.estimated_width_px > 5.0
    assert extracted.mm_per_px > 0.0
    if filename == "track013.png":
        assert extracted.powerbase_pos_px is not None
        pb_x, pb_y = extracted.powerbase_pos_px
        assert pb_x < 100.0
        assert 200.0 <= pb_y <= 380.0
