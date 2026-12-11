"""Tests for CatalogAdapter, port-mating transforms, and the discrete part-fitting solver."""

from __future__ import annotations

import math

import pytest

from importer.catalog_adapter import (
    CatalogAdapter,
    compute_mated_transform,
    transform_local_normal,
    transform_local_point,
)
from importer.models import CrossingPoint
from importer.solver import assign_bridge_elevations, fit_track_parts


def _oval_centerline_mm(
    straight_len: float = 700.0, radius: float = 312.0
) -> list[tuple[float, float]]:
    """Generate a canonical oval centerline matching Scalextric R2 (312mm) + 2x350mm straights."""
    pts: list[tuple[float, float]] = []
    half_s = straight_len * 0.5
    # Top straight left -> right
    for i in range(10):
        pts.append((-half_s + straight_len * i / 10.0, -radius))
    # Right semicircle top -> bottom
    for i in range(20):
        a = -math.pi * 0.5 + math.pi * i / 20.0
        pts.append((half_s + radius * math.cos(a), radius * math.sin(a)))
    # Bottom straight right -> left
    for i in range(10):
        pts.append((half_s - straight_len * i / 10.0, radius))
    # Left semicircle bottom -> top
    for i in range(20):
        a = math.pi * 0.5 + math.pi * i / 20.0
        pts.append((-half_s + radius * math.cos(a), radius * math.sin(a)))
    return pts


def _figure8_centerline_mm() -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(120):
        t = 2.0 * math.pi * i / 120.0
        x = 950.0 * math.sin(t)
        y = 460.0 * math.sin(2.0 * t)
        pts.append((x, y))
    return pts


def test_port_mating_exact_alignment() -> None:
    """compute_mated_transform aligns world position and anti-parallel normal exactly."""
    local_pos = (156.0, 0.0)
    local_nrm = (0.0, -1.0)
    target_pos = (320.0, -140.0)
    target_nrm = (math.cos(math.radians(37.0)), math.sin(math.radians(37.0)))

    for flipped in (False, True):
        pos, rot = compute_mated_transform(
            local_pos, local_nrm, target_pos, target_nrm, is_flipped=flipped
        )
        wpos = transform_local_point(
            local_pos[0], local_pos[1], pos[0], pos[1], rot, is_flipped=flipped
        )
        wnrm = transform_local_normal(local_nrm[0], local_nrm[1], rot, is_flipped=flipped)
        assert wpos[0] == pytest.approx(target_pos[0], abs=1e-6)
        assert wpos[1] == pytest.approx(target_pos[1], abs=1e-6)
        assert wnrm[0] == pytest.approx(-target_nrm[0], abs=1e-6)
        assert wnrm[1] == pytest.approx(-target_nrm[1], abs=1e-6)


def test_catalog_adapter_fallback_and_mock_engine() -> None:
    """CatalogAdapter queries a live PartsManagerEngine and falls back cleanly when absent."""
    adapter = CatalogAdapter()
    assert len(adapter.get_brands()) >= 3
    assert len(adapter.get_systems("scalextric")) >= 1
    assert adapter.get_roadbed_width_mm("scalextric_sport_132") == pytest.approx(156.0)
    for sid in ("scalextric_sport_132", "carrera_standard_124_132", "carrera_go", "afx_ho_164"):
        parts = adapter.get_parts_for_system(sid)
        assert any(p.is_straight for p in parts)
        assert any(not p.is_straight for p in parts)

    class _StubPartsEngine:
        def get_brands(self) -> list[dict[str, str]]:
            return [{"brand_id": "custom", "name": "Custom Brand"}]

        def get_systems(self, brand_id: str | None = None) -> list[dict[str, str]]:
            del brand_id
            return [{"system_id": "custom_sys", "brand_id": "custom", "name": "Custom 1:32"}]

        def get_system_roadbed_width(self, system_id: str) -> float:
            del system_id
            return 160.0

        def get_catalog(
            self, filter_criteria: dict[str, str] | None = None
        ) -> list[dict[str, object]]:
            del filter_criteria
            ports_300 = [
                {
                    "port_id": "PORT_A",
                    "position": {"x": 0.0, "y": 0.0},
                    "normal": {"dx": 0.0, "dy": -1.0},
                    "terminals": [{}, {}],
                },
                {
                    "port_id": "PORT_B",
                    "position": {"x": 0.0, "y": 300.0},
                    "normal": {"dx": 0.0, "dy": 1.0},
                    "terminals": [{}, {}],
                },
            ]
            return [
                {
                    "part_number": "CST-S1",
                    "name": "Custom Straight 300mm",
                    "brand_id": "custom",
                    "system_id": "custom_sys",
                    "category": "Straight",
                    "surface": {"width_mm": 160.0, "length_mm": 300.0},
                    "ports": ports_300,
                },
                {
                    "part_number": "C8246",
                    "name": "Side-Swipe Squeeze In",
                    "brand_id": "custom",
                    "system_id": "custom_sys",
                    "category": "Chicane",
                    "surface": {"width_mm": 160.0, "length_mm": 300.0},
                    "ports": ports_300,
                },
                {
                    "part_number": "C8234",
                    "name": "R2 Radius 2 Banked Curve 45°",
                    "brand_id": "custom",
                    "system_id": "custom_sys",
                    "category": "Banked Curve",
                    "surface": {"width_mm": 160.0, "length_mm": 300.0},
                    "ports": ports_300,
                },
            ]

    live_adapter = CatalogAdapter(parts_engine=_StubPartsEngine())
    assert live_adapter.get_brands()[0]["brand_id"] == "custom"
    assert live_adapter.get_roadbed_width_mm("custom_sys") == pytest.approx(160.0)
    custom_parts = live_adapter.get_parts_for_system("custom_sys")
    assert len(custom_parts) == 1
    assert custom_parts[0].part_number == "CST-S1"


def test_fit_oval_circuit_closes_cleanly() -> None:
    """Solver fits a standard oval centerline into a closed circuit with BOM."""
    adapter = CatalogAdapter()
    parts = adapter.get_parts_for_system("scalextric_sport_132")
    centerline = _oval_centerline_mm(straight_len=700.0, radius=312.0)

    result = fit_track_parts(
        centerline,
        parts,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        max_gap_mm=20.0,
        beam_width=16,
    )
    assert result.success is True
    assert result.is_closed is True
    assert len(result.pieces) >= 10
    assert result.gap_mm <= 20.0
    assert len(result.bom) >= 2
    assert sum(b.quantity for b in result.bom) == len(result.pieces)


def test_fit_figure8_assigns_bridge_elevation() -> None:
    """Solver detects crossing spans on a figure-8 and elevates overpass pieces (z_index=1)."""
    adapter = CatalogAdapter()
    parts = adapter.get_parts_for_system("scalextric_sport_132")
    centerline = _figure8_centerline_mm()

    result = fit_track_parts(
        centerline,
        parts,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        crossings=[CrossingPoint(x_mm=0.0, y_mm=0.0, x_px=240.0, y_px=130.0)],
        beam_width=12,
    )
    assert result.success is True
    assert len(result.pieces) >= 12
    assert result.bridge_count >= 1
    assert any(p.z_index == 1 for p in result.pieces)

    # Flipping crossing 0 elevates the opposite span instead
    flipped_result = fit_track_parts(
        centerline,
        parts,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        crossings=[CrossingPoint(x_mm=0.0, y_mm=0.0, x_px=240.0, y_px=130.0)],
        flipped_crossings={0},
        beam_width=12,
    )
    assert flipped_result.success is True
    assert flipped_result.bridge_count >= 1
    orig_elevated = {i for i, p in enumerate(result.pieces) if p.z_index == 1}
    flip_elevated = {i for i, p in enumerate(flipped_result.pieces) if p.z_index == 1}
    assert orig_elevated != flip_elevated


def test_solver_handles_edge_cases_and_cancellation() -> None:
    """Solver fails gracefully on empty inputs, tiny paths, and cooperative cancellation."""
    adapter = CatalogAdapter()
    parts = adapter.get_parts_for_system("scalextric_sport_132")

    res_short = fit_track_parts(
        [(0.0, 0.0)], parts, brand_id="scalextric", system_id="scalextric_sport_132"
    )
    assert res_short.success is False

    res_noparts = fit_track_parts(
        _oval_centerline_mm(), [], brand_id="scalextric", system_id="scalextric_sport_132"
    )
    assert res_noparts.success is False

    res_cancel = fit_track_parts(
        _oval_centerline_mm(),
        parts,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        cancel_check=lambda: True,
    )
    assert res_cancel.success is False
    assert "cancelled" in (res_cancel.failure_reason or "").lower()
    assert assign_bridge_elevations([]) == 0


def test_solver_places_at_most_one_powerbase_at_detected_location() -> None:
    """Solver places at most one powerbase and snaps it to the detected powerbase location."""
    adapter = CatalogAdapter()
    base_parts = adapter.get_parts_for_system("scalextric_sport_132")
    std_straight = next(
        p for p in base_parts if p.is_straight and p.length_mm == pytest.approx(350.0)
    )
    from dataclasses import replace

    arc_pro = replace(
        std_straight,
        part_number="C8435",
        name="ARC PRO Digital Powerbase Straight",
        category="Powerbase",
        is_powerbase=True,
    )
    parts_with_pb = [*base_parts, arc_pro]

    centerline = _oval_centerline_mm(straight_len=700.0, radius=312.0)
    target_pb = (0.0, 312.0)  # Bottom straight midpoint
    result = fit_track_parts(
        centerline,
        parts_with_pb,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        powerbase_pos_mm=target_pb,
        max_gap_mm=20.0,
    )
    assert result.success is True
    pb_pieces = [p for p in result.pieces if p.part_number == "C8435"]
    assert len(pb_pieces) == 1
    pb = pb_pieces[0]
    assert pb.is_flipped is False
    pb_mid_y = (pb.entry_world_pos[1] + pb.exit_world_pos[1]) * 0.5
    assert pb_mid_y > 0.0  # Placed on the bottom straight near target_pb

    # Flipping the powerbase sets is_flipped=True while keeping ports mated
    flipped_res = fit_track_parts(
        centerline,
        parts_with_pb,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        powerbase_pos_mm=target_pb,
        powerbase_flipped=True,
        max_gap_mm=20.0,
    )
    flipped_pbs = [p for p in flipped_res.pieces if p.part_number == "C8435"]
    assert len(flipped_pbs) == 1
    assert flipped_pbs[0].is_flipped is True

    # Verify merging two consecutive 175mm halves into one 350mm powerbase at powerbase_pos_mm
    half_straight = next(
        p for p in base_parts if p.is_straight and p.length_mm == pytest.approx(175.0)
    )
    parts_halves_only = [p for p in base_parts if not (p.is_straight and p.length_mm > 200.0)]
    parts_halves_only.append(arc_pro)
    assert half_straight in parts_halves_only
    merged_res = fit_track_parts(
        centerline,
        parts_halves_only,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        powerbase_pos_mm=target_pb,
        max_gap_mm=20.0,
    )
    merged_pbs = [p for p in merged_res.pieces if p.part_number == "C8435"]
    assert len(merged_pbs) == 1
    merged_mid_y = (merged_pbs[0].entry_world_pos[1] + merged_pbs[0].exit_world_pos[1]) * 0.5
    assert merged_mid_y > 0.0
