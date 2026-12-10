"""Catalog adapter for querying ``parts_manager`` and computing 2D port-mating transforms."""

from __future__ import annotations

import math
from typing import Any

from importer.models import CatalogPart

_DEFAULT_ROADBED_WIDTHS: dict[str, float] = {
    "scalextric_sport_132": 156.0,
    "carrera_standard_124_132": 198.0,
    "carrera_go": 114.0,
    "afx_ho_164": 76.2,
}


def transform_local_point(
    lx: float,
    ly: float,
    tx: float,
    ty: float,
    rotation_deg: float,
    is_flipped: bool = False,
) -> tuple[float, float]:
    """Transform a piece-local ``(lx, ly)`` coordinate into world space (mm)."""
    mx = -lx if is_flipped else lx
    my = ly
    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    wx = mx * cos_a - my * sin_a + tx
    wy = mx * sin_a + my * cos_a + ty
    return (wx, wy)


def transform_local_normal(
    ndx: float,
    ndy: float,
    rotation_deg: float,
    is_flipped: bool = False,
) -> tuple[float, float]:
    """Transform a piece-local outward unit normal into world space."""
    mnx = -ndx if is_flipped else ndx
    mny = ndy
    rad = math.radians(rotation_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    wnx = mnx * cos_a - mny * sin_a
    wny = mnx * sin_a + mny * cos_a
    length = math.hypot(wnx, wny)
    if length > 1e-9:
        wnx /= length
        wny /= length
    return (wnx, wny)


def transform_polygon(
    polygon: tuple[tuple[float, float], ...],
    tx: float,
    ty: float,
    rotation_deg: float,
    is_flipped: bool = False,
) -> tuple[tuple[float, float], ...]:
    """Transform a piece-local boundary polygon into world coordinates."""
    return tuple(
        transform_local_point(lx, ly, tx, ty, rotation_deg, is_flipped=is_flipped)
        for lx, ly in polygon
    )


def compute_mated_transform(
    local_port_pos: tuple[float, float],
    local_port_normal: tuple[float, float],
    target_world_pos: tuple[float, float],
    target_world_normal: tuple[float, float],
    is_flipped: bool = False,
) -> tuple[tuple[float, float], float]:
    """Compute ``((tx, ty), rotation_deg)`` mating a local port to a world target port.

    Matches ``track_designer.models.compute_mated_transform``: the mated port's world
    position equals ``target_world_pos`` and its outward world normal equals
    ``-target_world_normal`` (anti-parallel).
    """
    lx, ly = local_port_pos
    ndx, ndy = local_port_normal
    px, py = target_world_pos
    nx, ny = target_world_normal

    mnx = -ndx if is_flipped else ndx
    mny = ndy
    mx = -lx if is_flipped else lx
    my = ly

    theta_local = math.atan2(mny, mnx)
    theta_target = math.atan2(-ny, -nx)
    rot_rad = theta_target - theta_local
    rotation_deg = math.degrees(rot_rad) % 360.0

    cos_a = math.cos(rot_rad)
    sin_a = math.sin(rot_rad)
    tx = px - (mx * cos_a - my * sin_a)
    ty = py - (mx * sin_a + my * cos_a)
    return ((tx, ty), rotation_deg)


def _make_straight_part(
    part_number: str,
    name: str,
    brand_id: str,
    system_id: str,
    length_mm: float,
    width_mm: float,
) -> CatalogPart:
    hw = width_mm * 0.5
    poly = ((-hw, 0.0), (hw, 0.0), (hw, length_mm), (-hw, length_mm))
    return CatalogPart(
        part_number=part_number,
        name=name,
        brand_id=brand_id,
        system_id=system_id,
        category="Straight",
        is_straight=True,
        length_mm=length_mm,
        radius_mm=None,
        sweep_angle_deg=None,
        width_mm=width_mm,
        entry_port_id="PORT_A",
        exit_port_id="PORT_B",
        entry_pos=(0.0, 0.0),
        entry_normal=(0.0, -1.0),
        exit_pos=(0.0, length_mm),
        exit_normal=(0.0, 1.0),
        boundary_polygon=poly,
    )


def _make_curve_part(
    part_number: str,
    name: str,
    brand_id: str,
    system_id: str,
    radius_mm: float,
    sweep_angle_deg: float,
    width_mm: float,
) -> CatalogPart:
    """Create a canonical curve turning left (CCW) around ``(0, 0)`` from ``+X``."""
    hw = width_mm * 0.5
    r_in = max(5.0, radius_mm - hw)
    r_out = radius_mm + hw
    sweep_rad = math.radians(sweep_angle_deg)
    steps = max(8, int(round(sweep_angle_deg / 5.0)))

    outer_pts = [
        (r_out * math.cos(sweep_rad * i / steps), r_out * math.sin(sweep_rad * i / steps))
        for i in range(steps + 1)
    ]
    inner_pts = [
        (r_in * math.cos(sweep_rad * i / steps), r_in * math.sin(sweep_rad * i / steps))
        for i in range(steps, -1, -1)
    ]
    poly = tuple(outer_pts + inner_pts)
    arc_len = radius_mm * sweep_rad
    entry_pos = (radius_mm, 0.0)
    entry_normal = (0.0, -1.0)
    exit_pos = (radius_mm * math.cos(sweep_rad), radius_mm * math.sin(sweep_rad))
    exit_normal = (-math.sin(sweep_rad), math.cos(sweep_rad))

    return CatalogPart(
        part_number=part_number,
        name=name,
        brand_id=brand_id,
        system_id=system_id,
        category="Curve",
        is_straight=False,
        length_mm=arc_len,
        radius_mm=radius_mm,
        sweep_angle_deg=sweep_angle_deg,
        width_mm=width_mm,
        entry_port_id="PORT_A",
        exit_port_id="PORT_B",
        entry_pos=entry_pos,
        entry_normal=entry_normal,
        exit_pos=exit_pos,
        exit_normal=exit_normal,
        boundary_polygon=poly,
    )


def _fallback_catalog_for_system(system_id: str) -> list[CatalogPart]:
    """Return a realistic built-in fallback catalog when ``parts_manager`` is unavailable."""
    if system_id == "afx_ho_164":
        w = 76.2
        return [
            _make_straight_part("AFX-70600", '15" Straight (381 mm)', "afx", system_id, 381.0, w),
            _make_straight_part("AFX-70601", '9" Straight (228.6 mm)', "afx", system_id, 228.6, w),
            _make_straight_part("AFX-70602", '6" Straight (152.4 mm)', "afx", system_id, 152.4, w),
            _make_straight_part("AFX-70603", '3" Straight (76.2 mm)', "afx", system_id, 76.2, w),
            _make_curve_part("AFX-70606", '6" Radius 45°', "afx", system_id, 133.35, 45.0, w),
            _make_curve_part("AFX-70607", '9" Radius 45°', "afx", system_id, 209.55, 45.0, w),
            _make_curve_part("AFX-70608", '12" Radius 45°', "afx", system_id, 285.75, 45.0, w),
            _make_curve_part("AFX-70609", '15" Radius 22.5°', "afx", system_id, 361.95, 22.5, w),
        ]
    if system_id == "carrera_standard_124_132":
        w = 198.0
        return [
            _make_straight_part("20509", "Standard Straight 345mm", "carrera", system_id, 345.0, w),
            _make_straight_part("20612", "1/3 Straight 115mm", "carrera", system_id, 115.0, w),
            _make_straight_part("20611", "1/4 Straight 86.25mm", "carrera", system_id, 86.25, w),
            _make_curve_part("20571", "R1 Curve 60°", "carrera", system_id, 198.0, 60.0, w),
            _make_curve_part("20572", "R2 Curve 30°", "carrera", system_id, 396.0, 30.0, w),
            _make_curve_part("20573", "R3 Curve 30°", "carrera", system_id, 594.0, 30.0, w),
        ]
    if system_id == "carrera_go":
        w = 114.0
        return [
            _make_straight_part("61602", "Standard Straight 342mm", "carrera", system_id, 342.0, w),
            _make_straight_part("61603", "Short Straight 114mm", "carrera", system_id, 114.0, w),
            _make_curve_part("61603C", "R1 Curve 45°", "carrera", system_id, 171.0, 45.0, w),
            _make_curve_part("61612", "R2 Curve 45°", "carrera", system_id, 285.0, 45.0, w),
        ]
    # Default: Scalextric Sport 1:32
    w = 156.0
    sid = system_id or "scalextric_sport_132"
    return [
        _make_straight_part("C8205", "Standard Straight 350mm", "scalextric", sid, 350.0, w),
        _make_straight_part("C8207", "Half Straight 175mm", "scalextric", sid, 175.0, w),
        _make_straight_part("C8236", "Quarter Straight 87.5mm", "scalextric", sid, 87.5, w),
        _make_curve_part("C8202", "R1 Curve 45°", "scalextric", sid, 156.0, 45.0, w),
        _make_curve_part("C8206", "R2 Curve 45°", "scalextric", sid, 312.0, 45.0, w),
        _make_curve_part("C8204", "R3 Curve 22.5°", "scalextric", sid, 468.0, 22.5, w),
        _make_curve_part("C8235", "R4 Curve 22.5°", "scalextric", sid, 624.0, 22.5, w),
    ]


def _extract_xy(obj: Any) -> tuple[float, float] | None:
    if isinstance(obj, dict):
        if "x" in obj and "y" in obj:
            return (float(obj["x"]), float(obj["y"]))
        if "dx" in obj and "dy" in obj:
            return (float(obj["dx"]), float(obj["dy"]))
    if isinstance(obj, (list, tuple)) and len(obj) >= 2:
        return (float(obj[0]), float(obj[1]))
    return None


_EXCLUDED_NAME_TOKENS: tuple[str, ...] = (
    "squeeze",
    "chicane",
    "bottleneck",
    "narrow",
    "banked",
    "crossover",
    "lane changer",
    "pit lane",
    "sub-component",
    "single-lane",
)


def _normalize_raw_part(raw: dict[str, Any], default_system_id: str) -> CatalogPart | None:
    """Convert a raw ``parts_manager`` dictionary into a ``CatalogPart`` if it is a 2-port piece."""
    if raw.get("is_assembly"):
        return None
    ports = raw.get("ports")
    if not isinstance(ports, list) or len(ports) != 2:
        return None

    category = str(raw.get("category", "")).strip()
    cat_lower = category.lower()
    if cat_lower not in {"straight", "curve", "powerbase"}:
        return None

    name_lower = str(raw.get("name", "")).strip().lower()
    if cat_lower != "powerbase" and any(tok in name_lower for tok in _EXCLUDED_NAME_TOKENS):
        return None

    p0, p1 = ports[0], ports[1]
    if not isinstance(p0, dict) or not isinstance(p1, dict):
        return None
    pos0 = _extract_xy(p0.get("position"))
    nrm0 = _extract_xy(p0.get("normal"))
    pos1 = _extract_xy(p1.get("position"))
    nrm1 = _extract_xy(p1.get("normal"))
    if pos0 is None or nrm0 is None or pos1 is None or nrm1 is None:
        return None

    # Require 2-lane pieces (or unspecified terminals)
    t0 = p0.get("terminals")
    lane_count = len(t0) if isinstance(t0, list) and t0 else 2
    if lane_count != 2:
        return None

    surface = raw.get("surface") if isinstance(raw.get("surface"), dict) else {}
    width_mm = float(surface.get("width_mm") or p0.get("width_mm") or 156.0)

    # Determine straight vs. curve from normals
    dot = max(-1.0, min(1.0, nrm0[0] * nrm1[0] + nrm0[1] * nrm1[1]))
    # Entry normal points OUT of piece; for a straight, exit normal is opposite (dot ~ -1)
    # Turn angle between entry inward direction (-nrm0) and exit outward direction (nrm1):
    in0 = (-nrm0[0], -nrm0[1])
    turn_dot = max(-1.0, min(1.0, in0[0] * nrm1[0] + in0[1] * nrm1[1]))
    turn_angle_deg = math.degrees(math.acos(turn_dot))

    chord = math.hypot(pos1[0] - pos0[0], pos1[1] - pos0[1])
    is_straight = turn_angle_deg < 1.0 or ("straight" in cat_lower and abs(dot + 1.0) < 0.05)

    if is_straight:
        length_mm = float(surface.get("length_mm") or chord)
        if length_mm <= 1.0:
            return None
        radius_mm: float | None = None
        sweep_angle_deg: float | None = None
    else:
        sweep_angle_deg = float(surface.get("sweep_angle_deg") or turn_angle_deg)
        if sweep_angle_deg <= 1.0:
            return None
        sweep_rad = math.radians(sweep_angle_deg)
        # Chord = 2 * R * sin(sweep / 2)
        sin_half = math.sin(sweep_rad * 0.5)
        radius_mm = (chord / (2.0 * sin_half)) if sin_half > 1e-6 else chord
        length_mm = float(surface.get("length_mm") or (radius_mm * sweep_rad))

    raw_poly = surface.get("boundary_polygon")
    poly_pts: list[tuple[float, float]] = []
    if isinstance(raw_poly, list):
        for pt in raw_poly:
            xy = _extract_xy(pt)
            if xy is not None:
                poly_pts.append(xy)

    part_number = str(raw.get("part_number") or raw.get("id") or "").strip()
    if not part_number:
        return None
    name = str(raw.get("name") or part_number).strip()
    brand_id = str(raw.get("brand_id") or raw.get("brand") or "").strip().lower()
    system_id = str(raw.get("system_id") or default_system_id).strip()

    elec = raw.get("electrical")
    is_power_feed = isinstance(elec, dict) and bool(elec.get("is_power_feed", False))
    name_lower = name.lower()
    is_powerbase = (
        is_power_feed
        or "powerbase" in cat_lower
        or "powerbase" in name_lower
        or "power base" in name_lower
        or "control unit" in name_lower
    )

    return CatalogPart(
        part_number=part_number,
        name=name,
        brand_id=brand_id,
        system_id=system_id,
        category="Powerbase" if is_powerbase else ("Straight" if is_straight else "Curve"),
        is_straight=is_straight,
        length_mm=length_mm,
        radius_mm=radius_mm,
        sweep_angle_deg=sweep_angle_deg,
        width_mm=width_mm,
        entry_port_id=str(p0.get("port_id", "PORT_A")),
        exit_port_id=str(p1.get("port_id", "PORT_B")),
        entry_pos=pos0,
        entry_normal=nrm0,
        exit_pos=pos1,
        exit_normal=nrm1,
        boundary_polygon=tuple(poly_pts),
        lane_count=lane_count,
        is_powerbase=is_powerbase,
        raw_def=raw,
    )


class CatalogAdapter:
    """Adapter querying ``PartsManagerEngine`` with safe fallbacks for isolated tests."""

    def __init__(self, parts_engine: Any = None) -> None:
        self._parts_engine = parts_engine

    @property
    def parts_engine(self) -> Any:
        """Return the bound ``PartsManagerEngine`` instance, if any."""
        return self._parts_engine

    def set_parts_engine(self, parts_engine: Any) -> None:
        """Bind or update the upstream ``PartsManagerEngine``."""
        self._parts_engine = parts_engine

    def get_brands(self) -> list[dict[str, Any]]:
        """Return available brands from ``parts_manager`` or built-in defaults."""
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_brands"):
            brands = self._parts_engine.get_brands()
            if brands:
                return list(brands)
        return [
            {"brand_id": "scalextric", "name": "Scalextric"},
            {"brand_id": "carrera", "name": "Carrera"},
            {"brand_id": "afx", "name": "Tomy AFX"},
        ]

    def get_systems(self, brand_id: str | None = None) -> list[dict[str, Any]]:
        """Return available track systems, optionally filtered by ``brand_id``."""
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_systems"):
            systems = self._parts_engine.get_systems(brand_id=brand_id)
            if systems:
                return list(systems)
        defaults = [
            {
                "system_id": "scalextric_sport_132",
                "brand_id": "scalextric",
                "name": "Scalextric Sport 1:32",
            },
            {
                "system_id": "carrera_standard_124_132",
                "brand_id": "carrera",
                "name": "Carrera Digital / Evolution 1:24-1:32",
            },
            {
                "system_id": "carrera_go",
                "brand_id": "carrera",
                "name": "Carrera GO!!! 1:43",
            },
            {
                "system_id": "afx_ho_164",
                "brand_id": "afx",
                "name": "Tomy AFX HO 1:64",
            },
        ]
        if brand_id:
            target = brand_id.strip().lower()
            filtered = [s for s in defaults if str(s["brand_id"]).lower() == target]
            if filtered:
                return filtered
        return defaults

    def get_roadbed_width_mm(self, system_id: str) -> float:
        """Return nominal 2-lane roadbed width (mm) for ``system_id``."""
        if self._parts_engine is not None and hasattr(
            self._parts_engine, "get_system_roadbed_width"
        ):
            width = self._parts_engine.get_system_roadbed_width(system_id)
            if isinstance(width, (int, float)) and width > 10.0:
                return float(width)
        return _DEFAULT_ROADBED_WIDTHS.get(system_id, 156.0)

    def get_parts_for_system(self, system_id: str) -> list[CatalogPart]:
        """Return normalized 2-lane straight and curve ``CatalogPart`` specs for ``system_id``."""
        parts: list[CatalogPart] = []
        if self._parts_engine is not None and hasattr(self._parts_engine, "get_catalog"):
            raw_items = self._parts_engine.get_catalog({"system_id": system_id})
            seen: set[str] = set()
            for raw in raw_items or []:
                if not isinstance(raw, dict):
                    continue
                spec = _normalize_raw_part(raw, default_system_id=system_id)
                if spec is not None and spec.part_number not in seen:
                    seen.add(spec.part_number)
                    parts.append(spec)
        if not parts:
            parts = _fallback_catalog_for_system(system_id)
        return parts
