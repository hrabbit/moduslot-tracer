"""Tests for Track Designer JSON export, hand-off payload, BOM export, and SQLite history."""

from __future__ import annotations

import csv
import json
import sqlite3
from pathlib import Path

from importer.catalog_adapter import CatalogAdapter
from importer.exporter import (
    build_handoff_payload,
    build_track_document,
    export_bom_csv,
    export_bom_json,
    save_track_json,
)
from importer.solver import fit_track_parts
from importer.storage import ImportHistoryRepository
from tests.test_solver import _oval_centerline_mm


def _sample_result():
    adapter = CatalogAdapter()
    parts = adapter.get_parts_for_system("scalextric_sport_132")
    return fit_track_parts(
        _oval_centerline_mm(),
        parts,
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        is_closed=True,
        max_gap_mm=20.0,
    )


def test_track_json_and_handoff_payload(tmp_path: Path) -> None:
    """Exported track JSON and hand-off payload match Track Designer's schema."""
    result = _sample_result()
    assert result.success is True

    out_json = tmp_path / "tracks" / "oval.json"
    saved = save_track_json(result, out_json, name="Test Oval", source_image="oval.png")
    assert saved.is_file()

    doc = json.loads(saved.read_text(encoding="utf-8"))
    assert doc["entity_type"] == "track_set"
    assert doc["system_id"] == "scalextric_sport_132"
    assert doc["metadata"]["track_mode"] == "analog"
    assert doc["metadata"]["flow_direction"] == "forward"
    assert len(doc["pieces"]) == len(result.pieces)
    assert len(doc["bom"]) == len(result.bom)
    assert doc["metrics"]["is_closed"] is True

    seed_path = tmp_path / "tracks" / "importer_handoff.json"
    payload = build_handoff_payload(
        result,
        name="Test Oval",
        seed_path=seed_path,
        track_mode="digital",
        flow_direction="reverse",
    )
    assert payload["source_module"] == "importer"
    assert Path(payload["track_path"]).is_file()
    assert payload["track_set"]["metadata"]["track_mode"] == "digital"
    assert payload["track_set"]["metadata"]["flow_direction"] == "reverse"
    assert len(payload["pieces"]) == len(result.pieces)

    raw_doc = build_track_document(
        result,
        name="Direct Doc",
        track_mode="invalid",
        flow_direction="invalid",
    )
    assert raw_doc["metadata"]["source_module"] == "importer"
    assert raw_doc["metadata"]["track_mode"] == "analog"
    assert raw_doc["metadata"]["flow_direction"] == "forward"


def test_bom_csv_and_json_export(tmp_path: Path) -> None:
    """BOM exports cleanly to both CSV and JSON with accurate totals."""
    result = _sample_result()

    csv_path = export_bom_csv(result.bom, tmp_path / "exports" / "bom.csv")
    with csv_path.open("r", encoding="utf-8") as fh:
        rows = list(csv.reader(fh))
    assert rows[0][0] == "Part Number"
    assert len(rows) == len(result.bom) + 1

    json_path = export_bom_json(
        result.bom,
        tmp_path / "exports" / "bom.json",
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        track_name="Test Oval",
    )
    bom_data = json.loads(json_path.read_text(encoding="utf-8"))
    assert bom_data["total_pieces"] == len(result.pieces)
    assert len(bom_data["items"]) == len(result.bom)


def test_import_history_repository(tmp_path: Path) -> None:
    """ImportHistoryRepository records, counts, and lists imports in isolated SQLite DB."""
    db_path = tmp_path / "importer.db"
    conn = sqlite3.connect(db_path)
    migration = (
        Path(__file__).resolve().parents[1] / "importer" / "migrations" / "002_import_history.sql"
    ).read_text(encoding="utf-8")
    conn.executescript(migration)

    repo = ImportHistoryRepository(conn)
    assert repo.count_imports() == 0
    row_id = repo.record_import(
        image_path="/tmp/oval.png",
        brand_id="scalextric",
        system_id="scalextric_sport_132",
        piece_count=12,
        gap_mm=2.5,
        mean_deviation_mm=6.1,
        bridge_count=1,
        exported_track_path="/tmp/oval.json",
    )
    assert row_id is not None
    assert repo.count_imports() == 1
    recent = repo.list_recent(limit=5)
    assert len(recent) == 1
    assert recent[0].piece_count == 12
    assert recent[0].bridge_count == 1

    repo.set_connection(None)
    assert repo.count_imports() == 0
    assert repo.list_recent() == []
    assert (
        repo.record_import(
            image_path="x",
            brand_id="b",
            system_id="s",
            piece_count=1,
            gap_mm=0.0,
            mean_deviation_mm=0.0,
        )
        is None
    )
    conn.close()
