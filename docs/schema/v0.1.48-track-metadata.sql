CREATE TABLE track_metadata (
    track_id TEXT PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    release_date TEXT, genres TEXT NOT NULL DEFAULT '[]', recording_mbid TEXT,
    status TEXT NOT NULL DEFAULT 'pending', checked_at REAL,
    retry_at REAL NOT NULL DEFAULT 0
);
CREATE INDEX track_metadata_retry ON track_metadata(retry_at, track_id);
