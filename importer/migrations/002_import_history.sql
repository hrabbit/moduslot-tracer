CREATE TABLE IF NOT EXISTS import_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    image_path TEXT NOT NULL,
    brand_id TEXT NOT NULL,
    system_id TEXT NOT NULL,
    piece_count INTEGER NOT NULL DEFAULT 0,
    gap_mm REAL NOT NULL DEFAULT 0.0,
    mean_deviation_mm REAL NOT NULL DEFAULT 0.0,
    bridge_count INTEGER NOT NULL DEFAULT 0,
    exported_track_path TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_import_history_created_at
    ON import_history(created_at DESC);
