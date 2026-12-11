"""Discrete catalog part-fitting solver with loop closure and bridge elevation assignment.

Pure Python + NumPy (zero PySide6 widget dependencies).
"""

from __future__ import annotations

import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

import numpy as np

from importer.catalog_adapter import (
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
    transform_polygon,
)
from importer.models import (
    DEFAULT_BEAM_WIDTH,
    DEFAULT_MAX_ANGLE_DEG,
    DEFAULT_MAX_GAP_MM,
    BomEntry,
    CatalogPart,
    CrossingPoint,
    FittedPiece,
    SolveResult,
)


@dataclass(frozen=True)
class _Move:
    part: CatalogPart
    is_flipped: bool
    local_mid: tuple[float, float]


@dataclass(frozen=True)
class _ChainNode:
    part: CatalogPart
    is_flipped: bool
    position: tuple[float, float]
    rotation_deg: float
    entry_world: tuple[float, float]
    exit_world: tuple[float, float]
    exit_normal: tuple[float, float]
    mid_err: float


@dataclass
class _BeamState:
    cost: float
    s_progress: float
    exit_pos: tuple[float, float]
    exit_normal: tuple[float, float]
    nodes: tuple[_ChainNode, ...]


def _angle_diff_deg(n1: tuple[float, float], n2: tuple[float, float]) -> float:
    dot = max(-1.0, min(1.0, n1[0] * n2[0] + n1[1] * n2[1]))
    return math.degrees(math.acos(dot))


def _resample_centerline_mm(
    pts: Sequence[tuple[float, float]],
    step_mm: float,
    is_closed: bool,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, float]:
    """Resample ``pts`` to uniform spacing and return ``(xy, cum_s, tangents, total_len)``."""
    ring = list(pts) + ([pts[0]] if is_closed else [])
    cum = [0.0]
    for i in range(len(ring) - 1):
        cum.append(cum[-1] + math.hypot(ring[i + 1][0] - ring[i][0], ring[i + 1][1] - ring[i][1]))
    total = cum[-1]
    if total <= 1e-3:
        arr = np.array(pts, dtype=np.float64)
        return arr, np.zeros(len(arr)), np.tile([1.0, 0.0], (len(arr), 1)), 0.0

    n = max(16, int(round(total / step_mm)))
    out = np.zeros((n, 2), dtype=np.float64)
    seg = 0
    denom = n if is_closed else max(1, n - 1)
    for k in range(n):
        target = (total * k) / denom
        while seg < len(cum) - 2 and cum[seg + 1] < target:
            seg += 1
        seg_len = cum[seg + 1] - cum[seg]
        t = (target - cum[seg]) / seg_len if seg_len > 1e-9 else 0.0
        out[k, 0] = ring[seg][0] + (ring[seg + 1][0] - ring[seg][0]) * t
        out[k, 1] = ring[seg][1] + (ring[seg + 1][1] - ring[seg][1]) * t

    tangents = np.zeros_like(out)
    for k in range(n):
        nxt = out[(k + 1) % n] if is_closed else out[min(n - 1, k + 1)]
        prv = out[(k - 1) % n] if is_closed else out[max(0, k - 1)]
        d = nxt - prv
        mag = float(math.hypot(d[0], d[1]))
        tangents[k] = d / mag if mag > 1e-9 else np.array([1.0, 0.0])

    s_arr = np.linspace(0.0, total, n, endpoint=not is_closed)
    return out, s_arr, tangents, total


def _pick_straightest_anchor(tangents: np.ndarray, is_closed: bool) -> int:
    """Choose the index with lowest local curvature (best straight anchor)."""
    if not is_closed or len(tangents) < 8:
        return 0
    n = len(tangents)
    best_idx = 0
    best_curv = float("inf")
    w = min(4, n // 4)
    for i in range(n):
        t_prev = tangents[(i - w) % n]
        t_next = tangents[(i + w) % n]
        dot = max(-1.0, min(1.0, float(t_prev[0] * t_next[0] + t_prev[1] * t_next[1])))
        curv = math.acos(dot)
        if curv < best_curv:
            best_curv = curv
            best_idx = i
    return best_idx


def _sample_at_s(
    xy: np.ndarray,
    tangents: np.ndarray,
    total_len: float,
    s: float,
    is_closed: bool,
) -> tuple[tuple[float, float], tuple[float, float]]:
    n = len(xy)
    if total_len <= 1e-6 or n == 0:
        return (0.0, 0.0), (1.0, 0.0)
    if is_closed:
        frac = (s % total_len) / total_len
        idx_f = frac * n
        i0 = int(math.floor(idx_f)) % n
        i1 = (i0 + 1) % n
        t = idx_f - math.floor(idx_f)
    else:
        frac = max(0.0, min(1.0, s / total_len))
        idx_f = frac * (n - 1)
        i0 = min(n - 1, int(math.floor(idx_f)))
        i1 = min(n - 1, i0 + 1)
        t = idx_f - math.floor(idx_f)

    px = float(xy[i0, 0] + (xy[i1, 0] - xy[i0, 0]) * t)
    py = float(xy[i0, 1] + (xy[i1, 1] - xy[i0, 1]) * t)
    tx = float(tangents[i0, 0] + (tangents[i1, 0] - tangents[i0, 0]) * t)
    ty = float(tangents[i0, 1] + (tangents[i1, 1] - tangents[i0, 1]) * t)
    mag = math.hypot(tx, ty)
    if mag > 1e-9:
        tx /= mag
        ty /= mag
    return (px, py), (tx, ty)


def _compute_local_midpoint(part: CatalogPart) -> tuple[float, float]:
    """Return the piece-local centerline midpoint (accurate for both straights and arcs)."""
    ex0, ey0 = part.entry_pos
    ex1, ey1 = part.exit_pos
    if part.is_straight or part.radius_mm is None or part.sweep_angle_deg is None:
        return ((ex0 + ex1) * 0.5, (ey0 + ey1) * 0.5)
    # Estimate arc center from entry/exit normals & positions
    # Tangent at entry is -entry_normal; chord midpoint + sagitta offset
    mx = (ex0 + ex1) * 0.5
    my = (ey0 + ey1) * 0.5
    chord_dx = ex1 - ex0
    chord_dy = ey1 - ey0
    chord = math.hypot(chord_dx, chord_dy)
    if chord < 1e-6:
        return (mx, my)
    half_sweep = math.radians(part.sweep_angle_deg) * 0.5
    sagitta = part.radius_mm * (1.0 - math.cos(half_sweep))
    # Outward normal from chord towards arc bulge: check direction of -entry_normal
    in_x, in_y = -part.entry_normal[0], -part.entry_normal[1]
    px, py = -chord_dy / chord, chord_dx / chord
    # Choose perpendicular sign that agrees with entry inward tangent
    if (in_x * px + in_y * py) < 0.0:
        px, py = -px, -py
    return (mx - px * sagitta, my - py * sagitta)


def _build_moves(parts: Sequence[CatalogPart]) -> list[_Move]:
    """Build repeatable solver moves, strictly excluding powerbases so only one can be placed."""
    moves: list[_Move] = []
    for part in parts:
        if part.is_powerbase:
            continue
        mid = _compute_local_midpoint(part)
        moves.append(_Move(part=part, is_flipped=False, local_mid=mid))
        if not part.is_straight:
            moves.append(_Move(part=part, is_flipped=True, local_mid=mid))
    return moves


def _inject_single_powerbase(
    nodes: list[_ChainNode],
    powerbase_parts: Sequence[CatalogPart],
    powerbase_pos_mm: tuple[float, float] | None,
    *,
    powerbase_flipped: bool = False,
) -> list[_ChainNode]:
    """Replace at most one straight piece (or colinear run of straights) with a single Powerbase."""
    if not nodes or not powerbase_parts:
        return nodes

    # Prefer ARC PRO / digital powerbases if multiple exist in the catalog, else first matching
    ordered_pbs = sorted(
        powerbase_parts,
        key=lambda p: (0 if "arc" in p.name.lower() else 1, -p.length_mm, p.part_number),
    )

    # Candidate: (dist_to_pb, span_len, start_idx, end_idx, pb_part)
    best_candidate: tuple[float, int, int, int, CatalogPart] | None = None
    n = len(nodes)

    for start_idx in range(n):
        if not nodes[start_idx].part.is_straight:
            continue
        run_len = 0.0
        base_nrm = nodes[start_idx].exit_normal
        for span in range(1, min(5, n - start_idx + 1)):
            end_idx = start_idx + span - 1
            nd = nodes[end_idx]
            if not nd.part.is_straight:
                break
            if span > 1 and _angle_diff_deg(base_nrm, nd.exit_normal) > 5.0:
                break
            run_len += nd.part.length_mm
            mid_x = (nodes[start_idx].entry_world[0] + nd.exit_world[0]) * 0.5
            mid_y = (nodes[start_idx].entry_world[1] + nd.exit_world[1]) * 0.5
            dist = (
                math.hypot(mid_x - powerbase_pos_mm[0], mid_y - powerbase_pos_mm[1])
                if powerbase_pos_mm is not None
                else float(start_idx)
            )
            for pb in ordered_pbs:
                if abs(pb.length_mm - run_len) <= 15.0:
                    cand = (dist, span, start_idx, end_idx, pb)
                    if best_candidate is None or (cand[0], cand[1]) < (
                        best_candidate[0],
                        best_candidate[1],
                    ):
                        best_candidate = cand
                    break

    if best_candidate is None:
        return nodes

    _dist, _span, start_idx, end_idx, pb_part = best_candidate
    first_node = nodes[start_idx]
    last_node = nodes[end_idx]
    dx = last_node.exit_world[0] - first_node.entry_world[0]
    dy = last_node.exit_world[1] - first_node.entry_world[1]
    mag = math.hypot(dx, dy)
    target_normal = (dx / mag, dy / mag) if mag > 1e-6 else first_node.exit_normal
    pos, rot_deg = compute_mated_transform(
        pb_part.entry_pos,
        pb_part.entry_normal,
        first_node.entry_world,
        target_normal,
        is_flipped=powerbase_flipped,
    )
    exit_w = transform_local_point(
        pb_part.exit_pos[0],
        pb_part.exit_pos[1],
        pos[0],
        pos[1],
        rot_deg,
        is_flipped=powerbase_flipped,
    )
    exit_n = transform_local_normal(
        pb_part.exit_normal[0],
        pb_part.exit_normal[1],
        rot_deg,
        is_flipped=powerbase_flipped,
    )
    pb_node = _ChainNode(
        part=pb_part,
        is_flipped=powerbase_flipped,
        position=pos,
        rotation_deg=rot_deg,
        entry_world=first_node.entry_world,
        exit_world=exit_w,
        exit_normal=exit_n,
        mid_err=first_node.mid_err,
    )
    return nodes[:start_idx] + [pb_node] + nodes[end_idx + 1 :]


def _place_move(
    move: _Move,
    target_pos: tuple[float, float],
    target_normal: tuple[float, float],
) -> tuple[
    tuple[float, float],
    float,
    tuple[float, float],
    tuple[float, float],
    tuple[float, float],
]:
    """Mate ``move`` onto ``(target_pos, target_normal)`` and return world geometry."""
    pos, rot_deg = compute_mated_transform(
        move.part.entry_pos,
        move.part.entry_normal,
        target_pos,
        target_normal,
        is_flipped=move.is_flipped,
    )
    mid_w = transform_local_point(
        move.local_mid[0],
        move.local_mid[1],
        pos[0],
        pos[1],
        rot_deg,
        is_flipped=move.is_flipped,
    )
    exit_w = transform_local_point(
        move.part.exit_pos[0],
        move.part.exit_pos[1],
        pos[0],
        pos[1],
        rot_deg,
        is_flipped=move.is_flipped,
    )
    exit_n = transform_local_normal(
        move.part.exit_normal[0],
        move.part.exit_normal[1],
        rot_deg,
        is_flipped=move.is_flipped,
    )
    return pos, rot_deg, mid_w, exit_w, exit_n


def _segments_intersect(
    a1: tuple[float, float],
    a2: tuple[float, float],
    b1: tuple[float, float],
    b2: tuple[float, float],
) -> bool:
    """Return True if closed 2D segments ``a1-a2`` and ``b1-b2`` properly intersect."""

    def _orient(p: tuple[float, float], q: tuple[float, float], r: tuple[float, float]) -> float:
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    o1 = _orient(a1, a2, b1)
    o2 = _orient(a1, a2, b2)
    o3 = _orient(b1, b2, a1)
    o4 = _orient(b1, b2, a2)
    return (o1 * o2 < 0.0) and (o3 * o4 < 0.0)


def assign_bridge_elevations(
    pieces: list[FittedPiece],
    crossings: Sequence[CrossingPoint] = (),
    flipped_crossings: Sequence[int] | set[int] = (),
) -> int:
    """Detect crossing non-adjacent pieces and assign ``z_index = 1`` to upper bridge spans.

    Indices in ``flipped_crossings`` invert which span is elevated (Over vs. Under).
    """
    n = len(pieces)
    if n < 6:
        return 0

    flipped_set = set(flipped_crossings)
    elevated: set[int] = set()
    bridge_pairs = 0
    for i in range(n):
        for j in range(i + 3, n):
            # Ignore pieces near wrap-around adjacency
            if min(j - i, n - (j - i)) < 3:
                continue
            p_i = pieces[i]
            p_j = pieces[j]
            intersects = _segments_intersect(
                p_i.entry_world_pos,
                p_i.exit_world_pos,
                p_j.entry_world_pos,
                p_j.exit_world_pos,
            )
            matched_crossing_idx: int | None = None
            mid_i = (
                (p_i.entry_world_pos[0] + p_i.exit_world_pos[0]) * 0.5,
                (p_i.entry_world_pos[1] + p_i.exit_world_pos[1]) * 0.5,
            )
            mid_j = (
                (p_j.entry_world_pos[0] + p_j.exit_world_pos[0]) * 0.5,
                (p_j.entry_world_pos[1] + p_j.exit_world_pos[1]) * 0.5,
            )
            if crossings:
                mid_x = (mid_i[0] + mid_j[0]) * 0.5
                mid_y = (mid_i[1] + mid_j[1]) * 0.5
                best_c_dist = float("inf")
                for c_idx, cp in enumerate(crossings):
                    d = math.hypot(mid_x - cp.x_mm, mid_y - cp.y_mm)
                    if d < best_c_dist:
                        best_c_dist = d
                        matched_crossing_idx = c_idx
                if not intersects and math.hypot(mid_i[0] - mid_j[0], mid_i[1] - mid_j[1]) < 95.0:
                    intersects = True

            if intersects:
                is_flipped = (
                    matched_crossing_idx in flipped_set
                    if matched_crossing_idx is not None
                    else bridge_pairs in flipped_set
                )
                chosen_idx = i if is_flipped else j
                if chosen_idx not in elevated:
                    elevated.add(chosen_idx)
                    bridge_pairs += 1

    for idx in elevated:
        pieces[idx].z_index = 1
    return bridge_pairs


def _tail_polish(
    nodes: list[_ChainNode],
    moves: Sequence[_Move],
    start_pos: tuple[float, float],
    start_normal: tuple[float, float],
    *,
    max_gap_mm: float,
    max_angle_deg: float,
) -> list[_ChainNode]:
    """Try 1-piece and 2-piece tail swaps to improve closed-loop closure."""
    if len(nodes) < 4:
        return nodes

    def _closure_score(exit_p: tuple[float, float], exit_n: tuple[float, float]) -> float:
        gap = math.hypot(exit_p[0] - start_pos[0], exit_p[1] - start_pos[1])
        ang = _angle_diff_deg(exit_n, start_normal)
        return gap + 4.5 * ang

    best_nodes = list(nodes)
    best_score = _closure_score(best_nodes[-1].exit_world, best_nodes[-1].exit_normal)
    if (
        math.hypot(
            best_nodes[-1].exit_world[0] - start_pos[0],
            best_nodes[-1].exit_world[1] - start_pos[1],
        )
        <= max_gap_mm * 0.5
        and _angle_diff_deg(best_nodes[-1].exit_normal, start_normal) <= max_angle_deg * 0.5
    ):
        return best_nodes

    # Try replacing last 1 or 2 pieces with 1 or 2 moves
    for drop_k in (1, 2):
        if len(nodes) <= drop_k + 1:
            continue
        prefix = nodes[:-drop_k]
        base_pos = prefix[-1].exit_world
        base_nrm = prefix[-1].exit_normal

        # 1-piece replacement
        for m1 in moves:
            pos1, rot1, _mid1, exit1, nrm1 = _place_move(m1, base_pos, base_nrm)
            sc1 = _closure_score(exit1, nrm1)
            if sc1 < best_score:
                best_score = sc1
                best_nodes = prefix + [
                    _ChainNode(
                        part=m1.part,
                        is_flipped=m1.is_flipped,
                        position=pos1,
                        rotation_deg=rot1,
                        entry_world=base_pos,
                        exit_world=exit1,
                        exit_normal=nrm1,
                        mid_err=nodes[-1].mid_err,
                    )
                ]

            # 2-piece replacement (only expand promising 1st pieces heading toward start)
            dist_after_1 = math.hypot(exit1[0] - start_pos[0], exit1[1] - start_pos[1])
            if dist_after_1 > 800.0:
                continue
            for m2 in moves:
                pos2, rot2, _mid2, exit2, nrm2 = _place_move(m2, exit1, nrm1)
                sc2 = _closure_score(exit2, nrm2)
                if sc2 < best_score:
                    best_score = sc2
                    best_nodes = prefix + [
                        _ChainNode(
                            part=m1.part,
                            is_flipped=m1.is_flipped,
                            position=pos1,
                            rotation_deg=rot1,
                            entry_world=base_pos,
                            exit_world=exit1,
                            exit_normal=nrm1,
                            mid_err=nodes[-1].mid_err,
                        ),
                        _ChainNode(
                            part=m2.part,
                            is_flipped=m2.is_flipped,
                            position=pos2,
                            rotation_deg=rot2,
                            entry_world=exit1,
                            exit_world=exit2,
                            exit_normal=nrm2,
                            mid_err=nodes[-1].mid_err,
                        ),
                    ]
    return best_nodes


def fit_track_parts(
    centerline_mm: Sequence[tuple[float, float]],
    parts: Sequence[CatalogPart],
    *,
    brand_id: str,
    system_id: str,
    is_closed: bool = True,
    crossings: Sequence[CrossingPoint] = (),
    flipped_crossings: Sequence[int] | set[int] = (),
    powerbase_pos_mm: tuple[float, float] | None = None,
    powerbase_flipped: bool = False,
    max_gap_mm: float = DEFAULT_MAX_GAP_MM,
    max_angle_deg: float = DEFAULT_MAX_ANGLE_DEG,
    beam_width: int = DEFAULT_BEAM_WIDTH,
    cancel_check: Callable[[], bool] | None = None,
) -> SolveResult:
    """Fit discrete ``CatalogPart`` pieces onto ``centerline_mm`` using guided beam search."""
    if len(centerline_mm) < 4:
        return SolveResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=0.0,
            angle_deflection_deg=0.0,
            fitted_length_mm=0.0,
            target_length_mm=0.0,
            mean_deviation_mm=0.0,
            bridge_count=0,
            brand_id=brand_id,
            system_id=system_id,
            failure_reason="Centerline has too few points to fit parts.",
        )

    if not parts:
        return SolveResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=0.0,
            angle_deflection_deg=0.0,
            fitted_length_mm=0.0,
            target_length_mm=0.0,
            mean_deviation_mm=0.0,
            bridge_count=0,
            brand_id=brand_id,
            system_id=system_id,
            failure_reason=f"No compatible 2-lane parts found for system '{system_id}'.",
        )

    xy, _cum_s, tangents, total_len = _resample_centerline_mm(
        centerline_mm, step_mm=20.0, is_closed=is_closed
    )
    if total_len < 50.0:
        return SolveResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=0.0,
            angle_deflection_deg=0.0,
            fitted_length_mm=0.0,
            target_length_mm=total_len,
            mean_deviation_mm=0.0,
            bridge_count=0,
            brand_id=brand_id,
            system_id=system_id,
            failure_reason="Calibrated track perimeter is too small (< 50 mm).",
        )

    anchor = _pick_straightest_anchor(tangents, is_closed=is_closed)
    if anchor > 0:
        xy = np.roll(xy, -anchor, axis=0)
        tangents = np.roll(tangents, -anchor, axis=0)

    start_pos = (float(xy[0, 0]), float(xy[0, 1]))
    start_normal = (float(tangents[0, 0]), float(tangents[0, 1]))

    powerbase_parts = [p for p in parts if p.is_powerbase]
    moves = _build_moves(parts)
    if not moves:
        return SolveResult(
            success=False,
            is_closed=False,
            pieces=[],
            bom=[],
            gap_mm=0.0,
            angle_deflection_deg=0.0,
            fitted_length_mm=0.0,
            target_length_mm=total_len,
            mean_deviation_mm=0.0,
            bridge_count=0,
            brand_id=brand_id,
            system_id=system_id,
            failure_reason=f"No repeatable straight/curve parts found for system '{system_id}'.",
        )
    min_piece_len = min(m.part.length_mm for m in moves)
    max_piece_len = max(m.part.length_mm for m in moves)
    max_steps = min(220, int(total_len / max(30.0, min_piece_len)) + 16)

    beam: list[_BeamState] = [
        _BeamState(
            cost=0.0,
            s_progress=0.0,
            exit_pos=start_pos,
            exit_normal=start_normal,
            nodes=(),
        )
    ]

    best_finished: tuple[float, list[_ChainNode]] | None = None
    bw = max(4, int(beam_width))

    for _step in range(max_steps):
        if cancel_check is not None and cancel_check():
            return SolveResult(
                success=False,
                is_closed=False,
                pieces=[],
                bom=[],
                gap_mm=0.0,
                angle_deflection_deg=0.0,
                fitted_length_mm=0.0,
                target_length_mm=total_len,
                mean_deviation_mm=0.0,
                bridge_count=0,
                brand_id=brand_id,
                system_id=system_id,
                failure_reason="Solve cancelled.",
            )

        next_candidates: list[_BeamState] = []
        for state in beam:
            if state.s_progress >= total_len + max_piece_len * 0.6:
                continue

            for move in moves:
                pos, rot_deg, mid_w, exit_w, exit_n = _place_move(
                    move, state.exit_pos, state.exit_normal
                )
                s_mid = state.s_progress + move.part.length_mm * 0.5
                s_exit = state.s_progress + move.part.length_mm

                tgt_mid, _ = _sample_at_s(xy, tangents, total_len, s_mid, is_closed)
                tgt_exit, tgt_tan = _sample_at_s(xy, tangents, total_len, s_exit, is_closed)

                mid_err = math.hypot(mid_w[0] - tgt_mid[0], mid_w[1] - tgt_mid[1])
                exit_err = math.hypot(exit_w[0] - tgt_exit[0], exit_w[1] - tgt_exit[1])
                ang_err = _angle_diff_deg(exit_n, tgt_tan)

                step_cost = mid_err * 0.8 + exit_err * 1.2 + ang_err * 2.5 + 4.0
                new_cost = state.cost + step_cost

                node = _ChainNode(
                    part=move.part,
                    is_flipped=move.is_flipped,
                    position=pos,
                    rotation_deg=rot_deg,
                    entry_world=state.exit_pos,
                    exit_world=exit_w,
                    exit_normal=exit_n,
                    mid_err=mid_err,
                )
                new_nodes = (*state.nodes, node)

                # Check completion / closure when near total_len
                if s_exit >= total_len - max_piece_len * 0.85:
                    if is_closed:
                        gap = math.hypot(exit_w[0] - start_pos[0], exit_w[1] - start_pos[1])
                        ang = _angle_diff_deg(exit_n, start_normal)
                        mean_dev = sum(nd.mid_err for nd in new_nodes) / len(new_nodes)
                        finish_score = gap * 2.0 + ang * 6.0 + mean_dev * 0.5
                    else:
                        end_p = (float(xy[-1, 0]), float(xy[-1, 1]))
                        gap = math.hypot(exit_w[0] - end_p[0], exit_w[1] - end_p[1])
                        mean_dev = sum(nd.mid_err for nd in new_nodes) / len(new_nodes)
                        finish_score = gap * 2.0 + mean_dev * 0.5

                    if best_finished is None or finish_score < best_finished[0]:
                        best_finished = (finish_score, list(new_nodes))

                if s_exit <= total_len + max_piece_len * 0.5:
                    next_candidates.append(
                        _BeamState(
                            cost=new_cost,
                            s_progress=s_exit,
                            exit_pos=exit_w,
                            exit_normal=exit_n,
                            nodes=new_nodes,
                        )
                    )

        if not next_candidates:
            break

        # Prune with spatial + heading diversity
        next_candidates.sort(key=lambda st: st.cost / max(1.0, st.s_progress))
        buckets: dict[tuple[int, int], int] = {}
        pruned: list[_BeamState] = []
        for cand in next_candidates:
            s_bin = int(cand.s_progress // 60.0)
            ang_deg = math.degrees(math.atan2(cand.exit_normal[1], cand.exit_normal[0])) % 360.0
            ang_bin = int(ang_deg // 22.5)
            key = (s_bin, ang_bin)
            if buckets.get(key, 0) >= 2:
                continue
            buckets[key] = buckets.get(key, 0) + 1
            pruned.append(cand)
            if len(pruned) >= bw:
                break
        beam = pruned

    if best_finished is None:
        if beam and beam[0].nodes:
            chosen_nodes = list(beam[0].nodes)
        else:
            return SolveResult(
                success=False,
                is_closed=False,
                pieces=[],
                bom=[],
                gap_mm=0.0,
                angle_deflection_deg=0.0,
                fitted_length_mm=0.0,
                target_length_mm=total_len,
                mean_deviation_mm=0.0,
                bridge_count=0,
                brand_id=brand_id,
                system_id=system_id,
                failure_reason="Solver could not fit any pieces along the centerline.",
            )
    else:
        chosen_nodes = best_finished[1]

    if is_closed and len(chosen_nodes) >= 4:
        chosen_nodes = _tail_polish(
            chosen_nodes,
            moves,
            start_pos,
            start_normal,
            max_gap_mm=max_gap_mm,
            max_angle_deg=max_angle_deg,
        )

    if powerbase_parts:
        chosen_nodes = _inject_single_powerbase(
            chosen_nodes,
            powerbase_parts,
            powerbase_pos_mm=powerbase_pos_mm,
            powerbase_flipped=powerbase_flipped,
        )

    # Compute final closure & deviation metrics
    last = chosen_nodes[-1]
    if is_closed:
        gap_mm = math.hypot(last.exit_world[0] - start_pos[0], last.exit_world[1] - start_pos[1])
        angle_deflection_deg = _angle_diff_deg(last.exit_normal, start_normal)
        closed_ok = gap_mm <= max_gap_mm and angle_deflection_deg <= max_angle_deg
    else:
        end_p = (float(xy[-1, 0]), float(xy[-1, 1]))
        gap_mm = math.hypot(last.exit_world[0] - end_p[0], last.exit_world[1] - end_p[1])
        angle_deflection_deg = 0.0
        closed_ok = False

    # Build FittedPiece list with port connections & world polygons
    fitted_pieces: list[FittedPiece] = []
    for idx, node in enumerate(chosen_nodes):
        inst_id = f"IMP_{idx + 1:03d}"
        world_poly = transform_polygon(
            node.part.boundary_polygon,
            node.position[0],
            node.position[1],
            node.rotation_deg,
            is_flipped=node.is_flipped,
        )
        fitted_pieces.append(
            FittedPiece(
                instance_id=inst_id,
                part_number=node.part.part_number,
                name=node.part.name,
                system_id=system_id,
                brand_id=brand_id,
                position=node.position,
                rotation_deg=node.rotation_deg,
                is_flipped=node.is_flipped,
                length_mm=node.part.length_mm,
                entry_port_id=node.part.entry_port_id,
                exit_port_id=node.part.exit_port_id,
                z_index=0,
                lane_count=node.part.lane_count,
                boundary_polygon=world_poly,
                entry_world_pos=node.entry_world,
                exit_world_pos=node.exit_world,
            )
        )

    for i in range(len(fitted_pieces) - 1):
        curr_p = fitted_pieces[i]
        next_p = fitted_pieces[i + 1]
        curr_p.connected_ports[curr_p.exit_port_id] = (next_p.instance_id, next_p.entry_port_id)
        next_p.connected_ports[next_p.entry_port_id] = (curr_p.instance_id, curr_p.exit_port_id)

    if closed_ok and len(fitted_pieces) >= 2:
        first_p = fitted_pieces[0]
        last_p = fitted_pieces[-1]
        last_p.connected_ports[last_p.exit_port_id] = (first_p.instance_id, first_p.entry_port_id)
        first_p.connected_ports[first_p.entry_port_id] = (last_p.instance_id, last_p.exit_port_id)

    bridge_count = assign_bridge_elevations(
        fitted_pieces,
        crossings=crossings,
        flipped_crossings=flipped_crossings,
    )

    # Aggregate BOM
    counts = Counter(p.part_number for p in fitted_pieces)
    meta_by_sku = {p.part_number: (p.name, p.length_mm) for p in fitted_pieces}
    bom = sorted(
        [
            BomEntry(
                part_number=sku,
                name=meta_by_sku[sku][0],
                quantity=qty,
                unit_length_mm=meta_by_sku[sku][1],
            )
            for sku, qty in counts.items()
        ],
        key=lambda b: (-b.quantity, b.part_number),
    )

    fitted_length = sum(p.length_mm for p in fitted_pieces)
    mean_dev = sum(nd.mid_err for nd in chosen_nodes) / len(chosen_nodes)

    return SolveResult(
        success=True,
        is_closed=closed_ok,
        pieces=fitted_pieces,
        bom=bom,
        gap_mm=gap_mm,
        angle_deflection_deg=angle_deflection_deg,
        fitted_length_mm=fitted_length,
        target_length_mm=total_len,
        mean_deviation_mm=mean_dev,
        bridge_count=bridge_count,
        brand_id=brand_id,
        system_id=system_id,
        failure_reason=None,
    )
