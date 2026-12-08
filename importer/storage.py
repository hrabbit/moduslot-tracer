"""Isolated SQLite storage repository for ``importer.db`` import history."""

from __future__ import annotations

import sqlite3

from importer.models import ImportHistoryRecord


class ImportHistoryRepository:
    """Parameterized SQLite repository for recording and querying completed track imports."""

    def __init__(self, conn: sqlite3.Connection | None = None) -> None:
        self._conn = conn

    def set_connection(self, conn: sqlite3.Connection | None) -> None:
        """Bind or clear the SQLite connection."""
        self._conn = conn

    def record_import(
        self,
        *,
        image_path: str,
        brand_id: str,
        system_id: str,
        piece_count: int,
        gap_mm: float,
        mean_deviation_mm: float,
        bridge_count: int = 0,
        exported_track_path: str | None = None,
    ) -> int | None:
        """Insert a completed import record and return its row ID."""
        if self._conn is None:
            return None
        cur = self._conn.execute(
            """
            INSERT INTO import_history (
                image_path,
                brand_id,
                system_id,
                piece_count,
                gap_mm,
                mean_deviation_mm,
                bridge_count,
                exported_track_path
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                image_path,
                brand_id,
                system_id,
                int(piece_count),
                float(gap_mm),
                float(mean_deviation_mm),
                int(bridge_count),
                exported_track_path,
            ),
        )
        self._conn.commit()
        return int(cur.lastrowid) if cur.lastrowid is not None else None

    def list_recent(self, limit: int = 20) -> list[ImportHistoryRecord]:
        """Return up to ``limit`` most recent import records."""
        if self._conn is None:
            return []
        rows = self._conn.execute(
            """
            SELECT id, image_path, brand_id, system_id, piece_count,
                   gap_mm, mean_deviation_mm, bridge_count, exported_track_path, created_at
            FROM import_history
            ORDER BY id DESC
            LIMIT ?
            """,
            (max(1, int(limit)),),
        ).fetchall()
        return [
            ImportHistoryRecord(
                record_id=int(r[0]),
                image_path=str(r[1]),
                brand_id=str(r[2]),
                system_id=str(r[3]),
                piece_count=int(r[4]),
                gap_mm=float(r[5]),
                mean_deviation_mm=float(r[6]),
                bridge_count=int(r[7]),
                exported_track_path=str(r[8]) if r[8] is not None else None,
                created_at=str(r[9]),
            )
            for r in rows
        ]

    def count_imports(self) -> int:
        """Return total number of recorded imports."""
        if self._conn is None:
            return 0
        row = self._conn.execute("SELECT COUNT(*) FROM import_history").fetchone()
        return int(row[0]) if row else 0
