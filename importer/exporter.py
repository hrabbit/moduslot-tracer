"""Track JSON serialization, Track Designer hand-off payloads, and BOM CSV/JSON export."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from moduslot.core import paths

from importer.models import (
    ALL_FLOW_DIRECTIONS,
    ALL_TRACK_MODES,
    FLOW_DIRECTION_FORWARD,
    TRACK_MODE_ANALOG,
    BomEntry,
    SolveResult,
)


def _normalize_track_mode(track_mode: str | None) -> str:
    if isinstance(track_mode, str) and track_mode in ALL_TRACK_MODES:
        return track_mode
    return TRACK_MODE_ANALOG


def _normalize_flow_direction(flow_direction: str | None) -> str:
    if isinstance(flow_direction, str) and flow_direction in ALL_FLOW_DIRECTIONS:
        return flow_direction
    return FLOW_DIRECTION_FORWARD


def build_track_document(
    result: SolveResult,
    *,
    name: str = "Imported Track Layout",
    source_image: str | None = None,
    track_mode: str = TRACK_MODE_ANALOG,
    flow_direction: str = FLOW_DIRECTION_FORWARD,
) -> dict[str, Any]:
    """Serialize ``result`` into a ``TrackCircuitGraph`` / Track Designer compatible JSON dict."""
    now_iso = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    pieces = [piece.to_placed_piece_dict() for piece in result.pieces]
    bom_list = [
        {
            "part_number": item.part_number,
            "name": item.name,
            "quantity": item.quantity,
            "unit_length_mm": round(item.unit_length_mm, 2),
        }
        for item in result.bom
    ]
    return {
        "schema_version": "1.0",
        "entity_type": "track_set",
        "name": name,
        "brand": result.brand_id,
        "system_id": result.system_id,
        "space_underlay_path": None,
        "metadata": {
            "name": name,
            "created_at": now_iso,
            "modified_at": now_iso,
            "units": "mm",
            "track_mode": _normalize_track_mode(track_mode),
            "flow_direction": _normalize_flow_direction(flow_direction),
            "source_module": "importer",
            "source_image": source_image,
        },
        "pieces": pieces,
        "io_nodes": [],
        "bom": bom_list,
        "bill_of_materials": bom_list,
        "metrics": {
            "is_closed": result.is_closed,
            "gap_mm": round(result.gap_mm, 3),
            "angle_deflection_deg": round(result.angle_deflection_deg, 3),
            "fitted_length_mm": round(result.fitted_length_mm, 2),
            "target_length_mm": round(result.target_length_mm, 2),
            "mean_deviation_mm": round(result.mean_deviation_mm, 2),
            "bridge_count": int(result.bridge_count),
        },
    }


def save_track_json(
    result: SolveResult,
    path: Path,
    *,
    name: str = "Imported Track Layout",
    source_image: str | None = None,
    track_mode: str = TRACK_MODE_ANALOG,
    flow_direction: str = FLOW_DIRECTION_FORWARD,
) -> Path:
    """Write a ModuSlot Track Designer JSON document to ``path``."""
    doc = build_track_document(
        result,
        name=name,
        source_image=source_image,
        track_mode=track_mode,
        flow_direction=flow_direction,
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return path


def build_handoff_payload(
    result: SolveResult,
    *,
    name: str = "Imported Track Layout",
    source_image: str | None = None,
    seed_path: Path | None = None,
    track_mode: str = TRACK_MODE_ANALOG,
    flow_direction: str = FLOW_DIRECTION_FORWARD,
) -> dict[str, Any]:
    """Write a Track Designer hand-off file and build the ``module_switch_requested`` payload."""
    if seed_path is None:
        tracks_dir = paths.get_tracks_dir()
        tracks_dir.mkdir(parents=True, exist_ok=True)
        seed_path = tracks_dir / "importer_handoff.json"
    doc = build_track_document(
        result,
        name=name,
        source_image=source_image,
        track_mode=track_mode,
        flow_direction=flow_direction,
    )
    seed_path.parent.mkdir(parents=True, exist_ok=True)
    seed_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return {
        "source_module": "importer",
        "track_path": str(seed_path),
        "track_set": doc,
        "pieces": doc["pieces"],
        "bom": doc["bom"],
        "brand_id": result.brand_id,
        "system_id": result.system_id,
    }


def export_bom_csv(bom: Sequence[BomEntry], path: Path) -> Path:
    """Export an itemized Bill of Materials to UTF-8 CSV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            ["Part Number", "Name", "Quantity", "Unit Length (mm)", "Total Length (mm)"]
        )
        for item in bom:
            writer.writerow(
                [
                    item.part_number,
                    item.name,
                    item.quantity,
                    f"{item.unit_length_mm:.2f}",
                    f"{item.total_length_mm:.2f}",
                ]
            )
    return path


def export_bom_json(
    bom: Sequence[BomEntry],
    path: Path,
    *,
    brand_id: str = "",
    system_id: str = "",
    track_name: str = "Imported Track Layout",
) -> Path:
    """Export an itemized Bill of Materials to UTF-8 JSON."""
    payload = {
        "track_name": track_name,
        "brand_id": brand_id,
        "system_id": system_id,
        "total_pieces": sum(item.quantity for item in bom),
        "total_length_mm": round(sum(item.total_length_mm for item in bom), 2),
        "items": [
            {
                "part_number": item.part_number,
                "name": item.name,
                "quantity": item.quantity,
                "unit_length_mm": round(item.unit_length_mm, 2),
                "total_length_mm": round(item.total_length_mm, 2),
            }
            for item in bom
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return path
