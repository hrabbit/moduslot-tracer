"""Core data models for the ModuSlot Track Image Importer module."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

SEG_MODE_AUTO_BG = "auto_bg"
SEG_MODE_ROADBED_GRAY = "roadbed_gray"
SEG_MODE_DARK_TRACK = "dark_track"
SEG_MODE_LIGHT_TRACK = "light_track"
SEG_MODE_ADAPTIVE = "adaptive"

ALL_SEG_MODES: tuple[str, ...] = (
    SEG_MODE_AUTO_BG,
    SEG_MODE_ROADBED_GRAY,
    SEG_MODE_DARK_TRACK,
    SEG_MODE_LIGHT_TRACK,
    SEG_MODE_ADAPTIVE,
)

CAL_MODE_AUTO_WIDTH = "auto_width"
CAL_MODE_RULER = "ruler"

TRACK_MODE_ANALOG = "analog"
TRACK_MODE_DIGITAL = "digital"

ALL_TRACK_MODES: tuple[str, ...] = (
    TRACK_MODE_ANALOG,
    TRACK_MODE_DIGITAL,
)

FLOW_DIRECTION_FORWARD = "forward"
FLOW_DIRECTION_REVERSE = "reverse"

ALL_FLOW_DIRECTIONS: tuple[str, ...] = (
    FLOW_DIRECTION_FORWARD,
    FLOW_DIRECTION_REVERSE,
)

DEFAULT_MAX_GAP_MM = 15.0
DEFAULT_MAX_ANGLE_DEG = 8.0
DEFAULT_BEAM_WIDTH = 16


@dataclass(frozen=True)
class CatalogPart:
    """Normalized discrete 2-lane straight or curve track piece from ``parts_manager``."""

    part_number: str
    name: str
    brand_id: str
    system_id: str
    category: str
    is_straight: bool
    length_mm: float
    radius_mm: float | None
    sweep_angle_deg: float | None
    width_mm: float
    entry_port_id: str
    exit_port_id: str
    entry_pos: tuple[float, float]
    entry_normal: tuple[float, float]
    exit_pos: tuple[float, float]
    exit_normal: tuple[float, float]
    boundary_polygon: tuple[tuple[float, float], ...] = ()
    lane_count: int = 2
    is_powerbase: bool = False
    raw_def: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)


@dataclass(frozen=True)
class PerspectiveQuad:
    """Four image-space corner points (TL, TR, BR, BL) defining a perspective warp / crop."""

    corners: tuple[
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
        tuple[float, float],
    ]


@dataclass
class CalibrationConfig:
    """Scale calibration configuration mapping pixels to millimeters."""

    mode: str = CAL_MODE_AUTO_WIDTH
    ruler_p1: tuple[float, float] | None = None
    ruler_p2: tuple[float, float] | None = None
    ruler_length_mm: float = 1000.0
    manual_mm_per_px: float | None = None


@dataclass
class SegmentationConfig:
    """Image segmentation and centerline extraction parameters."""

    mode: str = SEG_MODE_AUTO_BG
    threshold_offset: int = 0
    morph_kernel_px: int = 5
    min_area_ratio: float = 0.005
    smooth_window: int = 7


@dataclass(frozen=True)
class CrossingPoint:
    """Detected figure-8 / bridge overpass intersection along the extracted centerline."""

    x_mm: float
    y_mm: float
    x_px: float
    y_px: float


@dataclass
class ExtractedTrack:
    """Result of the OpenCV vision pipeline on an overhead track image."""

    rectified_bgr: np.ndarray
    mask: np.ndarray
    skeleton: np.ndarray
    centerline_px: list[tuple[float, float]]
    centerline_mm: list[tuple[float, float]]
    estimated_width_px: float
    mm_per_px: float
    is_closed: bool
    crossings: list[CrossingPoint] = field(default_factory=list)
    powerbase_pos_px: tuple[float, float] | None = None
    powerbase_pos_mm: tuple[float, float] | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass
class FittedPiece:
    """A discrete catalog piece placed by the solver with exact world pose and port links."""

    instance_id: str
    part_number: str
    name: str
    system_id: str
    brand_id: str
    position: tuple[float, float]
    rotation_deg: float
    is_flipped: bool
    length_mm: float
    entry_port_id: str
    exit_port_id: str
    z_index: int = 0
    lane_count: int = 2
    connected_ports: dict[str, tuple[str, str]] = field(default_factory=dict)
    boundary_polygon: tuple[tuple[float, float], ...] = ()
    entry_world_pos: tuple[float, float] = (0.0, 0.0)
    exit_world_pos: tuple[float, float] = (0.0, 0.0)

    def to_placed_piece_dict(self) -> dict[str, Any]:
        """Serialize to ``TrackDesigner`` / ``PlacedPiece.from_dict()``-compatible dict."""
        return {
            "instance_id": self.instance_id,
            "part_number": self.part_number,
            "system_id": self.system_id,
            "brand_id": self.brand_id,
            "position": [round(self.position[0], 4), round(self.position[1], 4)],
            "rotation_deg": round(self.rotation_deg, 4),
            "is_flipped": self.is_flipped,
            "z_index": int(self.z_index),
            "connected_ports": {
                pid: [other_id, other_port]
                for pid, (other_id, other_port) in self.connected_ports.items()
            },
            "connected_terminals": {},
        }


@dataclass(frozen=True)
class BomEntry:
    """Itemized Bill of Materials entry for a solved layout."""

    part_number: str
    name: str
    quantity: int
    unit_length_mm: float

    @property
    def total_length_mm(self) -> float:
        """Return total track length contributed by this part type."""
        return self.quantity * self.unit_length_mm


@dataclass
class SolveResult:
    """Complete output of the discrete part-fitting solver."""

    success: bool
    is_closed: bool
    pieces: list[FittedPiece]
    bom: list[BomEntry]
    gap_mm: float
    angle_deflection_deg: float
    fitted_length_mm: float
    target_length_mm: float
    mean_deviation_mm: float
    bridge_count: int
    brand_id: str
    system_id: str
    failure_reason: str | None = None


@dataclass(frozen=True)
class ImportHistoryRecord:
    """Persisted record of a completed track image import in ``importer.db``."""

    record_id: int
    image_path: str
    brand_id: str
    system_id: str
    piece_count: int
    gap_mm: float
    mean_deviation_mm: float
    bridge_count: int
    exported_track_path: str | None
    created_at: str
