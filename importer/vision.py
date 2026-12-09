"""Pure OpenCV + NumPy overhead track image segmentation and centerline extraction pipeline.

This module has zero PySide6 widget dependencies and is safe to run on background threads.
"""

from __future__ import annotations

import math
from collections import deque
from pathlib import Path

import cv2
import numpy as np

from importer.models import (
    CAL_MODE_RULER,
    SEG_MODE_ADAPTIVE,
    SEG_MODE_AUTO_BG,
    SEG_MODE_DARK_TRACK,
    SEG_MODE_LIGHT_TRACK,
    SEG_MODE_ROADBED_GRAY,
    CalibrationConfig,
    CrossingPoint,
    ExtractedTrack,
    PerspectiveQuad,
    SegmentationConfig,
)

_NEIGHBOR_OFFSETS: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (0, 1),
    (1, 0),
    (0, -1),
    (-1, -1),
    (-1, 1),
    (1, 1),
    (1, -1),
)

_RING_OFFSETS: tuple[tuple[int, int], ...] = (
    (-1, 0),
    (-1, 1),
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
)


def load_image_bgr(path: Path) -> np.ndarray:
    """Load an image file as a 3-channel BGR ``uint8`` array, compositing alpha onto white."""
    raw = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if raw is None:
        msg = f"Failed to load image: {path}"
        raise ValueError(msg)
    if raw.ndim == 2:
        return cv2.cvtColor(raw, cv2.COLOR_GRAY2BGR)
    if raw.shape[2] == 4:
        alpha = raw[:, :, 3:4].astype(np.float32) / 255.0
        bgr = raw[:, :, :3].astype(np.float32)
        white = np.full_like(bgr, 255.0)
        composited = bgr * alpha + white * (1.0 - alpha)
        return np.clip(composited, 0, 255).astype(np.uint8)
    return raw[:, :, :3].copy()


def apply_perspective_warp(bgr: np.ndarray, quad: PerspectiveQuad) -> np.ndarray:
    """Warp the quadrilateral region ``quad`` into a top-down rectangular image."""
    tl, tr, br, bl = quad.corners
    src = np.array([tl, tr, br, bl], dtype=np.float32)

    width_top = math.hypot(tr[0] - tl[0], tr[1] - tl[1])
    width_bot = math.hypot(br[0] - bl[0], br[1] - bl[1])
    height_left = math.hypot(bl[0] - tl[0], bl[1] - tl[1])
    height_right = math.hypot(br[0] - tr[0], br[1] - tr[1])

    dst_w = max(32, int(round(max(width_top, width_bot))))
    dst_h = max(32, int(round(max(height_left, height_right))))

    dst = np.array(
        [[0.0, 0.0], [dst_w - 1.0, 0.0], [dst_w - 1.0, dst_h - 1.0], [0.0, dst_h - 1.0]],
        dtype=np.float32,
    )
    matrix = cv2.getPerspectiveTransform(src, dst)
    return cv2.warpPerspective(bgr, matrix, (dst_w, dst_h), flags=cv2.INTER_LINEAR)


def _sample_border_lab(lab: np.ndarray, margin: int = 4) -> np.ndarray:
    """Return the median CIE Lab color along the outer image border."""
    h, w = lab.shape[:2]
    m = max(1, min(margin, h // 8, w // 8))
    samples = np.concatenate(
        [
            lab[:m, :, :].reshape(-1, 3),
            lab[h - m :, :, :].reshape(-1, 3),
            lab[:, :m, :].reshape(-1, 3),
            lab[:, w - m :, :].reshape(-1, 3),
        ],
        axis=0,
    )
    return np.median(samples.astype(np.float32), axis=0)


def segment_track(
    bgr: np.ndarray,
    config: SegmentationConfig | None = None,
    *,
    add_mask: np.ndarray | None = None,
    erase_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Segment the slot car track surface into a clean binary ``uint8`` mask (0 or 255)."""
    cfg = config if config is not None else SegmentationConfig()
    h, w = bgr.shape[:2]
    mode = cfg.mode.strip().lower()

    if mode == SEG_MODE_AUTO_BG:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB).astype(np.float32)
        bg_lab = _sample_border_lab(lab)
        dist = np.linalg.norm(lab - bg_lab[None, None, :], axis=2)
        max_dist = float(dist.max())
        if max_dist > 1e-3:
            dist_u8 = np.clip((dist / max_dist) * 255.0, 0, 255).astype(np.uint8)
        else:
            dist_u8 = np.zeros((h, w), dtype=np.uint8)
        otsu_val, _ = cv2.threshold(dist_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thresh = max(5, min(250, int(round(otsu_val)) + cfg.threshold_offset))
        raw_mask = np.where(dist_u8 >= thresh, np.uint8(255), np.uint8(0))
    elif mode == SEG_MODE_ROADBED_GRAY:
        lab = cv2.cvtColor(bgr, cv2.COLOR_BGR2LAB)
        lum = lab[:, :, 0].astype(np.int16)
        a_ch = lab[:, :, 1].astype(np.int16)
        b_ch = lab[:, :, 2].astype(np.int16)
        max_b = max(105, min(145, 129 + cfg.threshold_offset))
        max_l = max(60, min(235, 195 + cfg.threshold_offset))
        raw_mask = np.where(
            (a_ch >= 120) & (a_ch <= 137) & (b_ch >= 95) & (b_ch <= max_b) & (lum <= max_l),
            np.uint8(255),
            np.uint8(0),
        )
    elif mode == SEG_MODE_DARK_TRACK:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
        thresh = max(5, min(250, int(round(otsu_val)) - cfg.threshold_offset))
        raw_mask = np.where(gray <= thresh, np.uint8(255), np.uint8(0))
    elif mode == SEG_MODE_LIGHT_TRACK:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        thresh = max(5, min(250, int(round(otsu_val)) + cfg.threshold_offset))
        raw_mask = np.where(gray >= thresh, np.uint8(255), np.uint8(0))
    elif mode == SEG_MODE_ADAPTIVE:
        gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        block = max(15, (min(h, w) // 16) | 1)
        raw_mask = cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV,
            block,
            5 + cfg.threshold_offset * 0.25,
        )
    else:
        msg = f"Unsupported segmentation mode: {cfg.mode}"
        raise ValueError(msg)

    k = max(3, int(cfg.morph_kernel_px) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    cleaned = cv2.morphologyEx(raw_mask, cv2.MORPH_CLOSE, kernel)
    cleaned = cv2.morphologyEx(cleaned, cv2.MORPH_OPEN, kernel)

    if add_mask is not None and add_mask.shape[:2] == (h, w):
        cleaned = np.where(add_mask > 0, np.uint8(255), cleaned)
    if erase_mask is not None and erase_mask.shape[:2] == (h, w):
        cleaned = np.where(erase_mask > 0, np.uint8(0), cleaned)

    # Keep the largest connected component that isn't a thin border-hugging wall/window frame
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(cleaned, connectivity=8)
    if num_labels <= 1:
        return np.zeros((h, w), dtype=np.uint8)

    min_pixels = max(25, int(h * w * cfg.min_area_ratio))
    largest_idx = 0
    largest_area = 0
    for lbl in range(1, num_labels):
        area = int(stats[lbl, cv2.CC_STAT_AREA])
        if area < min_pixels:
            continue
        bw = int(stats[lbl, cv2.CC_STAT_WIDTH])
        bh = int(stats[lbl, cv2.CC_STAT_HEIGHT])
        top = int(stats[lbl, cv2.CC_STAT_TOP])
        if (top <= 2 or top + bh >= h - 2) and bh < h * 0.12 and bw > w * 0.5:
            continue
        if area > largest_area:
            largest_area = area
            largest_idx = lbl
    if largest_idx == 0:
        return np.zeros((h, w), dtype=np.uint8)

    result = np.where(labels == largest_idx, np.uint8(255), np.uint8(0))
    # Fill tiny internal pinholes (slot rails / lane stripes / logos) without closing infields
    result = _fill_small_holes(result, max_hole_ratio=0.004)
    hole_kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (max(3, k), max(3, k)))
    result = cv2.morphologyEx(result, cv2.MORPH_CLOSE, hole_kernel)
    return result


def _fill_small_holes(mask: np.ndarray, *, max_hole_ratio: float = 0.004) -> np.ndarray:
    """Fill interior background holes smaller than ``max_hole_ratio`` of mask area."""
    mask_area = int(np.count_nonzero(mask))
    if mask_area == 0:
        return mask
    inv = np.where(mask == 0, np.uint8(255), np.uint8(0))
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=8)
    if num_labels <= 1:
        return mask
    border_labels = (
        set(labels[0, :].tolist())
        | set(labels[-1, :].tolist())
        | set(labels[:, 0].tolist())
        | set(labels[:, -1].tolist())
    )
    max_area = max(40, int(mask_area * max_hole_ratio))
    out = mask.copy()
    for lbl in range(1, num_labels):
        if lbl in border_labels:
            continue
        if int(stats[lbl, cv2.CC_STAT_AREA]) <= max_area:
            out[labels == lbl] = 255
    return out


def _zhang_suen_thin(mask: np.ndarray) -> np.ndarray:
    """Run vectorized Zhang-Suen thinning on a binary mask after mild boundary smoothing."""
    blur = cv2.GaussianBlur(mask, (5, 5), 0)
    img = (blur >= 128).astype(np.uint8)
    padded = np.pad(img, 1, mode="constant", constant_values=0)

    for _ in range(512):
        changed = False
        for step in (0, 1):
            p2 = padded[:-2, 1:-1]
            p3 = padded[:-2, 2:]
            p4 = padded[1:-1, 2:]
            p5 = padded[2:, 2:]
            p6 = padded[2:, 1:-1]
            p7 = padded[2:, :-2]
            p8 = padded[1:-1, :-2]
            p9 = padded[:-2, :-2]
            p1 = padded[1:-1, 1:-1]

            neighbors = p2 + p3 + p4 + p5 + p6 + p7 + p8 + p9
            transitions = (
                ((p2 == 0) & (p3 == 1)).astype(np.uint8)
                + ((p3 == 0) & (p4 == 1)).astype(np.uint8)
                + ((p4 == 0) & (p5 == 1)).astype(np.uint8)
                + ((p5 == 0) & (p6 == 1)).astype(np.uint8)
                + ((p6 == 0) & (p7 == 1)).astype(np.uint8)
                + ((p7 == 0) & (p8 == 1)).astype(np.uint8)
                + ((p8 == 0) & (p9 == 1)).astype(np.uint8)
                + ((p9 == 0) & (p2 == 1)).astype(np.uint8)
            )
            if step == 0:
                cond3 = (p2 * p4 * p6) == 0
                cond4 = (p4 * p6 * p8) == 0
            else:
                cond3 = (p2 * p4 * p8) == 0
                cond4 = (p2 * p6 * p8) == 0

            remove = (p1 == 1) & (neighbors >= 2) & (neighbors <= 6) & (transitions == 1) & cond3
            remove &= cond4
            if np.any(remove):
                padded[1:-1, 1:-1][remove] = 0
                changed = True
        if not changed:
            break

    # Remove redundant L-corner stairstep pixels so diagonal lines are strictly 1px wide
    for _ in range(2):
        p2 = padded[:-2, 1:-1]
        p3 = padded[:-2, 2:]
        p4 = padded[1:-1, 2:]
        p5 = padded[2:, 2:]
        p6 = padded[2:, 1:-1]
        p7 = padded[2:, :-2]
        p8 = padded[1:-1, :-2]
        p9 = padded[:-2, :-2]
        p1 = padded[1:-1, 1:-1]
        # Only remove an L-corner pixel when its two 4-neighbors are connected via it
        # and the opposite diagonal is empty (strictly preserves 8-connectivity).
        l_ne = (p1 == 1) & (p2 == 1) & (p4 == 1) & (p7 == 0) & (p6 == 0) & (p8 == 0)
        padded[1:-1, 1:-1][l_ne] = 0
        l_se = (p1 == 1) & (p4 == 1) & (p6 == 1) & (p9 == 0) & (p2 == 0) & (p8 == 0)
        padded[1:-1, 1:-1][l_se] = 0
        l_sw = (p1 == 1) & (p6 == 1) & (p8 == 1) & (p3 == 0) & (p2 == 0) & (p4 == 0)
        padded[1:-1, 1:-1][l_sw] = 0
        l_nw = (p1 == 1) & (p8 == 1) & (p2 == 1) & (p5 == 0) & (p4 == 0) & (p6 == 0)
        padded[1:-1, 1:-1][l_nw] = 0

    return (padded[1:-1, 1:-1] * 255).astype(np.uint8)


def skeletonize_mask(mask: np.ndarray, *, max_dim: int = 512) -> np.ndarray:
    """Compute a 1-pixel-wide topological skeleton using vectorized Zhang-Suen thinning."""
    h, w = mask.shape[:2]
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        work = cv2.resize(
            mask,
            (max(16, int(round(w * scale))), max(16, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )
        skel_small = _zhang_suen_thin(work)
        return cv2.resize(skel_small, (w, h), interpolation=cv2.INTER_NEAREST)
    return _zhang_suen_thin(mask)


def estimate_track_width_px(mask: np.ndarray, skeleton: np.ndarray) -> float:
    """Estimate median track roadbed width in pixels using distance transform along skeleton."""
    if not np.any(mask > 0):
        return 0.0
    dist = cv2.distanceTransform((mask > 0).astype(np.uint8), cv2.DIST_L2, 5)
    vals = dist[skeleton > 0]
    if vals.size == 0:
        vals = dist[mask > 0]
    if vals.size == 0:
        return 0.0
    # Exclude top 15% widest samples (bridge overlaps / wide aprons)
    cutoff = float(np.percentile(vals, 85))
    trimmed = vals[vals <= cutoff]
    median_r = float(np.median(trimmed)) if trimmed.size > 0 else float(np.median(vals))
    return max(2.0, 2.0 * median_r)


def compute_mm_per_px(
    calibration: CalibrationConfig,
    estimated_width_px: float,
    system_roadbed_width_mm: float,
) -> float:
    """Compute millimeters-per-pixel from either Reference Ruler or Auto Track Width."""
    if calibration.manual_mm_per_px is not None and calibration.manual_mm_per_px > 0.0:
        return float(calibration.manual_mm_per_px)
    if (
        calibration.mode == CAL_MODE_RULER
        and calibration.ruler_p1 is not None
        and calibration.ruler_p2 is not None
        and calibration.ruler_length_mm > 0.0
    ):
        px_dist = math.hypot(
            calibration.ruler_p2[0] - calibration.ruler_p1[0],
            calibration.ruler_p2[1] - calibration.ruler_p1[1],
        )
        if px_dist > 1e-3:
            return float(calibration.ruler_length_mm) / px_dist
    if estimated_width_px > 1.0:
        return float(system_roadbed_width_mm) / estimated_width_px
    return 1.0


def _skeleton_neighbors(
    pixel: tuple[int, int],
    pixel_set: set[tuple[int, int]],
) -> list[tuple[int, int]]:
    y, x = pixel
    return [(y + dy, x + dx) for dy, dx in _NEIGHBOR_OFFSETS if (y + dy, x + dx) in pixel_set]


def _polyline_len(pts: list[tuple[float, float]]) -> float:
    return sum(
        math.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1])
        for i in range(len(pts) - 1)
    )


def _unit_tangent(pts: list[tuple[float, float]], from_start: bool) -> tuple[float, float]:
    """Compute outward unit tangent along ``pts`` from start or end (over up to 12 pts)."""
    if len(pts) < 2:
        return (1.0, 0.0)
    span = min(len(pts) - 1, 12)
    if from_start:
        dx = pts[span][0] - pts[0][0]
        dy = pts[span][1] - pts[0][1]
    else:
        dx = pts[-1 - span][0] - pts[-1][0]
        dy = pts[-1 - span][1] - pts[-1][1]
    mag = math.hypot(dx, dy)
    if mag < 1e-9:
        return (1.0, 0.0)
    return (dx / mag, dy / mag)


def _smooth_polyline(
    pts: list[tuple[float, float]],
    window: int,
    is_closed: bool,
) -> list[tuple[float, float]]:
    """Apply a centered moving-average filter preserving closed-loop continuity."""
    n = len(pts)
    if n < 5 or window < 3:
        return list(pts)
    half = window // 2
    out: list[tuple[float, float]] = []
    for i in range(n):
        sx = 0.0
        sy = 0.0
        count = 0
        for d in range(-half, half + 1):
            idx = i + d
            if is_closed:
                idx %= n
            elif idx < 0 or idx >= n:
                continue
            sx += pts[idx][0]
            sy += pts[idx][1]
            count += 1
        out.append((sx / count, sy / count))
    return out


def _resample_polyline(
    pts: list[tuple[float, float]],
    step: float,
    is_closed: bool,
) -> list[tuple[float, float]]:
    """Uniformly resample a polyline to approximately ``step`` spacing."""
    if len(pts) < 2 or step <= 0.0:
        return list(pts)
    ring = list(pts) + ([pts[0]] if is_closed else [])
    cum = [0.0]
    for i in range(len(ring) - 1):
        cum.append(cum[-1] + math.hypot(ring[i + 1][0] - ring[i][0], ring[i + 1][1] - ring[i][1]))
    total = cum[-1]
    if total < step:
        return list(pts)

    n_samples = max(8, int(round(total / step)))
    out: list[tuple[float, float]] = []
    seg_idx = 0
    for k in range(n_samples):
        target = (total * k) / (n_samples if is_closed else max(1, n_samples - 1))
        while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < target:
            seg_idx += 1
        seg_len = cum[seg_idx + 1] - cum[seg_idx]
        t = (target - cum[seg_idx]) / seg_len if seg_len > 1e-9 else 0.0
        x0, y0 = ring[seg_idx]
        x1, y1 = ring[seg_idx + 1]
        out.append((x0 + (x1 - x0) * t, y0 + (y1 - y0) * t))
    return out


def _crossing_number(
    pixel: tuple[int, int],
    pixel_set: set[tuple[int, int]],
) -> int:
    """Return the Rutovitz 8-ring crossing number (1=endpoint, 2=curve, >=3=junction)."""
    y, x = pixel
    ring = [1 if (y + dy, x + dx) in pixel_set else 0 for dy, dx in _RING_OFFSETS]
    return sum(1 for i in range(8) if ring[i] == 0 and ring[(i + 1) % 8] == 1)


def trace_centerline_from_skeleton(
    skeleton: np.ndarray,
    *,
    estimated_width_px: float = 20.0,
    smooth_window: int = 7,
) -> tuple[list[tuple[float, float]], bool, list[tuple[float, float]]]:
    """Trace an ordered centerline polyline (x, y) and crossing points from a 1px skeleton.

    Handles both simple closed loops and figure-8 / overpass crossings via Rutovitz
    crossing-number junction detection and degree-4 tangent-continuity branch pairing.
    """
    ys, xs = np.nonzero(skeleton > 0)
    if len(xs) < 6:
        return [], False, []

    pixel_set = {(int(y), int(x)) for y, x in zip(ys, xs, strict=False)}
    crossing_nums = {p: _crossing_number(p, pixel_set) for p in pixel_set}
    neighbor_counts = {p: len(_skeleton_neighbors(p, pixel_set)) for p in pixel_set}

    # Fast path: pure simple loop (all pixels have CN == 2 and degree <= 4)
    if all(crossing_nums[p] == 2 and neighbor_counts[p] <= 4 for p in pixel_set):
        start = min(pixel_set)
        ordered = [start]
        visited = {start}
        curr = start
        while True:
            nbrs = [n for n in _skeleton_neighbors(curr, pixel_set) if n not in visited]
            if not nbrs:
                break
            curr = nbrs[0]
            visited.add(curr)
            ordered.append(curr)
        pts = [(float(x), float(y)) for y, x in ordered]
        pts = _resample_polyline(pts, step=max(2.0, estimated_width_px * 0.2), is_closed=True)
        pts = _smooth_polyline(pts, smooth_window, is_closed=True)
        return pts, True, []

    # Cluster true junction pixels (CN >= 3 or 5+ neighbor crossing hubs) within a small merge
    # radius so twin T-junctions at a bridge crossing merge into a single 4-way crossing node.
    junction_pixels = {p for p in pixel_set if crossing_nums[p] >= 3 or neighbor_counts[p] >= 5}
    merge_radius = max(3, int(round(estimated_width_px * 0.45)))
    node_id_of: dict[tuple[int, int], int] = {}
    node_centroids: dict[int, tuple[float, float]] = {}
    next_node_id = 0

    remaining_j = set(junction_pixels)
    while remaining_j:
        seed = next(iter(remaining_j))
        cluster: list[tuple[int, int]] = []
        queue = deque([seed])
        remaining_j.remove(seed)
        while queue:
            cur = queue.popleft()
            cluster.append(cur)
            cy, cx = cur
            to_add = [
                other
                for other in remaining_j
                if abs(other[0] - cy) <= merge_radius and abs(other[1] - cx) <= merge_radius
            ]
            for other in to_add:
                remaining_j.remove(other)
                queue.append(other)
        nid = next_node_id
        next_node_id += 1
        hub = set(cluster)
        for pix in cluster:
            for nbr in _skeleton_neighbors(pix, pixel_set):
                if nbr not in node_id_of:
                    hub.add(nbr)
        for pix in hub:
            node_id_of[pix] = nid
        mean_x = sum(p[1] for p in cluster) / len(cluster)
        mean_y = sum(p[0] for p in cluster) / len(cluster)
        node_centroids[nid] = (mean_x, mean_y)

    # Also register endpoints (CN == 1) as graph nodes
    for p, cn in crossing_nums.items():
        if cn == 1 and p not in node_id_of:
            nid = next_node_id
            next_node_id += 1
            node_id_of[p] = nid
            node_centroids[nid] = (float(p[1]), float(p[0]))

    # Absorb any short pixels strictly inside a junction cluster's merge ball
    cluster_members: dict[int, set[tuple[int, int]]] = {}
    for pix, nid in node_id_of.items():
        cluster_members.setdefault(nid, set()).add(pix)

    # Extract edges (chains of non-node pixels connecting two nodes)
    # Each edge: (edge_id, u_node, v_node, [(x, y), ...])
    edges: dict[int, tuple[int, int, list[tuple[float, float]]]] = {}
    visited_non_node: set[tuple[int, int]] = set()
    next_edge_id = 0

    for nid, members in cluster_members.items():
        for mpix in members:
            for nbr in _skeleton_neighbors(mpix, pixel_set):
                if nbr in node_id_of or nbr in visited_non_node:
                    continue
                chain_pix = [nbr]
                visited_non_node.add(nbr)
                prev = mpix
                curr = nbr
                end_nid: int | None = None
                while True:
                    next_candidates = [n for n in _skeleton_neighbors(curr, pixel_set) if n != prev]
                    hit_node = [n for n in next_candidates if n in node_id_of]
                    if hit_node:
                        end_nid = node_id_of[hit_node[0]]
                        break
                    unvisited = [n for n in next_candidates if n not in visited_non_node]
                    if not unvisited:
                        break
                    nxt = unvisited[0]
                    visited_non_node.add(nxt)
                    chain_pix.append(nxt)
                    prev, curr = curr, nxt

                if end_nid is None:
                    # Reached a dead-end pixel not previously marked
                    end_nid = next_node_id
                    next_node_id += 1
                    node_centroids[end_nid] = (float(curr[1]), float(curr[0]))

                # Skip tiny intra-cluster self-loops
                pts = (
                    [node_centroids[nid]]
                    + [(float(x), float(y)) for y, x in chain_pix]
                    + [node_centroids[end_nid]]
                )
                if end_nid == nid and _polyline_len(pts) < max(10.0, estimated_width_px * 1.2):
                    continue
                edges[next_edge_id] = (nid, end_nid, pts)
                next_edge_id += 1

    # Prune dead-end spurs iteratively
    spur_thresh = max(12.0, estimated_width_px * 1.1)
    for _ in range(16):
        incident: dict[int, list[int]] = {}
        for eid, (u, v, _pts) in edges.items():
            incident.setdefault(u, []).append(eid)
            if v != u:
                incident.setdefault(v, []).append(eid)
        to_remove: list[int] = []
        for eid, (u, v, pts) in edges.items():
            u_deg = len(incident.get(u, []))
            v_deg = len(incident.get(v, []))
            if (u_deg == 1 or v_deg == 1) and _polyline_len(pts) < spur_thresh:
                to_remove.append(eid)
        if not to_remove:
            break
        for eid in to_remove:
            edges.pop(eid, None)

    # Contract short internal bars connecting two degree-3+ junctions (angled bridge crossings
    # where thinning splits a 4-way X-crossing into two nearby T-junctions).
    contract_thresh = max(14.0, estimated_width_px * 1.5)
    for _ in range(32):
        incident = {}
        for eid, (u, v, _pts) in edges.items():
            incident.setdefault(u, []).append(eid)
            if v != u:
                incident.setdefault(v, []).append(eid)
        short_bar: int | None = None
        short_len = contract_thresh
        for eid, (u, v, pts) in edges.items():
            if u == v:
                continue
            if len(incident.get(u, [])) >= 3 and len(incident.get(v, [])) >= 3:
                elen = _polyline_len(pts)
                if elen < short_len:
                    short_len = elen
                    short_bar = eid
        if short_bar is None:
            break
        u, v, _pts = edges.pop(short_bar)
        ux, uy = node_centroids[u]
        vx, vy = node_centroids[v]
        merged_pt = ((ux + vx) * 0.5, (uy + vy) * 0.5)
        node_centroids[u] = merged_pt
        for eid, (eu, ev, epts) in list(edges.items()):
            new_u = u if eu == v else eu
            new_v = u if ev == v else ev
            if new_u != eu or new_v != ev or eu == u or ev == u:
                updated_pts = list(epts)
                if new_u == u:
                    updated_pts[0] = merged_pt
                if new_v == u:
                    updated_pts[-1] = merged_pt
                if new_u == new_v and _polyline_len(updated_pts) < contract_thresh:
                    edges.pop(eid, None)
                else:
                    edges[eid] = (new_u, new_v, updated_pts)

    # Duplicate shared overlap segments connecting two odd-degree junctions (where an overpass
    # runs parallel over a lower track segment in 2D) so every crossing vertex has even degree.
    dup_thresh = max(30.0, estimated_width_px * 4.5)
    for _ in range(16):
        inc_count: dict[int, int] = {}
        for _eid, (u, v, _pts) in edges.items():
            inc_count[u] = inc_count.get(u, 0) + 1
            inc_count[v] = inc_count.get(v, 0) + 1
        best_dup: int | None = None
        best_len = dup_thresh
        for eid, (u, v, pts) in edges.items():
            if u != v and inc_count.get(u, 0) % 2 == 1 and inc_count.get(v, 0) % 2 == 1:
                elen = _polyline_len(pts)
                if elen < best_len:
                    best_len = elen
                    best_dup = eid
        if best_dup is None:
            break
        u, v, pts = edges[best_dup]
        edges[next_edge_id] = (u, v, list(pts))
        next_edge_id += 1

    if not edges:
        # Fallback: trace longest simple pixel walk
        ordered_xy = [(float(x), float(y)) for y, x in sorted(pixel_set)]
        return ordered_xy, False, []

    # Build incident map: node_id -> list of (edge_id, is_start_end_of_edge)
    # where is_start=True means the edge leaves node_id from its start (u == node_id).
    incident_ends: dict[int, list[tuple[int, bool]]] = {}
    for eid, (u, v, _pts) in edges.items():
        incident_ends.setdefault(u, []).append((eid, True))
        incident_ends.setdefault(v, []).append((eid, False))

    # Pair incident ends at every junction by tangent continuity (opposite directions)
    pairings: dict[tuple[int, bool], tuple[int, bool]] = {}
    crossings_px: list[tuple[float, float]] = []

    for nid, ends in incident_ends.items():
        if len(ends) == 2:
            a, b = ends
            pairings[a] = b
            pairings[b] = a
        elif len(ends) >= 4:
            crossings_px.append(node_centroids[nid])
            tangents = {end: _unit_tangent(edges[end[0]][2], from_start=end[1]) for end in ends}
            unpaired = list(ends)
            while len(unpaired) >= 2:
                best_pair: tuple[tuple[int, bool], tuple[int, bool]] | None = None
                best_dot = 2.0
                for i in range(len(unpaired)):
                    for j in range(i + 1, len(unpaired)):
                        ea, eb = unpaired[i], unpaired[j]
                        if ea[0] == eb[0]:
                            continue
                        ta, tb = tangents[ea], tangents[eb]
                        dot = ta[0] * tb[0] + ta[1] * tb[1]
                        if dot < best_dot:
                            best_dot = dot
                            best_pair = (ea, eb)
                if best_pair is None:
                    break
                ea, eb = best_pair
                pairings[ea] = eb
                pairings[eb] = ea
                unpaired.remove(ea)
                unpaired.remove(eb)
        elif len(ends) == 3:
            # Pair the two most colinear branches (e.g. remaining T-junction)
            tangents = {end: _unit_tangent(edges[end[0]][2], from_start=end[1]) for end in ends}
            best_pair = (ends[0], ends[1])
            best_dot = 2.0
            for i in range(3):
                for j in range(i + 1, 3):
                    ta, tb = tangents[ends[i]], tangents[ends[j]]
                    dot = ta[0] * tb[0] + ta[1] * tb[1]
                    if dot < best_dot:
                        best_dot = dot
                        best_pair = (ends[i], ends[j])
            pairings[best_pair[0]] = best_pair[1]
            pairings[best_pair[1]] = best_pair[0]

    # Walk chains following pairings to collect all cycles / paths
    def _walk_components() -> list[tuple[bool, float, list[int], list[tuple[float, float]]]]:
        visited_e: set[int] = set()
        comps: list[tuple[bool, float, list[int], list[tuple[float, float]]]] = []
        for start_eid in edges:
            if start_eid in visited_e:
                continue
            chain_pts: list[tuple[float, float]] = []
            used_eids: list[int] = []
            curr_eid = start_eid
            from_start = True
            local_visited: set[int] = set()
            closed = False

            while curr_eid not in local_visited:
                local_visited.add(curr_eid)
                visited_e.add(curr_eid)
                used_eids.append(curr_eid)
                _u, _v, pts = edges[curr_eid]
                ordered_seg = pts if from_start else list(reversed(pts))
                if chain_pts:
                    chain_pts.extend(ordered_seg[1:])
                else:
                    chain_pts.extend(ordered_seg)

                exit_end = (curr_eid, not from_start)
                nxt = pairings.get(exit_end)
                if nxt is None:
                    break
                nxt_eid, nxt_is_start = nxt
                if nxt_eid == start_eid and nxt_is_start:
                    closed = True
                    break
                curr_eid = nxt_eid
                from_start = nxt_is_start

            comps.append((closed, _polyline_len(chain_pts), used_eids, chain_pts))
        return comps

    # Hierholzer-style cycle splicing: if two closed cycles meet at a degree-4+ crossing,
    # evaluate both splice orientations across all shared crossing nodes and pick the one
    # with the smoothest (most colinear) tangent continuity.
    for _ in range(16):
        comps = _walk_components()
        closed_comps = [c for c in comps if c[0]]
        if len(closed_comps) <= 1:
            break
        edge_to_comp: dict[int, int] = {}
        for cid, (_cl, _ln, eids, _pts) in enumerate(closed_comps):
            for eid in eids:
                edge_to_comp[eid] = cid

        best_splice: (
            tuple[
                float,
                tuple[int, bool],
                tuple[int, bool],
                tuple[int, bool],
                tuple[int, bool],
            ]
            | None
        ) = None

        for _nid, ends in incident_ends.items():
            if len(ends) < 4:
                continue
            tangents = {end: _unit_tangent(edges[end[0]][2], from_start=end[1]) for end in ends}
            pairs_at_node: list[tuple[tuple[int, bool], tuple[int, bool]]] = []
            seen_end: set[tuple[int, bool]] = set()
            for e in ends:
                if e in seen_end or e not in pairings:
                    continue
                partner = pairings[e]
                if partner in seen_end:
                    continue
                seen_end.add(e)
                seen_end.add(partner)
                pairs_at_node.append((e, partner))

            for i in range(len(pairs_at_node)):
                for j in range(i + 1, len(pairs_at_node)):
                    a1, a2 = pairs_at_node[i]
                    b1, b2 = pairs_at_node[j]
                    c_a = edge_to_comp.get(a1[0])
                    c_b = edge_to_comp.get(b1[0])
                    if c_a is None or c_b is None or c_a == c_b:
                        continue
                    # Compare both valid splice pairings: (a1-b1, a2-b2) vs (a1-b2, a2-b1)
                    ta1, ta2 = tangents[a1], tangents[a2]
                    tb1, tb2 = tangents[b1], tangents[b2]
                    score_1 = (ta1[0] * tb1[0] + ta1[1] * tb1[1]) + (
                        ta2[0] * tb2[0] + ta2[1] * tb2[1]
                    )
                    score_2 = (ta1[0] * tb2[0] + ta1[1] * tb2[1]) + (
                        ta2[0] * tb1[0] + ta2[1] * tb1[1]
                    )
                    if score_1 <= score_2:
                        cand = (score_1, a1, b1, a2, b2)
                    else:
                        cand = (score_2, a1, b2, a2, b1)
                    if best_splice is None or cand[0] < best_splice[0]:
                        best_splice = cand

        if best_splice is None:
            break
        _sc, p1, q1, p2, q2 = best_splice
        pairings[p1] = q1
        pairings[q1] = p1
        pairings[p2] = q2
        pairings[q2] = p2

    candidates = [(cl, ln, pts) for cl, ln, _eids, pts in _walk_components()]

    best_loop: list[tuple[float, float]] = []
    best_closed = False
    if candidates:
        max_len = max(c[1] for c in candidates)
        # Prefer closed loops unless a closed loop is just a tiny artifact (< 35% of longest path)
        viable_closed = [c for c in candidates if c[0] and c[1] >= max_len * 0.35]
        chosen = (
            max(viable_closed, key=lambda c: c[1])
            if viable_closed
            else max(candidates, key=lambda c: c[1])
        )
        best_closed, _best_len, best_loop = chosen

    if len(best_loop) >= 4:
        best_loop = _resample_polyline(
            best_loop,
            step=max(2.0, estimated_width_px * 0.2),
            is_closed=best_closed,
        )
        best_loop = _smooth_polyline(best_loop, smooth_window, is_closed=best_closed)

    return best_loop, best_closed, crossings_px


def detect_powerbase_location(
    mask: np.ndarray,
    bgr: np.ndarray,
    centerline_px: list[tuple[float, float]],
    *,
    estimated_width_px: float,
    crossings_px: list[tuple[float, float]] | None = None,
) -> tuple[float, float] | None:
    """Detect a powerbase side-protrusion (e.g., ARC PRO box) along a straight track segment."""
    n = len(centerline_px)
    if n < 12 or estimated_width_px < 8.0:
        return None

    h, w = mask.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    cross_pts = crossings_px or []
    cross_excl = estimated_width_px * 1.8
    max_ray = int(round(estimated_width_px * 1.75))

    def _ray_extent(x0: float, y0: float, nx: float, ny: float) -> float:
        dist = 0.0
        for step in range(1, max_ray + 1):
            px = int(round(x0 + nx * step))
            py = int(round(y0 + ny * step))
            if px < 0 or px >= w or py < 0 or py >= h or mask[py, px] == 0:
                break
            dist = float(step)
        return dist

    scores: list[tuple[int, float]] = []
    for i in range(n):
        x, y = centerline_px[i]
        if any(math.hypot(x - cx, y - cy) < cross_excl for cx, cy in cross_pts):
            continue
        p_prev = centerline_px[(i - 3) % n]
        p_next = centerline_px[(i + 3) % n]
        p_mid = centerline_px[i]
        v1x, v1y = p_mid[0] - p_prev[0], p_mid[1] - p_prev[1]
        v2x, v2y = p_next[0] - p_mid[0], p_next[1] - p_mid[1]
        m1, m2 = math.hypot(v1x, v1y), math.hypot(v2x, v2y)
        if m1 < 1e-3 or m2 < 1e-3:
            continue
        dot = max(-1.0, min(1.0, (v1x * v2x + v1y * v2y) / (m1 * m2)))
        if math.degrees(math.acos(dot)) > 16.0:
            continue

        tx, ty = (v1x / m1 + v2x / m2), (v1y / m1 + v2y / m2)
        tm = math.hypot(tx, ty)
        if tm < 1e-6:
            continue
        nx, ny = -ty / tm, tx / tm

        left_ext = _ray_extent(x, y, nx, ny)
        right_ext = _ray_extent(x, y, -nx, -ny)
        hi_ext = max(left_ext, right_ext)
        lo_ext = min(left_ext, right_ext)

        # Asymmetric side protrusion: one side bulges past normal half-width while other stays ~0.5w
        if (
            0.30 * estimated_width_px <= lo_ext <= 0.72 * estimated_width_px
            and 0.74 * estimated_width_px <= hi_ext <= 1.65 * estimated_width_px
        ):
            bulge_ratio = (hi_ext - lo_ext) / estimated_width_px
            # Small bonus for high-contrast logo/writing on the powerbase roadbed
            r_patch = max(3, int(round(estimated_width_px * 0.3)))
            ix, iy = int(round(x)), int(round(y))
            patch = gray[
                max(0, iy - r_patch) : min(h, iy + r_patch),
                max(0, ix - r_patch) : min(w, ix + r_patch),
            ]
            tex_bonus = float(np.std(patch)) / 100.0 if patch.size > 0 else 0.0
            scores.append((i, bulge_ratio + 0.35 * tex_bonus))

    if not scores:
        return None

    # Group contiguous index runs and pick the highest-scoring compact protrusion run
    runs: list[list[tuple[int, float]]] = []
    for item in scores:
        if runs and item[0] <= runs[-1][-1][0] + 2:
            runs[-1].append(item)
        else:
            runs.append([item])

    # Prefer compact runs (>= 2 samples and <= 18 samples) over long aprons
    viable = [r for r in runs if 2 <= len(r) <= 18]
    if not viable:
        viable = runs
    best_run = max(viable, key=lambda r: sum(sc for _, sc in r))
    mid_idx = best_run[len(best_run) // 2][0]
    return centerline_px[mid_idx]


def extract_track_from_image(
    bgr: np.ndarray,
    *,
    system_roadbed_width_mm: float = 156.0,
    perspective_quad: PerspectiveQuad | None = None,
    calibration: CalibrationConfig | None = None,
    segmentation: SegmentationConfig | None = None,
    add_mask: np.ndarray | None = None,
    erase_mask: np.ndarray | None = None,
) -> ExtractedTrack:
    """Run the complete overhead-image-to-centerline vision pipeline."""
    cal = calibration if calibration is not None else CalibrationConfig()
    seg = segmentation if segmentation is not None else SegmentationConfig()

    rectified = apply_perspective_warp(bgr, perspective_quad) if perspective_quad else bgr.copy()
    mask = segment_track(rectified, seg, add_mask=add_mask, erase_mask=erase_mask)

    # Run thinning & graph tracing in a continuous downscaled space (no upscaling pixel gaps),
    # then map the resulting float polyline coordinates cleanly back to full image resolution.
    h, w = mask.shape[:2]
    max_dim = 512
    if max(h, w) > max_dim:
        trace_scale = max_dim / float(max(h, w))
        mask_work = cv2.resize(
            mask,
            (max(16, int(round(w * trace_scale))), max(16, int(round(h * trace_scale)))),
            interpolation=cv2.INTER_AREA,
        )
        skel_work = _zhang_suen_thin(mask_work)
        width_work = estimate_track_width_px(mask_work, skel_work)
        centerline_work, is_closed, crossings_work = trace_centerline_from_skeleton(
            skel_work,
            estimated_width_px=max(6.0, width_work),
            smooth_window=seg.smooth_window,
        )
        inv_scale = 1.0 / trace_scale
        width_px = width_work * inv_scale
        centerline_px = [(x * inv_scale, y * inv_scale) for x, y in centerline_work]
        crossings_px = [(x * inv_scale, y * inv_scale) for x, y in crossings_work]
        skeleton = cv2.resize(skel_work, (w, h), interpolation=cv2.INTER_NEAREST)
    else:
        skeleton = _zhang_suen_thin(mask)
        width_px = estimate_track_width_px(mask, skeleton)
        centerline_px, is_closed, crossings_px = trace_centerline_from_skeleton(
            skeleton,
            estimated_width_px=max(6.0, width_px),
            smooth_window=seg.smooth_window,
        )

    mm_per_px = compute_mm_per_px(cal, width_px, system_roadbed_width_mm)

    warnings: list[str] = []
    if not centerline_px:
        warnings.append("No track centerline detected. Try another segmentation mode or brush.")
        return ExtractedTrack(
            rectified_bgr=rectified,
            mask=mask,
            skeleton=skeleton,
            centerline_px=[],
            centerline_mm=[],
            estimated_width_px=width_px,
            mm_per_px=mm_per_px,
            is_closed=False,
            crossings=[],
            warnings=warnings,
        )

    cx = sum(p[0] for p in centerline_px) / len(centerline_px)
    cy = sum(p[1] for p in centerline_px) / len(centerline_px)
    centerline_mm = [((x - cx) * mm_per_px, (y - cy) * mm_per_px) for x, y in centerline_px]
    crossings = [
        CrossingPoint(
            x_mm=(x - cx) * mm_per_px,
            y_mm=(y - cy) * mm_per_px,
            x_px=x,
            y_px=y,
        )
        for x, y in crossings_px
    ]
    powerbase_px = detect_powerbase_location(
        mask,
        rectified,
        centerline_px,
        estimated_width_px=width_px,
        crossings_px=crossings_px,
    )
    powerbase_mm = (
        ((powerbase_px[0] - cx) * mm_per_px, (powerbase_px[1] - cy) * mm_per_px)
        if powerbase_px is not None
        else None
    )
    if not is_closed:
        warnings.append(
            "Extracted centerline is not a closed loop; use Mask Brush or Edit Line to close gaps."
        )

    return ExtractedTrack(
        rectified_bgr=rectified,
        mask=mask,
        skeleton=skeleton,
        centerline_px=centerline_px,
        centerline_mm=centerline_mm,
        estimated_width_px=width_px,
        mm_per_px=mm_per_px,
        is_closed=is_closed,
        crossings=crossings,
        powerbase_pos_px=powerbase_px,
        powerbase_pos_mm=powerbase_mm,
        warnings=warnings,
    )
